-- 一次性迁移（2026-12-31）：投研组按用户定序重排，三处改名。
-- 16_iam.sql 为 INSERT IGNORE，_sync_catalog 不覆盖存量行的 label/sort_no，故需本迁移。
-- 顺序：市场概况 → 市场特征 → 跨资产读数 → 状态热力图 → 新闻研报 → 数据浏览器 → 国元数据。
-- 改名：公开市况→市场概况（短名 公开→概况）、市场状态→市场特征（短名 状态→特征）、
--       新闻资讯→新闻研报（短名仍为 资讯）。
-- 授权按 menu_code 关联，改名与重排不触碰 iam_role_menu。
UPDATE iam_menu SET label = '市场概况', short_label = '概况', sort_no = 10 WHERE menu_code = 'lite';
UPDATE iam_menu SET label = '市场特征', short_label = '特征', sort_no = 20 WHERE menu_code = 'dashboard';
UPDATE iam_menu SET sort_no = 30 WHERE menu_code = 'invest';
UPDATE iam_menu SET sort_no = 40 WHERE menu_code = 'heatmap';
UPDATE iam_menu SET label = '新闻研报', short_label = '资讯', sort_no = 50 WHERE menu_code = 'news';
