#!/bin/bash
# ============================================================
# MySQL 业务数据导入（一次性容器，幂等）
#
# 门条件：regime 库的 ingestion_watermark 没有行，才导入 dump。
#   - 有行 = 这台机器上已经在采集/已有数据 → 跳过，绝不覆盖（AGENTS §0-3）
#   - 无行 = 空库首启 → 导入 data/mysql/*.sql（dump 制作为 REPLACE 语义）
#
# 数据文件缺失时直接成功退出：允许只带镜像的纯环境演练。
# ============================================================
set -uo pipefail
say() { printf '[mysql-data-init] %s\n' "$*"; }

: "${MYSQL_HOST:=mysql}"
: "${MYSQL_DATABASE:=regime}"

if [ -z "${MYSQL_USER:-}" ] || [ -z "${MYSQL_PASSWORD:-}" ]; then
  say "缺 MYSQL_USER / MYSQL_PASSWORD，跳过"
  exit 0
fi

DUMP="$(ls -1 /data/*.sql 2>/dev/null | head -1 || true)"
if [ -z "$DUMP" ]; then
  say "/data 下没有 *.sql，跳过（纯镜像演练）"
  exit 0
fi

mysql_cli() { mysql --default-character-set=utf8mb4 -h "$MYSQL_HOST" -u "$MYSQL_USER" -p"$MYSQL_PASSWORD" "$@"; }

say "等待 MySQL 可连接..."
for i in $(seq 1 60); do
  if mysql_cli -e 'SELECT 1' >/dev/null 2>&1; then break; fi
  [ "$i" -eq 60 ] && { say "MySQL 60 次重试仍不可连，放弃"; exit 1; }
  sleep 2
done

# ---- 门条件 ----------------------------------------------------------------
ROWS="$(mysql_cli -N -B -e "SELECT COUNT(*) FROM ${MYSQL_DATABASE}.ingestion_watermark" 2>/dev/null || echo missing)"
case "$ROWS" in
  missing) say "ingestion_watermark 不存在：建表尚未完成，跳过（先让 mysql initdb 跑完）"; exit 0 ;;
  0)       say "水位表为空 → 需要导入" ;;
  *)       say "已有 $ROWS 条水位记录 → 判定非空库，跳过导入"; exit 0 ;;
esac

# ---- 导入 ------------------------------------------------------------------
say "导入 $DUMP（$(du -h "$DUMP" | cut -f1)）"
if mysql_cli "$MYSQL_DATABASE" < "$DUMP"; then
  TOTAL="$(mysql_cli -N -B -e "SELECT COUNT(*) FROM ${MYSQL_DATABASE}.ingestion_watermark" 2>/dev/null || echo '?')"
  say "完成。水位记录数=$TOTAL"
else
  say "导入失败（dump 与目标库版本是否一致？）"
  exit 1
fi
