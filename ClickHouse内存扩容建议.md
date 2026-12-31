# ClickHouse 内存超限（MEMORY_LIMIT_EXCEEDED）扩容建议

> 场景：Windows 本机 / Docker Desktop(WSL2) / docker-compose.yml
> 报错：ClickHouse 抛 `MEMORY_LIMIT_EXCEEDED` / `Cannot reserve ... OvercommitTracker`
> 核验日期：2026-11-07
> 机器：32 核 / 31.6GB 物理内存 / C 盘剩余 100.5GB / Docker 虚拟磁盘 41.24GB

---

## 一、现状

### 1.1 当前 ClickHouse 资源边界

| 项目 | 当前值 | 位置 |
| :--- | :--- | :--- |
| 容器 mem_limit | **1280m** | docker-compose.yml `clickhouse.mem_limit` |
| 容器 mem_reservation | 896m | docker-compose.yml |
| `max_server_memory_usage` | **1000MB**（1,000,000,000 B） | deploy/clickhouse/lowmem.d/lowmem.xml |
| mark_cache_size | 48MB | lowmem.xml |
| uncompressed_cache_size | 32MB | lowmem.xml |
| query_cache_size | 16MB | lowmem.xml |
| max_threads（用户级） | 2 | lowmem.xml `<profiles><default>` |
| max_concurrent_queries | 16 | lowmem.xml |

### 1.2 历史记录（来自 lowmem.xml 注释，2026-10-06）

接入真实行情后单表 119,490 行 × 17 列，批量 INSERT 的瞬时解析峰值把常驻内存顶到 623MB/700MB，
第三张表起必抛 `MEMORY_LIMIT_EXCEEDED`（667.57MiB 上限被 OvercommitTracker 拒绝）。
当时把上限抬到 1000MB 并配套三项缓解（SYSTEM DROP CACHE / 分片 INSERT / DROP PARTITION）。

**本次报错说明 1000MB 上限在当前数据量与查询场景下仍然不够。**

### 1.3 内存账本（谁吃掉了内存）

| 占用项 | 说明 | 量级 |
| :--- | :--- | :--- |
| 查询执行内存 | 宽表扫描、跨表 JOIN、聚合（列存按块解压） | 单查询可达数百 MB |
| 批量 INSERT 解析 | `max_insert_block_size=10000` 每块全列物化 | 瞬时峰值明显 |
| MergeTree 后台合并 | 分区合并时读写两套数据 | 数百 MB |
| mark / 解压 / 查询缓存 | 各 cache 常驻 | 96MB |
| OvercommitTracker 缓冲 | 服务器预留的"拒绝查询"保护带 | ~100MB+ |

---

## 二、扩容方案（建议按序执行）

### 方案 A：扩大服务器内存上限（治本，必做）

**目标**：把 `max_server_memory_usage` 从 1000MB 提到 **1.5GB**，容器 mem_limit 提到 **2048m**，
让"服务器上限 = cgroup 限额的 ~75%"（当前 1000MB 占 1280m 的 78%，几乎无缓冲，一查就炸）。

1. **改 `docker-compose.yml`**：

```yaml
clickhouse:
  ...
  mem_limit: 2048m          # 1280m → 2048m
  mem_reservation: 1536m    # 896m → 1536m
```

2. **改 `deploy/clickhouse/lowmem.d/lowmem.xml`**：

```xml
<!-- 服务器内存硬上限：2048MiB × 75% ≈ 1.5GB，留 500MB 给系统/合并/缓存 -->
<max_server_memory_usage>1572864000</max_server_memory_usage>

<!-- 缓存按比例上调（1.5GB 下可放宽） -->
<mark_cache_size>67108864</mark_cache_size>            <!-- 48MB → 64MB -->
<uncompressed_cache_size>50331648</uncompressed_cache_size>  <!-- 32MB → 48MB -->
<query_cache_size>33554432</query_cache_size>          <!-- 16MB → 32MB -->

<!-- 32 核机器查询并行可放开 -->
<users>
  <profiles>
    <default>
      <max_threads>4</max_threads>        <!-- 2 → 4 -->
      <max_concurrent_queries>32</max_concurrent_queries>  <!-- 16 → 32 -->
    </default>
  </profiles>
</users>
```

> 若物理内存腾不出更多给 Docker，可选保守档：mem_limit 1792m + max_server_memory_usage 1.3GB（1363148800 B）。

### 方案 B：查询/写入护栏（防止单条语句击穿，必做）

内存超限的根本是"单次操作内存不受控"。在用户 profile 加护栏，把大查询**溢写磁盘**而不是 OOM：

```xml
<users>
  <profiles>
    <default>
      <!-- 单查询内存上限：服务器上限的 2/3 -->
      <max_memory_usage>1048576000</max_memory_usage>           <!-- 1GB -->

      <!-- 全部并发查询共享上限：服务器上限的 3/4 -->
      <max_memory_usage_for_all_queries>1174405120</max_memory_usage_for_all_queries>

      <!-- 聚合/排序超过 512MB 溢写临时磁盘，避免内存峰值 -->
      <max_bytes_before_external_group_by>536870912</max_bytes_before_external_group_by>
      <max_bytes_before_external_sort>536870912</max_bytes_before_external_sort>

      <!-- 批量 INSERT 单块内存上限 -->
      <max_memory_usage_for_insert>268435456</max_memory_usage_for_insert>  <!-- 256MB -->
    </default>
  </profiles>
</users>
```

> ⚠️ **2026-11-07 实测修正**：`max_memory_usage_for_insert` 与 `max_concurrent_queries` 并非 ClickHouse 24.3 用户级设置
> （配置后启动报 Code 115 `UNKNOWN_SETTING`），已从实际配置中移除。
> 用户级护栏必须放在 `/etc/clickhouse-server/users.d/`（`config.d` 不加载 `<users>` 段），且**不能带 `<users>` 包装**，
> 只写 `<profiles>`。最终生效项见《Docker维护文档.md》变更记录。

> 需要 ClickHouse 侧有临时磁盘可写（容器 `/var/lib/clickhouse/tmp`，默认有；磁盘 41.24GB 余量充足）。

### 方案 C：Docker 层资源（前提是物理内存腾得出）

本机 31.6GB 物理内存、当前可用 8.5GB。Docker Desktop 默认只给 WSL2 一小部分内存。

1. Docker Desktop → **Settings → Resources → Memory**：调到 **8GB**（当前如果低于此值）。
2. 若想更大：同时调 Windows 侧 `.wslconfig`（用户目录下新建）：

```ini
[wsl2]
memory=10GB
processors=8
```

3. 改完 **重启 Docker Desktop** 生效（`docker desktop restart` 或重启应用）。

> ⚠️ 可用内存只有 8.5GB 时不要盲目调大 Docker——留 2–4GB 给 Windows 本身。建议先清场（关浏览器/IDE 多余窗口）再扩。

### 方案 D：数据层减负（可选，降低稳态占用）

- 定期 `OPTIMIZE TABLE ... FINAL`（触发分区合并，减少碎片）。
- 查询只取需要的列，避免 `SELECT *` 宽表全扫。
- 检查各分区占用：`SELECT database, table, partition, formatReadableSize(sum(bytes)) FROM system.parts GROUP BY 1,2,3;`
- TTL 已配 6 年，数据 <100MB 量级，磁盘不是瓶颈，可不动。

---

## 三、操作步骤（合并执行）

```bash
# 1. 停 ClickHouse
docker compose stop clickhouse

# 2. 备份 lowmem.xml 与 compose（改前留底）
Copy-Item deploy/clickhouse/lowmem.d/lowmem.xml lowmem.xml.bak
Copy-Item docker-compose.yml docker-compose.yml.bak

# 3. 按方案 A/B 修改 lowmem.xml；按方案 A 修改 docker-compose.yml 的 mem_limit

# 4. 重建容器（mem_limit 属于创建时参数，必须 recreate 才生效）
docker compose up -d clickhouse

# 5. 验证内存账本
docker stats --no-stream clickhouse
docker exec -i ch-regime clickhouse-client --user "$CH_USER" --password "$CH_PASSWORD" \
  -q "SELECT formatReadableSize(value) FROM system.asynchronous_metrics WHERE metric='MemoryTracking';"
```

> `docker compose up -d clickhouse` 会因 compose 文件变化自动 recreate；若未变化可先 `docker compose stop clickhouse && docker compose up -d clickhouse`。

---

## 四、验证清单

| 检查项 | 命令 | 预期 |
| :--- | :--- | :--- |
| 服务器内存上限生效 | `SELECT value FROM system.server_settings WHERE name='max_server_memory_usage';` | 1572864000 |
| 查询护栏生效 | `SELECT value FROM system.settings WHERE name='max_memory_usage';` | 1048576000 |
| 容器内存不越线 | `docker stats clickhouse` | 峰值 < 1.6GB，不 OOM |
| 复测原报错查询/写入 | 重跑之前触发报错的 SQL | 不再抛 MEMORY_LIMIT_EXCEEDED |
| 长时间稳定 | 观察 30 分钟 + 一次全量灌库 | 无重启、无拒绝 |

---

## 五、风险与回滚

| 风险 | 说明 | 对策 |
| :--- | :--- | :--- |
| 内存调大后宿主不足 | WSL2 与 Windows 抢内存导致卡顿 | 先确认可用内存 > 8GB 再执行方案 C |
| max_threads 调大 | 查询并发内存峰值上升 | 配合方案 B 的 max_memory_usage 护栏 |
| 溢写磁盘增加 IO | 大聚合/sort 走临时盘 | 数据量 <100MB，影响可忽略 |
| 配置语法错误 | ClickHouse 启动即退 | 改前备份；启动后立即 `docker compose ps` 确认 healthy |

**回滚**：`Copy-Item lowmem.xml.bak ... / Copy-Item docker-compose.yml.bak ...` 还原后 `docker compose up -d clickhouse`。

---

## 六、结论

| 项 | 建议值 |
| :--- | :--- |
| 容器 mem_limit | 1280m → **2048m** |
| max_server_memory_usage | 1000MB → **1.5GB（1572864000 B）** |
| 单查询护栏 | **1GB**（`max_memory_usage`） |
| 溢写磁盘阈值 | 聚合/排序 **512MB** |
| Docker Desktop 内存 | 建议调至 **8GB**（前提：宿主可用内存 > 8GB） |

按方案 A+B 即可根治当前报错；方案 C 仅在宿主内存充裕时执行。
