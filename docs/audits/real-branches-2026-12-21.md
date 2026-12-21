# 真实治理分支：拒绝 / 职责分离 / 取消 / 崩溃恢复（2026-12-21）

> 这是真实 FastAPI 路由 + RBAC 状态 + `DelegationLedger` 状态机上的 **4 个非 CLI
> 分支**；不执行外部 CLI。真实 CLI completed 样本另见
> [real-dogfood-2026-12-21.md](./real-dogfood-2026-12-21.md)。预算拒绝和租户停用
> 仍只由确定性 drill 覆盖，不冒充真实流量。

## 运行

`py/scripts/governance_real_branches.py` 建立临时数据目录、独立 SQLite ledger 和
带角色/actor 请求头的 TestClient，无 CLI/Dispatcher stub：

```bash
cd py
PYTHONPATH=. python3 scripts/governance_real_branches.py \
  --output-dir ../dogfood-evidence/2026-12-21-real-branches
```

报告 `git_commit=b90795bc9529897cf973f8846313dab36299dfde`；4/4 passed。

## 观测

| 分支 | HTTP | 证据 |
|---|---|---|
| `rejected` | 200 | 提交 alice（scopes=[]）→ admin bob 拒绝：`approval_state=rejected`、`status=canceled`、`decided_by=bob` |
| `self_approval_denied` | 403 | 提交人 alice 用 admin 身份自批 → 被 “separation of duties” 拒绝，行仍 `pending` |
| `manual_cancel` | 200 | 已 dispatched 行经真实 cancel 路由被 admin bob 取消：`status=canceled`、`cancel_signal=false` |
| `crash_recovery` | n/a | 遗留 dispatched + idempotency_key 经 `reconcile_dispatched_on_startup` → 1 行 `failed`、key 清空 |

证据（workspace，运行期生成）：
`F:\Agent\deepseek harness\workspace\dogfood-evidence\2026-12-21-real-branches\`

- JSON 报告：2,411 bytes，SHA-256
  `ea747fb2a62d59428d2b73501e2ad41ab540073d5354d01ac47f832e7cfb8d02`
- 独立 ledger DB：16,384 bytes，SHA-256
  `4cfe798a1fa3588f153977cc84c7c076060e21d1949f3f2181e3679c21fa332c`

## 真实覆盖合并口径

- 真实路由/CLI completed：1 笔（独立 run，见 real-dogfood 文档）
- 真实路由/ledger 非 CLI 分支：rejected、self_approval_denied、manual_cancel、
  crash_recovery（本轮）
- 仍未真实覆盖：budget_denied、tenant_blocked、多租户/配额；它们仍是
  `governance_drill.py` 中带替身的确定性验收。
- `manual_cancel` / `crash_recovery` 的初始 dispatched 行由 ledger seed 构造
  （不是一次真实执行中断后留下），但 cancel 路由和 reconcile 状态机真实运行。
