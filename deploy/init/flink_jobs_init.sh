#!/bin/bash
# ============================================================
# Flink 作业首启自动提交（compose flink-init 一次性容器）
#
# 幂等：同名作业 RUNNING 则跳过，绝不先 cancel——JM 重启后作业不会自动恢复，
# 本脚本恰好补上这个缺口：每次 docker compose up 都检查一遍，缺了就补交。
# 作业提交给 JM 后运行在 JM/TM 进程内，凭据从 compose 注入的环境变量读取，
# 本容器不需要任何口令。
#
# 两个作业共用一个 jar（market-bar-job.jar，随仓库分发），主类不同。
# 提交参数与 deploy/flink/run_job.sh / run_feature_job.sh 的默认值一致。
# ============================================================
set -euo pipefail

JM_REST="${FLINK_JM_REST:-http://flink-jobmanager:8081}"
JAR="/opt/flink/jobs/market-bar-job.jar"

# ---- 1. 等 TaskManager 挂上槽位（作业需要 slot 才能真正运行） ----
tms=0
for i in $(seq 1 60); do
  tms="$(curl -sf "$JM_REST/overview" 2>/dev/null | grep -o '"taskmanagers":[0-9]*' | grep -o '[0-9]*$' || true)"
  [ "${tms:-0}" -ge 1 ] && break
  sleep 2
done
if [ "${tms:-0}" -lt 1 ]; then
  echo "[flink-init] 120 秒内未见 TaskManager，放弃提交（稍后可用 run_job.sh 手动提交）" >&2
  exit 1
fi

# ---- 2. 同名作业存在性检查（绝不取消在跑作业） ----
job_running() {
  curl -sf "$JM_REST/jobs/overview" 2>/dev/null | tr '{' '\n' \
    | grep -F "\"name\":\"$1\"" | grep -F '"state":"RUNNING"' >/dev/null 2>&1
}

submit() {
  local name="$1" main_class="$2"
  if job_running "$name"; then
    echo "[flink-init] $name 已在运行，跳过"
    return 0
  fi
  echo "[flink-init] 提交 $name（$main_class）"
  local out
  out="$(flink run -d -m flink-jobmanager:8081 -c "$main_class" "$JAR" \
    --parallelism 2 --batch-size 200 --flush-interval-ms 5000 2>&1 \
    | grep -v '^WARNING: Unknown module' || true)"
  echo "$out" | sed 's/^/  /'
  case "$out" in
    *"Job has been submitted"*) echo "[flink-init] $name 提交成功" ;;
    *) echo "[flink-init] $name 提交未成功" >&2; return 1 ;;
  esac
}

submit regime-market-bar-ingest com.fintech.regime.flink.MarketBarJob
submit regime-daily-feature com.fintech.regime.flink.DailyFeatureJob

echo "[flink-init] 完成"
