-- 一次性迁移（2026-12-31）：投研首页改回市场特征（任务三主看板），市场概况紧随其后。
-- 依据：初选材料 + 指定服务器盲测 + 现场答辩；登录落地页 = 侧栏 sort 最小项（main.jsx）。
UPDATE iam_menu SET sort_no = 10 WHERE menu_code = 'dashboard';
UPDATE iam_menu SET sort_no = 20 WHERE menu_code = 'lite';