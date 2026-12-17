# MAOP 产品收口缺口清单（2026-12-12）

> 来源：2026-12-12 产品评估（用户问「这套多 agent 治理编排层做的怎么样」）后的**逐条核对**。
> 原则：只列用代码/数据核实过的项；评估时的印象判断已按证据修正，修正项如实标注。

## 一、核对结果

| # | 评估判断 | 核实证据 | 判定 |
|---|---------|---------|------|
| 1 | 治理域代码占比 <15% | `core/agent/delegation` + `core/security` + `core/tenant` + `cost_*` + `budget_guard` + `cli_delegate` = **14,527 / 174,583 行（8.3%）** | ✅ 确认，且比估计更低 |
| 2 | 端点/页面过多 | 80 个 router、**582 个端点**、59 个页面、253 个前端文件 | ✅ 确认 |
| 3 | 59 页里真假混杂 | **56/59 接真 API**（2026-12-14 复核修正：KnowledgeGraph 经 `useKnowledgeGraph` composable 调 `fetchGraph()`，静态扫描漏了间接调用；真正无 API = Docs/Examples/NotFound 三页，均合理） | ⚠️ **已修正**：页面基本都真，问题不是「假」而是「多」 |
| 4 | 没有真实使用/记分牌 | 真实工作库 `~/.maop/data/maop.db`（最后写入 2026-11-07）：`run_events=165`（PEV 时代痕迹），**`delegations` 表不存在**（治理链从未被使用）；repo 内 `data/maop.db` 全表 0 | ✅ **确认且更强**：治理链 zero dogfood |
| 5 | ADR-013 时代死代码（三个 InProcess 类） | `grep class (OpenAI\|Anthropic\|Ollama)InProcessAgent` 零命中 | ❌ **伪问题**：已不存在 |
| 6 | 自研 agent 运行时残留 | `subagent_llm` 默认 False + 明标废弃（#316）；`SubAgentManager.spawn` 走 503 逃生舱 | ❌ **已解决** |
| 7 | 五份战略文档并行 | 五份均存在（ROADMAP 541 / PRD 916 / HLD 1741 / v6-blueprint 91 / investment-plan 440 行）；PRD↔HLD 有互引，investment-plan/v6-blueprint 较孤立 | ⚠️ 确认「存在」，缺**权威顺序表**（ADR-031 指出过、未落文档地图） |
| 8 | 没有 5 分钟路径 | `maop init/start/stop/status/run/validate/health` CLI 可用；`docs/quickstart.md` 存在 | ⚠️ 素材在，缺**验证过的端到端 demo**（init→配 adapter→派单→审批→成本） |

### 结论修正

- 「174K 行里治理域不到 15%」成立（8.3%），编排运行时域 8.5%，其余 83% 是 adapters / memory / vector / monitoring / scheduling / marketplace / dashboard / tests-adjacent 等。
- 「页面真假混杂」不成立——页面都是真接 API 的，问题是**功能面层级没有收口**（管理员面向页面淹没派单主路径）。
- 真正的第一问题不是代码质量，是 **`delegations=0`：治理链从未被真实使用**。没有真实数据就没有价值证明、没有产品迭代依据。

## 二、确认的问题清单（按批次）

### 批次 1 — 叙事收口（文档层，低风险）
- **1.1 战略文档权威顺序**：落一份文档地图（ADR-031 已要求）：ROADMAP=范围与验收正本；PRD/HLD=阶段路线与设计；investment-plan=施工记录（v5.2.x 段已降级声明）；v6-blueprint=历史参考。
- **1.2 README 架构叙事对齐 ADR-031**：五层图仍以 Orchestration(maop_loop) 为核心，需注明「治理能力位于 Infrastructure 层、编排器为历史资产」。（README 多线共用，动前看板。）
- **1.3 KnowledgeGraph 页面定性**：无 API 引用——核实是诚实占位还是死链，在批次 3 一并处置。

### 批次 2 — 治理链 dogfood（核心，最先做）
- **2.1 真链路验证**：本地 `maop start` → `maop delegate submit` → `approve` → `show`，确认生产形态下委托链、审批、成本、租户全通（当前 `delegations` 表都不存在，等于从未跑过）。
- **2.2 dogfood 日常化**：把真实任务（CI 修复、审计、文档同步）经 `maop delegate` 派给 CLI adapter，ledger 积累真实数据。
- **2.3 记分牌**：30 天后产出「委托数 / 审批拦截率 / 成本曲线 / 失败率 / 人工介入率」报告——这是产品价值的唯一证据。
- **2.4 flaky 记账**：dogfood 期间发现的缺口当场修（预期会发现派发/usage/审批面的真问题）。

### 批次 3 — 控制面收窄（前端/产品面）
- **3.1 主线 10 页**：委托链 / 审批 / 成本 / 审计 / Agents / DAG / Overview / Monitor / Logs / Models；其余 49 页收进「高级/管理」分组（折叠不删）。
- **3.2 5 分钟 demo**：一条打磨过的 `quickstart` 脚本 + 截图（init → 配一个免费 adapter → 派第一单 → 审批 → 看成本/审计）。
- **3.3 KnowledgeGraph / Examples 等 4 个无 API 页**：补真或标 experimental。

### 批次 4 — policy as code（等批次 2 数据支持再投入）
- 声明式策略文件（scopes / 审批规则 / 预算 / 租户）+ 审计导出打包；企业版（MAOS）卖点形状。

## 三、批次执行记录

### 2026-12-12 批次 2.1 — 治理链真链路验证（进行中）

启动 `maop start`（personal，auth=false）后跑真实委托，首轮结果：

| 委托 | adapter | 结果 | 观察 |
|---|---|---|---|
| `e900cba5…` | kilo | **超时 300s**（审批 CAS 正常，status=failed，artifact hash 已落链） | 验收通过的部分：pending→approve 竞态 CAS、事件链、账本落链 |
| 第二笔（直接执行，scopes=read） | opencode | **超时 300s** | 与 kilo 同为整 300.0s = MAOP step timeout，非 CLI 自身耗时 |

**执行侧对照实验（关键）**：
- `opencode run "…"` 裸跑：11.6s 成功
- Python subprocess 直调 `opencode.CMD`（stdin=DEVNULL）：11.6s 成功
- `maop run --agent opencode`（前台）：81.5s 成功；stdin=/dev/null：11s 成功
- **⇒ 失败边界锁定在 dashboard server 内派发路径**（engine step → dispatcher），不是 adapter 本身、不是 stdin、不是环境继承

**已确认的代码问题**：
1. `config/agents.yaml` kilo 条目自相矛盾：`cli_args: run '{task}'` 与 `task_via_stdin: true` 同时存在（任务既替换进 argv 又走 stdin）——至少一侧是错的。
2. `[agent_router] acquire: not found` 只是并发槽位日志（无害，非失败因）；但说明 dashboard server 未注册运行时 agent 目录，与 CLI 的 resolver 路径不同。
3. server 内派发疑似内外双层 timeout 叠置（engine 外层 `wait_for(300)` + dispatcher 内层 timeout），需查清内层 timeout 是否传递。

**进行中**：900s timeout 放大实验（`curl` 直接调 API）——若 900s 内成功则判定「server 内只是慢（首跑/限流）」；若仍卡满则判定「server 内死锁」。

**轮次 2 结论（2026-12-12 13:10）——根因坐实：multimodal warmup 导入死锁**：

| 对照实验 | 结果 |
|---|---|
| 默认 server（9079，后台任务开）派发 opencode | 60/120/300s **整超时**（多笔，含 `/api/engine/run` 直派） |
| `MAOP_BACKGROUND_TASKS=0` server（9181）派发同一任务 | **5.4s 成功** |
| 独立进程复刻 `Dispatcher(ConfigLoader().load()).dispatch(...)` | 28.5s 成功 |
| 本机 import pyarrow / pandas / sklearn | 0.3s / 0.9s / 2.0s（正常） |

- py-spy 两次（相隔 15 分钟）均显示 `maop-multimodal-warmup` 线程停在
  `sklearn→pandas→pyarrow` 导入链同一行（`pyarrow/__init__.py:71`）——**死锁而非慢**。
- 机制：warmup daemon 线程与首次 engine 派发路径的模块导入交错，形成 per-module
  import 死锁；此后所有经 engine 的派发在 import 处纯等待（无线程活动、无子进程）。
- 排除项：排队死锁（`_agent_is_tracked` 两注册表均 None→不入队）、stdin 形态、
  环境继承、事件循环类型、adapter 本身（全部独立验证正常）。

**修复（批次 2.4 第一刀）**：warmup 默认关闭（`MAOP_MULTIMODAL_WARMUP=1` 显式开启），
启动日志明确提示；后续再做子进程预热方案。CI/单元测试不覆盖此路径——只有
dogfood 能暴露，正是记分牌的第一条证据。

### 2026-12-13 批次 1 / 3 执行记录

- **批次 1（叙事收口）完成**：PR #354（squash `6858ac4e`，trunk 31/31 全绿）——
  `docs/README.md` 战略文档权威顺序表（ROADMAP 正本 → ADR-031 定位 → PRD/HLD →
  investment-plan 施工记录 → v6-blueprint 历史参考）；README 五层表后治理定位
  提醒；investment-plan 加 docs-gate 豁免（并入索引后暴露 14 处历史路径不误报）。
- **批次 3 第一刀（导航收窄）**：主线 12 项 + 折叠组（能力扩展 18 / 记忆 3 /
  运维扩展 6 / 其他 2 / 管理 6 / 系统文档 3）；新「治理」组含 Delegations（第一
  入口）/ Cost / Audit* / Quotas*；只动 `nav.js` + `App.vue` + i18n，路由 59 条
  零改动；折叠组当前页自动展开、展开状态记忆；测试 15/15、eslint、vite build 通过。
- **批次 3.2（完成）**：`docs/audits/five-minute-demo.md`——真实命令 + 实测耗时
  （server ~10s / 执行 5.4–25.1s / 完整链 17.1s），含边界诚实声明。
- **批次 3.3（完成，结论修正）**：KnowledgeGraph **不是**无 API 页——经
  `useKnowledgeGraph` composable 调 `fetchGraph()`（静态扫描漏了间接调用）；
  真正无 API 仅 Examples（静态示例）/ Docs（markdown 渲染）/ NotFound（404），
  三者合理。「59 页真接 API」计数修正为 **56/59**。
- **批次 2.3 第一刀（完成）**：`docs/audits/dogfood-scorecard.md`——7 笔真实委托
  首快照：修复前 0% → 修复后 100%（n=1），孤儿 `dispatched` 记为真缺口待修
  （进程被杀后无 stale 清扫）。
- **批次 2.3 后续（2026-12-15，已修）**：stale dispatched 三入口收敛落地——
  `cancel_dispatched`（CAS + API + CLI）、`reconcile_dispatched_on_startup`
  （实测 `[lifespan] delegation reconcile: 1 stale dispatched → failed`，孤儿
  6b5e58 → failed 且幂等键清空）、`sweep_stale_dispatched`（`updated + timeout +
  grace` 推算，60s 间隔 + 60s 宽限）；多 worker 下对账跳过（防误杀其他 worker）。
  账本终态 1 completed / 6 failed。
- **批次 2.2/2.3 剩余**：dogfood 日常化 + 30 日记分牌（持续项，每次真实任务走
  `maop delegate` 积累账本数据）。
