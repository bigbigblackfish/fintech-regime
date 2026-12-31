-- ============================================================
-- ClickHouse 初始化脚本 —— 时序数据层
--
-- 对应技术方案 §2.5：ClickHouse 只承载时序数据。
--   ods.market_bar          多资产时序行情
--   dws.daily_features      日频特征宽表（时点正确的宏观对齐）
--   ods.data_quality_metric 数据质量探针检查时序
--   ads.regime_verdict      状态判定与证据链
--
-- ★ 落成真实数据库：赛题要求「数据分层 ODS/DWD/DWS/ADS」，
--   这里用四个独立 database 落地，而非只在文档里描述——
--   前端血缘下钻能跨库展示完整加工链路，评审可直接验证。
--
-- 执行方式（由 bootstrap.sh 自动调用）：
--   docker exec -i ch-regime clickhouse-client --user "$CH_USER" \
--       --password "$CH_PASSWORD" < 01_tables.sql
--
-- 内存约束见 deploy/clickhouse/lowmem.d/lowmem.xml
-- ============================================================

-- ------------------------------------------------------------
-- 0. 数据分层：建库
-- ------------------------------------------------------------
CREATE DATABASE IF NOT EXISTS ods;   -- 贴源层：不做加工，可回溯
CREATE DATABASE IF NOT EXISTS dwd;   -- 明细层：清洗标准化后
CREATE DATABASE IF NOT EXISTS dws;   -- 汇总层：特征宽表
CREATE DATABASE IF NOT EXISTS ads;   -- 应用层：状态判定结果

-- ------------------------------------------------------------
-- 1. ODS 层：多资产时序行情
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ods.market_bar
(
    symbol       LowCardinality(String)  COMMENT '标的代码',
    trade_date   Date                     COMMENT '交易日',
    open         Float64,
    high         Float64,
    low          Float64,
    close        Float64,
    volume       Float64,
    -- ★ 时点正确的锚点：真实可得时刻，而非统计期结束日
    available_at DateTime64(3, 'Asia/Shanghai'),
    ingested_at  DateTime64(3, 'Asia/Shanghai') DEFAULT now64(3),
    source       LowCardinality(String)   COMMENT '数据源',
    -- ★ 数据分级标签，直接存在行上，下游查询与导出自动继承
    data_class   LowCardinality(String) DEFAULT 'PUBLIC',
    -- ★ 质量位图，便于质量探针高频扫描免 join
    --   主链 MCP ETL 实写语义（etl_transform.quality_flags，2026-11-22 核对）：
    --   bit0=缺价  bit1=价格越界  bit2=非正价  bit3=零成交
    --   备链影子表另用 bit3=迟到做闸门（backup_feed/quality.py），只提升 flags=0 行进主表
    quality_flags UInt8 DEFAULT 0,
    lineage_key  String                   COMMENT '溯源键'
)
ENGINE = ReplacingMergeTree(ingested_at)   -- 按 ingested_at 去重，兜底幂等
PARTITION BY toYYYYMM(trade_date)         -- ★ 按月分区，查询自动分区裁剪
ORDER BY (symbol, trade_date)             -- ★ 排序键命中稀疏主索引
TTL trade_date + INTERVAL 6 YEAR           -- 保留到 2021-01-01；5 年在 2026-10 会清掉当年一季度
SETTINGS index_granularity = 8192
COMMENT 'ODS：多资产时序行情';

-- 覆盖索引：按日期范围取全市场横截面（状态识别的核心查询模式）
ALTER TABLE ods.market_bar
    ADD INDEX IF NOT EXISTS idx_date trade_date TYPE minmax GRANULARITY 4;

-- ------------------------------------------------------------
-- 1b. ODS 层：流式死信
-- ------------------------------------------------------------
-- ★ 为什么必须有这张表：Flink 作业遇到脏数据时，「静默丢弃」和「记下来」
--   是两种完全不同的运维体验。静默丢弃的结果是某天发现指标莫名少了几条，
--   却无从查起；落成死信表后，拒收规则、原始报文、发生时间全部可回溯，
--   还能按 reject_rule 聚合出「上游哪类字段在持续出错」。
--   本表由 deploy/flink/jobs 的 MarketBarJob 写入。
CREATE TABLE IF NOT EXISTS ods.market_bar_reject
(
    rejected_at   DateTime64(3, 'Asia/Shanghai') DEFAULT now64(3),
    source_topic  LowCardinality(String) COMMENT '来源 Kafka 主题',
    reject_rule   LowCardinality(String) COMMENT '拒收规则名，如 OHLC_INCONSISTENT',
    reject_detail String                 COMMENT '人类可读的拒收原因',
    source        LowCardinality(String) COMMENT '固定 FLINK_REJECT',
    raw_payload   String                 COMMENT '原始报文（已截断）'
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(rejected_at)
ORDER BY (reject_rule, rejected_at)
SETTINGS index_granularity = 8192
COMMENT 'ODS：行情流死信（脏数据不静默丢弃）';

-- ------------------------------------------------------------
-- 2. DWS 层：日频特征宽表
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS dws.daily_features
(
    trade_date  Date,
    symbol      LowCardinality(String),

    -- 分布特征
    ret_1d   Float64,   -- 日收益率
    ret_5d   Float64,
    vol_20d  Float64 COMMENT '20 日年化波动率',
    vol_60d  Float64,

    -- 动量与趋势
    mom_20d   Float64,  -- 20 日动量
    mom_60d   Float64,
    ma_dev_20 Float64 COMMENT '20 日均线偏离',
    ma_dev_60 Float64,

    -- 相关性结构
    vol_dispersion Float64 COMMENT '横截面波动率离散度',
    corr_to_mkt_60d Float64,

    -- 风险相关
    downside_vol_20d Float64,
    max_drawdown_60d  Float64,

    -- ★ 时点正确的宏观对齐（as-of join，详见 point_in_time.py）
    pmi_manufacturing Float64,
    cpi_yoy           Float64,
    m2_yoy            Float64,
    shibor_3m         Float64,

    -- ★ 陈旧度：宏观数据发布时滞可达 15 天以上，
    --   模型必须显式知道"这个特征是多久以前的"
    pmi_staleness_days    Int16 DEFAULT -1,
    cpi_staleness_days    Int16 DEFAULT -1,
    m2_staleness_days     Int16 DEFAULT -1,
    shibor_staleness_days Int16 DEFAULT -1,

    -- 血缘与版本
    feature_version LowCardinality(String),
    computed_at      DateTime64(3, 'Asia/Shanghai') DEFAULT now64(3),

    -- ★★★ 特征「真实可得时刻」——时点正确性的一等元数据（创新点一）
    --   之前这张表只有 computed_at（什么时候算出来的）却没有 available_at
    --   （什么时候外界能看到的），于是 as-of join 无从下手：
    --   前视偏差的根源正是把「统计期结束日」当成「可得时刻」，
    --   宏观数据二者能差 15 天以上。少了这一列，所谓时点正确只是口号。
    --   语义约定：= 该行所有特征对外可被读取的最早时刻，
    --   取各输入源可得时刻的 max（最晚的那个才真正可用）。
    available_at     DateTime64(3, 'Asia/Shanghai') DEFAULT toDateTime64(trade_date, 3, 'Asia/Shanghai')
)
ENGINE = ReplacingMergeTree(computed_at)
PARTITION BY toYYYYMM(trade_date)
ORDER BY (symbol, trade_date)
SETTINGS index_granularity = 8192
COMMENT 'DWS：日频特征宽表（available_at 为时点正确性的一等元数据）';

ALTER TABLE dws.daily_features
    ADD INDEX IF NOT EXISTS idx_date trade_date TYPE minmax GRANULARITY 4;

-- ------------------------------------------------------------
-- 3. ODS 层：数据质量探针检查时序
--    留在 ClickHouse 的理由：它记录的正是"质量检查的时序"，
--    前端要按时间区间聚合画质量趋势图（见技术方案 §2.5）
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ods.data_quality_metric
(
    checked_at   DateTime64(3, 'Asia/Shanghai') DEFAULT now64(3),
    dataset      LowCardinality(String),
    dimension    LowCardinality(String) COMMENT '完整性/一致性/时效性/准确性',
    metric_name  LowCardinality(String),
    metric_value Float64,
    threshold    Float64,
    is_breached  UInt8 COMMENT '0=正常 1=越界',
    detail       String COMMENT '违规样本摘要',
    -- 质量指标本身也带分级，供合规层继承
    data_class   LowCardinality(String) DEFAULT 'INTERNAL'
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(checked_at)
ORDER BY (dataset, dimension, checked_at)
SETTINGS index_granularity = 8192
COMMENT '数据质量探针检查时序';

-- ------------------------------------------------------------
-- 4. 状态判定结果表
--    每次 Regime 判定连同证据链一并落库，满足可追溯要求
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ads.regime_verdict
(
    trade_date            Date,
    regime                LowCardinality(String) COMMENT 'BEAR/BULL/RANGE/STRESS',
    confidence            Float32 COMMENT 'HMM 后验概率',
    margin_to_next        Float32 COMMENT '与次高状态的概率差（区分度）',
    stability_days        UInt16 COMMENT '该状态已持续天数',
    changepoint_confirmed UInt8  COMMENT 'PELT 变点检测是否独立确认',
    attributions          String  COMMENT 'JSON 数组：特征归因',
    model_version         LowCardinality(String) COMMENT '★ 证据链：模型版本',
    data_asof             Date    COMMENT '★ 证据链：数据截止日',
    compute_latency_ms    Float32,
    computed_at           DateTime64(3, 'Asia/Shanghai') DEFAULT now64(3)
)
ENGINE = ReplacingMergeTree(computed_at)
PARTITION BY toYYYYMM(trade_date)
ORDER BY trade_date
COMMENT 'ADS：市场状态判定与证据链';
