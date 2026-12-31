"""任务一 · 增量更新与调度元数据（MySQL ingestion_* 表）。"""
from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Any
from urllib.parse import unquote, urlparse

_JOB_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{8,40}$")
_SCHEDULE_RE = re.compile(r"^[a-zA-Z0-9_]{4,48}$")
_PIPELINE = frozenset({
    "INCREMENTAL", "FULL", "MCP_CROSSASSET", "MCP_CROSSASSET_BACKFILL", "MCP_UNSTRUCT",
    "MCP_UNIVERSE", "MCP_SW_INDEX",
    "MCP_MACRO",
    # 个股资金流：只补已跟踪代码的 Gangtise fund_flow，不扩到全市场。
    "MCP_FUND_FLOW",
    "ETL_LOAD", "QUALITY", "WATERMARK_SYNC",
    # 备链路每日补缺（backup_runner 七步编排）。纯加法扩展，主链既有类型不变。
    "BACKUP_DAILY",
    # 一屏公开序列增量。不覆盖正式代码，也不进入主链 ETL。
    "LITE_BOARD",
    # 每晚日报。只读水位和模型截止日，不改行情。
    "DAILY_REPORT",
    # MCP 链路健康检查（docs/35）：initialize 握手探测，每周节流，不写业务数据集。
    "MCP_HEALTH",
})


def connect_mysql(url: str):
    import pymysql

    u = urlparse(url)
    return pymysql.connect(
        host=u.hostname or "mysql",
        port=u.port or 3306,
        user=unquote(u.username or "regime"),
        password=unquote(u.password or ""),
        database=(u.path or "/regime").lstrip("/") or "regime",
        charset="utf8mb4",
        connect_timeout=8,
        autocommit=False,
    )


def list_watermarks(conn) -> list[dict[str, Any]]:
    import pymysql.cursors

    with conn.cursor(pymysql.cursors.DictCursor) as cur:
        cur.execute(
            "SELECT dataset, target, last_period_end, last_run_at, row_count, status, note "
            "FROM ingestion_watermark ORDER BY FIELD(status,'OK','STALE','EMPTY_BY_DESIGN','FAILED'), dataset"
        )
        return list(cur.fetchall())


def list_schedules(conn) -> list[dict[str, Any]]:
    import pymysql.cursors

    with conn.cursor(pymysql.cursors.DictCursor) as cur:
        cur.execute(
            "SELECT schedule_id, dataset, freq, run_at, depends_on, slo_lag_days, enabled, note "
            "FROM ingestion_schedule ORDER BY schedule_id"
        )
        return list(cur.fetchall())


def list_schedule_duration_stats(conn, *, lookback_days: int = 30) -> list[dict[str, Any]]:
    """近 N 天成功作业的时长统计，供调度冲突预估。"""
    import pymysql.cursors

    days = min(max(int(lookback_days), 1), 90)
    with conn.cursor(pymysql.cursors.DictCursor) as cur:
        cur.execute(
            "SELECT schedule_id, "
            "COUNT(*) AS samples, "
            "AVG(TIMESTAMPDIFF(SECOND, started_at, finished_at)) AS avg_sec, "
            "AVG(TIMESTAMPDIFF(SECOND, started_at, finished_at)) * 1.25 AS p90_sec "
            "FROM ingestion_job "
            "WHERE status='SUCCEEDED' "
            "AND schedule_id IS NOT NULL AND schedule_id <> '' "
            "AND started_at IS NOT NULL AND finished_at IS NOT NULL "
            "AND finished_at >= DATE_SUB(NOW(), INTERVAL %s DAY) "
            "AND TIMESTAMPDIFF(SECOND, started_at, finished_at) BETWEEN 1 AND 10800 "
            "GROUP BY schedule_id",
            (days,),
        )
        return list(cur.fetchall())


def update_schedule(
    conn,
    schedule_id: str,
    *,
    run_at: str | None = None,
    enabled: bool | None = None,
    note: str | None = None,
    operator: str = "api",
) -> dict[str, Any]:
    """更新调度计划的 run_at / enabled / note。"""
    from core.schedule_planning import validate_run_at

    if not _SCHEDULE_RE.match(schedule_id):
        raise ValueError("非法 schedule_id")
    if run_at is None and enabled is None and note is None:
        raise ValueError("至少提供 run_at、enabled 或 note 之一")

    fields: list[str] = []
    args: list[Any] = []
    if run_at is not None:
        fields.append("run_at=%s")
        args.append(validate_run_at(run_at))
    if enabled is not None:
        fields.append("enabled=%s")
        args.append(1 if enabled else 0)
    if note is not None:
        text = str(note).strip()
        if len(text) > 255:
            raise ValueError("note 过长")
        fields.append("note=%s")
        args.append(text or None)

    import pymysql.cursors

    with conn.cursor(pymysql.cursors.DictCursor) as cur:
        cur.execute(
            "SELECT schedule_id, dataset, freq, run_at, depends_on, slo_lag_days, enabled, note "
            "FROM ingestion_schedule WHERE schedule_id=%s",
            (schedule_id,),
        )
        before = cur.fetchone()
        if not before:
            raise LookupError(f"未知 schedule_id: {schedule_id}")
        args.append(schedule_id)
        cur.execute(
            f"UPDATE ingestion_schedule SET {', '.join(fields)} WHERE schedule_id=%s",
            tuple(args),
        )
        if cur.rowcount < 1:
            # 值未变也算成功
            pass
        cur.execute(
            "SELECT schedule_id, dataset, freq, run_at, depends_on, slo_lag_days, enabled, note "
            "FROM ingestion_schedule WHERE schedule_id=%s",
            (schedule_id,),
        )
        after = cur.fetchone()
    conn.commit()
    try:
        from core.run_log import emit

        emit(
            "ingestion",
            "INFO",
            "schedule_update",
            f"更新调度 {schedule_id}",
            actor=(operator or "api")[:64],
            schedule_id=schedule_id,
            write_minio=False,
            detail={
                "before_run_at": before.get("run_at"),
                "after_run_at": after.get("run_at") if after else None,
                "before_enabled": before.get("enabled"),
                "after_enabled": after.get("enabled") if after else None,
            },
        )
    except Exception:  # noqa: BLE001 — fail-open
        pass
    return after or before


def plan_schedules(conn) -> dict[str, Any]:
    """列表 + 时长预估 + 冲突检测。"""
    from core.schedule_planning import (
        detect_conflicts,
        duration_from_history,
        estimate_for_schedules,
    )

    raw = list_schedules(conn)
    try:
        stats = list_schedule_duration_stats(conn)
    except Exception:  # noqa: BLE001 — 统计失败时退回默认时长
        stats = []
    hist = duration_from_history(stats)
    items = estimate_for_schedules(raw, hist)
    conflicts = detect_conflicts(items)
    hard = sum(1 for c in conflicts if c.get("severity") == "hard")
    return {
        "items": items,
        "conflicts": conflicts,
        "conflict_summary": {
            "hard": hard,
            "soft": len(conflicts) - hard,
            "total": len(conflicts),
        },
    }


def list_batches(conn, limit: int = 30) -> list[dict[str, Any]]:
    import pymysql.cursors

    limit = min(max(int(limit), 1), 200)
    with conn.cursor(pymysql.cursors.DictCursor) as cur:
        cur.execute(
            "SELECT batch_id, started_at, finished_at, mode, status, operator, trigger_src, "
            "rows_in, rows_written, message FROM ingestion_batch ORDER BY started_at DESC LIMIT %s",
            (limit,),
        )
        return list(cur.fetchall())


def list_jobs(conn, limit: int = 30) -> list[dict[str, Any]]:
    import pymysql.cursors

    limit = min(max(int(limit), 1), 200)
    with conn.cursor(pymysql.cursors.DictCursor) as cur:
        cur.execute(
            "SELECT job_id, schedule_id, pipeline, status, created_at, started_at, finished_at, "
            "operator, trigger_src, batch_id, message FROM ingestion_job "
            "ORDER BY created_at DESC LIMIT %s",
            (limit,),
        )
        return list(cur.fetchall())


def enqueue_job(
    conn,
    *,
    pipeline: str,
    operator: str,
    trigger_src: str,
    schedule_id: str | None = None,
) -> str:
    if pipeline not in _PIPELINE:
        raise ValueError(f"非法 pipeline: {pipeline}")
    if schedule_id and not _SCHEDULE_RE.match(schedule_id):
        raise ValueError("非法 schedule_id")
    job_id = f"{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:8]}"
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO ingestion_job "
            "(job_id, schedule_id, pipeline, status, created_at, operator, trigger_src) "
            "VALUES (%s, %s, %s, 'QUEUED', NOW(), %s, %s)",
            (job_id, schedule_id, pipeline, operator[:64], trigger_src[:32]),
        )
    conn.commit()
    try:
        from core.run_log import emit

        emit(
            "ingestion",
            "INFO",
            "enqueue",
            f"入队 {pipeline}",
            trace_id=job_id,
            actor=operator[:64],
            pipeline=pipeline,
            schedule_id=schedule_id,
            status="QUEUED",
            write_minio=False,
        )
    except Exception:  # noqa: BLE001 — fail-open
        pass
    return job_id


def claim_next_job(conn) -> dict[str, Any] | None:
    import pymysql.cursors

    conn.begin()
    try:
        with conn.cursor(pymysql.cursors.DictCursor) as cur:
            cur.execute(
                "SELECT job_id, schedule_id, pipeline, operator, trigger_src FROM ingestion_job "
                "WHERE status='QUEUED' ORDER BY created_at ASC LIMIT 1 FOR UPDATE"
            )
            row = cur.fetchone()
            if not row:
                conn.commit()
                return None
            cur.execute(
                "UPDATE ingestion_job SET status='RUNNING', started_at=NOW() "
                "WHERE job_id=%s AND status='QUEUED'",
                (row["job_id"],),
            )
            if cur.rowcount != 1:
                conn.commit()
                return None
        conn.commit()
        try:
            from core.run_log import emit

            emit(
                "ingestion",
                "INFO",
                "claim",
                f"认领 {row.get('pipeline')}",
                trace_id=row["job_id"],
                actor=(row.get("operator") or "runner")[:64],
                pipeline=row.get("pipeline"),
                schedule_id=row.get("schedule_id"),
                status="RUNNING",
                write_minio=False,
            )
        except Exception:  # noqa: BLE001
            pass
        return row
    except Exception:
        conn.rollback()
        raise


def finish_job(conn, job_id: str, status: str, *, batch_id: str | None = None, message: str = "") -> None:
    if not _JOB_ID_RE.match(job_id):
        raise ValueError("非法 job_id")
    if status not in ("SUCCEEDED", "FAILED", "CANCELLED"):
        raise ValueError("非法 status")
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE ingestion_job SET status=%s, finished_at=NOW(), batch_id=%s, message=%s WHERE job_id=%s",
            (status, batch_id, message[:4000], job_id),
        )
    conn.commit()
    try:
        from core.run_log import emit

        level = "ERROR" if status == "FAILED" else "INFO"
        emit(
            "ingestion",
            level,
            "finish",
            (message or status)[:300],
            trace_id=job_id,
            batch_id=batch_id,
            status=status,
            write_minio=False,
        )
    except Exception:  # noqa: BLE001
        pass


def reap_orphan_running_jobs(
    conn,
    *,
    operator: str = "runner",
    message: str = "",
    older_than_minutes: int | None = None,
) -> list[str]:
    """收尾失去 worker 的 RUNNING 作业。

    单实例 ingestion-worker 重启后，上一进程认领的 RUNNING 不会自己恢复。
    启动时调用：把这些作业标为 CANCELLED，并写 phase=orphan 事件。
    older_than_minutes 为空时收全部 RUNNING；否则只收启动超过该分钟数的。
    """
    note = (
        message
        or "worker 重启或超时：原执行进程已不在，作业标为孤儿并中断，可重新启动"
    ).strip()[:4000]
    with conn.cursor() as cur:
        if older_than_minutes is None:
            cur.execute(
                "SELECT job_id, pipeline, schedule_id, operator FROM ingestion_job "
                "WHERE status='RUNNING' ORDER BY started_at ASC"
            )
        else:
            mins = max(1, int(older_than_minutes))
            cur.execute(
                "SELECT job_id, pipeline, schedule_id, operator FROM ingestion_job "
                "WHERE status='RUNNING' AND started_at < NOW() - INTERVAL %s MINUTE "
                "ORDER BY started_at ASC",
                (mins,),
            )
        rows = list(cur.fetchall())
        if not rows:
            return []
        ids = [r[0] for r in rows]
        cur.executemany(
            "UPDATE ingestion_job SET status='CANCELLED', finished_at=NOW(), message=%s "
            "WHERE job_id=%s AND status='RUNNING'",
            [(note, jid) for jid in ids],
        )
    conn.commit()
    try:
        from core.run_log import emit

        for job_id, pipeline, schedule_id, job_operator in rows:
            emit(
                "ingestion",
                "WARN",
                "orphan",
                note[:300],
                trace_id=job_id,
                actor=(operator or job_operator or "runner")[:64],
                pipeline=pipeline,
                schedule_id=schedule_id,
                status="CANCELLED",
                write_minio=False,
            )
    except Exception:  # noqa: BLE001
        pass
    return ids


def cancel_open_jobs(
    conn,
    *,
    schedule_id: str | None = None,
    job_id: str | None = None,
    message: str = "",
    operator: str = "web-ui",
) -> list[str]:
    """把排队中或执行中的作业标为 CANCELLED，解除页面卡死。不杀已退出的子进程。"""
    if job_id and not _JOB_ID_RE.match(job_id):
        raise ValueError("非法 job_id")
    if schedule_id and not _SCHEDULE_RE.match(schedule_id):
        raise ValueError("非法 schedule_id")
    if not job_id and not schedule_id:
        raise ValueError("需要 job_id 或 schedule_id")
    note = (message or f"由 {operator[:64]} 手工中断，可重新启动").strip()[:4000]
    with conn.cursor() as cur:
        if job_id:
            cur.execute(
                "SELECT job_id FROM ingestion_job "
                "WHERE job_id=%s AND status IN ('QUEUED','RUNNING')",
                (job_id,),
            )
        else:
            cur.execute(
                "SELECT job_id FROM ingestion_job "
                "WHERE schedule_id=%s AND status IN ('QUEUED','RUNNING') "
                "ORDER BY created_at DESC",
                (schedule_id,),
            )
        ids = [row[0] for row in cur.fetchall()]
        if not ids:
            return []
        cur.executemany(
            "UPDATE ingestion_job SET status='CANCELLED', finished_at=NOW(), message=%s "
            "WHERE job_id=%s AND status IN ('QUEUED','RUNNING')",
            [(note, jid) for jid in ids],
        )
    conn.commit()
    try:
        from core.run_log import emit

        for jid in ids:
            emit(
                "ingestion",
                "WARN",
                "cancel",
                note[:300],
                trace_id=jid,
                actor=operator[:64],
                status="CANCELLED",
                write_minio=False,
            )
    except Exception:  # noqa: BLE001
        pass
    return ids
