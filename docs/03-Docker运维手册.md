# Docker 运维手册

上海科技大学第一届金融科技竞赛 · 金融市场状态识别与智能投研平台。
本机核验环境：Apple Silicon、Docker Desktop、引擎 29.8.2、Compose 5.5.1。最近一次实机核对：2026-10-08。

赛题红线是 docker compose 一键启动。仓库根目录的编排文件名是 docker-compose.yml。docker-compose.full.yml 只引用这一份，旧命令仍然可用。迁到 Windows 11 看 docs/12-Windows11使用指南.md，不要把本手册里的 Mac 路径直接拿过去。

本手册讲怎么把容器跑起来、出了问题怎么查、换机器怎么迁。进度见 docs/00-项目总览与TODO-v2.0.md。

## 0. 2026-10-08 红线核对

在仓库根目录执行 docker compose，不再提示找不到编排文件。docker compose config 能列出 13 个服务。当时正在运行 12 个容器：ClickHouse、MySQL、Redis、Kafka、MinIO、Flink JobManager、Flink TaskManager、四个业务服务和前端。其中 11 个健康检查通过。Flink TaskManager 本来就没有健康检查，状态是 Up。

采集进程 ingestion-worker 在编排里，当时没有容器，本地也没有它的镜像。下一次真正执行 docker compose up -d 会构建它。构建基础镜像 docker:27-cli 本机还没有，第一次构建需要联网，不要加 --pull 参数去试。

Docker 虚拟机内存当时约 4.1GB。编排注释里的 7GB 是建议值，不是这次容器已经起不来的原因。12 个容器在这个内存下是健康的。限额加总约 6.75GB，高于虚拟机可用内存，多个重容器同时冲高时仍可能被系统杀掉。

这次没有执行真正的 up。编排新增了建表脚本挂载，下一次 up 会重建 ClickHouse 和 MySQL 容器。数据卷保留。已有数据的卷不会重跑初始化脚本。

一键启动分两种：

| 场景 | 命令 |
| :--- | :--- |
| 空机器第一次 | bash bootstrap.sh |
| 已经有镜像和数据卷 | docker compose up -d |

bootstrap.sh 无参数会做 init、pull、up、schema、verify。它负责生成 .env、建审计账号，并在已有数据卷上补建表。只执行 docker compose up -d 时，空数据卷会在数据库第一次初始化时执行挂载的建表脚本；审计低权账号仍要靠 bootstrap.sh schema。Flink 作业不会随容器自动恢复。

---

## 1. 快速开始

### 1.1 一键启动：`bash bootstrap.sh`

不带参数时等价于 `bash bootstrap.sh all`，即 `init → pull → up → schema → verify`。
逐步拆解（源码对应 `bootstrap.sh` 的同名函数）：

| 步骤 | 函数 | 实际做了什么 | 幂等性 |
|:--|:--|:--|:--|
| 1 | `init` | 检测 `docker` 可执行文件与守护进程；不存在 `.env` 则生成 7 个随机密钥（MySQL root/业务/审计三组密码、ClickHouse 密码、MinIO 密码、JWT 密钥、Kafka `CLUSTER_ID`），`chmod 600`；往 `.gitignore`/`.dockerignore` 追加 `.env` 排除规则；校验 7 个必需变量齐全；全仓库扫描硬编码密钥并打印结果 | `.env` 已存在则跳过生成 |
| 2 | `pull` | 从 `docker.m.daocloud.io/library` 逐个 `docker pull`，每个最多 4 次重试（间隔 15/30/45s），单个 `docker pull` 用脚本自带的纯 bash `with_timeout 300` 掐表；成功后 `docker tag` 回打官方名；最后打印镜像占用与 `docker system df` | 本地已有镜像直接跳过 |
| 3 | `up` | 执行 docker compose up -d，编排共 13 个服务。随后轮询健康状态，最多 180 秒，健康数达到 8 即视为就绪。采集进程镜像不在本地时，这一步会开始构建 | 已是 Running 的容器不重建。改过数据库挂载后，下一次会重建 ClickHouse 和 MySQL，数据卷保留 |
| 4 | `schema` | ① `clickhouse-client --multiquery < deploy/clickhouse/init/01_tables.sql` 建 4 个分层库 + 5 张表，再单独跑一次 `system.tables` 查询列出表名；② `mysql --default-character-set=utf8mb4 < deploy/mysql/init/01_schema.sql` 建 4 张元数据表 + 灌 7 行数据分级声明；③ `CREATE USER audit_writer` 并只授 `INSERT, SELECT`；④ **反向验证**：用 `audit_writer` 执行 `DELETE FROM audit_log LIMIT 1`，被拒才算通过 | 全部 `CREATE ... IF NOT EXISTS` / `ON DUPLICATE KEY UPDATE` |
| 5 | `verify` | 见 §1.3，输出通过/失败计数与内存核对 | 只读 |

关键点说明：

- **`schema` 在 `up` 之后**。`bootstrap.sh` 的 `all` 分支是 `init && pull && up && schema && verify`，
  所以必须等容器健康检查通过后才能建表。
- **MySQL 建表靠 `bootstrap.sh`，不靠镜像的 initdb**。`docker-compose.full.yml` 没有把
  `deploy/mysql/init` 挂进 `/docker-entrypoint-initdb.d/`，所以数据卷为空时**并不会**自动建表，
  必须显式跑 `bash bootstrap.sh schema`（或 `docker exec -i` 手动执行）。详见 §7 故障 #5。
- **镜像拉取在部分仓库会失败**。`pull` 硬编码 `MIRROR=docker.m.daocloud.io/library` 并拼到**所有**镜像名前面，
  但 `clickhouse/clickhouse-server`、`apache/kafka`、`minio/minio` 并不在 Docker Hub 的 `library/` 命名空间下，
  该前缀对它们无效（实测 `docker manifest inspect`：`library/clickhouse/...` FAIL，去掉 `library/` 后 OK）。
  `minio/minio` 在 daocloud 上两条路径都 FAIL，所以本项目改用 `deploy/minio/Dockerfile` 本地构建。
  全新机器部署必须按 §6.1 的补拉步骤处理。

### 1.2 分步执行

```bash
cd /Users/al/Desktop/量化

bash bootstrap.sh init      # ① 生成 .env（随机密钥，权限 600）
bash bootstrap.sh pull      # ② 拉镜像（限流自动重试）
bash bootstrap.sh up        # ③ 起 12 个容器，等 healthy ≥ 8
bash bootstrap.sh schema    # ④ 建表 + 施加审计最小权限
bash bootstrap.sh verify    # ⑤ 全量验证
```

停止与彻底重置：

```bash
bash bootstrap.sh down      # docker compose down，数据卷保留
bash bootstrap.sh down && docker compose -f docker-compose.full.yml down -v   # 连数据卷一起删（不可恢复，慎用）
```

### 1.3 `bash bootstrap.sh verify` 检查什么

`verify` 分 6 段，共 **12 个 pass/fail 判定项** + 5 项端口探测 + 4 段数据核对：

**① 健康检查（12 项，计入 pass/fail）**

| 项 | 判定命令要点 |
|:--|:--|
| ClickHouse query | `clickhouse-client --query 'SELECT 1'` |
| MySQL ping | `mysqladmin ping -h localhost -uroot -p$MYSQL_ROOT_PASSWORD` |
| Redis ping | `redis-cli ping` |
| Kafka broker | `kafka-broker-api-versions.sh --bootstrap-server localhost:9092` |
| MinIO health | `sh -c 'ls -d /data/*/'`（**依赖已有桶**，见 §7 故障 #4） |
| Flink jobmgr | `http://localhost:8081/overview`（wget 优先，回落 curl） |
| data-svc / feature-svc / alert-svc / compliance-svc health | 各自容器内 `urllib.request.urlopen('/health')` 期望 200 |
| data-svc ready | `/ready`，内部会真连一次 ClickHouse 并回报版本 |
| web index | 容器内 `wget -qO- http://127.0.0.1:5173` |

**② 宿主机端口转发**：用纯 bash `with_timeout 3 bash -c 'exec 3<>/dev/tcp/127.0.0.1/$hp'`
依次探测 `8123 3306 6379 9092 8081`。这 5 个端口宿主机全不通时只 `warn` 不 `fail`——
因为容器内互通已由 ① 证明，宿主机不通是 Docker Desktop 转发层的问题。

**③ ClickHouse 表核对**：`system.tables WHERE database IN ('ods','dwd','dws','ads')`，
为空则报「schema 步骤可能未执行」。

**④ MySQL 表核对**：`information_schema.tables WHERE table_schema='regime'`。

**⑤ 流式链路核对**：Kafka 主题列表 → 缺失则提示跑 `deploy/seed/seed_infra.sh`；
MinIO 桶列表 → 缺失同样提示；Flink 作业 `regime-market-bar-ingest` 是否 RUNNING →
**未运行时只 warn**（容器重建后作业不会自动重提）；流式落库行数与死信条数 → 按 `reject_rule` 聚合展示。

**⑥ 内存核对**：用 `vm_stat`（**不是 `top -l 1` 的 PhysMem**）算宿主机实占，
再打印 `memory_pressure` 的系统空闲百分比、`docker stats` 各容器占用，
并动态从 `docker inspect` 求限额之和与 `docker info` 的 VM 可用内存；
限额之和 > VM 可用时给出超出量与降级建议。

> 退出码 = fail 项数。`bash bootstrap.sh verify; echo $?` 打印 0 表示 12 项全过。

---

## 2. 容器构成总表

项目名 `fintech-regime`（compose 顶部 `name:`），网络 `fintech-regime_regime-net`（bridge）。
所有服务共享 `restart: unless-stopped` 与该网络。

| 服务名 | compose 服务名 | 容器名 | 镜像 | 作用 | 内存限额 | 宿主机端口 | 健康检查 | 数据卷 |
|:--|:--|:--|:--|:--|--:|:--|:--|:--|
| 时序数据 | `clickhouse` | `ch-regime` | `clickhouse/clickhouse-server:24.3` | 行情 / 特征宽表 / 质量时序 / 状态判定，4 个分层库 5 张表 | **1280m** | 8123(HTTP), 9000(native) | 有（wget `/ping`） | `ch-data` + 只读挂 `lowmem.xml` |
| 元数据 | `mysql` | `mysql-regime` | `mysql:8.0` | 字段血缘 / 特征注册表 / 审计日志 / 数据集契约 | **640m** | 3306 | 有（`mysqladmin ping`） | `mysql-data` |
| 对象存储 | `minio` | `minio-regime` | `minio/minio:latest`（本项目**本地构建**，见 §6.1） | 研报 PDF / 判定报告 / 原始落盘 | **384m** | 9001(Console), 9002→9000(S3) | 有（curl `/minio/health/live`） | `minio-data-v2` |
| 消息总线 | `kafka` | `kafka-regime` | `apache/kafka:3.7.0` | KRaft 单节点 broker+controller，4 个业务主题 | **768m** | 9092 | 有（broker-api-versions） | `kafka-data`（⚠ 见 §4.3 注） |
| 缓存 | `redis` | `redis-regime` | `redis:7.2-alpine` | 热特征缓存。键带特征版本，TTL 60 秒。另承担接口限流计数 | **96m** | 6379 | 有（`redis-cli ping`） | 无（`appendonly no`） |
| 流作业调度 | `flink-jobmanager` | `flink-jm` | `flink:1.18-scala_2.12-java17` | 作业协调 / REST / checkpoint 协调 / 作业提交入口 | **768m** | 8081 | 有（curl `/overview`） | 6 个 jar 只读挂载 + `jobs/target` |
| 流作业执行 | `flink-taskmanager` | `flink-tm` | `flink:1.18-scala_2.12-java17` | 2 个 slot，RocksDB 状态，Kafka→CH 写入 | **1280m** | 无（仅内部 8081/6123） | **无** | `flink-checkpoints`、`flink-savepoints` |
| 数据服务 | `data-svc` | `data-svc` | 自建 `fintech-regime-data-svc`（python:3.11-slim） | 行情/特征/血缘/质量查询 | **192m** | 8001 | 有（`/health`） | 无 |
| 特征服务 | `feature-svc` | `feature-svc` | 自建 `fintech-regime-feature-svc` | 特征查询 / Regime 判定 / 时点正确性检查 | **320m** | 8002 | 有（`/health`） | 无 |
| 预警服务 | `alert-svc` | `alert-svc` | 自建 `fintech-regime-alert-svc` | 规则引擎 + WebSocket 推送 | **192m** | 8003 | 有（`/health`） | 无 |
| 合规服务 | `compliance-svc` | `compliance-svc` | 自建 `fintech-regime-compliance-svc` | 数据分级 / 披露闸门 / 审计留痕 | **160m** | 8004 | 有（`/health`） | 无 |
| 前端 | `web` | `web-regime` | 自建 `fintech-regime-web`（node:20-alpine，vite dev） | React 界面 + 反向代理 | **320m** | 5173 | 有（**来自镜像 Dockerfile**，compose 未定义） | 无 |
| 采集进程 | ingestion-worker | ingestion-worker | 自建，基础镜像 docker:27-cli | 每 60 秒消费任务一队列。页面手工入队后由它执行 | 512m | 无 | 无 | 仓库目录与 docker.sock |

内存限额合计约 6.75GB。2026-10-08 虚拟机可用内存约 4.1GB，当时 12 个容器健康，采集进程尚未创建。

> `web` 的健康检查来自 `services/web/Dockerfile` 的 `HEALTHCHECK` 指令，不是 compose。
> 所以 `docker compose config` 里看不到它，但 `docker ps` 会显示 `web-regime (healthy)`。
> `flink-taskmanager` 则**确实没有**任何健康检查（compose 与镜像都没有），状态里不会出现 `(healthy)`。

---

## 3. 每个容器的详细说明

### 3.1 `clickhouse` → `ch-regime`

**做什么**：全平台的时序存储。按技术方案 §2.5 的职责划分，它只承载 4 个分层库：

- `ods.market_bar` — 多资产日频行情，`ReplacingMergeTree(ingested_at)` + 按月分区 + `ORDER BY (symbol, trade_date)`，
  带 `available_at`（真实可得时刻）、`data_class`、`quality_flags` 位图
- `ods.market_bar_reject` — 流式死信表，`MergeTree`，Flink 作业写脏数据
- `dws.daily_features` — 日频特征宽表，含 `available_at` 与 4 个宏观陈旧度字段
- `ods.data_quality_metric` — 质量探针检查时序
- `ads.regime_verdict` — 状态判定与证据链（`model_version` / `data_asof`）

**为什么需要它**：赛题硬性要求「时序分区存储、分区键/排序键/TTL」。选 ClickHouse 而不是
MySQL 存行情，是因为列存 + `minmax` 跳数索引让「取某日全市场横截面」这种状态识别核心查询
能自动分区裁剪 + 稀疏主索引命中。

**关键配置**

- `mem_limit: 1280m` / `mem_reservation: 896m` / `cpus: 1.5`
- 只挂载**单个文件** `./deploy/clickhouse/lowmem.d/lowmem.xml` → `/etc/clickhouse-server/config.d/lowmem.xml:ro`。
  绝不能挂整个 `config.d/` 目录，否则会盖掉镜像自带的 `docker_related_config.xml`（含 `<listen_host>`），
  结果是 ClickHouse 只监听 `127.0.0.1`，同网络其他容器全部连不上。
- `ulimits.nofile: 262144`
- 凭据全部来自 `.env`：`CLICKHOUSE_DB=regime`、`CH_USER`、`CH_PASSWORD`（compose 里用
  `${CH_PASSWORD:?...}` 强制要求，缺失直接报错退出，不允许硬编码兜底）

**`lowmem.xml` 做了什么**（`deploy/clickhouse/lowmem.d/lowmem.xml`）

| 项 | 值 | 作用 |
|:--|:--|:--|
| `max_server_memory_usage` | **1000000000（1000MB）** | 进程硬顶；超则拒查询（报错常写作 maximum ≈ 953MiB）。须低于容器 `mem_limit` 1280m，留 ≥200MB |
| `mark_cache_size` / `uncompressed_cache_size` / `query_cache_size` | 128M / 96M / 64M | 三个缓存水位合计 288MB |
| `background_pool_size` / `background_schedule_pool_size` / `background_message_broker_schedule_pool_size` | 4 / 4 / 2 | 后台线程是小数据量场景的内存大户 |
| `merge_tree.number_of_free_entries_in_pool_to_execute_mutation` 等 | 4 / 2 / 4 | **必须与 `background_pool_size=4` 同步下调**，否则启动直接报 Code: 36 |
| `max_connections` | 64 | |
| `use_mmap_cache` | 0 | 禁 mmap 避免映射开销 |
| `users.profiles.default.max_threads` / `max_concurrent_queries` | 2 / 16 | **必须放在 `<users><profiles><default>` 下**，放顶层会报 Code: 137 启动失败 |
| `logger` | level=warning, 100M × 2 | 防日志撑爆容器 |

出现 **Code 241 Memory limit (total) exceeded** 时：先查是否对大表做了 `ods.market_bar FINAL`，不要先加内存。限额分层、按月 `argMax` 刷新、无入库跳过重刷等处理规则见 **docs/28-Windows编码与时钟校准确证.md §5**。

**健康检查**：`wget --spider -q http://127.0.0.1:8123/ping`，interval 10s / timeout 5s / retries 12
（最多容忍 120s 启动窗口）。

**依赖谁**：无 `depends_on`（最底层）。被 `feature-svc` 以 `service_healthy` 条件依赖。

**数据存在哪**：命名卷 `ch-data` → `/var/lib/clickhouse`（实测 47.9MB）。

**典型故障与排查**

```bash
# ① 其他容器连不上（本机 curl 正常，容器间不通）→ config.d 被整目录挂载，<listen_host> 丢失
docker exec ch-regime grep -ri listen /etc/clickhouse-server/config.d/
# → 改回单文件挂载 ./deploy/clickhouse/lowmem.d/lowmem.xml:/etc/clickhouse-server/config.d/lowmem.xml:ro

# ② 查询报 MEMORY_LIMIT_EXCEEDED（本机 system.errors 已记 41686 次）
docker exec ch-regime clickhouse-client --user regime --password "$CH_PASSWORD" \
  -q "SELECT name, code, value, last_error_message FROM system.errors WHERE value > 0 ORDER BY value DESC LIMIT 5"
docker exec ch-regime clickhouse-client --user regime --password "$CH_PASSWORD" \
  -q "SELECT metric, formatReadableSize(value) FROM system.asynchronous_metrics
      WHERE metric IN ('CGroupMemoryTotal','CGroupMemoryUsed','OSMemoryAvailable')"
# → 抬 max_server_memory_usage 或收窄查询范围

# ③ 中文乱码 / 注释变问号
docker exec ch-regime clickhouse-client --user regime --password "$CH_PASSWORD" \
  -q "SHOW CREATE TABLE dws.daily_features" | head -5
# → 建表脚本本身是 UTF-8，重跑加 --multiquery；查询固定用 clickhouse-client（默认 UTF-8）

# ④ 去重后少了几条（ReplacingMergeTree 去重在后台合并时发生，不是写入时）
docker exec ch-regime clickhouse-client --user regime --password "$CH_PASSWORD" \
  -q "SELECT count() FROM ods.market_bar FINAL"
```

### 3.2 `mysql` → `mysql-regime`

**做什么**：元数据与业务数据层，4 张表：

- `field_lineage` — 字段级血缘，唯一键 `uk_edge` 保证重采集幂等
- `feature_registry` — 特征注册表与语义化版本，含 `staleness_sensitive`（宏观类为 1）
- `audit_log` — 合规审计日志（追加写，`actor`/`role`/`action`/`data_classes`/`trace_id`）
- `dataset_contract` — 数据集契约 + 7 行初始数据分级声明

**为什么需要它**：赛题任务一原文要求「MySQL 存储元数据 + 特征版本管理」；
合规层要求「审计不可篡改」，而这必须有持久化存储 + 账号最小权限才能成立。

**关键配置**

- `command:` 显式压内存：`--innodb-buffer-pool-size=192M --performance-schema=OFF
  --max-connections=100 --table-open-cache=400`（三张表行数量级仅数百~数千，192MB 足够）
- `mem_limit: 640m`（从 512m 上调以承接血缘/注册表/审计三表）/ `mem_reservation: 448m` / `cpus: 1.0`
- 审计低权账号 `MYSQL_AUDIT_USER`（默认 `audit_writer`）由 compose 传给镜像，
  但**授权动作在 `bootstrap.sh schema` 里做**（只授 `INSERT, SELECT`）

**健康检查**：`mysqladmin ping -h localhost -uroot -p$MYSQL_ROOT_PASSWORD`，interval 10s / retries 12。
**依赖谁**：无 `depends_on`。被 `compliance-svc` 在**运行期**强依赖（审计 fail-closed），
但 compose 里**没有**声明这条依赖——见 §4.2。
**数据存在哪**：命名卷 `mysql-data` → `/var/lib/mysql`（实测 201.5MB，含 InnoDB 系统表空间）。

**典型故障与排查**

```bash
# ① 中文枚举变「å†å¸ƒ」——客户端默认字符集是 latin1。所有访问 MySQL 的命令都必须显式加 utf8mb4
docker exec mysql-regime mysql -uroot -p"$MYSQL_ROOT_PASSWORD" --default-character-set=utf8mb4 -N -B \
  -e "SELECT feature_name, display_name, category FROM regime.feature_registry LIMIT 3"

# ② 表不存在
docker exec mysql-regime ls -la /docker-entrypoint-initdb.d/     # 空的 → compose 没挂 init，必须 bash bootstrap.sh schema

# ③ "'cryptography' package is required for caching_sha2_password"（改密码/REVOKE 才暴露）
docker exec compliance-svc pip show cryptography

# ④ 审计账号竟然能删数据（必须报权限拒绝）
docker exec mysql-regime mysql -uaudit_writer -p"$MYSQL_AUDIT_PASSWORD" --default-character-set=utf8mb4 \
  regime -e "DELETE FROM audit_log LIMIT 1;"
```

### 3.3 `minio` → `minio-regime`

**做什么**：S3 兼容对象存储，2 个桶（`regime-artifacts` 判定报告/证据链快照、`regime-raw` 原始落盘）。

**关键配置**

- `command: server /data --console-address ":9001"`，端口映射 `9001:9001`（Console）、
  `9002:9000`（S3 API）。S3 API 挪到 9002 是因为 9000 已被 ClickHouse native 占用。
- 卷名带 `-v2` 后缀：早期失败留下的 `minio-data` 属主是 root，而镜像以非 root 运行，
  会报 `file access denied`；Docker 不会重新初始化已存在卷，故换名重建。
- `mem_limit: 384m`（注释写明实测稳态 185MB，192m 会打到 96% 随时 OOM）；`cpus: 0.5`
- 凭据 `MINIO_USER` / `MINIO_PASSWORD` 全部来自 `.env`，compose 用 `:?` 强制

**健康检查**：`curl -fsS http://127.0.0.1:9000/minio/health/live`，interval 15s / start_period 20s。
**用 HTTP 端点而不用 `mc`**：本项目镜像是自建的精简版，里面没有 `mc` 客户端
（`bootstrap.sh verify` 的注释记录了早期用 `mc ls` 误把报错里的 `$PATH` 当桶名的教训）。
**依赖谁**：无。**数据存在哪**：`minio-data-v2` → `/data`（实测 232KB）。

**典型故障与排查**

```bash
docker exec minio-regime curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9000/minio/health/live
docker exec minio-regime sh -lc 'ls -d /data/*/ 2>/dev/null'      # 没有桶就是空输出
docker logs --tail 40 minio-regime
# file access denied → 旧卷属主是 root，换成 minio-data-v2 重建
```

### 3.4 `kafka` → `kafka-regime`

**做什么**：KRaft 单节点模式，`KAFKA_PROCESS_ROLES: broker,controller`，
省掉 ZooKeeper 容器与约 400MB 内存。4 个业务主题（由 `deploy/seed/seed_infra.sh` 创建，幂等）：
`market.bar.raw`(3 分区) / `feature.daily`(3) / `regime.verdict`(1) / `alert.events`(1)。

**关键配置**

- `KAFKA_LISTENERS: PLAINTEXT://:9092,CONTROLLER://:9093`
- `KAFKA_ADVERTISED_LISTENERS: PLAINTEXT://kafka:9092` ← **只对容器网络内的客户端有效**，
  宿主机或外部主机用 9092 连上后拿到的元数据仍指向 `kafka:9092`，无法解析。换云主机时必须改（§6.3）
- `KAFKA_HEAP_OPTS: "-Xms256M -Xmx384M"` ← **不限制 JVM heap 的话 Kafka 默认会吃掉容器 1/4 以上内存**
- 单节点配套：`OFFSETS_TOPIC_REPLICATION_FACTOR=1`、`TRANSACTION_STATE_LOG_REPLICATION_FACTOR=1`、
  `TRANSACTION_STATE_LOG_MIN_ISR=1`、`GROUP_INITIAL_REBALANCE_DELAY_MS=0`；`CLUSTER_ID` 取自 `.env`
- `mem_limit: 768m` / `cpus: 1.5`

**健康检查**：`kafka-broker-api-versions.sh --bootstrap-server localhost:9092`，interval 15s /
timeout 10s / retries 12 / start_period 30s。**依赖谁**：无。

**数据存在哪**：`kafka-data` → `/var/lib/kafka/data`，由 `KAFKA_LOG_DIRS: /var/lib/kafka/data` 指定。

> **2026-10-06 已修复。** 此前 compose 只挂了卷却没设 `KAFKA_LOG_DIRS`，镜像默认写 `/tmp/kafka-logs`，
> 卷形同虚设（实测挂载点 4.0K、真实数据 3.5M 在 `/tmp`），容器一重建消费组位点与消息全丢。
> 加上 `KAFKA_LOG_DIRS` 后已实测：强制重建容器，4 个主题 + `__consumer_offsets` + 12 条消息全部存活。

**典型故障与排查**

```bash
docker exec kafka-regime /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --list
docker exec kafka-regime /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 \
  --describe --group regime-flink-ingest
docker exec kafka-regime sh -c 'du -sh /tmp/kafka-logs /var/lib/kafka/data'   # 数据在前者
```

### 3.5 `redis` → `redis-regime`

**做什么**：热数据缓存。`command` 显式写死 `--maxmemory 48mb --maxmemory-policy allkeys-lru
--appendonly no --save ""`，防止缓存把 VM 吃满、也避免无意义的 RDB 落盘。

**关键配置**：`mem_limit: 96m` / `cpus: 0.5`（12 个服务里最小的限额，因为它只能用 48MB）。
**健康检查**：`redis-cli ping`，interval 10s / timeout 3s / retries 6。**依赖谁**：无。
**数据存在哪**：**无数据卷**，且 `appendonly no` + `save ""` → 重启即清空，这是有意的。

**⚠ 与代码现状的差异**：`REDIS_URL` 已注入到 4 个 Python 服务（`&svc_env`），
但全仓库检索**没有任何 `import redis`**，缓存层尚未接线。所以 `redis-regime` 停掉不影响现有功能，
但 `feature-svc` 的 `depends_on` 声明了 `redis: service_healthy`，**redis 停掉会导致 feature-svc 无法启动**（§4.2）。

### 3.6 `flink-jobmanager` → `flink-jm`

**做什么**：作业协调、REST API（8081）、checkpoint 协调，以及**作业提交入口**
（`run_job.sh` 实际执行的是 `docker exec flink-jm flink run -d ...`）。

**关键配置**（`FLINK_PROPERTIES`）

```
jobmanager.rpc.address: flink-jobmanager
state.backend.type: rocksdb
state.checkpoints.dir: file:///tmp/checkpoints
state.savepoints.dir: file:///tmp/savepoints
execution.checkpointing.interval: 60s
taskmanager.numberOfTaskSlots: 2
```

- **checkpoint / savepoint 持久卷**：`flink-checkpoints:/tmp/checkpoints`、`flink-savepoints:/tmp/savepoints`。
  > **2026-10-06 已修复**：此前 JM 只声明了 `state.checkpoints.dir` / `state.savepoints.dir`
  > 却没挂卷（只有 TM 挂了），JM 重建即丢。
  > **注意属主**：Docker 新建命名卷属主是 `root`，而 flink 进程以 `uid 9999(flink)` 运行，
  > 挂卷后会报 `Failed to create directory for shared state` → 作业直接起不来。
  > `bootstrap.sh up` 会先调 `fix_flink_volumes()` 校正属主，**全新机器首次 up 也会自动校正**。
- `CLICKHOUSE_*` / `KAFKA_BOOTSTRAP` 凭据注入容器环境变量，作业在 Flink 进程内读取，**不硬编码进 JobGraph**
- 6 个 Kafka 连接器 jar **逐文件**只读挂到 `/opt/flink/lib/`：
  `flink-connector-kafka-3.1.0-1.18.jar`、`flink-connector-base-1.18.1.jar`、`kafka-clients-3.4.0.jar`、
  `zstd-jni-1.5.5-2.jar`、`lz4-java-1.8.0.jar`、`snappy-java-1.1.10.5.jar`。
  **必须逐文件**：整目录挂载会把镜像自带的 `flink-dist-1.18.1.jar` 一起盖掉，容器直接起不来。
- `./deploy/flink/jobs/target` → `/opt/flink/jobs:ro`，`run_job.sh` 从这里取
  `/opt/flink/jobs/market-bar-job.jar`；`mem_limit: 768m` / `cpus: 1.0`

**健康检查**：`curl -sf http://127.0.0.1:8081/overview`，interval 15s / start_period 20s。
**依赖谁**：无（`flink-taskmanager` 反过来以 `service_healthy` 依赖它）。
**数据存在哪**：无持久卷（作业 jar 是宿主机 bind mount，源码即数据）。

**典型故障与排查**

```bash
bash deploy/flink/run_job.sh status
curl -sf http://127.0.0.1:8081/overview        # slots-total / taskmanagers / jobs-running
curl -sf http://127.0.0.1:8081/jobs/overview | python3 -m json.tool
docker logs --tail 100 flink-jm
# 容器起不来 + 报 ClassNotFound → jar 目录挂载把 flink-dist 盖掉了
docker exec flink-jm ls -la /opt/flink/lib/flink-dist-1.18.1.jar
```

### 3.7 `flink-taskmanager` → `flink-tm`

**做什么**：真正的算力执行单元，2 个 slot，跑 `regime-market-bar-ingest`
（Kafka `market.bar.raw` → 解析校验 → 批量写 `ods.market_bar` / `ods.market_bar_reject`）。

**关键配置**

- `taskmanager.memory.process.size: 1024m`（JVM 侧），容器 `mem_limit: 1280m`（cgroup 侧）留 256MB 余量
- 同样 6 个连接器 jar 逐文件挂载
- `CLICKHOUSE_*` / `KAFKA_BOOTSTRAP` 同样注入
- `mem_limit: 1280m` / `cpus: 2.0`

**健康检查**：**没有**。所以 `docker ps` 里 `flink-tm` 状态不带 `(healthy)`，
`bootstrap.sh up` 的「healthy ≥ 8」门槛就是按「12 个服务里 11 个有健康检查」设计的。
**依赖谁**：`flink-jobmanager: { condition: service_healthy }`。
**数据存在哪**：`flink-checkpoints` → `/tmp/checkpoints`、`flink-savepoints` → `/tmp/savepoints`
（实测均为 4.0KB，因为当前作业状态很小、尚未产生 checkpoint 文件）。

**典型故障与排查**

```bash
bash deploy/flink/run_job.sh status
docker exec flink-tm sh -c 'du -sh /tmp/checkpoints; ls /tmp/checkpoints | head'
docker logs --tail 200 flink-tm | grep -iE "restart|checkpoint fail|OutOfMemory|Killed"
# 作业反复 RESTARTING：先看 slot 够不够
curl -sf http://127.0.0.1:8081/overview    # slots-available 应 ≥ 作业并行度
```

### 3.8 `data-svc` → `data-svc`

**做什么**：数据查询服务（FastAPI + uvicorn，8001）。端点 `/health`、`/ready`、
`/api/v1/bars`、`/api/v1/features`、`/api/v1/lineage/{dataset}/{field}`、`/api/v1/quality`。
**为什么需要它**：把 ClickHouse 的表结构隔离在服务层，前端不直连数据库；
`/api/v1/quality` 还承担质量探针的读出口。

**关键配置**：`mem_limit: 192m` / `cpus: 0.5`；Dockerfile 里 `USER appuser`（uid 10001）非 root 运行；
`COPY packages/core /app/core` 把共享领域层（`ch_client` / `cors` / `audit` / `disclosure` /
`point_in_time` / `udm`）打进镜像。`JWT_SECRET` / `MYSQL_AUDIT_*` / `MYSQL_URL` 虽注入了，
但**该服务当前代码只连 ClickHouse**。

**健康检查**：`/health`（compose 与 Dockerfile 各一份），interval 15s / timeout 5s / retries 8。
`/health` **只报进程存活**，数据库连通性交给 `/ready`——否则慢查询超时会把容器判死
（典型的「健康检查反噬服务」）。

**依赖谁**：compose **无** `depends_on`。运行期强依赖 ClickHouse，靠 `packages/core/ch_client.py`
的**惰性连接 + 退避重试 + 有界池**吸收启动竞态。**数据存在哪**：无（无状态）。

**典型故障与排查**

```bash
curl -s http://127.0.0.1:8001/health
curl -s http://127.0.0.1:8001/ready     # {"status":"ready","clickhouse":"24.3.18.7"}
docker logs --tail 50 data-svc          # 崩溃循环 → 看是否退化成模块层建连
```

### 3.9 `feature-svc` → `feature-svc`

**做什么**：特征与模型服务（8002）。端点 `/api/v1/features`、
`/api/v1/point-in-time/{trade_date}`、`/api/v1/point-in-time/leakage-check`、
`/api/v1/regime/{trade_date}`、`/api/v1/regime/history`。
**为什么需要它**：赛题头号创新点「时点正确性」的服务层出口，
`leakage-check` 是前视偏差的自检接口。

**关键配置**：`mem_limit: 320m` / `cpus: 0.75`——**4 个 Python 服务里最大的**，
因为 as-of join 走 `pandas.merge_asof`，`numpy` + `pandas` 常驻约 60–80MB，256m 实测余量不足；
`requirements.txt` 比 data-svc 多了 `numpy==2.2.1`、`pandas==2.2.3`、`cryptography==44.0.0`。

**健康检查**：`/health`，interval 15s / retries 8。

**依赖谁**：**compose 里唯一有两条 `service_healthy` 依赖的服务**——
`clickhouse` 与 `redis`。其中 redis 这条是纯编排层面的（代码未用 redis），
但它会实打实地决定启动顺序（§4.2）。**数据存在哪**：无。

**典型故障与排查**

```bash
curl -s http://127.0.0.1:8002/ready
docker inspect ch-regime redis-regime --format '{{.Name}} {{.State.Health.Status}}'   # 卡 Created 时看这两个
docker compose -f docker-compose.full.yml logs --tail=30 feature-svc
```

### 3.10 `alert-svc` → `alert-svc`

**做什么**：预警规则引擎 + WebSocket 实时推送（8003）。端点 `/api/v1/rules`、
`/api/v1/rules/reload`、`POST /api/v1/evaluate`、`WS /ws/alerts`。
规则来自镜像内 `/app/service/rules.yaml`（如 `regime_bear_confirmed`：`regime==BEAR`
且 `confidence>=0.75` 且 `changepoint_confirmed==true` 且 `stability_days>=2`，severity=HIGH，
channels 含 websocket + audit）。

**关键配置**：`mem_limit: 192m` / `cpus: 0.5`；`ALERT_RULES` 可覆盖规则文件路径。
**健康检查**：`/health`，interval 15s / retries 8。
**依赖谁**：无 `depends_on`。**注意这是它与代码的偏差**：规则里有 `channels: [... audit]`，
语义上要写 MySQL 审计表，但 compose 既没声明对 mysql 的依赖，也没注入 `MYSQL_HOST`
（只有 `MYSQL_URL` / `MYSQL_AUDIT_*`）。**数据存在哪**：无（规则文件在镜像内）。

**典型故障与排查**

```bash
curl -s http://127.0.0.1:8003/api/v1/rules | head -c 400
docker exec alert-svc cat /app/service/rules.yaml | head -20
docker logs --tail 40 alert-svc
```

### 3.11 `compliance-svc` → `compliance-svc`

**做什么**：合规闸门（8004）。端点 `/api/v1/policies`、`POST /api/v1/disclosure/check`、
`/api/v1/audit`、`/api/v1/disclosure/notice`。
**为什么需要它**：赛题差异化项。核心机制是 `packages/core/audit.py` 走 `audit_writer` 账号
只 `INSERT/SELECT`，且 **fail-closed**——审计写不进去就抛 503，本次导出视为未发生，
宁可拒绝也不「先放行回头补记」。

**关键配置**：`mem_limit: 160m` / `cpus: 0.5`（4 个服务里最小的，只做策略判定 + 一次审计写）；
`cryptography` 依赖的注释写清了 `caching_sha2_password` 完整认证的坑。
**健康检查**：`/health` 只报进程；`/ready` 会真读一次审计库，如实报告 `audit_reachable`。
**依赖谁**：无 `depends_on`，但**运行期强依赖 MySQL** 且 fail-closed——
MySQL 没起时 `/ready` 返回 `not_ready`，`/api/v1/disclosure/check` 返回 503。
这条隐式依赖 compose 没声明，分阶段启用时必须自己记着（§4.2）。
**数据存在哪**：无（审计落到 MySQL 的 `regime.audit_log`）。

**典型故障与排查**

```bash
curl -s http://127.0.0.1:8004/ready      # audit_reachable 应为 true
curl -s -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:8004/api/v1/disclosure/check \
  -H 'Content-Type: application/json' -H 'X-Role: analyst' -d '{"resource":"t","payload":{}}'
docker logs --tail 40 compliance-svc      # 503 → 先修 MySQL，再查 cryptography
```

### 3.12 `web` → `web-regime`

**做什么**：React + vite dev server（5173）。同时承担**反向代理**，让浏览器只发同源相对路径：
`/api/v1/bars` `/health` `/ready` → `http://data-svc:8001`；`/comp/**` → `http://compliance-svc:8004`
（剥掉 `/comp` 前缀）。
**为什么 `VITE_API_BASE` 留空**：留空 = 走同源相对路径由 vite 代理，刻意避开两个坑——
① 跨源；② macOS 上 `localhost` 先解析 `::1` 而容器发布端口常只监听 IPv4，
浏览器 fetch 直接抛 `TypeError: Failed to fetch`。填绝对地址还会把「端口填错 → 静默 404」固化进镜像。

**关键配置**：`mem_limit: 320m` / `cpus: 0.5`；基础镜像 `node:20-alpine`，`npm run dev` 启动。
**健康检查**：来自 `services/web/Dockerfile` 的 `HEALTHCHECK`（`wget` 拉 5173），
interval 15s / timeout 5s / retries 6——**compose 里没有这一段**。
**依赖谁**：`depends_on: [data-svc, feature-svc, alert-svc, compliance-svc]`（短语法 =
`service_started`，**只等启动不等健康**）；因为是短语法，起 `web` 会连带把这 4 个服务全部拉起（§4.1 实测）。
**数据存在哪**：无。

**典型故障与排查**

```bash
curl -s http://127.0.0.1:5173 | head -c 200
docker exec web-regime sh -c 'wget -qO- --timeout=4 http://data-svc:8001/health'   # 代理目标是否可达
docker logs --tail 50 web-regime        # 页面白屏 → 浏览器 DevTools 看是哪个 /api 请求失败
```

**本地改代码后如何进容器**：见 **docs/13-开发到Docker发布流程说明.md**（全应用 12+1 分项；前端口诀：`docker compose up -d --build web`）。

---

## 4. 分阶段启用方案

> 编排文件 `docker-compose.full.yml` 是为**全量 12 服务**设计的（`bootstrap.sh up` 就是无差别全起）。
> 下面的阶段划分基于 compose 里**真实存在的 `depends_on`** 推导，命令可直接复制执行。
> 核心变量 `COMPOSE="docker compose -f docker-compose.full.yml"`，下文所有命令都假定在项目根目录执行。

### 4.0 先看清 depends_on 的真实形状

compose 里一共只有 **3 处** `depends_on`（已用 `docker compose config --format json` 核对）：

```yaml
flink-taskmanager:  depends_on: { flink-jobmanager: { condition: service_healthy } }
feature-svc:        depends_on: { clickhouse: { condition: service_healthy },
                                  redis:      { condition: service_healthy } }
web:                depends_on: [data-svc, feature-svc, alert-svc, compliance-svc]   # 短语法 = service_started
```

由此可推出两条**必须记住的隐式依赖**（compose 没写，但代码里有）：

1. `data-svc` / `feature-svc` 运行期要 ClickHouse（`/ready` 会真连）。
2. `compliance-svc` 运行期要 MySQL，且是 **fail-closed**——MySQL 不在，导出检查直接 503。
   分阶段时若只起 `web`，`compliance-svc` 会被 `web` 的 `depends_on` 带起来，但它是「不健康业务态」。

`docker compose up -d <服务>` 会**自动递归启动依赖**。实测各阶段的实际拉起集合与限额：

| 阶段 | 你敲的 `up -d` 服务 | 实际拉起 | 容器数 | 限额合计 |
|:--|:--|:--|--:|--:|
| 1 | `clickhouse data-svc feature-svc web` | + `redis`（feature-svc 依赖）+ `alert-svc compliance-svc`（web 依赖） | 7 | 2.50 GB |
| 2 | 阶段 1 + `mysql` | 同上 + `mysql` | 8 | 3.12 GB |
| 3 | 阶段 2 + `kafka flink-jobmanager flink-taskmanager` | 同上 + 三个 | 11 | 5.88 GB |
| 4 | 阶段 3 + `minio` | 全部 | 12 | 6.25 GB |

> 注意阶段 1：**只要 `web` 就会连带 4 个服务 + `feature-svc` 再带出 `redis`**，实际是 7 个容器而不是 4 个。
> 若想要真正的「3 容器极简」，只起 `clickhouse data-svc feature-svc`（会带出 redis，共 4 个），用 curl 直接打 API 演示。

### 4.1 阶段 1 · 最小可演示（状态识别展示）

**命令**

```bash
docker compose -f docker-compose.full.yml up -d clickhouse data-svc feature-svc web
```

**实际启动**：`clickhouse` `redis` `data-svc` `feature-svc` `alert-svc` `compliance-svc` `web`（7 个，2.50GB）
**依赖链**：`feature-svc` 等 `clickhouse` + `redis` healthy；`web` 等 4 个服务 started。
`data-svc` 无依赖，靠 `ch_client` 的惰性重试自愈。

**必须先建表**（ClickHouse 表不随容器起来）：

```bash
bash bootstrap.sh schema        # 只会成功建 ClickHouse 那半；MySQL 那半会 warn，可忽略
```

**能演示什么**

- 前端 http://localhost:5173 的行情 / 特征 / 状态判定展示（走 vite 反代到 data-svc、compliance-svc）
- `curl -s http://127.0.0.1:8001/api/v1/bars?symbol=600519.SH`
- `curl -s http://127.0.0.1:8002/api/v1/regime/history`
- `curl -s http://127.0.0.1:8004/api/v1/policies`（策略列表可展示分级依据，不需要 MySQL）

**已知缺口**：`compliance-svc` 的 `/api/v1/disclosure/check` 与 `/api/v1/audit` 会 503（无 MySQL）；
`/api/v1/lineage/{dataset}/{field}` 当前返回的是占位实现（源码注释已注明「血缘元数据存于 MySQL
field_lineage，此处为占位实现」）。

### 4.2 阶段 2 · 加合规（审计与数据分级）

**命令**

```bash
docker compose -f docker-compose.full.yml up -d mysql
bash bootstrap.sh schema          # ★ 这一步现在才会把 MySQL 那半跑通（含 audit_writer 授权与反向验证）
```

**实际启动**：阶段 1 的 7 个 + `mysql`（8 个，3.12GB）
**依赖链**：`mysql` 无依赖。`compliance-svc` 靠 `MYSQL_URL` / `MYSQL_AUDIT_USER` / `MYSQL_AUDIT_PASSWORD`
在运行期连库。

**能演示什么**

- 字段级数据分级：4 张表 + 7 行 `dataset_contract` 声明
- 审计留痕：`POST /api/v1/disclosure/check` 无论放行与否都写 `regime.audit_log`，
  可用 `GET /api/v1/audit` 读回，能看到 `actor`/`role`/`action`/`data_classes`/`trace_id`
- **不可篡改**的现场举证：`bootstrap.sh schema` 会主动用 `audit_writer` 尝试 `DELETE`，被拒才打 ✓
- 披露策略：`GET /api/v1/disclosure/notice`

**验证**

```bash
curl -s http://127.0.0.1:8004/ready     # audit_reachable: true
docker exec mysql-regime mysql -uroot -p"$MYSQL_ROOT_PASSWORD" --default-character-set=utf8mb4 -N -B \
  -e "SELECT table_name FROM information_schema.tables WHERE table_schema='regime' ORDER BY table_name"
```

### 4.3 阶段 3 · 加流式（实时入库）

**命令**

```bash
docker compose -f docker-compose.full.yml up -d kafka flink-jobmanager flink-taskmanager
bash deploy/seed/seed_infra.sh                                   # 幂等：建 4 个 Kafka 主题
bash deploy/flink/build.sh                                       # 免 Maven 编译，产出 market-bar-job.jar
bash deploy/flink/run_job.sh submit                              # 提交 regime-market-bar-ingest
```

**实际启动**：阶段 2 的 8 个 + 三个（11 个，5.88GB）——**这是最重的一档**，
`flink-jm` 稳态实测占 653MiB/768MiB（85%），`flink-tm` 426MiB/1280MiB（33%）。

**依赖链**：`flink-taskmanager` 等 `flink-jobmanager` healthy。
作业本身在运行期通过注入的环境变量连 `clickhouse:8123` 与 `kafka:9092`（`depends_on` 里没写这两条，
但服务必须已在阶段 1/3 就位）。

**能演示什么**

- 实时入库：跑 `bash deploy/seed/seed_stream.sh`，约 8s 内可在 `ods.market_bar` 看到
  `source='STREAM_TEST'` 的新行
- 脏数据不静默丢弃：同一脚本会追加 6 条脏数据，命中 6 条不同 `reject_rule`，
  全部落到 `ods.market_bar_reject`
- 消费组位点可见：

```bash
docker exec kafka-regime /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 \
  --describe --group regime-flink-ingest
```

**⚠ 本阶段曾经踩过的两个坑（均已于 2026-10-06 修复）**

1. **Kafka 数据不在持久卷里**。当时 compose 声明了 `kafka-data → /var/lib/kafka/data`，
   却没设 `KAFKA_LOG_DIRS`，镜像默认写容器内 `/tmp/kafka-logs`，卷形同虚设。
   容器重建后主题数据与消费组位点全丢。**现已在 `kafka.environment` 加
   `KAFKA_LOG_DIRS: /var/lib/kafka/data`，并实测强制重建容器后数据完好。**
2. **JM 没有 checkpoint 持久卷**。`FLINK_PROPERTIES` 里声明了
   `state.checkpoints.dir: file:///tmp/checkpoints` 与 `state.savepoints.dir: file:///tmp/savepoints`，
   但只有 TM 挂了卷。**现已补挂，并新增 `fix_flink_volumes()` 在 `up` 前校正属主**。

**退回阶段 2**（释放 2.8GB 限额，11 → 8）：

```bash
bash deploy/flink/run_job.sh stop      # 先优雅取消作业
docker compose -f docker-compose.full.yml stop flink-taskmanager flink-jobmanager kafka
```

### 4.4 阶段 4 · 全量（加 MinIO）

**命令**

```bash
docker compose -f docker-compose.full.yml up -d          # 等价于 bash bootstrap.sh up
bash deploy/seed/seed_infra.sh                            # 建 2 个 MinIO 桶
```

**实际启动**：全部 12 个，限额 6.25GB。
**能演示什么**：研报 PDF / 判定报告的对象存储链路（`regime-artifacts` / `regime-raw`），
以及 `bootstrap.sh verify` 的完整 12 项全绿。

**阶段之间的一键起停速查**

```bash
COMPOSE="docker compose -f docker-compose.full.yml"

$COMPOSE up -d clickhouse data-svc feature-svc web     # → 阶段 1（实际 7 个）
$COMPOSE up -d mysql                                   # → 阶段 2（8 个）
$COMPOSE up -d kafka flink-jobmanager flink-taskmanager # → 阶段 3（11 个）
$COMPOSE up -d minio                                   # → 阶段 4（12 个）

$COMPOSE stop minio                                   # 逐级回退
$COMPOSE stop kafka flink-jobmanager flink-taskmanager
$COMPOSE stop mysql
$COMPOSE stop web data-svc feature-svc alert-svc compliance-svc redis clickhouse
$COMPOSE down                                          # 全部停止（保留数据卷）
```

> `stop` 只停容器、保留数据卷与容器本体；再次 `up -d` 会原样拉起。
> `down` 删除容器与网络但**保留命名卷**；`down -v` 才删卷，数据不可恢复。

---

## 5. 内存与容量（实测）

### 5.1 四个数字

| 指标 | 实测值 | 取法 |
|:--|:--|:--|
| `mem_limit` 之和 | **6.25 GB**（6710886400 B） | `for c in $(docker compose ps -q); do docker inspect $c --format '{{.HostConfig.Memory}}'; done \| awk '{s+=$1}END{print s}'` |
| Docker VM 可用 | **4.06 GB** | `docker info --format '{{.MemTotal}}'`（4363771904 B，已扣 VM 自身开销） |
| 12 容器实际占用 | **2.45 GB** | `docker stats --no-stream` 逐项求和 |
| 宿主机实占 | **3.8 GB** | `vm_stat` 的 active+inactive+wired+compressor；`memory_pressure` 系统空闲 **74%** |
| `cpus` 之和 | 10.75 核 | 同上，取 `HostConfig.NanoCpus` |

### 5.2 为什么「限额之和 6.25GB > VM 可用 4.06GB」不必然 OOM

**限额是天花板，不是预付款。** cgroup 的 `memory.max` 只在容器**真的去要**内存时才起作用；
没碰到的部分一分钱都不占。所以：

- 实际占用 2.45GB 远低于 VM 可用 4.06GB，当前有约 1.6GB 余量，`memory_pressure` 报 74% 空闲
- 真正的风险是**多个容器同时冲高**。那一刻 VM 会触发 OOM killer，被杀的通常是**当时占用最大的那个**——
  很可能不是真正内存不足的那个，事后极难复现

`bootstrap.sh verify` 因此显式做了这个判断：限额之和 > VM 可用时打印超出量并给出建议
（先停 Flink TM，或下调 `ch` / `flink-tm` / `mysql` 的 `mem_limit`），而不是默默放过。

**降低风险的三个已落地的手段**（都在 `docker-compose.full.yml` / `lowmem.xml` 里）：

1. 每个服务都**必须**写 `mem_limit`——Docker Desktop 的 Linux VM 里没有 cgroup 之外的兜底，
   ClickHouse / Kafka / Flink 默认会各自膨胀到吃满 VM
2. `mem_reservation`（软水位）给 ClickHouse 896m、MySQL 448m、MinIO 256m
3. `KAFKA_HEAP_OPTS` 显式压到 `-Xms256M -Xmx384M`；Redis 显式 `--maxmemory 48mb`

### 5.3 各容器实测水位

| 容器 | 实际 / 限额 | 占用率 | 备注 |
|:--|:--|--:|:--|
| `flink-jm` | 653.1MiB / 768MiB | **85%** | 全场最高。作业调度 + REST + JVM 堆，768m 已经很紧 |
| `ch-regime` | 688.6MiB / 1.25GiB | 54% | 另有 cgroup 视角 `CGroupMemoryUsed=1.01GiB`（含页缓存） |
| `minio-regime` | 218.3MiB / 384MiB | 57% | 注释记载实测稳态 185MB，Go 运行时预留多 |
| `kafka-regime` | 218.1MiB / 768MiB | 28% | 受 `KAFKA_HEAP_OPTS` 约束 |
| `flink-tm` | 425.6MiB / 1.25GiB | 33% | `taskmanager.memory.process.size=1024m` |
| `mysql-regime` | 57.66MiB / 640MiB | 9% | `--innodb-buffer-pool-size=192M` |
| `feature-svc` | 45.8MiB / 320MiB | 14% | numpy+pandas 常驻 |
| `web-regime` | 43.66MiB / 320MiB | 14% | vite dev server |
| `compliance-svc` | 27.32MiB / 160MiB | 17% | |
| `data-svc` | 15.98MiB / 192MiB | 8% | |
| `redis-regime` | 12.51MiB / 96MiB | 13% | |
| `alert-svc` | 9.22MiB / 192MiB | 5% | |

> 上表为写作时的一次 `docker stats --no-stream` 采样，与项目记录的基线（flink-jm 648MiB/84%、
> ch-regime 708MiB/55%、flink-tm 450MiB/35%、minio 281MiB/73%）同量级，差异来自采样时刻不同。
> **每次读数都会变，以现场 `docker stats` 为准。**

### 5.4 宿主机内存只看 `memory_pressure`，不要看 `top -l 1`

`top -l 1` 的 `PhysMem` 报的是「已用 + 可回收缓存」，在 macOS 上会把**压缩页和文件缓存**算进 used。
`bootstrap.sh` 的注释记录了自相矛盾的现场：PhysMem 报「已用 15.0GB / 可用 0.1GB」，
而 `memory_pressure` 同时报空闲 72%。判断「还开不开 Docker」应看后者：

```bash
memory_pressure | tail -3          # "System-wide memory free percentage: NN%"
vm_stat | head -20                 # 真实页分布
docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}\t{{.MemPerc}}'
```

> 注：`setup_env.sh` 的 `check` 段用的是 `top -l 1`（第 40–60 行），与 `bootstrap.sh verify`
> 的口径不一致。以 `verify` 的 `vm_stat` + `memory_pressure` 为准。
> 另注：`setup_env.sh verify` 段用了 `timeout 240`，而 macOS 默认没有 `timeout` 命令——
> `bootstrap.sh` 专门为此实现了纯 bash 的 `with_timeout`，`setup_env.sh` 没有跟进。

### 5.5 磁盘

```bash
docker system df
# 实测：Images 15 / 6.084GB，Build Cache 156 / 4.177GB（可回收 1.318GB）
```

构建缓存比镜像本身还大，是 5 个自建镜像反复 `npm install` / `pip install` 的产物。
清理只动构建缓存、不影响容器与数据卷：`docker builder prune -f`

---

## 6. 部署与迁移

迁到 Windows 11 不要沿用本节的 Mac 命令和路径，改看 docs/12-Windows11使用指南.md。Mac 上打出来的 arm64 镜像不能直接拿到 Windows 的 x86 机器上跑。

### 6.1 全新机器从零部署

**前置依赖**

| 依赖 | 要求 | 检查 |
|:--|:--|:--|
| Docker Desktop | 运行中；`docker info` 可返回 | `docker --version && docker info >/dev/null && echo ok` |
| Docker 内存上限 | **≥ 4GB**（本项目实测 4.06GB 可跑满 12 容器） | Docker Desktop → Settings → Resources |
| 磁盘 | ≥ 20GB（镜像 6.1GB + 构建缓存 4.2GB + 数据卷 0.25GB） | `docker system df` |
| JDK 17+ | **仅在需要重建 Flink 作业 jar 时**（`deploy/flink/build.sh` 用 `javac --release 17`） | `javac -version` |
| Python 3 | `bootstrap.sh` 用 `python3` 解析 Flink REST JSON | `python3 -V` |

> `docker-compose.full.yml` 头部注释写「Docker Desktop 内存上限设为 7GB」，
> `bootstrap.sh up` 提示「需 Docker 内存上限 ≥ 6.5GB」。
> **实测 4.06GB 就能跑满 12 容器**（无 OOM），这两个数字是保守估计，不是硬门槛。

**步骤**

```bash
# ① 装 Docker Desktop（macOS）
brew install --cask docker && open -a Docker
until docker info >/dev/null 2>&1; do sleep 3; done; echo "engine ready"

# ② 配镜像加速（国内 Docker Hub 不通），再 Docker Desktop → Settings → Docker Engine → Apply & Restart
mkdir -p ~/.docker && cat > ~/.docker/daemon.json <<'JSON'
{
  "registry-mirrors": ["https://docker.m.daocloud.io", "https://dockerproxy.cn", "https://hub.rat.dev"],
  "features": { "buildkit": true },
  "experimental": true
}
JSON

# ③ 拿代码 + 生成密钥 + 拉镜像
cd /path/to/项目根目录
bash bootstrap.sh init
bash bootstrap.sh pull
```

**④ `bootstrap.sh pull` 的镜像站路径（2026-10-06 已修复）。**

> **此前的 bug**：它对所有镜像统一拼 `docker.m.daocloud.io/library/`，
> 但 `clickhouse/*`、`apache/*`、`minio/*` 并不在 Docker Hub 的 `library/` 命名空间下，
> 全新的机器上这 3 个镜像必然拉失败，而 `up` 阶段会因此起不来。

现在的实现是 `pull_one()`，按 **裸路径 → `library/` 路径 → Docker Hub 直连** 依次尝试
（实测 `docker manifest inspect`：`library/clickhouse/...` FAIL，去掉后 OK）。
拉取失败时会明确打印 `docker save` / `docker load` 的绕过指引，而不是只留一句「限流」。

**仍需人工处理的一个例外**：`minio/minio` 在 daocloud 两条路径都 FAIL，
本项目因此**本地构建**，这也是 `deploy/minio/Dockerfile` 存在的原因：

```bash
docker build -t minio/minio:latest -f deploy/minio/Dockerfile .
```

> `bash bootstrap.sh pull` **不会**自动执行这一步，全新机器部署时需要手动跑一次，
> 或者在有外网的机器上 `docker save` 后拷回 `docker load`。

`deploy/minio/Dockerfile` 基于 `debian:bookworm-slim`，装 `curl`（供健康检查用），
再 COPY `deploy/minio/minio`（100MB、aarch64、静态链接的官方二进制）。功能与官方镜像一致。

```bash
# ⑤ 起全栈 → 建表 → 验证 → 种子数据
bash bootstrap.sh up && bash bootstrap.sh schema && bash bootstrap.sh verify
bash deploy/seed/seed_infra.sh          # Kafka 4 主题 + MinIO 2 桶
bash deploy/seed/seed_data.py           # ★ 需在项目根执行，见下方说明
bash deploy/flink/build.sh && bash deploy/flink/run_job.sh submit
bash deploy/seed/seed_stream.sh
```

**关于 `deploy/seed/seed_data.py`**：该文件**不在任何 compose 服务的挂载里**，
但它 `sys.path.insert(0, "/app")` 并 `from core.ch_client import build_client`，
需要 `/app/core` 与 pandas/numpy/pymysql/clickhouse-connect。
`data-svc` 镜像里**没有** pandas（实测 `ModuleNotFoundError: No module named 'pandas'`），
`feature-svc` 镜像里有。可行的执行方式（脚本未自带包装，需手工指定）：

```bash
docker run --rm --network fintech-regime_regime-net --env-file .env \
  -v "$PWD/packages/core:/app/core:ro" -v "$PWD/deploy/seed/seed_data.py:/seed.py:ro" \
  fintech-regime-feature-svc python /seed.py
```

> 落库后用 `source='DEMO_SEED'`、`model_version='seed-baseline-v0'` 确认——
> 这是脚本自己的诚实性约定：合成数据必须明确标注，基线绝不能冒充模型输出。

### 6.2 数据迁移：哪些是持久卷，哪些是容器内临时数据

**持久卷（数据能带走）**

| 卷名 | 挂载点 | 实测大小 | 内容 | 带走方式 |
|:--|:--|--:|:--|:--|
| `fintech-regime_ch-data` | `ch-regime:/var/lib/clickhouse` | 47.9MB | 4 库 5 表全量数据 | 见下方 tar 命令 |
| `fintech-regime_mysql-data` | `mysql-regime:/var/lib/mysql` | 201.5MB | 4 张元数据表 + 系统表 | 同上（**必须停库后拷**，否则 InnoDB 不一致） |
| `fintech-regime_minio-data-v2` | `minio-regime:/data` | 232KB | 2 个桶的对象 | 同上 |
| `fintech-regime_flink-checkpoints` | `flink-tm:/tmp/checkpoints` | 4.0KB | RocksDB checkpoint | 一般无需带走 |
| `fintech-regime_flink-savepoints` | `flink-tm:/tmp/savepoints` | 4.0KB | savepoint | 需要断点续跑时才带 |
| `fintech-regime_kafka-data` | `kafka-regime:/var/lib/kafka/data` | 随写入增长 | 主题数据 + `__consumer_offsets`（**2026-10-06 加 `KAFKA_LOG_DIRS` 后才真正生效**） | 建议带走 |
| `fintech-regime_flink-checkpoints` | `flink-jm:/tmp/checkpoints`、`flink-tm:/tmp/checkpoints` | 随写入增长 | RocksDB checkpoint（**属主须为 9999:9999**，`up` 时自动校正） | 一般无需带走 |

**统一带走方式**（需先 `bash bootstrap.sh down` 或至少停掉写库容器）：

```bash
mkdir -p backup && cd backup
for v in ch-data mysql-data minio-data-v2; do
  docker run --rm -v fintech-regime_$v:/data -v "$PWD":/backup alpine \
    tar czf "$v.tar.gz" -C /data . && echo "✓ $v"
done
ls -lh *.tar.gz
# 目标机还原
for v in ch-data mysql-data minio-data-v2; do
  docker run --rm -v fintech-regime_$v:/data -v "$PWD":/backup alpine \
    sh -c "rm -rf /data/* && tar xzf /backup/$v.tar.gz -C /data"
done
```

**容器内临时数据（重建即丢）**

| 位置 | 内容 | 影响 |
|:--|:--|:--|
| `kafka-regime:/tmp/kafka-logs` | **Kafka 全部消息 + 消费组位点** | 重建后作业要从头消费（生产上是好事，演示时要 `run_job.sh reset`） |
| `flink-jm:/tmp/checkpoints`、`/tmp/savepoints` | JM 侧 checkpoint 目录 | JM 重建后作业需重新提交（`bootstrap.sh verify` 对此只 warn 不 fail） |
| `redis-regime` 全部 | 缓存（`appendonly no` + `save ""`） | 无影响，当前业务代码也未使用 |
| `web-regime` | vite 缓存 | 无影响 |
| 4 个 Python 服务 | 内存态，无落盘 | 无影响 |
| 宿主机 `./deploy/flink/jobs/target/market-bar-job.jar` | 作业 jar | 在仓库里，`build.sh` 可重建 |
| 宿主机 `./deploy/flink/lib/*.jar` | Kafka 连接器 6 个 jar | 在仓库里 |

**宿主机侧需要一起带走的文件**（不进卷，但重建容器要用）：

```text
.env                              # ★ 含全部密钥，chmod 600，务必安全传输
deploy/flink/lib/*.jar            # 6 个连接器
deploy/flink/jobs/target/         # 作业 jar（可由 build.sh 重建）
deploy/clickhouse/lowmem.d/lowmem.xml
deploy/clickhouse/init/01_tables.sql
deploy/mysql/init/01_schema.sql
deploy/flink/build/               # 缓存的 flink-dist-1.18.1.jar（120MB，可不带走）
```

### 6.3 迁移到云主机

**云主机前提**：Linux x86_64/arm64、内存 **≥ 8GB**（推荐 16GB）、`docker` + `docker compose` 插件可直接安装
（不需要 Docker Desktop）。按 §6.1 的 ①②④ 步做，镜像加速改成服务器所在云厂商的内网源更快。

**必须改的 6 处**

| # | 改什么 | 怎么改 | 为什么 |
|:--|:--|:--|:--|
| 1 | **宿主机 IP / 域名** | `KAFKA_ADVERTISED_LISTENERS: PLAINTEXT://<公网IP或域名>:9092` | 现状是 `kafka:9092`，只有 compose 网络内能解析。外部客户端 bootstrap 后拿到的元数据指向 `kafka:9092` 会直接解析失败 |
| 2 | **端口暴露** | 改成 `127.0.0.1:8123:8123` 之类，或直接删掉不需要的映射 | 当前所有端口绑 `0.0.0.0`，`9000`/`3306`/`9092`/`6379` 直暴露等于把数据库和 broker 开到公网 |
| 3 | **安全组** | 只放行 `5173`（前端）；`8001-8004`、`8081` 限源 IP；`8123/3306/9000/6379/9092/9002` **不对公网放行** | 同上 |
| 4 | **`mem_limit` 按实际内存重算** | 见下方公式 | 现在的 6.25GB 是按 16GB 宿主机 + Docker 4GB VM 调的 |
| 5 | **MinIO 二进制架构** | `deploy/minio/minio` 是 **aarch64**。x86_64 云主机需换 `x86_64` 版本重建镜像 | 直接拿本机镜像到 x86 机器会 `exec format error` |
| 6 | **Flink 作业并行度** | 默认 `PARALLELISM=2`（`run_job.sh`）对应 TM 的 2 个 slot | 云主机上按 CPU 调大 TM 的 `taskmanager.numberOfTaskSlots` 与 `mem_limit` |

**第 4 条的计算方式**：云主机 16GB → 给 Docker 留 12GB → 各容器限额之和应 ≤ 12GB × 0.7 ≈ 8.4GB
（留 30% 缓冲给 VM 自身与峰值）。最省事的做法是**按倍数整体放大**而不是逐个猜——
先 `docker stats --no-stream --format '{{.Name}}\t{{.MemUsage}}'` 看实测，
再对每个容器取「实测 × 1.5」作为新限额。至少要动的三个大件（现占 3.3GB / 6.25GB）：

| 服务 | 现限额 | 32GB 云主机建议 | 需同步调整的内部配置 |
|:--|--:|--:|:--|
| `clickhouse` | 1280m | 2560m | `lowmem.xml` 的 `max_server_memory_usage`（现 700MB）与三个缓存 |
| `flink-taskmanager` | 1280m | 4096m | `taskmanager.memory.process.size`（现 1024m）与 `numberOfTaskSlots` |
| `mysql` | 640m | 1536m | `--innodb-buffer-pool-size`（现 192M） |

**云主机上还要额外做的**

```bash
# 1) 起全栈；数据库/缓存端口不对公网放行，改用 SSH 隧道
docker compose -f docker-compose.full.yml up -d
ssh -N -L 8123:127.0.0.1:8123 -L 8081:127.0.0.1:8081 user@<云主机IP>

# 2) 重新生成密钥（不要沿用本机 .env）
bash bootstrap.sh init

# 3) 前端 API 基址：脱离本机后不能再留空，但填绝对地址会引入跨源，
#    推荐在云主机前置 nginx 做同源反代，而不是改 VITE_API_BASE

# 4) 用 verify 复验
bash bootstrap.sh verify
```

**性能压测必须在云主机做**：本机 12 个容器自身就是负载，测出来的延迟/吞吐不具参考性。
报告里必须写明测试环境（机型、CPU、内存、网络、数据量）。

### 6.4 迁移后验证

```bash
cd /path/to/项目根目录
bash bootstrap.sh verify
```

`verify` 的 12 个判定项 + 5 个端口探测 + 4 段数据核对就是迁移验收清单。重点看：

| 验收项 | 期望 |
|:--|:--|
| 退出码 | `bash bootstrap.sh verify; echo $?` → `0` |
| ClickHouse 表 | `ads.regime_verdict dws.daily_features ods.data_quality_metric ods.market_bar ods.market_bar_reject` |
| MySQL 表 | `audit_log dataset_contract feature_registry field_lineage` |
| 宿主机端口 | `8123 / 3306 / 6379 / 9092 / 8081` 至少 1 个可达（5/5 最理想） |
| Kafka 主题 | `alert.events feature.daily market.bar.raw regime.verdict`（需先跑 `seed_infra.sh`） |
| MinIO 桶 | `regime-artifacts regime-raw`（需先跑 `seed_infra.sh`） |
| Flink 作业 | `regime-market-bar-ingest` RUNNING（**warn 不算失败**，容器重建后需重新 `submit`） |
| 内存 | 限额合计 / VM 可用 / 实际占用三者都要打印；限额之和 > VM 可用会有 warn |

**补充人工验证**

```bash
# 前端真能打开
curl -s http://127.0.0.1:5173 | head -c 200

# 4 个服务的就绪探针
for s in data-svc:8001 feature-svc:8002 alert-svc:8003 compliance-svc:8004; do
  printf "%-20s " "$s"; curl -s -o /dev/null -w '%{http_code}\n' "http://127.0.0.1:${s#*:}/health"
done
curl -s http://127.0.0.1:8001/ready
curl -s http://127.0.0.1:8004/ready

# Flink 概览：slots-total=2 / taskmanagers=1 / jobs-running=1
curl -sf http://127.0.0.1:8081/overview | python3 -m json.tool | head

# 端到端流式：投递 → 落库
bash deploy/seed/seed_stream.sh
docker exec ch-regime clickhouse-client --user regime --password "$CH_PASSWORD" -q \
  "SELECT count() FROM ods.market_bar FINAL WHERE source LIKE 'STREAM%'"
docker exec ch-regime clickhouse-client --user regime --password "$CH_PASSWORD" -q \
  "SELECT reject_rule, count() FROM ods.market_bar_reject GROUP BY reject_rule ORDER BY reject_rule"
```

---

## 7. 常见故障排查表

| # | 故障现象 | 可能原因 | 排查命令 | 处理 |
|--:|:--|:--|:--|:--|
| 1 | `bash bootstrap.sh` 卡在「未检测到 docker」或「守护进程未运行」 | Docker 未安装 / Docker Desktop 没启动 | `docker --version; docker info` | `brew install --cask docker && open -a Docker`；等待引擎就绪 |
| 2 | `up` 报 `image not found`，某容器起不来 | 镜像没拉到。若 `bootstrap.sh pull` 已修版仍失败，看 §6.1 的镜像站路径说明（minio 需本地构建） | `docker compose -f docker-compose.full.yml ps -a`；`docker images` | 补拉：`docker pull docker.m.daocloud.io/clickhouse/clickhouse-server:24.3 && docker tag ...`；minio 用 `docker build -t minio/minio:latest -f deploy/minio/Dockerfile .` |
| 3 | compose 报 `.env` 变量缺失（`${CH_PASSWORD:?...}` 直接中止） | 没跑 `init`，或 `.env` 被删 | `grep -cE '^(CH_PASSWORD\|MYSQL_ROOT_PASSWORD\|MINIO_PASSWORD\|JWT_SECRET)=' .env` | `bash bootstrap.sh init`（已存在会跳过，重新生成需先 `rm .env`） |
| 4 | `verify` 报「MinIO 无任何桶」/ MinIO health 项 fail | 桶还没建（MinIO health 检查是 `ls -d /data/*/`，没桶必然失败） | `docker exec minio-regime sh -lc 'ls -d /data/*/'` | `bash deploy/seed/seed_infra.sh`（需 `--network fintech-regime_regime-net`，脚本会自动探测） |
| 5 | MySQL 起来了但表不存在 | compose **没有**把 `deploy/mysql/init` 挂到 `/docker-entrypoint-initdb.d/`，initdb 不会自动执行 | `docker exec mysql-regime ls /docker-entrypoint-initdb.d/`（空） | `bash bootstrap.sh schema` |
| 6 | 容器内正常、`curl 127.0.0.1:8123` 通，但其他容器连不上 | `config.d` 被**整目录**挂载覆盖，`<listen_host>` 丢失，CH 只监听 127.0.0.1 | `docker exec ch-regime grep -ri listen /etc/clickhouse-server/config.d/` | 改回**单文件**挂载 `./deploy/clickhouse/lowmem.d/lowmem.xml:/etc/clickhouse-server/config.d/lowmem.xml:ro` |
| 7 | 宿主机端口全不通（`verify` 报「全部端口宿主机不可达」） | Docker Desktop 端口转发层异常（容器内通信仍正常） | `docker compose -f docker-compose.full.yml port clickhouse 8123`；`lsof -nP -iTCP:8123 -sTCP:LISTEN` | 重启 Docker Desktop；功能验证不受影响，只是浏览器访问不了 |
| 8 | 浏览器打不开 5173 / 页面白屏 / `TypeError: Failed to fetch` | `.env` 里 `VITE_API_BASE` 被填成绝对地址，引入跨源；macOS 上 `localhost` 先解析 `::1` 而容器端口只监听 IPv4 | `docker exec web-regime sh -c 'wget -qO- --timeout=4 http://data-svc:8001/health'` | `.env` 里 `VITE_API_BASE=` **留空**，走 vite 反代的同源相对路径；改完需重建镜像 `docker compose build web && docker compose up -d web` |
| 9 | **ClickHouse 中文乱码**（注释/`COMMENT` 变问号，或查出的中文是乱码） | 建表脚本重跑时漏了 `--multiquery`；或客户端编码不是 UTF-8 | `docker exec ch-regime clickhouse-client --user regime --password "$CH_PASSWORD" -q "SHOW CREATE TABLE dws.daily_features" \| head -5` | 重建表：`bash bootstrap.sh schema`（内部带 `--multiquery`）；查询固定用 `clickhouse-client`（默认 UTF-8），不要用 `curl` 拼非 URL 编码的中文 |
| 10 | **MySQL 中文枚举变「å†å¸ƒ」/「??」** | 客户端默认字符集跟随系统（本机为 latin1），脚本里的 UTF-8 中文被二次编码 | `docker exec mysql-regime mysql -uregime -p"$MYSQL_PASSWORD" -N -B -e "SELECT display_name FROM regime.feature_registry LIMIT 3"` | **所有**访问 MySQL 的命令加 `--default-character-set=utf8mb4`，然后重跑 `bash bootstrap.sh schema` |
| 11 | **Flink 作业反复 RESTARTING** | ① slot 不够；② TaskManager 反复 OOM 被 cgroup 杀；③ jar/classpath 缺失；④ Kafka/ClickHouse 不可达 | `curl -sf http://127.0.0.1:8081/overview`（看 `slots-available`）；`docker logs --tail 200 flink-tm \| grep -iE "restart\|OutOfMemory\|Killed"`；`bash deploy/flink/run_job.sh tail` | slot 不够 → 加 slot 或降 `PARALLELISM`；OOM → 抬 `flink-taskmanager` 的 `mem_limit` 与 `taskmanager.memory.process.size`；classpath → 检查 6 个连接器 jar 是否逐文件挂载（整目录挂载会盖掉 `flink-dist-1.18.1.jar`，容器直接起不来） |
| 12 | **作业 RUNNING 但 ClickHouse 一条数据都没进** | 消费组位点已提交，`OffsetsInitializer.earliest()` 只在「无已提交位点」时生效；或根本没投递过消息 | `docker exec kafka-regime /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 --describe --group regime-flink-ingest`（看 `CURRENT-OFFSET` / `LOG-END-OFFSET` / `LAG`）；`docker exec ch-regime clickhouse-client --user regime --password "$CH_PASSWORD" -q "SELECT count() FROM ods.market_bar FINAL WHERE source LIKE 'STREAM%'"` | 位点在末尾 → `bash deploy/flink/run_job.sh reset && bash deploy/flink/run_job.sh submit`（`reset` = stop + 删消费组位点，会重放全量）；没投递过 → `bash deploy/seed/seed_stream.sh` |
| 13 | **Kafka 重放不生效 / 重新投递的消息进不去** | 同 12：`__consumer_offsets` 里有旧位点。**（2026-10-06 已修：此前 `kafka-data` 卷是空的、数据在 `/tmp/kafka-logs`，容器重建后位点连同主题一起消失）** | `docker exec kafka-regime sh -c 'du -sh /var/lib/kafka/data; ls /var/lib/kafka/data \| head'`（现在应能看到 `__consumer_offsets`） | 短期：`bash deploy/flink/run_job.sh reset`（stop + 删位点，会重放全量）；根治已完成，无需再改 compose |
| 19 | **Flink 作业报 `Failed to create directory for shared state` / `Could not start the JobMaster`** | checkpoint / savepoint 卷属主是 `root`，而 flink 进程以 `uid 9999(flink)` 运行，无权创建目录。Docker **不会**修改已存在卷的属主 | `docker exec flink-jm ls -ldn /tmp/checkpoints`（应显示 `9999 9999`） | `bash bootstrap.sh up` 会先调 `fix_flink_volumes()` 自动校正；手动校验：`docker run --rm -u 0 -v fintech-regime_flink-checkpoints:/v --entrypoint chown flink:1.18-scala_2.12-java17 -R 9999:9999 /v` |
| 14 | **内存吃紧 / 某个容器被杀** | 多个容器同时冲高，VM OOM killer 杀了当时占用最大的那个 | `docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}\t{{.MemPerc}}'`；`docker inspect <容器> --format '{{.State.OOMKilled}} {{.State.ExitCode}}'`（137 = 被 SIGKILL） | 按 §4 分阶段停（先 `stop flink-taskmanager`，能立刻释放 1280m 限额）；或下调 `ch` / `flink-tm` / `mysql` 的 `mem_limit`；宿主机侧看 `memory_pressure`，**不要看 `top -l 1` 的 PhysMem** |
| 15 | `feature-svc` 卡在 `Created` / 一直不 ready | `depends_on: { clickhouse: service_healthy, redis: service_healthy }`，任一不健康就不会启动 | `docker inspect ch-regime redis-regime --format '{{.Name}} {{.State.Health.Status}}'` | 先修 ClickHouse 或 Redis；注意 redis 虽未被业务代码使用，但这条依赖是**实打实**的 |
| 16 | 4 个 Python 服务反复重启（restart 循环） | 早期写法在模块层建 ClickHouse 连接，CH 晚几秒就绪就抛异常 | `docker compose -f docker-compose.full.yml logs --tail=50 data-svc` | 确认 `packages/core/ch_client.py` 用的是惰性连接 + 退避重试 + 有界池；本项目已是该写法，若复现先看是不是 CH 真的连不上 |
| 17 | `compliance-svc` 所有导出请求 503 | 审计 fail-closed：MySQL 不可达或 `audit_writer` 未授权 | `curl -s http://127.0.0.1:8004/ready`；`docker logs --tail 40 compliance-svc` | 起 `mysql` 并 `bash bootstrap.sh schema`（含 `CREATE USER` + `GRANT INSERT, SELECT`）；若报 `cryptography` 相关错误 → 镜像缺依赖，密码缓存失效时才暴露 |
| 18 | `web-regime` 一直 `restart: unless-stopped` 循环 | 5173 被占 / node_modules 装不上 | `docker logs --tail 50 web-regime` | `docker compose -f docker-compose.full.yml build web` 重新构建；国内网络下 `npm install` 需可访问 registry |
| 19 | `bootstrap.sh verify` 报「12 项失败」 | 逐项看 ✗ 标记对应哪个服务 | `bash bootstrap.sh verify; echo $?` | 定位后按 `docker compose -f docker-compose.full.yml logs --tail=50 <服务名>` 查 |
| 20 | Flink 作业日志时间对得上但数据「晚了 8 小时」 | 容器时区是 UTC，比对日志时间戳时差 8 小时 | `docker exec flink-tm date` | 只是显示差异；`ods.market_bar.available_at` 用的是 `DateTime64(3,'Asia/Shanghai')`，不受影响 |
| 21 | 残留 `ch-verify-1/2` 之类的一次性容器 | 早期验证时用 `docker run` 起的一次性 CH 容器 | `docker ps -a --filter 'status=exited'` | 确认无用后 `docker rm <容器名>`；**不要**用 `docker system prune --volumes`（会删数据卷） |

---

## 8. 附：常用命令速查

```bash
cd /Users/al/Desktop/量化
COMPOSE="docker compose -f docker-compose.full.yml"
set -a; . ./.env; set +a     # 把 CH_USER / CH_PASSWORD 等导入当前 shell

# 状态 / 日志
$COMPOSE ps --format 'table {{.Name}}\t{{.Status}}\t{{.Ports}}'
docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}\t{{.MemPerc}}'
docker system df
$COMPOSE logs --tail=50 flink-jobmanager
docker logs -f --tail 200 flink-jm            # = bash deploy/flink/run_job.sh tail

# 配置真相
$COMPOSE config                              # 展开 .env 后的最终配置
$COMPOSE config --format json | python3 -m json.tool | head -50
docker inspect ch-regime --format '{{json .Config.Healthcheck}}'
docker inspect ch-regime --format '{{json .Mounts}}'

# 限额与卷
for c in $($COMPOSE ps -q); do docker inspect $c --format '{{.Name}} {{.HostConfig.Memory}}'; done
docker volume ls | grep fintech-regime

# 生命周期
bash bootstrap.sh init|pull|schema|up|verify|down
bash bootstrap.sh                      # = all
```

---

> **本手册的实测数据采集时间：2026-10-06。**
> 依据文件：`docker-compose.full.yml`、`bootstrap.sh`、`deploy/clickhouse/init/01_tables.sql`、
> `deploy/mysql/init/01_schema.sql`、`deploy/clickhouse/lowmem.d/lowmem.xml`、
> `deploy/flink/build.sh`、`deploy/flink/run_job.sh`、`deploy/seed/seed_infra.sh`、
> `deploy/seed/seed_stream.sh`、`deploy/seed/seed_data.py`。
> 所有容器状态、内存占用、镜像可达性均经 `docker ps` / `docker stats` / `docker inspect` /
> `docker compose config` / `docker manifest inspect` 现场核实。
> **文中标为「实测」的均为本机（Apple M4 / 16GB / macOS 15.7 / arm64 / Docker Desktop 4.06GB VM）数据，
> 换机器后必须重测。**
