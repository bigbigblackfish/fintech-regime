# tools/backup —— 全量备份与校验

UI 整体改造这类大动作之前，先在这里取一个可还原的备份点。

## 脚本

| 文件 | 用途 |
| :--- | :--- |
| `backup-all.ps1` | 全量备份：工作区快照 + git bundle + MySQL / ClickHouse / MinIO 导出 + SHA256 清单 |
| `verify-backup.ps1` | 校验备份：按 `MANIFEST.csv` 逐文件比对哈希，抽查数据库导出可还原性 |
| `restore-from-backup.ps1` | **恢复**：复制代码 → 装前端依赖 → 起栈 → 三库回灌 → 逐表校验 |
| `prepare-restore-test.ps1` | 生成影子栈 override（只换命名卷）与恢复副本 |
| `fix-schema-databases.ps1` | 修 `schema.sql` 漏 `CREATE DATABASE` 的问题 |
| `probe-business-apis.ps1` | 登录后逐个探测业务接口，验证还原数据能出真实结论 |

## 跑法

```powershell
# 全量备份（默认输出到 D:\Backup\quant-backup-<时间戳>）
powershell -ExecutionPolicy Bypass -File tools\backup\backup-all.ps1

# 只备份代码与 git，跳过数据库导出（快，约 1 分钟）
powershell -ExecutionPolicy Bypass -File tools\backup\backup-all.ps1 -SkipData

# 指定源与目标
powershell -ExecutionPolicy Bypass -File tools\backup\backup-all.ps1 `
  -SourceRoot C:\ShTech\量化 -BackupRoot D:\Backup

# 校验最近一次备份（逐文件哈希，大备份较慢）
powershell -ExecutionPolicy Bypass -File tools\backup\verify-backup.ps1 -BackupRoot D:\Backup -Latest

# 只统计体积 + 抽查数据库可还原性
powershell -ExecutionPolicy Bypass -File tools\backup\verify-backup.ps1 -BackupRoot D:\Backup -Latest -SkipHashes -SpotCheck

# 恢复到一台干净的机器（完整链路）
powershell -ExecutionPolicy Bypass -File tools\backup\restore-from-backup.ps1 `
  -BackupRoot D:\Backup\quant-ui-backup-2026-11-02-2324 `
  -Workspace  D:\RestoreTest\quant

# 只复校当前栈，不写任何数据
powershell -ExecutionPolicy Bypass -File tools\backup\restore-from-backup.ps1 `
  -BackupRoot D:\Backup\quant-ui-backup-2026-11-02-2324 -VerifyOnly
```

## 恢复链路的实测结论

`restore-from-backup.ps1` 的每一步都在真实环境跑通过（见 `docs/35-备份可恢复性验收报告.md`）：

- 39 张 ClickHouse 表**逐表比对**，失配 0
- 18 个业务接口全部返回还原数据算出的真实结论
- E2E 17 视图全绿（1920×1080 截图集同时产出）

其中两个坑必须知道，否则脚本会误报或直接失败：

1. **ReplacingMergeTree 不能用行数比对。** 备份导出的是合并前的原始 part，
   还原后的表是合并后的结果，20 张 ReplacingMergeTree 里有 5 张排序键重复，
   直接比行数必然不一致。这类表要比**键集合**：
   `SELECT count(), sum(h) FROM (SELECT DISTINCT cityHash64(<排序键>) AS h FROM ...)`
   ——源侧对 `file()`，目标侧对 `<表> FINAL`。
   先 `cityHash64` 再去重是必须的：`ods.market_bar` 的 `symbol` 是
   `LowCardinality(String)`，直接去重的哈希表要约 270MB，会撞穿 953MiB 的服务端预算。

2. **ClickHouse 灌数必须分片 + 停合并。** 整表 INSERT 会把整个 native block
   物化在内存里（`news_corpus` 单 block ~500MB），撞穿 `max_server_memory_usage`；
   按分区写入的表每个分片产生一个新 part，合并线程只有 4 个，
   合并队列会把同样的分片从 0.4 秒拖成几分钟。
   分片起始 100000，失败则 ÷4 重试；灌数期间 `SYSTEM STOP MERGES`。


## 产出结构

```
quant-backup-<yyyy-MM-dd-HHmm>/
├─ source/      工作区全量快照（含 .git、未提交改动、未跟踪文件）
├─ git/         workspace.bundle + uncommitted.patch + status.txt
├─ data/
│  ├─ mysql/    all-databases.sql（mysqldump --all-databases --single-transaction）
│  ├─ clickhouse/<库>/<表>.native + schema.sql
│  ├─ minio/    regime-raw / regime-artifacts 桶镜像
│  └─ runtime-inventory.txt
├─ MANIFEST.csv
├─ BACKUP-DONE.txt
└─ logs/backup.log
```

## 写脚本时必须遵守的三条（本机踩过的坑）

1. **`.ps1` 必须是纯 ASCII，且不要硬编码中文路径。**
   Windows PowerShell 5.1 对无 BOM 的 UTF-8 脚本按 GBK 解析，`C:\ShTech\量化` 会变成
   `C:\ShTech\閲忓寲`，报错信息指向一个根本不存在的路径。
   本仓库的脚本一律用 `$PSScriptRoot` 推导根目录，路径里不出现中文字面量。

2. **不要用 `cmd /c` 拼多层引号。**
   `cmd /c` + `sh -c` + `docker exec` 三层嵌套时，双引号会被逐层吃掉，
   ClickHouse 会报 `Positional options are not supported`。
   能用 `docker exec <容器> <命令>` 直接调就别套 `sh -c`；
   必须用 shell 特性（管道、重定向、环境变量）时，再单独 `sh -c`。

3. **文件落地用容器内生成 + `docker cp`。**
   不要用 PowerShell 的 `>` 重定向接原生命令输出——PS 5.1 会把原生输出按 UTF-16 写盘，
   二进制导出（ClickHouse Native 格式）会直接损坏。

## 数据可还原性的验证方式

```powershell
# ClickHouse：建表 + 灌 Native + 比对哈希
docker exec -i ch-regime clickhouse-client --query "INSERT INTO <库>.<表> FORMAT Native" < data\clickhouse\<库>\<表>.native
docker exec ch-regime clickhouse-client --query "SELECT count() FROM <库>.<表>"

# MySQL：整库回灌
docker exec -i mysql-regime mysql -u root -p'<口令>' < data\mysql\all-databases.sql
```

`verify-backup.ps1 -SpotCheck` 会自动跑一遍这两项。

## 不备份什么，以及为什么

| 内容 | 原因 |
| :--- | :--- |
| Kafka 数据目录（74 MB） | 消费日志与偏移量，由 `deploy/seed/` 种子脚本可重建 |
| Flink checkpoint / savepoint | 运行时状态，重启自动重生成 |
| MySQL binlog | `mysqldump` 只保当前一致快照；需要按时间点恢复得另做 binlog 归档 |
| `.venv-test/`、`.pytest_cache/`、`__pycache__/`、`node_modules/` | 可再生，体积 0.4 GB 起 |

## 安全提醒

备份内含 `.env`（MySQL / ClickHouse / MinIO 口令、JWT secret）与 `docker compose config`
的完整输出。**整个备份目录按机密对待**：不要推到公开仓库、网盘或任何共享位置。
