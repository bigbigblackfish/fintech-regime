DELETE FROM ingestion_watermark;

-- 水位值直接取自本轮实机查询的已入库状态（不是 SELECT 跨库，均为实测常量）
INSERT INTO ingestion_watermark (dataset, target, last_period_end, last_batch_id, last_run_at, row_count, status, note) VALUES
('ods.market_bar','ALL',              '2026-09-30', NULL, '2026-10-06 00:00:00', 119490, 'OK',
 '真实行(is_real=1, GANGTISE) 165 标的；另有 4 行 is_real=0 的 STREAM_TEST/STREAM_LIVE 样例(最大日期 2026-10-14)未计入水位'),
('ods.macro_indicator','ALL',         '2026-09-30', NULL, '2026-10-06 00:00:00',  1508, 'OK','15 个指标，2023-01-03~2026-09-30'),
('ods_news','ALL',                   '2026-10-06', NULL, '2026-10-06 00:00:00',  2646, 'OK','253 来源 / 3 渠道；实时流'),
('ods_fund_flow_daily','ALL',        '2026-09-30', NULL, '2026-10-06 00:00:00',  9750, 'OK','150 标的 A 股主力资金流'),
('dws.daily_features','real-feat-v1', '2026-09-30', NULL, '2026-10-06 00:00:00', 108600,'OK','150 标的真实特征'),
('dws.daily_features','v1.0.0-seed',  '2026-10-05', NULL, '2026-10-06 00:00:00',     70, 'OK','1 标的(000300.SH) 合成种子，DEMO 用途'),

-- 缺口：已建表或已规划但从未采集，水位显式标注，避免下游误判为「已接入」
('ods_northbound_daily','ALL',        NULL, NULL, NULL, 0, 'EMPTY_BY_DESIGN','表已建但从未采集；缺口 G-04，需补充数据源后启用'),
('audit_log','ALL',                   NULL, NULL, NULL, 0, 'EMPTY_BY_DESIGN','审计写入未启用'),
('ods.market_bar','BOND;COMMODITY;FX',NULL, NULL, NULL, 0, 'EMPTY_BY_DESIGN','缺口 G-01；可用指标代码见 source_availability_probe(19条)，待 collect_mcp_crossasset.py 落盘'),
('ods_news','SOCIAL',                 NULL, NULL, NULL, 0, 'EMPTY_BY_DESIGN','缺口 G-02；JY NewsDataQuery 非社媒源；gangtise wechat_message 权限待验证(PERMISSION_PENDING)'),
('ods_research_report','ALL',         NULL, NULL, NULL, 0, 'EMPTY_BY_DESIGN','缺口 G-03；gangtise report/announcement/pdf_parse 能力已登记，尚未落盘');