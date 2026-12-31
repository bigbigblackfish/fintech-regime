-- ============================================================
-- 真实数据接入层 —— MySQL（业务数据与元数据）
--
-- 与 01_schema.sql 的关系：
--   01_schema.sql 是赛题「数据模型设计」的骨架（元数据 / 血缘 / 契约）
--   本文件是 B5/B6/B7「真实数据接入」落地所需的业务表
--
-- ★ 为什么行情不在这里：
--   按技术方案 §2.5，时序数据归 ClickHouse。119,490 行日线放 MySQL
--   会让「滚动 20 日」横截面查询退化成全表扫描，且与既有 data-svc
--   的读取路径不一致。故行情落 ods.market_bar（ClickHouse），
--   本文件只承载维表、低频业务数据与展示用数据。
--
-- ★ 时点正确性：
--   每张事实表都带 available_at ——「这条记录何时对外可得」，
--   而不是「它描述哪个时间」。宏观数据二者能差 15 天以上。
--
-- 幂等：全部 CREATE TABLE IF NOT EXISTS / INSERT ... ON DUPLICATE KEY UPDATE，
--       可重复执行。
-- ============================================================

USE regime;

-- ------------------------------------------------------------
-- 1. 标的维表（含行业分类）
--    对应数据需求 D1 的元数据侧：横截面统计与板块归因都需要
--    先知道「这个 symbol 是股票还是指数、属于哪个申万行业」。
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS dim_instrument
(
    symbol         VARCHAR(16)  NOT NULL COMMENT '内部代码，如 600519.SH',
    sec_code       VARCHAR(16)  NOT NULL COMMENT '6 位交易代码，如 600519',
    exchange       VARCHAR(8)   NOT NULL COMMENT 'SH/SZ/BJ',
    name           VARCHAR(64)  NOT NULL COMMENT '中文简称',
    asset_type     ENUM('EQUITY','INDEX','FUND','BOND','COMMODITY','FX','FUTURE')
                   NOT NULL DEFAULT 'EQUITY' COMMENT '标准资产编码，见 packages/core/asset_code.py',
    board          VARCHAR(32)  COMMENT '板块：主板/创业板/科创板/北交所',
    sw_l1_code     VARCHAR(16)  COMMENT '申万一级行业代码，如 340000',
    sw_l1_name     VARCHAR(64)  COMMENT '申万一级行业名称，如 食品饮料',
    sw_l2_name     VARCHAR(64)  COMMENT '申万二级行业名称',
    sw_l3_name     VARCHAR(64)  COMMENT '申万三级行业名称',
    in_hs300       TINYINT(1)   NOT NULL DEFAULT 0 COMMENT '是否沪深300成分股',
    data_class     ENUM('PUBLIC','INTERNAL','RESTRICTED') NOT NULL DEFAULT 'PUBLIC',
    updated_at     DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3)
                   ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (symbol),
    UNIQUE KEY uk_seccode (sec_code, exchange),
    KEY idx_type  (asset_type),
    KEY idx_sw1   (sw_l1_code),
    KEY idx_hs300 (in_hs300)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT '维表：标的主数据与申万行业分类';

-- ------------------------------------------------------------
-- 2. 交易日历（D7，底座必需）
--
-- ★ 为什么必须有：没有它，「滚动 20 日」「连续 3 日」是按自然日
--   还是按交易日算，结论完全不同。国庆长假按自然日切会把
--   20 个交易日窗口算成 24 天。
--
--   is_source_derived=1 表示该行来自「行情实际有成交的日期集合」
--   （自上证指数日线反推），而非外部节假日表；holiday_name 为空
--   表示非交易日但无法判定具体节日名，已在文档中声明。
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS dim_calendar
(
    cal_date          DATE         NOT NULL,
    is_trading_day    TINYINT(1)   NOT NULL COMMENT '1=交易日 0=非交易日',
    prev_trading_day  DATE         COMMENT '上一个交易日',
    next_trading_day  DATE         COMMENT '下一个交易日',
    -- 有符号：非交易日用 -1 作哨兵值（与 dws.daily_features 的
    -- *_staleness_days DEFAULT -1 保持同一套「无值」约定）。
    -- 若用 INT UNSIGNED，-1 会直接报 1264 Out of range。
    trading_day_index INT COMMENT '自窗口起点起的交易日序号，滚动窗口用；非交易日为 -1',
    ym                 CHAR(7)      COMMENT 'YYYYMM，与行情月分区对齐',
    day_of_week       TINYINT      COMMENT '1=周一 .. 7=周日',
    holiday_name      VARCHAR(32)  COMMENT '法定节假日名，非交易日时尽量填写',
    is_source_derived TINYINT(1)   NOT NULL DEFAULT 1
                       COMMENT '1=由行情实际成交日反推 0=外部节假日表',
    updated_at        DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3)
                      ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (cal_date),
    KEY idx_trading (is_trading_day, cal_date),
    KEY idx_tdidx   (trading_day_index)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT '维表：交易日历（滚动窗口与 PIT 对齐的底座）';

-- ------------------------------------------------------------
-- 3. 宏观指标（数据需求 D2）
--
-- ★ 本项目时点正确性的主战场。
--   period_end    = 统计期结束日（数据「说的是哪个月」）
--   release_date  = 发布日（数据「什么时候公开的」）
--   两者相差可达 15 天以上。若按 period_end 对齐历史行情，
--   模型在 8 月底就能「看到」9 月 10 日才公布的 8 月 CPI —— 前视偏差。
--
-- release_date_source 显式区分两种来源：
--   'mcp'            数据源直接提供发布日（最可信）
--   'statutory_rule' 按国家统计局/央行常规发布规律推算（次优，已标注）
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ods_macro_indicator
(
    indicator_code      VARCHAR(64)  NOT NULL COMMENT '指标代码，如 110166523',
    indicator_name      VARCHAR(128) NOT NULL COMMENT '指标名称',
    frequency           ENUM('D','W','M','Q') NOT NULL DEFAULT 'M',
    unit                VARCHAR(32)  COMMENT '单位，如 %/亿元',
    period_end          DATE         NOT NULL COMMENT '统计期结束日',
    release_date        DATE         NOT NULL COMMENT '公开发布日',
    release_date_source ENUM('mcp','statutory_rule','unknown')
                         NOT NULL DEFAULT 'unknown' COMMENT '★ 发布日来源可信度',
    value               DOUBLE      NOT NULL COMMENT '指标值',
    yoy                 DOUBLE      COMMENT '同比 %，源提供时填充',
    mom                 DOUBLE      COMMENT '环比 %，源提供时填充',
    available_at        DATETIME(3)  NOT NULL COMMENT '★ 可得时刻（发布时刻，默认发布日 09:30）',
    stat_source         VARCHAR(64)  COMMENT '原始数据来源，如 国家统计局',
    ingested_at         DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    data_class          ENUM('PUBLIC','INTERNAL','RESTRICTED')
                        NOT NULL DEFAULT 'PUBLIC',
    PRIMARY KEY (indicator_code, period_end),
    KEY idx_release   (release_date),
    KEY idx_avail     (indicator_code, available_at),
    KEY idx_name      (indicator_name, period_end)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT 'ODS：宏观指标原始序列（含发布日，时点正确性的锚）';

-- ------------------------------------------------------------
-- 4. 新闻 / 资讯（数据需求 D3 / D4）
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ods_news
(
    doc_id        VARCHAR(64)  NOT NULL COMMENT '文档唯一 ID',
    title         VARCHAR(512) NOT NULL COMMENT '标题',
    summary       MEDIUMTEXT   COMMENT '正文全文，采集不截断',
    publish_time  DATETIME(3)  NOT NULL COMMENT '发布时间',
    available_at  DATETIME(3)  NOT NULL COMMENT '★ 可得时刻，默认=发布时间',
    source_name   VARCHAR(64)  COMMENT '来源，如 财联社/新浪财经',
    channel       ENUM('news','hot_topic','research','announcement','social')
                  NOT NULL DEFAULT 'news' COMMENT '采集通道',
    category      VARCHAR(32)  COMMENT '宏观/行业/公司/市场/政策/策略',
    entities      TEXT         COMMENT '关联标的或板块，分号分隔',
    url           VARCHAR(1024) COMMENT '原文链接',
    content_ref   VARCHAR(255) COMMENT '正文在 MinIO 的引用（RESTRICTED 时必填）',
    ingested_at   DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    data_class    ENUM('PUBLIC','INTERNAL','RESTRICTED')
                  NOT NULL DEFAULT 'PUBLIC',
    PRIMARY KEY (doc_id),
    KEY idx_pubtime  (publish_time),
    KEY idx_avail    (available_at),
    KEY idx_category (category, publish_time)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT 'ODS：新闻与资讯';

-- ------------------------------------------------------------
-- 5. 舆情情绪打分（D3）
--
-- ★ 采用词典法而非黑盒模型，理由是可解释：
--   答辩时能逐条说清「这条新闻为什么被判负面」，
--   比给一个来源不明的分数更有说服力。
--   sentiment_method 记录算法版本，便于回溯与对比。
--
-- score 取值 [-1, 1]：
--   score = (positive_hits - negative_hits) / (positive_hits + negative_hits)
--   否定词（negator_count > 0）会翻转极性，已在打分函数中处理。
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ods_news_sentiment
(
    doc_id          VARCHAR(64)  NOT NULL,
    sentiment_score FLOAT      NOT NULL COMMENT '[-1,1]，正=利好',
    sentiment_label ENUM('POSITIVE','NEUTRAL','NEGATIVE','MIXED')
                     NOT NULL DEFAULT 'NEUTRAL',
    positive_hits   SMALLINT UNSIGNED NOT NULL DEFAULT 0 COMMENT '正面词命中数',
    negative_hits   SMALLINT UNSIGNED NOT NULL DEFAULT 0 COMMENT '负面词命中数',
    negator_count   SMALLINT UNSIGNED NOT NULL DEFAULT 0 COMMENT '否定词命中数',
    matched_terms   TEXT         COMMENT '命中的词，逗号分隔——可解释性关键',
    sentiment_method VARCHAR(32) NOT NULL DEFAULT 'dict-cn-fin-v1'
                     COMMENT '打分算法版本',
    computed_at     DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (doc_id),
    KEY idx_score (sentiment_score),
    KEY idx_label (sentiment_label)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT 'ODS：舆情情绪打分（词典法，可解释）';

-- ------------------------------------------------------------
-- 6. 资金流向（数据需求 D6，增强项）
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ods_fund_flow_daily
(
    trade_date        DATE    NOT NULL,
    security_code     VARCHAR(16) NOT NULL COMMENT '6 位代码',
    security_name     VARCHAR(64)  COMMENT '简称',
    main_net_inflow   DOUBLE      COMMENT '主力净流入（元）',
    main_net_ratio    DOUBLE      COMMENT '主力净占比 %',
    super_large_net   DOUBLE      COMMENT '超大单净额（元）',
    large_net         DOUBLE      COMMENT '大单净额（元）',
    medium_net        DOUBLE      COMMENT '中单净额（元）',
    small_net         DOUBLE      COMMENT '小单净额（元）',
    available_at      DATETIME(3)  NOT NULL COMMENT '★ 盘后可得',
    source            VARCHAR(32)  NOT NULL DEFAULT 'JY_FUNDFLOW',
    data_class        ENUM('PUBLIC','INTERNAL','RESTRICTED')
                      NOT NULL DEFAULT 'PUBLIC',
    PRIMARY KEY (trade_date, security_code),
    KEY idx_date (trade_date)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT 'ODS：个股资金流向（日频）';

-- ------------------------------------------------------------
-- 7. 北向资金（沪深港通）通道日度汇总（D6）
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ods_northbound_daily
(
    trade_date     DATE    NOT NULL,
    channel        VARCHAR(16) NOT NULL COMMENT '沪股通/深股通/陆股通',
    buy_amount     DOUBLE      COMMENT '买入成交额（元）',
    sell_amount    DOUBLE      COMMENT '卖出成交额（元）',
    net_buy_amount DOUBLE      COMMENT '净买入额（元）',
    quota_limit    DOUBLE      COMMENT '当日额度上限（元）',
    available_at   DATETIME(3)  NOT NULL COMMENT '★ 盘后可得',
    source         VARCHAR(32)  NOT NULL DEFAULT 'JY_HSGT',
    PRIMARY KEY (trade_date, channel),
    KEY idx_date (trade_date)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT 'ODS：北向资金通道日度汇总';