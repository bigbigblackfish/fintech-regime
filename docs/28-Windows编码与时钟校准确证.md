# Windows 交付运维实证：编码、时钟与 ClickHouse 容量

核对日：2026-10-30。范围：本机 Docker Desktop（WSL2）上的 `fintech-regime` 栈。  
配套代码：`packages/core/universe_batches.py`、`deploy/windows/sync-docker-clock.ps1`、`start-windows.ps1`、`GET /api/v1/ops/clock`、`deploy/seed/realdata/refresh_dwd.py`、`deploy/clickhouse/lowmem.d/lowmem.xml`。

本文登记三类已落地的运维规则（文本编码、容器校时、ClickHouse 内存顶），并说明它们在任务一「真实数据处理」叙事里能摆到哪一步、不宜夸大到哪一步。  
**ClickHouse Code 241 的限额与处理方法以本文 §5 为准。**

---

## 1. 结论摘要

| 项 | 状态 | 一句话 |
| :--- | :--- | :--- |
| UTF-8 BOM 导致质量探针 / JSON 解码失败 | **已完全解决**（案发文件去 BOM + 读取端 `utf-8-sig`） | 失败点在种子清单解码，不是日线行情损坏 |
| Docker / WSL2 休眠后时钟漂移 | **已落地自动校正 + 前端漂移状态** | 拉栈前对齐 UTC epoch；运维页可看浏览器/服务/MySQL 漂移与操作建议 |
| ClickHouse Code 241（总内存超限） | **已按查询形态落地**（禁大表 FINAL；按月 argMax；无入库跳过刷新） | 先改 SQL/流水线，默认不加容器内存 |

---

## 2. UTF-8 BOM 编码问题

### 2.1 现象（可复现链）

1. 数据接入触发 `MCP_UNIVERSE`（个股/指数日线补齐）。
2. 取数、变换、入库可完成；作业摘要出现「部分更新 … / 已更新 …」。
3. 末段执行 `deploy/seed/realdata/quality_probes.py` 时失败：

```text
json.decoder.JSONDecodeError: Unexpected UTF-8 BOM (decode using utf-8-sig): line 1 column 1 (char 0)
```

4. 前端把整次作业标为「失败」，容易误判为「日线解码失败」。

### 2.2 根因

| 层级 | 说明 |
| :--- | :--- |
| 直接原因 | `deploy/seed/realdata/raw/universe_manifest.json` 文件头为 `EF BB BF`（UTF-8 BOM） |
| 触发读写 | `packages/core/universe_batches.py` → `load_manifest()` → `json.loads(path.read_text(encoding="utf-8"))`；`utf-8` **不**吞 BOM |
| 引入方式 | Windows PowerShell 5.x 的 `Set-Content`（无 `-Encoding utf8NoBOM`）改写 JSON/TSV 时默认写带 BOM 的 UTF-8 |
| 非原因 | ClickHouse 行、CSV 行情列、MCP 返回体本身未因 BOM 损坏 |

同批曾带 BOM 的还有 `deploy/seed/realdata/stage/my_instrument.tsv`（TSV，不走 `json.loads`，已一并去 BOM）。

### 2.3 处理规则（落地约束）

1. **种子 / 清单 JSON、TSV 一律无 BOM。** 写入用 Python `Path.write_text(..., encoding="utf-8")` 或 `write_bytes`；PowerShell 若必须改文件，用：

   ```powershell
   [IO.File]::WriteAllText($path, $text, [Text.UTF8Encoding]::new($false))
   ```

2. **读取种子 JSON 一律 `encoding="utf-8-sig"`。** 已改入口：
   - `packages/core/universe_batches.load_manifest`
   - `deploy/seed/realdata/index_meta_loader.load_index_catalog`
   - `deploy/seed/realdata/collect_mcp_universe` 读 `universe_manifest.json`

3. **故障归类：** 质量探针 JSON 解码失败 → 查种子文件 BOM / 编码，不要先怀疑行情库。

4. **验收：**

   ```powershell
   # 文件头不得为 EF BB BF
   Format-Hex deploy\seed\realdata\raw\universe_manifest.json | Select-Object -First 1
   docker exec ingestion-worker python -c "from pathlib import Path; from core.universe_batches import load_manifest; print(bool(load_manifest(Path('/workspace/deploy/seed/realdata/raw/universe_manifest.json'))))"
   ```

### 2.4 解决完备性

| 检查 | 结果 |
| :--- | :--- |
| 案发 `universe_manifest.json` 已无 BOM | 是 |
| `my_instrument.tsv` 已无 BOM | 是 |
| 质量探针读取路径兼容 BOM | 是（`utf-8-sig`） |
| 全仓库每个 `json.loads(read_text(utf-8))` 均已改 | **否**（仅种子清单关键路径）；其余仍按「写入禁 BOM」约束，避免再引入 |

因此：**对本故障链「完全解决」**；对全仓库任意 JSON 文件的 BOM，靠写入规范 + 关键路径防御，不宣称「所有 Python 读文件都免疫」。

---

## 3. 容器时钟校准

### 3.1 现象与误判

- Windows 休眠后，Docker Desktop（`docker-desktop` WSL2 VM）时钟可落后宿主机数分钟～数小时。
- 业务侧用 `Asia/Shanghai` 日历与水位；库内 `DATETIME` 多为 **UTC 墙上时间**。把「本地 +8 显示」和「UTC 存库」直接相减，会误判成「差 8 小时」。

### 3.2 处理规则

| 层级 | 规则 |
| :--- | :--- |
| 比较口径 | 一律比 **UTC epoch**（宿主机 / docker-desktop / 浏览器 `Date.now()` / MySQL `UNIX_TIMESTAMP()`） |
| 拉栈前 | `start-windows.ps1` 调用 `deploy/windows/sync-docker-clock.ps1` |
| 手工 | `powershell -ExecutionPolicy Bypass -File .\deploy\windows\sync-docker-clock.ps1`（可加 `-Force`） |
| 实现 | `wsl -d docker-desktop -u root -- date -u -s @<epoch>`；漂移 ≤ 2s 则跳过 |
| 观测 | 分析师页「数据接入 / 运行日志」顶部时钟条；接口 `GET /api/v1/ops/clock?client_epoch=` |
| 不纳入 | **不要**把校时塞进 `ingestion_schedule`：无改 VM 时钟权限，且时钟已漂时调度自身不可靠 |

业务时区仍由 `INGESTION_TZ` / `ZoneInfo("Asia/Shanghai")` 处理；校时不改 MySQL `default-time-zone`，避免与历史 UTC 天真时间戳语义冲突。

### 3.3 验收

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\windows\sync-docker-clock.ps1
# 期望：漂移 ≤ 2s 或校正后漂移很小
docker exec data-svc python -c "from core import clock_status; import time; print(clock_status.snapshot(client_epoch=time.time())['status'])"
# 期望：ok（需容器内已含 clock_status；data-svc 镜像需含该模块）
```

前端：漂移 &gt; 30s 告警，&gt; 300s 标「需要校时」，并给出上述脚本与 `start-windows.ps1` 建议。

---

## 4. 能否作为赛题「数据处理」实证向评委展示？

### 4.1 适合展示的部分（建议怎么说）

这三项都属于 **任务一真实链路在 Windows 交付环境上的可运维实证**，不是编造行情，而是：

1. **质量门禁可观测：** 作业在入库后仍跑质量探针；编码类故障会 fail-closed 暴露，而不是静默标成功。修复后有明确文件与读取约定，可指路径讲解。
2. **时间语义可核对：** 水位 / 收盘日 / 作业墙钟依赖正确系统时间；提供自动校时、UTC 对齐口径，以及前端漂移状态，避免「休眠后水位错乱」的隐性数据事故。
3. **容量有预算、有降级：** 16GB 机上 ClickHouse 显式 1280m/1000MB 双顶；大表刷新按月聚合而非 FINAL；无新数据不重刷。属于「可重复跑通」而非「无限加内存」。
4. **与赛题红线同向：** 一键启动路径内嵌校时；问题可在本机复现与复验。

答辩时可归在：**数据接入与质量探针、Windows 交付运维、运行可观测** 下各用 30～60 秒指证，不必单独开成「数据科学亮点」。

### 4.2 不适合夸大的部分

| 不宜表述 | 原因 |
| :--- | :--- |
| 「日线解码算法已攻关」 | 实际是种子 JSON 的 BOM，不是 K 线编解码 |
| 「已解决全部编码问题」 | 仅关键读取路径 + 写入规范；其它 `utf-8` 读点仍依赖禁 BOM |
| 「校时证明行情完全正确」 | 校时保证墙钟可信，不替代 MCP/备源覆盖率与退市口径 |
| 「内存优化证明模型更准」 | Code 241 处理的是交付机容量预算，与因子/状态识别精度无关 |
| 用「评委关心…」开场 | 见 `docs/18-答辩静态页表述规范.md`：直接陈述机制与复验步骤 |

### 4.3 建议演示顺序（指屏）

1. 数据接入 → 基础数据：活跃池完成度 vs 「静态备查 · 退市/停更」（覆盖口径）。  
2. 若演示故障课：BOM 报错原文 → 无 BOM 文件头；或 Code 241 → `lowmem.xml` 双顶 + `refresh_dwd` 按月日志。  
3. 运行日志 / 数据接入顶部：时钟条为 ok；可选执行一次 `sync-docker-clock.ps1`。  
4. 一句收束：真实数据处理链路包含 **取数 → 入库 →（有变更时）明细刷新与质量探针 → 水位**；编码、时钟与容量预算是 Windows 上可重复跑通的前置条件。

---

## 5. ClickHouse 容量限制与处理方法（Code 241）

> 落地权威：本节 + `deploy/clickhouse/lowmem.d/lowmem.xml` + `deploy/seed/realdata/refresh_dwd.py` + `pipeline_task1.py`（MCP_UNIVERSE 跳过逻辑）。  
> 编排注释与 `.cursor/rules/running-stack.mdc` 须与本节一致。

### 5.1 现象

数据接入「股票与指数日K」摘要可为「部分更新 5944/5952」同时整单失败：

```text
Code: 241. DB::Exception: Memory limit (total) exceeded: would use 1.14 GiB
(attempt to allocate chunk of … bytes), maximum: 953.67 MiB
OvercommitTracker decision: Query was selected to stop …
```

典型进度文案：`正在刷新日线并做质量检查` → 随即 `finish` 报上述错误。  
**误判：**「磁盘满」「日线解码失败」「要给 ClickHouse 加到 4GB」。  
**正判：**进程总内存硬顶被大查询（多为 `ods.market_bar FINAL`）顶穿。

### 5.2 限额层级（不得只改其中一层）

| 层级 | 配置位置 | 当前值 | 含义 |
| :--- | :--- | ---: | :--- |
| 容器 cgroup | `docker-compose.yml` → `clickhouse.mem_limit` | **1280m** | 超则容器被杀 |
| 进程硬顶 | `deploy/clickhouse/lowmem.d/lowmem.xml` → `max_server_memory_usage` | **1000000000（1000MB）** | 超则拒查询；报错里的 ~953MiB 即此顶在 Overcommit 下的有效值 |
| 标记/解压缓存 | 同 `lowmem.xml` | mark 128MB / uncompressed 96MB / query_cache 64MB | 常驻占用，挤占查询余量 |
| 单查询 | SQL `SETTINGS max_memory_usage=250000000, max_threads=1` | **250MB** | 仅限该查询；**不能**防止 FINAL 把进程总内存顶过 953MiB |

约束关系：**进程硬顶必须低于容器 mem_limit，建议至少留 200MB**（当前 1000 vs 1280）。  
贴源规模量级（2026-10-30 本机）：`ods.market_bar` 约 **750 万行**，解压约 **770MiB**，活跃 parts 过百。

### 5.3 根因

1. `refresh_dwd.py` 旧实现对每个自然月执行  
   `INSERT … SELECT … FROM ods.market_bar FINAL WHERE toYYYYMM(trade_date)=…`。  
   ReplacingMergeTree 的 `FINAL` 在大表上内存峰值远高于「按主键聚合一次」。
2. `MCP_UNIVERSE` 在本轮 **没有新 CSV 入库** 时仍跑全量 DWD 刷新 + 质量探针 → 无收益、高风险。
3. 单查询 `max_memory_usage=250MB` 挡不住进程级 `max_server_memory_usage` 被 FINAL/缓存叠加打穿。

### 5.4 处理方法（按优先级，必须按序）

| 优先级 | 规则 | 落地 |
| :---: | :--- | :--- |
| P0 | **禁止**在全表或「按月重建 DWD」路径对 `ods.market_bar` 使用 `FINAL` | `refresh_dwd.py`：按月 `GROUP BY (symbol, trade_date)` + `argMax(tuple(…), ingested_at)` |
| P0 | 单月刷新：`max_memory_usage=250MB`、`max_threads=1` | 同上 |
| P1 | 刷新前尽力释放 mark/解压缓存 | `SYSTEM DROP MARK CACHE` / `UNCOMPRESSED CACHE`（脚本内，失败可忽略） |
| P1 | `MCP_UNIVERSE` 本轮无新入库（`_warehouse_needs_load` 为假）→ **跳过** `refresh_dwd` 与 `quality_probes` | `pipeline_task1.py`；摘要写明「跳过 refresh_dwd/quality」 |
| P2 | 质量探针等读路径：能不用 FINAL 就不用；全表 `FINAL + GROUP BY` 已证实可撑爆 953MiB | `quality_probes.py` 注释与部分探针已避开；新探针沿用此规则 |
| P3 | **默认不加内存。** 仅当 Desktop 确有余量，且 P0–P2 仍不够时，**同步**上调两层 | `mem_limit` 与 `max_server_memory_usage` 一起改；进程顶 &lt; 容器顶 − 200MB |

**明确不做（除非书面评审改容量方案）：**

- 只把 `mem_limit` 加到 2G/4G 而不改 FINAL；
- 只提高 `max_memory_usage` 而进程硬顶仍 1000MB；
- 在 worker 内对全历史跑 `OPTIMIZE TABLE ods.market_bar FINAL` 当日常刷新。

### 5.5 正确刷新语义（与 docs/20 对齐）

- 贴源 `ods.market_bar`：ReplacingMergeTree，可保留多版本物理行。
- 明细 `dwd.bar_daily`：普通 MergeTree；由 `refresh_dwd.py` **按月**从贴源抄出「每个 (symbol, trade_date) 的最新 ingested_at 行」，交换表后读取侧不必再 FINAL。
- 旁路表校验：`rows == keys == ods_dedup_keys`，否则丢弃 `dwd.bar_daily_next` 并失败，不交换。

### 5.6 验收

```bash
# 1) 全量按月刷新（有入库或手工运维时）
docker exec ingestion-worker python /workspace/deploy/seed/realdata/refresh_dwd.py
# 期望：逐月 [refresh_dwd] bars month=YYYYMM；最终 rows 与贴源去重主键一致；无 Code 241

# 2) 无新仓库 CSV 的 MCP_UNIVERSE：作业摘要应含「跳过 refresh_dwd/quality」或「本轮无新入库」

# 3) 热路径守卫（禁 FROM ods.market_bar FINAL）
PYTHONPATH=deploy/seed/realdata python -m pytest tests/test_ch_capacity_guard.py -q
```

本机复验（2026-10-30）：`refresh_dwd.py` 约 14s 完成，`dwd.bar_daily` **7 439 429** 行与贴源去重主键一致，无 Code 241。

### 5.7 高风险脚本审计（2026-10-30 二次加固）

| 风险级 | 脚本 / 入口 | 原问题 | 处置 |
| :---: | :--- | :--- | :--- |
| **P0** | `promote_backup.py` | `LEFT JOIN` 右表拉全量 `market_bar` 键 → `FillingRightJoinSide` ~640MB → 241 | 仅对影子候选键做 `LEFT ANTI JOIN` + 250MB SETTINGS |
| **P0** | `pipeline_task1.sync_watermarks` | 多处 `ods.market_bar FINAL` | 去 FINAL；跨资产用 `GROUP BY` 去重计数 |
| **P0** | `refresh_dwd.py` | 按月 FINAL 重建 | 已改为按月 `argMax`（§5.4） |
| **P0** | `quality_probes.py` | 完整性/一致性仍 `market_bar FINAL` | 改为无 FINAL 扫物理行；宏观去重用 `GROUP BY` |
| **P1** | `data-svc` `timeseries-summary` | 运行概览 `market_bar FINAL` | 改读 `dwd.bar_daily` + 250MB SETTINGS；2026-11-01 再改为读 `dws.bar_symbol_span` |
| **P1** | `data-svc` `base-catalog` | 基础数据页对 `dwd.bar_daily` 三次全表聚合，进程近 953MiB 时 Code 241，整接口 503 | 读 `dws.bar_symbol_span`（按月汇总）；各数据源失败互不影响 |
| **P1** | `rebuild_market_breadth.py` | EQUITY 全历史 FINAL 拉回 | 改读 `dwd.bar_daily` |
| **P1** | `load_crossasset_bars.py` | 入库后 `FINAL` 计数 | `GROUP BY` 去重计数 |
| **P1** | `extract_model_data.py` | 导出个股/指数用 FINAL | 一律读 `dwd.bar_daily` |
| **P2** | `import_sqlite_market_bar.py` | 点查用 FINAL | `argMax(..., ingested_at)` 点查 |
| **低** | `ads.*` / `ods.market_breadth` FINAL | 小表或带 `model_version` | 暂保留；新代码优先 `argMax` |
| **运维** | `bootstrap.sh` STREAM FINAL | 一次性验收 | 勿作日常刷新 |

守卫清单与常量：`deploy/seed/realdata/ch_capacity.py`；单测 `tests/test_ch_capacity_guard.py`。

**宏观更新失败链：** BaseData「备链路补缺」跑 `BACKUP_DAILY` → `backup_runner` 七步；宏观本身可成功，但 equity 的 `promote_backup` 若 OOM 会把整轮标失败。修 promote 后该链应能过。

---

## 6. 相关路径速查

| 用途 | 路径 |
| :--- | :--- |
| 清单读取 | `packages/core/universe_batches.py` → `load_manifest` |
| 质量探针 | `deploy/seed/realdata/quality_probes.py` |
| DWD 刷新（无 FINAL） | `deploy/seed/realdata/refresh_dwd.py` |
| CH 容量约定 / 守卫 | `deploy/seed/realdata/ch_capacity.py`、`tests/test_ch_capacity_guard.py` |
| 种子清单 | `deploy/seed/realdata/raw/universe_manifest.json` |
| CH 低内存配置 | `deploy/clickhouse/lowmem.d/lowmem.xml` |
| 校时脚本 | `deploy/windows/sync-docker-clock.ps1` |
| 拉栈挂钩 | `start-windows.ps1` |
| 时钟 API | `GET /api/v1/ops/clock`（`packages/core/clock_status.py`） |
| 前端状态条 | `services/web/src/ClockStatusBanner.jsx` |
| 栈约定 | `.cursor/rules/running-stack.mdc`（休眠后校时一句） |

---

## 7. 变更记录

| 日期 | 内容 |
| :--- | :--- |
| 2026-10-30 | 登记 BOM 根因与 `utf-8-sig` 规则；登记校时脚本/前端/API；写明答辩可用边界 |
| 2026-10-30 | 登记 CH Code 241：禁大表 FINAL、按月 argMax、无入库跳过刷新；刷新脚本已复验通过 |
| 2026-10-30 | §5 升格为容量限制权威条目（限额表、P0–P3、禁止项、验收）；回写 docs/20、目录说明 |
| 2026-10-30 | §5.7 高风险脚本审计：promote JOIN、watermarks、quality、概览、breadth、跨资产、导出；热路径守卫单测 |
| 2026-11-01 | 基础数据页 Code 241：清单与概览改读 `dws.bar_symbol_span`，按月汇总；单块失败不再整页 503 |
