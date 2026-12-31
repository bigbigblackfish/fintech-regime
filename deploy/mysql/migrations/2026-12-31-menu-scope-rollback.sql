-- 一次性迁移（2026-12-31）：菜单修改范围纠正——撤回超出看板范畴的改动。
-- 本轮用户诉求为看板页命名/合并/排序；主办方面板（非看板）与研究组
-- 「交叉」改名+交叉/模型库重排（研究组）越界，按最小化修改原则恢复原状。
-- 保留：升级板合并、四个看板改名、投研组内看板动线重排。
UPDATE iam_menu SET label = '主办方面板' WHERE menu_code = 'gyzq-board';
UPDATE iam_menu SET label = '交叉'       WHERE menu_code = 'research-cross';
UPDATE iam_menu SET sort_no = 60 WHERE menu_code = 'research-models';
UPDATE iam_menu SET sort_no = 70 WHERE menu_code = 'research-cross';
