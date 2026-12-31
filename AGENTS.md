# AGENTS.md — 开发代理规则（工具无关）

本文件是本项目 AI 编码代理规则的**唯一权威来源**，适用于任何编码代理（Claude Code、Codex、Copilot、Cursor 等）。
`.cursor/rules/*.mdc` 是指向本文件对应章节的薄引用（只保留触发条件和红线摘要），`CLAUDE.md` 通过 `@AGENTS.md` 导入本文件。**新增或修改规则只编辑本文件**，不要把规则正文写回 `.cursor/rules/`。

项目：上海科技大学金融科技竞赛「市场状态（Regime）监控与投研工作台」。
技术栈：Docker Compose（项目名 `fintech-regime`）+ ClickHouse / MySQL / MinIO / Redis / Flink + FastAPI 微服务 + React 工作台。

---

## 0. 全局红线（任何改动前先过一遍）

1. **保数据**：栈通常已在跑，行情与业务数据在命名卷里。禁止 `docker compose down -v`。
2. **保作业**：不改 Flink 作业就不要重启 `flink-jm` / `flink-tm`（JobManager 重启后作业不会自动恢复）。
3. **保内存**：ClickHouse 容器 2048MB / 进程硬顶 1500MB。禁大表 `FINAL`；**不得无约束做全量操作**，大表键级聚合按月分片是既定策略（§4）；**已核实的历史落盘数据不得随意重置**——修复/补链只按水位缺口增量，全量重灌、`TRUNCATE`、`DROP` 须单独决策留档。遇 Code 241 先改查询形态，默认不加内存。
4. **保密**：口令只放 `.env`。日志禁止写入口令、Token、整表 CSV、新闻 HTML 正文。
5. **保交付真实**：未真正入库/上传前，评委文档保持「待入库」，禁止写估计值。
6. **不造数**：界面空值留白，不补造状态、预警或缺口数据。
7. **自包含编排**：应用由 `docker compose up -d` 一键拉起，资源调配（`mem_limit` / `cpus`）与周期任务全部在编排和应用内自管——**禁止引入 Windows 计划任务、宿主 cron 等**周期性/常驻**的系统级调度**（一次性临时任务用后即删，不在此限）。周期性新需求一律在 `ingestion_schedule` 登记计划、由 `ingestion_runner` 消费；一次性诊断/复核优先在会话内即时执行，不便即时执行的可用一次性计划任务兜底。资源边界只写 compose，不依赖宿主调优。

课堂凭据（`.env`、`configs/mcp_servers.json`、`mcp.json`、`demo-video/agent/config.json`）随库分发、仅班级内共享（2026-11-22 定案）；日志与构建中间产物不入库。

---

## 1. 运行栈操作

- 编排是根目录 `docker-compose.yml`（`docker-compose.full.yml` 只引用它）。
- 日常拉起：`docker compose up -d` 或 `start-windows.ps1`。`bootstrap.sh` 只用于新环境的 init、pull、up、schema。
- **首启自动化（2026-12-20 起）**：空数据卷首启时，MySQL / ClickHouse 由 initdb 挂载自动完成建表与种子（清单与 bootstrap 同口径，含审计低权账号，见 `deploy/init/mysql_init.sh`）；Kafka topic、MinIO 桶、Flink 作业由三个一次性 init 容器（kafka-init / minio-init / flink-init，`restart: "no"`）幂等补齐。日常 up 重跑只做存在性检查、绝不取消在跑作业；Flink 作业缺失时自动补交（顺带治「JM 重启后作业不恢复」）。真实数据灌库仍走调度管道，不在首启链路里。
- Flink 连接器 jar（`deploy/flink/lib/*.jar`，6 个约 15MB）与作业 jar（`jobs/target/market-bar-job.jar`）**随仓库分发**——clone 后纯 compose up 即可起全栈，勿再用 ignore 规则排除。
- 只改一个服务时重建该服务：`docker compose up -d --build <svc>`（data-svc / feature-svc / alert-svc / compliance-svc / web / ingestion-worker）。
- Windows 休眠后容器时间落后：跑 `deploy/windows/sync-docker-clock.ps1`（`start-windows.ps1` 拉栈前自动跑）。按 UTC epoch 对齐 Docker Desktop VM；业务日历仍用各服务的 `Asia/Shanghai`。
- 新的 ClickHouse / MySQL 语句放进 `deploy/`，用 `bootstrap.sh` 的 `ch_apply` / `mysql_apply` 执行。卷非空时初始化目录不会重跑。ClickHouse 多语句带 `--multiquery`。含中文的 SQL 用 `docker cp` 后在容器内执行，避免 Git Bash 把 stdin 再转一次码。
- 定时/周期/探测类新需求：计划行写 `ingestion_schedule`（`HH:MM` 或「每 30 分钟」），pipeline 在 `packages/core/ingestion.py` 的 `_PIPELINE` 与 `mcp_scheduler.SCHEDULE_PIPELINE` 登记后由 `ingestion_runner` 消费；时长预估同步 `schedule_planning.DEFAULT_DURATION_SEC`，错峰规则见 §0-7 与 `detect_conflicts`。
- MySQL buffer pool 192MB，大文本不进 MySQL。

## 2. 服务与代码分层

| 服务 | 端口 | 职责 |
| :--- | :--- | :--- |
| data-svc | 8001 | 行情、质量、接入 |
| feature-svc | 8002 | 特征、状态；GraphQL 在 `/graphql` |
| alert-svc | 8003 | `service/rules.yaml`；WebSocket `/ws/alerts` |
| compliance-svc | 8004 | 分级、披露、审计 |
| web | 5173（`WEB_PORT` 可覆盖） | React 工作台，转发 `/api`、`/feat`、`/alert`、`/comp` |

- `/health`、`/ready`、`/docs` 和登录接口不鉴权；其他业务接口要 Bearer 令牌。
- SQL 使用参数绑定。数据集名和标的走现有白名单。
- **可复用逻辑放 `packages/core`，服务只做传输和鉴权。**
- 开发时由 web 转发接口，**不另加网关容器**。
- 改完执行 `python -m pytest tests/ -q --cov=packages --cov=services`，覆盖率保持 30% 以上。

## 3. 数据分层与可重跑写入

- ClickHouse 放时序，库为 `ods` / `dwd` / `dws` / `ads`。MySQL 库 `regime` 放维度、契约、血缘、接入队列和小清单。MinIO 桶 `regime-raw` 放原文。Redis 只缓存热特征。
- 事实表保留 `available_at`（何时可得）。`asset_type` 只用 `EQUITY`、`INDEX`、`FUND`、`BOND`、`COMMODITY`、`FX`、`FUTURE`。
- `ods.market_bar` 是 `ReplacingMergeTree`，排序键 `(symbol, trade_date)`，同键后写入的行会留下。**读去重结果用 `dwd.bar_daily`**。
- `ads.regime_verdict` 是规则基线，`ads.regime_hmm` 是统计模型，标签分表存放。
- 灌库先按分区或主键清空再写，保证重跑不叠行。打开 SQLite 源库用只读模式。

## 4. ClickHouse 容量（Code 241）

限额权威：本节与《Docker维护文档》容量基准（2026-11-07 扩容：容器 2048m / 进程顶 1500MB）；常量与热路径守卫：`deploy/seed/realdata/ch_capacity.py`、`tests/test_ch_capacity_guard.py`。
单查询建议 `SETTINGS max_memory_usage=250000000, max_threads=1`。

**必须遵守：**
- 禁止对 `ods.market_bar` 做全表 / 大窗 `FINAL`（含 `FROM ods.market_bar FINAL`），热路径守卫会拦。
- **大表键级聚合必须按月分片（既定策略，违者守卫测试拦）**：`ods.market_bar` / `dwd.bar_daily` 上的键级哈希聚合（`GROUP BY (symbol, trade_date)`、键级 `uniqExact`）必须带 `toYYYYMM(trade_date)=` 月界，或属于守卫测试里显式登记的小子集白名单（crossasset、`source IN (BACKUP_*)`、`symbol IN` 观察池、点查）。2026-12-08 两起 Code 241 均为全表键计数形态。
- **修复与补链只做缺口增量**：备链采集、白名单提升、缺口回填一律从 `ingestion_watermark` 推缺口日期窗，禁止全史重灌；不得随意重置已核实的历史落盘数据（ods 已入库行不 `TRUNCATE` / `DROP` / 整段重写，确需重置须单独决策留档）。
- 去重读优先 `dwd.bar_daily`；贴源去重用按月 `GROUP BY (symbol, trade_date)` + `argMax(..., ingested_at)`（见 `refresh_dwd.py`）。
- 禁止把整表 `(symbol, trade_date)` 拉进 JOIN 右表（`FillingRightJoinSide` 易 ~640MB→241）。白名单提升只对影子候选键做 `LEFT ANTI JOIN`（`promote_backup.py`）。
- 大批量按片插入；刷新前可 `SYSTEM DROP MARK/UNCOMPRESSED CACHE`。
- 出现 Code 241：先改查询形态 / 跳过无收益重活，默认不加 `mem_limit` / 进程顶。若必须加，两层同步且进程顶 < 容器顶 − 200MB。
- `MCP_UNIVERSE` 本轮无新入库 → 跳过 `refresh_dwd` / `quality_probes`（`pipeline_task1.py`）。
- 水位同步、质量探针、运行概览、宽度重算、跨资产计数、模型导出：不要再引入 `market_bar FINAL`。
- 基础数据清单和运行概览读 `dws.bar_symbol_span`（`refresh_dwd.py` 按月从 `dwd.bar_daily` 汇总）。不在请求路径对明细做全表 `GROUP BY` / `uniqExact`。
- 勿把全历史 `OPTIMIZE … FINAL` 当日常刷新。

**可接受：** 小表或强过滤点查（`ads.*`、`ods.market_breadth`、`symbol`+`trade_date` 点查用 `argMax`）；宏观等千行级表 `GROUP BY` 去重即可。

**改相关文件时：** 动 `deploy/seed/realdata/**`、`deploy/seed/backup/**`、`services/data-svc/**` 里的 CH SQL，跑守卫单测；新的大表查询必须落入守卫单测（月界、点查、白名单小子集三选一），新小子集先在守卫测试登记再使用。

## 5. 主办方（GYZQ）数据交付

评委文档在 `delivery/`，不要把清单正文写进规则文件。

- 主办方每一行带 `provider_code = 'GYZQ'`。备查库是 `gyzq_ods`，表名不再加 `gyzq_`。进入现有 `dwd` 或 `regime` 的清洗表、以及 MinIO 键，才用 `gyzq_` / `gyzq/` 前缀。
- 备查行数对 `quartDB/quartDB.db`。`quartDB/全球资金信息摘要/` 的 1,000 个 md 原样进 MinIO，对象键默认 `gyzq/research/全球资金信息摘要/<原文件名>`。文件名 UTF-8 超 255 字节时 MinIO 拒绝该路径分量，键改为同目录 `<SHA256>.md`，原名留在 `file_name`。元数据进 `regime.gyzq_research_doc`。
- 研报一致性是对象数、字节数和 SHA256，不改写正文，不并入 `ods_document`。新闻正文只留在 `gyzq_ods.news_corpus`，不另存 MinIO。
- 清洗可以增列、拒行，不删备查行。拒行进拒绝表。**主办方价格不写入 `ods.market_bar`**。
- 未真正入库或上传前，`delivery/01-主办方数据一致性说明.md` 的落地行数和对象数保持「待入库」，禁止写估计值。
- 每次建表、灌库或改映射后，用实测计数回写该说明第 5 节，并同步 `delivery/02-评委审阅交付清单.md` 里主办方数据各行的状态。

```text
备查：gyzq_ods.asset_price.provider_code = 'GYZQ'
清洗：dwd.gyzq_asset_daily
不要：gyzq_ods.gyzq_asset_price，也不要写入 ods.market_bar
```

## 6. 日志约定

- 合规审计走 `audit_log`（fail-closed），不要把接入/作业流水写进审计表。
- 业务过程事件走 `packages/core/run_log.py` 的 `emit`（fail-open）：先 MySQL `ingestion_update_log_*`，可选 MinIO `logs/{date}/{domain}/{trace}.jsonl`。
- 新服务代码用 `logging` 模块；不新增无级别的随意 `print`（存量逐步收敛）。排障仍可用 `docker logs`。
- 禁止写入：口令、Token、整表 CSV、新闻 HTML 正文。
- 作业子进程可通过环境变量 `REGIME_JOB_ID` 关联 `trace_id`。

## 7. 工作台前端（services/web）

`services/web` 是登录后的**日频监控终端**。色板只使用 `src/theme.css`（浅底 `--bg`，顶栏 `--navy`，底边 `--maroon`）。`docs/05-浅色专业主题规范.md` 只用于 `docs/architecture`、`docs/demo` 等静态页，两套变量不混用。静态页文案遵循 `docs/18-答辩静态页表述规范.md`。界面结构、导航和页面分工以 `docs/30-工作台界面落地.md` 为准；投研主屏六条标准以 `docs/24-前端设计审核-专业终端.md` 第 2 节为准。

- 侧栏和页脚以登录后的 `GET /feat/api/v1/auth/menus` 为准。分组只是侧栏标题。新增功能在 `packages/core/iam_catalog.py` 登记子菜单，**不写角色数组**。角色、账号、授权分别在系统管理的「角色管理」「账号管理」「权限管理」；可见范围在权限管理里勾选。登录框不预填口令。
- 状态页首屏同时给出交易日、HMM 中文标签、后验、方向、权益/防御权重，以及分开标题的规则基线。五层（宏观、汇率、债券、商品、股票）只保留层名、状态、决定数字、截至日。
- 行情涨红 `#d32029`、跌绿 `#109868`，带正负号。牛/熊/震荡用 `#0d7a56` / `#7c180e` / `#8a5a10`，旁边写中文。同一张卡里不用两套绿色。波动热力只用蓝色深浅，标题写明含义。
- 每个读数带交易日或发布日，单位跟在数字后。数字用 `tabular-nums`。空值留白，不补造数据。库内没有的指标放默认折叠的「尚未入库的指标」，不占主屏。
- 面向用户的导航和标题不用「升级」「待接入」「试点」。未接入的研究模型写「研究预留」。HMM 与 `ads.regime_verdict` 分列，一致率不写成分类准确率。
- 热力默认窗口跟库内最新交易日，格子和月刻度在投屏上能对上日期。预警只显示连接状态和最近一条；没有推送时写「尚未触发」，不单独占大卡。
- 接口走现有代理 `/api`、`/feat`、`/alert`、`/comp`。不新增网关，不做可拖拽看板。改完只重建 web：`docker compose up -d --build web`。**用两个授权不同的账号各走一遍改过的页面。**

## 8. 设计上下文（面向 UI/设计类任务）

- 用户：投资分析人员、量化研究人员与研究机构管理者；高信息密度环境下完成市场状态判断、信号核验、跨资产研究、证据追溯和投研简报生成。
- 品牌：专业、克制、可信；机构投研的严谨与确定性，海军蓝与金色点缀；避免营销页渐变、霓虹光效和泛 AI 装饰。
- 审美：机构级研究终端 + 编辑式信息层级；深/浅双主题；清晰分隔线、适度留白、紧凑不拥挤。正文 ≥16px，辅助信息与表格 ≥14px。
- 原则：按「发现信号—验证证据—形成观点—跟踪决策」组织功能；左侧主导航承载稳定工作区，顶部只放全局搜索、日期上下文、主题和账户；数字对齐、红涨绿跌、状态文字+图形双通道；层级靠位置/字重/间距，不靠过小字号；所有结论可追溯至证据，演示数据明确标识。

---

## 9. 文档更新规范（及时性优先）

文档不是事后补写的交付物，而是变更的一部分：**改了什么，当次提交就把文档改到什么**。

### 9.1 更新时间标识

- `README.md` 首页标注 `> 最近更新：YYYY-MM-DD —— 一句话变更摘要`，仓库发生实质变更时同步刷新。
- `docs/` 下每份文档头部（标题下第一行）标注 `> 更新时间：YYYY-MM-DD`；同批大改可再附一句变更摘要。
- 更新时间写**实际修订日**，不是创建日；小修（错别字、格式）也如实刷新。

### 9.2 及时更新

- 代码、配置、数据链路、部署行为发生实质变更时，受影响的文档必须与代码**同一批提交**更新，不得积压到事后补写。
- 新机制 / 新接口 / 新操作流程：新建编号文档 `docs/NN-标题.md`（编号顺延当前最大值），并在 README 或 `docs/00-项目总览与TODO-v2.0.md` 补引用。
- 实测结论（容量、延迟、覆盖缺口、已知缺陷）落文档时必须带**实测日期与样本规模**，不用绝对化表述。
- 文档与代码冲突时以代码为准，且必须在当次提交内消除冲突（改文档或改代码，二选一）。

### 9.3 文档分层

- **活文档**（`docs/00` 总览、`docs/09/10/11` 三任务进度）：记录当前状态与缺口，随进度刷新。
- **专项文档**（如 `docs/43` 容器更新手册、`docs/46` MX 补漏机制）：记录机制与操作步骤，只在机制变化时更新。
- 同一信息只在一处维护，其他位置放链接，避免双写漂移。

---

## 规则维护

- **单一来源**：规则改动只编辑本文件。`.cursor/rules/*.mdc` 仅为薄引用（4 条 alwaysApply：`agents-source`、`running-stack`、`clickhouse-capacity`、`run-log`；4 条按 glob 挂载：`services`、`data-layout`、`gyzq-delivery`、`web-terminal`），正文不含规则细节；仅当触发范围（globs / alwaysApply）变化时才调整其 frontmatter。
- Cursor 侧由 `.cursor/rules/agents-source.mdc`（alwaysApply）告知代理：动手前读本文件相关章节，规则维护只改本文件。
- 更细的权威文档：容量本文件 §4 与《Docker维护文档》；界面 `docs/30`、`docs/24` §2；静态页 `docs/05`、`docs/18`；交付 `delivery/01`、`delivery/02`。
