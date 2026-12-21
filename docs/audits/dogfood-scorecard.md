# 治理层 dogfood 记分牌（滚动快照）

> 数据源（2026-12-20 复核）：旧 worktree `F:\Nexus\MAOP-op\data\maop.db` 的
> `delegation_ledger` 表（22 列，含 tenant_id / usage_json）。该文件为 **692,224 bytes**，
> SHA-256 `3ff0040d4795b9f6bb495d2a7d6ce18e49c763551330ff8fb28ab1270ab536e1`；
> 同一份旧数据的另一个 worktree 是 `F:\Nexus\MAOP\data\maop.db`（SHA-256
> `f5ecb8b18eb819f723a6954eb3860ce67cd022cbde1043b10e80606d74494ee8`，只有 1 笔 failed），
> 不要把两者混为同一数据源。此快照核查为：12 行、completed 5 / failed 7、
> `tenant_id` 非空 0 行、`usage_json` 有值 0 行。
>
> 最近更新 2026-12-18；累计样本 = **12 笔真实委托**（2026-12-12 首日 7 笔 + 12-15 两轮 2 笔 + 12-18 第四轮 3 笔）。
>
> 2026-12-21 补充：[治理 drill：可复现离线验收](./governance-drill.md) 是 7 场景的
> **确定性 in-process stub 验收**，不是新增真实 CLI 样本；本页 12 笔真实样本与哈希未改变。
>
> 同日另有一笔**真实 opencode 只读样本**（独立新 ledger，不并入本页 12 笔旧快照）：
> [真实 dogfood 样本 2026-12-21](./real-dogfood-2026-12-21.md)（completed，14s，output
> 与工作目录 token 一致，ledger SHA-256 `74441b9a…003568`）。

## 总览（累计）

| 指标 | 值 |
|---|---|
| 委托总数 | 12（kilo 1 / opencode 11） |
| 完成 | 5（41.7%） |
| 失败 | 7（58.3%） |
| 审批记录 | 3 笔 pending→approved（CAS 赢家执行） |
| 孤儿 `dispatched` | 0（三入口收敛已落地，#367） |

## 独立新样本：真实 opencode 只读任务（2026-12-21）

- `f36f138608ec4923801e482df6f27914`：`opencode` / scopes `["read"]` /
  HTTP 200 / ledger `completed` / artifact `e12bc0fe65ffb6d2`；14s；产物文本
  `MAOP-REAL-TOKEN-20261221` 与只读影子输入 token 一致；`usage_json=null`（未计价）。
- 独立 ledger：16,384 bytes，SHA-256
  `74441b9ad3ef20dec9a913d208230c9abb49ffa8320e53424376a671af003568`。
- 只在个人版/单租户/无审批分支；不是多场景真实通过。详见
  [real-dogfood-2026-12-21.md](./real-dogfood-2026-12-21.md)。
- 同日另有 6 个真实路由/状态机非 CLI 分支（rejected、self_approval_denied、
  manual_cancel、crash_recovery、tenant_blocked、budget_denied），独立 ledger
  SHA-256 `eec74e637c2fc3ee933749539c4ad40d01010a208701dc30d1bc3b0f16d4841e`；
  详见 [real-branches-2026-12-21.md](./real-branches-2026-12-21.md)。tenant 为内存
  registry fixture；budget 为真实 CostTracker SQLite（seed cost）+ Dispatcher 门，
  driver 未执行；不是生产负载证据。

## 第四轮：记分牌生成器首跑 + 3 笔真实委托（2026-12-18）

- 本机 `maop start`（个人版 owner 模式，9381，MAOP-op 源码 launcher）下 3 笔
  `opencode` 只读任务：
  - `24f1f0e3` → **completed**（2m10s，artifact `f93d899b` 落链）；
  - `4a2dc56a` → **failed**（300s 整超时，adapter 侧波动，非治理逻辑）；
  - `4e905f44` → **completed**（<2m，timeout 放到 600s）。
- 账本累计 12 笔：completed 5 / failed 7；**治理逻辑失败仍为 0、孤儿 0**。
- `py/scripts/delegation_scorecard.py --db data/maop.db --days 30` 首跑输出：
  总数 12、失败率 58.3%、拦截率 0.0%（rejected/已决审批）、人工介入率 25.0%、
  成本 $0（12 笔全无 usage 快照——opencode 无 usage 出口，未计价/无 usage 分开计数）、
  孤儿 0、DAG 0。口径与逐笔对账一致（kilo 1 失败 / opencode 11 = 5 完成 6 失败）。

## 第三轮：demo 脚本一键跑通（2026-12-15）

- `scripts/demo-delegation.sh --approve` 真机全链：委托 `41d81dbd` →
  pending_approval → approve → **completed**，artifact `702d04d3` 落链。
- 该笔同时是脚本的验收：4 步输出（健康 / 提交 / 执行 / 审计结果）全部正确；
  脚本无 jq 依赖（python 解析 JSON），全参数可覆盖（BASE_URL/ADAPTER/TASK/SCOPES）。
- 累计 9 笔（completed 3 / failed 6，**治理逻辑失败 0，孤儿 0**）。

## 第二轮：新代码 + 真实任务（2026-12-15）

- 委托 `8957997f`：pending → approved → **completed 32.7s**，artifact `f6b69f66`
  落链；usage 空 → cost「未计价」（opencode 无 usage 出口，诚实）。
- **任务本身是真实工作**：让 opencode 审阅 `docs/audits/product-gap-2026-12-12.md`
  并指出最重要缺口——它**独立复述**了「治理链从未被真实使用、没有真实数据支撑
  产品决策」这一核心结论（输出有效，非模板应答）。
- **环境事故记账（非产品缺陷）**：同批 `18ae5509` 240s 整超时——原因是本机 9079
  端口被**主仓线 dashboard**（另一 worktree）占用，误连旧代码 server。换 9381 +
  显式 launcher 后立即成功。这也验证了「整 timeout 恰为超时值 = 派发路径异常」
  的诊断口径。

## 第一轮：warmup 导入死锁修复前后（2026-12-12）

| 时段 | 委托 | 结果 |
|---|---|---|
| 修复前（04:00–05:05） | 6 笔 | **5 failed**（全部 300s 整超时）+ 1 孤儿 dispatched |
| 修复后（05:27） | 1 笔 | **completed 17.1s**，artifact hash 落链 |

⇒ 修复前后成功率 **0% → 100%**（方向明确：死锁消除后同链路即通）；加上第二轮，
**修复后正确环境下的链路成功率 = 2/2**。

## 阅读口径（别过度解读）

- 现有 12 笔样本未观察到因治理逻辑（审批 / 租户 / 幂等 / CAS）失败；但这 **不等于治理状态机零缺陷**：
  样本中租户隔离、预算命中、权限拒绝、审批拒绝均为零，缺少这些分支的真实流量。
  失败原因主要是**基础设施/交互**（warmup 死锁、会话中断、端口被占误连旧代码）。
- usage 全为 None：opencode CLI 无原生 usage 出口、也无 `[USAGE]` 协议行——
  成本「未计价」是**诚实结果**，不是记账缺失。
- **孤儿 `dispatched` 曾是真缺口，已修（2026-12-15，#367）**：进程被杀/中断后委托
  永远停在 dispatched 且占用幂等键。现在三入口收敛：启动对账（重启）+ 周期清扫
  （`updated + timeout + grace` 推算，默认 60s 间隔 + 60s 宽限）+ 人工
  `maop delegate cancel`（CAS）；收敛后清空幂等键。
  **已验证**：实测启动日志 `[lifespan] delegation reconcile: 1 stale dispatched → failed`，
  孤儿 6b5e58 → failed 且幂等键清空；对 failed 委托调 cancel 返回 409。

## 累计方法

每次真实任务走 `maop delegate submit`（scopes 非空 = 直接执行；空 = 审批），
30 天后重查本表：

```sql
SELECT delegatee_app, status, COUNT(*) FROM delegation_ledger GROUP BY 1,2;
SELECT date(created) AS day, status, COUNT(*) FROM delegation_ledger GROUP BY 1,2;
```

## 下一步（记分牌要回答的问题）

1. 治理逻辑在**真实并发**下是否零缺陷（审批 CAS / 幂等 / 租户隔离已被单测覆盖，需真实流量）。
2. 拦截率：多少委托被审批/权限门拦下（当前样本 0，因全部 not_required/approved）。
3. 成本：多少笔有真实 usage（当前 0，需要接有 usage 出口的 adapter）。
4. stale 收敛：孤儿 dispatched 的清扫策略（定时清扫 vs 启动对账）。

## 自动生成（2026-12-18：口径固化成一条命令）

上表的统计不再靠手写 SQL：`py/scripts/delegation_scorecard.py` 读同一个
`delegation_ledger`，按固定口径输出 markdown / JSON。任何人拿到同一个库，
得到同一个报告。

```bash
python py/scripts/delegation_scorecard.py                    # 默认库，最近 30 天
python py/scripts/delegation_scorecard.py --days 7 --json    # 机器可读
python py/scripts/delegation_scorecard.py --db /path/maop.db --tenant t1
```

口径（与脚本头部注释同文，改口径必须同时改两边）：

- **失败率** = failed / 终态（completed+failed+canceled）；进行中不进分母，终态为 0 时 n/a。
- **审批拦截率** = rejected / (approved+rejected)；没有已决审批时 n/a。
- **人工介入率** = (pending+approved+rejected) / 总委托数。
- **成本**：priced / unpriced（模型未登记定价）/ usage_missing（无快照）分开计数；
  **未计价不是 $0**。
- **孤儿** = status=dispatched 且 updated 超过 timeout+grace（与周期清扫同口径，只统计不清理）。
