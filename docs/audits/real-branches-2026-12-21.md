# 真实治理分支：拒绝 / 职责分离 / 取消 / 崩溃恢复 / 租户 / 预算（2026-12-21）

> 真实 FastAPI 路由 + RBAC 状态 + `DelegationLedger`/`CostTracker` SQLite 上记录的
> **6 个非外部 CLI 分支**。真实 CLI completed 样本另见
> [real-dogfood-2026-12-21.md](./real-dogfood-2026-12-21.md)。租户注册表使用内存
> fixture 驱动真实 `execution_block_reason`；预算用真实 `CostTracker` 的 cost_entries
> + 真实 `Dispatcher` 预算门（driver 被替换为必不执行的探针）。

## 运行

```bash
cd py
PYTHONPATH=. python3 scripts/governance_real_branches.py \
  --output-dir ../dogfood-evidence/2026-12-21-real-branches
```

报告 `git_commit=4346ae1751a0f8ca2cc2505dc197271190960966`；6/6 passed。

## 观测

| 分支 | 结果 | 证据 |
|---|---|---|
| `rejected` | HTTP 200 | alice 提交 scopes=[] → admin bob 拒绝：`approval_state=rejected`、`status=canceled`、`decided_by=bob` |
| `self_approval_denied` | HTTP 403 | alice 以 admin 身份自批 → “separation of duties”；行仍 `pending` |
| `manual_cancel` | HTTP 200 | dispatched 行经真实 cancel 路由由 admin bob 取消：`status=canceled` |
| `crash_recovery` | n/a | dispatched + idempotency_key 经启动对账 → 1 行 `failed`、key 清空 |
| `tenant_blocked` | HTTP 403 | 真实 API + `tenant_service.execution_block_reason` 读到内存 registry 里的 suspended 租户；ledger 行数 4→4 未写入 |
| `budget_denied` | exit_code=-6 | CostTracker 真实 SQLite 中 seed $6.00；Dispatcher 读真实 daily limit $5 → “Budget EXCEEDED”；driver 未执行 |

## 证据（workspace，运行期生成）

`F:\Agent\deepseek harness\workspace\dogfood-evidence\2026-12-21-real-branches\`

- JSON 报告：3,199 bytes，SHA-256 `eef6632b01c1fd89c5a84dcfd8497e8724718c554826cb9dff31f63c9c0b6398`
- 独立 ledger DB：16,384 bytes，SHA-256 `eec74e637c2fc3ee933749539c4ad40d01010a208701dc30d1bc3b0f16d4841e`
- 预算 cost DB：4,096 bytes，SHA-256 `e3ba06536f7dbba337dee3c1c5f01b43660ce276abb54c5cee2d5defc5b970aa`

## 真实覆盖合并口径

- 真实 completed：1 笔真实 opencode 只读（独立 ledger，14s，artifact 与 token 一致）
- 真实路由/ledger 非 CLI 分支：6 个（本轮）：rejected / self_approval_denied /
  manual_cancel / crash_recovery / tenant_blocked / budget_denied
- 边界：`tenant_blocked` 的租户记录来自内存 fixture，不是实际企业租户库；`budget_denied`
  的预算状态来自真实 CostTracker SQLite 但 cost entry 是 seed 的，driver 被 stub；
  `manual_cancel` / `crash_recovery` 的初始 dispatched 行由 ledger seed 构造。
  这些是真实路由/状态机的分支证据，不是多租户/生产并发负载证明。
- 旧 12 笔真实 scorecard 快照未并入；所有新证据使用独立 ledger/DB。
