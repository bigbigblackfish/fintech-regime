# Windows 11 离线包

给已经装好 Docker Desktop 的 Windows 11 同学。用 U 盘带走本机的 Docker 镜像和已经灌好的数据库，避免对方拉不到镜像、也避免把行情重做一遍。

包是 linux/amd64。只能在 Windows 或 Linux 的 x86_64 上用。Apple Silicon 不能跑。

口令在包里的 `machine.env`。不要把这个目录提交到 Git，也不要传到公开网盘。

## 1. 同学：准备

需要：

| 项 | 要求 |
| :--- | :--- |
| 系统 | Windows 11 64 位，BIOS 里打开虚拟化 |
| Docker | Docker Desktop，引擎选 WSL2。内存建议 8GB，机器只有 16GB 时至少 6GB |
| 磁盘 | D 盘再留 10GB。离线包和项目目录都放在 D 盘 |
| 代码 | 在 D 盘创建项目目录 `D:\fintech-regime-source`。Git clone 或从 U 盘拷源码，数据不在 Git 里 |
| U 盘 | exFAT 或 NTFS。单个文件小于 4GB，FAT32 也能拷 |

先确认 Docker 引擎在跑：

```powershell
docker info --format "{{.Architecture}}"
```

输出必须是 `x86_64`。

## 2. 同学：在 D 盘展开并导入

离线包和项目目录都固定在 D 盘。不要建在 C 盘，也不要在 U 盘上直接导入。

### 2.0 创建目录，并共享 D 盘

先建好这两个路径，再开 Docker 共享。目录名不要改，也不要再套一层。

| 路径 | 做法 |
| :--- | :--- |
| `D:\fintech-regime-source` | 在 D 盘创建的项目目录。把 U 盘上的 `fintech-regime-source` 拷到 `D:\`，或在这个路径 `git clone`。拷完后 `D:\fintech-regime-source\docker-compose.yml` 必须存在 |
| `D:\fintech-regime-offline` | 离线包的展开位置。把 U 盘上的 `fintech-regime-offline` 整份拷到 `D:\`。拷完后该目录下直接就是 `import.ps1` 和 `manifest.json` |

Docker Desktop 默认只共享 C 盘。这两个目录在 D 盘，必须把 D 盘加进共享，否则容器挂进去是空目录：docker 不报错，数据卷还原会失败，编排里的 `./deploy/...` 挂载也会全部落空。

Docker Desktop → Settings → Resources → File Sharing，勾上 D 盘，Apply & restart。

**不要在 U 盘上直接跑导入脚本。** U 盘一般没被共享，而且 USB 读写慢。`import.ps1` 会预检包目录和项目目录这两处挂载，失败时直接告诉你去开 D 盘共享，不会让你对着 `restore ... failed (exit 1)` 猜。

### 2.1 导入

不要先运行 `bootstrap.sh`。没有 `.env` 时它会生成一套新口令，和这份数据库对不上。也不要执行 `docker compose down -v`，那会删掉数据卷。

在 PowerShell 里执行：

```powershell
powershell -ExecutionPolicy Bypass -File D:\fintech-regime-offline\import.ps1 -Repo D:\fintech-regime-source
```

U 盘根目录的 `import.cmd` 只认和它放在一起的那两个文件夹。要用一键导入，把 `import.cmd` 也拷到 `D:\`，再双击 `D:\import.cmd`。留在 U 盘上双击，脚本仍会去读 U 盘。

脚本会：

1. 按 `manifest.json` 核对每个压缩包的大小和 SHA256。拷贝坏了会直接停。
2. `docker load` 载入镜像，不访问 Docker Hub。
3. 预检包目录与项目目录能否被 Docker 挂载。
4. 停掉同名项目的容器，把数据卷还原成 `fintech-regime_ch-data`、`fintech-regime_mysql-data` 等，再启动。
5. 把 `machine.env` 写成仓库根目录的 `.env`。
6. 补上 Git 不跟踪的 Flink 连接器 jar 和 `deploy\seed\realdata`。
7. 预检工作台端口。Windows 的 Hyper-V / WSL2 会预留一段端口，落进去的端口谁都绑不上，docker 会报 `ports are not available`。这种情况脚本自动换一个可用端口并回写 `.env`。
8. 执行 `docker compose up -d --pull never`，最后打印工作台的实际地址。
9. **补齐基础设施**：建 4 个 Kafka 主题（`market.bar.raw`、`feature.daily` 各 3 分区，`regime.verdict`、`alert.events` 各 1 分区）、建 MinIO 的 `regime-artifacts` 和 `regime-raw` 两个桶、提交 Flink 作业 `regime-market-bar-ingest`。这三样都是运行期产物，不会随数据卷还原，缺了流式链路就跑不起来。

第 9 步全部用 `docker exec` 完成，**不依赖 bash、不联网**：建桶走 `ingestion-worker` 镜像里已经装好的 minio SDK（7.2.x），不是临时 `pip install`；Flink 作业 jar 在 Git 里（`deploy/flink/jobs/target/market-bar-job.jar`），compose 已把它挂进 `flink-jm` 的 `/opt/flink/jobs`。这三步都是幂等的，已经存在就跳过；失败只告警不中断导入（工作台与交付审核不依赖它们）。想跳过就加 `-SkipSeed`。

仓库里已经有一份不同的 `.env` 时，命令末尾加 `-Force` 才会覆盖。口令必须和数据卷是同一套。

导入完成后，用 Git Bash 在 `D:\fintech-regime-source` 做健康检查：

```bash
bash bootstrap.sh verify
```

这时候 `.env` 和镜像都已经在，`bootstrap.sh` 不会重新生成口令，也不会再去拉已经存在的镜像。

工作台地址以 `import.ps1` 最后打印的为准。包里的 `machine.env` 写死了一个端口，脚本实测后会换成这台机器能用的那个。

## 3. 怎样算成功

- `import.ps1` 没有报错，最后一行是栈已启动。
- `bash bootstrap.sh verify` 退出码为 0。
- 浏览器能打开工作台登录页。

下面这些不要做：

| 操作 | 原因 |
| :--- | :--- |
| 导入前先跑 `bash bootstrap.sh` | 会生成另一套口令 |
| `docker compose down -v` | 删掉刚还原的数据卷 |
| `docker compose up -d --build` | 会按本地源码重做镜像。默认用包里的镜像 |
| 换一份 `.env` 再启动 | MySQL、ClickHouse 认的是打包时的口令 |
| 对 Kafka 数据目录再执行 format | 格式化信息已经在数据卷里 |

## 4. 本机更新后再次分发

行情或镜像有变化、需要再拷一份给同学时，在**这份数据所在的 Windows** 上，于仓库根目录执行：

```powershell
powershell -ExecutionPolicy Bypass -File deploy\offline\publish.ps1 -Dest D:\fintech-regime-offline
```

这一条就是固定流程。它依次做三件事：

1. 停掉容器，把 ClickHouse、MySQL、Kafka、MinIO、Flink 数据卷打成压缩包，然后立刻把原来的栈拉起来。停顿大约一分钟。
2. 把编排用到的镜像存成单个 tar。这一步不再停容器。**只有包里的 tar 和本机镜像确实是同一个镜像时才跳过** —— 比对的是镜像的 manifest 摘要，不是文件是否存在。所以重建过的镜像会被重新存成 tar，旧的自动被顶掉。旧版本只按文件存在与否判断，重建过的镜像会被旧 tar 悄悄顶住，而 `manifest.json` 照样算得通，校验能过、镜像却是旧的。
3. 写 `manifest.json`，再跑 `deploy\offline\verify-bundle.ps1`。

看到 `PUBLISH_OK` 之前，不要往 U 盘拷。验证不过时，目录里的包不能分发。

`publish.ps1` 会短暂停本机服务，并额外拉起一组临时 MySQL 和 ClickHouse（端口 3307、8124）来试读还原出来的库，试完就删掉，不替换正在使用的 `fintech-regime_*` 卷。

只想分步做时：

```powershell
powershell -ExecutionPolicy Bypass -File deploy\offline\export.ps1 -Dest D:\fintech-regime-offline -Stage volumes
powershell -ExecutionPolicy Bypass -File deploy\offline\export.ps1 -Dest D:\fintech-regime-offline -Stage images
powershell -ExecutionPolicy Bypass -File deploy\offline\export.ps1 -Dest D:\fintech-regime-offline -Stage finish
powershell -ExecutionPolicy Bypass -File deploy\offline\verify-bundle.ps1 -Bundle D:\fintech-regime-offline -Repo .
```

验证通过后再把 `D:\fintech-regime-offline` 整个文件夹复制到 U 盘。同学仍用第 2 节的 `import.ps1`。

## 5. 2026-10-13 本机复核

在当前这台 Windows（引擎 linux/amd64）上对 `D:\fintech-regime-offline` 做过复核，没有替换正在跑的数据卷。

| 检查 | 结果 |
| :--- | :--- |
| 包体积 | 2.61 GB。最大单文件是 Flink 镜像 553 MB |
| `manifest.json` 的 22 个压缩包 | 大小和 SHA256 一致 |
| `machine.env` 与本机 `.env` | 一致 |
| 随包附带 | Flink jar 6 个，`deploy/seed/realdata` 223 个文件 |
| `docker load` 16 个镜像 | 全部载入成功 |
| 数据卷按导入命令解压两遍 | 条目数与压缩包一致。ClickHouse 68007，MySQL 202 |
| 临时 MySQL（127.0.0.1:3307） | 用包内口令启动，`regime` 库 26 张表 |
| 临时 ClickHouse（127.0.0.1:8124） | 用包内口令启动，`ods` / `dwd` / `dws` / `ads` 共 18 张表 |
| 临时容器和临时卷 | 验证结束后已删除 |
| 本机原栈 | 仍在运行且健康 |

`docker compose up -d --pull never` 在本机可以执行，已有容器不会因此去仓库拉镜像。

## 6. 2026-10-25 复核与重建

### 6.1 复核发现的问题，都已修掉

第一次复核 U 盘上的 10-13 旧包时，发现 6 个问题。逐条修完后重新打包、重新验证、重新分发。

| # | 问题 | 处理 |
| :--- | :--- | :--- |
| 1 | 镜像落后于代码一代。包内镜像是 10-11 构建的，lite board 一批代码改于 10-13 14:38 之后，线上 web 容器只有 17 个前端源文件，工作区 28 个 | 重建 6 个业务镜像，包内镜像即当前代码 |
| 2 | 库结构落后。包内 MySQL 26 张表、枚举无 `LITE_BOARD`、缺两条 lite 日程，现场 27 张表 | 重新快照数据卷 |
| 3 | `12_lite_index_valuation.sql` 与 `13_lite_board_pipeline_enum.sql` 没进 `bootstrap.sh` 的建表清单，换机器走一键启动建不出来 | 补进 `apply_ingestion_tables` |
| 4 | `machine.env` 与仓库 `.env` 脱钩，`verify-bundle.ps1` 直接失败；且包内写死 `WEB_PORT=5188`，落在 Windows 保留段内 | `machine.env` 随 `.env` 刷新为 4888；`import.ps1` 与 `start-windows.ps1` 启动前实测端口，绑不上自动换一个并回写 |
| 5 | 重跑 `publish.ps1` 不更新镜像。`export.ps1` 只看文件是否存在就跳过，旧 tar 顶住新镜像，而 manifest 照样算得通 | 改成比对镜像 manifest 摘要，确实是同一个才跳过 |
| 6 | 不能直接在 U 盘上跑 `import.ps1`。Docker Desktop 未共享 F 盘，容器挂载该盘得到空目录 | `import.ps1` 增加共享盘预检，不通就明确告诉同学去开共享盘，而不是让 `restore ... failed (exit 1)` 干瞪眼 |

另外在模拟同学流程时又抓出两个必现故障，都出在 `import.ps1`：

- `-Bundle` 原本是必填参数，但文档、`README.txt` 和一键导入脚本都没传它，按文档写会直接报 `missing mandatory parameters: Bundle`。改成可省略，默认取脚本自己所在目录。10-13 那次只跑了 `verify-bundle.ps1`，没真正走过 `import.ps1`，所以一直没暴露。
- `.env` 的落地原本排在 `docker compose stop` 之后。编排里有 `${MYSQL_AUDIT_PASSWORD:?必须通过 .env 提供}` 这类必填变量，没有 `.env` 时连 `compose stop` 都会因为插不出值而退出。改成先落地 `.env` 再停容器。

中文 Windows 上还有两处编码坑，一并修掉：PowerShell 的 `Get-Content` 默认用系统 ANSI 代码页，GBK 双字节解码会把行尾 `0x0A` 吞进前一个双字节字符，`.env` 里的中文注释会让它后面那行整个消失；Python 侧 `Path.read_text()` 不带 `encoding` 时同样按 GBK 读 UTF-8 的 `.env`，直接抛 `UnicodeDecodeError`。现在两边都显式按 UTF-8 读。

### 6.2 重建后的包

U 盘 `F:\` 根目录放两个文件夹加两个文件：

```
F:\
  import.cmd                 一键导入，双击即可
  README.txt                 总说明
  fintech-regime-offline\    离线包（镜像、数据卷、overlay、口令、导入脚本）
  fintech-regime-source\     源码检出，带完整 Git 仓库历史
```

| 检查 | 结果 |
| :--- | :--- |
| 包体积 | 2.75 GB。最大单文件 Flink 镜像 553 MB，FAT32 可放 |
| `manifest.json` 的 22 个压缩包 | 大小与 SHA256 全部一致（manifest created 2026-10-25T16:57:03） |
| 16 个镜像 tar | tar 内 manifest 摘要与本机镜像逐一相同 |
| `machine.env` 与本机 `.env` | 一致（`WEB_PORT=4888`） |
| 随包附带 | Flink jar 6 个，`deploy/seed/realdata` 224 个文件（含修好的质量探针与合并脚本） |
| 数据卷解压往返 6/6 | ClickHouse 27839、MySQL 228、Kafka 451、MinIO 292、Flink checkpoint 7 / savepoint 1 |
| 临时 MySQL（127.0.0.1:3307） | 库内 `regime` 27 张表 |
| 临时 ClickHouse（127.0.0.1:8124） | `ods`/`dwd`/`dws`/`ads` 共 18 张表 |
| U 盘与源目录 | 离线包 257 个文件、源码检出 845 个文件，逐个一致，无缺失无多余 |

### 6.3 按同学模式实跑

不只验包，还在同一台机器上按同学的方式完整走了一遍：包与源码都在 D 盘，用 `D:\fintech-regime-source` 当项目目录，从「全新机器」状态（没有 `.env`、没有容器）开始。第四轮（补齐流式链路后）重跑了一遍，结果如下。

| 步骤 | 结果 |
| :--- | :--- |
| `import.ps1 -Repo D:\fintech-regime-source` | 退出码 0，216.5 秒起栈。共享盘预检两处都通过，`.env` 落地，6 个数据卷还原，16 个镜像载入 |
| 基础设施补齐 | Kafka 4 主题已就绪、MinIO `regime-artifacts regime-raw` 两个桶都在、Flink 作业 `regime-market-bar-ingest` 已提交 |
| 容器 | 13 个服务全 healthy |
| 工作台 | `http://localhost:4888/` 返回 200；`/api/lite-board` 返回 200 |
| `bash bootstrap.sh verify`（同学第 6 步） | 退出码 0，**全部 13 项通过**。流式链路三行全绿：Kafka 主题 ✓ / MinIO 桶 ✓ / Flink 作业 RUNNING 6/6 ✓ |
| `deploy/audit/check_delivery.sh` | 退出码 0。接口通过 50 失败 0，表存在通过 43 缺表 0，存量有行 11 空表 0 |
| 数据存量抽查 | `ods.market_bar` 7,327,485 / `ods.data_quality_metric` 33 / `dim_calendar` 1,149 / `dim_instrument` 505 / `ods_news` 4,055 / `ods_news_sentiment` 4,055 / `ods_fund_flow_daily` 9,750，全部与源机一致 |

存量那一关原本是不过的：`ods.data_quality_metric` 是空表。查下来是质量探针自己跑不动了 —— 行情从 12 万行涨到 730 万行后，`uniqExact(tuple(symbol, trade_date))` 撑爆 ClickHouse 的 953MB 内存上限，探针整条流水线跑不完；探针写出的 TSV 在 Windows 上又是 CRLF，ClickHouse 的 `TSVWithNames` 不接受行尾的 `\r`，灌库报 Code 117。两处都改完后探针能跑完 33 项实测，灌进去 33 行、4 个维度、6 个 BREACH。

### 6.4 还没解决的

- **`deploy/seed/realdata/` 没有入库。** 这个目录被 `.gitignore` 整目录排除，里面 42 个采集与 ETL 脚本（0.4 MB）因此不在 Git 里，只随离线包的 overlay 分发。评审能从 U 盘拿到这些代码，但从 Git 仓库看不到。要改 `.gitignore` 只排数据、保留脚本。
- **`check_delivery.sh` 不覆盖 MinIO 与 Flink。** 这两块靠 `import.ps1` 的输出与 `bootstrap.sh verify` 人工核对，没有自动门禁。

### 6.5 2026-10-25 第四轮：把流式链路补进交付

这一轮起因是复核 MinIO 桶时发现文档写错了。查下来「桶不存在」只是表象，真实情况比那更糟：**Kafka 4 个主题一个都没有、`regime-artifacts` 桶没建、Flink 作业没在跑**。`verify` 里那句「Kafka 无任何主题」一直在打印，只是没人把它当成阻断项。

于是这一轮把三件事都做成了离线可执行：

| 动作 | 做法 | 为什么这么选 |
| :--- | :--- | :--- |
| 建 4 个 Kafka 主题 | `import.ps1` 里 `docker exec kafka-regime kafka-topics.sh --create` | broker 起来后主题元数据要重新建，分区数按赛题「横向扩展」给 3 |
| 建 `regime-artifacts` 桶 | `docker exec ingestion-worker python` 调镜像里已装的 minio SDK 7.2.x | 原来的 `seed_infra.sh` 是临时 `docker run python + pip install minio`，**离线机上装不了**，建桶必失败 |
| 提交 Flink 作业 | `docker exec flink-jm flink run -d` | jar 在 Git 里（`deploy/flink/jobs/target/market-bar-job.jar`），compose 已挂进 `/opt/flink/jobs`，不需要 Maven |

顺带修掉四个**在 Windows 上必然失效**的脚本。根因是同一个：Git Bash（MSYS2）会把容器内绝对路径 `/opt/...` 改写成 Windows 路径 `/opt/kafka/bin/x.sh` → `C:/Program Files/Git/opt/kafka/bin/x.sh`，`docker exec` 于是报 `no such file or directory`。

| 脚本 | 症状 | 修法 |
| :--- | :--- | :--- |
| `deploy/seed/seed_stream.sh` | 投递失败，但照样打印「已投递 12 条消息」 | 关掉路径转换；并且不再用 `\|\| true` 吞掉退出码，投递失败就报错退出 |
| `deploy/seed/seed_infra.sh` | 4 个主题全部「创建失败」；建桶靠 `pip install` 离线必挂 | 同上加路径转换开关；建桶改走 `ingestion-worker` 里现成的 SDK |
| `deploy/flink/run_job.sh` | 提交作业报 `JAR file does not exist` | 同上 |
| `deploy/flink/run_feature_job.sh` | 同上 | 同上 |

`bootstrap.sh` 早就有这套开关（`case "$(uname -s)"` 判断 MINGW/MSYS/CYGWIN），这次是按它的写法补齐其余四个脚本。`run_job.sh` / `run_feature_job.sh` 还修了另一个 Windows 坑：Git Bash 里的 `python3` 指向 WindowsApps 占位程序（执行即退、退出码 49），解析 Flink 的 `jobs/overview` 永远拿不到 jid，于是「检测到同名作业已在运行」形同虚设，重复 `submit` 会起两个同名作业。现在会逐个探测哪个解释器真能用。

链路端到端也验过：在现栈投递 12 条消息（合法 6 + 脏数据 6），6 条合法消息落进 `ods.market_bar`（`source='STREAM_TEST'`），6 条脏数据落进 `ods.market_bar_reject`，命中 6 条不同规则（`BAD_SYMBOL` / `BAD_TRADE_DATE` / `OHLC_INCONSISTENT` / `NEGATIVE_VOLUME` / `AVAILABLE_BEFORE_TRADE_DATE` / `BAD_DATA_CLASS`）。验证完把测试行与死信清掉、主题重建为空，交付态的库保持「只有真实数据」。

投递脚本选的 6 个 `(symbol, trade_date)` 组合与真实行情**零重叠**（实测确认），所以它不会覆盖真实行 —— 这点很重要：`ods.market_bar` 是 `ReplacingMergeTree(ingested_at) ORDER BY (symbol, trade_date)`，同键的流式行会按 `ingested_at` 顶掉真实行。

另外补回了三张被冲掉的 MySQL 表，方法是新增 `deploy/seed/merge_dimension_tables.py`（按主键取暂存快照与现状的并集，同主键以现状为准）：

| 表 | 补之前 | 补之后 |
| :--- | :--- | :--- |
| `regime.dim_calendar` | 61 行（只有 2026-10~11） | 1,149 行 / 764 个交易日，2023-10-09 ~ 2026-11-30 |
| `regime.dim_instrument` | 6 行（只剩 JY 跨资产序列） | 505 行，全部有名称 |
| `regime.ods_news_sentiment` | 1,409 行 | 4,055 行，与 `ods_news` 完全对齐，零孤儿行 |
| `regime.ods_fund_flow_daily` | 0 行 | 9,750 行 |

**不能整跑 `deploy/seed/realdata/load_real_data.sh`**：它先 `DROP PARTITION` 再灌 `stage/` 里的旧快照（`ch_market_bar.tsv` 只有 119,490 行），会把 730 万行真实行情冲掉。合并脚本是只碰这三张 MySQL 表的。
