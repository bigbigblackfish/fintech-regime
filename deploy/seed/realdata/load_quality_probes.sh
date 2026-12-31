#!/usr/bin/env bash
# 把 quality_probes.tsv 灌入 ods.data_quality_metric（幂等：先 DROP 当月分区）
# ★ 必须逐条发 DROP PARTITION：ClickHouse 24.3 会把同一请求里的多个
#   DROP PARTITION 归并成一条 delete query plan，lightweight delete 不支持，
#   报 "Delete execution plan requires a recoverable-delete transform"。
#   还要带 allow_experimental_lightweight_delete=0 走经典路径，
#   否则单条 DROP 也会卡住（实测 lightweight 路径 >4 分钟无返回）。
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
cd "$ROOT/deploy/seed/realdata"
# 去掉 \r：CRLF 的 .env 空行会被 bash 当成命令（$'\r': command not found）。
set -a; . <(tr -d '\r' < "$ROOT/.env"); set +a

SRC="stage/quality_probes.tsv"
DROP_SETTING="--allow_experimental_lightweight_delete=0"

ym=$(head -2 "$SRC" | tail -1 | cut -f1 | cut -c1-7)
ym=$(echo "$ym" | tr -d '-')
echo "== 1. DROP PARTITION $ym =="
docker exec ch-regime clickhouse-client --user "$CH_USER" --password "$CH_PASSWORD" \
  $DROP_SETTING --query "ALTER TABLE ods.data_quality_metric DROP PARTITION '${ym}'" \
  && echo "   dropped" || echo "   (partition absent)"

echo "== 2. 插入 $(($(wc -l < "$SRC") - 1)) 行 =="
# tr -d '\r' 去掉行尾回车。TSVWithNames 不接受 \r，Windows 上生成的 TSV
# 直接灌会报 Code 117。探针脚本本身已经写死 \n，这里再兜一层，
# 防止旧文件或别的机器产出的 CRLF 文件卡住灌库。
docker exec -i ch-regime clickhouse-client \
  --user "$CH_USER" --password "$CH_PASSWORD" \
  --max_insert_block_size 10000 --max_memory_usage 250000000 --max_insert_threads 1 \
  --query "INSERT INTO ods.data_quality_metric FORMAT TSVWithNames" < <(tr -d '\r' < "$SRC") || exit 1
echo "INSERT OK"