#!/usr/bin/env python3
"""消费 ingestion_job 队列 + 按 ingestion_schedule 投递定时任务。"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "packages" / "core"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from ingestion import (  # noqa: E402
    claim_next_job,
    connect_mysql,
    enqueue_job,
    finish_job,
    list_schedules,
    reap_orphan_running_jobs,
)
from history_window import history_start  # noqa: E402
from ingestion_gap import (  # noqa: E402
    as_date,
    build_report,
    merge_plans,
    missed_schedules,
    plan_fills,
    status_write,
)
from mcp_scheduler import SCHEDULE_PIPELINE  # noqa: E402
from pipeline_task1 import run_pipeline  # noqa: E402
from update_orchestrator import ENV  # noqa: E402

TZ = ZoneInfo(os.environ.get("INGESTION_TZ", "Asia/Shanghai"))
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
    stream=sys.stdout,
)
log = logging.getLogger("ingestion_runner")
# 缺口扫描会打 ClickHouse。队列循环是 60 秒，探测不用每次都做。
_PROBE_EVERY = 600
_probe_at = 0.0
_probes: dict = {}
_probe_errors: set[str] = set()

# 主链采集类 job 失败 → 自动投递备链补缺（docs/17 §4.2「MCP 批次失败时立即执行」
# 的落地）。只挂备链真实能补的采集类 pipeline；ETL/质量/水位失败备链帮不上，不触发。
HOOK_TRIGGER_PIPELINES = frozenset({
    "MCP_UNIVERSE", "MCP_CROSSASSET", "MCP_UNSTRUCT", "MCP_MACRO",
})
# 去重窗口：已有排队/运行中的备链 job，或 3 小时内刚投递过，就不再重复投递。
HOOK_COOLDOWN = "3 HOUR"


def _backup_pending_or_recent(conn) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM ingestion_job WHERE pipeline='BACKUP_DAILY' "
            f"AND (status IN ('QUEUED','RUNNING') OR created_at > NOW() - INTERVAL {HOOK_COOLDOWN}) "
            "LIMIT 1",
        )
        return cur.fetchone() is not None


def maybe_enqueue_backup(conn, failed_pipeline: str) -> str | None:
    """主链采集失败的事件驱动补位。返回新 job_id；不触发时返回 None。

    不会从 BACKUP_DAILY 自身的失败再投递（不在 HOOK_TRIGGER_PIPELINES 里），
    因此不存在自激循环。
    """
    if failed_pipeline not in HOOK_TRIGGER_PIPELINES:
        return None
    if _backup_pending_or_recent(conn):
        return None
    return enqueue_job(
        conn,
        pipeline="BACKUP_DAILY",
        operator="scheduler",
        trigger_src="auto-backfill",
    )


def _mysql_url() -> str:
    if os.environ.get("MYSQL_URL"):
        return os.environ["MYSQL_URL"]
    user = ENV.get("MYSQL_USER", "regime")
    pwd = ENV.get("MYSQL_PASSWORD", "")
    return f"mysql://{user}:{pwd}@127.0.0.1:3306/regime"


def schedule_due(run_at: str, freq: str, now: datetime) -> bool:
    run_at = run_at.strip()
    if "30 分钟" in run_at or run_at.startswith("每"):
        return now.minute in (0, 30)
    if ":" in run_at:
        hh, mm = run_at.split(":", 1)
        return now.hour == int(hh) and now.minute == int(mm[:2])
    return False


def _recent_job(conn, schedule_id: str) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM ingestion_job WHERE schedule_id=%s "
            "AND created_at > NOW() - INTERVAL 55 MINUTE LIMIT 1",
            (schedule_id,),
        )
        return cur.fetchone() is not None


def tick_schedules(conn) -> int:
    now = datetime.now(TZ)
    n = 0
    for sch in list_schedules(conn):
        if not sch.get("enabled"):
            continue
        if not schedule_due(str(sch["run_at"]), str(sch["freq"]), now):
            continue
        sid = sch["schedule_id"]
        if _recent_job(conn, sid):
            continue
        pipe = SCHEDULE_PIPELINE.get(sid, "INCREMENTAL")
        enqueue_job(
            conn,
            pipeline=pipe,
            operator="scheduler",
            trigger_src="cron",
            schedule_id=sid,
        )
        n += 1
    return n


def _mysql_dates(conn) -> tuple[dict, set[str], int]:
    queries = {
        "news": "SELECT DATE(MAX(available_at)) FROM ods_news WHERE channel IN ('news','hot_topic')",
        "social": "SELECT DATE(MAX(available_at)) FROM ods_news WHERE channel='social'",
        "macro": "SELECT MAX(period_end) FROM ods_macro_indicator",
        "fund_flow": "SELECT MAX(trade_date) FROM ods_fund_flow_daily",
    }
    found: dict = {}
    errors: set[str] = set()
    symbols = None
    for key, sql in queries.items():
        try:
            with conn.cursor() as cur:
                cur.execute(sql)
                row = cur.fetchone()
            found[key] = as_date(row[0] if row else None)
        except Exception as exc:  # noqa: BLE001
            errors.add(key)
            log.warning("读取 %s 失败: %s", key, exc)
            conn.rollback()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM dim_instrument WHERE asset_type='EQUITY'")
            row = cur.fetchone()
        symbols = int(row[0] or 0) if row else 0
    except Exception as exc:  # noqa: BLE001
        log.warning("读取股票清单失败: %s", exc)
        conn.rollback()
    return found, errors, symbols


def _ch_dates() -> tuple[dict, set[str]]:
    from update_orchestrator import ch

    floor = history_start(datetime.now(TZ).date()).isoformat()
    queries = {
        "equity": (
            "SELECT toString(max(trade_date)) FROM ods.market_bar "
            f"WHERE is_real=1 AND asset_type='EQUITY' AND trade_date >= '{floor}'"
        ),
        "cross": (
            "SELECT toString(min(latest)) FROM ("
            "SELECT max(trade_date) AS latest FROM ods.market_bar "
            "WHERE is_real=1 AND asset_type IN ('BOND','COMMODITY','FX') "
            "AND NOT startsWith(symbol, 'LITE:') "
            f"AND trade_date >= '{floor}' GROUP BY symbol)"
        ),
        "index": (
            "SELECT toString(max(trade_date)) FROM ods.market_bar "
            "WHERE is_real=1 AND asset_type='INDEX' AND NOT startsWith(symbol, 'LITE:') "
            f"AND trade_date >= '{floor}'"
        ),
    }
    found: dict = {}
    errors: set[str] = set()
    for key, sql in queries.items():
        try:
            found[key] = as_date(ch(sql).split("\t", 1)[0])
        except Exception as exc:  # noqa: BLE001
            errors.add(key)
            log.warning("读取行情 %s 失败: %s", key, exc)
    return found, errors


def _refresh_probes(conn) -> None:
    global _probe_at, _probes, _probe_errors
    now_mono = time.monotonic()
    if _probes and now_mono - _probe_at < _PROBE_EVERY:
        return
    mysql_found, mysql_errors, symbols = _mysql_dates(conn)
    ch_found, ch_errors = _ch_dates()
    _probes = {**mysql_found, **ch_found}
    if symbols is not None:
        _probes["equity_symbols"] = symbols
    _probe_errors = mysql_errors | ch_errors
    _probe_at = now_mono


def _watermark_state(conn):
    import pymysql.cursors

    with conn.cursor(pymysql.cursors.DictCursor) as cur:
        cur.execute(
            "SELECT dataset, target, last_period_end, status, note FROM ingestion_watermark"
        )
        rows = cur.fetchall()
    marks = {}
    status = {}
    notes = {}
    for row in rows:
        key = (row["dataset"], row["target"])
        marks[key] = as_date(row["last_period_end"])
        status[key] = row["status"]
        notes[key] = row["note"] or ""
    return marks, status, notes


def _job_pressure(conn):
    import pymysql.cursors

    with conn.cursor(pymysql.cursors.DictCursor) as cur:
        cur.execute(
            "SELECT pipeline, status, created_at, schedule_id FROM ingestion_job "
            "WHERE status IN ('QUEUED','RUNNING') "
            "OR created_at > NOW() - INTERVAL 6 HOUR"
        )
        rows = cur.fetchall()
    busy: set[str] = set()
    last: dict = {}
    for row in rows:
        status = row["status"]
        if status in {"QUEUED", "RUNNING", "SUCCEEDED", "FAILED"}:
            busy.add(row["pipeline"])
        sid = row.get("schedule_id")
        if sid and status in {"QUEUED", "RUNNING", "SUCCEEDED"} and row.get("created_at") is not None:
            created = row["created_at"]
            if created.tzinfo is None:
                created = created.replace(tzinfo=ZoneInfo("UTC"))
            prev = last.get(sid)
            if prev is None or created > prev:
                last[sid] = created
    return busy, last


def _remember_gaps(conn, gaps, previous, notes) -> None:
    wrote = False
    with conn.cursor() as cur:
        for gap in gaps:
            key = (gap["dataset"], gap["target"])
            filler = gap["pipeline"] if gap.get("auto") else None
            write = status_write(previous.get(key), gap["stale"], gap["reason"], filler)
            if write is None:
                continue
            status, note = write
            if previous.get(key) == status and notes.get(key) == note:
                continue
            cur.execute(
                "INSERT INTO ingestion_watermark "
                "(dataset, target, last_period_end, last_run_at, row_count, status, note) "
                "VALUES (%s, %s, %s, NULL, 0, %s, %s) "
                "ON DUPLICATE KEY UPDATE "
                "status=IF(status='EMPTY_BY_DESIGN', status, VALUES(status)), "
                "note=IF(status='EMPTY_BY_DESIGN', note, VALUES(note)), "
                "last_period_end=IF(VALUES(last_period_end) IS NULL, last_period_end, "
                "IF(last_period_end IS NULL OR VALUES(last_period_end) > last_period_end, "
                "VALUES(last_period_end), last_period_end))",
                (gap["dataset"], gap["target"], gap["last_period_end"], status, note),
            )
            wrote = True
            log.info("%s %s %s", gap["title"], status, note)
    if wrote:
        conn.commit()


def _enqueue_plans(conn, plans) -> int:
    n = 0
    for plan in plans:
        enqueue_job(
            conn,
            pipeline=plan["pipeline"],
            operator="gap-scanner",
            trigger_src=plan["trigger_src"],
            schedule_id=plan.get("schedule_id"),
        )
        n += 1
        log.info(
            "[%s] %s %s %s",
            plan["trigger_src"], plan["pipeline"], plan["schedule_id"], plan["reason"],
        )
    return n


def tick_gaps(conn) -> int:
    """发现落后于应有日期的数据集，并补投错过的定时点。失败只记日志。"""
    try:
        return _tick_gaps(conn)
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        log.warning("缺口扫描失败: %s", exc)
        return 0


def _ensure_market_schedules(conn) -> None:
    """股票日 K 与跨资产的定期计划。到点由 cron 增量；缺口扫描提前投递同一计划。

    ★ run_at 是本函数的唯一权威基准（ON DUPLICATE KEY UPDATE 会回写），
      改时刻必须改这里，否则缺口扫描会把库里的手动调整覆盖回旧值。
      2026-12-08：跨资产 18:00 → 19:05（当时 market_bar p90 约 90 分）。
      2026-12-19：market_bar 实际时长涨到 1.5–2.8 小时（12-18 一次 8h19m），
      19:05/19:15 重新被压进窗口 → 跨资产挪到 20:30。预估器单作业封顶 3 小时
      （17:30+3h=20:30），此后任凭预估涨满也不会再标硬冲突。"""
    rows = (
        ("sch_market_bar", "17:30", "收盘后增量日K。数据落后时提前执行这一计划"),
        ("sch_crossasset", "20:30", "跨资产增量（错峰：让出 market_bar 预估满窗 17:30–20:30）。数据落后时提前执行这一计划"),
    )
    with conn.cursor() as cur:
        for schedule_id, run_at, note in rows:
            cur.execute(
                "INSERT INTO ingestion_schedule "
                "(schedule_id, dataset, freq, run_at, depends_on, slo_lag_days, enabled, note) "
                "VALUES (%s, 'ods.market_bar', 'DAILY', %s, NULL, 1, 1, %s) "
                "ON DUPLICATE KEY UPDATE enabled=1, run_at=VALUES(run_at), note=VALUES(note)",
                (schedule_id, run_at, note),
            )
    conn.commit()


def _ensure_incremental_mark(conn, target: str, day) -> None:
    """给主链增量一个已成功日期。没有这一行时，补跑会从历史起点重拉。"""
    if day is None:
        return
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO ingestion_watermark "
            "(dataset, target, last_period_end, last_run_at, row_count, status, note) "
            "VALUES ('ods.market_bar', %s, %s, NULL, 0, 'OK', %s) "
            "ON DUPLICATE KEY UPDATE "
            "last_period_end=IF(last_period_end IS NULL OR last_period_end < VALUES(last_period_end), "
            "VALUES(last_period_end), last_period_end)",
            (target, day.isoformat() if hasattr(day, "isoformat") else str(day)[:10], "主链增量水位"),
        )
    conn.commit()


def _tick_gaps(conn) -> int:
    global _probes, _probe_errors
    _ensure_market_schedules(conn)
    _refresh_probes(conn)
    _ensure_incremental_mark(conn, "HS300;STAR50", _probes.get("equity"))
    _ensure_incremental_mark(conn, "BOND;COMMODITY;FX", _probes.get("cross"))
    marks, previous, notes = _watermark_state(conn)
    schedules = list_schedules(conn)
    enabled = {row["schedule_id"] for row in schedules if row.get("enabled")}
    probes = {key: value for key, value in _probes.items() if key != "equity_symbols"}
    gaps = build_report(datetime.now(TZ), marks, probes, set(_probe_errors), enabled)
    _remember_gaps(conn, gaps, previous, notes)
    busy, last_created = _job_pressure(conn)
    plans = plan_fills(gaps, busy)
    missed = missed_schedules(datetime.now(TZ), schedules, last_created, SCHEDULE_PIPELINE.get)
    plans = merge_plans(plans, missed, busy)
    return _enqueue_plans(conn, plans)


def process_one(conn) -> bool:
    job = claim_next_job(conn)
    if not job:
        return False
    jid = job["job_id"]
    prev_job_env = os.environ.get("REGIME_JOB_ID")
    os.environ["REGIME_JOB_ID"] = jid
    try:
        def _progress(text: str) -> None:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE ingestion_job SET message=%s WHERE job_id=%s AND status='RUNNING'",
                    (text[:500], jid),
                )
            conn.commit()
            # 仅关键进度行旁路记日志，避免逐只心跳刷爆事件表。
            keep = (
                "正在" in text
                or "warehouse equity=" in text
                or ("warehouse " in text and ("EQUITY_WAREHOUSE" in text or "INDEX_WAREHOUSE" in text))
                or "saved source=" in text
                or "quote-failed" in text
                or "gap-all" in text
                or "fallback-failed" in text
                or ("fallback " in text and " 0/" in text)
                or ("fallback " in text and " miss=" in text)
                or "skip quote csv" in text
                or "empty GANGTISE" in text
            )
            if keep:
                try:
                    from core.run_log import emit

                    phase = "fetch"
                    if "fallback" in text:
                        phase = "fallback"
                    elif "变换" in text or "etl" in text.lower():
                        phase = "etl"
                    elif "写入" in text or "load" in text.lower():
                        phase = "load"
                    elif "skip quote" in text:
                        phase = "etl"
                    emit(
                        "ingestion",
                        "WARN" if ("failed" in text or "gap-all" in text) else "INFO",
                        phase,
                        text[:300],
                        trace_id=jid,
                        actor=(job.get("operator") or "runner")[:64],
                        pipeline=job.get("pipeline"),
                        schedule_id=job.get("schedule_id"),
                        status="RUNNING",
                        write_minio=False,
                    )
                except Exception:  # noqa: BLE001
                    pass

        bid, msg = run_pipeline(
            job["pipeline"],
            operator=job.get("operator") or "runner",
            trigger=job.get("trigger_src") or "queue",
            schedule_id=job.get("schedule_id"),
            progress=_progress,
        )
        finish_job(conn, jid, "SUCCEEDED", batch_id=bid, message=msg)
    except Exception as e:
        finish_job(conn, jid, "FAILED", message=str(e))
        backup_jid = maybe_enqueue_backup(conn, job["pipeline"])
        if backup_jid:
            log.warning("%s 失败，已投递备链补缺 job %s", job["pipeline"], backup_jid)
    finally:
        if prev_job_env is None:
            os.environ.pop("REGIME_JOB_ID", None)
        else:
            os.environ["REGIME_JOB_ID"] = prev_job_env
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="处理队列一次（含 schedule tick）")
    ap.add_argument("--daemon", action="store_true", help="循环消费（供容器/ supervisord）")
    ap.add_argument("--interval", type=int, default=60)
    ap.add_argument("--no-schedule", action="store_true")
    args = ap.parse_args()

    url = _mysql_url()
    conn = connect_mysql(url)
    try:
        # 单实例 worker：启动时收尾上一进程遗留的 RUNNING，避免页面永久「执行中」。
        orphaned = reap_orphan_running_jobs(conn, operator="runner")
        if orphaned:
            log.warning("已收尾孤儿 RUNNING 作业 %s 条: %s", len(orphaned), ",".join(orphaned[:8]))
        if not args.no_schedule:
            tick_schedules(conn)
            tick_gaps(conn)
        if args.once:
            processed = process_one(conn)
            log.info("processed" if processed else "idle")
            return 0
        if args.daemon:
            while True:
                if not args.no_schedule:
                    tick_schedules(conn)
                    tick_gaps(conn)
                while process_one(conn):
                    pass
                time.sleep(max(args.interval, 15))
            return 0
        ap.print_help()
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
