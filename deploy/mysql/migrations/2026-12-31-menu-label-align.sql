-- 一次性迁移（2026-12-31）：页面名称与内容对齐。
-- 16_iam.sql 为 INSERT IGNORE，存量库不会自动更新 label，故需本迁移。
-- 热力页同时有状态时间带与 20 日波动，菜单与页头改为「状态历史与波动」。
-- 研究组菜单改为与页头一致：宏观研究 / 汇率研究 / 债券研究 / 商品研究 / 股票研究 / 交叉研究。
-- 短名保持两字，收起侧栏不变。
UPDATE iam_menu SET label = '状态历史与波动' WHERE menu_code = 'heatmap';
UPDATE iam_menu SET label = '宏观研究' WHERE menu_code = 'research-macro';
UPDATE iam_menu SET label = '汇率研究' WHERE menu_code = 'research-fx';
UPDATE iam_menu SET label = '债券研究' WHERE menu_code = 'research-bond';
UPDATE iam_menu SET label = '商品研究' WHERE menu_code = 'research-commodity';
UPDATE iam_menu SET label = '股票研究' WHERE menu_code = 'research-equity';
UPDATE iam_menu SET label = '交叉研究' WHERE menu_code = 'research-cross';
