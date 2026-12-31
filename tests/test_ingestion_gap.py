"""增量缺口发现：应有日期、补数去重、错过的定时点。"""
from datetime import datetime
from zoneinfo import ZoneInfo

from ingestion_gap import (  # noqa: E402
    WATCHES,
    assess,
    build_report,
    clock_today,
    merge_plans,
    missed_schedules,
    plan_fills,
    required_period,
    status_write,
)

TZ = ZoneInfo("Asia/Shanghai")
SUNDAY = datetime(2026, 10, 18, 21, 30, tzinfo=TZ)


def _watch(watch_id: str) -> dict:
    return next(item for item in WATCHES if item["watch_id"] == watch_id)


def test_sunday_evening_equity_is_behind_and_hs300_is_current():
    equity = assess(_watch("equity"), datetime(2026, 10, 8).date(), SUNDAY)
    hs300 = assess(_watch("lite_hs300"), datetime(2026, 10, 16).date(), SUNDAY)
    assert equity["stale"] is True
    assert equity["required_period_end"] == "2026-10-15"
    assert equity["auto"] is True
    assert equity["pipeline"] == "MCP_UNIVERSE"
    assert equity["schedule_id"] == "sch_market_bar"
    assert hs300["stale"] is False
    assert hs300["required_period_end"] == "2026-10-15"


def test_fred_lag_is_allowed_until_it_passes_the_slo():
    broad = assess(_watch("lite_dtwexbgs"), datetime(2026, 10, 9).date(), SUNDAY)
    bond = assess(_watch("lite_us10y"), datetime(2026, 10, 15).date(), SUNDAY)
    assert broad["required_period_end"] == "2026-10-09"
    assert broad["stale"] is False
    assert bond["stale"] is False
    older = assess(_watch("lite_dtwexbgs"), datetime(2026, 10, 8).date(), SUNDAY)
    assert older["stale"] is True


def test_news_calendar_lag_and_monthly_macro_grace():
    news = assess(_watch("news"), datetime(2026, 10, 13).date(), SUNDAY)
    macro = assess(_watch("macro"), datetime(2026, 9, 30).date(), SUNDAY)
    assert news["stale"] is True
    assert news["required_period_end"] == "2026-10-17"
    assert macro["stale"] is False
    assert required_period(SUNDAY.date(), 21 * 60 + 30, 45, "calendar").isoformat() == "2026-09-03"


def test_snapshot_requires_local_today():
    fresh = assess(_watch("lite_dxy"), SUNDAY.date(), SUNDAY)
    stale = assess(_watch("lite_dxy"), datetime(2026, 10, 17).date(), SUNDAY)
    missing = assess(_watch("lite_usdcny"), None, SUNDAY)
    assert fresh["stale"] is False
    assert stale["stale"] is True
    assert missing["stale"] is True


def test_before_close_friday_data_is_enough_and_tuesday_close_is_not():
    monday = datetime(2026, 10, 19, 10, 0, tzinfo=TZ)
    tuesday = datetime(2026, 10, 20, 17, 0, tzinfo=TZ)
    friday = datetime(2026, 10, 16).date()
    assert assess(_watch("lite_hs300"), friday, monday)["stale"] is False
    assert assess(_watch("lite_hs300"), friday, tuesday)["stale"] is True


def test_one_pipeline_covers_many_stale_series_and_skips_busy():
    gaps = [
        {"watch_id": "lite_gc", "stale": True, "auto": True, "pipeline": "LITE_BOARD",
         "schedule_id": "sch_lite_board_am", "reason": "金落后"},
        {"watch_id": "lite_cl", "stale": True, "auto": True, "pipeline": "LITE_BOARD",
         "schedule_id": "sch_lite_board_am", "reason": "油落后"},
        {"watch_id": "news", "stale": True, "auto": True, "pipeline": "BACKUP_DAILY",
         "schedule_id": "sch_backup_daily", "reason": "新闻落后"},
        {"watch_id": "fund_flow", "stale": True, "auto": False, "pipeline": None,
         "schedule_id": "sch_fund_flow", "reason": "只记录"},
    ]
    plans = plan_fills(gaps, set())
    assert [item["pipeline"] for item in plans] == ["LITE_BOARD", "BACKUP_DAILY"]
    assert plan_fills(gaps, {"LITE_BOARD"})[0]["pipeline"] == "BACKUP_DAILY"


def test_stale_market_runs_the_regular_plan_early():
    now = SUNDAY
    current = {
        "equity": datetime(2026, 10, 16).date(),
        "news": datetime(2026, 10, 18).date(),
        "social": datetime(2026, 10, 18).date(),
        "macro": datetime(2026, 9, 30).date(),
        "fund_flow": datetime(2026, 10, 16).date(),
        "cross": datetime(2026, 10, 9).date(),
        "index": datetime(2026, 10, 9).date(),
    }
    marks = {
        (item["dataset"], item["target"]): datetime(2026, 10, 18).date()
        for item in WATCHES if not item["probe"]
    }
    gaps = build_report(
        now,
        marks=marks,
        probes=current,
        probe_errors=set(),
        enabled_schedules=set(),
    )
    by_id = {item["watch_id"]: item for item in gaps}
    assert by_id["cross"]["stale"] is True
    assert by_id["cross"]["schedule_id"] == "sch_crossasset"
    assert by_id["index"]["schedule_id"] == "sch_market_bar"
    plans = plan_fills(gaps, set())
    assert [item["pipeline"] for item in plans] == ["MCP_CROSSASSET", "MCP_UNIVERSE"]
    assert {item["trigger_src"] for item in plans} == {"early"}


def test_probe_error_skips_that_watch():
    gaps = build_report(
        SUNDAY,
        marks={},
        probes={},
        probe_errors={"equity", "news", "social", "macro", "fund_flow", "cross", "index"},
        enabled_schedules=set(),
    )
    assert "equity" not in {item["watch_id"] for item in gaps}
    assert any(item["watch_id"] == "lite_hs300" and item["stale"] for item in gaps)


def test_missed_clock_and_future_clock():
    schedules = [
        {"schedule_id": "sch_lite_board_am", "enabled": 1, "run_at": "08:10"},
        {"schedule_id": "sch_lite_board_pm", "enabled": 1, "run_at": "18:20"},
        {"schedule_id": "sch_unstruct", "enabled": 1, "run_at": "18:40"},
        {"schedule_id": "sch_news", "enabled": 1, "run_at": "每 30 分钟"},
    ]
    last = {
        "sch_lite_board_pm": datetime(2026, 10, 18, 10, 20, tzinfo=ZoneInfo("UTC")),
        "sch_unstruct": datetime(2026, 10, 18, 10, 40, tzinfo=ZoneInfo("UTC")),
    }

    def pipeline_of(sid: str) -> str:
        return {"sch_lite_board_am": "LITE_BOARD", "sch_lite_board_pm": "LITE_BOARD",
                "sch_unstruct": "MCP_UNSTRUCT", "sch_news": "INCREMENTAL"}[sid]

    missed = missed_schedules(SUNDAY, schedules, last, pipeline_of)
    assert [item["schedule_id"] for item in missed] == ["sch_lite_board_am"]
    assert clock_today(datetime(2026, 10, 18, 8, 0, tzinfo=TZ), "08:10") is None
    merged = merge_plans(
        [{"pipeline": "LITE_BOARD", "schedule_id": "sch_lite_board_pm", "reason": "缺口"}],
        missed,
        set(),
    )
    assert len(merged) == 1


def test_status_write_keeps_fresh_notes_and_empty_by_design():
    assert status_write("OK", False, "已覆盖", "LITE_BOARD") is None
    assert status_write("EMPTY_BY_DESIGN", True, "落后", None) is None
    status, note = status_write("OK", True, "最新 2026-10-08，应有 2026-10-15", "BACKUP_DAILY")
    assert status == "STALE"
    assert "BACKUP_DAILY" in note
    status, note = status_write("STALE", False, "已覆盖应有日期 2026-10-15", "LITE_BOARD")
    assert status == "OK"
    assert note.startswith("已追上")
