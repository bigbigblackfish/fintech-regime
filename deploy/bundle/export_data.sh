#!/bin/bash
# ============================================================
# 开发机侧：导出业务数据到 data/（形态 A：逻辑导出）
#
#   ./export_data.sh                导出全部（CH 全层 + MySQL + MinIO）
#   ./export_data.sh --ch-only      只导 ClickHouse
#   ./export_data.sh --demo 3       只导近 3 个月行情（体积小，适合包一演示）
#
# 产出目录布局（与 docker-compose.deploy.yml 的 data-init 对应）：
#   data/clickhouse/<db>.<table>.native.zst
#   data/mysql/regime.sql
#   data/minio/regime-raw.tar
#
# 要求：
#   · 源栈在跑（clickhouse / mysql / minio 容器存在）
#   · ClickHouse 侧 zstd 在容器内有（镜像自带 clickhouse-client，zstd 若无则回退未压缩）
# ============================================================
set -uo pipefail
cd "$(dirname "$0")"

ROOT="$(cd ../.. && pwd)"
OUT="${DATA_DIR:-$ROOT/dist/data}"
MODE=all
DEMO_MONTHS=""

while [ $# -gt 0 ]; do
  case "$1" in
    --ch-only)  MODE=ch ;;
    --mysql-only) MODE=mysql ;;
    --minio-only) MODE=minio ;;
    --demo)     DEMO_MONTHS="${2:-3}"; shift ;;
    *) echo "未知参数 $1"; exit 1 ;;
  esac
  shift
done

say() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
ok()  { printf '  \033[32mOK\033[0m %s\n' "$*"; }
bad() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; }
die() { bad "$*"; exit 1; }

CTR_CH="ch-regime"; CTR_MY="mysql-regime"; CTR_MN="minio-regime"
for c in $CTR_CH $CTR_MY $CTR_MN; do
  docker inspect "$c" >/dev/null 2>&1 || die "容器 $c 不存在（先把源栈 docker compose up -d 跑起来）"
done

# 读 .env 拿口令（源栈在仓库根）
set -a; . "$ROOT/.env" 2>/dev/null || true; set +a
: "${CH_USER:=regime}"; : "${MYSQL_USER:=regime}"

chq() { docker exec "$CTR_CH" clickhouse-client --user "$CH_USER" --password "${CH_PASSWORD:-}" --query "$1"; }

# ---------- ClickHouse ------------------------------------------------------
export_ch() {
  say "ClickHouse 全层导出"
  mkdir -p "$OUT/clickhouse"
  local dbs=(ods dwd dws ads gyzq_ods)
  local where_clause="" total=0
  if [ -n "$DEMO_MONTHS" ]; then
    where_clause="WHERE trade_date >= today() - INTERVAL ${DEMO_MONTHS} MONTH"
    ok "演示模式：仅近 ${DEMO_MONTHS} 个月（仅对含 trade_date 的表生效）"
  fi
  for db in "${dbs[@]}"; do
    if ! chq "EXISTS DATABASE $db" >/dev/null 2>&1; then
      printf '  跳过库 %s（不存在）\n' "$db"; continue
    fi
    mapfile -t tables < <(chq "SELECT name FROM system.tables WHERE database='$db' ORDER BY name")
    for t in "${tables[@]}"; do
      [ -z "$t" ] && continue
      local f="$OUT/clickhouse/$db.$t.native.zst"
      local sel="SELECT * FROM $db.$t"
      # 只对有 trade_date 的表应用演示窗口
      if [ -n "$where_clause" ] && chq "SELECT hasColumnInTable('$db','$t','trade_date')" 2>/dev/null | grep -q '^1$'; then
        sel="$sel $where_clause"
      fi
      printf '  %-42s ' "$db.$t"
      if docker exec "$CTR_CH" sh -c "set -o pipefail; clickhouse-client --user $CH_USER --password '${CH_PASSWORD:-}' --query \"$sel FORMAT Native\" | zstd -q -T0 -o /tmp/dump.zst" 2>/dev/null \
         && docker cp "$CTR_CH:/tmp/dump.zst" "$f" >/dev/null 2>&1 \
         && docker exec "$CTR_CH" rm -f /tmp/dump.zst; then
        printf '%s\n' "$(du -h "$f" | cut -f1)"
        total=$((total+1))
      else
        printf '失败\n'
      fi
    done
  done
  ok "导出 $total 张表 → $OUT/clickhouse"
}

# ---------- MySQL -----------------------------------------------------------
export_mysql() {
  say "MySQL 数据导出（REPLACE 语义、仅数据不建表）"
  mkdir -p "$OUT/mysql"
  local f="$OUT/mysql/regime.sql"
  if docker exec "$CTR_MY" sh -c "mysqldump -uroot -p\"\${MYSQL_ROOT_PASSWORD}\" \
        --single-transaction --quick --no-create-info --replace --skip-triggers \
        --default-character-set=utf8mb4 regime" > "$f" 2>/dev/null; then
    ok "导出 $(du -h "$f" | cut -f1) → $f"
  else
    bad "mysqldump 失败"
  fi
}

# ---------- MinIO -----------------------------------------------------------
export_minio() {
  say "MinIO 对象导出"
  mkdir -p "$OUT/minio"
  # MinIO 镜像不含 mc，用 ingestion-worker 镜像里的 python SDK 导出
  local tar="$OUT/minio/regime-raw.tar"
  docker run --rm --network "$(docker inspect -f '{{range $k,$v := .NetworkSettings.Networks}}{{$k}}{{end}}' "$CTR_MN")" \
    -e MINIO_ENDPOINT=minio:9000 -e MINIO_USER="$MINIO_USER" -e MINIO_PASSWORD="${MINIO_PASSWORD:-}" \
    -v "$OUT/minio:/out" \
    --entrypoint python3 fintech-regime-ingestion-worker:latest - <<'PY'
import os, tarfile
from minio import Minio
c = Minio(os.environ["MINIO_ENDPOINT"], access_key=os.environ["MINIO_USER"],
          secret_key=os.environ["MINIO_PASSWORD"], secure=False)
with tarfile.open("/out/regime-raw.tar", "w") as tf:
    n = 0
    for obj in c.list_objects("regime-raw", recursive=True):
        resp = c.get_object("regime-raw", obj.object_name)
        data = resp.read()
        resp.close(); resp.release_conn()
        import io
        ti = tarfile.TarInfo("regime-raw/" + obj.object_name)
        ti.size = len(data)
        tf.addfile(ti, io.BytesIO(data))
        n += 1
print(f"exported {n} objects")
PY
  if [ -f "$tar" ]; then ok "$(du -h "$tar" | cut -f1) → $tar"; else bad "MinIO 导出失败"; fi
}

case "$MODE" in
  ch)    export_ch ;;
  mysql) export_mysql ;;
  minio) export_minio ;;
  all)   export_ch; export_mysql; export_minio ;;
esac

say "总计"
du -sh "$OUT"/* 2>/dev/null | sed 's/^/  /'
printf '\n下一步：./pack.sh 组装交付目录\n'
