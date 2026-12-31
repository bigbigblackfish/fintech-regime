-- 任务二：补赛题点名的特征列，以及降维、异常检测的结果表。
-- 已有浮点列改为可空，这样窗口不足时可以写入空值，而不是 0。
-- 已经写进库里的 0 不会被这条语句改掉，要等特征重算。

ALTER TABLE dws.daily_features MODIFY COLUMN ret_1d Nullable(Float64);
ALTER TABLE dws.daily_features MODIFY COLUMN ret_5d Nullable(Float64);
ALTER TABLE dws.daily_features MODIFY COLUMN vol_20d Nullable(Float64);
ALTER TABLE dws.daily_features MODIFY COLUMN vol_60d Nullable(Float64);
ALTER TABLE dws.daily_features MODIFY COLUMN mom_20d Nullable(Float64);
ALTER TABLE dws.daily_features MODIFY COLUMN mom_60d Nullable(Float64);
ALTER TABLE dws.daily_features MODIFY COLUMN ma_dev_20 Nullable(Float64);
ALTER TABLE dws.daily_features MODIFY COLUMN ma_dev_60 Nullable(Float64);
ALTER TABLE dws.daily_features MODIFY COLUMN vol_dispersion Nullable(Float64);
ALTER TABLE dws.daily_features MODIFY COLUMN corr_to_mkt_60d Nullable(Float64);
ALTER TABLE dws.daily_features MODIFY COLUMN downside_vol_20d Nullable(Float64);
ALTER TABLE dws.daily_features MODIFY COLUMN max_drawdown_60d Nullable(Float64);
ALTER TABLE dws.daily_features MODIFY COLUMN pmi_manufacturing Nullable(Float64);
ALTER TABLE dws.daily_features MODIFY COLUMN cpi_yoy Nullable(Float64);
ALTER TABLE dws.daily_features MODIFY COLUMN m2_yoy Nullable(Float64);
ALTER TABLE dws.daily_features MODIFY COLUMN shibor_3m Nullable(Float64);

ALTER TABLE dws.daily_features ADD COLUMN IF NOT EXISTS skew_20d Nullable(Float64);
ALTER TABLE dws.daily_features ADD COLUMN IF NOT EXISTS kurt_20d Nullable(Float64);
ALTER TABLE dws.daily_features ADD COLUMN IF NOT EXISTS amplitude_1d Nullable(Float64);
ALTER TABLE dws.daily_features ADD COLUMN IF NOT EXISTS reversal_5d Nullable(Float64);
ALTER TABLE dws.daily_features ADD COLUMN IF NOT EXISTS breakout_20 Nullable(Float64);
ALTER TABLE dws.daily_features ADD COLUMN IF NOT EXISTS trend_slope_20 Nullable(Float64);
ALTER TABLE dws.daily_features ADD COLUMN IF NOT EXISTS liquidity_20d Nullable(Float64);

CREATE TABLE IF NOT EXISTS dws.daily_features_flink
(
    trade_date Date,
    symbol String,
    ret_1d Nullable(Float64),
    vol_20d Nullable(Float64),
    mom_20d Nullable(Float64),
    ma_dev_20 Nullable(Float64),
    feature_version String,
    computed_at DateTime64(3, 'Asia/Shanghai') DEFAULT now64(3)
)
ENGINE = ReplacingMergeTree(computed_at)
PARTITION BY toYYYYMM(trade_date)
ORDER BY (symbol, trade_date, feature_version)
COMMENT 'Flink 日频滚动特征。窗口不足的列为 NULL。单标的列与批处理对齐，横截面和宏观仍在宽表';

ALTER TABLE dws.daily_features_flink ADD COLUMN IF NOT EXISTS ret_5d Nullable(Float64);
ALTER TABLE dws.daily_features_flink ADD COLUMN IF NOT EXISTS vol_60d Nullable(Float64);
ALTER TABLE dws.daily_features_flink ADD COLUMN IF NOT EXISTS skew_20d Nullable(Float64);
ALTER TABLE dws.daily_features_flink ADD COLUMN IF NOT EXISTS kurt_20d Nullable(Float64);
ALTER TABLE dws.daily_features_flink ADD COLUMN IF NOT EXISTS amplitude_1d Nullable(Float64);
ALTER TABLE dws.daily_features_flink ADD COLUMN IF NOT EXISTS mom_60d Nullable(Float64);
ALTER TABLE dws.daily_features_flink ADD COLUMN IF NOT EXISTS reversal_5d Nullable(Float64);
ALTER TABLE dws.daily_features_flink ADD COLUMN IF NOT EXISTS ma_dev_60 Nullable(Float64);
ALTER TABLE dws.daily_features_flink ADD COLUMN IF NOT EXISTS breakout_20 Nullable(Float64);
ALTER TABLE dws.daily_features_flink ADD COLUMN IF NOT EXISTS trend_slope_20 Nullable(Float64);
ALTER TABLE dws.daily_features_flink ADD COLUMN IF NOT EXISTS downside_vol_20d Nullable(Float64);
ALTER TABLE dws.daily_features_flink ADD COLUMN IF NOT EXISTS max_drawdown_60d Nullable(Float64);
ALTER TABLE dws.daily_features_flink ADD COLUMN IF NOT EXISTS liquidity_20d Nullable(Float64);

CREATE TABLE IF NOT EXISTS ads.pca_daily
(
    trade_date Date,
    model_version String,
    pc1 Nullable(Float64),
    pc2 Nullable(Float64),
    n_components UInt8,
    explained_variance Float64,
    n_features_in UInt16,
    n_features_selected UInt16,
    selected_features String,
    is_train UInt8,
    computed_at DateTime DEFAULT now()
)
ENGINE = ReplacingMergeTree(computed_at)
PARTITION BY (model_version, toYYYYMM(trade_date))
ORDER BY (model_version, trade_date)
COMMENT '市场特征 PCA。均值与主成分只在训练窗拟合';

CREATE TABLE IF NOT EXISTS ads.anomaly_daily
(
    trade_date Date,
    model_version String,
    series String,
    score Nullable(Float64),
    is_anomaly UInt8,
    method String,
    computed_at DateTime DEFAULT now()
)
ENGINE = ReplacingMergeTree(computed_at)
PARTITION BY (model_version, toYYYYMM(trade_date))
ORDER BY (model_version, series, trade_date)
COMMENT '稳健异常分。空值不记为异常';

CREATE TABLE IF NOT EXISTS ads.market_structure_daily
(
    trade_date Date,
    model_version String,
    cov_spectral_gap Nullable(Float64),
    risk_appetite Nullable(Float64),
    computed_at DateTime DEFAULT now()
)
ENGINE = ReplacingMergeTree(computed_at)
PARTITION BY toYYYYMM(trade_date)
ORDER BY (model_version, trade_date)
COMMENT '协方差谱间隙与风险偏好。按日一条';
