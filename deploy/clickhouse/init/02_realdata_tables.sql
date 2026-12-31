-- ============================================================
-- 真实数据接入层 —— ClickHouse 扩展（时序数据）
--
-- 在 01_tables.sql 基础上补三件事：
--   1. ods.market_bar 补 amount / adj_factor / turnover_rate 三列
--      —— 数据需求 D1 明确指出原表缺这三列，其中 adj_factor
--         是复权正确性的前提
--   2. 新增 ods.market_breadth（横截面宽度）—— 状态识别的直接输入
--   3. 行情分区/排序键保持不变，避免大表 ALTER 影响读路径
--
-- ★ 全部幂等：ADD COLUMN IF NOT EXISTS / CREATE TABLE IF NOT EXISTS。
-- ★ ALTER ADD COLUMN 是元数据操作，不触发数据重写，不影响 16GB 本机。
-- ============================================================

-- ------------------------------------------------------------
-- 1. ods.market_bar 补列
--
-- 数据需求清单 D1 原文：「amount 当前表没有，建议补」
-- 「turnover_rate 建议补」「adj_factor 建议补，且是复权正确性的前提」。
--
-- 真实数据接入后这三列确实拿到了值，因此从「建议」变成「已落地」。
-- 存量 DEMO_SEED 行这三列为 0/NULL，不影响查询（下游按需 COALESCE）。
-- ------------------------------------------------------------
ALTER TABLE ods.market_bar ADD COLUMN IF NOT EXISTS
    amount        Float64          DEFAULT 0 COMMENT '成交额（元）';

ALTER TABLE ods.market_bar ADD COLUMN IF NOT EXISTS
    turnover_rate Float64          DEFAULT 0 COMMENT '换手率 %';

ALTER TABLE ods.market_bar ADD COLUMN IF NOT EXISTS
    adj_factor    Float64          DEFAULT 1 COMMENT '后复权因子，前复权序列恒为 1';

-- 真实源标识：区分 DEMO_SEED 与真实行情，避免统计口径混淆
ALTER TABLE ods.market_bar ADD COLUMN IF NOT EXISTS
    is_real       UInt8 DEFAULT 0 COMMENT '★ 1=真实市场数据 0=合成种子';

-- 资产类型：横截面统计时不能把指数和个股混在一起算
-- （这是文档 §2.6 第 4 条已记录的历史问题）
ALTER TABLE ods.market_bar ADD COLUMN IF NOT EXISTS
    asset_type LowCardinality(String) DEFAULT 'EQUITY'
        COMMENT '标准码 EQUITY/INDEX/FUND/BOND/COMMODITY/FX/FUTURE，与 dim_instrument.asset_type 对齐';

-- 本地 quotation.sqlite 从 2021-01-04 起。5 年 TTL 在 2026-10 会删掉 2021 年前三季度。
ALTER TABLE ods.market_bar MODIFY TTL trade_date + INTERVAL 6 YEAR;

-- ------------------------------------------------------------
-- 2. ODS：市场横截面宽度
--
-- ★ 为什么单独建表而不是每次实时聚合：
--   119,490 行 × 726 个交易日的横截面聚合每次都要扫全表；
--   而「涨跌家数 / 涨停家数 / 站上均线比例」正是状态识别每天
--   都要读的指标，属于典型的读多写少。预聚合后单行即取。
--
-- ★ 时点语义：available_at = 当日 15:00 收盘后（与日线一致）。
--   盘中看到的「涨跌家数」是实时快照，不是这张表的日频值。
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ods.market_breadth
(
    trade_date      Date                     COMMENT '交易日',
    n_equities      UInt16                   COMMENT '当日有行情的个股数',
    n_advancers     UInt16                   COMMENT '上涨家数',
    n_decliners     UInt16                   COMMENT '下跌家数',
    n_unchanged     UInt16                   COMMENT '平盘家数',
    n_limit_up      UInt16                   COMMENT '涨停家数（收盘涨幅 >= 9.8%）',
    n_limit_down    UInt16                   COMMENT '跌停家数（收盘跌幅 <= -9.8%）',
    pct_above_ma20  Float32                  COMMENT '站上 20 日均线比例 0-100',
    pct_above_ma60  Float32                  COMMENT '站上 60 日均线比例 0-100',
    median_ret_1d   Float32                  COMMENT '个股日收益中位数 %',
    mean_ret_1d     Float32                  COMMENT '个股日收益均值 %',
    cross_sec_vol   Float32                  COMMENT '横截面收益率标准差 %',
    amount_total    Float64                  COMMENT '全市场成交额合计（元）',
    available_at    DateTime64(3, 'Asia/Shanghai') COMMENT '★ 当日 15:00 收盘后',
    computed_at     DateTime64(3, 'Asia/Shanghai') DEFAULT now64(3),
    data_class      LowCardinality(String)   DEFAULT 'PUBLIC'
)
ENGINE = ReplacingMergeTree(computed_at)
PARTITION BY toYYYYMM(trade_date)
ORDER BY trade_date
COMMENT 'ODS：市场横截面宽度（状态识别的直接输入）';

-- ------------------------------------------------------------
-- 3. ODS：宏观指标序列
--
-- ★ 与 MySQL ods_macro_indicator 的分工：
--   ClickHouse 侧存「全量时序」，供特征作业做 as-of join；
--   MySQL 侧存「带发布日历元数据的业务表」，供前端与血缘下钻。
--   两边由同一个 ETL 脚本同源写入，indicator_code + period_end 对齐。
--
-- ★ available_at 的取法：发布日 09:30（北京时间）。
--   这是口径约定而非源数据给定，release_date_source 列如实记录来源。
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ods.macro_indicator
(
    indicator_code      LowCardinality(String)  COMMENT '指标代码',
    indicator_name      String                  COMMENT '指标名称',
    frequency           LowCardinality(String)  COMMENT 'D/W/M/Q',
    unit                String                  COMMENT '单位',
    period_end          Date                    COMMENT '★ 统计期结束日',
    release_date        Date                    COMMENT '★ 公开发布日',
    release_date_source LowCardinality(String)  COMMENT 'mcp/statutory_rule/unknown',
    value               Float64                 COMMENT '指标值',
    available_at        DateTime64(3, 'Asia/Shanghai') COMMENT '★ 可得时刻=发布日 09:30',
    stat_source         LowCardinality(String)  COMMENT '国家统计局/中国人民银行',
    ingested_at         DateTime64(3, 'Asia/Shanghai') DEFAULT now64(3),
    data_class          LowCardinality(String)   DEFAULT 'PUBLIC'
)
ENGINE = ReplacingMergeTree(ingested_at)
PARTITION BY toYYYYMM(period_end)
ORDER BY (indicator_code, period_end)
COMMENT 'ODS：宏观指标时序（as-of join 的右表）';

-- ------------------------------------------------------------
-- 4. ADS：状态识别结果的 available_at 补列
--
-- 文档 §2.6 第 11 条已记录：ads.regime_verdict 只有 data_asof(Date)，
-- 没有 available_at(DateTime)，与另两表粒度不对称，导致
-- 「证据链截止到哪一刻」无法精确回答。这里补齐。
-- ------------------------------------------------------------
ALTER TABLE ads.regime_verdict ADD COLUMN IF NOT EXISTS
    available_at DateTime64(3, 'Asia/Shanghai')
    COMMENT '★ 证据链可得时刻 = data_asof 当日 15:00（日线口径）';

-- ------------------------------------------------------------
-- 5. DWS：补相关性特征列的落地说明
--
-- corr_to_mkt_60d / vol_dispersion 两列在 01_tables.sql 中已存在，
-- 但文档 §2.6 第 7 条记录它们「未注册进 feature_registry」。
-- 本轮由 ETL 重算后，会在 MySQL feature_registry 中补登记。
-- ------------------------------------------------------------