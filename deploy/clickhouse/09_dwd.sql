-- 物理明细层。贴源表继续留多版本原行，本层每个主键只保留最新一版。
-- 日频行情不按资产拆表。债券收盘列是收益率水平，商品和汇率是指标水平。

CREATE TABLE IF NOT EXISTS dwd.bar_daily
(
    symbol        LowCardinality(String),
    trade_date    Date,
    asset_type    LowCardinality(String),
    open          Float64,
    high          Float64,
    low           Float64,
    close         Float64,
    volume        Float64,
    amount        Float64,
    available_at  DateTime64(3, 'Asia/Shanghai'),
    source        LowCardinality(String),
    data_class    LowCardinality(String),
    quality_flags UInt8,
    lineage_key   String,
    is_real       UInt8,
    value_kind    LowCardinality(String) COMMENT 'PRICE 价格，YIELD 收益率，LEVEL 商品或汇率水平'
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(trade_date)
ORDER BY (symbol, trade_date)
COMMENT 'DWD：去重后的标准日频。读取不必再做 FINAL';

CREATE TABLE IF NOT EXISTS dwd.macro_indicator
(
    indicator_code      LowCardinality(String),
    indicator_name      String,
    frequency           LowCardinality(String),
    unit                String,
    period_end          Date,
    release_date        Date,
    release_date_source LowCardinality(String),
    value               Float64,
    available_at        DateTime64(3, 'Asia/Shanghai'),
    stat_source         LowCardinality(String),
    data_class          LowCardinality(String)
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(period_end)
ORDER BY (indicator_code, period_end)
COMMENT 'DWD：去重后的宏观指标';
