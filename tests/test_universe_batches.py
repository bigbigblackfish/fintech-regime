"""沪深300 / 科创50 分批计划。不连接数据库，也不调用 MCP。"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from core.universe_batches import (  # noqa: E402
    ROW_BUDGET,
    build_coverage_plan,
    coverage_gap,
    estimate_trading_days,
    plan_quote_batches,
    union_symbols,
)


def test_long_history_stays_under_row_budget():
    symbols = [f"{i:06d}.SH" for i in range(1, 301)]
    start, end = date(2023, 10, 9), date(2026, 9, 30)
    batches = plan_quote_batches(symbols, start, end, pool="EQUITY_BACKFILL", adjust_mode="forward")
    days = estimate_trading_days(start, end)
    assert days > 20
    seen = []
    for batch in batches:
        assert batch.estimated_rows <= ROW_BUDGET
        assert len(batch.symbols) <= 40
        assert batch.estimated_rows == len(batch.symbols) * days
        assert batch.adjust_mode == "forward"
        seen.extend(batch.symbols)
    assert seen == symbols


def test_short_increment_uses_wider_name_batches():
    symbols = [f"{i:06d}.SZ" for i in range(1, 341)]
    start, end = date(2026, 10, 6), date(2026, 10, 8)
    batches = plan_quote_batches(symbols, start, end, pool="EQUITY_INCREMENTAL", adjust_mode="forward")
    assert estimate_trading_days(start, end) <= 20
    assert len(batches) == 5
    assert all(len(b.symbols) <= 80 for b in batches)
    assert all(b.estimated_rows <= ROW_BUDGET for b in batches)


def test_index_batches_do_not_use_forward_adjust():
    batches = plan_quote_batches(
        ["000300.SH", "000688.SH"],
        date(2023, 10, 9),
        date(2026, 9, 30),
        pool="INDEX_BACKFILL",
        adjust_mode="none",
    )
    assert len(batches) == 1
    assert batches[0].adjust_mode == "none"
    assert batches[0].symbols == ("000300.SH", "000688.SH")


def test_union_drops_overlap_between_pools():
    merged = union_symbols(["600519.SH", "688111.SH"], ["688111.sh", "000300.SH"])
    assert merged == ["600519.SH", "688111.SH", "000300.SH"]


def test_missing_names_backfill_and_known_names_increment():
    plan = build_coverage_plan(
        ["600519.SH", "688111.SH"],
        ["000300.SH", "000688.SH"],
        history_start=date(2023, 10, 9),
        history_end=date(2026, 10, 8),
        incremental_start=date(2026, 10, 1),
        covered={"600519.SH", "000300.SH"},
    )
    by_pool = {b.pool: b for b in plan}
    assert by_pool["EQUITY_BACKFILL"].symbols == ("688111.SH",)
    assert by_pool["EQUITY_BACKFILL"].start == date(2023, 10, 9)
    assert by_pool["EQUITY_INCREMENTAL"].symbols == ("600519.SH",)
    assert by_pool["EQUITY_INCREMENTAL"].start == date(2026, 10, 1)
    assert by_pool["INDEX_BACKFILL"].symbols == ("000688.SH",)
    assert by_pool["INDEX_INCREMENTAL"].symbols == ("000300.SH",)


def test_coverage_gap_lists_missing_codes_only():
    missing = coverage_gap(["600519.SH", "688111.SH"], ["600519.sh"])
    assert missing == ["688111.SH"]
