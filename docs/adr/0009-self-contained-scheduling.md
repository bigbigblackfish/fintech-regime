# ADR-0009 · 调度自包含于编排与应用，弃宿主系统级调度

**状态**：已接受（2026-12 定案，已入 AGENTS.md §0-7 红线）
**出处**：AGENTS.md §0 第 7 条、§1 调度条款；packages/core/ingestion.py、mcp_scheduler

## 背景

周期任务（数据采集、水位同步、质量探针、备链补数）需要定时触发。可选方案：宿主机 Windows 计划任务 / cron，或应用内调度。交付形态是 docker-compose 一键拉起的自包含系统——评审环境无宿主配置权。

## 决策

1. **资源调配与周期任务全部在编排和应用内自管**：禁止引入 Windows 计划任务、宿主 cron 等系统级常驻调度。一次性临时任务用后即删，不在此限。
2. 周期性需求统一登记在 MySQL `ingestion_schedule`（`HH:MM` 或「每 30 分钟」），由常驻 `ingestion_runner` 消费执行。
3. pipeline 在 `packages/core/ingestion.py` 的 `_PIPELINE` 与 `mcp_scheduler.SCHEDULE_PIPELINE` 登记后自动可调度；时长预估同步 `schedule_planning.DEFAULT_DURATION_SEC`，`detect_conflicts` 负责错峰（避免作业并发争抢低内存 ClickHouse）。
4. 一次性诊断优先在会话内即时执行；不便即时执行的用一次性计划任务兜底。
5. 资源边界（`mem_limit` / `cpus`）只写 compose，不依赖宿主调优。

## 理由

- **可移植性**：`docker compose up -d` 之后系统完整自治，任何评审/教学环境零宿主配置。
- **可观测**：调度计划是库表，可查询、可在页面管理；宿主 cron 对评委是黑盒。
- **错峰可控**：集中登记才能统一做时长预估与冲突检测。

## 被放弃的替代方案

- **宿主 cron / 计划任务**：破坏自包含红线，环境迁移即失效。
- **每服务内置 scheduler 线程**：多服务各自为政，错峰无从谈起。

## 后果

- 正面：调度即数据，可审计可演示；环境零依赖。
- 负面：新增周期任务必须走登记流程（已固化在规则），不能随手写个脚本挂 cron。
