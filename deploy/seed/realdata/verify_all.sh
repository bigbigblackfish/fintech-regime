#!/usr/bin/env bash
# 端到端回归：所有服务的健康检查 + 关键接口
set -uo pipefail
pass=0; fail=0
chk() { # chk <名称> <期望> <实际>
  if [ "$2" == "$3" ]; then printf '  [ok]   %-42s %s\n' "$1" "$3"; pass=$((pass+1));
  else printf '  [FAIL] %-42s got=%s want=%s\n' "$1" "$3" "$2"; fail=$((fail+1)); fi
}
code() { curl -s -o /tmp/_r.json -w '%{http_code}' -m 25 "$1"; }
authcode() { curl -s -o /tmp/_r.json -w '%{http_code}' -m 25 -H "Authorization: Bearer $TOKEN" "$1"; }

echo "=== 1. 服务健康 ==="
for p in 8001 8002 8003 8004; do
  chk "port $p /health" "200" "$(code http://localhost:$p/health)"
done
chk "web-regime 5173" "200" "$(code http://localhost:5173/)"

echo
echo "=== 1b. 登录 ==="
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
PY="$ROOT/.venv-test/bin/python"
[ -x "$PY" ] || PY=python3
ANALYST_PASSWORD="$(python3 - "$ROOT/.env" <<'PY'
import sys
from pathlib import Path
for line in Path(sys.argv[1]).read_text().splitlines():
    if line.startswith("ANALYST_PASSWORD="):
        print(line.split("=", 1)[1].strip())
        break
PY
)"
INTERN_PASSWORD="$(python3 - "$ROOT/.env" <<'PY'
import sys
from pathlib import Path
for line in Path(sys.argv[1]).read_text().splitlines():
    if line.startswith("INTERN_PASSWORD="):
        print(line.split("=", 1)[1].strip())
        break
PY
)"
login() {
  curl -s -m 25 -X POST http://localhost:8002/api/v1/auth/login \
    -H 'Content-Type: application/json' \
    -d "{\"username\":\"$1\",\"password\":\"$2\"}"
}
TOKEN="$(login analyst "$ANALYST_PASSWORD" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("access_token",""))')"
INTERN_TOKEN="$(login intern "$INTERN_PASSWORD" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("access_token",""))')"
export TOKEN INTERN_TOKEN
if [ -z "$TOKEN" ] || [ -z "$INTERN_TOKEN" ]; then
  echo "  [FAIL] 登录未返回令牌"
  exit 1
fi
echo "  [ok]   分析师与实习生登录"
chk "bars 无令牌" "401" "$(code 'http://localhost:8001/api/v1/bars?symbol=600519.SH&limit=1')"
code() { authcode "$@"; }

echo
echo "=== 2. data-svc 数据读回 ==="
chk "bars 600519.SH" "200" "$(code 'http://localhost:8001/api/v1/bars?symbol=600519.SH&limit=3')"
chk "features 600519.SH" "200" "$(code 'http://localhost:8001/api/v1/features?symbol=600519.SH&limit=3')"
chk "features 000300.SH(seed)" "200" "$(code 'http://localhost:8001/api/v1/features?symbol=000300.SH&limit=2')"
chk "quality 行情" "200" "$(code 'http://localhost:8001/api/v1/quality?limit=50')"
chk "quality 宏观(含BREACH)" "200" "$(code 'http://localhost:8001/api/v1/quality?dataset=ods.macro_indicator&limit=20')"
chk "quality 非法表名被拒" "400" "$(code 'http://localhost:8001/api/v1/quality?dataset=drop.table')"
chk "lineage 特征" "200" "$(code 'http://localhost:8001/api/v1/lineage/dws.daily_features/vol_20d')"

echo
echo "=== 3. feature-svc 时点正确性 ==="
chk "leakage-check" "200" "$(code 'http://localhost:8002/api/v1/point-in-time/leakage-check')"
chk "point-in-time 单日" "200" "$(code 'http://localhost:8002/api/v1/point-in-time/2026-09-30')"
chk "regime 单日" "200" "$(code 'http://localhost:8002/api/v1/regime/2026-09-30')"
chk "regime history" "200" "$(code 'http://localhost:8002/api/v1/regime/history?frm=2026-08-01&to=2026-09-30')"

echo
echo "=== 4. 关键内容断言 ==="
$PY - <<'PYEOF'
import json, os, urllib.request, sys
def get(u):
    req = urllib.request.Request(u, headers={"Authorization": "Bearer " + os.environ["TOKEN"]})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read())
B = "http://localhost:8001"; F = "http://localhost:8002"
f = get(f"{B}/api/v1/features?symbol=600519.SH&limit=5")
st = [x["pmi_staleness_days"] for x in f]
ok = all(s >= 0 for s in st)
print(f"  [{'ok' if ok else 'FAIL'}]   staleness 非负                        {st}")
s = get(f"{F}/api/v1/point-in-time/leakage-check")
print(f"  [{'ok' if s['status']=='PASS' else 'FAIL'}]   leakage-check status={s['status']}  rows={s['rows_checked']}")
p = get(f"{F}/api/v1/point-in-time/2026-09-30")
print(f"  [{'ok' if p['proof']['no_lookahead'] else 'FAIL'}]   PIT proof.no_lookahead={p['proof']['no_lookahead']}  rejected={len(p['rejected_as_lookahead'])}")
v = get(f"{F}/api/v1/regime/2026-09-30")["verdict"]
print(f"  [{'ok' if v['model_version']=='regime-rule-v1' else 'FAIL'}]   model_version={v['model_version']}（规则基线已标注）")
q = get(f"{B}/api/v1/quality?limit=100")
br = [x for x in q if x.get("is_breached")]
print(f"  [ok]   quality(默认) 返回 {len(q)} 条，其中 BREACH {len(br)} 条：{[b['metric_name'] for b in br]}")

# ── 模型层质量探针必须可见 ──
# 这条断言守住一次真实修复：data-svc 的 QUALITY_DATASETS 白名单原先只含
# 行情/宏观/特征四张表，模型层的 3 个 BREACH（HMM 过拟合等）在接口上完全看不见，
# 质量页显示「BREACH 0 条」，恰好把最该暴露的局限藏了起来。
qh = get(f"{B}/api/v1/quality?dataset=ads.regime_hmm&limit=50")
brh = [x for x in qh if x.get("is_breached")]
ok_h = len(qh) > 0 and len(brh) > 0
print(f"  [{'ok' if ok_h else 'FAIL'}]   模型层质量探针可见：返回 {len(qh)} 条 / BREACH {len(brh)} 条")
for b in brh:
    print(f"           - BREACH {b['metric_name']} = {b['metric_value']}")

qs = get(f"{B}/api/v1/quality?dataset=dws.stock_factor_score&limit=50")
print(f"  [{'ok' if len(qs) > 0 else 'FAIL'}]   因子打分质量探针可见：{len(qs)} 条")

# ── 模型层 API 断言 ──
ml = get(f"{F}/api/v1/model/regime/latest")
ok_ml = ml.get("status") == "OK" and ml.get("kind") == "statistical_model"
print(f"  [{'ok' if ok_ml else 'FAIL'}]   模型 API：latest={ml.get('regime_label')} "
      f"model_version={ml.get('model_version')} kind={ml.get('kind')}")

cmp_ = get(f"{F}/api/v1/model/compare?frm=2026-07-01&to=2026-09-30")
ok_cmp = (cmp_.get("baseline", {}).get("kind") == "rule_based_baseline"
          and cmp_.get("hmm", {}).get("kind") == "statistical_model")
print(f"  [{'ok' if ok_cmp else 'FAIL'}]   规则基线与 HMM 分列："
      f"baseline={cmp_.get('baseline',{}).get('model_version')}"
      f"({cmp_.get('baseline',{}).get('kind')}) vs "
      f"hmm={cmp_.get('hmm',{}).get('model_version')}"
      f"({cmp_.get('hmm',{}).get('kind')})，一致率={cmp_.get('direction_agreement_rate')}")

mt = get(f"{F}/api/v1/model/metrics?group=oos")
has_ratio = any("oos_is_ratio" in g
                for mv in mt.get("models", {}).values()
                for g in mv.values() if isinstance(g, dict))
print(f"  [{'ok' if has_ratio else 'FAIL'}]   模型指标含过拟合判定 oos_is_ratio")

fs = get(f"{F}/api/v1/model/factor-scores?trade_date=2026-09-30&limit=5")
ok_fs = fs.get("status") == "OK" and fs.get("count", 0) > 0
print(f"  [{'ok' if ok_fs else 'FAIL'}]   横截面打分 API：{fs.get('count')} 只个股")
PYEOF

echo
echo "=== 4b. 令牌角色、GraphQL、限流 ==="
export TOKEN
chk "合规策略" "200" "$(authcode http://localhost:8004/api/v1/policies)"
ANALYST_EXPORT="$(curl -s -o /tmp/_exp.json -w '%{http_code}' -m 25 -X POST http://localhost:8004/api/v1/disclosure/check \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"resource":"weekly_regime_report","payload":{"symbol":"600519.SH","regime":"BEAR","confidence":0.87,"pmi_staleness_days":10}}')"
INTERN_EXPORT="$(curl -s -o /tmp/_exp2.json -w '%{http_code}' -m 25 -X POST http://localhost:8004/api/v1/disclosure/check \
  -H "Authorization: Bearer $INTERN_TOKEN" -H 'Content-Type: application/json' \
  -d '{"resource":"weekly_regime_report","payload":{"symbol":"600519.SH","regime":"BEAR","confidence":0.87,"pmi_staleness_days":10}}')"
chk "分析师导出内部字段" "200" "$ANALYST_EXPORT"
chk "实习生导出被拒绝" "403" "$INTERN_EXPORT"
GQL="$(curl -s -o /tmp/_gql.json -w '%{http_code}' -m 25 -X POST http://localhost:8002/graphql \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"query":"query { dashboard(trade_date: \"2026-09-30\") { status hmm_label basis baseline_regime disclosure_notice } }"}')"
chk "GraphQL dashboard" "200" "$GQL"
$PY - <<'PY'
import json
body = json.load(open("/tmp/_gql.json"))
data = (body.get("data") or {}).get("dashboard") or {}
ok = data.get("status") == "OK" and data.get("hmm_label") and data.get("basis")
print(f"  [{'ok' if ok else 'FAIL'}]   GraphQL 含 HMM 标签与依据  label={data.get('hmm_label')}")
if not ok:
    raise SystemExit(1)
PY
hit=""
for i in $(seq 1 110); do
  c="$(curl -s -o /dev/null -w '%{http_code}' -m 10 -H "Authorization: Bearer $TOKEN" http://localhost:8003/api/v1/rules)"
  if [ "$c" = "429" ]; then hit="$i"; break; fi
done
if [ -n "$hit" ]; then echo "  [ok]   限流在第 ${hit} 次返回 429"; else echo "  [FAIL] 连续请求未返回 429"; fail=$((fail+1)); fi

echo
echo "=== 5. 容器状态 ==="
docker ps --format '{{.Names}}\t{{.Status}}' | sort | sed 's/^/  /'
echo
echo "=== 汇总 ==="
echo "  bash 层: pass=$pass fail=$fail"
[ "$fail" -eq 0 ] || exit 1