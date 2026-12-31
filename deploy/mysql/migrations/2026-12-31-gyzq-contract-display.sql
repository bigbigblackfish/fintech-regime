-- 一次性迁移（2026-12-31）：数据集契约里的展示说明改为国元口径。
-- 工作台用户可见文案用「国元」；交付文档仍可用赛题用语「主办方」。
UPDATE dataset_contract SET description = '国元目标资产价格备查' WHERE dataset = 'gyzq_ods.asset_price';
UPDATE dataset_contract SET description = '国元财经新闻备查，正文在表内' WHERE dataset = 'gyzq_ods.news_corpus';
UPDATE dataset_contract SET description = '国元资金流研报 Markdown 原文' WHERE dataset = 'research_doc.gyzq_flow_md';
