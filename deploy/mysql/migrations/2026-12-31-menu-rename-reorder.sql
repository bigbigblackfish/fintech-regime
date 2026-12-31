-- 一次性迁移（2026-12-31）：菜单优化改名+动线排序（与 iam_catalog / 16_iam.sql 同口径）。
-- 16_iam.sql 为 INSERT IGNORE，存量库不会自动更新 label/sort，故需本迁移。
-- 改名：状态看板→市场状态、状态热力图→状态热力·历史、投资看板→跨资产读数、
--       一屏看板→公开市况概览、主办方面板→主办方数据、交叉→跨资产研究。
-- 排序：投研组按 发现信号→验证证据→形成观点→跟踪决策；研究组 交叉(综合) 先于 模型库(方法)。
UPDATE iam_menu SET label = '市场状态',       short_label = '状态', sort_no = 10 WHERE menu_code = 'dashboard';
UPDATE iam_menu SET label = '状态热力·历史',  short_label = '热力', sort_no = 20 WHERE menu_code = 'heatmap';
UPDATE iam_menu SET label = '跨资产读数',     short_label = '读数', sort_no = 30 WHERE menu_code = 'invest';
UPDATE iam_menu SET label = '公开市况概览',   short_label = '公开', sort_no = 40 WHERE menu_code = 'lite';
UPDATE iam_menu SET label = '主办方数据',     short_label = '主办', sort_no = 70 WHERE menu_code = 'gyzq-board';
UPDATE iam_menu SET label = '跨资产研究',     short_label = '交叉', sort_no = 60 WHERE menu_code = 'research-cross';
UPDATE iam_menu SET sort_no = 70 WHERE menu_code = 'research-models';
