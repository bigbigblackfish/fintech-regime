"""备用数据获取链路（backup feed）。

与现有 MCP 链路完全隔离：不 import 任何 mcp_* / collect_mcp_* 模块，
不改 pipeline_task1 与 adapters 的任何逻辑。备源只做两件事：

1. 从公开数据源（腾讯 / 新浪 / 深交所）取数并归一化到统一模型；
2. 写入影子表 ods.market_bar_backup，由显式的 promote 步骤按需提升主表。

设计依据：docs/17-备用数据链路设计方案.md、docs/16-公开数据源获取指南-主备链路.md。
"""