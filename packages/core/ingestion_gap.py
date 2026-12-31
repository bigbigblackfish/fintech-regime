"""增量缺口发现。

比较各数据集已入库的最新业务日和「现在应该有的日期」。
落后则记为缺口，并立刻投递该数据集的定期计划。到点的 cron 仍按原时刻再跑一轮正常增量。
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Shanghai")

# 观察项。session:
#   cn           A 股收盘后才要求当日；周末回退到周五
#   next_morning 外盘 / FRED，当日数据次日早晨才应到达
#   calendar     按自然日
#   clock        快照，要求本地今天
# auto:
#   True       落后就投递 pipeline
#   False      只发现，不投递
#   "schedule" 仅当 ingestion_schedule 里对应计划启用时投递
WATCHES: tuple[dict[str, Any], ...] = (
    {
        "watch_id": "equity",
        "title": "股票日线",
        "dataset": "ods.market_bar",
        "target": "EQUITY",
        "slo_lag_days": 1,
        "session": "cn",
        "pipeline": "MCP_UNIVERSE",
        "schedule_id": "sch_market_bar",
        "auto": True,
        "probe": "equity",
    },
    {
        "watch_id": "news",
        "title": "新闻与热点",
        "dataset": "ods_news",
        "target": "NEWS",
        "slo_lag_days": 1,
        "session": "calendar",
        "pipeline": "BACKUP_DAILY",
        "schedule_id": "sch_backup_daily",
        "auto": True,
        "probe": "news",
    },
    {
        "watch_id": "social",
        "title": "公众号",
        "dataset": "ods_news",
        "target": "SOCIAL",
        "slo_lag_days": 1,
        "session": "calendar",
        "pipeline": "MCP_UNSTRUCT",
        "schedule_id": "sch_unstruct",
        "auto": True,
        "probe": "social",
    },
    {
        "watch_id": "macro",
        "title": "宏观",
        "dataset": "ods.macro_indicator",
        "target": "ALL",
        "slo_lag_days": 45,
        "session": "calendar",
        "pipeline": "BACKUP_DAILY",
        "schedule_id": "sch_backup_daily",
        "auto": True,
        "probe": "macro",
    },
    {
        "watch_id": "fund_flow",
        "title": "资金流",
        "dataset": "ods_fund_flow_daily",
        "target": "ALL",
        "slo_lag_days": 1,
        "session": "cn",
        "pipeline": "MCP_FUND_FLOW",
        "schedule_id": "sch_fund_flow",
        "auto": True,
        "probe": "fund_flow",
    },
    {
        "watch_id": "cross",
        "title": "跨资产（非一屏）",
        "dataset": "ods.market_bar",
        "target": "BOND;COMMODITY;FX",
        "slo_lag_days": 1,
        "session": "next_morning",
        "pipeline": "MCP_CROSSASSET",
        "schedule_id": "sch_crossasset",
        "auto": True,
        "probe": "cross",
    },
    {
        "watch_id": "index",
        "title": "指数（非一屏）",
        "dataset": "ods.market_bar",
        "target": "INDEX",
        "slo_lag_days": 1,
        "session": "cn",
        "pipeline": "MCP_UNIVERSE",
        "schedule_id": "sch_market_bar",
        "auto": True,
        "probe": "index",
    },
    {
        "watch_id": "valuation",
        "title": "沪深300估值",
        "dataset": "ods_index_valuation_daily",
        "target": "SH000300",
        "slo_lag_days": 1,
        "session": "cn",
        "pipeline": "LITE_BOARD",
        "schedule_id": "sch_lite_board_pm",
        "auto": True,
        "probe": None,
    },
    {
        "watch_id": "lite_hs300",
        "title": "沪深300公开行情",
        "dataset": "ods.market_bar",
        "target": "LITE:HS300",
        "slo_lag_days": 1,
        "session": "cn",
        "pipeline": "LITE_BOARD",
        "schedule_id": "sch_lite_board_pm",
        "auto": True,
        "probe": None,
    },
    {
        "watch_id": "lite_cn2y",
        "title": "中债2年",
        "dataset": "ods.market_bar",
        "target": "LITE:CN2Y",
        "slo_lag_days": 1,
        "session": "cn",
        "pipeline": "LITE_BOARD",
        "schedule_id": "sch_lite_board_pm",
        "auto": True,
        "probe": None,
    },
    {
        "watch_id": "lite_us10y",
        "title": "美债10年",
        "dataset": "ods.market_bar",
        "target": "LITE:US10Y",
        "slo_lag_days": 2,
        "session": "next_morning",
        "pipeline": "LITE_BOARD",
        "schedule_id": "sch_lite_board_am",
        "auto": True,
        "probe": None,
    },
    {
        "watch_id": "lite_dtwexbgs",
        "title": "广义美元",
        "dataset": "ods.market_bar",
        "target": "LITE:DTWEXBGS",
        "slo_lag_days": 5,
        "session": "next_morning",
        "pipeline": "LITE_BOARD",
        "schedule_id": "sch_lite_board_am",
        "auto": True,
        "probe": None,
    },
    {
        "watch_id": "lite_gc",
        "title": "伦敦金",
        "dataset": "ods.market_bar",
        "target": "LITE:GC",
        "slo_lag_days": 1,
        "session": "next_morning",
        "pipeline": "LITE_BOARD",
        "schedule_id": "sch_lite_board_am",
        "auto": True,
        "probe": None,
    },
    {
        "watch_id": "lite_cad",
        "title": "铜",
        "dataset": "ods.market_bar",
        "target": "LITE:CAD",
        "slo_lag_days": 1,
        "session": "next_morning",
        "pipeline": "LITE_BOARD",
        "schedule_id": "sch_lite_board_am",
        "auto": True,
        "probe": None,
    },
    {
        "watch_id": "lite_cl",
        "title": "布伦特",
        "dataset": "ods.market_bar",
        "target": "LITE:CL",
        "slo_lag_days": 1,
        "session": "next_morning",
        "pipeline": "LITE_BOARD",
        "schedule_id": "sch_lite_board_am",
        "auto": True,
        "probe": None,
    },
    {
        "watch_id": "lite_dxy",
        "title": "美元指数快照",
        "dataset": "ods.market_bar",
        "target": "LITE:DXY",
        "slo_lag_days": 0,
        "session": "clock",
        "pipeline": "LITE_BOARD",
        "schedule_id": "sch_lite_board_pm",
        "auto": True,
        "probe": None,
    },
    {
        "watch_id": "lite_usdcny",
        "title": "美元兑人民币快照",
        "dataset": "ods.market_bar",
        "target": "LITE:USDCNY",
        "slo_lag_days": 0,
        "session": "clock",
        "pipeline": "LITE_BOARD",
        "schedule_id": "sch_lite_board_pm",
        "auto": True,
        "probe": None,
    },
    {
        "watch_id": "lite_usdjpy",
        "title": "美元兑日元快照",
        "dataset": "ods.market_bar",
        "target": "LITE:USDJPY",
        "slo_lag_days": 0,
        "session": "clock",
        "pipeline": "LITE_BOARD",
        "schedule_id": "sch_lite_board_pm",
        "auto": True,
        "probe": None,
    },
)


def as_date(value) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()[:10]
    if text in {"", "None", "NULL", "null", "\\N", "0000-00-00", "1970-01-01"}:
        return None
    return date.fromisoformat(text)


def shift_weekdays(day: date, delta: int) -> date:
    if delta == 0:
        return day
    step = 1 if delta > 0 else -1
    left = abs(delta)
    cur = day
    while left:
        cur += timedelta(days=step)
        if cur.weekday() < 5:
            left -= 1
    return cur


def _roll_weekend(day: date) -> date:
    cur = day
    while cur.weekday() >= 5:
        cur -= timedelta(days=1)
    return cur


def session_close(today: date, minute_of_day: int, session: str) -> date:
    if session == "clock":
        return today
    if session == "calendar":
        return today
    if session == "cn":
        closed = today if minute_of_day >= 16 * 60 else today - timedelta(days=1)
        return _roll_weekend(closed)
    if session == "next_morning":
        return _roll_weekend(today - timedelta(days=1))
    raise ValueError(f"未知 session: {session}")


def required_period(today: date, minute_of_day: int, slo_lag_days: int, session: str) -> date:
    closed = session_close(today, minute_of_day, session)
    lag = max(int(slo_lag_days), 0)
    if session in {"cn", "next_morning"}:
        return shift_weekdays(closed, -lag) if lag else closed
    return closed - timedelta(days=lag)


def assess(watch: dict, last: date | None, now: datetime) -> dict:
    local = now.astimezone(TZ)
    required = required_period(local.date(), local.hour * 60 + local.minute, int(watch["slo_lag_days"]), watch["session"])
    if last is None:
        stale = True
        reason = f"没有已入库日期，应有 {required.isoformat()}"
    elif last < required:
        stale = True
        reason = f"最新 {last.isoformat()}，应有 {required.isoformat()}"
    else:
        stale = False
        reason = f"已覆盖应有日期 {required.isoformat()}"
    auto = watch["auto"]
    return {
        "watch_id": watch["watch_id"],
        "title": watch["title"],
        "dataset": watch["dataset"],
        "target": watch["target"],
        "last_period_end": last.isoformat() if last else None,
        "required_period_end": required.isoformat(),
        "stale": stale,
        "pipeline": watch["pipeline"],
        "schedule_id": watch["schedule_id"],
        "auto": auto is True,
        "auto_mode": auto,
        "reason": reason,
        "probe": watch["probe"],
    }


def build_report(
    now: datetime,
    marks: dict[tuple[str, str], date | None],
    probes: dict[str, date | None],
    probe_errors: set[str],
    enabled_schedules: set[str],
) -> list[dict]:
    gaps = []
    for watch in WATCHES:
        probe = watch["probe"]
        if probe:
            if probe in probe_errors:
                continue
            last = probes.get(probe)
        else:
            last = marks.get((watch["dataset"], watch["target"]))
        gap = assess(watch, last, now)
        if watch["auto"] == "schedule":
            gap["auto"] = watch["schedule_id"] in enabled_schedules
            if gap["stale"] and not gap["auto"]:
                gap["reason"] += "。对应计划未启用，只记录不自动补"
        gaps.append(gap)
    return gaps


def plan_fills(gaps: list[dict], busy: set[str]) -> list[dict]:
    """同一补数任务只投递一次。正在跑或冷却中的任务跳过。"""
    plans = []
    seen: set[str] = set()
    for gap in gaps:
        pipe = gap.get("pipeline")
        if not gap.get("stale") or not gap.get("auto") or not pipe:
            continue
        if pipe in seen or pipe in busy:
            continue
        seen.add(pipe)
        plans.append({
            "pipeline": pipe,
            "schedule_id": gap.get("schedule_id"),
            "watch_id": gap["watch_id"],
            "reason": gap["reason"],
            "trigger_src": "early",
        })
    return plans


def clock_today(now: datetime, run_at: str) -> datetime | None:
    """今天该计划的上海时刻。还没到点，或不是 HH:MM，返回 None。"""
    text = (run_at or "").strip()
    if ":" not in text:
        return None
    hour_text, minute_text = text.split(":", 1)
    if not hour_text.isdigit() or not minute_text[:2].isdigit():
        return None
    local = now.astimezone(TZ)
    due = local.replace(hour=int(hour_text), minute=int(minute_text[:2]), second=0, microsecond=0)
    if local < due:
        return None
    return due


def missed_schedules(
    now: datetime,
    schedules: list[dict],
    last_created: dict[str, datetime],
    pipeline_of,
) -> list[dict]:
    """已过今天的运行时刻，且该时刻之后没有成功或在途作业。"""
    missed = []
    for sch in schedules:
        if not sch.get("enabled"):
            continue
        due = clock_today(now, str(sch.get("run_at") or ""))
        if due is None:
            continue
        sid = sch["schedule_id"]
        created = last_created.get(sid)
        if created is not None and created.astimezone(TZ) >= due:
            continue
        pipe = pipeline_of(sid)
        if not pipe:
            continue
        missed.append({
            "pipeline": pipe,
            "schedule_id": sid,
            "watch_id": sid,
            "reason": f"已过 {sch.get('run_at')}，今天该时刻后没有完成的作业",
            "trigger_src": "catch-up",
        })
    return missed


def merge_plans(primary: list[dict], extra: list[dict], busy: set[str]) -> list[dict]:
    out = list(primary)
    seen = {item["pipeline"] for item in primary} | set(busy)
    for item in extra:
        pipe = item["pipeline"]
        if pipe in seen:
            continue
        seen.add(pipe)
        out.append(item)
    return out


def status_write(previous_status: str | None, stale: bool, reason: str, pipeline: str | None) -> tuple[str, str] | None:
    """返回要写入的 (status, note)。刻意为空的水位不动；正常且未落后的不改备注。"""
    if previous_status == "EMPTY_BY_DESIGN":
        return None
    if stale:
        filler = pipeline or "无"
        return "STALE", f"{reason}。自动补全：{filler}"[:255]
    if previous_status == "STALE":
        return "OK", f"已追上。{reason}"[:255]
    return None
