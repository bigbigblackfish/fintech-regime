#!/usr/bin/env bash
# ============================================================
# 向 Kafka 行情主题投递测试消息：合法 bar + 每条校验规则各一条脏数据
#
#   ./seed_stream.sh          默认 6 条合法 + 6 条脏数据
#   ./seed_stream.sh 10       10 条合法 + 6 条脏数据
#
# 脏数据不是随便编的，而是**一条对一个校验规则**。这样评审看死信表时
# 可以直接对着 reject_rule 看拒绝原因——校验逻辑本身也就成了可测的：
# deploy/flink/jobs 里 ParseValidate 的规则与下面 6 条脏数据一一对应
# （含最关键的时点正确性规则 AVAILABLE_BEFORE_TRADE_DATE）。
#
# ⚠ 本脚本会**追加**消息，不做去重。要让作业重新消费请配合：
#     bash ../flink/run_job.sh reset && bash ../flink/run_job.sh submit
# ============================================================
set -euo pipefail

N_VALID="${1:-6}"
TOPIC="${TOPIC_IN:-market.bar.raw}"
KAFKA_CTR="${KAFKA_CONTAINER:-kafka-regime}"
BOOTSTRAP="localhost:9092"

# 固定的交易日序列（跳过周末），保证每次跑出来的数据完全一致、便于复现
DATES="2026-10-06 2026-10-07 2026-10-08 2026-10-09 2026-10-12 2026-10-13 2026-10-14 2026-10-15 2026-10-16 2026-10-19"
SYMBOLS="000001.SZ 600519.SH 000300.SH 300750.SZ 601318.SH 000651.SZ 002415.SZ 600036.SH 601899.SH 000858.SZ"

# 合法 bar：按序号生成确定性价格，无随机数，便于复现。
# 标的与日期同步轮转，保证 (symbol, trade_date) 组合唯一——
# 否则会撞上 ReplacingMergeTree 的 ORDER BY 去重，看着像"少了几条"。
gen_valid() {
    local n="$1"
    awk -v n="$n" -v dates="$DATES" -v syms="$SYMBOLS" 'BEGIN{
        nd = split(dates, D, " "); ns = split(syms, S, " ");
        for (i = 0; i < n; i++) {
            d = D[(i % nd) + 1]; s = S[(i % ns) + 1]; b = 20 + i * 37;
            printf "{\"symbol\":\"%s\",\"trade_date\":\"%s\",\"open\":%.2f,\"high\":%.2f,\"low\":%.2f,\"close\":%.2f,\"volume\":%.0f,\"available_at\":\"%sT15:00:00+08:00\",\"source\":\"STREAM_TEST\"}\n", s, d, b*1.000, b*1.012, b*0.988, b*1.004, b*100000, d
        }
    }'
}

# 脏数据：一条对一个校验规则
gen_dirty() {
    cat <<'EOF'
{"_rule":"BAD_SYMBOL","symbol":"BAD.XX","trade_date":"2026-10-06","open":10,"high":11,"low":9,"close":10.5,"volume":100,"available_at":"2026-10-06T15:00:00+08:00"}
{"_rule":"BAD_TRADE_DATE_FORMAT","symbol":"600519.SH","trade_date":"2026-13-45","open":10,"high":11,"low":9,"close":10.5,"volume":100,"available_at":"2026-10-06T15:00:00+08:00"}
{"_rule":"OHLC_INCONSISTENT","symbol":"600519.SH","trade_date":"2026-10-07","open":10,"high":9.5,"low":9,"close":10.5,"volume":100,"available_at":"2026-10-07T15:00:00+08:00"}
{"_rule":"NEGATIVE_VOLUME","symbol":"600519.SH","trade_date":"2026-10-08","open":10,"high":11,"low":9,"close":10.5,"volume":-5,"available_at":"2026-10-08T15:00:00+08:00"}
{"_rule":"AVAILABLE_BEFORE_TRADE_DATE","symbol":"600519.SH","trade_date":"2026-10-09","open":10,"high":11,"low":9,"close":10.5,"volume":100,"available_at":"2026-10-07T15:00:00+08:00"}
{"_rule":"BAD_DATA_CLASS","symbol":"600519.SH","trade_date":"2026-10-12","open":10,"high":11,"low":9,"close":10.5,"volume":100,"available_at":"2026-10-12T15:00:00+08:00","data_class":"TOPSECRET"}
EOF
}

command -v docker >/dev/null 2>&1 || { echo "找不到 docker"; exit 1; }
docker inspect "$KAFKA_CTR" >/dev/null 2>&1 || { echo "容器 $KAFKA_CTR 不存在"; exit 1; }

# _rule 只是给人看的注解，不属于业务字段，投递前去掉，
# 让脏数据的报文和真实生产端完全同构
messages="$(
  { gen_valid "$N_VALID"; gen_dirty | sed 's/^{"_rule":"[^"]*",/{/'; } \
    | sed '/^$/d'
)"
n="$(printf '%s\n' "$messages" | grep -c .)"
printf '%s\n' "$messages" | head -3 | sed 's/^/  样例: /'
[ "$n" -gt 3 ] && printf '%s\n' "$messages" | tail -n +4 | head -2 | sed 's/^/  样例: /'

# ★ Git Bash（MSYS2）会把 /opt/kafka/bin/... 这类容器内绝对路径当成 Windows 路径转换，
#   变成 C:/Program Files/Git/opt/kafka/bin/...，producer 直接 "no such file or directory"。
#   在 Windows 上不关掉路径转换，投递永远失败。Linux/macOS 上这两个变量无副作用。
case "$(uname -s 2>/dev/null)" in
  MINGW*|MSYS*|CYGWIN*)
    export MSYS_NO_PATHCONV=1
    export MSYS2_ARG_CONV_EXCL='*'
    ;;
esac

# ★ 原来这条管道尾部是 `|| true`，producer 挂了也被吞掉，脚本照样打印
#   "已投递 12 条消息"，实际一条都没进 Kafka —— 现场演示时按剧本走却查不到数据，
#   却查不出是哪一步坏的。这里显式取退出码，失败立刻报错并把原始输出打出来。
rc=0
out="$(printf '%s\n' "$messages" \
  | docker exec -i "$KAFKA_CTR" /opt/kafka/bin/kafka-console-producer.sh \
      --bootstrap-server "$BOOTSTRAP" --topic "$TOPIC" 2>&1)" || rc=$?
if [ "$rc" -ne 0 ]; then
  printf '%s\n' "$out" | sed 's/^/  /' >&2
  printf '\033[1;31m[seed]\033[0m 投递失败（exit %s），%s 条消息都没进 Kafka\n' "$rc" "$n" >&2
  exit 1
fi
printf '%s\n' "$out" | grep -viE '^(WARNING|SLF4J)|bytes sent|^$' | sed 's/^/  /' || true

printf '\033[1;34m[seed]\033[0m 已投递 %s 条消息到 %s（合法 %s + 脏数据 6）\n' "$n" "$TOPIC" "$N_VALID"
