#!/usr/bin/env bash
# 交付审核：一键启动之后，接口、表和存量数据还要过这一关。
#
# 用法（仓库根目录，Git Bash / macOS / Ubuntu）：
#   bash deploy/audit/check_delivery.sh
#
# 退出码 0：规定接口返回可用状态，规定表都在，核心存量表有行。
# 退出码 1：缺表、接口不是约定状态，或核心存量表是 0 行。
#
# 约定：业务 GET 必须是 HTTP 200。表在但没有行时，接口可以返回 200，
# 正文 status 为 NO_DATA 或 EMPTY。缺表导致的 500 / 503 算失败。
# 无令牌访问行情必须是 401。
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

if [ ! -f .env ]; then
  echo "[FAIL] 缺少 .env，先执行 bash start.sh"
  exit 1
fi

set -a
# shellcheck disable=SC1091
. ./.env
set +a

WEB_PORT="${WEB_PORT:-5173}"
BODY="${TMPDIR:-/tmp}/regime-audit-body.json"
api_fail=0
struct_fail=0
stock_fail=0
api_ok=0
struct_ok=0
stock_ok=0

ok_line() { printf '  [ok]   %s\n' "$1"; }
bad_line() { printf '  [FAIL] %s\n' "$1"; }

ch_q() {
  docker exec ch-regime clickhouse-client --user "$CH_USER" --password "$CH_PASSWORD" -q "$1" 2>/dev/null
}

my_q() {
  docker exec mysql-regime mysql -uroot "-p${MYSQL_ROOT_PASSWORD}" --default-character-set=utf8mb4 \
    -N -B regime -e "$1" 2>/dev/null
}

# check_table <engine:ch|my> <qualified-or-name> <stock:1|0>
check_table() {
  local engine="$1" name="$2" stock="$3"
  local exists rows label
  if [ "$engine" = "ch" ]; then
    local db="${name%%.*}" tbl="${name#*.}"
    exists="$(ch_q "SELECT count() FROM system.tables WHERE database='${db}' AND name='${tbl}'")"
    exists="$(printf '%s' "$exists" | tr -d '[:space:]')"
    label="$name"
    if [ "$exists" != "1" ]; then
      bad_line "缺表 $label"
      struct_fail=$((struct_fail + 1))
      [ "$stock" = "1" ] && stock_fail=$((stock_fail + 1))
      return
    fi
    rows="$(ch_q "SELECT count() FROM ${name}")"
  else
    exists="$(my_q "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='regime' AND table_name='${name}'")"
    exists="$(printf '%s' "$exists" | tr -d '[:space:]')"
    label="regime.${name}"
    if [ "$exists" != "1" ]; then
      bad_line "缺表 $label"
      struct_fail=$((struct_fail + 1))
      [ "$stock" = "1" ] && stock_fail=$((stock_fail + 1))
      return
    fi
    rows="$(my_q "SELECT COUNT(*) FROM \`${name}\`")"
  fi
  rows="$(printf '%s' "$rows" | tr -d '[:space:]')"
  rows="${rows:-0}"
  struct_ok=$((struct_ok + 1))
  if [ "$stock" = "1" ]; then
    if [ "$rows" -gt 0 ] 2>/dev/null; then
      ok_line "$label  行数=$rows"
      stock_ok=$((stock_ok + 1))
    else
      bad_line "$label  行数=0（表在，存量未入库，页面只能看到空结果）"
      stock_fail=$((stock_fail + 1))
    fi
  else
    ok_line "$label  行数=$rows"
  fi
}

echo "=== 1. 登录 ==="
TOKEN="$(docker exec feature-svc python -c '
import json, os, urllib.request
body = json.dumps({"username":"analyst","password":os.environ["ANALYST_PASSWORD"]}).encode()
req = urllib.request.Request(
    "http://127.0.0.1:8002/api/v1/auth/login",
    data=body,
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req, timeout=20) as r:
    print(json.load(r).get("access_token", ""), end="")
' 2>/dev/null || true)"
if [ -z "$TOKEN" ]; then
  bad_line "分析师登录未返回令牌"
  exit 1
fi
ok_line "分析师登录"

# hit <名称> <url> <期望码> [auth:1|0]
hit() {
  local name="$1" url="$2" want="$3" auth="${4:-1}"
  local code status
  if [ "$auth" = "1" ]; then
    code="$(curl -s -o "$BODY" -w '%{http_code}' -m 25 \
      -H "Authorization: Bearer $TOKEN" "$url" || true)"
  else
    code="$(curl -s -o "$BODY" -w '%{http_code}' -m 25 "$url" || true)"
  fi
  status="$(sed -n 's/.*"status"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$BODY" 2>/dev/null | head -1)"
  if [ "$code" = "$want" ]; then
    if [ -n "$status" ]; then
      ok_line "$name  HTTP $code  status=$status"
    else
      ok_line "$name  HTTP $code"
    fi
    api_ok=$((api_ok + 1))
  else
    bad_line "$name  HTTP ${code:-000}  期望 $want${status:+  status=$status}"
    api_fail=$((api_fail + 1))
  fi
}

echo
echo "=== 2. 接口（业务 GET 期望 200；无令牌行情期望 401） ==="
hit "web /" "http://127.0.0.1:${WEB_PORT}/" 200 0
hit "data /health" "http://127.0.0.1:8001/health" 200 0
hit "data /ready" "http://127.0.0.1:8001/ready" 200 0
hit "feat /health" "http://127.0.0.1:8002/health" 200 0
hit "feat /ready" "http://127.0.0.1:8002/ready" 200 0
hit "alert /health" "http://127.0.0.1:8003/health" 200 0
hit "comp /health" "http://127.0.0.1:8004/health" 200 0
hit "comp /ready" "http://127.0.0.1:8004/ready" 200 0
hit "bars 无令牌" "http://127.0.0.1:8001/api/v1/bars?symbol=600519.SH&limit=1" 401 0

hit "bars" "http://127.0.0.1:8001/api/v1/bars?symbol=600519.SH&limit=3" 200
hit "breadth" "http://127.0.0.1:8001/api/v1/breadth?limit=5" 200
hit "data features" "http://127.0.0.1:8001/api/v1/features?symbol=000300.SH&limit=3" 200
hit "lineage" "http://127.0.0.1:8001/api/v1/lineage/dws.daily_features/vol_20d" 200
hit "quality" "http://127.0.0.1:8001/api/v1/quality?limit=5" 200
hit "quality report" "http://127.0.0.1:8001/api/v1/quality/report" 200
hit "watermarks" "http://127.0.0.1:8001/api/v1/ingestion/watermarks" 200
hit "timeseries" "http://127.0.0.1:8001/api/v1/ingestion/timeseries-summary" 200
hit "schedules" "http://127.0.0.1:8001/api/v1/ingestion/schedules" 200
hit "batches" "http://127.0.0.1:8001/api/v1/ingestion/batches?limit=5" 200
hit "jobs" "http://127.0.0.1:8001/api/v1/ingestion/jobs?limit=5" 200
hit "mcp servers" "http://127.0.0.1:8001/api/v1/mcp/servers" 200
hit "mcp bindings" "http://127.0.0.1:8001/api/v1/mcp/schedule-bindings" 200
hit "mcp tools" "http://127.0.0.1:8001/api/v1/mcp/tools?limit=5" 200
hit "mcp playbook" "http://127.0.0.1:8001/api/v1/mcp/playbook" 200
hit "crossasset targets" "http://127.0.0.1:8001/api/v1/ingestion/crossasset-targets" 200
hit "crossasset snapshot" "http://127.0.0.1:8001/api/v1/ingestion/crossasset-snapshot" 200
hit "unstruct" "http://127.0.0.1:8001/api/v1/ingestion/unstruct-snapshot?limit=3" 200

hit "feat catalog" "http://127.0.0.1:8002/api/v1/features" 200
hit "leakage" "http://127.0.0.1:8002/api/v1/point-in-time/leakage-check" 200
hit "point-in-time" "http://127.0.0.1:8002/api/v1/point-in-time/2026-09-30" 200
hit "regime day" "http://127.0.0.1:8002/api/v1/regime/2026-09-30" 200
hit "regime history" "http://127.0.0.1:8002/api/v1/regime/history?frm=2026-04-01&to=2026-09-30" 200
hit "hmm regimes" "http://127.0.0.1:8002/api/v1/model/regimes?frm=2026-04-01&to=2026-09-30&limit=5" 200
hit "hmm latest" "http://127.0.0.1:8002/api/v1/model/regime/latest" 200
hit "model compare" "http://127.0.0.1:8002/api/v1/model/compare?frm=2026-04-01&to=2026-09-30" 200
hit "changepoints" "http://127.0.0.1:8002/api/v1/model/changepoints" 200
hit "factor scores" "http://127.0.0.1:8002/api/v1/model/factor-scores?trade_date=2026-09-30&limit=5" 200
hit "metrics" "http://127.0.0.1:8002/api/v1/model/metrics" 200
hit "hot features" "http://127.0.0.1:8002/api/v1/features/hot?symbol=000300.SH" 200
hit "pca" "http://127.0.0.1:8002/api/v1/model/pca?limit=5" 200
hit "anomalies" "http://127.0.0.1:8002/api/v1/model/anomalies?limit=5" 200
hit "allocation" "http://127.0.0.1:8002/api/v1/model/allocation" 200
hit "asset states" "http://127.0.0.1:8002/api/v1/model/asset-states" 200
hit "invest board" "http://127.0.0.1:8002/api/v1/model/invest-board" 200
hit "graphql ide" "http://127.0.0.1:8002/graphql" 200 0

GQL_CODE="$(curl -s -o "$BODY" -w '%{http_code}' -m 25 \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"query":"{ dashboard(trade_date: \"2026-09-30\") { status } }"}' \
  "http://127.0.0.1:8002/graphql" || true)"
if [ "$GQL_CODE" = "200" ]; then
  ok_line "graphql dashboard  HTTP 200"
  api_ok=$((api_ok + 1))
else
  bad_line "graphql dashboard  HTTP ${GQL_CODE:-000}  期望 200"
  api_fail=$((api_fail + 1))
fi

hit "alert rules" "http://127.0.0.1:8003/api/v1/rules" 200
hit "policies" "http://127.0.0.1:8004/api/v1/policies" 200
hit "audit" "http://127.0.0.1:8004/api/v1/audit?limit=10" 200
hit "notice" "http://127.0.0.1:8004/api/v1/disclosure/notice" 200

echo
echo "=== 3. 表存在（核心表另外要求行数 > 0） ==="
echo "-- ClickHouse --"
check_table ch ods.market_bar 1
check_table ch ods.market_bar_reject 0
check_table ch ods.market_bar_backup 0
check_table ch ods.market_breadth 0
check_table ch ods.macro_indicator 1
check_table ch ods.data_quality_metric 1
check_table ch dwd.bar_daily 1
check_table ch dwd.macro_indicator 0
check_table ch dws.daily_features 1
check_table ch dws.daily_features_flink 0
check_table ch dws.stock_factor_score 0
check_table ch ads.regime_verdict 1
check_table ch ads.regime_hmm 1
check_table ch ads.changepoint_segment 0
check_table ch ads.model_metric 0
check_table ch ads.pca_daily 0
check_table ch ads.anomaly_daily 0
check_table ch ads.market_structure_daily 0

echo "-- MySQL regime --"
check_table my field_lineage 0
check_table my feature_registry 1
check_table my audit_log 0
check_table my dataset_contract 0
check_table my dim_instrument 1
check_table my dim_calendar 0
check_table my ods_macro_indicator 0
check_table my ods_news 1
check_table my ods_news_sentiment 0
check_table my ods_fund_flow_daily 0
check_table my ods_northbound_daily 0
check_table my ingestion_watermark 0
check_table my ingestion_batch 0
check_table my ingestion_batch_item 0
check_table my ingestion_schedule 0
check_table my ingestion_job 0
check_table my ods_document 0
check_table my mcp_tool_catalog 1
check_table my mcp_tool_playbook 0
check_table my source_availability_probe 0
check_table my data_defect_register 0
check_table my ods_macro_backup 0
check_table my ods_news_backup 0
check_table my ods_document_backup 0
check_table my ods_sentiment_proxy_backup 0

rm -f "$BODY"

echo
echo "=== 4. 汇总 ==="
printf '  接口通过 %s，失败 %s\n' "$api_ok" "$api_fail"
printf '  表存在通过 %s，缺表 %s\n' "$struct_ok" "$struct_fail"
printf '  存量有行 %s，空表 %s\n' "$stock_ok" "$stock_fail"

if [ "$stock_fail" -gt 0 ]; then
  echo
  echo "  存量在 deploy/seed/realdata/raw 与 stage。当前库是空的时，按这个顺序灌入："
  echo "    cd deploy/seed/realdata"
  echo "    python etl_transform.py"
  echo "    bash load_real_data.sh"
  echo "    python refresh_dwd.py"
  echo "    python rebuild_daily_features.py"
  echo "    python load_model_results.py"
  echo "  灌完再跑本脚本。不要用合成种子冒充行情。"
fi

if [ "$api_fail" -eq 0 ] && [ "$struct_fail" -eq 0 ] && [ "$stock_fail" -eq 0 ]; then
  echo "  交付审核通过"
  exit 0
fi
echo "  交付审核未通过"
exit 1
