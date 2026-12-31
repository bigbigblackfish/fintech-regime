# MCP 工具获取数据清单

本文描述任务一数据接入中，经 MCP 网关可用的数据源与工具全景，以及本仓库**实际调用**了哪些工具、落了哪些数据、以何种频率与分批策略执行。工具元数据以 deploy/seed/realdata/mcp_tool_catalog.py 与 MySQL 表 mcp_tool_catalog、mcp_tool_playbook 为准；本文侧重落地与运维视角。

最后更新：2026-10-08（含沪深300与科创50扩池、申万行业指数目录与灌库结果）。

---

## 1. 调用入口与配置

| 项 | 说明 |
| :--- | :--- |
| 应用内唯一调用入口 | packages/core/mcp_registry.py 的 call_tool(tool_id, arguments) |
| 任务一脚本封装 | deploy/seed/realdata/mcp_runtime.py → 转发至 mcp_registry |
| 网关注册 | configs/mcp_servers.json（凭据 MCP_GATEWAY_TOKEN 来自 .env） |
| 工具目录 | MySQL mcp_tool_catalog（约 211 条 tool_id）；场景手册 mcp_tool_playbook（约 10 个 scenario_code） |
| 编排 | deploy/seed/realdata/pipeline_task1.py + ingestion_runner.py 消费 ingestion_job 队列 |

聚源（JY）、冈底斯（gangtise）、天软（tinysoft）各走独立 Streamable HTTP 网关 URL。gangtise 在应用内使用 JSON-RPC 回退（SDK 握手 Not Found 时），见 packages/core/mcp_http_client.py。

---

## 2. 三源 MCP 服务与数据域概览

| 服务键 | 提供方 | 在本项目中的角色 |
| :--- | :--- | :--- |
| http-service-JY | 聚源 | 宏观 EDB 时序、财经资讯检索、FinQuery 行业问答、研报原文 |
| http-service-gangtise | 冈底斯 | 日 K 行情、板块成分、资金流、公告与财报 PDF、公众号、热点等投研场景 |
| http-service-tinysoft | 天软 | 量化接口全集（日线、申万指数 SW 前缀、PIT 日历等）；**目录已登记，日常采集脚本几乎未调用** |

按工具分组（目录级，非全部已调用）：

| 数据域 | 典型能力 | 主要登记方 |
| :--- | :--- | :--- |
| 股票/指数日频行情 | OHLCV、成交额、复权 | gangtise quote；天软 TS_Get_StockQuotes_Daily |
| 指数/板块成分 | 沪深300、科创50、申万行业指数名单 | gangtise block_constituents |
| 个股资金流 | 分单档净流入 | gangtise fund_flow |
| 宏观/跨资产 EDB | 利率、汇率、商品现货、指标检索 | JY MacroIndustryData；gangtise industry_indicator（备选） |
| 资讯舆情 | 新闻检索、热点话题 | JY NewsDataQuery；gangtise hot_topic |
| 非结构化 | 公告、财报 PDF、公众号、研报 | gangtise announcement、official_account、report；JY FinancialResearchReport |
| 财务与估值 | 三大表、估值指标 | gangtise financial、valuation（**未接入日常链路**） |
| 行业分类 | 申万行业编码、行业指数列表 | JY FinQuery；天软 TS_GetIndustryIndexList 等（**仅 FinQuery 曾用于 150 股行业**） |

---

## 3. 本应用已调用的 MCP 工具（按脚本）

以下 tool_id 在仓库采集脚本或一次性灌数中有**真实 call_tool** 记录。未列出的 200+ 工具仅在目录中登记，供检索与答辩对照，不表示已取数。

### 3.1 冈底斯 gangtise

| tool_id | 采集脚本 | 获取的数据 | 落盘 / 入库 |
| :--- | :--- | :--- | :--- |
| mcp__http-service-gangtise__block_constituents | collect_mcp_universe.py | 沪深300全成分（约 300）、科创50全成分（约 50）；keyword 失败时用 sector_id 二次拉全量 | raw/hs300_constituents.csv、raw/star50_constituents.csv、raw/universe_manifest.json |
| mcp__http-service-gangtise__block_constituents | collect_mcp_sw_indices.py | 申万一级行业指数 31 条、二级 124 条（板块 ID 2000000014 / 2000000015） | raw/index_catalog.json |
| mcp__http-service-gangtise__quote | collect_mcp_universe.py、collect_mcp_sw_indices.py | A 股日 K（前复权 forward）、宽基/风格指数及 801xxx.SWI 申万行业指数日 K（adjust_mode=none） | raw/quotes/*.csv → ETL → ClickHouse ods.market_bar、dwd.bar_daily；MySQL dim_instrument |
| mcp__http-service-gangtise__fund_flow | collect_mcp_fund_flow.py（`MCP_FUND_FLOW` / `sch_fund_flow`） | 只补 `ods_fund_flow_daily` 已跟踪代码的分单档资金流，不扩全市场 | MySQL `ods_fund_flow_daily`（`source=GANGTISE_FUNDFLOW`） |
| mcp__http-service-gangtise__official_account | collect_mcp_unstruct.py | 公众号文章（最近约 1 天，最多 12 条） | ods_news（channel=social）+ 可选 MinIO |
| mcp__http-service-gangtise__announcement | collect_mcp_unstruct.py | 公告 PDF（约 3 天窗口，最多 4 份）；半年度财报 PDF（约 14 天，最多 4 份） | MinIO regime-raw + MySQL ods_document |
| mcp__http-service-gangtise__report | collect_mcp_unstruct.py | 国内卖方研报检索（本环境 PDF 常 403，脚本可落摘要 Markdown） | ods_document / MinIO（与聚源研报链路并行） |
| mcp__http-service-gangtise__wechat_message | collect_mcp_unstruct.py | **仅探测**微信群消息 | 无入库；水位 WECHAT 记 EMPTY_BY_DESIGN（无权访问） |
| mcp__http-service-gangtise__get_job_result | collect_mcp_unstruct.py | 异步任务结果拉取 | 配合 announcement 等下载链路 |

### 3.2 聚源 JY

| tool_id | 采集脚本 | 获取的数据 | 落盘 / 入库 |
| :--- | :--- | :--- | :--- |
| mcp__http-service-JY__MacroIndustryData | collect_mcp_crossasset.py | 配置的 6 个 EDB 指标：美元兑人民币中间价、伦敦金、布伦特原油、LME 铜、中债 1Y/5Y 到期收益率 | raw/crossasset/crossasset_daily.csv → ods.market_bar（BOND/COMMODITY/FX） |
| mcp__http-service-JY__MacroIndustryData | **历史灌数**（宏观 CSV 非每日 MCP） | PMI、CPI、M2、Shibor 等约 15 指标时序 | raw/macro_indicators.csv → ods.macro_indicator、ods_macro_indicator |
| mcp__http-service-JY__NewsDataQuery | **历史灌数**（无 collect 脚本） | 财经新闻 | raw/news_items.csv → ods_news（channel=news）等 |
| mcp__http-service-JY__FinQuery | **一次性**（2026-10-06，分 4 批） | 150 只沪深300样本股的申万一二三级行业 | 写入 deploy/seed/realdata/instrument_meta.py 的 INDUSTRY → dim_instrument |
| mcp__http-service-JY__FinancialResearchReport | collect_mcp_unstruct.py | 券商研报原文（最近 1 天，最多 8 篇） | MinIO + ods_document（doc_type=REPORT，文本） |

### 3.3 天软 tinysoft

| 状态 | 说明 |
| :--- | :--- |
| 目录已登记约 150+ 工具 | 含 TS_Get_IndexSWQuotes_Daily、TS_GetIndustryIndexList 等 |
| 本仓库日常采集 | **未调用**；申万行业指数改由 gangtise block_constituents + quote（801xxx.SWI）实现 |
| 备选场景 | mcp_tool_playbook 中 quote_daily_bars、fund_flow_daily 等场景的 fallback_tool 指向天软 |

---

## 4. 入库规模（2026-10-08 扩池后参考）

以 ClickHouse ods.market_bar FINAL、is_real=1 为准（本地 Docker 灌库后）。更早文档 docs/09-任务一进度检查.md 中 150 股 / 15 指数为扩池前快照。

| 资产类型 | 标的数（约） | 说明 |
| :--- | ---: | :--- |
| EQUITY | 329 | 沪深300与科创50成分并集（689009 存托凭证无日 K） |
| INDEX | 170 | 15 宽基/风格 + 155 申万行业指数（801xxx.SWI） |
| BOND / COMMODITY / FX | 2 + 3 + 1 共 6 条代表 EDB 序列 | configs/crossasset_targets.json 已筛选；入库 symbol 为 JY:指标代码 |
| 宏观 | 15 指标 | 来自 raw/macro_indicators.csv，非每日 MCP |
| 资金流 | 150 股 | ods_fund_flow_daily，**尚未随 329 股扩池** |
| 资讯 | news / hot_topic / research / social | 以 09 文档时点为准；调度 INCREMENTAL 仅 ETL 不重拉 MCP |

---

## 5. 流水线、调度与调用频率

ingestion-worker 约每 60 秒 tick 计划表并消费 ingestion_job。schedule_id 与 pipeline 映射见 packages/core/mcp_scheduler.py。

| schedule_id | 计划时刻 | pipeline | 是否调用 MCP | 说明 |
| :--- | :--- | :--- | :---: | :--- |
| sch_market_bar | 每日 17:30 | MCP_UNIVERSE | 是 | 成分 + 宽基/目录指数 + 股票/指数日 K 分批；水位 HS300;STAR50 |
| sch_crossasset | 每日 18:00 | MCP_CROSSASSET | 是 | 6 指标 EDB 增量合并入 crossasset_daily.csv |
| sch_unstruct | 每日 18:40 | MCP_UNSTRUCT | 是 | 公众号、公告/财报 PDF、聚源研报原文 |
| sch_fund_flow | 每日 18:30 | MCP_FUND_FLOW | 是 | Gangtise fund_flow 增量，只补已跟踪代码；基础数据页可手工触发同一作业 |
| sch_macro / sch_news / sch_sentiment | 09:30 / 每 30 分钟 / 05:00 | INCREMENTAL | 否 | 重跑 ETL/情感，不重拉 MCP |
| sch_daily_features | 19:00 | ETL_LOAD | 否 | 特征重算 |
| sch_quality_probe | 20:00 | QUALITY | 否 | quality_probes.py |

**手工流水线**（Web 数据接入页或 CLI pipeline_task1.py）：

| pipeline | MCP | 典型用途 |
| :--- | :---: | :--- |
| MCP_UNIVERSE | 是 | 股票池扩池、宽基指数、增量日 K |
| MCP_SW_INDEX | 是 | 刷新 index_catalog.json + 申万行业指数日 K + ETL |
| MCP_CROSSASSET | 是 | 跨资产日频 |
| MCP_UNSTRUCT | 是 | 文档与公众号 |
| ETL_LOAD | 否 | 仅 raw → 库 |
| INCREMENTAL | 否 | 同 ETL_LOAD 路径 |

MCP_SW_INDEX **未**写入 ingestion_schedule，需手工或自行加计划。

---

## 6. 分批与限额策略

| 场景 | 策略要点 |
| :--- | :--- |
| 股票/指数日 K（quote） | 单次估算行数预算 4500（packages/core/universe_batches.py ROW_BUDGET）；长历史每批 ≤40 只，短增量 ≤80 只；按时间二分直到满足预算 |
| 成分名单 | 沪深300 ≥250、科创50 ≥40 才接受；CSV 下载链接约 1 天有效，返回后立刻 materialize_csv |
| 重复防护 | 磁盘已有 (symbol, date) 的标的只拉水位之后；ETL 全目录合并，重复 symbol+date 会 SystemExit |
| 跨资产 | 每指标一次 MacroIndustryData（自然语言 query 含指标代码与区间）；merge 按 indicator_code + trade_date |
| 资金流（历史） | 约 10000 行/次上限；150 只 × 3 个月 ≈ 9750 行，分 3 批 CSV |
| FinQuery 行业 | ≤20 只/批，超时阈值 |
| 非结构化 | 公众号近 7 日；公告/财报/研报限定最近 N 天与条数上限（collect_mcp_unstruct.py 内 SAMPLE） |
| 调用间隔 | collect_mcp_universe / collect_mcp_sw_indices 批间 sleep 0.5s |

---

## 7. 场景手册（playbook）与工具对照

mcp_tool_playbook 将业务场景映射到 primary_tool（详见 deploy/seed/realdata/mcp_tool_catalog.py 内 PLAYBOOK 数组）：

| scenario_code | primary_tool | 输出目标 |
| :--- | :--- | :--- |
| quote_daily_bars | gangtise quote | ods.market_bar |
| universe_construction | gangtise block_constituents | 成分 CSV / manifest |
| macro_time_series | JY MacroIndustryData | ods.macro_indicator |
| news_sentiment | JY NewsDataQuery | ods_news（热点等为历史混合来源） |
| fund_flow_daily | gangtise fund_flow | ods_fund_flow_daily |
| industry_classification | JY FinQuery | dim_instrument（INDUSTRY 字典） |
| crossasset_macro_daily | JY MacroIndustryData | ods.market_bar 跨资产行 |
| unstruct_social_docs | gangtise + JY 组合 | ods_document、ods_news |

申万行业指数日 K 未单独占 playbook 行，实现为：**block_constituents（行业指数板块）+ quote**，脚本 collect_mcp_sw_indices.py，指数主数据 raw/index_catalog.json + index_meta_loader.py。

---

## 8. 配置化扩池（少改代码）

| 配置 | 作用 |
| :--- | :--- |
| raw/index_catalog.json | 宽基 15 + 申万一级/二级名单；load_index_meta() 驱动 INDEX 判定与质量探针「指数缺标的数」 |
| raw/universe_manifest.json | 股票池覆盖合同（扩池后） |
| configs/crossasset_targets.json | 跨资产指标代码、排除项、mcp_tool_id |
| configs/mcp_servers.json | 三源网关 URL 与鉴权 |
| instrument_meta.py INDUSTRY | 150 股申万行业（FinQuery 灌入，非自动刷新） |

新增宽基指数：在 index_meta_loader.py 的 BENCHMARK_INDEX_META 增加代码，或写入 index_catalog.json 的 benchmark 段后执行 MCP_UNIVERSE / ETL_LOAD。

---

## 9. 已知限制与未接入工具

- 天软 TS_GetIndustryIndexList 等：网关可用性曾异常，生产路径改用 gangtise 板块成分取 801xxx.SWI。
- gangtise wechat_message：无权限，不视为赛题缺口（舆情以公众号为准）。
- gangtise 国内卖方研报 PDF：常 API_NOT_AUTHORIZED；每日研报以 JY FinancialResearchReport 原文为主。
- fund_flow：已有 `collect_mcp_fund_flow.py`，每日 18:30 与基础数据页按钮都只补已跟踪代码，不扩全市场。NewsDataQuery、hot_topic 仍无自动 MCP 增量脚本。
- financial、valuation、分钟线等：目录有登记，playbook fundamental_financials 标注本轮未采集。

---

## 10. 相关文件索引

| 路径 | 用途 |
| :--- | :--- |
| deploy/seed/realdata/collect_mcp_universe.py | 沪深300 + 科创50 + 目录指数日 K |
| deploy/seed/realdata/collect_mcp_sw_indices.py | 申万行业指数目录与日 K |
| deploy/seed/realdata/collect_mcp_crossasset.py | 跨资产 EDB |
| deploy/seed/realdata/collect_mcp_unstruct.py | 公众号、PDF、研报 |
| deploy/seed/realdata/collect_mcp_fund_flow.py | 已跟踪代码的个股资金流增量 |
| deploy/seed/realdata/README-任务一调度.md | 调度与命令示例 |
| docs/09-任务一进度检查.md | 赛题对照与历史行数 |
| docs/03-任务一-缺口清单与完成度核验.md | 缺口 G-01～G-04 |
| docs/08-数据架构图.md | 分层与表关系 |

---

## 11. 运维命令速查

```bash
# 股票池 + 宽基/目录指数 MCP + 灌库
python deploy/seed/realdata/pipeline_task1.py MCP_UNIVERSE

# 申万行业指数目录 + 日 K + 灌库
python deploy/seed/realdata/pipeline_task1.py MCP_SW_INDEX

# 仅把 raw 灌入 ClickHouse / MySQL
python deploy/seed/realdata/pipeline_task1.py ETL_LOAD

# 跨资产 / 非结构化
python deploy/seed/realdata/pipeline_task1.py MCP_CROSSASSET
python deploy/seed/realdata/pipeline_task1.py MCP_UNSTRUCT
```

依赖：Docker 栈已起、.env 中 MCP_GATEWAY_TOKEN 有效、ingestion-worker 消费队列（或直接使用 pipeline_task1.py 同步执行）。
