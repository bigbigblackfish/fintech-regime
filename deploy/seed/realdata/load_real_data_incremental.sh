#!/usr/bin/env bash
# ============================================================
# 增量灌库 —— 只 INSERT 增量 ETL 写出的 ClickHouse 行
#
# ★ 与全量 load_real_data.sh 的差异：
#   全量：DROP 受影响月份分区再灌（TSV 含该月全部历史）。
#   增量：禁止 DROP PARTITION——TSV 只有新增日，DROP 会抹掉同月已入库日。
#   幂等靠 ReplacingMergeTree(ingested_at/computed_at) + 查询侧 FINAL。
#
# 不触碰 MySQL dim_*（日历/标的由本机全量路径维护）。
# ============================================================
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE"
ROOT="$(cd ../../.. && pwd)"
STAGE="$(pwd)/stage"

# shellcheck disable=SC1091
# Windows 编辑器常把 .env 存成 CRLF。空行上的 \r 会被 bash 当成命令，
# 报 $'\r': command not found，set -e 下增量灌库直接失败。
set -a; source <(tr -d '\r' < "$ROOT/.env"); set +a
CH_U="${CH_USER:-regime}"
CH_P="${CH_PASSWORD:?}"

log() { echo "[load-inc] $*"; }
have() { [[ -s "$1" ]]; }

if [[ -f "$STAGE/_incremental_empty.json" ]]; then
  log "增量 ETL 标记为空窗，跳过灌库"
  exit 0
fi

ch_insert_chunked() {
  local table="$1" file="$2" chunk="${3:-20000}"
  local total header tmpdir n
  total=$(($(wc -l < "$file") - 1))
  [[ "$total" -le 0 ]] && { log "skip $table (0 data rows)"; return 0; }
  header=$(head -1 "$file")
  tmpdir=$(mktemp -d)
  split -l "$chunk" -d -a 3 <(tail -n +2 "$file") "$tmpdir/part"
  for f in "$tmpdir"/part*; do
    { printf '%s\n' "$header"; cat "$f"; } > "$tmpdir/chunk.tsv"
    docker exec -i ch-regime clickhouse-client --user "$CH_U" --password "$CH_P" \
      --max_insert_block_size 10000 --max_memory_usage 250000000 --max_insert_threads 1 \
      --query "INSERT INTO ${table} FORMAT TSVWithNames" < "$tmpdir/chunk.tsv"
  done
  # shellcheck disable=SC2064
  trap "rm -rf '$tmpdir'" RETURN
  n=$(ls "$tmpdir" | grep -c '^part' || true)
  log "CH $table: inserted $total rows in $n chunks"
}

ch_insert_only() {
  local table="$1" file="$2"
  have "$file" || { log "skip $table (no $file)"; return 0; }
  docker exec ch-regime clickhouse-client --user "$CH_U" --password "$CH_P" --multiquery \
    --query "SYSTEM DROP MARK CACHE; SYSTEM DROP UNCOMPRESSED CACHE;" >/dev/null 2>&1 || true
  sleep 1
  log "CH $table: INSERT-only (no DROP PARTITION)"
  ch_insert_chunked "$table" "$file"
  log "CH $table: done"
}

ch_insert_only "ods.market_bar"        "$STAGE/ch_market_bar.tsv"
ch_insert_only "ods.market_breadth"    "$STAGE/ch_market_breadth.tsv"
ch_insert_only "ods.macro_indicator"   "$STAGE/ch_macro.tsv"
ch_insert_only "dws.daily_features"    "$STAGE/ch_daily_features.tsv"

log "=== 增量灌库完成 ==="
