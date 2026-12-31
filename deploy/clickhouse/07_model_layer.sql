-- 模型层结果表
-- 与已有的 ads.regime_verdict(seed-baseline-v0 规则基线) 严格分表，
-- 杜绝规则基线被误当作 HMM 结果。

-- 【分区键说明】model_version 进入分区键（PARTITION BY (model_version, toYYYYMM(...))），
-- 原因：同一月份内可能同时存放多个模型版本。若只按 toYYYYMM 分区，
-- 重灌一个版本时会 DROP 掉同月其他版本的整月分区 —— 实测已发生：
-- 灌 pelt-l2-v1 时把 pelt-rbf-v1 的 8 行一并删掉（9 行 → 1 行）。
-- 纳入 model_version 后，删除/回滚可精确到「某模型的某个月」。

-- M1 HMM 状态逐日输出
CREATE TABLE IF NOT EXISTS ads.regime_hmm (
  trade_date      Date,
  model_version   String,      -- hmm-gauss-diag-v1 / v2
  ema_span        UInt8,
  hmm_state       UInt8,
  regime_label    String,      -- 语义标签（事后解释用）
  posterior       Float64,        -- 该日最大后验概率
  wf_state        Int16,          -- walk-forward 样本外状态；-1 表示该日无 OOS 预测
  wf_posterior    Float64,
  bench_ret       Float64,        -- 沪深300 当日对数收益
  computed_at     DateTime DEFAULT now(),
  available_at    DateTime        -- 状态由当日收盘数据决定，次日开盘前可得
) ENGINE = ReplacingMergeTree(computed_at)
PARTITION BY (model_version, toYYYYMM(trade_date))
ORDER BY (model_version, trade_date);

-- M2 PELT 变点分段
CREATE TABLE IF NOT EXISTS ads.changepoint_segment (
  trade_date      Date,           -- 分段起始日
  model_version   String,      -- pelt-rbf-v1 / pelt-l2-v1
  series          String,      -- vol_20d / mkt_ret_1d
  segment_id      UInt16,
  start_date      Date,
  end_date        Date,
  n_days          UInt16,
  seg_mean        Float64,
  seg_ann_vol     Float64,
  is_changepoint_start UInt8,
  penalty         Float64,
  computed_at     DateTime DEFAULT now()
) ENGINE = ReplacingMergeTree(computed_at)
PARTITION BY (model_version, toYYYYMM(trade_date))
ORDER BY (model_version, series, trade_date);

-- M3 横截面因子打分
CREATE TABLE IF NOT EXISTS dws.stock_factor_score (
  trade_date      Date,
  symbol          String,
  model_version   String,      -- xs-factor-v1
  method          String,      -- equal_weight / ic_weighted
  score           Float64,
  n_valid_factors UInt8,
  z_mom_20d       Nullable(Float64),
  z_mom_60d       Nullable(Float64),
  z_low_vol       Nullable(Float64),
  z_reversal_5d   Nullable(Float64),
  z_ma_dev_20     Nullable(Float64),
  z_drawdown      Nullable(Float64),
  z_low_corr      Nullable(Float64),
  computed_at     DateTime DEFAULT now(),
  available_at    DateTime
) ENGINE = ReplacingMergeTree(computed_at)
PARTITION BY (model_version, toYYYYMM(trade_date))
ORDER BY (model_version, method, trade_date, symbol);

-- 模型产出指标（把 JSON 里的实算指标变成可查询的行）
CREATE TABLE IF NOT EXISTS ads.model_metric (
  model_version   String,
  metric_group    String,      -- fit / persistence / oos / factor_ic / quantile
  metric_name     String,
  metric_value    String,         -- 存原始字符串，避免 float 丢失精度或把 None 变 0
  metric_num      Nullable(Float64),
  evaluated_at    DateTime DEFAULT now()
) ENGINE = ReplacingMergeTree(evaluated_at)
PARTITION BY toYYYYMM(evaluated_at)
ORDER BY (model_version, metric_group, metric_name);