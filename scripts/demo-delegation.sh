#!/usr/bin/env bash
# MAOP 五分钟 demo：从零到一笔可审计委托（真实调用，非 mock）。
#
# 用法：
#   scripts/demo-delegation.sh                 # 直接执行（scopes 非空，无需审批）
#   scripts/demo-delegation.sh --approve       # 走审批链（pending → approve）
#   BASE_URL=http://127.0.0.1:9079 ADAPTER=opencode TASK="Reply with exactly: DEMO-OK" \
#     scripts/demo-delegation.sh
#
# 前置：MAOP dashboard 已启动（默认 http://127.0.0.1:9079）。
# 依赖：curl + python3（JSON 解析，无需 jq；可用 PYTHON 覆盖解释器路径）。

set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:9079}"
ADAPTER="${ADAPTER:-opencode}"
TASK="${TASK:-Reply with exactly: DEMO-OK}"
SCOPES="${SCOPES:-read}"
PYTHON="${PYTHON:-python3}"

MODE="direct"
if [ "${1:-}" = "--approve" ]; then
  MODE="approve"
fi

pyfield() {  # pyfield '<python expr on d>'  (stdin: JSON)
  "$PYTHON" -c "import json,sys; d=json.load(sys.stdin); print($1)"
}

echo "== 1/4 健康检查（$BASE_URL）=="
curl -sf -m 5 "$BASE_URL/api/health" | pyfield "d['status']" | sed 's/^/  server: /'

echo "== 2/4 提交委托（adapter=$ADAPTER, mode=$MODE）=="
if [ "$MODE" = "approve" ]; then
  BODY=$(printf '{"delegator":"demo","delegatee_app":"%s","task":"%s","timeout":240}' \
    "$ADAPTER" "$TASK")
else
  BODY=$(printf '{"delegator":"demo","delegatee_app":"%s","task":"%s","scopes":["%s"],"timeout":240}' \
    "$ADAPTER" "$TASK" "$SCOPES")
fi
RESP=$(curl -sf -m 30 -X POST "$BASE_URL/api/engine/delegate" \
  -H "Content-Type: application/json" -d "$BODY")
ID=$(printf '%s' "$RESP" | pyfield "d['delegation_id']")
STATUS=$(printf '%s' "$RESP" | pyfield "d['status']")
echo "  delegation: $ID"
echo "  status:     $STATUS"

echo "== 3/4 执行 =="
if [ "$MODE" = "approve" ]; then
  echo "  审批链：pending → approve（CAS：并发批准唯一赢家，败者 409）"
  curl -sf -m 280 -X POST "$BASE_URL/api/engine/delegate/$ID/approve" \
    | pyfield "d.get('status', '?')" | sed 's/^/  approve: /'
else
  echo "  直接执行（scopes 非空，无需审批）"
fi

echo "== 4/4 审计结果（GET /api/engine/delegations/$ID）=="
curl -sf -m 10 "$BASE_URL/api/engine/delegations/$ID" | "$PYTHON" -c '
import json, sys
d = json.load(sys.stdin)
dlg = d.get("delegation") or {}
print("  status:    ", dlg.get("status"))
print("  approval:  ", dlg.get("approval_state"))
print("  artifact:  ", dlg.get("artifact_id") or "-")
print("  tenant:    ", repr(dlg.get("tenant_id") or ""))
print("  usage:     ", dlg.get("usage_json") or "(无 usage 出口，如实为空)")
print("  cost_usd:  ", d.get("cost_usd"))
'
echo "完成。审计链可在 dashboard「治理 → 委托链」查看：$BASE_URL"
