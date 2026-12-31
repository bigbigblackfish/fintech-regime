-- 股票日线降级链追加妙想 MX（东方财富）。
-- 独立供应商 + 独立 em_api_key（登记在仓库 mcp.json），不经学校网关。
-- 2026-11-22 实测结论见 packages/core/mcp_fallback.py 顶部注释：
--   单标的查询稳定（~3s）；批量 329 只掉标约 1% 且缺失集不稳定；复权口径未验证。
-- 重复执行不改已有的启用状态和顺序。

INSERT INTO source_adapter
    (adapter_id, data_item, source_code, server_key, tool_name, impl_name, status, note)
VALUES
    ('eq_mx', 'equity_daily', 'MX', 'mx-ds-mcp', 'mx_ashare_finance_data', 'mx_ashare_daily',
     'registered', '末位降级：东财妙想，独立供应商；掉标约1%由链上核对补数兜底')
ON DUPLICATE KEY UPDATE
    server_key = VALUES(server_key),
    tool_name = VALUES(tool_name),
    impl_name = VALUES(impl_name),
    note = VALUES(note);

INSERT INTO source_chain_item (data_item, adapter_id, sort_no, enabled, role, updated_by)
VALUES
    ('equity_daily', 'eq_mx', 4, 1, 'daily', 'seed')
ON DUPLICATE KEY UPDATE adapter_id = adapter_id;
