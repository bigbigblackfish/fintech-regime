CREATE TABLE IF NOT EXISTS dws.gyzq_panel_daily (
    asset_name LowCardinality(String),
    trade_date Date,
    value_kind LowCardinality(String),
    ret_1d Nullable(Float64),
    vol_20d Nullable(Float64),
    yield_level Nullable(Float64),
    yield_chg Nullable(Float64),
    available_at DateTime64(3, 'Asia/Shanghai'),
    provider_code LowCardinality(String)
) ENGINE = MergeTree
PARTITION BY toYYYYMM(trade_date)
ORDER BY (asset_name, trade_date);

CREATE TABLE IF NOT EXISTS ads.gyzq_state (
    model_version LowCardinality(String),
    trade_date Date,
    regime_label String,
    posterior Float64,
    hmm_state UInt8,
    available_at DateTime64(3, 'Asia/Shanghai'),
    computed_at DateTime DEFAULT now()
) ENGINE = ReplacingMergeTree(computed_at)
PARTITION BY (model_version, toYYYYMM(trade_date))
ORDER BY (model_version, trade_date);

CREATE TABLE IF NOT EXISTS ads.gyzq_curve (
    model_version LowCardinality(String),
    trade_date Date,
    spread_10y_1y Nullable(Float64),
    yield_1y Nullable(Float64),
    yield_5y Nullable(Float64),
    yield_10y Nullable(Float64),
    yield_30y Nullable(Float64),
    label String,
    cut_lo Float64,
    cut_hi Float64,
    leg_10y String,
    leg_1y String,
    available_at DateTime64(3, 'Asia/Shanghai'),
    computed_at DateTime DEFAULT now()
) ENGINE = ReplacingMergeTree(computed_at)
PARTITION BY (model_version, toYYYYMM(trade_date))
ORDER BY (model_version, trade_date);

CREATE TABLE IF NOT EXISTS ads.gyzq_structure (
    model_version LowCardinality(String),
    trade_date Date,
    asset_name LowCardinality(String),
    weight Nullable(Float64),
    explained_var Nullable(Float64),
    mean_abs_corr_60 Nullable(Float64),
    available_at DateTime64(3, 'Asia/Shanghai'),
    computed_at DateTime DEFAULT now()
) ENGINE = ReplacingMergeTree(computed_at)
PARTITION BY (model_version, toYYYYMM(trade_date))
ORDER BY (model_version, trade_date, asset_name);

CREATE TABLE IF NOT EXISTS ads.gyzq_surprise (
    model_version LowCardinality(String),
    trade_date Date,
    surprise_sum Float64,
    n_used UInt32,
    available_at DateTime64(3, 'Asia/Shanghai'),
    computed_at DateTime DEFAULT now()
) ENGINE = ReplacingMergeTree(computed_at)
PARTITION BY (model_version, toYYYYMM(trade_date))
ORDER BY (model_version, trade_date);

CREATE TABLE IF NOT EXISTS ads.gyzq_surprise_item (
    model_version LowCardinality(String),
    trade_date Date,
    item_no UInt32,
    indicator_name String,
    country_code UInt16,
    actual Float64,
    forecast Float64,
    std_value Float64,
    surprise Float64,
    available_at DateTime64(3, 'Asia/Shanghai'),
    computed_at DateTime DEFAULT now()
) ENGINE = ReplacingMergeTree(computed_at)
PARTITION BY (model_version, toYYYYMM(trade_date))
ORDER BY (model_version, trade_date, item_no);

CREATE TABLE IF NOT EXISTS ads.gyzq_liquidity (
    model_version LowCardinality(String),
    trade_date Date,
    turnover_trillion Float64,
    zscore Nullable(Float64),
    label String,
    available_at DateTime64(3, 'Asia/Shanghai'),
    computed_at DateTime DEFAULT now()
) ENGINE = ReplacingMergeTree(computed_at)
PARTITION BY (model_version, toYYYYMM(trade_date))
ORDER BY (model_version, trade_date);
