"""MCP 链路健康检查（docs/35）：目标加载、失败分类、节流判断、明细写表与健康分聚合。

最小化原则：initialize 握手探测不消耗业务 token；真实探测每周一轮（7 天节流）。
探测明细只存 MySQL mcp_health_probe（30 天滚动清理），不碰 ClickHouse。
error_brief 只存脱敏摘要，禁止口令 / Token（AGENTS.md 红线 4）。
"""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
from typing import Any

DEFAULT_THROTTLE_DAYS = 7
DEFAULT_KEEP_DAYS = 30
_WINDOW_DAYS = 30  # 健康分聚合窗口：与明细保留期一致（每周 1 探测 ≈ 4–5 样本）
_SENSITIVE = re.compile(r"(authorization|bearer|token|password|apikey|api_key)", re.I)


def _repo_root() -> Path:
    return Path(os.environ.get("REGIME_REPO_ROOT", str(Path(__file__).resolve().parents[2])))


def default_targets_path() -> Path:
    return _repo_root() / "configs" / "mcp_health_targets.json"


def load_targets(path: Path | None = None) -> list[dict[str, Any]]:
    """读目标注册；跳过 enabled=false 的目标（tool_call 默认关闭）。"""
    file = path or default_targets_path()
    data = json.loads(file.read_text(encoding="utf-8"))
    out = []
    for item in data.get("targets") or []:
        if item.get("enabled") is False:
            continue
        if not item.get("server_key"):
            continue
        out.append(item)
    return out


def load_throttle_days(path: Path | None = None) -> int:
    file = path or default_targets_path()
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
        return max(1, int(data.get("throttle_days") or DEFAULT_THROTTLE_DAYS))
    except Exception:  # noqa: BLE001 — 配置缺失用默认节流
        return DEFAULT_THROTTLE_DAYS


def sanitize_brief(text: str | None, limit: int = 120) -> str | None:
    if not text:
        return None
    cleaned = " ".join(str(text).split())
    if _SENSITIVE.search(cleaned):
        return cleaned[:limit] + "…[已脱敏]"
    return cleaned[:limit]


def classify_failure(http_status: int | None, error_class: str | None, error_brief: str | None) -> str:
    """错误分类，口径对齐 docs/35 §4.2。"""
    text = f"{error_class or ''} {error_brief or ''}".lower()
    if "ssl" in text or "unexpected_eof" in text or "eof occurred" in text:
        return "SSL_FAIL"
    if "timeout" in text or "timed out" in text:
        return "TIMEOUT"
    if http_status == 429:
        return "RATE_LIMIT"
    if http_status in (401, 403):
        return "AUTH_FAIL"
    return "ERROR"


def _connect():
    from .ingestion import connect_mysql

    return connect_mysql(os.environ["MYSQL_URL"])


def last_ok_initialize_at(conn, server_key: str):
    """该 server 最近一次成功 initialize 的时间；无成功记录返回 None。"""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT MAX(checked_at) FROM mcp_health_probe "
            "WHERE server_key=%s AND probe_kind='initialize' AND status='OK'",
            (server_key,),
        )
        row = cur.fetchone()
    return row[0] if row else None


def needs_probe(conn, server_key: str, throttle_days: int = DEFAULT_THROTTLE_DAYS, now=None) -> bool:
    """7 天节流：距上次成功 initialize 不足 throttle_days 则跳过该 server。"""
    from datetime import datetime, timedelta

    last = last_ok_initialize_at(conn, server_key)
    if last is None:
        return True
    now = now or datetime.now()
    return now - last >= timedelta(days=max(1, int(throttle_days)))


def insert_probe_row(
    conn,
    *,
    server_key: str,
    tool_name: str,
    probe_kind: str,
    status: str,
    http_status: int | None = None,
    elapsed_ms: int = 0,
    row_count: int | None = None,
    error_class: str | None = None,
    error_brief: str | None = None,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO mcp_health_probe "
            "(server_key, tool_name, probe_kind, status, http_status, elapsed_ms, "
            " row_count, error_class, error_brief) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                server_key, tool_name[:128], probe_kind, status,
                http_status, int(elapsed_ms), row_count,
                (error_class or None) and str(error_class)[:32],
                sanitize_brief(error_brief),
            ),
        )
    conn.commit()


def cleanup_old_rows(conn, keep_days: int = DEFAULT_KEEP_DAYS) -> int:
    """滚动清理超期明细；返回删除行数。"""
    with conn.cursor() as cur:
        cur.execute(
            "DELETE FROM mcp_health_probe WHERE checked_at < NOW() - INTERVAL %s DAY",
            (max(1, int(keep_days)),),
        )
        n = int(cur.rowcount or 0)
    conn.commit()
    return n


def score_of(success_rate: float, p90_ms: int | None) -> float:
    """docs/35 §4.3：0.6×成功率 + 0.4×延迟分（≤2s 满，≥15s 零）。"""
    if p90_ms is None:
        latency = 0.0
    else:
        latency = max(0.0, min(1.0, (15000 - p90_ms) / 13000.0))
    return round(0.6 * float(success_rate) + 0.4 * float(latency), 4)


def grade_of(score: float) -> str:
    if score >= 0.85:
        return "A"
    if score >= 0.70:
        return "B"
    if score >= 0.50:
        return "C"
    return "D"


def _p90(values: list[int]) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, math.ceil(0.9 * len(ordered)) - 1)
    return int(ordered[max(0, idx)])


def aggregate_health(conn, window_days: int = _WINDOW_DAYS) -> list[dict[str, Any]]:
    """每 server 聚合：成功率、p90 延迟、健康分、等级、最近状态。

    样本取窗口内全部探测（initialize 与 tool_call 合并）；
    无样本返回空列表——不造数（AGENTS.md 红线 6）。
    """
    rows: dict[str, dict[str, Any]] = {}
    with conn.cursor() as cur:
        cur.execute(
            "SELECT server_key, probe_kind, status, elapsed_ms, checked_at, error_brief "
            "FROM mcp_health_probe "
            "WHERE checked_at >= NOW() - INTERVAL %s DAY "
            "ORDER BY checked_at ASC",
            (max(1, int(window_days)),),
        )
        fetched = list(cur.fetchall())
    fetched.sort(key=lambda r: (r[4] is None, r[4]))  # 旧→新；不依赖 SQL 排序
    for server_key, probe_kind, status, elapsed_ms, checked_at, error_brief in fetched:
            item = rows.setdefault(server_key, {
                "server_key": server_key, "total": 0, "ok": 0,
                "elapsed": [], "last_status": None, "last_checked_at": None,
                "last_error_brief": None, "last_ok_at": None,
            })
            item["total"] += 1
            ok = str(status) == "OK"
            if ok:
                item["ok"] += 1
                item["last_ok_at"] = checked_at
                item["elapsed"].append(int(elapsed_ms or 0))
            item["last_status"] = str(status)
            item["last_checked_at"] = checked_at
            item["last_error_brief"] = error_brief if not ok else None

    out = []
    for item in rows.values():
        rate = item["ok"] / item["total"] if item["total"] else 0.0
        p90 = _p90(item["elapsed"])
        score = score_of(rate, p90)
        out.append({
            "server_key": item["server_key"],
            "samples": item["total"],
            "success_rate": round(rate, 4),
            "p90_ms": p90,
            "score": score,
            "grade": grade_of(score),
            "last_status": item["last_status"],
            "last_checked_at": item["last_checked_at"].isoformat(sep=" ") if getattr(item["last_checked_at"], "isoformat", None) else item["last_checked_at"],
            "last_ok_at": item["last_ok_at"].isoformat(sep=" ") if getattr(item["last_ok_at"], "isoformat", None) else item["last_ok_at"],
            "last_error_brief": item["last_error_brief"],
        })
    return sorted(out, key=lambda r: r["server_key"])


def recent_probes(conn, limit: int = 20) -> list[dict[str, Any]]:
    """最近明细（供 API/前端）。"""
    limit = min(max(int(limit), 1), 200)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT server_key, tool_name, probe_kind, status, http_status, "
            "elapsed_ms, row_count, error_class, error_brief, checked_at "
            "FROM mcp_health_probe ORDER BY probe_id DESC LIMIT %s",
            (limit,),
        )
        rows = []
        for r in cur.fetchall():
            checked = r[9]
            rows.append({
                "server_key": r[0], "tool_name": r[1], "probe_kind": r[2],
                "status": r[3], "http_status": r[4], "elapsed_ms": int(r[5] or 0),
                "row_count": r[6], "error_class": r[7], "error_brief": r[8],
                "checked_at": checked.isoformat(sep=" ") if getattr(checked, "isoformat", None) else checked,
            })
        return rows


def run_weekly_probe(
    throttle_days: int | None = None,
    *,
    skip_throttle: bool = False,
    now=None,
) -> dict[str, Any]:
    """执行器主入口：节流探测 + 写明细 + 滚动清理。返回本轮汇总。

    失败不中断（单目标失败继续下一个）；节流仅统计成功探测。
    skip_throttle=True 跳过节流立即探测（仅手动排障）。
    """
    from .mcp_config import load_mcp_servers_merged
    from .mcp_http_client import probe_initialize

    targets = load_targets()
    throttle = throttle_days if throttle_days is not None else load_throttle_days()
    servers = load_mcp_servers_merged()
    ok = fail = skipped = 0
    failures: list[str] = []
    conn = _connect()
    try:
        for item in targets:
            server_key = str(item["server_key"])
            kind = str(item.get("probe_kind") or "initialize")
            if server_key not in servers:
                insert_probe_row(
                    conn, server_key=server_key, tool_name="", probe_kind=kind,
                    status="ERROR", error_class="KeyError",
                    error_brief=f"未注册的 MCP 服务: {server_key}",
                )
                fail += 1
                failures.append(f"{server_key}: 未注册")
                continue
            if not skip_throttle and not needs_probe(conn, server_key, throttle, now=now):
                skipped += 1
                continue
            if kind == "initialize":
                timeout_s = 10.0
                res = probe_initialize(server_key, servers, timeout_s=timeout_s)
                if res["ok"]:
                    status = "OK"
                    ok += 1
                else:
                    status = classify_failure(res["http_status"], res["error_class"], res["error_brief"])
                    fail += 1
                    failures.append(f"{server_key}: {status}")
                insert_probe_row(
                    conn, server_key=server_key, tool_name="", probe_kind="initialize",
                    status=status, http_status=res["http_status"], elapsed_ms=res["elapsed_ms"],
                    error_class=res["error_class"], error_brief=res["error_brief"],
                )
            else:
                # tool_call 功能性探测（默认关闭；需要时在 targets 里 enabled=true）
                from .mcp_http_client import call_tool_http

                tool_name = str(item.get("tool_name") or "")
                args = dict(item.get("arguments") or {})
                expect_min = int((item.get("expect") or {}).get("min_rows") or 1)
                import time as _time

                started = _time.monotonic()
                try:
                    payload = call_tool_http(server_key, tool_name, args, servers)
                    elapsed = int((_time.monotonic() - started) * 1000)
                    count = len(payload) if isinstance(payload, list) else (1 if payload else 0)
                    if count >= expect_min:
                        status, ok = "OK", ok + 1
                    else:
                        status, fail = "EMPTY_RESULT", fail + 1
                        failures.append(f"{server_key}: 返回 {count} 行 < 期望 {expect_min}")
                    row_count = count
                    http_status = None
                    error_class = error_brief = None
                except Exception as exc:  # noqa: BLE001
                    elapsed = int((_time.monotonic() - started) * 1000)
                    status = classify_failure(None, type(exc).__name__, str(exc))
                    fail += 1
                    failures.append(f"{server_key}: {status}")
                    row_count = None
                    http_status = None
                    error_class = type(exc).__name__
                    error_brief = str(exc)
                insert_probe_row(
                    conn, server_key=server_key, tool_name=tool_name, probe_kind="tool_call",
                    status=status, http_status=http_status, elapsed_ms=elapsed,
                    row_count=row_count, error_class=error_class, error_brief=error_brief,
                )
        deleted = cleanup_old_rows(conn)
    finally:
        conn.close()
    return {
        "ok": ok, "failed": fail, "skipped": skipped,
        "cleaned": deleted, "failures": failures,
    }
