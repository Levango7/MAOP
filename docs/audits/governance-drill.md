# 治理 drill：可复现离线验收（2026-12-21）

> **性质**：确定性 in-process 治理验收 drill，**不是外部 CLI 的真实 dogfood**。
> 已有 12 笔真实委托记分牌见 [dogfood-scorecard.md](./dogfood-scorecard.md)，本文件
> 不覆盖也不重新解释那些抽样数据。

## 为什么有这个 drill

之前的治理缺口修复分散在多份单测中，难以用一条命令复核“同一条治理链上
完成 / 拒绝 / 自批拒绝 / 租户拦截 / 取消 / 崩溃对账 / 预算拒绝”是否同时成立。
`py/scripts/governance_drill.py` 把这些场景做成可重复运行的证据采集器：

- **真实路径**：FastAPI 路由、请求中间件设置的 RBAC/identity/tenant 状态、
  `DelegationLedger` 的真实 SQLite 状态机、AgentCard scope 校验、真实 Engine
  与 scope enforcement、`run.policy` 写入、真实 Dispatcher 预算门。
- **明确替换**：HTTP 场景的外部 CLI/`Dispatcher` 边界换成返回固定成功结果的
  in-process stub；预算场景调用真实 `Dispatcher`，但 `CostTracker.budget_status`
  被 patch 为超预算状态，CLI driver 被替换为永远不允许执行的探针。
- **不是**：不是外部 CLI 任务成功证明，不是生产负载/性能证据，不是安全审计认证。

## 一键复现

```bash
cd py
PYTHONPATH=. python3 scripts/governance_drill.py \
    --output-dir ../dogfood-evidence/2026-12-21-governance-drill
```

输出目录包含两个运行期产物（由脚本生成，不在仓库中预置）：

- JSON 报告：场景结果、git commit/branch、Python/平台、超时/环境细节、
  合成账本文件大小与 SHA-256。
- 合成账本 SQLite 副本：本次运行的 `delegation_ledger`，可用于独立复核状态机。

脚本先建立临时 `MAOP_DATA_DIR`，不会触碰生产/真实 dogfood 数据库。

## 场景（2026-12-21 本次运行：7/7 passed）

| 场景 | 关键观测 |
|---|---|
| `completed` | operator 提交 `scopes=["write"]` → HTTP 200；ledger `completed`，requested_by=alice；stub Dispatcher 被调用 |
| `rejected` | 提交空 scopes（待审批），另一 admin 拒绝 → `approval_state=rejected`、`status=canceled`；decided_by=bob |
| `self_approval_denied` | 提交人 alice 用 admin 身份 approve 自己 → HTTP 403 “separation of duties”；行仍 `pending` |
| `tenant_blocked` | suspended 租户的提交被 tenant gate 拒 → HTTP 403，ledger 行数不变 |
| `manual_cancel` | 已 dispatched 的委托由 admin 取消 → HTTP 200，`status=canceled` |
| `crash_recovery` | 遗留 dispatched + idempotency_key → `reconcile_dispatched_on_startup` 收敛为 failed，key 清空 |
| `budget_denied` | 真实 Dispatcher 预算门读到 daily spent > limit → `exit_code=-6`，错误含 “Budget EXCEEDED” |

## 对“真实 dogfood”的诚实边界

- 本轮**没有**新增外部 CLI 成功样本，也没有把 deterministic stub 当作真实任务。
  原 `dogfood-scorecard.md` 的 12 笔真实委托样本口径不变。
- 完成真实 3–5 场景证据仍需要在可控环境跑真实 adapter：completed / rejected /
  budget-deny / tenant-blocked / cancel / crash-recovery；拿到脱敏 DB、hash、
  运行脚本与环境清单后再替换本节的“确定性验收”定位。
- 产品面收敛尚未执行：当前可复用的是**治理主链**（submit→approve/reject→execute/
  cancel→query→audit）的 drill；旧 memory/chat/evolution 等非主链页面的冻结/下线
  仍需单独产品决策，不能从本文件推断已完成。

## 回归

`py/tests/test_governance_drill.py` 在临时目录运行同一脚本，断言 7 个场景、全部
通过，且报告中的账本 bytes / SHA-256 与实际文件一致。
