# 试运行清单（Trial Run Checklist）— 2026-12-31 启动

> **定位**：项目从「建设期」转入「运营期」的试运行阶段。目标不是再开新建设面，
> 而是用**真实委托数据**验证治理面/计量面在真实用法下成立，并为
> 2027-01-11 的 30 天复查（是否达到「试运行通过 → GA 级」）积累判据。
>
> **前置依据**：MAOP v5.10.0 与 MAOS 5.3.0 均已发布（2026-12-31）；ROADMAP
> 「下一步（ADR-032 第二阶段观察）」已改为观察口径——真实部署才可能产生
> `legacy_unscoped` 数据。

---

## 一、启动前置（2026-12-31 核对：全部满足）

| 前置 | 判据 | 状态 |
|---|---|---|
| 可安装制品 | PyPI `maop-orchestrator` **5.10.0**（whl + sdist）；MAOS `maop-enterprise` **5.3.0** | ✅ 2026-12-31 |
| 安全默认值 | `MAOP_LEGACY_SCOPES_REQUIRED` 默认 1（旧 DAG/bridge 省略 `scopes` → 400） | ✅ #408 |
| 计量/成本 | DAG 逐节点 usage + CLI adapter usage/pricing 四例（opencode/kilo/cline/codebuddy）+ `provider_cost_usd` 兜底 | ✅ #417/#422/#423/#424 |
| 治理面 | 多租户（企业）、RBAC、配额/预算、审批 SoD、审计哈希链、legacy 面默认 410 | ✅ v5.9.0 |
| 稳定性 | T2.3 已关闭：12-18~12-24 连续 7 天 nightly verdict 全 PASS | ✅ |
| 观测手段 | `py/scripts/delegation_scorecard.py`（记分牌：失败率/审批拦截率/成本/孤儿/legacy_unscoped） | ✅ |

## 二、试运行要观察的项（口径全部来自记分牌）

- **委托量与完成率**：`total` / `completed` / `failed` / `failure_rate`
  （失败率 = failed / 终态；进行中不进分母）
- **审批链**：`approval.approved` / `rejected` / `intervention_rate`
  （人工介入率 = (pending+approved+rejected)/总委托数）
- **成本**：`cost.priced` / `unpriced` / `usage_missing` / `usd`——未计价不是 $0
- **孤儿**：`orphans`（dispatched 超 timeout+grace 未收尾）必须为 0
- **旧入口**：`legacy_unscoped`（仅显式设 `MAOP_LEGACY_SCOPES_REQUIRED=0` 的部署才可能计数；
  持续 0 ⇒ 具备拆除 `=0` 逃生舱与旧入口兼容路径的条件）

复查命令（仓根或 py/ 均可）：

```bash
python py/scripts/delegation_scorecard.py --days 30          # 人类可读
python py/scripts/delegation_scorecard.py --days 30 --json   # 机器可读
python py/scripts/delegation_scorecard.py --days 7 --json    # 近 7 天
```

## 三、2026-12-31 首跑记录（4 笔真实委托，全链贯通）

环境：本机 `MAOP-op` 工作树（master，v5.10.0 代码）+ `data/maop.db` 主账本；
`python -m maop.cli start --port 9079`（个人版本地模式）；经 `maop delegate` CLI
（薄 HTTP 客户端）对真实 dashboard 提交。

| delegation_id | adapter | 提交路径 | 审批 | 结果 | usage（落账实证） |
|---|---|---|---|---|---|
| `c3358e4ce8a6480e8f2f2adfac639549` | opencode | owner（免登录）直通 `scopes=read` | `not_required` | completed · 8.1s · `TRIAL-OK` | prompt 16802 / completion 21 / model `auto` / provider_cost 0.0 |
| `04004bd4466a4906a8aa822bfc99f148` | opencode | owner 提交 `--approval` → pending | `approved`（`trial-approver`，admin key） | completed · 8.4s · `TRIAL-APPROVE-OK` | prompt 16766 / completion 31 / cache_read 256 / model `auto` |
| `be415bfa9e7d4c8abb85d1e660309ec9` | cline | `trial-submitter`（operator key）提交 `--approval` → pending | `approved`（`trial-approver`，admin key） | completed · 44.5s | prompt 137746 / completion 79 / model deepseek/deepseek-v4.1-flash-1214-free |
| `438b24f5574740e988f6f308290f112f` | codebuddy | `trial-submitter`（operator key）直通 | `not_required` | completed · 24.0s · `TRIAL-CB-OK` | prompt 30504 / completion 35 / cache_read 384 / model `hy4-flash-free` |

**记分牌前后对比**（30 天窗，`--days 30 --json`）：

| 指标 | 首跑前 | 首跑后 |
|---|---|---|
| total / completed / failed | 12 / 5 / 7 | **16 / 9 / 7** |
| failure_rate | 0.5833 | **0.4375** |
| approval approved / intervention_rate | 3 / 0.25 | **5 / 0.3125** |
| cost：priced / unpriced / usage_missing | 0 / 0 / 12 | **4 / 0 / 12**（旧 12 笔为旧代码时期，无法回填） |
| usd | 0.0 | 0.0（4 笔均为 $0 free 模型，**已计价**） |
| orphans / legacy_unscoped | 0 / 0 | **0 / 0** |

### 首跑发现（如实记录）

1. **SoD 拦下单身份自批（治理生效）**：owner 模式下 `--approval` 委托由同身份
   `approve` → HTTP 403 `separation of duties: the submitter cannot approve or
   reject their own delegation`。**要跑通审批链必须两个 actor**：本次以
   `MAOP_AUTH_ENABLED=1` 重启服务，经 `ApiKeyManager` 建两把 key——
   `trial-submitter`（operator）与 `trial-approver`（admin）——提交与审批分离后
   全链通过（第 2、3 笔）。单 owner 部署的 `--approval` 委托会停在 pending。
2. **free 模型不入 models.yaml**：门禁 M2 硬规则要求 `cost_per_1k_input` 与
   `cost_per_1k_output` 必须为正数（`v <= 0` 判红）⇒ $0 free 模型
   （deepseek/deepseek-v4.1-flash-1214-free、`hy4-flash-free`）**按设计不可入表**；
   走 `provider_cost_usd` 自报兜底
   （实证 `priced 4 / usd 0.0`——$0 也算已计价，代码与「未计价不是 $0」口径完好）。
3. **单笔委托 usage 落账修复实证**：4 笔 usage_json 全部非空（v5.10.0 #417 修复
   生效；旧 12 笔为旧代码时期 `usage_missing`，30 天窗内计数不变属预期）。

## 四、复查 gate（2027-01-11）

- 复查物：`delegation_scorecard.py --days 30` 的快照 + 本清单第三节的扩展记录；
- 建议判据（复查当日据实裁定）：
  - 30 天窗内**真实委托**累计 ≥ 20 笔（当前 16 笔，其中 4 笔为本次首跑）；
  - `orphans` 保持 0；`legacy_unscoped` 保持 0（若外部部署有计数，先定位调用方迁移）；
  - `failure_rate` 相对 12 月初（58%）显著下降（当前 44%）；
  - `cost.usage_missing` 不再增长（新委托均带 usage）；`priced` 覆盖全部新委托；
  - 审批链至少有 1 笔 operator→admin 的真实双 actor 记录（当前 2 笔）。
- 复查结论三选一：**试运行通过（→ GA 级评估）** / **继续试运行（附缺口）** /
  **回滚或修复（列阻断项）**。

## 五、已知边界（不声称）

- 本次 4 笔为**本机真实 CLI 调用**（非 mock），但不是生产负载/多节点证据；
- 30 天窗内旧 12 笔 `usage_missing`（旧代码时期）不回溯修复；
- MAOS 企业面（多租户/SSO/审计链）本次未纳入首跑范围；
- 本清单不构成对外「生产验证完成」的宣称。
