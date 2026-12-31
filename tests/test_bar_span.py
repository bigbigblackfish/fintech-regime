"""行情清单汇总：请求路径只读标的级表，重建按月且不扫全历史。"""
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from core.bar_span import (  # noqa: E402
    month_insert_sql,
    rollup_insert_sql,
    span_summary_sql,
)
from core.base_catalog import (  # noqa: E402
    attach_catalog_warnings,
    bar_group_sql,
    coverage_ends_sql,
    organizer_stat_sqls,
    warehouse_lag_start_sql,
)


def test_month_insert_is_one_partition():
    sql = month_insert_sql(202610)
    assert "toYYYYMM(trade_date) = 202610" in sql
    assert "dwd.bar_symbol_span" not in sql
    assert "dws.bar_symbol_span_stage" in sql
    assert "max_memory_usage = 250000000" in sql
    assert "FINAL" not in sql


def test_month_insert_rejects_bad_partition():
    try:
        month_insert_sql(202613)
    except ValueError:
        return
    raise AssertionError("非法月份应拒绝")


def test_reads_use_span_not_bar_scan():
    for sql in (
        bar_group_sql(),
        coverage_ends_sql(closed=date(2026, 10, 29)),
        warehouse_lag_start_sql(date(2026, 10, 29)),
        span_summary_sql(),
        rollup_insert_sql(),
    ):
        assert "dws.bar_symbol_span" in sql
        assert "FROM dwd.bar_daily" not in sql
        assert "FINAL" not in sql


def test_organizer_queries_are_separate():
    rows = organizer_stat_sqls()
    assert len(rows) == 6
    joined = "\n".join(sql for _, sql in rows)
    assert "UNION" not in joined
    assert joined.count("max_memory_usage = 250000000") == 6


def test_warnings_do_not_drop_items():
    body = attach_catalog_warnings({"items": [{"name": "个股日线"}]}, ["行情汇总不可读"])
    assert body["status"] == "PARTIAL"
    assert body["items"][0]["name"] == "个股日线"
    assert body["warnings"] == ["行情汇总不可读"]


def test_empty_warnings_stay_ok():
    body = attach_catalog_warnings({"items": []}, ["", ""])
    assert body["status"] == "OK"
    assert body["warnings"] == []
