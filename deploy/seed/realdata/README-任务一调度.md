# 任务一 · 数据处理与调度

## 架构原则

MCP **注册**与**调度**均在应用代码与 MySQL 元数据内完成，不依赖 Cursor / Trae 等 Agent 平台的 MCP 编排。

| 层次 | 实现 | 说明 |
| :--- | :--- | :--- |
| 服务注册 | configs/mcp_servers.json + .env MCP_GATEWAY_TOKEN | HTTP 网关 URL 与鉴权 |
| 工具注册 | MySQL mcp_tool_catalog | tool_id、分类、PIT、用途 |
| 场景注册 | MySQL mcp_tool_playbook | 取数场景 → primary_tool |
| 固定采集目标 | configs/crossasset_targets.json | 6 个 JY 指标代码（与 probe 一致） |
| 调用入口 | packages/core/mcp_registry.py | call_tool / call_tool_by_scenario |
| 调度计划 | MySQL ingestion_schedule | cron 时刻、依赖、SLO |
| 作业队列 | MySQL ingestion_job | 手工/API 触发 |
| 执行器 | ingestion_runner.py / ingestion-worker | 消费队列 + 跑 pipeline_task1 |

代码侧映射见 packages/core/mcp_scheduler.py（schedule_id ↔ scenario_code）。

## 组件路径

| 组件 | 路径 |
| :--- | :--- |
| 流水线 | deploy/seed/realdata/pipeline_task1.py |
| 队列消费 | deploy/seed/realdata/ingestion_runner.py |
| 脚本薄封装 | deploy/seed/realdata/mcp_runtime.py → core.mcp_registry |
| API | data-svc /api/v1/mcp/*、/api/v1/ingestion/* |
| 定时 | deploy/cron/run_ingestion.sh |

## 首次启用

```bash
cp configs/mcp_servers.json.example configs/mcp_servers.json
# .env 中设置 MCP_GATEWAY_TOKEN=...

bash deploy/seed/realdata/apply_ingestion_jobs.sql.sh

pip install -r deploy/seed/realdata/requirements-mcp.txt
```

## 申万一级、二级行业指数

名单写入 raw/index_catalog.json（block_constituents 板块 2000000014 / 2000000015）。指数主数据由 index_meta_loader 合并宽基 15 条与目录中的 801xxx.SWI。维表上 sw_l1_name / sw_l2_name 对行业指数填层级名称。

```bash
python deploy/seed/realdata/collect_mcp_sw_indices.py --discover --fetch
python deploy/seed/realdata/pipeline_task1.py MCP_SW_INDEX
```

## 沪深300、科创50与指数日频

股票池是沪深300成分与科创50成分的并集。指数行情覆盖 instrument_meta.INDEX_META 里的代码，包含 000300.SH 与 000688.SH。

日频按收盘后补齐即可。历史回补把单次估算行数限制在 4500 以内，低于已经成功落盘的单文件最大 6138 行。已经落在 raw/quotes 里的标的不再重复拉历史。水位目标 HS300;STAR50 的次日之后才是增量，交易日少，同一上限内容得下更多标的。

```bash
python deploy/seed/realdata/collect_mcp_universe.py --plan
python deploy/seed/realdata/pipeline_task1.py MCP_UNIVERSE
```

收盘调度 sch_market_bar 走 MCP_UNIVERSE。成分名单写入 raw/universe_manifest.json 之后，质量报告中的股票池缺标的数、指数缺标的数给出还没入库的代码。

## 跨资产固定目标 · 一条线

1. 目标清单：configs/crossasset_targets.json（改指标只改此文件并重启 worker）
2. 手工全链路：`python pipeline_task1.py MCP_CROSSASSET`（MCP 落盘 → ETL → 灌库 → 质量 → 水位）
3. 定时：ingestion_schedule.sch_crossasset 每日 18:00 → ingestion_runner 入队 MCP_CROSSASSET
4. 宿主机 cron（可选）：`* * * * * bash deploy/cron/run_ingestion.sh`

## 调用示例

```python
from core.mcp_registry import call_tool, call_tool_by_scenario

call_tool("mcp__http-service-JY__MacroIndustryData", {"query": "..."})
call_tool_by_scenario("macro_time_series", {"query": "..."})
```

## 观测

- GET /api/v1/mcp/servers — 已注册 MCP 服务
- GET /api/v1/mcp/tools — 工具目录
- GET /api/v1/mcp/playbook — 场景手册
- GET /api/v1/mcp/schedule-bindings — 调度与场景映射
- GET /api/v1/ingestion/watermarks — 数据水位

Web 工作台「任务一 · 数据处理与调度」支持手工入队。
