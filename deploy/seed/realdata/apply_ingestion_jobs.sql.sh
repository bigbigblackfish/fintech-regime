#!/usr/bin/env bash
# 已有库补建 ingestion_job 表（新装 MySQL 会自动跑 06d）
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
# shellcheck disable=SC1091
# 去掉 \r：CRLF 的 .env 空行会被 bash 当成命令（$'\r': command not found）。
set -a; source <(tr -d '\r' < "$ROOT/.env"); set +a
docker exec -i mysql-regime mysql -uroot -p"$MYSQL_ROOT_PASSWORD" regime \
  < "$ROOT/deploy/mysql/init/06d_ingestion_jobs.sql"
echo "ingestion_job 表已就绪"
