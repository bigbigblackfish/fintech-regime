-- 一次性迁移（2026-12-31）：投资看板升级板并入投资看板（页内视图切换），菜单 10→9。
-- 三角色（admin/analyst/intern）均同时持有 invest 与 invest-plus，删除不丢权限。
DELETE FROM iam_role_menu WHERE menu_code = 'invest-plus';
DELETE FROM iam_menu WHERE menu_code = 'invest-plus';
UPDATE iam_menu SET sort_no = 40 WHERE menu_code = 'heatmap';
UPDATE iam_menu SET sort_no = 50 WHERE menu_code = 'news';
UPDATE iam_menu SET sort_no = 60 WHERE menu_code = 'browser';
UPDATE iam_menu SET sort_no = 70 WHERE menu_code = 'gyzq-board';
