#!/usr/bin/env bash
# 任务一定时调度：每分钟 tick 计划 + 消费一条队列（建议 crontab * * * * *）
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
PY="${ROOT}/.venv-test/bin/python"
[[ -x "$PY" ]] || PY=python3
exec "$PY" deploy/seed/realdata/ingestion_runner.py --once
