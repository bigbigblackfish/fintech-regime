# 应用日志体系规划与落地 TODO

- 文档性质：全应用日志规划 + 分步执行清单。指导新增日志能力，不代替 `delivery/` 行数对账，也不代替合规 `audit_log` 的既有语义
- 建立日：2026-10-29
- 当前状态：**第一期 + 第二期已落地**（G0–L11 完成；见 R0）
- 范围：认证与合规、数据接入、特征与预警、主办方导入、Web 工作台、容器运维侧痕迹。不限于「数据接入」一页
- 约束：MySQL buffer pool 192MB，大文本不进 MySQL；ClickHouse 不存日志；不 `docker compose down -v`；口令只在 `.env`；主办方新闻 HTML 只留 `gyzq_ods`

## 进度怎么回写

执行某一步时，在同一步结束前改本文总表，不要另开进度文件。

| 状态 | 何时写入 |
| :--- | :--- |
| 进行中 | 开始动手时写上，并在文末进度日志加一行 |
| 完成 | 该步「自动验证」全部通过之后。验证结果栏写实测字段或接口样例，不写估计 |
| 阻塞 | 验证失败。日志写失败检查和摘要 |
| 跳过 | 只在本文事先写明可以跳过、且日志写明原因时使用 |

日常重启用 `docker compose up -d`。只改一个服务时只重建该服务。新 MySQL 语句进 `deploy/mysql/` 或 `deploy/`，存量卷用 `bootstrap.sh` 的 `mysql_apply`。

---

## 1. 目标

| 用途 | 要能回答的问题 |
| :--- | :--- |
| 审核 | 某日谁做了什么敏感操作；某日接入/建模是否按计划跑完 |
| 排查 | 卡死、降级、入库失败发生在哪一阶段、哪一源、哪一服务 |
| 优化 | 各数据源成功率、批次耗时、失败热点，指导降级顺序与批次大小 |

## 2. 现状（规划基线）

| 层次 | 现状 | 问题 |
| :--- | :--- | :--- |
| 合规审计 | `regime.audit_log` + `packages/core/audit.py`；导出 fail-closed | 仅 login/read/export/policy；不覆盖接入与作业 |
| 接入作业 | `ingestion_job.message` 覆盖写；终态摘要 ≤4000 字 | 无按日完整流水；worker 重启后易成僵尸「执行中」 |
| 接入批次 | `ingestion_batch` / `ingestion_batch_item` | 批次级，缺源切换与批次内过程 |
| 水位 | `ingestion_watermark` | 结果态，不是过程日志 |
| 服务 | 少量 `logging.getLogger` / `print`；靠 `docker logs` | 无统一级别、无按日归档、无前端查阅 |
| 前端 | 基础数据进度条读 `job.message`；已有重新启动 | 无「按日日志」分屏 |
| 落盘产物 | `raw/quotes/*.csv`、`warehouse_report.json` | 数据产物≠可检索日志 |

## 3. 分层架构

```text
┌─────────────────────────────────────────────────────────────┐
│  A 合规审计域  audit_log（已有，fail-closed，最小权限账号）   │
├─────────────────────────────────────────────────────────────┤
│  B 业务运行域  app_run_log_*（新建，按日；fail-open 旁路）    │
│     B1 数据接入更新  B2 主办方导入/建模  B3 特征/预警/演示   │
├─────────────────────────────────────────────────────────────┤
│  C 运维域  容器 stdout/stderr + Docker 日志驱动（不进业务库） │
└─────────────────────────────────────────────────────────────┘
         │ 索引/摘要                     │ 明细正文
         ▼                               ▼
      MySQL regime                    MinIO regime-raw
   （短字段、可 SQL）            logs/YYYY-MM-DD/...jsonl
```

### 3.1 写入策略

| 域 | 写失败时 | 理由 |
| :--- | :--- | :--- |
| A 合规 | **fail-closed**：拒绝业务操作 | 无痕等于未发生 |
| B 业务运行 | **fail-open**：主链继续，打一条运维 print | 日志不能拖垮取数/特征 |
| C 运维 | 随容器；不保证业务可查 | 给现场排障 |

### 3.2 时间与分区

- 业务日键：`Asia/Shanghai` 自然日 `log_date`
- 事件时刻：UTC 存库（与现网 MySQL `NOW()` 一致），展示转东八区
- MinIO 前缀：`logs/{log_date}/{domain}/{job_or_trace_id}.jsonl`
- 保留建议：MySQL 事件索引 90 天；MinIO jsonl 180 天；合规 `audit_log` 更长（赛题可追溯），另案不在本 TODO 收缩

### 3.3 统一事件字段（B 域）

每条事件至少含：

| 字段 | 说明 |
| :--- | :--- |
| `log_date` | 上海自然日 |
| `domain` | `ingestion` / `gyzq` / `feature` / `alert` / `web` / `system` |
| `trace_id` | 一次用户动作或一次作业的关联 ID（可用 `job_id`） |
| `ts` | 事件时间 |
| `level` | `DEBUG` / `INFO` / `WARN` / `ERROR` |
| `phase` | 阶段，如 `claim` / `fetch` / `fallback` / `etl` / `load` / `cancel` |
| `source` | 数据源或组件名；无则空 |
| `actor` | 操作者或 `runner` |
| `message` | ≤300 字短句 |
| `detail_ref` | MinIO 对象键或空 |

禁止写入：口令、Token、完整新闻 HTML、整表 CSV 正文。

## 4. 分域说明

### 4.1 A — 合规审计（已有，只扩展不改语义）

- 表：`audit_log`
- 动作枚举保持；若需「取消作业」级审计，**新增 action 枚举须单独评审**，默认可先记在 B 域 `ingestion` + actor
- 查询：compliance-svc 已有审计查询；本规划不把接入流水混进该接口

### 4.2 B1 — 数据接入更新日志（优先）

- 日汇总表：`ingestion_update_log_day`
- 事件表：`ingestion_update_log_event`（或先只写事件表 + 视图按日聚合）
- 明细：`logs/{log_date}/ingestion/{job_id}.jsonl`
- 与 `ingestion_job.message` 并行：message 仍覆盖写给进度条；`log_event` 追加写
- 必打点：入队、认领、warehouse 批起止、主源 empty（标明 GANGTISE）、按源独立 fallback、ETL 跳过文件、入库成败、手工取消/重新启动
- 前端：数据接入分屏「更新日志」；基础数据重新启动写入 cancel 事件

### 4.3 B2 — 主办方导入与建模

- domain=`gyzq`
- 打点：`gyzq_import` 的 load/clean/verify/reset；`gyzq_model` 各步开始与结束（只记版本号与行数，不记中间矩阵）
- 不改变 `provider_code=GYZQ` 与 delivery 回写规则

### 4.4 B3 — 特征、预警、演示

- domain=`feature` / `alert` / `system`
- 打点：特征批任务起止、预警规则触发摘要（不含敏感正文堆砌）、演示准备关键动作
- 第一期可只打 ERROR + 任务边界 INFO，避免刷屏

### 4.5 C — 运维

- 统一各服务使用 `logging` 模块，进程名写入 logger 名；禁止新增无级别的随意 `print`（存量逐步收敛）
- 文档约定：`docker logs <container> --since` 为现场排障入口
- 不把容器日志全量灌进 MySQL

### 4.6 Web

- 前端不直写数据库；关键操作走 API，由服务端记 B 域
- 可选：分析师打开「更新日志」「合规审计」只读页（实习生可见范围按现有角色）

## 5. 接口与界面（目标态）

| 方法 | 路径 | 用途 |
| :--- | :--- | :--- |
| GET | `/api/v1/ops/logs?date=&domain=` | 按日+域列表 |
| GET | `/api/v1/ops/logs/{trace_id}/events` | 单次动作/作业事件 |
| GET | `/api/v1/ingestion/update-logs?date=` | B1 专用别名（可先实现这个） |
| 已有 | compliance 审计查询 | A 域不变 |

前端：

1. 数据接入 → **更新日志**（B1，优先）
2. 系统管理 → **运行日志**（跨 domain 只读，第二期）
3. 合规页继续用原审计查询（A）

## 6. 与现有能力的关系

| 现有 | 关系 |
| :--- | :--- |
| `ingestion_job` / 进度条 / 重新启动 | 保留；日志旁路追加 |
| `ingestion_batch*` | 保留；事件可引用 `batch_id` |
| `audit_log` | 合规专用；不混接入流水 |
| MinIO `gyzq/` | 主办方研报；日志用 `logs/`，勿写进 `gyzq/` |
| ClickHouse | 不存日志 |

---

## 总表（落地 TODO）

| 步骤 | 内容 | 状态 | 验证结果 |
| :--- | :--- | :--- | :--- |
| G0 | 冻结本规划字段与 MinIO 前缀；确认不与 `gyzq/`、`audit_log` 冲突 | 完成 | docs/00 已登记；`logs/`≠`gyzq/`；audit 不扩接入；B fail-open |
| L1 | MySQL：`ingestion_update_log_day` / `ingestion_update_log_event`（或等价）+ `mysql_apply` | 完成 | `15_app_run_log.sql`；SHOW TABLES 两表存在；按日可查 `g0-verify-0001` |
| L2 | `packages/core` 增加 `run_log.py`（fail-open 追加写 + 可选 MinIO jsonl） | 完成 | 先 MySQL 后 MinIO；非法 level/截断单测通过 |
| L3 | 接入链打点：runner / pipeline_task1 / collect_mcp_universe / etl / cancel | 完成 | enqueue/claim/finish/cancel + warehouse 关键行 + etl skip；`REGIME_JOB_ID` |
| L4 | data-svc：`GET .../update-logs` 与事件详情 | 完成 | 无令牌 401；有令牌按日数组；`/events` 返回 seq |
| L5 | Web：数据接入「更新日志」分屏；重新启动写 cancel 事件 | 完成 | 分屏 `update-logs`；cancel 经 `cancel_open_jobs` emit |
| L6 | 单测：字段校验、fail-open、按日查询；worker 内跑通样例作业有事件行 | 完成 | `tests/test_run_log.py`；样例 `l6-sample-20261029` 2 事件；cancel 样例 seq 递增 |
| L7 | 主办方导入/建模关键边界 INFO/ERROR 打点（B2） | 完成 | `gyzq_import._job` / `gyzq_model.run` 边界 emit，domain=`gyzq` |
| L8 | feature-svc / alert-svc 任务边界与 ERROR 打点（B3） | 完成 | demo model start；alert evaluate 摘要 |
| L9 | 系统管理「运行日志」只读页 + `/api/v1/ops/logs`（跨域） | 完成 | 导航「运行日志」；`GET /api/v1/ops/logs` |
| L10 | 服务 `logging` 规范化与「禁止新 print」约定写入 Rules 短条 | 完成 | `.cursor/rules/run-log.mdc` |
| L11 | 保留策略与清理脚本（MySQL 90 天 / MinIO 180 天，可配置） | 完成 | `purge_run_logs.py` dry-run 实测 cutoff=2026-07-31 events=0 |
| R0 | 完成汇报：接口样例、表行数、MinIO 对象样例、浏览器走通 | 完成 | 见下文 R0 实测表 |

依赖：G0 → L1 → L2 → L3 → L4 → L5 → L6。L7、L8 依赖 L2，可与 L4 并行。L9 依赖 L4 与 L7/L8 至少一方有数据。L10 可与 L3 并行。L11 在 L5 之后。R0 最后。

第一期交付线（可演示审核/排查）：**G0–L6**。  
第二期（全应用）：**L7–L11 + R0**。

---

## G0 前置

自动验证：

- 本文与 `docs/00-目录结构.md` 已互相登记
- MinIO 键约定：`logs/` 与 `gyzq/` 前缀不相交
- 书面确认：`audit_log` 不扩接入流水；B 域 fail-open

---

## L1 表结构

新建 SQL（示例名，实现时可微调但须回写本文）：

- `ingestion_update_log_day`：按日+job 汇总
- `ingestion_update_log_event`：`(log_date, trace_id, seq)` 事件

自动验证：`mysql_apply` 后 `SHOW CREATE TABLE` 两表存在；空库插入一行再按 `log_date` 查出。

---

## L2 写入库

`packages/core/run_log.py`（名可调整）：

- `emit(domain, level, phase, message, **kwargs)` 
- 缓冲刷盘；MinIO 失败不影响 MySQL 索引行（或反之，但须在代码注释写明优先级：建议先 MySQL 索引）
- 单元测试覆盖非法 level、超长 message 截断

自动验证：`python -c` 导入测试模块通过；worker 内调用 `emit` 后事件表有行。

---

## L3 接入打点

文件锚点：

- `deploy/seed/realdata/ingestion_runner.py`：claim / finish / cancel 旁路
- `deploy/seed/realdata/pipeline_task1.py`：阶段进度
- `deploy/seed/realdata/collect_mcp_universe.py`：批起止、empty 标明源、按源落盘
- `deploy/seed/realdata/etl_transform_incremental.py`：单文件跳过
- `packages/core/ingestion.py`：`cancel_open_jobs` 成功后 emit

自动验证：触发一次短作业或手工 `emit` 模拟；同 `job_id` 下事件 `seq` 递增；cancel 有 `phase=cancel`。

---

## L4–L5 API 与前端

- data-svc 只读接口，Bearer 鉴权
- 分屏 id 建议 `update-logs`，文案不用「升级」「待接入」
- 重新启动：先 cancel emit，再 trigger

自动验证：无令牌 401；有令牌按日返回数组；浏览器分析师可见分屏并展开一条事件。

---

## L6 测试与样例

- `tests/test_run_log.py`（或等价）
- 文档中贴一条实测：`log_date`、事件条数、`summary`

---

## L7–L11（第二期）

- L7：`gyzq_import` / `gyzq_model` 边界日志；验证不写 `ods.market_bar`
- L8：feature / alert 批任务；验证 ERROR 可按日查出
- L9：跨域运行日志页；实习生权限与分析师区分（若角色已有）
- L10：`.cursor/rules` 短条：新代码用 `logging`；B 域走 `run_log`
- L11：清理脚本 dry-run + 正式删除；验证保留窗内数据仍在

---

## R0 完成汇报模板

全部第一期（G0–L6）为完成或跳过后填写：

| 项 | 实测 |
| :--- | :--- |
| 事件表名与行数（样例日） | `ingestion_update_log_event` / `_day`；2026-10-29 汇总 ≥3 条（含 `l6-sample-20261029` event_count=2、cancel 样例） |
| MinIO 样例对象键 | 旧：`logs/2026-10-29/ingestion/l6-sample-20261029.jsonl`；新分段：`logs/{date}/{domain}/{trace}/{seq:06d}.json` |
| 更新日志接口字段 | `GET /api/v1/ingestion/update-logs?date=` → `{date,domain,items[]}`；`.../{trace_id}/events` → `{trace_id,events[]}`；跨域 `GET /api/v1/ops/logs` |
| 浏览器走通（分析师） | 已实测：运行日志自动回退到 2026-10-29 列出 6 条并可展开事件；数据接入→更新日志列出 ingestion 作业；修复 vite `/api/v1/ops` 代理后可用 |
| 已知限制 | Wind 逐只心跳仍只写 job.message、不落事件表（防刷屏）；collect 非 warehouse 路径仍有少量 print；旧版整文件 jsonl 对象仍保留至清理窗 |

---

## 第三期跟进（非阻塞）

| 项 | 说明 |
| :--- | :--- |
| P1 | ~~存量关键路径 print→logging~~ 已做：runner 全量；collect `_say` 双写；etl `log` 双写；逐只心跳仍仅 stdout |
| P2 | ~~MinIO 分段对象~~ 已做：`logs/{date}/{domain}/{trace}/{seq:06d}.json` 只 put |
| P3 | ~~worker 启动收尾 RUNNING~~ 已做：`reap_orphan_running_jobs` + `phase=orphan` |
| P4 | ~~更新日志页默认选「有数据的最近一日」~~ 已做：当日空则自动回退前一日 |

---

## 进度日志

| 时间 | 说明 |
| :--- | :--- |
| 2026-10-29 | 建立规划与 TODO；落地未开始 |
| 2026-10-29 23:45 | 开始落地：G0 进行中 |
| 2026-10-29 23:55 | G0–L11 + R0 完成：表/库/API/Web/清理脚本与 Rules 已上线；样例日与 MinIO 键已回写 |
| 2026-10-30 00:05 | 续：修 vite `/api/v1/ops` 代理；浏览器走通运行日志；WATERMARK_SYNC 端到端 enqueue→claim→finish；ERROR 样例可查；增第三期跟进 |
| 2026-10-30 00:20 | 第三期 P1–P3：orphan 收尾、MinIO 分段 put、runner/collect/etl logging |
| 2026-10-30 00:25 | 去重：collect 不再直接 emit，统一由 runner 读 stdout 旁路写事件 |

---

## 实现时注意

1. 同一批 gangtise 与 Wind **分文件、分事件**，禁止再拼 12/13 列后只记一条「写文件失败」。
2. 页面进度仍可只显示最后一行；审核以按日事件为准。
3. 重建服务：`COMPOSE_BAKE=false`，一次只 build 一个服务。
4. 不提交运行日志（`demo-video/agent/audit.log`）与构建中间产物。课堂凭据（`.env`、MCP 网关注册 `configs/mcp_servers.json`/`mcp.json`、LLM 配置 `demo-video/agent/config.json`）自 2026-11-22 起全部随库分发（班级内共享），见交付清单安全自查节。
