-- 一次性迁移（2026-12-31）：投研组按内容动线改名并重排。
-- 16_iam.sql 为 INSERT IGNORE，存量库不会自动更新 label/sort_no，故需本迁移。
-- 顺序：市场状态 → 跨资产读数 → 状态热力图 → 公开市况 → 新闻资讯 → 数据浏览器 → 国元数据。
-- 热力页菜单改回赛题用词「状态热力图」，页内仍分写时间带与 20 日波动。
-- 主办方面板改为「国元数据」，短名「国元」。
UPDATE iam_menu SET label = '跨资产读数', short_label = '读数', sort_no = 20 WHERE menu_code = 'invest';
UPDATE iam_menu SET label = '状态热力图', short_label = '热力', sort_no = 30 WHERE menu_code = 'heatmap';
UPDATE iam_menu SET label = '公开市况', short_label = '公开', sort_no = 40 WHERE menu_code = 'lite';
UPDATE iam_menu SET label = '国元数据', short_label = '国元', sort_no = 70 WHERE menu_code = 'gyzq-board';
