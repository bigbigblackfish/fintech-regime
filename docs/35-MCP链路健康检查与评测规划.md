# MCP 链路健康检查与评测规划

> 状态：**已落地（P0–P2 全部完成，2026-12-08 执行）** · 规划稿 2026-12-08
> 来源需求：`sch_unstruct` 12-07 四连败（`SSL: UNEXPECTED_EOF_WHILE_READING`，MCP 网关瞬态断连）暴露的观测盲区——故障只能事后从作业记录回溯，链路优先级排序（source-chain）缺少自动健康数据支撑。
> 约束：不用 Windows 计划任务；全部编入应用内调度（ingestion_schedule / ingestion_job / ingestion_runner）。
> 执行记录：探测频率定案为**每周一次**（最小 token 消耗）；表 DDL 落在 `22_mcp_health.sql`；pipeline ENUM 在 06d/13/18/19/20/22 六处同步；新增根 `conftest.py` 统一测试路径；全量 265 passed / 覆盖率 54%；三角色 API 与 markdown 导出验证通过。

---

## 一、目标（四条，对应需求原句）

1. **MCP 链路健康检查任务**：编入应用后台任务调度，周期性主动探测。
2. **评测 MCP 有效性**：可达性、功能性、性能、稳定性四维度，形成可量化健康分。
3. **指导链路优先级顺序**：健康分输出为 source-chain（个股日线取数链）的排序建议。
4. **评测数据记入数据库（新建表）+ 质量报告展示**：明细进 MySQL 新表，质量报告新增 MCP 评测区块。

## 二、现状盘点（设计依据）

| 机制 | 现状 | 与本设计的关系 |
| :--- | :--- | :--- |
| 调度体系 | `ingestion_schedule`（run_at 支持 `HH:MM` 与「每 30 分钟」）→ `SCHEDULE_PIPELINE` 映射 → `tick_schedules` 每 60s 投递 → runner 串行消费 | 新计划 `sch_mcp_health` 直接挂入，零新增调度基础设施 |
| pipeline 枚举 | `packages/core/ingestion.py` `_PIPELINE` frozenset | 需新增 `MCP_HEALTH`（纯加法，不动既有类型） |
| MCP 客户端 | `packages/core/mcp_http_client.py`（JSON-RPC `initialize` 握手 + tool call）；`mcp_config.load_mcp_servers_merged()` 合并 `configs/mcp_servers.json` | probe 执行器复用同一客户端，探测才真实 |
| MCP 服务清单 | 3 个：`http-service-JY`（聚源）、`http-service-gangtise`、`http-service-tinysoft`（同一网关域名） | 评测对象注册到配置文件，加目标不改表 |
| 现有探针 | `source_probe` 表——**手动**触发（web 取数测试），仅个股日线链，每源调一次真实取数 | 本设计是**自动、全 server、轻量**的补充；`source_probe` 保持不动 |
| 失败自动补位 | `HOOK_TRIGGER_PIPELINES`（4 个采集 pipeline 失败 → 自动投 `BACKUP_DAILY`） | 健康记录可为补位决策提供「当时链路状态」证据（P2 联动点） |
| 质量报告 | `build_quality_report()` 读 CH `ods.data_quality_metric` → JSON + Markdown → 前端 `QualityPanel.jsx` | MCP 评测区块并入同一报告出口；评测明细按 §2.5 分工进 **MySQL**（不碰 ClickHouse） |
| 冲突检测 | `schedule_planning.detect_conflicts`：「每 30 分钟」类是 flexible，仅 1 条 soft 总览提示 | 健康检查用 flexible 表达式，天然不产生硬冲突 |

## 三、总体设计

```
ingestion_runner tick（每 60s）
  └─ tick_schedules：sch_mcp_health（每 30 分钟）到点 → enqueue MCP_HEALTH job
       └─ runner 消费 → 执行 deploy/seed/realdata/mcp_health_probe.py --once
            ├─ 读 configs/mcp_health_targets.json（评测目标注册）
            ├─ 逐目标：initialize 握手 + 1 次轻量 tool call（小窗口固定参数）
            ├─ 错误分类（SSL/超时/限流/鉴权/空结果/其他）+ 延迟/行数
            └─ 写 MySQL 新表 mcp_health_probe（明细）+ 顺手清理 30 天前旧行
                 ├─ data-svc：build_quality_report() 增加 mcp_health 聚合段
                 │    ├─ GET /api/v1/quality/report（JSON，已存在，扩段）
                 │    ├─ GET /api/v1/quality/report.md（Markdown，扩段）
                 │    └─ GET /api/v1/quality/mcp-health（新增：明细 + 聚合）
                 ├─ 前端 QualityPanel.jsx：「MCP 链路健康」区块
                 └─ 前端 EquityChainEditor.jsx：健康分排序建议标签（只建议，不自动重排）
```

> **频率定案（2026-12-08 执行时调整，最小化原则）**：MCP 探测消耗网关 token，按**每周一次**执行。
> `run_at='11:00'`（DAILY 保险触发，白天空闲时刻，避开晚间窗口与全部现有计划）；执行器内 **7 天节流**：
> 距上次成功探测不足 7 天时空跑（仅做 30 天清理维护，零 MCP 调用）。
> 不给 `schedule_due` 引入「每周」新语法，最小改动。tool_call 目标默认关闭，首版仅 3 个 initialize 握手（零业务 token）。

## 四、详细设计

### 4.1 新表：`mcp_health_probe`（MySQL，regime 库）

```sql
CREATE TABLE IF NOT EXISTS mcp_health_probe (
  probe_id     BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  server_key   VARCHAR(64)  NOT NULL COMMENT 'MCP server，如 http-service-JY',
  tool_name    VARCHAR(128) NOT NULL COMMENT '被探测工具全名',
  probe_kind   VARCHAR(16)  NOT NULL COMMENT 'initialize / tool_call',
  status       VARCHAR(16)  NOT NULL COMMENT 'OK/SSL_FAIL/TIMEOUT/RATE_LIMIT/AUTH_FAIL/EMPTY_RESULT/ERROR',
  http_status  SMALLINT     NULL COMMENT '网关返回的 HTTP 状态码（拿得到时）',
  elapsed_ms   INT          NOT NULL DEFAULT 0,
  row_count    INT          NULL COMMENT 'tool_call 返回的有效行数（initialize 为 NULL）',
  error_class  VARCHAR(32)  NULL COMMENT '异常类名，如 httpx.ConnectError',
  error_brief  VARCHAR(255) NULL COMMENT '脱敏后的错误摘要（禁止口令/Token）',
  checked_at   DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (probe_id),
  KEY idx_server_time (server_key, checked_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='MCP 链路健康检查明细（30 天滚动保留）';
```

- **容量**：每周 3–6 行 × 30 天保留，百行级；元数据库 640m / buffer pool 192MB 完全安全。
- **保留策略**：probe 脚本每轮收尾 `DELETE FROM mcp_health_probe WHERE checked_at < NOW() - INTERVAL 30 DAY`，不加定时清理组件。
- **评测目标注册**（配置驱动，加目标不改表不改代码）：`configs/mcp_health_targets.json`：

```json
{
  "version": "1",
  "round_interval_hint": "每周（run_at=11:00 每日保险触发，执行器 7 天节流）",
  "throttle_days": 7,
  "timeout": { "initialize_s": 10, "tool_call_s": 15 },
  "targets": [
    { "server_key": "http-service-JY",       "probe_kind": "initialize" },
    { "server_key": "http-service-gangtise", "probe_kind": "initialize" },
    { "server_key": "http-service-tinysoft", "probe_kind": "initialize" },
    { "server_key": "http-service-JY",       "probe_kind": "tool_call", "enabled": false,
      "tool_name": "mcp__http-service-JY__MacroIndustryData",
      "arguments": { "indicators": ["110253785"], "start_offset_days": -7, "end": "today" },
      "expect": { "min_rows": 1 } }
  ]
}
```

> tool_call 目标 `enabled: false` 默认关闭（最小 token 消耗：initialize 握手不调业务工具）；
> 需要功能性探测时置 true。

### 4.2 后台任务：`sch_mcp_health`（应用内调度，无外部计划任务）

| 项 | 设计 | 理由 |
| :--- | :--- | :--- |
| 计划行 | `ingestion_schedule` 新增 `sch_mcp_health`，`run_at='11:00'`，enabled=1 | `schedule_due` 原生支持 HH:MM；11:00 与全部现有计划（08:10/17:30/19:05/19:15/19:25/19:35/21:00）无重叠 |
| pipeline | `SCHEDULE_PIPELINE['sch_mcp_health']='MCP_HEALTH'`；`_PIPELINE` 增补 `MCP_HEALTH` | 纯加法；不入 `HOOK_TRIGGER_PIPELINES`（健康检查失败不触发备链，避免观测者反噬主链） |
| 时长预估 | `DEFAULT_DURATION_SEC['sch_mcp_health']=60` | 3 initialize（+ 可选 tool_call），串行含超时上限 <60s |
| 执行器 | 新脚本 `deploy/seed/realdata/mcp_health_probe.py --once`（仿 collect_*.py 模式：runner 起子进程，trace_id 透传） | 与现有 pipeline 分发模式一致 |
| **每周节流** | 执行器查 `MAX(checked_at) WHERE probe_kind='initialize' AND status='OK'`（按 server 分组取最大），距今 <7 天则空跑（仅 30 天清理，零 MCP 调用） | token 消耗最小化：真实探测每周最多一轮；每日 11:00 的 cron 只是保险触发 |
| 探测语义 | 每目标：①initialize 握手（可达性 + TLS 健康度）；②可选轻量 tool_call（功能性 + 行数，默认关闭） | 12-07 的 SSL 断连发生在 initialize——①就能捕获该类故障，且不消耗业务 token |
| 错误分类 | 复用 `quote_adapters.failure_status` 思路 + `httpx` 异常映射：`ConnectError/SSLError→SSL_FAIL`、`Timeout→TIMEOUT`、`HTTP 429→RATE_LIMIT`、`401/403→AUTH_FAIL`、行数<expect→`EMPTY_RESULT`、其余→`ERROR` | 与既有取数链的状态口径对齐 |
| 失败处理 | 单目标失败不中断本轮（continue），全部探测完统一落库；**无重试退避**（节流仅统计 OK 探测，失败不推进节流时钟，次日保险触发自然复测） | 观测任务要的是真状态，不是「重试出来的状态」 |
| 限流礼貌 | 每轮每 server 最多 1 次 initialize（+1 次可选 tool_call）；串行探测不并发 | 每周 ≤3 次握手调用，对外部网关可忽略 |

### 4.3 有效性评测（健康分）与链路优先级指导

**健康分（每 server，30 天保留窗口内全部探测样本）**：

> 频率定案为每周一次后，24h 窗口会常空；聚合窗口改为**30 天保留期**（每周 1 探测 ≈ 4–5 个样本），
> 成功率与 p90 延迟同窗口计算。节流只统计 `status='OK'` 的成功探测——失败不推进节流时钟，次日保险触发自然复测。

```
score = 0.6 × success_rate(initialize 与 tool_call 合并)
      + 0.4 × latency_score
latency_score = clamp( (15s - p90_elapsed) / (15s - 2s), 0, 1 )   # ≤2s 满，≥15s 零

等级：A ≥ 0.85 · B ≥ 0.70 · C ≥ 0.50 · D < 0.50
```

- 四个维度各落一个可观测字段：可达性（init 成功率）、功能性（tool_call 行数达标率）、性能（p90 延迟）、稳定性（24h 成功率与等级）。
- **指导链路优先级（保守设计，只建议不自动改）**：
  - `EquityChainEditor` 顶部展示「建议顺序」：按健康分降序排列当前链上源，附等级徽标；
  - 连续 24h D 级的源，建议标签标红并给出「停用/后移」提示；
  - **不自动重排** `source_chain_item.sort_no`——瞬态抖动（如 12-07 SSL 一天即愈）不应触发链路变更，人工经 `/efficiency` 式编辑流程确认后生效，符合「最小干预」。

### 4.4 质量报告集成

- **后端**：`build_quality_report()` 新增 `mcp_health` 段：`{servers: [{server_key, status, grade, success_rate_24h, p90_ms, last_checked_at, last_error_brief}]}`；`_report_markdown()` 同步输出「MCP 链路健康」小节。
- **明细端点**：`GET /api/v1/quality/mcp-health` → `{summary, servers, recent_probes}`（SQL 参数化，白名单排序）。
- **前端**：`QualityPanel.jsx` 新增「MCP 链路」区块——表格列：源 / 等级 / 24h 成功率 / p90 延迟 / 最近状态 / 最近探测时间；失败行展开显示 `error_brief`。遵循 `docs/30`/`docs/24` 界面规范：状态用中文 + 等级徽标双通道，空值留白，不加占位数据。
- **报告口径**：MCP 评测属「管道可观测性」，不计入 `ods.data_quality_metric` 的三大维度计数（不动 ClickHouse，不重复入质量探针体系）。

## 五、TODOS（分阶段 · 待执行）

> P0 → P1 → P2 已于 2026-12-08 全部完成（T1–T8）。UI 浏览层验收待人工走查（API 层三角色已验证）。

### P0 · 基础采集链（表 + 执行器 + 调度）✅

- [x] **T1 建表与目标注册**
  - 落地：`deploy/mysql/init/22_mcp_health.sql`（21 号已被 source_chain 占用，编号顺延）+ `configs/mcp_health_targets.json`（首版仅 3 initialize，tool_call 置 enabled=false）。
  - 验收完成：SQL 双跑幂等 ✓；`pipeline` ENUM 扩展 ✓；表结构核对 ✓。
- [x] **T2 probe 执行器**
  - 落地：`packages/core/mcp_http_client.probe_initialize`（纯加法握手探测）+ `packages/core/mcp_health.py`（分类/节流/写表/聚合内聚）+ `deploy/seed/realdata/mcp_health_probe.py --once`。
  - 验收完成：首轮 `--no-throttle` ok=3（JY 1247ms / gangtise 215ms / tinysoft 321ms）；次轮节流 skipped=3 零调用 ✓。
- [x] **T3 调度接入**
  - 落地：`_PIPELINE`、`SCHEDULE_PIPELINE`、`DEFAULT_DURATION_SEC(60)`、计划行 `run_at='11:00'`、`pipeline_task1` dispatch 分支；06d/13/18/19/20 五处 ENUM 同步（守卫测试抓出后补齐）。
  - 验收完成：`plan_schedules` hard 0/soft 0/total 0；真实入队 MCP_HEALTH → SUCCEEDED，message=`mcp_health_probe --once 每周节流探测` ✓（需重启 worker 重载 dispatch）。
- [x] **T4 单测**
  - 落地：`tests/test_mcp_health.py`（10 项）+ 新增根 `conftest.py` 统一注入 packages 路径（Windows PYTHONPATH 失效的解法）。
  - 验收完成：全量 **265 passed / 覆盖率 54%**（红线 ≥30%）✓。

### P1 · 评测与 API ✅

- [x] **T5 健康分聚合**
  - 随 T2 内聚于 `core/mcp_health.aggregate_health`（30 天窗口，见 §4.3 频率定案）；聚合排序不依赖 SQL 顺序。
- [x] **T6 质量报告集成**
  - 落地：`build_quality_report()` 增 `mcp_health` 段（fail-open）；`GET /api/v1/quality/mcp-health`；markdown 导出含「MCP 链路健康」小节。
  - 验收完成：analyst / intern / admin 三角色均拿到 3 server A 级数据；`.md` 导出含三行等级+延迟 ✓。

### P2 · 前端展示与链路建议 ✅

- [x] **T7 质量报告 MCP 区块**
  - 落地：`QualityPanel.jsx` 新增表格区块（等级中文双通道、空值留白、复用现有表格类零新 CSS）。
- [x] **T8 source-chain 排序建议**
  - 落地：`EquityChainEditor.jsx` 顶部「建议顺序」标签，直接读 `/api/v1/quality/mcp-health`（零后端改动，替代原方案的 health_hint 附加）；只建议不自动重排。
  - 验收完成：web 已重建 healthy；建议标签数据源与聚合一致 ✓。

## 六、风险与约束

| 风险/约束 | 应对 |
| :--- | :--- |
| 外部网关限流 | 每轮每 server ≤2 次轻调用、串行探测、失败不重试；288 调用/天对网关可忽略 |
| 观测任务反噬主链 | 不入 `HOOK_TRIGGER_PIPELINES`；单轮 ≤60s；`run_at='11:00'` 与全部现有计划无重叠，worker 串行下即使排队也无碍 |
| 瞬态抖动误导链路调整 | 健康分只做建议标签，`sort_no` 变更仍走人工编辑；D 级须连续 24h 才标红 |
| MySQL 容量 | 30 天滚动清理；月增 <10k 行，远低于 buffer pool 压力线 |
| ClickHouse 容量红线（Code 241） | 全程不新增 CH 查询；聚合走 MySQL |
| 保密红线 | `error_brief` 只存异常摘要，禁止口令/Token/正文；探测参数走配置不含鉴权信息 |
| 不造数 | 探测失败如实记录 `*_FAIL`；前端空窗口留白显示「尚未探测」 |

## 七、关联文档

- `docs/17`（MCP 批次失败时立即执行——备链联动背景）
- `docs/28` §5（ClickHouse 容量红线）、`docs/30`/`docs/24`（界面规范）
- `团队效能采集技能包分析落地文档.md`（外部计划任务的对照——本设计明确排除该路线）
- 12-07 故障档案：`ingestion_job` 20261207-090857/104054/164129/224155 四条 FAILED 记录（SSL UNEXPECTED_EOF_WHILE_READING）
