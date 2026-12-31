#!/usr/bin/env bash
# 一次性：从根目录 mcp.json 提取 Bearer 写入 .env 的 MCP_GATEWAY_TOKEN，并生成 configs/mcp_servers.json
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
SRC="$ROOT/mcp.json"
DST="$ROOT/configs/mcp_servers.json"
EX="$ROOT/configs/mcp_servers.json.example"
if [[ ! -f "$SRC" ]]; then
  echo "无 $SRC，请直接 cp $EX $DST 并编辑 .env"
  exit 1
fi
TOKEN=$(python3 -c "import json; d=json.load(open('$SRC')); s=list(d.get('mcpServers',d).values())[0]; print((s.get('headers') or {}).get('Authorization','').replace('Bearer ','').strip())")
if [[ -z "$TOKEN" ]]; then
  echo "未能从 mcp.json 解析 Bearer token"
  exit 1
fi
cp "$EX" "$DST"
grep -q '^MCP_GATEWAY_TOKEN=' "$ROOT/.env" 2>/dev/null && \
  sed -i.bak "s/^MCP_GATEWAY_TOKEN=.*/MCP_GATEWAY_TOKEN=$TOKEN/" "$ROOT/.env" || \
  echo "MCP_GATEWAY_TOKEN=$TOKEN" >> "$ROOT/.env"
echo "已写入 configs/mcp_servers.json 与 .env MCP_GATEWAY_TOKEN（课堂凭据现随库分发，见交付清单）"
