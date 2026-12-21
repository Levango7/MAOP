# 真实 opencode dogfood 样本：2026-12-21

> **样本范围有限**：这是 1 笔真实通过治理路由执行的 `opencode` 只读委托，不是
> 完整多场景 dogfood。同日另有 6 个真实路由/状态机非 CLI 分支（rejected、
> self_approval_denied、manual_cancel、crash_recovery、tenant_blocked、
> budget_denied，见 [real-branches-2026-12-21.md](./real-branches-2026-12-21.md)）；
> 其中 tenant registry 是内存 fixture、budget 使用真实 CostTracker SQLite + seed
> cost + Dispatcher 门。该 6 分支不改变本样本仍是 1 笔真实外部 CLI completed 的
> 事实；[governance-drill.md](./governance-drill.md) 仍是全套 7 场景的离线验收。

## 执行方式

`py/scripts/governance_real_dogfood.py` 通过**真实 FastAPI 路由**提交委托，
使用真实 RBAC/identity 中间件状态、`DelegationLedger`、`Engine`、`Dispatcher`
和已安装的 `opencode` CLI（无 CLI/Dispatcher stub）。进程内 TestClient 只替代
HTTP 服务器监听层；外部 CLI 真实启动并完成了任务。

任务原文（非敏感）：

```text
Read token.txt in the current directory and reply with exactly the single line it contains. Do not modify any files.
```

工作目录含名为 `token` 的文本文件（见任务原文中的文件名），内容为 `MAOP-REAL-TOKEN-20261221`。请求
`scopes=["read"]`、`timeout=60`，因此走一次性只读影子 workdir。

复现脚本命令（把 `<workdir>` 换为含该 token 文件的目录）：

```bash
cd py
PYTHONPATH=. python3 scripts/governance_real_dogfood.py \
  --adapter opencode \
  --task 'Read token.txt in the current directory and reply with exactly the single line it contains. Do not modify any files.' \
  --workdir '<workdir>' --timeout 60 --capture-output \
  --output-dir '<evidence-dir>'
```

## 观测结果

| 项 | 值 |
|---|---|
| 报告生成时 git commit | `c4305e167da8880fbe70bf6507e710bc41c2a72e`（脚本提交） |
| 平台 | Linux WSL2，Python 3.12.3；opencode CLI 版本探测为 2.6.6 |
| adapter / scopes | `opencode` / `["read"]`（真实只读影子执行） |
| HTTP / ledger status | HTTP 200 / `completed` |
| approval_state | `not_required`（显式 scopes 非空） |
| delegation_id | `f36f138608ec4923801e482df6f27914` |
| requested_by / tenant | `dogfood-runner` / 空（个人版测试路径） |
| 起止时间（ledger） | created `2026-12-21 00:20:30` → updated `2026-12-21 00:20:44`（14s） |
| artifact_id / 输出 | `e12bc0fe65ffb6d2`；artifact 文本哈希 `e12bc0fe...a46d8b` |
| artifact 文本（已捕获） | `MAOP-REAL-TOKEN-20261221`（与工作目录 token 一致） |
| usage_json | `null`（adapter 无 usage 出口 → 成本**未计价**，不是 $0 真实花费） |

## 证据文件（工作区）

`F:\Agent\deepseek harness\workspace\dogfood-evidence\2026-12-21-real-opencode-attempt\`
（运行期生成，不提交）：

- JSON 报告：1,623 bytes，SHA-256
  `3988e5f803d441a03d06b8c3d9aadffd42639ace55989a66846ac3c90fda6937`
- 独立 ledger SQLite DB：16,384 bytes，SHA-256
  `74441b9ad3ef20dec9a913d208230c9abb49ffa8320e53424376a671af003568`
- 捕获的 artifact 文本：24 bytes，SHA-256
  `e12bc0fe65ffb6d212ee638257c3f214c9e2812a60cf9bf34162549631a46d8b`
- 任务文本 SHA-256：`82d6105b46bd1337ece447770ef0bb8a9b20377a16e60c75bd87eae037107b0e`

报告中的 `ledger.synthetic=false`；该 DB 是本次真实运行创建的独立账本，不是旧
12 笔 `F:\Nexus\MAOP-op\data\maop.db` 快照的一部分，也不改动其 hash/统计。

## 能证明什么 / 不能证明什么

- 能证明：治理路由 + 只读影子 + 真实外部 CLI 在当前环境完成过一次真实只读任务，
  产物与输入 token 一致；ledger 进入 `completed`，并记录 actor 与产物 id。
- 本样本本身不能证明审批拒绝、预算拒绝、租户停用、取消、崩溃对账；这 6 个
  非 CLI 分支由 `real-branches-2026-12-21.md` 的独立脚本覆盖（tenant 为内存
  fixture，budget 为真实 CostTracker SQLite + seed cost）。多租户/配额、真实
  USD 成本（usage 缺失，未计价）同样未被本样本覆盖。
- 本次未计入旧 scorecard 的 12 笔累计（独立 ledger、独立运行日期）；详细滚动
  快照见 [dogfood-scorecard.md](./dogfood-scorecard.md)。
