# ADR-0002 · Flink 作业用 Java 实现，弃 PyFlink

**状态**：已接受（2026-10，实测后定案）
**出处**：金融科技竞赛-技术方案-v2.0.md §3.7

## 背景

流式作业需要在容器内构建与提交。团队主语言是 Python，PyFlink 是首选直觉；但开发机与容器为 arm64/aarch64 架构。

## 决策

Flink 作业（`deploy/flink/jobs/.../MarketBarJob.java`、regime-daily-feature）用 **Java** 编写，构建 classpath 直接取自官方镜像自带的 `flink-dist-1.18.1.jar`（shaded uber jar）。

## 理由（全部为实测结论，非偏好）

**部署链路层：**
- PyPI 上 `pyflink` 仅有占位版本 1.0；Apache 官方仓库的 `cp311-linux_aarch64.whl` 返回 404——aarch64 无可用 wheel。
- 换 Java 后三个直接收益：**不需自建镜像、不需 Maven、不需 Rosetta**；`build.sh` 零外部下载，评审现场断网也能重新构建。

**运行时架构层（语言分治原则：约 97% 的自研代码属于生态最优的 Python，3% 的流式热路径属于运行时最优的 Java，两者仅以 Kafka topic 与表 schema 协作）：**
- **零跨语言进程边界**：PyFlink 是 JVM 算子 + 独立 Python worker 进程，每条消息跨一次进程边界（序列化 + IPC）；纯 Java 全链路留在单个 JVM 内，JIT 对逐条解析、校验与滚动窗口数值循环编译后性能稳定（`FormulaCheck` bench 模式 5,000 次采样可复现 p50/p99）。
- **Flink 原生原语**：keyed state（滚动窗口）、ProcessFunction 定时器（批量刷盘）、状态后端在 Java API 是一等公民；PyFlink 同名 API 生态薄。
- **内存确定性**：低内存编排下作业内存受 `taskmanager.memory.process.size` 约束；Python worker 的 RSS 不受 Flink 内存框架管控。

**边界（如实）：**
- 数值公式本身 Java 无优势（numpy/pandas 同量级）——收益在「热路径无进程边界」，若做离线批算则 Python 更合适。项目正是按此分治：批算宽表 `dws.daily_features` 在 Python，流式日窗 `dws.daily_features_flink` 在 Java。

## 被放弃的替代方案

- **Rosetta + amd64 镜像跑 PyFlink**：可行但引入模拟层性能损失与镜像膨胀。
- **自建 PyFlink 镜像**：维护成本高于换语言。
- **全部统一为 Python**：aarch64 不可行；即使可行，批算部分 Python 合适、流式热路径仍多一层进程边界与内存不确定性。

## 后果

- 正面：构建链路在断网环境可复现（一票否决红线 V1 的兜底能力）。
- 负面：团队需维护少量 Java 代码；Flink 作业与 Python 微服务间以 Kafka/ClickHouse 解耦，无共享代码。
- 附带约束（已入规则）：jar 必须逐文件挂载进 `/opt/flink/lib`，整目录挂载会覆盖 `flink-dist`；`Out.collect()` 不得包在解析 try 内，否则下游故障会被伪装成脏数据写入死信表。
