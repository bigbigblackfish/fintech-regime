# 应用更新与 Gitea 仓库一致性检查报告

- 检查日期：2026-11-19（第一轮）、2026-11-21（第二轮复核）
- 检查范围：Gitea 服务端、Git 仓库、源码检出、运行中的容器镜像、离线包、引导脚本
- 结论：第一轮发现 2 个 P0、3 个 P1、3 个 P2，全部修复并实测通过；第二轮（系统管理新增 LLM 配置与演示视频功能之后）又发现 1 个 P1、1 个 P2，同样已修复。
- 留待人工决策 4 项，见第 6 节。

本报告所有结论均来自本机实测，不含推测。每条问题都附了可复现的取证命令。

---

## 0. 第二轮复核（2026-11-21）：新功能入库后的再次分裂

两天后新增了「LLM 配置」「演示视频」两个菜单页与整套演示视频产线。这次复核的价值在于：**它证明了"改完代码不等于应用现状"——运行中的应用已经带上了新功能，而仓库里还没有。**

### P1-4 IAM 目录在四个服务之间版本分裂（真实隐患，不只是镜像过期）

审计脚本报出 6 个 DIFF + 2 个 MISS：

```
DIFF  feature-svc      packages/core/iam.py
DIFF  feature-svc      packages/core/iam_catalog.py
DIFF  data-svc         packages/core/iam.py
DIFF  data-svc         packages/core/iam_catalog.py
DIFF  web-regime       services/web/src/main.jsx
DIFF  web-regime       services/web/src/theme.css
MISS  web-regime       services/web/src/llm/LlmConfigView.jsx
MISS  web-regime       services/web/src/video/DemoVideoView.jsx
```

`feature-svc` / `data-svc` 的镜像在 11-20 重建过，容器里的 `iam.py` 已经是新版；`alert-svc` / `compliance-svc` 还是 11-19 的旧版：

```
feature-svc     c7f7abcd9f5a7ff6   ← 新版（与工作区一致）
data-svc        c7f7abcd9f5a7ff6   ← 新版
alert-svc       53d31029da39a094   ← 旧版（= HEAD）
compliance-svc  53d31029da39a094   ← 旧版
工作区          C7F7ABCD9F5A7FF6
HEAD            53d31029da39a094
```

**为什么这不只是"镜像过期"**：`iam.py` 的 `_ensure_bootstrap()` 会把 `iam_catalog.CATALOG` 灌进 MySQL 的 `iam_menu` 表，而这张表是**四个服务共享**的。旧版目录缺 `llm-config` 与 `demo-video` 两行，`alert-svc` / `compliance-svc` 启动时会把旧目录重新写回去，菜单就会分裂成"有的服务认新菜单、有的不认"。

处置：重建 `alert-svc` / `compliance-svc` 镜像并 `--force-recreate` 容器。重建后 `iam_menu` 实测有 9 条系统管理菜单（含 `llm-config` 80、`demo-video` 90），`iam_seed` 有 `admin_tools_20261120` 幂等标记，总菜单 24 条。

### P2-4 演示视频产线 142.6 MB，其中 111 MB 是不该入库的产物

`demo-video/` 共 193 个文件。按「仓库策略：仅入库代码与文档」拆分：

| 类别 | 内容 | 处置 |
| :--- | :--- | :--- |
| 脚本与规格（14 个） | `build-video.sh`、`build-final.sh`、`capture.mjs`、`render-arch.mjs`、`generate-tts.py`、`make-audio.py`、`smoke.mjs`、`agent/agent.py`、`agent/rewrite_narration.py`、`agent/start.sh`、`NARRATION.json`、`timing.json`、`SHOTLIST.md`、`README.md` | **入库** |
| 中间产物（约 102 MB） | `frames/` 下的截图帧、分段视频、字幕、音频 | 不入库，可由脚本重新生成 |
| 运行归档（11.2 MB） | `runs/<时间戳>/` | 不入库 |
| 成片（29 MB） | `regime-demo*.mp4` | 不入库，沿用仓库既有的 `*.mp4` 规则 |
| 密钥 | `agent/config.json`（LLM KEY）、`agent/audit.log` | 不入库，已在 `.gitignore` |

`__pycache__/` 由通用规则排除。

### 第二轮的其他动作

- 补齐默认分支：`feature/lite-board-and-offline-bundle` 经 PR #3 合入 `main`（`01d5a25` → `2682045`），**评审 `git clone` 默认拿到的就是当前版本，不用再切分支**。
- 源码检出 `D:\fintech-regime-source` 切到 `main` 并硬重置到 `2682045`，工作区干净。
- 首次合并之后 `git push origin feature:main` 就不再可用（`main` 上的合并提交不是 `feature` 的祖先），后续同步必须新建 PR。这条已写进 `docs/40`。

### 第二轮实测结果

| 检查 | 结果 |
| :--- | :--- |
| 运行态 vs 仓库 HEAD | **354 个文件，归一化后零差异**（`deploy/audit/check-repo-runtime-sync.py` 退出码 0） |
| **从 Gitea 全新克隆 `main` vs 运行中容器** | **353 个文件逐文件一致，0 差异** —— 仓库即应用现状 |
| Python 测试 | **255 passed**；`tests/test_iam.py` 7/7 全绿，新菜单的授权断言已覆盖 |
| 前端 E2E | **17 passed / 25.0s** |
| 离线包闸门 | **VERIFY_OK**（耗时 465s 级）：22 归档哈希全中、16 镜像可 load、6 卷抽解往返一致、MySQL 49 表 / ClickHouse 32 表 |
| 离线包 manifest | `created = 2026-11-21T11:22:38+08:00`，16 镜像 / 6 卷 / 22 归档，包体 4.41 GB；5 个业务镜像全部 `Re-saving` |
| Gitea | 28.1.0，`main` = `e51e2e4`，PR #3、#4 已合并 |
| 源码检出 | `main` = `e51e2e4`，工作区干净，与远端 0 差异 |
| 容器 | 13 个全在跑，11 个带健康检查的均 healthy；5 个接口抽查全 200 |

> 「从 Gitea 全新克隆 `main` vs 运行中容器」这一项是最强的判据：它绕过了本地工作区、绕过了 `origin/*` 的陈旧引用，直接拿评审实际会拿到的东西（一份干净克隆）与正在跑的应用逐文件比对。

---

## 1. 结论摘要

| 层 | 检查项 | 检查前 | 本轮处置 | 检查后 |
| :--- | :--- | :--- | :--- | :--- |
| Gitea 服务端 | 进程 / 数据库 / 仓库目录 | 进程活着，DB 完好，仓库目录完好 | 改 `app.ini` 的 `DOMAIN`/`ROOT_URL` 后重启 | 正常（28.1.0） |
| Gitea 可达性 | 对外访问地址 | **`.101` 已失效**，`ls-remote` 连接失败 | 全链改为 `.102`，凭据入 GCM | `ls-remote` 免交互通过（5 refs） |
| Git 仓库 | 本地 HEAD vs 远端 | 一致（`8eaff10`） | 提交 `e60ee2f` 并推送 | 一致（`e60ee2f`） |
| 源码检出 `D:\fintech-regime-source` | HEAD vs 远端 | **落后 6 个提交** | `fetch` + 硬重置 | 一致，工作区干净 |
| 运行态 | 镜像代码 vs 仓库/工作区 | **4 个后端服务全部落后** | 重建 5 个镜像 + 重建容器 | 容器 == 工作区 == HEAD |
| 数据层 | MySQL / ClickHouse 表与配置 | 正常 | 未改动 | 正常 |
| 引导脚本 | `bootstrap.sh` | **漏引 `20_daily_report.sql`** | 补回 + 写明两个种子为何不执行 | 实机幂等通过 |
| 离线包 | 镜像与仓库版本 | **3 个服务镜像是旧版，无内存封顶** | 重新导出全部阶段（271s） | 新包含内存封顶，闸门 **VERIFY_OK** |

---

## 2. P0 问题

### P0-1 离线包与运行态都带着 ClickHouse 内存超限隐患

**取证**：直接解包离线包里 11-01 构建的 data-svc 镜像 tar，逐层定位 `app/core/gyzq_model.py`：

```
含 _CH_SETTINGS 常量 : False
含 max_memory_usage  : False
含 max_threads       : False
```

同一时刻本机 `data-svc` 容器内该文件同样不含这三项；而 `HEAD` 与工作区的版本都含。

**成因**：查询级内存封顶（`SETTINGS max_memory_usage = 250000000, max_threads = 1`）是后来为修复 `gyzq/conclusions` 返回 500 而加的，只补进了 feature-svc 一路镜像。data-svc / alert-svc / compliance-svc 共享 `packages/core`，却仍跑着封顶之前的旧镜像。

**影响**：评审从离线包导入后运行 data-svc，ClickHouse 查询没有查询级内存封顶，服务端内存核算超限时接口返回 500 —— 正是本项目此前修过的那类故障，且这次会出现在交付物里而不是开发机上。

**处置**：已重建全部 4 个后端服务镜像并重建容器；离线包已重新导出（见第 5 节）。

### P0-2 Gitea 对外地址整体失效

**取证**：

```
本机以太网地址        : 192.168.0.102（原 .101）
占用 .101 的设备 MAC : e2-43-2d-6c-2e-31（另一台设备）
git ls-remote origin : fatal: unable to access ... port 3000 ... Could not connect
```

`app.ini` 的 `DOMAIN`/`ROOT_URL` 仍是 `.101`，仓库页面给出的 clone URL 指向另一台机器；主仓与源码检出的 `origin` 也都写死 `.101`。

**注意**：`/al/ShangQuant` 未认证访问返回 404，不是仓库损坏 —— 该仓库 `is_private=1`，Gitea 对匿名访问私有仓库一律回 404。带上凭据后一切正常，数据库 repository 表 2 行、user 表 3 行均完好。

**处置**：
- `app.ini` 的 `DOMAIN`/`ROOT_URL` 改为 `192.168.0.102`，重启 Gitea 后 `clone_url` / `html_url` 全部指向新地址；
- 主仓与源码检出的 `origin` 同步改为 `.102`；
- `BlackFishNot` 的访问令牌存入 Git Credential Manager 对应 host，`git ls-remote` 恢复免交互；
- 交付文档、学生说明、速查表、凭据文件中的硬编码地址一并更新。

**根因与防复发**：本机以太网走 DHCP，地址会漂移。每次漂移都会让已写死的地址失效，且 `.101` 已被别的设备占用、**不能再设回 `.101`**。为此重写了 `set-static-ip.ps1`：

- 默认锁定当前 DHCP 下发的地址（不再写死），也可用 `-StaticIp` 指定；
- **切换前做冲突检测** —— 实测对 `.101` 判定为 `CONFLICT via neighbor MAC E2-43-2D-6C-2E-31`，对 `.102` 判定为「本机在用」，对 `.250` 判定为 `NO CONFLICT`；
- 改完网卡后自动调用 `sync-gitea-address.ps1`，把 `app.ini`、文档、两个仓库的 `origin` 一起改掉并重启 Gitea、复验 `ls-remote`；
- 新增 `sync-gitea-address.ps1`：**不需要管理员权限**，可单独运行；它按 `bootstrap.sh` 标记文件自动定位仓库根（含中文目录名，无需在脚本里写中文字面量）。

---

## 3. P1 问题

### P1-1 `bootstrap.sh` 漏引 `20_daily_report.sql`，新环境日报链路整条不工作

**机制**：`ingestion_runner.tick_schedules()` 只读 MySQL 的 `ingestion_schedule` 表来决定投递哪些定时任务；`sch_daily_report` 这一行**只由** `20_daily_report.sql` 插入。漏掉它，21:00 的 `DAILY_REPORT` 任务永远不会被投递，日报不会生成。

**注意**：不是简单加一行就完事。目录里另有两个同样没被引用的文件，**刻意不能加**：

| 文件 | 为什么不能加 |
| :--- | :--- |
| `06b_ingestion_seed.sql` | 先 `DELETE FROM ingestion_schedule` 再插 12 行旧快照，会删掉线上正在用的 `sch_unstruct` / `sch_lite_board_*` / `sch_daily_report` |
| `06c_watermark_seed.sql` | 同样先 `DELETE FROM ingestion_watermark`，会把线上 26 条真实水位换成过期快照，水位回退导致增量重拉全量历史 |

`sch_market_bar` / `sch_crossasset` 虽只出现在 06b 里，但 `ingestion_runner._ensure_market_schedules()` 启动时会用 `ON DUPLICATE KEY UPDATE` 自愈，无需依赖种子。

**处置**：补回 `20_daily_report.sql`（置于 `19_macro_pipeline_enum.sql` 与 `21_source_chain.sql` 之间），并在脚本注释里写明上述两个文件为何不执行。

**实测**：在实机 MySQL 上执行该脚本，前后逐行比对 7 条排程与 `ingestion_job.pipeline` 枚举定义，**零差异**（幂等）；`bash -n` 语法检查通过。

### P1-2 运行中的镜像落后于工作区，4 个后端服务全部中招

**取证**（重建前，逐文件比对容器内代码 / HEAD / 工作区）：

| 容器 | 与 HEAD 不一致的文件数 | 典型形态 |
| :--- | :--- | :--- |
| feature-svc | 5 | `app.py` 是**第三版**，与 HEAD、工作区都不同 |
| data-svc | 7 | `gyzq_model.py` 同样是第三版 |
| alert-svc | 6 | 同上 |
| compliance-svc | 6 | 同上 |

其中 feature-svc 容器里的 `app.py` 比工作区**少 14 行** —— 缺的是 `attach_drives` 的降级兜底（模型驱动状态读不到时的占位返回）。

**处置**：重建 `data-svc` / `feature-svc` / `alert-svc` / `compliance-svc` / `web` 五个镜像并 `--force-recreate` 容器。重建后复扫，全部文件的容器版本 == 工作区 == HEAD。

`ingestion-worker` 不重建：它整仓挂载 `.:/workspace:rw`，代码实时生效。

### P1-3 源码检出落后远端 6 个提交

`D:\fintech-regime-source` 停在 `8be25e2`。注意它的 `origin/*` 引用是**陈旧的**——不 `fetch` 就比对会得到「0 差异」的假象，必须先 fetch 再看：

```
git fetch origin
git rev-list --left-right --count HEAD...origin/feature/lite-board-and-offline-bundle
# 0	6
```

**处置**：已 fetch 并硬重置到 `e60ee2f`，工作区干净，与远端 0 差异。

---

## 4. P2 问题

| 编号 | 问题 | 本轮状态 |
| :--- | :--- | :--- |
| P2-1 | `packages/core/trade_date.py` 只存在于镜像与工作区，HEAD 没有 —— 评审克隆后重建会缺这个文件 | 已随 `e60ee2f` 入库 |
| P2-2 | 离线包 overlay 与工作区有 19 个文件不一致（含未提交的新脚本） | 已随重新导出同步；overlay 的 `lowmem.xml` 与仓库版 SHA256 一致 |
| P2-3 | `16_iam.sql` 与 `16_news_body.sql` 编号重复 | **未处理**，见第 6 节 |

---

## 5. 离线包重新导出

针对 P0-1 与 P2-2，对 `D:\fintech-regime-offline` 执行了完整重发（`export.ps1 -Stage all`：volumes → images → finish），耗时 271 秒，包体 4.09 GB。

导出日志显示 5 个业务镜像因内容变更被重新保存，10 个未变更的基础镜像被正确跳过：

```
[07:50:01] VOLUMES_DONE
[07:50:04] Re-saving fintech-regime-data-svc:latest (image changed since the last publish)
[07:50:04] Re-saving fintech-regime-feature-svc:latest
[07:50:04] Re-saving fintech-regime-alert-svc:latest
[07:50:04] Re-saving fintech-regime-compliance-svc:latest
[07:50:04] Re-saving fintech-regime-web:latest
[07:50:14] IMAGES_DONE
[07:50:26] Bundle ready: D:\fintech-regime-offline  (4.09 GB)
```

新 manifest：`created = 2026-11-19T07:50:26+08:00`，16 镜像 / 6 卷 / 22 归档。

**P0-1 的闭环取证**：从新包里解出 data-svc 镜像的 `app/core/gyzq_model.py` 与旧包逐项对照 ——

| | 旧包（2026-11-01） | 新包（2026-11-19） |
| :--- | :--- | :--- |
| `_CH_SETTINGS` 常量 | 无 | **有** |
| `max_memory_usage` | 无 | **有** |
| `max_threads` | 无 | **有** |
| 具体值 | — | `SETTINGS max_memory_usage = 250000000, max_threads = 1` |

### 闸门校验结果

`verify-bundle.ps1` 全量通过，耗时 465 秒，结论 **VERIFY_OK**（exit 0）：

| 闸门 | 结果 |
| :--- | :--- |
| manifest `compose_project` / `engine_arch` | 通过（`fintech-regime` / `x86_64`） |
| 22 个归档的大小与 sha256 | 全部匹配 |
| FAT32 单文件 4GB 上限 | 通过 |
| `machine.env` 与仓库 `.env` 一致 | 通过 |
| overlay 完整性 | 6 个 Flink jar、1808 个 realdata 文件 |
| overlay 携带 MCP 网关配置与 quartDB 挂载点 | 通过 |
| overlay 锁定 ClickHouse 内存限制 | 通过（`max_server_memory_usage` 已设置） |
| 16 个镜像 `docker load` | 全部成功 |
| 6 个数据卷抽解往返 | 一致（ch-data 141320 项、mysql 250、kafka 480、minio 2984、flink-checkpoints 15、flink-savepoints 1） |
| Kafka `meta.properties` | 存在 |
| 临时 MySQL 起库 | regime 库 **49 张表** |
| 临时 ClickHouse 起库 | ods/dwd/dws/ads 四层 **32 张表** |

### 关于 overlay 的设计说明

overlay 只有 `configs/` `deploy/` `quartDB/` 三个目录，**不含** `packages/` `services/` `bootstrap.sh` `deploy/mysql/init/` —— 这是设计如此，不是遗漏：

- 源码由评审自行从 Gitea 克隆（或用离线包旁的 `fintech-regime-source/`），`import.ps1 -Repo <项目目录>` 会用 `robocopy overlay → Repo` 把 overlay **叠加**在仓库之上；
- overlay 只承载仓库里没有的东西：Flink jar、ETL 脚本与 raw 数据、MCP 网关配置（含上游令牌）、quartDB 挂载点，以及需要钉死的 `lowmem.xml`；
- 实测 overlay 的 `lowmem.xml` 与仓库版 SHA256 完全一致，锁定行为无副作用；
- `deploy/clickhouse/lowmem.d/users.xml` 由仓库提供（已随 `e60ee2f` 入库），容器内确认挂载为 `/etc/clickhouse-server/users.d/regime-users.xml`，ClickHouse 实际生效 `max_server_memory_usage = 1572864000`（1500MB）、`max_memory_usage = 1048576000`（1000MB）。


---

## 6. 留待人工决策

1. **静态 IP 需要管理员权限**。本轮所有地址已统一到 `192.168.0.102` 并实测通过，但 DHCP 还会再漂移。请**以管理员身份双击** `C:\ShTech\gitea\set-static-ip.cmd`（会自动申请提权），它会锁定当前地址并把全链同步好。**不要设回 `.101`** —— 该地址已被同网段另一台设备占用，脚本的冲突检测会直接拒绝。
2. **`mcp.json` 含学校上游令牌**，随 U 盘分发给全班是否合适，需团队定。（当前策略是随包分发，原样携带上游令牌。）
3. **`16_iam.sql` 与 `16_news_body.sql` 编号重复**，是否重编号（例如 16a / 16b）需团队定；改名要同步 `bootstrap.sh` 的引用顺序。
4. **`docs/competition/效能平台绑定教程.zip` 及同名目录未入库**：该包内含 11MB 的 `.mp4`，与仓库「`*.mp4` 不入库」策略冲突，故本轮排除，留作离线包 / U 盘交付。

### 本轮新增的运维脚本

**已入库到 `deploy/gitea/`**（仓库内副本可直接运行；`C:\ShTech\gitea\` 是安装位置的同一份副本）。路径全部锚定 `$PSScriptRoot`，两处通用。

| 脚本 | 作用 | 是否需要管理员 |
| :--- | :--- | :--- |
| `deploy/gitea/set-static-ip.cmd` | **双击入口**，自动申请提权后执行下面的 ps1 | 否（自身提权） |
| `deploy/gitea/set-static-ip.ps1` | 锁定静态 IP（含冲突检测）+ 改完自动调 `sync-gitea-address.ps1` | **是** |
| `deploy/gitea/sync-gitea-address.ps1` | 只做地址同步：`app.ini`、文档、两个仓库 `origin`，重启 Gitea，复验 `ls-remote` | 否 |
| `deploy/gitea/start-gitea.cmd` / `stop-gitea.cmd` | 启停 Gitea | 否 |
| `deploy/gitea/env.ps1` | 命令行环境变量（`GITEA_WORK_DIR`、配置路径） | 否 |
| `deploy/gitea/Gitea学生使用说明.md` / `常用命令速查.md` | 学生说明与运维速查 | — |
| `deploy/gitea/admin-credentials.example.txt` | 管理员凭据文件的**格式示例**（真实口令与令牌不入库） | — |
| `deploy/audit/check-repo-runtime-sync.py` | 运行态 vs 仓库 HEAD 的归一化逐文件比对，退出码 0 = 一致 | 否 |

`set-static-ip.ps1` 的冲突检测已单独验证：对 `.101` 判定 `CONFLICT via neighbor MAC E2-43-2D-6C-2E-31`（该地址已被同网段另一台设备占用），对 `.102` 判定「本机在用」，对 `.250` 判定 `NO CONFLICT`。

> 写 `sync-gitea-address.ps1` 时踩到一个坑：自动探测本机地址不能取「第一个非回环 IPv4」——WSL2 的 Hyper-V 虚拟网卡（`172.27.176.1`）会被选中，脚本会把 origin 写到虚拟网卡上。已改为**按默认路由所在接口**取地址，实测正确取到 `192.168.0.102`。

---

## 7. 复检记录

### 7.1 本轮实测结果

| 检查 | 命令 | 结果 |
| :--- | :--- | :--- |
| 远端 ref | `git ls-remote origin` | exit 0，5 refs |
| 主仓与远端 | `git rev-list --left-right --count HEAD...origin/...` | `0  0` |
| 源码检出 | 同上（先 fetch） | `0  0`，工作区干净 |
| Gitea 服务 | `GET /api/v1/version` | HTTP 200，`{"version":"28.1.0"}` |
| Gitea 仓库 API | `GET /api/v1/repos/al/ShangQuant` | `clone_url` = `http://192.168.0.102:3000/al/ShangQuant.git` |
| 容器健康 | `docker ps` | 13 个容器全在跑，11 个带健康检查的均 healthy |
| 镜像 vs 仓库 | `python deploy\audit\check-repo-runtime-sync.py` | 5 个服务共 **352 个文件，归一化后不一致 0 个** |
| Python 测试 | `.venv-test\Scripts\python.exe -m pytest tests/ -q`（`PYTHONPATH=packages\core`） | **255 passed**（较上轮 228 新增 27） |
| 前端 E2E | `npx playwright test`（`services/web`） | **17 passed / 25.5s**，1920×1080 九站答辩动线 + 补充页 + 研究五页，无失败请求、无 JS 异常 |
| 离线包闸门 | `deploy\offline\verify-bundle.ps1 -Bundle D:\fintech-regime-offline` | **VERIFY_OK**，耗时 465s |

> 测试环境提示：系统 Python（`C:\Python\Python310`）没有 `tzdata`，`zoneinfo.ZoneInfo('Asia/Shanghai')` 会直接抛 `ZoneInfoNotFoundError`；测试要用仓库自带的 `.venv-test` 虚拟环境，并设 `PYTHONPATH=packages\core`，否则 `from trade_date import ...` 会 `ModuleNotFoundError`。

### 7.2 下次怎么复检

```powershell
# 1. Gitea 可达 + 凭据
git -C C:\ShTech\量化 ls-remote origin
Invoke-WebRequest http://192.168.0.102:3000/api/v1/version -UseBasicParsing

# 2. 仓库三方一致（先 fetch，否则比对的是陈旧引用）
git -C C:\ShTech\量化 fetch origin
git -C C:\ShTech\量化 rev-list --left-right --count HEAD...origin/feature/lite-board-and-offline-bundle
git -C D:\fintech-regime-source fetch origin
git -C D:\fintech-regime-source rev-list --left-right --count HEAD...origin/feature/lite-board-and-offline-bundle

# 3. 运行镜像 vs 仓库（归一化后逐文件比对，退出码 0 = 一致）
python C:\ShTech\量化\deploy\audit\check-repo-runtime-sync.py

# 4. 离线包闸门
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\offline\verify-bundle.ps1 -Bundle D:\fintech-regime-offline
```

> 第 3 步的归一化是必须的：`.gitattributes` 是 `* text=auto eol=lf`，Windows 工作区里可能有 CRLF 文件，而容器是 `COPY` 进去的、保留宿主原始字节。直接比字节会把这类文件误判成不一致。脚本用 `git hash-object --path=<仓库相对路径> --stdin` 让 git 套用 clean 过滤器；**`--path` 不能省**，单独用 `--stdin` 时 git 不知道内容落到哪个文件，不会套用任何属性。

完整操作步骤与 git 命令见 `docs/40-按应用现状更新仓库的操作手册.md`。

### 7.3 经验沉淀

- **私有仓库 404 不等于仓库没了**：Gitea 对匿名访问私有仓库统一回 404。先查 `repository.is_private`，再查数据库，别急着重建。
- **`.git` 里的远端引用会骗人**：`origin/*` 是上次 fetch 的快照。不 fetch 就 `rev-list --count`，会得到「一致」的假象。
- **重建镜像要逐个服务**：`docker compose build` 多服务并行会触发 BuildKit gRPC 报错；顺序构建每个 1–2 秒（层缓存命中）。
- **离线包的镜像内容要与运行态逐字节对得上**：只看镜像的时间戳不够，要真的从 tar 里解出文件比对（`docker save` 的层是 gzip，需要按 `manifest.json` 的 `Layers` 顺序逐层试 `r:gz` / `r:` 打开）。
