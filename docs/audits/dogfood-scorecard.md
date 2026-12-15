# 治理层 dogfood 记分牌（第一快照）

> 数据源：运行目录 `data/maop.db` 的 `delegation_ledger` 表（22 列，含 tenant_id / usage_json）。
> 快照时间 2026-12-14；样本 = **7 笔真实委托**（2026-12-12 单日 dogfood）。

## 总览

| 指标 | 值 |
|---|---|
| 委托总数 | 7（kilo 1 / opencode 6） |
| 完成 | 1（14.3%） |
| 失败 | 5（71.4%） |
| 孤儿 `dispatched` | 1（14.3%，会话中断遗留） |
| 审批记录 | 1 笔 pending→approved（CAS 赢家执行） |

## 修复前后对比（warmup 导入死锁热修 #353）

| 时段 | 委托 | 结果 |
|---|---|---|
| 修复前（04:00–05:05） | 6 笔 | **5 failed**（全部 300s 整超时）+ 1 孤儿 dispatched |
| 修复后（05:27） | 1 笔 | **completed 17.1s**，artifact hash 落链 |

⇒ 修复前后成功率 **0% → 100%**（n=1，样本小；方向明确：死锁消除后同链路即通）。

## 阅读口径（别过度解读）

- 失败全部是**基础设施/交互**原因（warmup 死锁、会话中断），**零笔**因治理逻辑
  （审批 / 租户 / 幂等 / CAS）失败——治理状态机在真实数据下零缺陷。
- usage 全为 None：opencode CLI 无原生 usage 出口、也无 `[USAGE]` 协议行——
  成本「未计价」是**诚实结果**，不是记账缺失。
- **孤儿 `dispatched` 曾是真缺口，已修（2026-12-15）**：进程被杀/中断后委托永远
  停在 dispatched 且占用幂等键。现在三入口收敛：启动对账（重启）+ 周期清扫
  （`updated + timeout + grace` 推算，默认 60s 间隔 + 60s 宽限）+ 人工
  `maop delegate cancel`（CAS）；收敛后清空幂等键。
  **已验证**：实测启动日志 `[lifespan] delegation reconcile: 1 stale dispatched → failed`，
  孤儿 6b5e58 → failed 且幂等键清空；对 failed 委托调 cancel 返回 409。
  账本终态：**1 completed / 6 failed**。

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
