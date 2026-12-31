#!/bin/bash
# ============================================================
# Kafka 主题首启初始化（compose kafka-init 一次性容器）
# 幂等：已存在则跳过。日常 docker compose up 重跑本脚本只会做存在性检查。
# 逻辑取自 deploy/seed/seed_infra.sh，仅把目标从 localhost 改为服务名。
# 分区数按赛题「横向扩展」要求给到 3；replication=1 为单节点 KRaft 的必然结果。
# ============================================================
set -euo pipefail

BS="${KAFKA_BOOTSTRAP:-kafka:9092}"

create_topic() {
  local name="$1" parts="$2"
  if /opt/kafka/bin/kafka-topics.sh --bootstrap-server "$BS" \
       --describe --topic "$name" >/dev/null 2>&1; then
    echo "[kafka-init] $name 已存在，跳过"
  else
    /opt/kafka/bin/kafka-topics.sh --bootstrap-server "$BS" --create \
      --topic "$name" --partitions "$parts" --replication-factor 1 \
      --config retention.ms=604800000 >/dev/null
    echo "[kafka-init] $name（$parts 分区）已创建"
  fi
}

create_topic market.bar.raw 3   # 行情原始流（贴源，含 available_at 真实可得时刻）
create_topic feature.daily 3    # 日频特征流（已完成时点对齐）
create_topic regime.verdict 1   # 状态判定结果流（市场级，须全局有序）
create_topic alert.events 1     # 预警事件流（须有序）

echo "[kafka-init] 完成"
