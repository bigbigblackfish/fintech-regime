"""业务运行域日志（B）：按日事件索引 + 可选 MinIO 分段明细。

写入策略 fail-open：任何异常只打 logging，不抛给主链。
优先级：先写 MySQL 索引行，再尝试 MinIO；MinIO 失败不影响已写入的索引。
MinIO 明细：`logs/{date}/{domain}/{trace}/{seq:06d}.json`（只 put，不整文件读改写）。
禁止写入口令、Token、整表 CSV、新闻 HTML 正文。
"""
from __future__ import annotations

import io
import json
import logging
import os
import re
import threading
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import unquote, urlparse

try:
    from zoneinfo import ZoneInfo

    _SH = ZoneInfo("Asia/Shanghai")
except Exception:  # noqa: BLE001 — 无 tzdata 时退回固定东八区
    _SH = timezone(timedelta(hours=8))

_log = logging.getLogger("run_log")
_LEVELS = frozenset({"DEBUG", "INFO", "WARN", "ERROR"})
_DOMAINS = frozenset({"ingestion", "gyzq", "feature", "alert", "web", "system"})
_PHASE_RE = re.compile(r"^[a-zA-Z0-9_]{1,32}$")
_TRACE_RE = re.compile(r"^[a-zA-Z0-9_.-]{4,64}$")
_MSG_MAX = 300
_BUCKET = "regime-raw"
_LOCK = threading.Lock()
_SEQ_CACHE: dict[str, int] = {}


def current_trace_id() -> str | None:
    """子进程可通过 REGIME_JOB_ID / REGIME_TRACE_ID 继承作业关联。"""
    for key in ("REGIME_JOB_ID", "REGIME_TRACE_ID"):
        val = (os.getenv(key) or "").strip()
        if val and _TRACE_RE.match(val):
            return val
    return None


def shanghai_log_date(when: datetime | None = None) -> date:
    now = when or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(_SH).date()


def _clip(message: str) -> str:
    text = " ".join(str(message or "").split())
    if len(text) <= _MSG_MAX:
        return text
    return text[: _MSG_MAX - 1] + "…"


def _validate(domain: str, level: str, phase: str, trace_id: str) -> None:
    if domain not in _DOMAINS:
        raise ValueError(f"非法 domain: {domain}")
    if level not in _LEVELS:
        raise ValueError(f"非法 level: {level}")
    if not _PHASE_RE.match(phase or ""):
        raise ValueError(f"非法 phase: {phase}")
    if not _TRACE_RE.match(trace_id or ""):
        raise ValueError(f"非法 trace_id: {trace_id}")


def _mysql_url() -> str:
    return os.getenv(
        "MYSQL_URL",
        "mysql://{user}:{password}@{host}:{port}/{db}".format(
            user=os.getenv("MYSQL_USER", "regime"),
            password=os.getenv("MYSQL_PASSWORD", ""),
            host=os.getenv("MYSQL_HOST", "mysql"),
            port=os.getenv("MYSQL_PORT", "3306"),
            db=os.getenv("MYSQL_DATABASE", "regime"),
        ),
    )


def _connect():
    import pymysql

    u = urlparse(_mysql_url())
    return pymysql.connect(
        host=u.hostname or "mysql",
        port=u.port or 3306,
        user=unquote(u.username or "regime"),
        password=unquote(u.password or ""),
        database=(u.path or "/regime").lstrip("/") or "regime",
        charset="utf8mb4",
        connect_timeout=5,
        autocommit=False,
    )


def _next_seq(cur, trace_id: str) -> int:
    with _LOCK:
        cached = _SEQ_CACHE.get(trace_id)
        if cached is not None:
            seq = cached + 1
            _SEQ_CACHE[trace_id] = seq
            return seq
    cur.execute(
        "SELECT COALESCE(MAX(seq), 0) FROM ingestion_update_log_event WHERE trace_id=%s",
        (trace_id,),
    )
    row = cur.fetchone()
    seq = int(row[0] or 0) + 1
    with _LOCK:
        _SEQ_CACHE[trace_id] = max(_SEQ_CACHE.get(trace_id, 0), seq)
    return seq


def _detail_object_key(log_date: date, domain: str, trace_id: str, seq: int) -> str:
    """每条事件一个对象，避免整文件读改写。"""
    return f"logs/{log_date.isoformat()}/{domain}/{trace_id}/{seq:06d}.json"


def _minio_put_event(object_key: str, line: str) -> str | None:
    """写入单事件对象。只 put，不做 get+rewrite。失败返回 None。"""
    try:
        from minio import Minio
    except Exception:  # noqa: BLE001
        return None
    endpoint = os.getenv("MINIO_ENDPOINT", "minio:9000")
    user = os.getenv("MINIO_USER", "")
    password = os.getenv("MINIO_PASSWORD", "")
    if not user or not password:
        return None
    try:
        client = Minio(endpoint, access_key=user, secret_key=password, secure=False)
        if not client.bucket_exists(_BUCKET):
            client.make_bucket(_BUCKET)
        payload = (line + "\n").encode("utf-8")
        client.put_object(
            _BUCKET,
            object_key,
            io.BytesIO(payload),
            length=len(payload),
            content_type="application/json",
        )
        return object_key
    except Exception as exc:  # noqa: BLE001
        _log.warning("MinIO put failed: %s", exc)
        return None


# 兼容旧名：测试与调用方可继续 patch `_minio_append`
def _minio_append(object_key: str, line: str) -> str | None:
    return _minio_put_event(object_key, line)


def emit(
    domain: str,
    level: str,
    phase: str,
    message: str,
    *,
    trace_id: str | None = None,
    source: str | None = None,
    actor: str | None = None,
    batch_id: str | None = None,
    pipeline: str | None = None,
    schedule_id: str | None = None,
    status: str | None = None,
    detail: dict[str, Any] | None = None,
    write_minio: bool = True,
) -> int | None:
    """追加一条事件，返回 seq；失败返回 None（fail-open）。"""
    tid = (trace_id or "").strip() or f"orphan-{datetime.now().strftime('%Y%m%d%H%M%S')}"
    try:
        _validate(domain, level, phase, tid)
        msg = _clip(message)
    except Exception as exc:  # noqa: BLE001
        _log.warning("validate failed: %s", exc)
        return None

    log_date = shanghai_log_date()
    seq: int | None = None
    detail_ref: str | None = None
    conn = None
    try:
        conn = _connect()
        with conn.cursor() as cur:
            for _ in range(3):
                seq = _next_seq(cur, tid)
                detail_ref = (
                    _detail_object_key(log_date, domain, tid, seq) if write_minio else None
                )
                try:
                    cur.execute(
                        "INSERT INTO ingestion_update_log_event "
                        "(log_date, domain, trace_id, seq, ts, level, phase, source, actor, "
                        " message, detail_ref, batch_id) "
                        "VALUES (%s,%s,%s,%s,NOW(3),%s,%s,%s,%s,%s,%s,%s)",
                        (
                            log_date.isoformat(),
                            domain,
                            tid,
                            seq,
                            level,
                            phase,
                            (source or "")[:64] or None,
                            (actor or "")[:64] or None,
                            msg,
                            detail_ref,
                            (batch_id or "")[:40] or None,
                        ),
                    )
                    break
                except Exception as dup:  # noqa: BLE001 — 并发 seq 冲突时重试
                    if "uk_trace_seq" not in str(dup).lower() and "Duplicate" not in str(dup):
                        raise
                    with _LOCK:
                        _SEQ_CACHE[tid] = max(_SEQ_CACHE.get(tid, 0), seq)
            else:
                raise RuntimeError("无法分配 seq")

            err_inc = 1 if level == "ERROR" else 0
            summary = msg[:500]
            cur.execute(
                "INSERT INTO ingestion_update_log_day "
                "(log_date, domain, trace_id, pipeline, schedule_id, actor, status, "
                " event_count, error_count, first_ts, last_ts, summary) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,1,%s,NOW(3),NOW(3),%s) "
                "ON DUPLICATE KEY UPDATE "
                " pipeline=COALESCE(VALUES(pipeline), pipeline), "
                " schedule_id=COALESCE(VALUES(schedule_id), schedule_id), "
                " actor=COALESCE(VALUES(actor), actor), "
                " status=COALESCE(VALUES(status), status), "
                " event_count=event_count+1, "
                " error_count=error_count+VALUES(error_count), "
                " last_ts=NOW(3), "
                " summary=VALUES(summary)",
                (
                    log_date.isoformat(),
                    domain,
                    tid,
                    (pipeline or "")[:48] or None,
                    (schedule_id or "")[:48] or None,
                    (actor or "")[:64] or None,
                    (status or "")[:16] or None,
                    err_inc,
                    summary,
                ),
            )
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        if conn is not None:
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001
                pass
        _log.warning("MySQL emit failed: %s", exc)
        return None
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

    if write_minio and seq is not None and detail_ref:
        payload = {
            "log_date": log_date.isoformat(),
            "domain": domain,
            "trace_id": tid,
            "seq": seq,
            "level": level,
            "phase": phase,
            "source": source,
            "actor": actor,
            "message": msg,
            "batch_id": batch_id,
            "detail": detail or {},
        }
        _minio_put_event(detail_ref, json.dumps(payload, ensure_ascii=False))
    return seq


def list_day(
    log_date: date | str,
    *,
    domain: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    limit = min(max(int(limit), 1), 500)
    day = str(log_date)
    conn = _connect()
    try:
        import pymysql.cursors

        with conn.cursor(pymysql.cursors.DictCursor) as cur:
            if domain:
                cur.execute(
                    "SELECT log_date, domain, trace_id, pipeline, schedule_id, actor, status, "
                    "event_count, error_count, first_ts, last_ts, summary "
                    "FROM ingestion_update_log_day "
                    "WHERE log_date=%s AND domain=%s "
                    "ORDER BY last_ts DESC LIMIT %s",
                    (day, domain, limit),
                )
            else:
                cur.execute(
                    "SELECT log_date, domain, trace_id, pipeline, schedule_id, actor, status, "
                    "event_count, error_count, first_ts, last_ts, summary "
                    "FROM ingestion_update_log_day "
                    "WHERE log_date=%s "
                    "ORDER BY last_ts DESC LIMIT %s",
                    (day, limit),
                )
            rows = list(cur.fetchall())
            for row in rows:
                if isinstance(row.get("log_date"), date):
                    row["log_date"] = row["log_date"].isoformat()
                for key in ("first_ts", "last_ts"):
                    val = row.get(key)
                    if hasattr(val, "isoformat"):
                        row[key] = val.isoformat(sep=" ")
            return rows
    finally:
        conn.close()


def list_events(trace_id: str, *, limit: int = 500) -> list[dict[str, Any]]:
    if not _TRACE_RE.match(trace_id or ""):
        raise ValueError("非法 trace_id")
    limit = min(max(int(limit), 1), 2000)
    conn = _connect()
    try:
        import pymysql.cursors

        with conn.cursor(pymysql.cursors.DictCursor) as cur:
            cur.execute(
                "SELECT log_date, domain, trace_id, seq, ts, level, phase, source, actor, "
                "message, detail_ref, batch_id "
                "FROM ingestion_update_log_event WHERE trace_id=%s "
                "ORDER BY seq ASC LIMIT %s",
                (trace_id, limit),
            )
            rows = list(cur.fetchall())
            for row in rows:
                if isinstance(row.get("log_date"), date):
                    row["log_date"] = row["log_date"].isoformat()
                if hasattr(row.get("ts"), "isoformat"):
                    row["ts"] = row["ts"].isoformat(sep=" ")
            return rows
    finally:
        conn.close()


def purge_older_than(
    *,
    mysql_days: int = 90,
    dry_run: bool = True,
) -> dict[str, Any]:
    """清理 MySQL 索引。MinIO 对象由独立脚本按前缀删除。"""
    mysql_days = max(1, int(mysql_days))
    cutoff = shanghai_log_date() - timedelta(days=mysql_days)
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM ingestion_update_log_event WHERE log_date < %s",
                (cutoff.isoformat(),),
            )
            event_n = int(cur.fetchone()[0])
            cur.execute(
                "SELECT COUNT(*) FROM ingestion_update_log_day WHERE log_date < %s",
                (cutoff.isoformat(),),
            )
            day_n = int(cur.fetchone()[0])
            if not dry_run:
                cur.execute(
                    "DELETE FROM ingestion_update_log_event WHERE log_date < %s",
                    (cutoff.isoformat(),),
                )
                cur.execute(
                    "DELETE FROM ingestion_update_log_day WHERE log_date < %s",
                    (cutoff.isoformat(),),
                )
                conn.commit()
        return {
            "cutoff": cutoff.isoformat(),
            "dry_run": dry_run,
            "events": event_n,
            "days": day_n,
        }
    finally:
        conn.close()
