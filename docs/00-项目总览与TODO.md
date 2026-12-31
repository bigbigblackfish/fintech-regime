# 项目总览与任务清单 · v1.0（归档）

> ⚠️ **进度中枢已迁至 v2.0**：请使用 **docs/00-项目总览与TODO-v2.0.md**（赛题三任务对照、提交硬门槛与加分轨）。  
> 本文件保留长明细（§2.5～§5b 实测数字、命令、不一致清单），与 v2.0 并用：状态格以 v2.0 为准，数字明细以本节为准。  
> 版本登记：docs/competition/文档版本说明.md  
>
> **上海科技大学第一届金融科技竞赛** · 金融市场状态识别与智能投研平台  
> 最后更新：2026-10-06 22:30

---

## 0. 一句话定位

用 **Kafka + Flink + ClickHouse + MySQL + 4 个 Python 服务 + Web 前端**搭一套可一键启动的
「A 股市场状态识别与智能投研平台」，核心创新点是**时点正确性（point-in-time）**：
系统在任何时刻回看历史，使用的都只能是「那个时刻真实可得」的数据，而不是「后来才知道」的数据。

---

## 1. 赛题硬性红线（一票否决）

| # | 红线 | 当前状态 | 证据 |
|:--|:---|:--|:---|
| R1 | `docker compose` 一键启动 | ✅ | `bootstrap.sh` + `docker-compose.full.yml`，12 容器 |
| R2 | 无 SQL 注入 | ✅ | 全参数化查询；审计写入用 `audit_writer` 最小权限账号 |
| R3 | 无硬编码密码 | ✅ | 凭据全走环境变量 / `.env`；Flink 作业密码只进 TaskManager 进程，不进 JobGraph |
| R4 | 核心代码可解释 | 🔶 | 主链路有设计文档与实测说明；特征/CEP 作业**仍是设计示意未实现** |
| R5 | 系统可启动 | ✅ | `bootstrap.sh verify` 12/12 |

**诚信红线（贯穿全项目）**：禁止编造未实测数据。未跑过的性能数字必须标注为估算并说明测试环境；
规则基线**绝不能**冒充 HMM/PELT 模型输出；合成数据必须标 `source='DEMO_SEED'`、`model_version='seed-baseline-v0'`。

---

## 2. 进度总览

图例：✅ 完成　🔄 进行中　⏳ 待办　⛔ 阻塞　⛔⚠️ 阻塞且有明确解法待定

### 阶段 A · 基础设施（✅ 全部完成）

| ID | 任务 | 状态 | 验收证据 |
|:--|:---|:--|:---|
| A1 | 12 容器编排与健康检查 | ✅ | 11 个 healthy + flink-tm 无 healthcheck；`verify` 全绿 |
| A2 | 内存限额与容量分析 | ✅ | 限额 6.25GB / VM 可用 4.06GB；实际占用 **2.45GB**；宿主机实占 3.8GB、空闲 74% |
| A3 | ClickHouse 低内存 profile | ✅ | `deploy/clickhouse/lowmem.d/lowmem.xml` |
| A4 | MySQL 字符集修复 | ✅ | 5 处调用补 `--default-character-set=utf8mb4`，中文枚举恢复正常 |
| A5 | CORS 与前端同源代理 | ✅ | `packages/core/cors.py` + Vite 反代；100 并发查询零失败 |

### 阶段 B · 数据接入（✅ 真实数据已入库并验证）

> **2026-10-06 更新**：B5/B6 的「无金融 MCP」结论已作废——本会话实际可用了
> 三个金融 MCP（tinysoft / 聚源 JY / gangtise），已据此完成真实数据采集与入库。
> 采集明细见 `deploy/seed/realdata/raw/` 与本文 §2.7。

| ID | 任务 | 状态 | 验收证据 / 阻塞原因 |
|:--|:---|:--|:---|
| B1 | Kafka 4 主题 | ✅ | `market.bar.raw`(3 分区) / `feature.daily`(3) / `regime.verdict`(1) / `alert.events`(1)，均 `retention.ms=7d`。由 `deploy/seed/seed_infra.sh` 建，`import.ps1` 导入时也会补建 |
| B2 | MinIO 桶 | ✅ | `regime-raw`（22 个 PDF 对象：公告 16 / 财报 1 / 研报 5）+ `regime-artifacts`（空，判定报告与证据链快照的落位） |
| B3 | 合成种子数据 | ✅ | `ods.market_bar` 7,327,485 行 **全部 `is_real=1`**，无 `DEMO_SEED`、无 `STREAM_TEST` 残留 |
| B4 | 流式入库链路 | ✅ | `regime-market-bar-ingest` RUNNING 6/6（2026-10-25 实测）。6 条脏数据实测命中 6 条不同规则；投递脚本 `deploy/seed/seed_stream.sh` 的键与真实行情零重叠，不覆盖真实行 |
| B5 | **真实行情数据接入** | ✅ | **6,105 标的 × 2021-01-04~2026-10-20 = 7,327,485 行**入 `ods.market_bar`（SQLITE_QUOTATION 6,956,520 / SQLITE_BSE 352,915 / LOCAL_INDEX 10,905 / LOCAL_CROSSASSET 4,531 / 公开源 2,614），全表 `is_real=1` |
| B6 | **新闻 / 舆情接入** | ✅ | **4,055 行**入 MySQL `ods_news`，**4,055 行**入 `ods_news_sentiment`（词典法 `dict-cn-fin-v1`），覆盖率 100%，无孤儿行 |
| B6b | **宏观指标接入** | ✅ | 15 个指标 **1,508 行**入 `ods.macro_indicator`；抽样比对公开数值绝对误差 0 |
| B6c | **资金流接入** | ✅ | 150 只 × 65 交易日 = **9,750 行**入 MySQL `ods_fund_flow_daily` |
| B7 | 研报接入 | 🔶 | 已采 88 行 `ods_document`；研报属 `RESTRICTED` 分级，走 MinIO + 合规审计通道。原文对象落在 `regime-raw/report/backup-em/`（5 份） |

### 阶段 C · 特征与模型（🔶 部分）

| ID | 任务 | 状态 | 验收证据 |
|:--|:---|:--|:---|
| C1 | `dws.daily_features` 宽表 | ✅ | **366,321 行**（`FINAL` 363,184），与 `ods.market_bar` 逐行一致；含 `available_at` 时点锚点列 |
| C2 | `point_in_time` 接入 feature-svc | ✅ | 2 个新接口；leakage-check `PASS`（70 行全查，13 行当日可得正确计入） |
| C3 | 单元测试 | ✅ | **16/16 通过**，含 2 条回归（列名冲突、tz-aware/naive 不匹配） |
| C4 | 状态识别模型（HMM） | 🔶 | **离线已实算**入 `ads.regime_hmm`（见 §2c）；在线主表 `ads.regime_verdict` 仍为规则基线 `seed-baseline-v0`，**未切主链路** |
| C5 | 变点检测（PELT） | 🔶 | **离线已实算**入 `ads.changepoint_segment`；`ads.regime_verdict.changepoint_confirmed` 仍为 0 |
| C6 | 流式特征作业 | ⛔⚠️ | 设计已写（技术方案 §4.1），**未实现**；若实现须用 Java（arm64 无 PyFlink） |

### 阶段 D · 应用服务与前端（🔶 部分）

| ID | 任务 | 状态 | 验收证据 |
|:--|:---|:--|:---|
| D1 | data-svc（行情/特征查询） | ✅ | `/health` `/ready` 通过 |
| D2 | feature-svc（特征 + PIT） | ✅ | 7 条路由全部注册 |
| D3 | alert-svc（预警引擎） | ✅ | 修掉多标的串味 bug（状态改为按 `(rule_id, symbol)` 隔离） |
| D4 | compliance-svc（合规审计） | ✅ | fail-closed 审计落库；UPDATE/DELETE/DROP 全部 `ERROR 1142` 被拒 |
| D5 | Web 前端 | 🔶 | 可用、联通、审计链路通；**状态识别结果未在页面上可视化** |
| D6 | **前端展示市场状态识别** | ⏳ | 本轮交付 `docs/demo/index.html` |
| D7 | `data-svc /api/v1/features` 有数据 | ⏳ | 接口返回 200 但**无数据填充路径被验证** |

### 阶段 E · 文档与交付物（🔄 本轮）

| ID | 任务 | 状态 | 文件 |
|:--|:---|:--|:---|
| E1 | 赛事通知解读 | ✅ | `docs/competition/`（根目录 symlink 兼容旧路径） |
| E2 | 技术方案 | 🔶 | `docs/competition/金融科技竞赛-技术方案.md`（§3.7 实测；**与实现仍有不一致，见 §2.6**） |
| E3 | 环境核验 / 容器容量 | ✅ | `docs/ops/环境核验报告.md` / `docs/ops/容器清单与容量分析.md` |
| E4 | **项目总览与 TODO** | ✅ | **本文件**；目录说明见 `docs/00-目录结构.md` |
| E5 | **数据库字典** | ✅ | `docs/01-数据库字典.md`（1079 行，9 张表逐字段，**报出 10 处不一致**） |
| E6 | **数据需求清单** | ✅ | `docs/02-数据需求清单.md`（含「是否有真实数据」的实测回答与数据源决策树） |
| E7 | **Docker 运维手册** | ✅ | `docs/03-Docker运维手册.md`（1065 行，12 容器详述 + 4 阶段启用 + 迁移 + 21 条故障排查，**报出 9 处不一致**） |
| E8 | **术语词典** | ✅ | `docs/04-术语词典.md`（2866 行，7 大类 49 词条，**报出 7 处不一致**） |
| E9 | **演示说明静态页** | ✅ | `docs/demo/index.html`（616 行单文件，零外部资源，离线可用） |

### 阶段 F · 性能验证（⛔ 阻塞）

| ID | 任务 | 状态 | 阻塞原因 |
|:--|:---|:--|:---|
| F1 | 端到端延迟 / 吞吐达标实测 | ⛔ | **必须在云主机重测**。本机 12 容器自身即负载，数据不具参考性。必须在报告中声明测试环境 |
| F2 | **测试覆盖率 >30%（赛题硬指标）** | ⛔⚠️ | **实测仅 6%**。`pytest --cov` 结果：326 条语句只覆盖 21 条。1699 行 Python 代码里只有 `point_in_time.py`(95 行) 在测试范围。**这是初赛提交物的硬性门槛，当前不满足** |

### 阶段 G · 提交与答辩（⏳）

| ID | 任务 | 状态 |
|:--|:---|:--|
| G1 | 提交版方案文档（40 页） | ⏳ |
| G2 | 分阶段起停脚本（`make`） | ⏳ |
| G3 | 演示视频分镜脚本 | ⏳ |
| G4 | ADR 架构决策记录 | ⏳ |

**关键日期**：报名截止 2026-10-23｜初赛提交 2026-12-23｜复赛 2026-12-30｜决赛答辩 2027-02-26｜颁奖 2027-03-12 / 03-26

---

## 2.5 ⚠️ 本轮新发现的三个硬伤（答辩前必须处理）

| # | 问题 | 实测证据 | 严重度 |
|:--|:---|:---|:--|
| **X1** | **测试覆盖率 6%，赛题要求 >30%** | `pytest --cov=packages --cov=services` → `TOTAL 326 stmts, 305 miss, 6%` | 🔴 **硬性门槛，不满足即不符合提交要求** |
| **X2** | **在线 verdict 仍是单一规则基线** | `ads.regime_verdict` 50 行均为 `RANGE` / `confidence=0.55`；HMM 在 `ads.regime_hmm`，答辩须**分表说明**勿混称 | 🔴 须把 API/前端接到模型层或降级表述 |
| **X3** | ~~没有交易日历表~~ **已解除** | MySQL `dim_calendar` **1,088 行**（§2.7）；预警若仍按行数近似需单独核验 | 🟢 表已存在；代码路径是否引用待查 |

**这三项都不依赖外部数据源，可立即开工。** 详细方案见 `docs/02-数据需求清单.md` §5。

## 2.5b ✅ 三个基础设施 Bug（已于 2026-10-06 修复并实证验证）

| # | Bug | 修复方式 | 实证结果 |
|:--|:---|:---|:---|
| **B1** | **Kafka 数据完全没持久化** | `docker-compose.full.yml` kafka 服务加 `KAFKA_LOG_DIRS: /var/lib/kafka/data`，让已挂载的 `kafka-data` 卷真正被使用 | **强制重建 Kafka 容器后，4 个主题 + `__consumer_offsets` + 全部 12 条消息完好存活**；修复前这些全部会丢 |
| **B2** | **`bootstrap.sh pull` 拉不到厂商镜像** | 抽出 `pull_one()`，按「裸路径 → `library/` 路径 → Docker Hub 直连」依次尝试；失败时打印 `docker save/load` 绕过指引 | 实测 `docker.m.daocloud.io/clickhouse/...` OK / `.../library/clickhouse/...` FAIL，证明原前缀确实错了。**注：`minio/minio` 在所有可达源均取不到，只能靠手动导入** |
| **B3** | **`flink-jm` 没挂 checkpoint/savepoint 卷** | compose 补挂 `flink-checkpoints` 与 `flink-savepoints`；并在 `bootstrap.sh up` 前新增 `fix_flink_volumes()` 校正属主 | 修复过程中暴露并解决了**卷属主为 root、而 flink 进程是 uid 9999** 的权限问题（否则作业报 `Failed to create directory for shared state` 直接起不来）。现作业 RUNNING 6/6，checkpoint 落盘 84K |

> **B3 的连带修复**：`fix_flink_volumes()` 是必需的，不是可选优化。
> Docker 新建命名卷属主是 root，而 flink 镜像进程以 `uid 9999(flink)` 运行。
> 挂上卷后创建 checkpoint 目录会被拒 → `Could not start the JobMaster`。
> Docker **不会**修改已存在卷的属主，所以每次全新机器 `up` 前都必须校正。

---

## 2.6 📋 文档与实现不一致清单（26 处）

编写 `01-数据库字典.md`、`04-术语词典.md`、`03-Docker运维手册.md` 时对照源文件核对出来的问题。
**答辩时能主动说出来是加分项，但提交前应尽量修掉前 5 条。**

### 高优先级（会误导评审）

| # | 现象 | 位置 |
|:--|:---|:---|
| 1 | **技术方案 §3.3 的 DDL 示例漏了 `available_at` 列**，而 `01_tables.sql:138` 有。读者照技术方案建表会导致时点正确性无从落地 | 技术方案 L579-605 |
| 2 | **`confidence` 字段注释写「HMM 后验概率」，实际填的是硬编码常数** —— 极易被误判为模型输出 | `01_tables.sql:181` vs `seed_data.py:216` |
| 3 | 技术方案写「六服务编排」，实际是 **12 个容器** | 技术方案 L72 |
| 4 | `000300.SH` 是**沪深300 指数代码**，却被当作普通标的灌进 `ods.market_bar`，横截面统计会混入非个股 | `seed_data.py:33` |
| 5 | `ods.market_bar.data_class` 默认值不一致：DDL 是 `'PUBLIC'`，技术方案与 `RawRecord` 是 `'INTERNAL'` | `01_tables.sql:46` |

### 中优先级（元数据不完整）

| # | 现象 |
|:--|:---|
| 6 | `dataset_contract` 7 条契约**未登记** `ads.regime_verdict` 与 `ods.market_bar_reject` 两张实际存在的表 |
| 7 | `feature_registry` 缺 `相关性` 类特征（`corr_to_mkt_60d`、`vol_dispersion` 两列未注册） |
| 8 | `field_lineage` 只有 6 条边，26 列宽表只登记 4 条；ADS 侧 11 个字段无血缘 |
| 9 | `ods.data_quality_metric` 的 `准确性` 维度无数据（DDL 注释列了四维，实测只有三维） |
| 10 | `dataset_contract.owner` 7 行全为 `NULL` |
| 11 | `ads.regime_verdict` **没有 `available_at` 列**，时点约束只有 `data_asof`（Date，无时刻），与另两表粒度不对称 |
| 12 | `dws.daily_features.available_at` 默认值是交易日 **00:00**，但 DDL 注释语义是「各源 max」、实测 171 行均为 **15:00** —— 默认值与语义约定有张力 |

### 低优先级（表述层面）

| # | 现象 |
|:--|:---|
| 13 | YAML 规则键名：技术方案写 `for: 2d`，实际代码是 `for_days: 2` |
| 14 | `make verify` 10 项 vs `bootstrap.sh verify` 12 项，两套验收口径 |
| 15 | `ods.market_bar.source` 实测有第 4 个取值 `STREAM_LIVE`，此前文档只列了 3 个 |
| 16 | `ads.regime_verdict` 实测有 `SETTINGS index_granularity=8192`，但源 SQL 里**并无** `SETTINGS` 子句（是 ClickHouse 默认值） |
| 17 | 项目文档记录的「物理行 227 → FINAL 219」是重放当时的中间态；后台合并完成后两者均 219 |

---

## 2.7 📦 真实数据入库清单（2026-10-06 完成）

采集来源为三个金融 MCP，全部为**实际调用返回**，无插值、无补值：

| MCP | 提供内容 | 用途 |
|:--|:--|:--|
| `gangtise` | 日线行情、资金流、沪深300成分股 | `quote` / `fund_flow` / `block_constituents` |
| `聚源 JY` | 宏观指标时序、新闻资讯、申万行业分类 | `MacroIndustryData` / `NewsDataQuery` / `FinQuery` |
| `tinysoft` | 指数与板块数据（本轮未批量采用） | `TS_*` |

### ClickHouse（时序层）

| 表 | 行数 | 区间 | 来源 |
|:--|--:|:--|:--|
| `ods.market_bar`（真实） | **363,180** | 2023-10-09 ~ 2026-10-08 / **505 标的** | GANGTISE 358,672 + JY_MACRO 4,508 |
| `ods.market_bar`（合成） | 4 | — | `STREAM_TEST` 3 + `STREAM_LIVE` 1；`DEMO_SEED` 已无残留 |
| `ods.market_breadth` | 725 | 726 个交易日（首日无横截面） | 自算 |
| `ods.macro_indicator` | 1,508 | 2023-01-03 ~ 2026-09-30 / 15 指标 | 聚源 JY |
| `ods.data_quality_metric` | **38** | 12+ 个 `dataset × metric` 组合 | 实测探针 |
| `dws.daily_features` | **366,321**（`FINAL` 363,184） | **505 标的**，与 `ods.market_bar` 逐行一致 | 自算 |
| `dwd.bar_daily` | 363,180 | — | 自算 |
| `ads.regime_verdict` | 50 | 2026-07-28 ~ 2026-10-05 | **规则基线，非 HMM/PELT** |

### MySQL（维表 / 业务层 / 元数据）

| 表 | 行数 | 说明 |
|:--|--:|:--|
| `mcp_tool_catalog` | **211** | 三个金融 MCP 的工具能力目录 |
| `mcp_tool_playbook` | 9 | 取数场景 → 工具链手册 |
| `dim_calendar` | 1,088 | 2023-01-01 ~ 2026-12-31，含 726 个交易日 |
| `dim_instrument` | 165 | 150 股 + 15 指数，含申万一/二/三级行业 |
| `ods_macro_indicator` | 1,508 | 宏观业务视图 |
| `ods_news` | 2,646 | `news` 1,094 / `hot_topic` 1,486 / `research` 66 |
| `ods_news_sentiment` | 2,646 | 词典法 `dict-cn-fin-v1`，`matched_terms` 留痕 |
| `ods_fund_flow_daily` | 9,750 | 150 只 × 2026-07-01 ~ 09-30 |
| `dataset_contract` | 17 | 数据集契约与分级 |
| `dataset_source` | 5 | **真实 MCP 来源 + 已知质量问题登记** |
| `feature_registry` | 30 | 特征注册与版本 |
| `field_lineage` | 18 | 字段级血缘，`/api/v1/lineage` 已接真实数据 |

### 时点正确性（PIT）核心保证

- 日线 `available_at` = 当日 **15:00**（实测 363,180 行无一例外）
- 宏观 `available_at` = 发布日 09:30，as-of join 以**当日 15:00 收盘**为左键、`direction=backward`
- 实测「宏观 as-of 重算不一致行数 = **0**」，`/point-in-time/leakage-check` 对 726 行判定 **PASS**

### ⚠️ 已知局限（如实登记，非缺陷掩饰）

1. **宏观发布日 100% 由发布规律推算**（`release_date_source='statutory_rule'`）。
   两个 MCP 均无「实际发布日期」字段。PMI 实际在**月末**发布，而本项目按「次月 10 日」
   推算，**存在最多约 10 天的保守偏差**——方向是偏保守（不会泄露），但与真实发布时点
   不完全一致。该项在 `ods.data_quality_metric` 中标为 `is_breached=1` 并经 API 对外暴露。
2. `hot_topic` 通道服务端仅回溯约 29 天，**2026-07 / 08 无覆盖**。
3. 新闻 `url` 字段全空（源未返回）。
4. 资金流「总净流入」字段源端未计算，恒为 0，已在 `dataset_source` 登记。
5. 申万行业分类为聚源 MCP 返回值，硬编码于 `instrument_meta.py`。

### 取数前先查工具目录

三个 MCP 共 **211 个工具**，命名互不兼容（tinysoft 的 `TS_Get_StockQuotes_Daily` /
`stockclose3` 两种风格、JY 的自然语言提问、gangtise 的业务语义命名）。
取数前先查表，不要凭记忆选工具：

```sql
-- 我要取什么？按场景查手册（含主工具、备选、完整步骤、实测踩坑）
SELECT scenario, primary_tool, output_target, workflow, gotchas
FROM mcp_tool_playbook WHERE scenario_code = 'quote_daily_bars';

-- 有哪些工具能干这件事？按资产 + 粒度筛
SELECT mcp_server, short_name, batch_capable, csv_export, purpose, caveat
FROM mcp_tool_catalog
WHERE tool_group = '行情' AND asset_class = '股票' AND granularity = '日频';

-- 要批量导出（3 年量级）只能用哪些？——目前只有 gangtise 支持 CSV
SELECT short_name, tool_group FROM mcp_tool_catalog WHERE csv_export = 1;

-- 做 PIT 要避开哪些？PARTIAL/UNKNOWN 表示返回里没有可靠的发布时刻
SELECT short_name, pit_available, caveat
FROM mcp_tool_catalog WHERE pit_available IN ('PARTIAL','UNKNOWN');

-- 哪些工具已经实测跑通过？
SELECT mcp_server, short_name, project_use FROM mcp_tool_catalog
WHERE used_in_project = 1;
```

`pit_available` 是为时点正确性专设的列：`YES` 表示返回自带可得时刻/统计期可直接做
PIT 对齐，`PARTIAL` 表示部分字段有、整体仍需自行构造发布时刻。
**63 个工具属PARTIAL/UNKNOWN**，用它们取宏观或财务数据时必须自行构造 `available_at`。

---

## 3. 阻塞项详述

### ✅ B5 · 真实数据接入（已解除）

原「本会话无金融 MCP」结论**已作废**。当前会话实际可用
`mcp__http-service-tinysoft__*` / `mcp__http-service-JY__*` / `mcp__http-service-gangtise__*`，
已据此完成采集与入库，明细见 §2.7。

### ⛔ F1 · 性能压测

本机是 16GB Mac + Docker 虚拟化 + 12 个容器自身即负载，压出来的数字**没有参考性**，
也不能作为达标证据。必须在与竞赛要求相当的云主机上重测，并在报告中声明测试环境。

---

## 3b. 本轮修复的真实缺陷（均已实证复测）

| # | 缺陷 | 症状 | 修复 |
|:--|:--|:--|:--|
| 1 | `pmi_staleness_days` 静默兜底 | 108,600 行全是 `-1`；根因是 ETL 算出的列名 `pmi_manufacturing_staleness_days` 与 DDL 的 `pmi_staleness_days` 不同名，旧代码 `if col in feat.columns else -1` 永远走 else | 显式改名映射 + **找不到即抛错**，新增防回归探针 |
| 2 | `DROP PARTITION` 批量失效 | ClickHouse 24.3 把同一 multiquery 的多个 DROP 归并成 delete plan，lightweight delete 不支持，报错又被 `\|\| log` 吞掉 → 重复加载叠加重复行 | 逐条执行 + 计数不掩盖；并加 `allow_experimental_lightweight_delete=0` 走经典路径（lightweight 路径单条会卡 >4 分钟） |
| 3 | 物理重复行污染度量 | `market_bar` 裸 `count()` 曾达 138,545（逻辑 119,490）；`macro_indicator` 曾达 2,987（逻辑 1,508） | 逐分区 `OPTIMIZE ... FINAL`，主键唯一率 86.25% → **100%**（当前裸count 与 FINAL 已一致，363,184） |
| 4 | `point-in-time/{date}` 500 | 右表 `trade_date` 已改名 `period_end` 消歧义，循环仍读旧列名 → `KeyError` | 改读 `period_end` |
| 5 | `regime/{date}` 500 | `Regime` 枚举是中文（牛市/震荡），库内存英文码（BULL/RANGE）→ `ValueError`；修好后又暴露 `attributions` JSON 字符串未解析 | API 边界归一化 + 真正 `json.loads`；未知标签明确报错不猜 |
| 6 | 质量接口挡掉唯一一条 BREACH | `dataset` 过滤值误用「可查询表」白名单，`ods.macro_indicator` 被判非法 → 宏观质量页永远拿不到那条 BREACH | 拆出独立的 `QUALITY_DATASETS`（该值走参数化，无注入面） |
| 7 | 血缘接口返回错误占位 | 对**任何**字段都硬编码上游为 `ods.market_bar.close`，问宏观字段也这么答 | 改为读 MySQL `field_lineage` 真实登记 + 递归回溯；查不到就说查不到 |

---

## 4. 常用命令

```bash
cd /Users/al/Desktop/量化

bash bootstrap.sh verify                      # 12 项全量验证
.venv-test/bin/python -m pytest tests/ -q     # 单元测试，当前 16/16

bash deploy/flink/build.sh                    # 免 Maven 编译 Flink 作业
bash deploy/flink/run_job.sh submit|status|stop|reset|tail
bash deploy/seed/seed_infra.sh                # Kafka 主题 + MinIO 桶（幂等）
bash deploy/seed/seed_stream.sh [N]           # N 条合法 + 6 条脏数据
```

### 真实数据链路（`deploy/seed/realdata/`）

```bash
cd /Users/al/Desktop/量化/deploy/seed/realdata

# 1. 变换层：原始 CSV → stage/*.tsv（ClickHouse TSVWithNames + MySQL INSERT 批）
/Users/al/Desktop/量化/.venv-test/bin/python etl_transform.py

# 2. 灌库（幂等可重跑；逐分区 DROP + 分片 INSERT）
bash load_real_data.sh

# 3. 质量探针：19 项实测，结果写 stage/quality_probes.tsv
/Users/al/Desktop/量化/.venv-test/bin/python quality_probes.py
bash load_quality_probes.sh

# 4. 物理重复行清理（ReplacingMergeTree 裸 count() 会虚高）
bash dedupe_clickhouse.sh

# 5. 端到端回归：5 个服务 + 14 项接口 + 关键内容断言
bash verify_all.sh
```

> ⚠️ 灌库脚本里 `DROP PARTITION` **必须逐条执行**，并带
> `--allow_experimental_lightweight_delete=0`。ClickHouse 24.3 会把同一
> multiquery 的多个 DROP 归并成一条 delete query plan，lightweight delete 不支持，
> 报错若被吞掉就会静默叠加重复行。详见 §3b 缺陷 #2。

---

## 5. 技术决策备忘（不要重复踩坑）

1. **arm64 无 PyFlink** → 流式作业用 Java + 镜像自带的 `flink-dist` uber jar + `javac --release 17`；
   官方镜像直接可用，**不需 Rosetta、不需 Maven、不需自建镜像**
2. **Flink 的 jar 必须逐文件挂载**进 `/opt/flink/lib`，整目录挂载会盖掉镜像自带的 `flink-dist-1.18.1.jar`
3. **`ProcessFunction` 定时器只在 keyed stream 可用**
4. **ClickHouse HTTP 的 `query=` 后只能跟 setting**，拼 SQL 会报 `UNKNOWN_SETTING`；
   传 ISO-8601 带时区时刻须加 `date_time_input_format=best_effort`
5. **`Out.collect()` 不能包在解析的 `try` 里**——会把下游故障伪装成脏数据写进死信表
6. **Starlette 静态路由必须先于同层动态路由注册**
7. **任何访问 MySQL 的服务都要装 `cryptography`**（`caching_sha2_password` 冷认证需 RSA）
8. **ReplacingMergeTree 去重发生在后台合并时**，不是写入时；查重数据须带 `FINAL`
9. **`01_tables.sql` 重跑必须加 `--multiquery`**
10. **`set -e` + `grep` 无匹配返回 1 会静默杀脚本**；shell 脚本子命令互调用绝对路径
11. **不要用 `top -l 1` 的 `PhysMem` 判断宿主内存**，用 `vm_stat` + `memory_pressure`
12. **`minio/minio` 镜像没有 `mc` 二进制**
13. **容器时区是 UTC**，比对 Flink 日志时间戳时注意 8 小时差
14. **写库段实为单 subtask**（`keyBy` 常量），parallelism=2 收益在上游 Source 与 parse-validate

---

## 2c. 本轮（任务一 + 模型层）新增内容

### 交付文档

| 文档 | 内容 |
| :-- | :-- |
| `docs/03-任务一-缺口清单与完成度核验.md` | 逐条对照赛题的可验证缺口清单，每条附复现命令 |
| `docs/04-模型层设计与试算.md` | 三个模型的完整设计、试算结果与结论边界 |

### 新增数据资产

**ClickHouse**

| 表 | 行数 | 说明 |
| :-- | --: | :-- |
| `ads.regime_hmm` | 1,332 | Gaussian HMM 逐日状态（2 个 model_version） |
| `ads.changepoint_segment` | 9 | PELT 变点分段 |
| `dws.stock_factor_score` | 108,600 | 150 股 × 726 日横截面综合分 |
| `ads.model_metric` | 154 | 全部实算指标（含过拟合判定） |

**MySQL**

| 表 | 行数 | 说明 |
| :-- | --: | :-- |
| `source_availability_probe` | 19 | 数据源可用性实测登记（含失败与排除） |
| `data_defect_register` | 7 | 缺陷登记（含已修复/已排除） |
| `ingestion_watermark` | 11 | 增量水位（6 OK + 5 EMPTY_BY_DESIGN） |
| `ingestion_schedule` | 9 | 更新调度计划（7 启用 + 2 待数据） |
| `ingestion_batch` / `_item` | — | 批次与受影响分区明细 |

### 新增代码

| 文件 | 作用 |
| :-- | :-- |
| `deploy/seed/realdata/dbq.sh` | 统一只读查询助手（ClickHouse / MySQL） |
| `deploy/seed/realdata/update_orchestrator.py` | 增量更新编排器（status/plan/run/rollback/prune） |
| `deploy/seed/realdata/extract_model_data.py` | 建模数据抽取 |
| `deploy/seed/realdata/model_lib/feature_build.py` | 市场级特征构造 + 无前视标准化 |
| `deploy/seed/realdata/model_lib/hmm_regime.py` | Gaussian HMM（BIC 选 K、状态标注、walk-forward） |
| `deploy/seed/realdata/model_lib/changepoint.py` | PELT 变点检测 + 惩罚扫描 + 对齐统计 |
| `deploy/seed/realdata/model_lib/xs_score.py` | 横截面因子合成与 IC/分层评估 |
| `deploy/seed/realdata/run_model_layer.py` | 模型层运行器 |
| `deploy/seed/realdata/load_model_results.py` | 模型结果入库（幂等） |
| `deploy/seed/realdata/collect_mcp_crossasset.py` | 跨资产采集（需 MCP 权限者执行）+ 落盘后自检 |

### 新增 API

`GET /api/v1/model/` 下 6 个端点：`regimes`、`regime/latest`、`compare`、
`changepoints`、`factor-scores`、`metrics`。

---

## 2d. 本轮修复的缺陷（全部为真实问题，非演练）

| # | 缺陷 | 后果 | 处置 |
| :-- | :-- | :-- | :-- |
| 1 | 手工转录 MCP 数据产生编造值 | Brent `2026-08-31=89.89` 完全虚构，另 6 处不符，bond5Y 整月缺失 | 文件已删除；固化为项目规则 |
| 2 | 同月跨模型版本互相删分区 | `ads.changepoint_segment` 9 行 → 1 行 | `model_version` 进分区键 |
| 3 | 因子目标变量用回溯收益 | 前视泄漏，`reversal_5d` IC 恒为 1.0 | 改用收盘价构造真前瞻收益 |
| 4 | HMM 特征共线（corr 0.99） | BIC 虚高、状态数偏大 | 降至 8 维正交特征 |
| 5 | 高斯发射因重尾发散 | divide-by-zero 崩溃 | ±4σ 截断 + `min_covar` |
| 6 | DRY_RUN 记录了 `partitions_touched` | 回滚会误删真实数据分区 | 改为仅 `--execute` 时记录 |
| 7 | `mysql -B` 吞掉行首空字段 | 水位解析错位 | 改用哨兵值 `'NONE'` |
| 8 | 质量接口数据集白名单过窄 | 4 个真实 BREACH 被挡在 API 外 | 白名单扩到模型层新表 |
| 9 | 基线/HMM 标签未归一化 | 方向一致率恒为 0.0 | 先 `_to_regime` 归一化 |
| 10 | 「有效因子为 0」探针阈值错误 | 745 行正常预热期被判 BREACH | 改为预热期豁免 |

---

## 5b. 技术决策备忘（续，模型层与入库）

15. **禁止大批量手工转录 MCP 返回值**——已实证会产生编造值。改为「采集脚本落盘 + 落盘后自检」
16. **ClickHouse 24.3 不支持 `DROP PARTITION IF EXISTS`**，且多字段分区需 `DROP PARTITION tuple(...)`；
    `system.parts` 返回值带转义反斜杠需还原
17. **同表多模型版本必须把 `model_version` 放进分区键**，否则按月删分区会误删其他版本
18. **ClickHouse HTTP `VALUES` 解析器吃内存**，lowmem profile 下宽表 5000 行即触发 Code 241；
    大批量用容器内 `clickhouse-client` + TSV 流式提交
19. **命令行传 SQL 会撞 ARG_MAX**，十万行级 INSERT 必须用 `--data-binary @file`
20. **`score_samples` 返回 `(loglik, posterior)` 元组**，不是标量
21. **前视泄漏的自检信号：IC 恰为 ±1.0、IC_IR 达 1e16 量级**
22. **HMM 的 BIC 最优不等于可用**：必须同时看状态持续期（经验中位 ≥5 天）与 OOS/IS 比值（≤1.15）
23. **`Regime` 是 `str, Enum`**，可直接 `in` 比较字符串，`.value` 在某些上下文下不可用

---

## 更新说明

**2026-10-08 · 数据量与状态数字复核**

依据线上库实测（ClickHouse `system.tables` / MySQL `COUNT(*)`）修正本文件中的滞后数字：

| 位置 | 原值 | 修正为 |
| :--- | :--- | :--- |
| 阶段 B · B3 | CH 475 行含 `DEMO_SEED` | `DEMO_SEED` **已无残留行**，仅 `STREAM_TEST` 3 + `STREAM_LIVE` 1 |
| 阶段 B · B5 | 165 标的 / 119,490 行 | **505 标的 / 363,184 行**（GANGTISE 358,672 + JY_MACRO 4,508） |
| 阶段 C · C1 | `dws.daily_features` 210 行 | **366,321 行**（FINAL 363,184），与主表逐行一致 |
| §数据量 · `ods.market_bar` | 真实 119,490 / 合成 4 | 真实 **363,180** / 合成 4；区间延至 2026-10-08 |
| §数据量 · `ods.data_quality_metric` | 19 行 / 4 维度 | **38 行** / 12+ 个 `dataset × metric` 组合 |
| §数据量 · `dws.daily_features` | 分 `real-feat-v1` 108,600 + seed 70 两行 | 合并为单行 **366,321**（FINAL 363,184），另补 `dwd.bar_daily` 363,180 |
| PIT 说明 | 实测 119,490 行无例外 | 实测 **363,180 行**无例外 |
| §缺陷表第 3 条 | 历史值未标注 | 补充「当前裸 count 与 FINAL 已一致」 |

**已核对为准确、未改动的项**：B6（新闻 2,646）、B6b（宏观 1,508）、
B6c（资金流 9,750）——这三项与实测一致。

**未复核项**：本文件中模型层（阶段 C 之后）的性能类数字，
以及 §缺陷表中除第 3 条外的历史记录，均为当时的过程记录，保留原样不改。
