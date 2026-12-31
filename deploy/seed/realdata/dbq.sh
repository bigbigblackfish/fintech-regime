#!/usr/bin/env bash
# 统一数据库查询助手（只读）
# 用法:
#   ./dbq.sh ch  "SELECT 1"                 # ClickHouse
#   ./dbq.sh my "SELECT 1"                 # MySQL
#   ./dbq.sh chcsv "SELECT ..." out.csv    # ClickHouse 导出 CSV
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
# 去掉 \r：CRLF 的 .env 空行会被 bash 当成命令（$'\r': command not found）。
set -a; . <(tr -d '\r' < "$ROOT/.env"); set +a

_mode="${1:-}"; _sql="${2:-}"
case "$_mode" in
  ch)
    curl -s -u "${CH_USER}:${CH_PASSWORD}" \
      --data-binary "$_sql" "http://localhost:${CH_HTTP_PORT:-8123}/"
    ;;
  my)
    docker exec -i mysql-regime mysql \
      -uroot -p"${MYSQL_ROOT_PASSWORD}" "${MYSQL_DATABASE:-regime}" -N -B -e "$_sql"
    ;;
  chcsv)
    _out="${3:-/tmp/ch_out.csv}"
    curl -s -u "${CH_USER}:${CH_PASSWORD}" \
      --data-binary "$_sql WITH FORMAT CSVWithNames" \
      "http://localhost:${CH_HTTP_PORT:-8123}/" > "$_out"
    echo "written: $_out ($(wc -l < "$_out") lines)"
    ;;
  *)
    echo "usage: $0 {ch|my|chcsv} 'SQL' [outfile]" >&2
    exit 2
    ;;
esac