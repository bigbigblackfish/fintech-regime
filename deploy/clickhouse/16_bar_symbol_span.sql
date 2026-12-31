-- 行情清单汇总。一行 = 一个 (asset_type, source, symbol)。
-- 由 refresh_dwd.py 按月从 dwd.bar_daily 汇总后交换进来。
-- 基础数据页和运行概览只读这张表，不再对明细做全表聚合（Code 241）。

CREATE TABLE IF NOT EXISTS dws.bar_symbol_span
(
    asset_type LowCardinality(String),
    source     LowCardinality(String),
    symbol     LowCardinality(String),
    row_count  UInt64,
    earliest   Date,
    latest     Date
)
ENGINE = MergeTree
ORDER BY (asset_type, source, symbol)
COMMENT '行情清单：标的级行数与起止日。页面禁止再扫 dwd.bar_daily 全表';
