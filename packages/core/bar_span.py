"""行情清单汇总的 SQL。

明细 ``dwd.bar_daily`` 约数百万行。基础数据页和运行概览若在请求里对它做
``uniqExact`` / ``GROUP BY symbol``，会在进程硬顶约 953MiB 时被 OvercommitTracker
杀掉（Code 241）。这里只生成「按月写入、读侧一行一个标的」的语句。
"""
from __future__ import annotations

SPAN_TABLE = "dws.bar_symbol_span"
STAGE_TABLE = "dws.bar_symbol_span_stage"
NEXT_TABLE = "dws.bar_symbol_span_next"
QSET = "SETTINGS max_memory_usage = 250000000, max_threads = 1"

STAGE_DDL = (
    f"CREATE TABLE {STAGE_TABLE} ("
    "asset_type LowCardinality(String), "
    "source LowCardinality(String), "
    "symbol LowCardinality(String), "
    "row_count UInt64, "
    "earliest Date, "
    "latest Date"
    ") ENGINE = MergeTree ORDER BY (asset_type, source, symbol)"
)


def assert_month(month: int) -> int:
    month = int(month)
    if month < 199001 or month > 210012 or not 1 <= (month % 100) <= 12:
        raise ValueError(f"非法月份分区: {month}")
    return month


def parts_months_sql() -> str:
    """从 part 元数据列月份，不扫描明细。"""
    return (
        "SELECT DISTINCT partition FROM system.parts "
        "WHERE database = 'dwd' AND table = 'bar_daily' AND active "
        "ORDER BY partition"
    )


def months_fallback_sql() -> str:
    return (
        "SELECT DISTINCT toYYYYMM(trade_date) FROM dwd.bar_daily "
        f"ORDER BY 1 {QSET}"
    )


def month_insert_sql(month: int) -> str:
    """单月聚合进暂存表。调用方按月循环，禁止一次扫完全部历史。"""
    m = assert_month(month)
    return (
        f"INSERT INTO {STAGE_TABLE} "
        "SELECT asset_type, source, symbol, count(), min(trade_date), max(trade_date) "
        "FROM dwd.bar_daily "
        f"WHERE toYYYYMM(trade_date) = {m} "
        "GROUP BY asset_type, source, symbol "
        f"{QSET}"
    )


def rollup_insert_sql() -> str:
    return (
        f"INSERT INTO {NEXT_TABLE} "
        "SELECT asset_type, source, symbol, sum(row_count), min(earliest), max(latest) "
        f"FROM {STAGE_TABLE} "
        "GROUP BY asset_type, source, symbol "
        f"{QSET}"
    )


def span_summary_sql() -> str:
    """运行概览。标的级汇总上的 uniqExact 只有数千个键。"""
    return (
        "SELECT "
        "sum(row_count) AS row_count, "
        "uniqExact(symbol) AS symbol_count, "
        "max(latest) AS latest_trade_date, "
        "min(earliest) AS earliest_trade_date, "
        "uniqExactIf(symbol, asset_type = 'EQUITY') AS equity_symbols, "
        "uniqExactIf(symbol, asset_type = 'INDEX') AS index_symbols, "
        "uniqExactIf(symbol, asset_type IN ('BOND', 'COMMODITY', 'FX')) AS crossasset_symbols "
        f"FROM {SPAN_TABLE} "
        f"{QSET}"
    )
