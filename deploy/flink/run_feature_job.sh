#!/usr/bin/env bash
# 提交日频特征作业 regime-daily-feature。
# 与行情入库作业共用同一个 jar，主类不同，Kafka 消费组也不同。
set -euo pipefail

# Git Bash 会把以 / 开头的参数改写成 Windows 路径再交给 docker.exe。
# /opt/flink/jobs/market-bar-job.jar 会变成
# C:/Program Files/Git/opt/flink/jobs/market-bar-job.jar，Flink 报 "JAR file does not exist"。
# 与 bootstrap.sh 用同一套开关。
case "$(uname -s 2>/dev/null)" in
  MINGW*|MSYS*|CYGWIN*)
    export MSYS_NO_PATHCONV=1
    export MSYS2_ARG_CONV_EXCL='*'
    ;;
esac

# Git Bash 里的 python3 可能指向 WindowsApps 占位程序（退出码 49、无输出）。
# 探测哪个解释器真能用再用，否则拿不到 jid，重复提交会起两个同名作业。
pick_python() {
  for c in python3 python; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'pass' >/dev/null 2>&1; then
      echo "$c"; return 0
    fi
  done
  echo python3
}
PY="$(pick_python)"

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JAR_IN_CTR="/opt/flink/jobs/market-bar-job.jar"
MAIN_CLASS="com.fintech.regime.flink.DailyFeatureJob"
JM="${FLINK_JM_CONTAINER:-flink-jm}"
JOB_NAME="regime-daily-feature"

say() { printf '\033[1;34m[flink-feature]\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m[flink-feature] 失败:\033[0m %s\n' "$*" >&2; exit 1; }

[ -f "$HERE/jobs/target/market-bar-job.jar" ] || die "请先执行 deploy/flink/build.sh"
docker inspect "$JM" >/dev/null 2>&1 || die "容器 $JM 不存在"

jid="$(curl -sf http://127.0.0.1:8081/jobs/overview \
  | JOB_NAME="$JOB_NAME" "$PY" -c 'import json,os,sys
data=json.load(sys.stdin)
name=os.environ["JOB_NAME"]
for j in data.get("jobs", []):
    if j.get("name")==name and j.get("state")=="RUNNING":
        print(j["jid"])
        break')"
if [ -n "${jid:-}" ]; then
  say "已有运行中的 $JOB_NAME，先取消 $jid"
  docker exec "$JM" flink cancel "$jid"
fi

say "提交 $JOB_NAME"
out="$(docker exec "$JM" flink run -d -c "$MAIN_CLASS" "$JAR_IN_CTR" \
  --parallelism 2 --batch-size 200 --flush-interval-ms 5000 2>&1 \
  | grep -v '^WARNING: Unknown module' || true)"
echo "$out" | sed 's/^/  /'
case "$out" in
  *"Job has been submitted"*) say "提交成功" ;;
  *) die "提交未成功" ;;
esac
