#!/usr/bin/env bash
# 对 ReplacingMergeTree 表逐分区 OPTIMIZE ... FINAL，
# 把「DROP PARTITION 批量失败 → 重复加载」留下的物理重复行合并掉。
#
# 为什么必须逐分区：本机 ClickHouse 是 lowmem profile
# （max_server_memory_usage=1000MB，容器 cgroup 1.25GB），
# 整表 OPTIMIZE 会在合并 30 列的 market_bar 时 OOM。
#
# 为什么需要：ReplacingMergeTree 只在**读取时**用 FINAL 才去重，
# 裸 count() 会把每个键重复的份数全算进去——
# 之前 market_bar 逻辑 119,490 行、裸 count() 却是 138,538，
# 前端展示「总条数」会直接显示错值。
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
# 去掉 \r：CRLF 的 .env 空行会被 bash 当成命令（$'\r': command not found）。
set -a; . <(tr -d '\r' < "$ROOT/.env"); set +a

CHU=(docker exec ch-regime clickhouse-client
     --user "$CH_USER" --password "$CH_PASSWORD")

for tbl in "ods.market_bar" "ods.market_breadth" "ods.macro_indicator" "dws.daily_features"; do
  db="${tbl%%.*}"; t="${tbl##*.}"
  echo "===== $tbl ====="
  before=$("${CHU[@]}" --query "SELECT count() FROM ${tbl}" 2>/dev/null)
  ok=0; fail=0
  # ★ 不能用 mapfile：macOS 自带 bash 3.2 没有这个内建命令。
  #   逐行读 while read，兼容性最好。
  while IFS= read -r p; do
    [ -z "$p" ] && continue
    if "${CHU[@]}" --query \
        "OPTIMIZE TABLE ${tbl} PARTITION '${p}' FINAL" >/dev/null 2>&1; then
      ok=$((ok+1))
    else
      fail=$((fail+1)); echo "  [FAIL] partition ${p}"
    fi
  done <<EOF
$("${CHU[@]}" --query \
    "SELECT DISTINCT partition FROM system.parts
     WHERE database='${db}' AND table='${t}' AND active ORDER BY partition" 2>/dev/null)
EOF
  after=$("${CHU[@]}" --query "SELECT count() FROM ${tbl}" 2>/dev/null)
  echo "  partitions: ${ok} ok / ${fail} fail"
  echo "  rows: ${before} -> ${after}"
done