#!/usr/bin/env bash
# ============================================================
# 提交 / 查看 / 停止 Flink 行情入库作业
#
#   ./run_job.sh            提交作业（默认 detached 后台运行）
#   ./run_job.sh status     查看作业状态与各算子指标
#   ./run_job.sh stop       取消作业
#   ./run_job.sh reset      停作业 + 删消费组位点（联调复测用，会重放全量）
#   ./run_job.sh tail       跟踪 JobManager 日志（排查用）
#
# 作业 jar 由 build.sh 编译产出，经 compose 挂载进 flink-jm 的 /opt/flink/jobs。
# 依赖：docker compose 已起 flink-jobmanager / flink-taskmanager。
# ============================================================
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

# ★ Git Bash 里的 python3 可能指向 WindowsApps 占位程序（不是真的 Python：
#   执行即退、退出码 49、没有任何输出）。用它解析 Flink 的 jobs/overview 永远拿不到 jid，
#   于是「检测到同名作业已在运行」这一步形同虚设，重复 submit 会起两个同名作业。
#   逐个探测哪个解释器真能用再用。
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
SELF="$HERE/run_job.sh"   # 子命令互调必须用绝对路径：脚本可能从任意 cwd 调起
JAR_IN_CTR="/opt/flink/jobs/market-bar-job.jar"
MAIN_CLASS="com.fintech.regime.flink.MarketBarJob"
JM="${FLINK_JM_CONTAINER:-flink-jm}"
KAFKA_CTR="${KAFKA_CONTAINER:-kafka-regime}"
KAFKA_GROUP="${KAFKA_GROUP:-regime-flink-ingest}"
JOB_NAME="regime-market-bar-ingest"

PARALLELISM="${PARALLELISM:-2}"
BATCH_SIZE="${BATCH_SIZE:-200}"
FLUSH_INTERVAL_MS="${FLUSH_INTERVAL_MS:-5000}"

say()  { printf '\033[1;34m[flink]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[flink] 失败:\033[0m %s\n' "$*" >&2; exit 1; }

# macOS 没有 timeout / gtimeout，用后台进程 + sleep 轮询兜底
wait_http() {
    local url="$1" tries="${2:-30}" i=0
    while [ "$i" -lt "$tries" ]; do
        if curl -sf "$url" >/dev/null 2>&1; then return 0; fi
        i=$((i + 1)); sleep 1
    done
    return 1
}

# 解析 JobID：Flink REST 的 jobs/overview 字段是 jid（不是 id），
# 而且用 grep 管道取会在「找不到作业」时返回 1，配合 set -e 把脚本静默杀掉。
# 统一走 python3，拿不到就输出空串，由调用方判断。
resolve_jid() {
    curl -sf http://127.0.0.1:8081/jobs/overview 2>/dev/null | "$PY" -c "
import sys, json
name = sys.argv[1]
try:
    jobs = json.load(sys.stdin).get('jobs', [])
except Exception:
    jobs = []
dead = ('CANCELED', 'FINISHED', 'FAILED')
# /jobs/overview 不保证按启动时间排序，必须自己挑最新的那个，
# 否则会拿到历史同名作业的 jid，去 cancel 一个早已结束的作业
live = [j for j in jobs if j.get('name') == name and j.get('state') not in dead]
if live:
    print(max(live, key=lambda j: j.get('start-time', 0)).get('jid', ''))
" "$JOB_NAME"
}

check_ready() {
    docker inspect "$JM" >/dev/null 2>&1 \
        || die "容器 $JM 不存在，请先 docker compose -f docker-compose.full.yml up -d flink-jobmanager flink-taskmanager"
    wait_http "http://127.0.0.1:8081/overview" 20 \
        || die "JobManager REST(8081) 60s 内没就绪"
}

case "${1:-submit}" in

  submit)
    check_ready
    [ -f "$HERE/jobs/target/market-bar-job.jar" ] \
        || die "作业 jar 不存在，请先执行 $HERE/build.sh"
    # 已有同名作业在跑就先停掉：Kafka 位点会保留，重复提交会撞 job 名
    if [ -n "$(resolve_jid)" ]; then
        say "检测到同名作业已在运行，先取消"
        bash "$SELF" stop
    fi
    say "提交 $JOB_NAME  parallelism=$PARALLELISM batch-size=$BATCH_SIZE flush=$FLUSH_INTERVAL_MS ms"
    out="$(docker exec "$JM" flink run -d \
        -c "$MAIN_CLASS" \
        "$JAR_IN_CTR" \
        --parallelism "$PARALLELISM" \
        --batch-size "$BATCH_SIZE" \
        --flush-interval-ms "$FLUSH_INTERVAL_MS" 2>&1 | grep -v '^WARNING: Unknown module' || true)"
    echo "$out" | sed 's/^/  /'
    case "$out" in
        *"Job has been submitted"*) say "提交成功。./run_job.sh status 查看状态" ;;
        *) die "提交未成功（上方为 flink run 输出）" ;;
    esac
    ;;

  status)
    check_ready
    say "作业列表："
    curl -sf http://127.0.0.1:8081/jobs/overview | tr '}' '}\n' | grep -E "^\{" | sed 's/^/  /'
    jid="$(resolve_jid)"
    [ -n "$jid" ] || die "没有正在运行的作业 $JOB_NAME（./run_job.sh submit 先提交）"
    say "算子指标（$jid）："
    curl -sf "http://127.0.0.1:8081/jobs/$jid" | tr ',' '\n' \
        | grep -E '"name":"(parse-validate|ch-insert-market-bar|ch-insert-reject)' | sed 's/^/  /'
    ;;

  stop)
    check_ready
    jid="$(resolve_jid)"
    [ -n "$jid" ] || { say "没有正在运行的作业 $JOB_NAME，无需停止"; exit 0; }
    docker exec "$JM" flink cancel "$jid"
    say "已取消 $jid"
    ;;

  reset)
    # ★ 删除消费组位点。Flink 的 starting_offsets=earliest 只在「没有已提交
    #   位点」时才生效；作业一旦跑过一次就会提交位点，再次提交将从上次位置
    #   继续（这正是生产环境想要的行为）。联调/复测需要从头再消费一遍时，
    #   必须显式删掉消费组，否则会看到「作业 RUNNING 但一条数据都没进」的假象。
    bash "$SELF" stop
    say "删除消费组 $KAFKA_GROUP 的已提交位点"
    docker exec "$KAFKA_CTR" /opt/kafka/bin/kafka-consumer-groups.sh \
        --bootstrap-server localhost:9092 \
        --delete --group "$KAFKA_GROUP" 2>&1 | grep -viE '^(#|$)' | sed 's/^/  /' || true
    say "完成。现在执行：bash $SELF submit"
    ;;

  tail)
    docker logs -f --tail 200 "$JM" 2>&1 | sed -u 's/^/  /'
    ;;

  *)
    die "未知子命令 '$1'（可用: submit / status / stop / tail）"
    ;;
esac
