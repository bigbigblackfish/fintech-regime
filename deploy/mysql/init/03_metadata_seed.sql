-- ============================================================
-- 真实数据接入 —— 元数据登记（MySQL）
--
-- 作用：把本轮新落地的 6 张表与 2 张 ClickHouse 表登记进
--   dataset_contract / feature_registry / field_lineage，
-- 使前端「血缘下钻」能跨库展示完整加工链路。
--
-- 幂等：INSERT ... ON DUPLICATE KEY UPDATE，可重复执行。
-- ============================================================

USE regime;

-- 旧库若经 Git Bash 管道建表，category 枚举会被写成双重编码，后续中文插入会被截断。
-- 表为空或取值已正确时，这条把枚举改回脚本原文。
ALTER TABLE feature_registry
  MODIFY category ENUM('分布','动量','相关性','风险','宏观') NOT NULL;

ALTER TABLE field_lineage
  MODIFY layer ENUM('ODS','DWD','DWS','ADS','DIM') NOT NULL COMMENT '所属数据分层';

-- ------------------------------------------------------------
-- 1. 数据集契约：补登本轮新增表
--    （文档 §2.6 第 6 条记录过「7 条契约未登记 ads.regime_verdict
--      与 ods.market_bar_reject」，本轮一并补上）
-- ------------------------------------------------------------
INSERT INTO dataset_contract
    (dataset, schema_version, storage_engine, data_class, description,
     primary_key_cols, owner)
VALUES
    ('ods.market_bar_reject',   '1.0', 'clickhouse', 'INTERNAL',
     '行情流死信：脏数据不静默丢弃，按拒收规则可回溯',
     JSON_ARRAY('rejected_at','reject_rule'), 'etl-pipeline'),
    ('ads.regime_verdict',      '1.0', 'clickhouse', 'INTERNAL',
     '市场状态判定结果与证据链（当前仍为规则基线，非 HMM 输出）',
     JSON_ARRAY('trade_date'), 'model-svc'),
    ('ods.market_breadth',      '1.0', 'clickhouse', 'PUBLIC',
     '市场横截面宽度：涨跌家数/涨跌停/站上均线比例/成交额合计，状态识别直接输入',
     JSON_ARRAY('trade_date'), 'etl-pipeline'),
    ('ods.macro_indicator',     '1.0', 'clickhouse', 'PUBLIC',
     '宏观指标时序，含 period_end 与 release_date 两套时间轴，as-of join 的右表',
     JSON_ARRAY('indicator_code','period_end'), 'etl-pipeline'),
    ('dim.instrument',          '1.0', 'mysql',      'PUBLIC',
     '标的主数据与申万三级行业分类，165 条（150 只股 + 15 个指数）',
     JSON_ARRAY('symbol'), 'etl-pipeline'),
    ('dim.calendar',            '1.0', 'mysql',      'PUBLIC',
     '交易日历：滚动窗口与 PIT 对齐的底座，自上证指数实际成交日反推',
     JSON_ARRAY('cal_date'), 'etl-pipeline'),
    ('ods.macro_indicator.mysql','1.0', 'mysql',     'PUBLIC',
     '宏观指标业务视图：带 release_date_source 可信度标注，供前端与血缘下钻',
     JSON_ARRAY('indicator_code','period_end'), 'etl-pipeline'),
    ('ods.news',                '1.0', 'mysql',      'PUBLIC',
     '新闻与资讯 2646 条（news/hot_topic/research 三通道），2026-07-01~10-06',
     JSON_ARRAY('doc_id'), 'etl-pipeline'),
    ('ods.news_sentiment',      '1.0', 'mysql',      'PUBLIC',
     '舆情情绪打分（词典法 dict-cn-fin-v1），含命中词以便解释',
     JSON_ARRAY('doc_id'), 'etl-pipeline'),
    ('ods.fund_flow_daily',     '1.0', 'mysql',      'PUBLIC',
     '个股资金流向日频（主力/超大单/大单/中单/小单净额），2026-07-01~09-30',
     JSON_ARRAY('trade_date','security_code'), 'etl-pipeline')
ON DUPLICATE KEY UPDATE
    description     = VALUES(description),
    primary_key_cols= VALUES(primary_key_cols),
    owner           = VALUES(owner);

-- ------------------------------------------------------------
-- 2. 数据来源契约：诚实登记真实数据源
--    单独成表是因为「数据从哪来」是赛题任务一的核心举证点，
--    不能只混在 description 里。
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS dataset_source
(
    dataset        VARCHAR(64)  NOT NULL,
    provider       VARCHAR(64)  NOT NULL COMMENT 'MCP 服务商',
    tool           VARCHAR(128) NOT NULL COMMENT '具体工具名',
    access_path    VARCHAR(64)  NOT NULL COMMENT '接入方式',
    collected_at   DATETIME     NOT NULL COMMENT '采集时刻',
    row_count      INT UNSIGNED NOT NULL DEFAULT 0,
    time_span      VARCHAR(64)  COMMENT '覆盖时间范围',
    quality_note   TEXT         COMMENT '已知质量问题，如实登记',
    PRIMARY KEY (dataset, provider, tool),
    KEY idx_provider (provider)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT '数据集来源契约（真实数据举证）';

INSERT INTO dataset_source
    (dataset, provider, tool, access_path, collected_at, row_count, time_span, quality_note)
VALUES
    ('ods.market_bar', 'Gangtise', 'mcp__http-service-gangtise__quote', 'MCP tool call',
     '2026-10-06 17:00:00', 119490, '2023-10-09 ~ 2026-09-30',
     '股票为前复权(qfq)，指数为不复权(raw)；两者不可混算收益率。'
     '001391.SZ 国货航因上市较晚仅 426 行。'),
    ('dim.instrument', '聚源 JY', 'mcp__http-service-JY__FinQuery', 'MCP tool call',
     '2026-10-06 17:00:00', 165, '快照 2026-10-06',
     '申万 2021 版三级分类，行业代码与名称均取自接口返回值。'),
    ('ods.macro_indicator', '聚源 JY', 'mcp__http-service-JY__MacroIndustryData', 'MCP tool call',
     '2026-10-06 17:00:00', 1508, '2023-01-03 ~ 2026-09-30',
     '★ release_date 全部为 statutory_rule（按发布规律推算），'
     '两套 MCP 均不提供发布日字段；PMI 实际为月末发布，与「次月10日」规则有偏差。'
     'M1 同比 2025-01 起口径变更（1位小数→6位小数）。'),
    ('ods.news', '聚源 JY + Gangtise', 'NewsDataQuery / hot_topic / FinancialResearchReport',
     'MCP streamable-http', '2026-10-06 17:00:00', 2646, '2026-07-01 ~ 2026-10-06',
     'hot_topic 服务端限制约 29 天回溯，2026-07/08 无覆盖；'
     'NewsDataQuery 无日期过滤，用月份定向查询补足；url 字段全空。'),
    ('ods.fund_flow_daily', 'Gangtise', 'mcp__http-service-gangtise__fund_flow', 'MCP tool call',
     '2026-10-06 17:00:00', 9750, '2026-07-01 ~ 2026-09-30',
     '总净流入字段恒为 0（源未计算），主力净流入可用。')
ON DUPLICATE KEY UPDATE
    row_count     = VALUES(row_count),
    time_span     = VALUES(time_span),
    quality_note  = VALUES(quality_note);

-- ------------------------------------------------------------
-- 3. 特征注册表：补登本轮真实数据新增/实测的特征
--    文档 §2.6 第 7 条记录 corr_to_mkt_60d / vol_dispersion
--    两列「未注册」，本轮已实算，补登记。
-- ------------------------------------------------------------
INSERT INTO feature_registry
    (feature_name, feature_version, display_name, description, category, dtype,
     owner, code_ref, upstream_refs, staleness_sensitive, status)
VALUES
    ('ret_1d', '2.0.0', '日收益率', '个股当日收盘相对前收盘的收益率', '动量', 'float',
     'etl-pipeline', 'deploy/seed/realdata/etl_transform.py:build_features',
     JSON_ARRAY('ods.market_bar.close'), 0, 'active'),
    ('ret_5d', '2.0.0', '5日收益率', '近 5 个交易日累计收益率', '动量', 'float',
     'etl-pipeline', 'deploy/seed/realdata/etl_transform.py:build_features',
     JSON_ARRAY('ods.market_bar.close'), 0, 'active'),
    ('mom_20d', '2.0.0', '20日动量', '近 20 个交易日累计收益率', '动量', 'float',
     'etl-pipeline', 'deploy/seed/realdata/etl_transform.py:build_features',
     JSON_ARRAY('ods.market_bar.close'), 0, 'active'),
    ('mom_60d', '2.0.0', '60日动量', '近 60 个交易日累计收益率', '动量', 'float',
     'etl-pipeline', 'deploy/seed/realdata/etl_transform.py:build_features',
     JSON_ARRAY('ods.market_bar.close'), 0, 'active'),
    ('vol_20d', '2.0.0', '20日年化波动率', '20 日收益率标准差年化（×√252）', '风险', 'float',
     'etl-pipeline', 'deploy/seed/realdata/etl_transform.py:build_features',
     JSON_ARRAY('ods.market_bar.close'), 0, 'active'),
    ('vol_60d', '2.0.0', '60日年化波动率', '60 日收益率标准差年化（×√252）', '风险', 'float',
     'etl-pipeline', 'deploy/seed/realdata/etl_transform.py:build_features',
     JSON_ARRAY('ods.market_bar.close'), 0, 'active'),
    ('downside_vol_20d', '2.0.0', '下行波动率', '仅用负收益样本计算的 20 日年化波动率', '风险', 'float',
     'etl-pipeline', 'deploy/seed/realdata/etl_transform.py:build_features',
     JSON_ARRAY('ods.market_bar.close'), 0, 'active'),
    ('max_drawdown_60d', '2.0.0', '60日最大回撤', '60 日滚动窗内相对峰值收盘的最大跌幅', '风险', 'float',
     'etl-pipeline', 'deploy/seed/realdata/etl_transform.py:build_features',
     JSON_ARRAY('ods.market_bar.close'), 0, 'active'),
    ('ma_dev_20', '2.0.0', '20日均线偏离', '收盘价相对 20 日均线的偏离度', '分布', 'float',
     'etl-pipeline', 'deploy/seed/realdata/etl_transform.py:build_features',
     JSON_ARRAY('ods.market_bar.close'), 0, 'active'),
    ('ma_dev_60', '2.0.0', '60日均线偏离', '收盘价相对 60 日均线的偏离度', '分布', 'float',
     'etl-pipeline', 'deploy/seed/realdata/etl_transform.py:build_features',
     JSON_ARRAY('ods.market_bar.close'), 0, 'active'),
    ('corr_to_mkt_60d', '2.0.0', '与沪深300相关性', '个股日收益与沪深300日收益的 60 日滚动相关系数', '相关性', 'float',
     'etl-pipeline', 'deploy/seed/realdata/etl_transform.py:build_features',
     JSON_ARRAY('ods.market_bar.close'), 0, 'active'),
    ('vol_dispersion', '2.0.0', '横截面波动率离散度', '当日全市场个股日收益的横截面标准差（市场级，按日广播）',
     '分布', 'float', 'etl-pipeline', 'deploy/seed/realdata/etl_transform.py:build_breadth',
     JSON_ARRAY('ods.market_bar.close'), 0, 'active'),
    ('breadth_adv_ratio', '2.0.0', '上涨家数占比', '当日上涨个股数 / 有行情个股数 × 100', '分布', 'float',
     'etl-pipeline', 'deploy/seed/realdata/etl_transform.py:build_breadth',
     JSON_ARRAY('ods.market_bar.close'), 0, 'active'),
    ('breadth_ma20_ratio', '2.0.0', '站上20日均线比例', '收盘价站上 20 日均线的个股占比 × 100', '分布', 'float',
     'etl-pipeline', 'deploy/seed/realdata/etl_transform.py:build_breadth',
     JSON_ARRAY('ods.market_bar.close'), 0, 'active'),
    ('pmi_manufacturing', '2.0.0', '制造业PMI', '季调制造业采购经理指数，as-of join 对齐到行情日', '宏观', 'float',
     'etl-pipeline', 'deploy/seed/realdata/etl_transform.py:build_features',
     JSON_ARRAY('ods.macro_indicator.value'), 1, 'active'),
    ('cpi_yoy', '2.0.0', 'CPI同比', '居民消费价格指数同比，按发布日 as-of 对齐', '宏观', 'float',
     'etl-pipeline', 'deploy/seed/realdata/etl_transform.py:build_features',
     JSON_ARRAY('ods.macro_indicator.value'), 1, 'active'),
    ('m2_yoy', '2.0.0', 'M2同比', 'M2 货币供应量期末同比，按发布日 as-of 对齐', '宏观', 'float',
     'etl-pipeline', 'deploy/seed/realdata/etl_transform.py:build_features',
     JSON_ARRAY('ods.macro_indicator.value'), 1, 'active'),
    ('shibor_3m', '2.0.0', 'SHIBOR 3个月', '3 个月 SHIBOR 利率月均值', '宏观', 'float',
     'etl-pipeline', 'deploy/seed/realdata/etl_transform.py:build_features',
     JSON_ARRAY('ods.macro_indicator.value'), 1, 'active'),
    ('bond_yield_10y', '2.0.0', '10年期国债收益率', '中债国债到期收益率 10 年期，日频 as-of 对齐', '宏观', 'float',
     'etl-pipeline', 'deploy/seed/realdata/etl_transform.py:build_features',
     JSON_ARRAY('ods.macro_indicator.value'), 1, 'active'),
    ('news_sentiment_1d', '1.0.0', '当日舆情情绪均值', '当日全部新闻情绪分的算术平均', '分布', 'float',
     'etl-pipeline', 'deploy/seed/realdata/sentiment.py:score_one',
     JSON_ARRAY('ods.news.summary','ods.news.title'), 0, 'active')
ON DUPLICATE KEY UPDATE
    display_name       = VALUES(display_name),
    description        = VALUES(description),
    code_ref           = VALUES(code_ref),
    upstream_refs      = VALUES(upstream_refs),
    owner              = VALUES(owner);

-- ------------------------------------------------------------
-- 4. 字段级血缘：真实数据链路的关键边
-- ------------------------------------------------------------
INSERT INTO field_lineage
    (upstream_dataset, upstream_field, downstream_dataset, downstream_field,
     transform, layer, code_ref)
VALUES
    ('ods.market_bar','close','dws.daily_features','ret_1d',
     'close.pct_change() 按 symbol 分组', 'DWS',
     'deploy/seed/realdata/etl_transform.py:build_features'),
    ('ods.market_bar','close','dws.daily_features','ret_5d',
     'close.pct_change(5) 按 symbol 分组', 'DWS',
     'deploy/seed/realdata/etl_transform.py:build_features'),
    ('ods.market_bar','close','dws.daily_features','vol_20d',
     'ret_1d.rolling(20).std() * sqrt(252)', 'DWS',
     'deploy/seed/realdata/etl_transform.py:build_features'),
    ('ods.market_bar','close','dws.daily_features','max_drawdown_60d',
     'close/rolling(60).max() - 1 后取 60 日 rolling min', 'DWS',
     'deploy/seed/realdata/etl_transform.py:build_features'),
    ('ods.market_bar','close','dws.daily_features','corr_to_mkt_60d',
     'ret_1d 与 000300.SH 日收益的 rolling(60).corr()', 'DWS',
     'deploy/seed/realdata/etl_transform.py:build_features'),
    ('ods.market_bar','close','ods.market_breadth','cross_sec_vol',
     '当日全部个股 ret_1d 的横截面 std()', 'ODS',
     'deploy/seed/realdata/etl_transform.py:build_breadth'),
    ('ods.market_bar','close','ods.market_breadth','pct_above_ma20',
     'mean(close > rolling(20).mean()) * 100', 'ODS',
     'deploy/seed/realdata/etl_transform.py:build_breadth'),
    ('ods.macro_indicator','value','dws.daily_features','pmi_manufacturing',
     '★ merge_asof(left=trade_date, right=available_at, direction=backward)：'
     '只取发布日 <= 行情日的值，杜绝前视偏差', 'DWS',
     'deploy/seed/realdata/etl_transform.py:build_features'),
    ('ods.macro_indicator','value','dws.daily_features','cpi_yoy',
     '★ merge_asof backward + release_date 09:30 作为 available_at', 'DWS',
     'deploy/seed/realdata/etl_transform.py:build_features'),
    ('ods.macro_indicator','value','dws.daily_features','m2_yoy',
     '★ merge_asof backward', 'DWS',
     'deploy/seed/realdata/etl_transform.py:build_features'),
    ('ods.macro_indicator','value','dws.daily_features','shibor_3m',
     '★ merge_asof backward（日频序列直接取最近已发布值）', 'DWS',
     'deploy/seed/realdata/etl_transform.py:build_features'),
    ('ods.news','summary','ods.news_sentiment','sentiment_score',
     '词典法 dict-cn-fin-v1：(正面权重-负面权重)/总权重，否定词翻转极性', 'ODS',
     'deploy/seed/realdata/sentiment.py:score_one'),
    ('ods.market_bar','available_at','dim.calendar','is_trading_day',
     '由上证指数实际成交日反推，available_at 固定为当日 15:00', 'DIM',
     'deploy/seed/realdata/etl_transform.py:build_calendar'),
    ('ods.market_bar','symbol','dim.instrument','sw_l1_name',
     '聚源申万行业分类 LEFT JOIN', 'DIM',
     'deploy/seed/realdata/instrument_meta.py')
ON DUPLICATE KEY UPDATE
    transform = VALUES(transform),
    code_ref  = VALUES(code_ref);