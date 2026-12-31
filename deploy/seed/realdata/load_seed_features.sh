#!/usr/bin/env bash
# 把 stage/ch_daily_features_seed.tsv 灌入 dws.daily_features
# 先删掉表里现存的 v1.0.0-seed 行，再整批插入，保证不产生重复。
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
cd "$ROOT/deploy/seed/realdata"
# 去掉 \r：CRLF 的 .env 空行会被 bash 当成命令（$'\r': command not found）。
set -a; . <(tr -d '\r' < "$ROOT/.env"); set +a

SRC="stage/ch_daily_features_seed.tsv"

echo "== 1. 删除现存 seed 行 =="
docker exec ch-regime clickhouse-client \
  --user "$CH_USER" --password "$CH_PASSWORD" \
  --query "ALTER TABLE dws.daily_features DELETE WHERE feature_version='v1.0.0-seed' SETTINGS mutations_sync=2" || exit 1

echo "== 2. 等待 mutation 完成 =="
for i in $(seq 1 60); do
  n=$(docker exec ch-regime clickhouse-client --user "$CH_USER" --password "$CH_PASSWORD" \
        --query "SELECT count() FROM system.mutations WHERE database='dws' AND table='daily_features' AND is_done=0" 2>/dev/null)
  [ "$n" = "0" ] && { echo "   mutation done"; break; }
  sleep 2
done

echo "== 3. 插入 $(($(wc -l < "$SRC") - 1)) 行 =="
docker exec -i ch-regime clickhouse-client \
  --user "$CH_USER" --password "$CH_PASSWORD" \
  --max_insert_block_size 10000 --max_memory_usage 250000000 --max_insert_threads 1 \
  --query "INSERT INTO dws.daily_features FORMAT TSVWithNames" < "$SRC" || exit 1
echo "INSERT OK"