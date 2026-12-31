DELETE FROM ingestion_schedule;
INSERT INTO ingestion_schedule (schedule_id, dataset, freq, run_at, depends_on, slo_lag_days, enabled, note) VALUES
('sch_market_bar',      'ods.market_bar',        'DAILY',  '17:30', 'sch_macro',      1, 1, '收盘后拉日K；A股 15:00 收盘，17:30 留缓冲'),
('sch_macro',           'ods.macro_indicator',   'DAILY',  '09:30', NULL,            3, 1, '日频利率类（Shibor/中债）每日 9:30 后可得；月频类按发布日历走'),
('sch_news',            'ods_news',              'HOURLY', '每 30 分钟', 'sch_market_bar', 0, 1, '舆情为实时流，每 30 分钟增量落盘（按 available_at）'),
('sch_sentiment',       'ods_news_sentiment',    'DAILY',  '05:00', 'sch_news',       1, 1, '在 news 落盘后重算情感，依赖 news 完成'),
('sch_fund_flow',       'ods_fund_flow_daily',   'DAILY',  '20:45', 'sch_market_bar', 1, 1, 'Gangtise fund_flow 增量：只补已跟踪代码，不扩到全市场'),
('sch_daily_features',  'dws.daily_features',    'DAILY',  '19:00', 'sch_market_bar', 1, 1, '依赖行情+宏观；宏观 as-of join 左键 15:00 backward'),
('sch_quality_probe',   'ods.data_quality_metric','DAILY', '20:00', 'sch_daily_features', 0, 1, '在全部 ODS/DWS 完成后统一跑质量探针'),
('sch_crossasset',      'ods.market_bar',        'DAILY',  '20:30', NULL,            1, 1, '债券/商品/汇率日频；错峰让出 sch_market_bar 预估满窗 17:30–20:30；MCP 采集 collect_mcp_crossasset + pipeline'),
('sch_regime',          'ads.regime_verdict',    'DAILY',  '20:30', 'sch_daily_features', 1, 0, '模型层；规则基线 regime-rule-v1 由行情流水线末尾补算，此计划仅留档停用'),
('sch_backup_daily',    'ods.market_bar',        'DAILY',  '18:10', 'sch_market_bar', 1, 1, '备链路每日补缺：backup_runner 七步编排（影子表+白名单提升）；主链采集 job 失败时亦自动投递'),
('sch_lite_board_am',   'ods.market_bar',        'DAILY',  '08:10', NULL,             2, 1, '一屏公开序列上午增量：昨夜外盘与 FRED；不依赖主链'),
('sch_lite_board_pm',   'ods.market_bar',        'DAILY',  '20:40', NULL,             1, 1, '一屏公开序列下午增量：境内收盘、快照、蛋卷与沪深300；不依赖 sch_market_bar');

INSERT INTO ingestion_watermark (dataset, target, last_period_end, last_batch_id, last_run_at, row_count, status, note)
SELECT 'ods.market_bar','ALL', max(trade_date), NULL, now(), count(), 'OK', '由 update_orchestrator.py status 子命令写入' FROM ods.market_bar;

INSERT INTO ingestion_watermark (dataset, target, last_period_end, last_batch_id, last_run_at, row_count, status, note)
SELECT 'ods.macro_indicator','ALL', max(period_end), NULL, now(), count(), 'OK', '15 个指标' FROM ods_macro_indicator;

INSERT INTO ingestion_watermark (dataset, target, last_period_end, last_batch_id, last_run_at, row_count, status, note)
SELECT 'ods_news','ALL', DATE(max(available_at)), NULL, now(), count(), 'OK', '实时流' FROM ods_news;

INSERT INTO ingestion_watermark (dataset, target, last_period_end, last_batch_id, last_run_at, row_count, status, note)
SELECT 'ods_fund_flow_daily','ALL', max(trade_date), NULL, now(), count(), 'OK', 'A股主力资金流' FROM ods_fund_flow_daily;

INSERT INTO ingestion_watermark (dataset, target, last_period_end, last_batch_id, last_run_at, row_count, status, note)
VALUES
('ods_northbound_daily','ALL', NULL, NULL, NULL, 0, 'EMPTY_BY_DESIGN', '表已建但从未采集；缺口 G-04，需补充数据源后启用'),
('audit_log','ALL', NULL, NULL, NULL, 0, 'EMPTY_BY_DESIGN', '审计写入未启用'),
('ods.market_bar','BOND;COMMODITY;FX', NULL, NULL, NULL, 0, 'EMPTY_BY_DESIGN', '缺口 G-01；已确认可用指标代码见 source_availability_probe，待落盘'),
('ods_news','SOCIAL', NULL, NULL, NULL, 0, 'EMPTY_BY_DESIGN', '缺口 G-02；JY 无社媒源，gangtise wechat_message 权限待验证'),
('ods_research_report','ALL', NULL, NULL, NULL, 0, 'EMPTY_BY_DESIGN', '缺口 G-03；工具已登记，尚未落盘');