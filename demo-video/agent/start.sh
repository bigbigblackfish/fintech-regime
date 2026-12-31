#!/usr/bin/env bash
# 启动演示视频宿主机 agent（监听 0.0.0.0:8099，供容器经 host.docker.internal 访问）。
# 前置：项目根目录 .env 已设置 LLM_CONFIG_SECRET；.venv-test 已装 uvicorn/cryptography。
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
PY="$ROOT/.venv-test/Scripts/python.exe"
echo "启动 demo-video-agent: http://127.0.0.1:8099/health（监听 0.0.0.0，需 X-DV-Token）"
exec "$PY" -m uvicorn agent:app --host 0.0.0.0 --port 8099
