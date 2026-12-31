# Docker 维护文档（Windows 本机）

> 适用环境：Windows 本机 / Docker Desktop(WSL2) / `docker-compose.yml`
> 首次建立：2026-11-07

---

## 一、环境基线

| 项 | 值 |
| :--- | :--- |
| 操作系统 | Windows（x64） |
| CPU | 32 核 |
| 物理内存 | 31.6 GB（日常可用约 8.5 GB） |
| C 盘可用 | 100.5 GB |
| Docker 虚拟磁盘 | `C:\Users\MR\AppData\Local\Docker\wsl\disk\docker_data.vhdx` ≈ 41.2 GB |
| 编排文件 | `docker-compose.yml`（full 模式引用同一份定义） |

## 二、常用维护命令

```powershell
docker compose up -d                    # 启动全部
docker compose up -d clickhouse         # 只启/重建 ClickHouse
docker compose ps                       # 健康状态
docker stats --no-stream                # 实时资源
docker compose logs clickhouse --tail 100
docker system prune -a --volumes        # 清理悬空镜像与卷（慎用，会删数据卷）
```

## 三、容量基准（2026-11-07 实测口径）

| 服务 | mem_limit | 稳态占用 | 备注 |
| :--- | ---: | ---: | :--- |
| clickhouse | 2048m（2026-11-07 由 1280m 上调） | ~937MB | 全量灌库+合并峰值 ~1.6GB |
| mysql | — | — | 元数据三表 |
| kafka / flink / minio / redis | 见 compose | — | 按 compose 现值 |

> 内存哲学：所有服务 MUST 设 `mem_limit`。Docker Desktop Linux VM 内无 cgroup 之外的兜底，
> 任一服务膨胀会拖垮其余全部。详情见《容器清单与容量分析.md》。

## 四、变更记录

### 2026-11-07 · ClickHouse 内存扩容（任务一行情全量索引 MEMORY_LIMIT_EXCEEDED）

**问题**：任务一行情全量索引时 ClickHouse 抛 `MEMORY_LIMIT_EXCEEDED`（OvercommitTracker 拒绝）。
`max_server_memory_usage=1000MB` 占容器 `mem_limit 1280m` 的 78%，无缓冲，查询/合并一波动即被拒。

**改动**：

| 文件 | 参数 | 旧值 | 新值 |
| :--- | :--- | :--- | :--- |
| docker-compose.yml | clickhouse.mem_limit | 1280m | **2048m** |
| docker-compose.yml | clickhouse.mem_reservation | 896m | **1536m** |
| docker-compose.yml | clickhouse.cpus | 1.5 | **2.0** |
| lowmem.xml | max_server_memory_usage | 1000MB | **1500MB** |
| lowmem.xml | mark_cache_size | 48MB | 64MB |
| lowmem.xml | uncompressed_cache_size | 32MB | 48MB |
| lowmem.xml | query_cache_size | 16MB | 32MB |
| users.xml（新增挂载） | max_threads | 2（未生效） | **4** |
| users.xml（新增挂载） | max_memory_usage（新增） | — | 1GB（单查询护栏） |
| users.xml（新增挂载） | max_memory_usage_for_all_queries（新增） | — | 1.125GB |
| users.xml（新增挂载） | max_bytes_before_external_group_by（新增） | — | 512MB（溢写磁盘） |
| users.xml（新增挂载） | max_bytes_before_external_sort（新增） | — | 512MB（溢写磁盘） |

> 📌 **实测修正（2026-11-07 验证时发现）**：
> 1. 用户级配置（max_threads / 护栏）**必须放 `users.d`**，`config.d` 中的 `<users>` 段不会被加载；
>    compose 新增挂载 `deploy/clickhouse/lowmem.d/users.xml` → `/etc/clickhouse-server/users.d/regime-users.xml`。
> 2. users.d 文件**不能带 `<users>` 包装**（会被当作用户解析，Code 36），只写 `<profiles>`。
> 3. `max_concurrent_queries`、`max_memory_usage_for_insert` 非 ClickHouse 24.3 用户级设置，已移除（否则启动失败 Code 115）。

**应用命令**（mem_limit 是创建时参数，必须 recreate 生效；lowmem.xml/users.xml 为只读挂载，重建时加载）：

```powershell
Copy-Item docker-compose.yml docker-compose.yml.bak
Copy-Item deploy/clickhouse/lowmem.d/lowmem.xml lowmem.xml.bak
docker compose config --quiet
docker compose up -d clickhouse
docker compose ps clickhouse
# 验证：max_server_memory_usage 应为 1572864000
docker exec -i ch-regime clickhouse-client --user "$env:CH_USER" --password "$env:CH_PASSWORD" -q "SELECT name, value FROM system.server_settings WHERE name='max_server_memory_usage'"
```

**回滚**：还原两个 .bak 后 `docker compose up -d clickhouse`。

**关联文档**：《ClickHouse内存扩容建议.md》（完整分析与验证清单）。

## 五、宿主机端口与 Windows 保留段（2026-11-16 事故与修复）

### 5.1 现象

2026-11-15 22:40 全栈被停掉后一直没起来。表面看是「Docker 挂了」，实际是两个独立问题叠加：

1. **宿主机端口落在 Windows 保留段内，容器根本起不来**
   Hyper-V/WSL2 会动态预留一段 TCP 端口，落在段内的端口**没人占用也绑不上**，
   docker 直接报 `ports are not available ... forbidden by its access permissions`。
   本机实测保留段：

   ```
   netsh interface ipv4 show excludedportrange protocol=tcp
     3336        3336
     8589        8688
     8766        8865
     8866        8965
     8979        9078
     9092        9191
   ```

   compose 原先写死的 `9000`（ClickHouse native）、`9001`/`9002`（MinIO）、
   `9092`（Kafka）**全部在段内**。`8123`/`8001`-`8004`/`8081`/`3306`/`6379`/`4888` 侥幸在外。

   > 保留区**随重启移动**，所以写死一个端口迟早再炸一次。

2. **`start-windows.ps1` 的执行顺序把栈留在了下线状态**
   原顺序是 `compose down` → 端口校验 → `compose up -d`。
   端口校验一旦抛错，脚本在 `down` 之后、`up` 之前退出，**全栈就永久停在「已下线」**，
   第二天没人拉起来，直到本次核验才发现。

### 5.2 修复

| 层 | 改动 |
| :--- | :--- |
| `docker-compose.yml` | 5 个宿主机端口改为 `${XXX_PORT:-默认值}`，容器内端口不变 |
| `.env` / `.env.example` | 新增 `CH_HTTP_PORT` / `CH_NATIVE_PORT` / `KAFKA_PORT` / `MINIO_CONSOLE_PORT` / `MINIO_API_PORT` |
| `deploy/offline/lib-windows.ps1` | 新增 `Resolve-PortsInEnv`：绑不上就换候选端口并回写 `.env` |
| `start-windows.ps1` | **端口解析挪到 `compose down` 之前**；启动后追加宿主机端口可达性核对 |
| `bootstrap.sh` | 新增 `resolve_host_ports`，`up()` 之前实测并改写 `.env` |

当前 `.env` 实际值（2026-11-16 实测可绑定）：

| 键 | 值 | 容器内 | 用途 |
| :--- | ---: | ---: | :--- |
| `WEB_PORT` | 4888 | 5173 | 工作台 |
| `CH_HTTP_PORT` | **18123** | 8123 | ClickHouse HTTP |
| `CH_NATIVE_PORT` | 19000 | 9000 | ClickHouse native |
| `KAFKA_PORT` | 19092 | 9092 | Kafka broker |
| `MINIO_CONSOLE_PORT` | 19001 | 9001 | MinIO 控制台 |
| `MINIO_API_PORT` | 19002 | 9000 | MinIO S3 API |

> ⚠️ `CH_HTTP_PORT` 为什么不是惯用的 8123：
> **本机的 OpenCode 常驻占用 8123**（`Get-NetTCPConnection -LocalPort 8123` 可确认），
> 而 ClickHouse 的 HTTP 端口恰好也常用 8123，两者必然撞车。
> 启动脚本因此把 ClickHouse HTTP 自动迁到了 18123。
> **不要手工改回 8123**，除非先停掉 OpenCode。
> 端口每次启动都会重算，若某天 18123 也被占，会自动顺延到 18123→8123→28123 里的下一个可用值。

> ⚠️ 容器间通信**不受影响**：compose 网络内一律用服务名 + 容器内端口
> （`clickhouse:8123`、`kafka:9092`、`minio:9000`）。
> 只有宿主机侧要用到 Kafka/MinIO 时才需要关心上表的宿主机端口。
> `docker exec kafka-regime ... --bootstrap-server localhost:9092` 这类
> **在容器内**连的写法，也不受宿主机端口改动影响。
>
> 宿主机直跑的脚本（`deploy/seed/realdata/*.py`、`dbq.sh` 等）已改为从 `.env`
> 读端口（`CH_HTTP_PORT` / `MINIO_API_PORT`），不要再写死 `8123` / `9002`。

### 5.3 手动排查

```powershell
# 1) 看当前保留段
netsh interface ipv4 show excludedportrange protocol=tcp

# 2) 看某个端口到底能不能绑（PowerShell）
$l = New-Object System.Net.Sockets.TcpListener ([System.Net.IPAddress]::Any), 9092
try { $l.Server.ExclusiveAddressUse = $true; $l.Start(); "9092 可绑定" } catch { "9092 绑不上：$($_.Exception.Message)" } finally { $l.Stop() }

# 3) 看 compose 实际解析出来的端口
docker compose config --format json | ConvertFrom-Json | % { $_.services.PSObject.Properties } | % { "$($_.Name): $(($_.Value.ports | % { "$($_.published)->$($_.target)" }) -join ', ')" }
```

### 5.4 WSL2 资源上限（`.wslconfig`）

本机原先没有 `.wslconfig`，走的是默认值：虚拟机内存 = 物理内存的 50%（15.4GB）、
交换区 4GB、swap 文件落在 `%TEMP%`（系统清理临时目录时可能删掉正在用的 swap 文件）。

已写入 `C:\Users\MR\.wslconfig`：

```ini
[wsl2]
memory=16GB
swap=8GB
swapFile=C:\\Users\\MR\\AppData\\Local\\wsl\\wsl-swap.vhdx

[experimental]
autoMemoryReclaim=gradual
```

改完必须 `wsl --shutdown` 才生效（会一并停掉 Docker Desktop 的虚拟机，需重开 Docker Desktop）。

### 5.5 另一处独立故障：线上库 ENUM 缺 `DAILY_REPORT`

`ingestion_job.pipeline` 是 ENUM。仓库迁移脚本 `deploy/mysql/init/20_daily_report.sql`
已把 `DAILY_REPORT` 追加进枚举，但**线上库没执行这条迁移**，
缺口扫描补投 `sch_daily_report` 时撞上：

```
(1265, "Data truncated for column 'pipeline' at row 1")
```

MySQL 1265 = 枚举取值不在列表内（若是字符串超长会是 1406）。
后果：缺口扫描每 60 秒失败一次 → **缺口自愈完全失效**，数据缺口永远补不上。

已对线上库补执行该迁移（幂等，可重复跑）：

```powershell
# 注意：SQL 文件带 BOM，必须先转成 UTF-8 无 BOM，否则 mysql 客户端报语法错误
$text = [System.IO.File]::ReadAllText('deploy\mysql\init\20_daily_report.sql').TrimStart([char]0xFEFF)
[System.IO.File]::WriteAllText("$env:TEMP\ch20.sql", $text, (New-Object System.Text.UTF8Encoding($false)))
docker cp "$env:TEMP\ch20.sql" mysql-regime:/tmp/20.sql
docker exec -e "MYSQL_PWD=$env:MYSQL_PASSWORD" mysql-regime sh -c "mysql -u '$env:MYSQL_USER' regime --default-character-set=utf8mb4 < /tmp/20.sql"
```

> 📌 **库结构漂移是常态**：init 目录下的 `.sql` 只在数据卷为空时执行一次，
> 后续新增的迁移脚本不会自动跑。新增枚举值/表结构时，
> 必须同时确认「线上库」和「仓库里的 init 脚本」两边一致。

## 六、相关文档

- 《ClickHouse内存扩容建议.md》——本次扩容完整方案、验证清单、风险与回滚
- 《容器清单与容量分析.md》——历史（macOS 16GB 机器）容量分析
- 《环境核验报告.md》——部署环境核验
