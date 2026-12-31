#!/usr/bin/env python3
"""宏观 MCP 采集入库：JY → Wind → MX 按序降级，写入 MySQL + ClickHouse。

- 不编造数值；单源空结果/报错换下一源。
- 日频 release_date=period_end；月/季无源发布日时用 statutory_rule。
- sch_macro / pipeline MCP_MACRO 调用本脚本。

用法：
  python collect_mcp_macro.py --dry-run
  python collect_mcp_macro.py --days 45
  python collect_mcp_macro.py --since 2026-09-01 --until 2026-10-30
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import sys
from calendar import monthrange
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(HERE))

from core.macro_disclosure import statutory_release_day  # noqa: E402
from core.macro_targets import (  # noqa: E402
    default_lookback_days,
    load_chain,
    load_indicators,
)
from core.mcp_config import load_mcp_servers_merged  # noqa: E402
from core.mcp_http_client import _call_jsonrpc, call_tool_http  # noqa: E402

OUT_DIR = HERE / "raw" / "macro_mcp"
_DATE_RE = re.compile(r"(\d{4})[-/]?(\d{2})[-/]?(\d{2})")


def _parse_day(raw: Any) -> date | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    if isinstance(raw, datetime):
        return raw.date()
    text = str(raw).strip()
    m = _DATE_RE.search(text.replace(".", "-"))
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _month_end(d: date) -> date:
    return date(d.year, d.month, monthrange(d.year, d.month)[1])


def _freq_period_end(d: date, freq: str) -> date:
    if freq == "D":
        return d
    if freq == "Q":
        q = (d.month - 1) // 3 + 1
        last_m = q * 3
        return date(d.year, last_m, monthrange(d.year, last_m)[1])
    return _month_end(d)


def _call_mcp(server: str, tool: str, arguments: dict[str, Any], servers: dict) -> Any:
    if server.startswith("wind-") or server == "mx-ds-mcp":
        return _call_jsonrpc(server, tool, arguments, servers)
    return call_tool_http(server, tool, arguments, servers)


def parse_markdown_table(md: str) -> list[dict[str, str]]:
    lines = [ln.strip() for ln in md.strip().splitlines() if ln.strip().startswith("|")]
    if len(lines) < 3:
        return []
    header = [c.strip() for c in lines[0].split("|")[1:-1]]
    out: list[dict[str, str]] = []
    for ln in lines[2:]:
        cells = [c.strip() for c in ln.split("|")[1:-1]]
        if len(cells) != len(header):
            continue
        out.append(dict(zip(header, cells)))
    return out


def parse_jy(raw: Any) -> list[tuple[date, float]]:
    if not isinstance(raw, dict):
        return []
    points: list[tuple[date, float]] = []
    for item in raw.get("results") or []:
        if not isinstance(item, dict):
            continue
        md = item.get("table_markdown")
        if not isinstance(md, str):
            continue
        for row in parse_markdown_table(md):
            d = _parse_day(row.get("日期") or row.get("date"))
            v = row.get("值") or row.get("value") or row.get("当期值")
            try:
                fv = float(v)
            except (TypeError, ValueError):
                continue
            if d is not None:
                points.append((d, fv))
    return points


def parse_wind(raw: Any) -> list[tuple[date, float]]:
    if not isinstance(raw, dict):
        return []
    metrics = raw.get("metrics") or []
    if not metrics:
        data = raw.get("data")
        if isinstance(data, dict):
            metrics = [data]
        elif isinstance(data, list):
            metrics = data
    points: list[tuple[date, float]] = []
    for m in metrics:
        if not isinstance(m, dict):
            continue
        dates = m.get("date") or m.get("dates") or []
        values = m.get("value") or m.get("values") or []
        if isinstance(dates, list) and isinstance(values, list):
            for d_raw, v_raw in zip(dates, values):
                d = _parse_day(d_raw)
                try:
                    fv = float(v_raw)
                except (TypeError, ValueError):
                    continue
                if d is not None:
                    points.append((d, fv))
    return points


def parse_mx(raw: Any) -> list[tuple[date, float]]:
    """MX 常返回 data[].columns 宽表：前两列标签，其后为日期列。"""
    if isinstance(raw, str):
        # 尝试从文本里抠 | 表
        return parse_jy({"results": [{"table_markdown": raw}]})
    if not isinstance(raw, dict):
        return []
    points: list[tuple[date, float]] = []
    for block in raw.get("data") or []:
        if not isinstance(block, dict):
            continue
        cols = block.get("columns")
        if isinstance(cols, list) and cols and _parse_day(cols[-1]):
            # columns 本身是 [标签..., dates...]，values 在 rows
            date_cols = [(i, _parse_day(c)) for i, c in enumerate(cols)]
            date_cols = [(i, d) for i, d in date_cols if d is not None]
            rows = block.get("rows") or block.get("data") or []
            if not rows and "values" in block:
                rows = [block["values"]]
            for row in rows:
                if not isinstance(row, (list, tuple)):
                    continue
                for i, d in date_cols:
                    if i >= len(row):
                        continue
                    try:
                        points.append((d, float(row[i])))
                    except (TypeError, ValueError):
                        continue
            # 也有「一行指标名 + 日期为列头」且无 rows：columns 即宽表单行
            if not rows and len(date_cols) >= 2:
                # 无法取值则跳过
                pass
        # 若 columns 全是日期字符串且另一字段是序列
        series = block.get("series") or block.get("values")
        if isinstance(series, list) and isinstance(cols, list):
            for c, v in zip(cols, series):
                d = _parse_day(c)
                try:
                    fv = float(v)
                except (TypeError, ValueError):
                    continue
                if d is not None:
                    points.append((d, fv))
    # 宽表：columns 含日期，第一行数据嵌在同一 dict 的非 columns 字段少见；
    # 实测 MX 返回 columns 为日期列表，数值在后续键——兼容「一行转置」
    for block in raw.get("data") or []:
        if not isinstance(block, dict):
            continue
        cols = block.get("columns")
        if not isinstance(cols, list) or len(cols) < 3:
            continue
        # 找任意 list 与 columns 等长的数值行
        for key, val in block.items():
            if key == "columns" or not isinstance(val, list) or len(val) != len(cols):
                continue
            for c, v in zip(cols, val):
                d = _parse_day(c)
                try:
                    fv = float(v)
                except (TypeError, ValueError):
                    continue
                if d is not None:
                    points.append((d, fv))
    return points


def fetch_indicator(
    ind: dict[str, Any],
    start: date,
    end: date,
    servers: dict,
    chain: list[dict[str, str]],
) -> tuple[list[tuple[date, float]], str, list[dict[str, str]]]:
    """返回 (points, source_used, attempts)。"""
    attempts: list[dict[str, str]] = []
    start_s, end_s = start.isoformat(), end.isoformat()
    freq = ind["frequency"]
    freq_cn = {"D": "日", "W": "周", "M": "月", "Q": "季"}.get(freq, "月")

    for step in chain:
        server, tool, src = step["server"], step["tool"], step["source"]
        if server not in servers:
            attempts.append({"source": src, "ok": "0", "reason": "服务未注册"})
            continue
        try:
            if src == "JY":
                q = (
                    f"查询指标 {ind['code']}「{ind['name']}」"
                    f"在 {start_s} 至 {end_s} 期间的{freq_cn}频时间序列，返回日期与数值"
                )
                raw = _call_mcp(server, tool, {"query": q}, servers)
                points = parse_jy(raw)
            elif src == "WIND":
                wcode = ind.get("wind_code") or ""
                if not wcode:
                    attempts.append({"source": src, "ok": "0", "reason": "无 wind_code"})
                    continue
                question = (
                    f"提取指标代码 {wcode} {ind['name']} "
                    f"从{start_s}到{end_s}的{freq_cn}度数据"
                )
                raw = _call_mcp(
                    server,
                    tool,
                    {"question": question, "beginDate": start_s, "endDate": end_s},
                    servers,
                )
                points = parse_wind(raw)
            else:  # MX
                q = (
                    f"{ind.get('mx_query') or ind['name']} "
                    f"{start_s}至{end_s}{freq_cn}度数据"
                )
                raw = _call_mcp(server, tool, {"query": q}, servers)
                points = parse_mx(raw)
        except Exception as exc:  # noqa: BLE001
            attempts.append({"source": src, "ok": "0", "reason": str(exc)[:200]})
            continue

        # 窗口过滤 + 按统计期归一
        cleaned: dict[date, float] = {}
        for d, v in points:
            if d < start or d > end:
                continue
            pe = _freq_period_end(d, freq)
            cleaned[pe] = v
        if not cleaned:
            attempts.append({"source": src, "ok": "0", "reason": "空结果或窗外无点"})
            continue
        attempts.append({"source": src, "ok": "1", "reason": f"{len(cleaned)} points"})
        return sorted(cleaned.items()), src, attempts

    return [], "", attempts


def _release_and_available(period_end: date, freq: str) -> tuple[date, datetime, str]:
    if freq == "D":
        rel = period_end
        src = "mcp"
    else:
        rel = statutory_release_day(period_end, freq)
        src = "statutory_rule"
    avail = datetime(rel.year, rel.month, rel.day, 9, 30, 0)
    return rel, avail, src


def upsert_mysql(rows: list[dict[str, Any]]) -> int:
    import pymysql
    from urllib.parse import unquote, urlparse

    url = os.environ.get("MYSQL_URL") or ""
    if not url:
        raise RuntimeError("需要 MYSQL_URL")
    u = urlparse(url)
    conn = pymysql.connect(
        host=u.hostname or "mysql",
        port=u.port or 3306,
        user=unquote(u.username or "regime"),
        password=unquote(u.password or ""),
        database=(u.path or "/regime").lstrip("/") or "regime",
        charset="utf8mb4",
        autocommit=False,
    )
    sql = (
        "INSERT INTO ods_macro_indicator "
        "(indicator_code, indicator_name, frequency, unit, period_end, release_date, "
        "release_date_source, value, available_at, stat_source, data_class) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'PUBLIC') "
        "ON DUPLICATE KEY UPDATE "
        "indicator_name=VALUES(indicator_name), value=VALUES(value), "
        "release_date=VALUES(release_date), release_date_source=VALUES(release_date_source), "
        "available_at=VALUES(available_at), stat_source=VALUES(stat_source), "
        "unit=VALUES(unit), frequency=VALUES(frequency)"
    )
    n = 0
    try:
        with conn.cursor() as cur:
            for r in rows:
                cur.execute(
                    sql,
                    (
                        r["indicator_code"],
                        r["indicator_name"],
                        r["frequency"],
                        r["unit"] or None,
                        r["period_end"],
                        r["release_date"],
                        r["release_date_source"],
                        r["value"],
                        r["available_at"],
                        r["stat_source"],
                    ),
                )
                n += 1
        conn.commit()
    finally:
        conn.close()
    return n


def insert_clickhouse(rows: list[dict[str, Any]]) -> int:
    if not rows:
        return 0
    from update_orchestrator import ch

    lines = [
        "indicator_code\tindicator_name\tfrequency\tunit\tperiod_end\t"
        "release_date\trelease_date_source\tvalue\tavailable_at\tstat_source\tdata_class"
    ]
    for r in rows:
        lines.append(
            "\t".join([
                r["indicator_code"],
                r["indicator_name"].replace("\t", " "),
                r["frequency"],
                r["unit"] or "",
                r["period_end"].isoformat(),
                r["release_date"].isoformat(),
                r["release_date_source"],
                str(r["value"]),
                r["available_at"].strftime("%Y-%m-%d %H:%M:%S"),
                (r["stat_source"] or "").replace("\t", " "),
                "PUBLIC",
            ])
        )
    body = "\n".join(lines)
    ch(
        "INSERT INTO ods.macro_indicator "
        "(indicator_code, indicator_name, frequency, unit, period_end, release_date, "
        "release_date_source, value, available_at, stat_source, data_class) "
        f"FORMAT TSVWithNames\n{body}"
    )
    return len(rows)


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "indicator_code", "indicator_name", "frequency", "unit", "period_end",
        "release_date", "release_date_source", "value", "stat_source", "mcp_source",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({
                **r,
                "period_end": r["period_end"].isoformat(),
                "release_date": r["release_date"].isoformat(),
            })


def main() -> int:
    ap = argparse.ArgumentParser(description="宏观 MCP 采集入库 JY→Wind→MX")
    ap.add_argument("--days", type=int, default=0, help="回看天数（默认读配置）")
    ap.add_argument("--since", help="起始日 YYYY-MM-DD")
    ap.add_argument("--until", help="截止日 YYYY-MM-DD")
    ap.add_argument("--codes", help="逗号分隔指标代码，默认全部")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--skip-ch", action="store_true", help="只写 MySQL")
    args = ap.parse_args()

    today = date.today()
    end = _parse_day(args.until) or today
    if args.since:
        start = _parse_day(args.since)
        if not start:
            raise SystemExit("--since 非法")
    else:
        days = args.days or default_lookback_days()
        start = end - timedelta(days=days)

    indicators = load_indicators()
    if args.codes:
        want = {c.strip() for c in args.codes.split(",") if c.strip()}
        indicators = [i for i in indicators if i["code"] in want]
    chain = load_chain()
    servers = load_mcp_servers_merged()
    print(f"[info] window {start}~{end} indicators={len(indicators)} "
          f"chain={[c['source'] for c in chain]}")

    all_rows: list[dict[str, Any]] = []
    failed: list[str] = []
    for ind in indicators:
        points, src, attempts = fetch_indicator(ind, start, end, servers, chain)
        detail = "; ".join(f"{a['source']}={'ok' if a['ok']=='1' else a['reason']}" for a in attempts)
        if not points:
            print(f"[fail] {ind['code']} {detail}")
            failed.append(ind["code"])
            continue
        print(f"[ok] {ind['code']} source={src} n={len(points)} {detail}")
        for pe, val in points:
            rel, avail, rel_src = _release_and_available(pe, ind["frequency"])
            all_rows.append({
                "indicator_code": ind["code"],
                "indicator_name": ind["name"],
                "frequency": ind["frequency"],
                "unit": ind["unit"],
                "period_end": pe,
                "release_date": rel,
                "release_date_source": rel_src,
                "value": val,
                "available_at": avail,
                "stat_source": ind["stat_source"] or src,
                "mcp_source": src,
            })

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    csv_path = OUT_DIR / f"macro_mcp_{stamp}.csv"
    write_csv(csv_path, all_rows)
    print(f"[info] wrote {csv_path} rows={len(all_rows)}")

    if args.dry_run:
        print("[dry] skip DB write")
        return 1 if failed and not all_rows else 0

    n_my = upsert_mysql(all_rows)
    print(f"[ok] MySQL upsert {n_my}")
    if not args.skip_ch:
        try:
            n_ch = insert_clickhouse(all_rows)
            print(f"[ok] ClickHouse insert {n_ch}")
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] ClickHouse insert skip: {exc}")

    if failed and not all_rows:
        return 1
    if failed:
        print(f"[warn] partial fail codes={failed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
