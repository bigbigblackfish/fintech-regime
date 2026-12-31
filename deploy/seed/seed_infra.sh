#!/usr/bin/env bash
# ============================================================
# 基础设施侧种子：Kafka 主题 + MinIO 桶
#
# 幂等：已存在则跳过。可反复执行。
# ============================================================
set -euo pipefail

# Git Bash 会把以 / 开头的参数改写成 Windows 路径再交给 docker.exe。
# 例如 /opt/kafka/... 会变成 C:/Program Files/Git/opt/kafka/...，容器内命令因此找不到。
# 与 bootstrap.sh 用同一套开关。
case "$(uname -s 2>/dev/null)" in
  MINGW*|MSYS*|CYGWIN*)
    export MSYS_NO_PATHCONV=1
    export MSYS2_ARG_CONV_EXCL='*'
    # Python 在 Windows 上默认按 GBK 输出，与 bash 的 UTF-8 混排会变成乱码。
    export PYTHONIOENCODING=utf-8
    ;;
esac

# compose 会给网络加项目名前缀（name: fintech-regime → fintech-regime_regime-net），
# 写死 "regime-net" 会报 network not found，所以从实际网络列表里取。
NET=$(docker network ls --format '{{.Name}}' \
      | grep -E '_regime-net$' | head -1)
if [ -z "$NET" ]; then
  echo "✗ 找不到 regime-net，先执行：bash bootstrap.sh up" >&2
  exit 1
fi
COMPOSE="docker compose -f docker-compose.full.yml"

# 建桶复用 ingestion-worker 容器里的 minio SDK（镜像自带，无需联网安装）。
IW_CONTAINER="${IW_CONTAINER:-ingestion-worker}"

# ---------- Kafka 主题 ----------
# 分区数按赛题「横向扩展」要求给到 3；replication=1 是单节点 KRaft 的必然结果，
# 生产多 broker 时改 3，配置已参数化。
declare -a TOPICS=(
  "market.bar.raw:3:行情原始流（贴源，含 available_at 真实可得时刻）"
  "feature.daily:3:日频特征流（已完成时点对齐）"
  "regime.verdict:1:状态判定结果流"
  "alert.events:1:预警事件流"
)

echo "== 创建 Kafka 主题 =="
for spec in "${TOPICS[@]}"; do
  name="${spec%%:*}"; rest="${spec#*:}"
  parts="${rest%%:*}"; desc="${rest#*:}"
  if docker exec kafka-regime /opt/kafka/bin/kafka-topics.sh \
       --bootstrap-server localhost:9092 --describe --topic "$name" >/dev/null 2>&1; then
    echo "  · $name 已存在"
  else
    docker exec kafka-regime /opt/kafka/bin/kafka-topics.sh \
      --bootstrap-server localhost:9092 --create \
      --topic "$name" --partitions "$parts" --replication-factor 1 \
      --config retention.ms=604800000 >/dev/null 2>&1 \
      && echo "  ✓ $name（$parts 分区）— $desc" \
      || echo "  ✗ $name 创建失败"
  fi
done

# ---------- MinIO 桶 ----------
echo "== 创建 MinIO 桶 =="
# 自建 minio 镜像里没有 mc 客户端，用官方 SDK 走 S3 API 建桶。
# ★ 走 ingestion-worker 容器里的 minio SDK，不另起 python 容器：
#   原来的写法是 docker run python:3.11-slim 再 pip install minio，
#   离线机上装不了（pypi 拉不动），建桶这一步会整个失败；
#   而且口令是以 -e 传进容器的，会留在进程列表里。
#   ingestion-worker 镜像本来就装了 minio SDK（7.2.x），且 compose 已经把
#   MINIO_USER / MINIO_PASSWORD / MINIO_ENDPOINT 注入该容器，直接 exec 即可。
docker inspect "$IW_CONTAINER" >/dev/null 2>&1 \
  || { echo "✗ 容器 $IW_CONTAINER 不存在，先执行：bash bootstrap.sh up" >&2; exit 1; }

docker exec -i "$IW_CONTAINER" python - <<'PY'
import os
from minio import Minio

endpoint = os.environ.get("MINIO_ENDPOINT", "minio:9000")
endpoint = endpoint.replace("http://", "").replace("https://", "")
client = Minio(endpoint,
               access_key=os.environ["MINIO_USER"],
               secret_key=os.environ["MINIO_PASSWORD"],
               secure=False)
for bucket, desc in [("regime-artifacts", "状态判定报告 / 证据链快照"),
                     ("regime-raw", "原始落盘数据（合规可审计）")]:
    if client.bucket_exists(bucket):
        print(f"  · {bucket} 已存在")
    else:
        client.make_bucket(bucket)
        print(f"  ✓ {bucket} — {desc}")
print("  现有桶:", ", ".join(b.name for b in client.list_buckets()))
PY

echo "== 基础设施种子完成 =="
