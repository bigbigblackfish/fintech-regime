#!/bin/bash
# ============================================================
# ClickHouse 业务数据导入（一次性容器，幂等）
#
# 门条件：ods.market_bar 行数为 0 才导入（空库首启）。
#   已有数据一律跳过——绝不 TRUNCATE、绝不重写（AGENTS §0-3）。
#
# 数据文件约定（导出一侧保证同名）：
#   /data/<db>.<table>.native.zst   —— SELECT ... FORMAT Native | zstd
#   /data/<db>.<table>.native       —— 未压缩形态也支持
#
# 数据目录缺失时成功退出：允许纯镜像演练。
# ============================================================
set -uo pipefail
say() { printf '[ch-data-init] %s\n' "$*"; }

: "${CH_HOST:=clickhouse}"
: "${CH_USER:=regime}"
: "${CH_PASSWORD:=}"

if [ -z "$CH_PASSWORD" ]; then
  say "缺 CH_PASSWORD，跳过"
  exit 0
fi

shopt -s nullglob
FILES=(/data/*.native.zst /data/*.native)
if [ ${#FILES[@]} -eq 0 ]; then
  say "/data 下没有 *.native[.zst]，跳过（纯镜像演练）"
  exit 0
fi

ch() { clickhouse-client --host "$CH_HOST" --user "$CH_USER" --password "$CH_PASSWORD" "$@"; }

say "等待 ClickHouse 可查询..."
for i in $(seq 1 60); do
  if ch -q 'SELECT 1' >/dev/null 2>&1; then break; fi
  [ "$i" -eq 60 ] && { say "ClickHouse 60 次重试仍不可用，放弃"; exit 1; }
  sleep 2
done

# ---- 门条件 ----------------------------------------------------------------
ROWS="$(ch -q 'SELECT count() FROM ods.market_bar' 2>/dev/null || echo missing)"
case "$ROWS" in
  missing) say "ods.market_bar 不存在：建表未完成，跳过"; exit 0 ;;
  0)       say "ods.market_bar 为空 → 需要导入" ;;
  *)       say "ods.market_bar 已有 $ROWS 行 → 跳过导入"; exit 0 ;;
esac

# ---- 导入 ------------------------------------------------------------------
ok=0; fail=0
for f in "${FILES[@]}"; do
  base="$(basename "$f")"
  # 文件名 → 库.表
  case "$base" in
    *.native.zst) target="${base%.native.zst}" ;;
    *.native)     target="${base%.native}" ;;
    *)            continue ;;
  esac
  if [ "$target" = "ods.market_bar" ]; then :; fi
  say "导入 $target（$(du -h "$f" | cut -f1)）"
  if [ "${f##*.}" = "zst" ]; then
    if zstd -dc "$f" | ch --query "INSERT INTO ${target} FORMAT Native" 2>/dev/null; then ok=$((ok+1)); else fail=$((fail+1)); say "  失败: $target"; fi
  else
    if ch --query "INSERT INTO ${target} FORMAT Native" < "$f" 2>/dev/null; then ok=$((ok+1)); else fail=$((fail+1)); say "  失败: $target"; fi
  fi
done

TOTAL="$(ch -q 'SELECT count() FROM ods.market_bar' 2>/dev/null || echo '?')"
say "完成：成功 $ok / 失败 $fail，ods.market_bar 现有 $TOTAL 行"
[ "$fail" -eq 0 ]
