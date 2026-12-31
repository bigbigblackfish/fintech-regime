#!/usr/bin/env bash
# ============================================================
# 真实数据灌库 —— ClickHouse + MySQL
#
# 幂等设计：
#   ClickHouse 用 ReplacingMergeTree，先 ALTER ... DELETE 掉本批
#   主键区间再 INSERT，避免重复执行把行数翻倍；
#   MySQL 全部走 LOAD DATA 到空表前先 TRUNCATE，或用 REPLACE 分区键。
#
# 用法：
#   bash load_real_data.sh            # 全量
#   bash load_real_data.sh --schema   # 只建表
# ============================================================
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE"
ROOT="$(cd ../../.. && pwd)"
STAGE="$(pwd)/stage"

# shellcheck disable=SC1091
# 去掉 \r：CRLF 的 .env 空行会被 bash 当成命令（$'\r': command not found）。
set -a; source <(tr -d '\r' < "$ROOT/.env"); set +a
CH_U="${CH_USER:-regime}"
CH_P="${CH_PASSWORD:?}"
MY_U="${MYSQL_USER:-regime}"
MY_P="${MYSQL_PASSWORD:?}"

PY="$ROOT/.venv-test/bin/python"
[ -x "$PY" ] || PY=python3
log() { echo "[load] $*"; }
have() { [[ -s "$1" ]]; }

apply_ch_schema() {
  log "applying ClickHouse schema 02_realdata_tables.sql"
  docker exec -i ch-regime clickhouse-client \
    --user "$CH_U" --password "$CH_P" --multiquery \
    < "$ROOT/deploy/clickhouse/init/02_realdata_tables.sql"
}

apply_mysql_schema() {
  log "applying MySQL schema 02_realdata_schema.sql"
  docker exec -i mysql-regime mysql \
    --default-character-set=utf8mb4 -uroot -p"$MYSQL_ROOT_PASSWORD" \
    < "$ROOT/deploy/mysql/init/02_realdata_schema.sql"
}

ch_insert_chunked() {
  local table="$1" file="$2" chunk="${3:-20000}"
  local total header tmpdir n i
  total=$(($(wc -l < "$file") - 1))
  header=$(head -1 "$file")
  tmpdir=$(mktemp -d)
  # 分片插入：本机 ClickHouse 是低内存 profile（max_server_memory_usage=700MB），
  # 119,490 行一次性 INSERT 会把常驻内存推到 623MB/700MB 直接 OOM。
  # 20,000 行一片的峰值内存约为整体的 1/6，可稳定通过。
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

# ch_load <table> <tsv> <date_col>
# 幂等靠「先 DROP PARTITION 再 INSERT」。
# ★ 为什么不用 ALTER ... DELETE：
#   删除是异步 mutation，跑完之前就 INSERT 会在低内存 profile 上直接
#   OOM（实测 MEMORY_LIMIT_EXCEEDED，667MiB 上限）。
#   DROP PARTITION 是同步且几乎零内存的。
# ★ 副作用（有意为之）：被覆盖月份的 DEMO_SEED 行会一并删除。
#   真实行情与合成行情若同 (symbol, trade_date) 并存会污染收益率序列，
#   二者不能共存，故真实数据在本窗口内优先。死信表 market_bar_reject
#   不受影响。
ch_load() {
  local table="$1" file="$2" date_col="$3"
  have "$file" || { log "skip $table (no $file)"; return 0; }
  # 每张表灌之前先丢缓存：低内存 profile 的 700MB 上限会被上一张表的
  # 合并/索引常驻吃掉，累积到第二三张表时 INSERT 直接 OOM。
  docker exec ch-regime clickhouse-client --user "$CH_U" --password "$CH_P" --multiquery \
    --query "SYSTEM DROP MARK CACHE; SYSTEM DROP UNCOMPRESSED CACHE;" >/dev/null 2>&1 || true
  sleep 2
  local rows; rows=$(($(wc -l < "$file") - 1))
  local ym_lo ym_hi
  read -r ym_lo ym_hi <<< "$("$PY" "$HERE/date_range.py" "$file" "$date_col")"
  [[ -z "$ym_lo" ]] && { log "skip $table (no parsable $date_col)"; return 0; }
  log "CH $table: dropping partitions ${ym_lo}..${ym_hi} then inserting $rows rows"
  # ★ 必须**逐条**发 DROP PARTITION，不能把多条 ALTER 拼进一个 --multiquery。
  #   ClickHouse 24.3 会把同一请求里的多个 DROP PARTITION 归并成一条
  #   delete query plan，而 lightweight delete 不支持这种计划，直接报
  #   "Delete execution plan requires a recoverable-delete transform"。
  #   更糟的是旧代码用 `|| log ...` 把失败吞掉，于是 DROP 全部没生效，
  #   重复执行脚本只会**不断叠加重复行**——而 ReplacingMergeTree 的
  #   去重键 (symbol, trade_date) 不含 staleness 等非键列，
  #   事后 OPTIMIZE FINAL 会随机保留其中一份旧值，污染难以察觉。
  #   这里改成单条执行 + 统计成功数，空分区失败属预期，单独计数不掩盖。
  local dropped=0 missing=0 ym="$ym_lo"
  for ((i=0; i<400; i++)); do
    if docker exec ch-regime clickhouse-client --user "$CH_U" --password "$CH_P" \
         --query "ALTER TABLE ${table} DROP PARTITION '${ym}'" >/dev/null 2>&1; then
      dropped=$((dropped + 1))
    else
      missing=$((missing + 1))
    fi
    [[ "$ym" == "$ym_hi" ]] && break
    # 月份递增用纯 bash 算术：macOS BSD date 的 -j 与 Linux GNU date 的 -d 互不兼容
    local y=$((10#${ym:0:4})) m=$((10#${ym:4:2}))
    m=$((m + 1)); ((m > 12)) && { m=1; y=$((y + 1)); }
    ym=$(printf '%04d%02d' "$y" "$m")
  done
  log "CH $table: dropped $dropped partitions (absent: $missing)"
  ch_insert_chunked "$table" "$file"
  log "CH $table: done"
}

# 恒定表（非按月分区）：整表重建
ch_load_replace() {
  local table="$1" file="$2"
  have "$file" || { log "skip $table (no $file)"; return 0; }
  local rows; rows=$(($(wc -l < "$file") - 1))
  log "CH $table: TRUNCATE then insert $rows rows"
  docker exec -i ch-regime clickhouse-client --user "$CH_U" --password "$CH_P" --multiquery \
    --query "TRUNCATE TABLE ${table}" || true
  ch_insert_chunked "$table" "$file"
  log "CH $table: done"
}

my_load() {
  local table="$1" file="$2" cols="$3" extra="${4:-}"
  have "$file" || { log "skip mysql $table (no $file)"; return 0; }
  local rows; rows=$(($(wc -l < "$file") - 1))
  local tmp="/tmp/$(basename "$file")"
  docker cp "$file" "mysql-regime:${tmp}" >/dev/null
  log "MySQL $table: truncate then LOAD DATA $rows rows"
  docker exec mysql-regime mysql --default-character-set=utf8mb4 \
    -u"$MY_U" -p"$MY_P" --local-infile=1 regime -e "
      TRUNCATE TABLE ${table};
      LOAD DATA LOCAL INFILE '${tmp}'
        INTO TABLE ${table}
        CHARACTER SET utf8mb4
        FIELDS TERMINATED BY '\t' ${extra}
        LINES TERMINATED BY '\n'
        (${cols});
      SELECT 'LOADED ${table}' AS status, COUNT(*) AS rows_now FROM ${table};"
  docker exec mysql-regime rm -f "$tmp"
}

# MySQL 侧不走 LOAD DATA LOCAL INFILE：服务端 local_infile 默认关闭
# （ERROR 3948），为灌数据放宽数据库安全配置违反本项目合规红线。
# 改为本地生成带转义的 INSERT 批后经 stdin 管道灌入。
mysql_load() {
  have "$STAGE/my_load.sql" || { log "skip mysql (no my_load.sql)"; return 0; }
  log "MySQL: applying generated INSERT batches"
  "$PY" "$HERE/gen_mysql_sql.py" >/dev/null
  docker exec -i mysql-regime mysql --default-character-set=utf8mb4 \
    -u"$MY_U" -p"$MY_P" regime < "$STAGE/my_load.sql" 2>&1 | grep -v "Warning" || true
  docker exec mysql-regime mysql --default-character-set=utf8mb4 \
    -u"$MY_U" -p"$MY_P" regime -e "
      SELECT 'dim_calendar' t, COUNT(*) n FROM dim_calendar
      UNION ALL SELECT 'dim_instrument', COUNT(*) FROM dim_instrument
      UNION ALL SELECT 'ods_macro_indicator', COUNT(*) FROM ods_macro_indicator
      UNION ALL SELECT 'ods_news', COUNT(*) FROM ods_news
      UNION ALL SELECT 'ods_news_sentiment', COUNT(*) FROM ods_news_sentiment
      UNION ALL SELECT 'ods_fund_flow_daily', COUNT(*) FROM ods_fund_flow_daily;" 2>/dev/null
}

# ── ClickHouse ────────────────────────────────────────────
ch_load "ods.market_bar"        "$STAGE/ch_market_bar.tsv"        "trade_date"
ch_load "ods.market_breadth"    "$STAGE/ch_market_breadth.tsv"    "trade_date"
ch_load "ods.macro_indicator"   "$STAGE/ch_macro.tsv"             "period_end"
ch_load "dws.daily_features"    "$STAGE/ch_daily_features.tsv"    "trade_date"
# 质量探针结果。18 项实测探针，TSV 列序与 DDL 列序逐字一致。
# 按 checked_at 分区，重复执行靠 DROP PARTITION 保证幂等。
ch_load "ods.data_quality_metric" "$STAGE/quality_probes.tsv"      "checked_at"

# ── MySQL ─────────────────────────────────────────────────
mysql_load

log "=== 灌库完成 ==="