import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from core.base_catalog import (  # noqa: E402
    inactive_floor,
    coverage_count_sql,
    warehouse_active_having,
    format_coverage_line,
)


def test_inactive_floor_default_60():
    assert inactive_floor(date(2026, 10, 29)) == date(2026, 8, 30)


def test_coverage_sql_filters_active_pool():
    sql = coverage_count_sql(date(2026, 10, 29), lag_days=60)
    assert "2026-08-30" in sql
    assert "inactive_symbols" in sql
    assert "countIf(mx >= toDate('2026-10-29'))" in sql
    assert "dws.bar_symbol_span" in sql
    assert "dwd.bar_daily" not in sql


def test_warehouse_having_excludes_delisted():
    having = warehouse_active_having(date(2026, 10, 29), lag_days=60)
    assert "2026-10-29" in having
    assert "2026-08-30" in having


def test_format_line_mentions_inactive():
    text = format_coverage_line("股票日线", 10, 12, date(2026, 10, 29), inactive=100)
    assert "跟踪 12 只" in text
    assert "另有 100 只退市/停更" in text
