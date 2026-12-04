# ADR-031: 产品定位 — 外部 CLI agent 的编排与治理层（不提供 agent 运行时）

## Status
**Accepted (2026-12-01)** — Supersedes ADR-013（部分保留，见 "Supersession" 一节）。

## Context

MAOP 的产品定位在 2026-09 至 2026-10 期间已经在文档层面统一：
`README.md:6`、`docs/product-consolidation.md` §1、`docs/technical-whitepaper.md:4`、
`docs/quickstart.md:13` 都写明 MAOP 是**外部 CLI agent 的编排与治理层**，不造 agent 运行时。

但决策记录层面仍然是反的：

1. **ADR-013（Accepted 2026-07-22）把架构定为"LLM 直连主路径 + CLI 降级"**，
   并明确写"`driver: cli` 标记 deprecated"、要新增 `OpenAIInProcessAgent` /
   `AnthropicInProcessAgent` / `OllamaInProcessAgent` 三个进程内 agent 实现。
   而实际上 `config/agents.yaml` 里全部适配器都是 `driver: cli` —— ADR-013 设想的
   "LLM 主路径"从未成为主路径，但 ADR-013 仍是 Accepted 状态，从未被 supersede。

2. **两条"自研 agent 运行时"残留路径仍在代码里**：
   - `py/maop/core/agent/delegation/subagent_lifecycle.py` 的 `SubAgentManager.spawn()`
     → `_execute_agent()` → `_invoke_llm()`：用 MAOP 自带 LLM + 配置里的 `system_prompt`
     执行子 agent。该路径有活的生产入口（`POST /api/subagent/spawn` →
     `dashboard/services/agent_service.py` → `mgr.spawn(...)`）。
   - `py/maop/core/agent/lifecycle/runtime.py`：MAOP 自研的执行环境抽象
     （Local / Isolated / Container），当前无生产调用方。

3. **治理能力全部默认关闭**，"治理层"只是叙事：
   - 权限门 `permission_enforce` 默认 False（`config/settings.py`），门关闭时
     `dispatch_gate.py` 直接放行，连 `pre_dispatch` 钩子否决也一并跳过；
   - `PermissionManager.check()` 无匹配规则时返回 `decision="ask"`（= 挂起待人工批准
     ⇒ 派发被拒），所以"直接把门默认打开"会把开箱即用的派发全部拒掉；
   - 预算限额硬编码在 `BudgetConfig`（5 USD/天、100/月）里，**不可配置**
     （`MaopConfig` 没有 `budget` 字段），而 `settings.budget_*` 并未接到派发路径；
   - 多数外部 CLI 适配器的模型没有登记单价（`config/models.yaml` 只计价 6 个模型），
     成本记 $0，预算门因此几乎永不触发；
   - 审计记的是"管理端点了哪些按钮"（`logs/audit.jsonl`），不是"agent 干了什么"。

4. **战略文档五份并行互不引用**（`ROADMAP.md` / `prd-three-phase-roadmap.md` /
   `hld-three-phase-roadmap.md` / `product-v6-blueprint.md` / `investment-plan-2026Q4.md`），
   且全库**没有任何**与主流 agent 编排/网关产品（Claude Flow / Ruflo、Dify、Coze、
   LangGraph、agent gateway 等）的对标。

## Decision

**MAOP 是外部 CLI agent 的编排与治理层；MAOP 不提供 agent 运行时。**

具体含义：

1. **执行一律交给外部 CLI agent。** 外部 CLI 二进制是 MAOP 的执行引擎；
   `driver: cli` 是**唯一**的执行路径，不是"降级路径"。
   ADR-013 中"LLM 直连主路径 + CLI 降级"的表述就此作废。

2. **停用自研 LLM 子 agent 执行路径。**
   `SubAgentManager.spawn()`（及其 `_execute_agent` / `_invoke_llm`）默认抛出
   `RuntimeError`，提示改用外部 CLI 委派；`MAOP_SUBAGENT_LLM=1` 可临时恢复
   （该路径已标记废弃，将来移除）。
   **不涉及** `SubAgentDelegate.spawn_child()`（同步层级委派，只登记子 agent 行与深度控制、
   不调用 LLM），派发链正在使用它（`delegate/dispatch_impl.py`）。

3. **标记自研运行时为废弃。** `core/agent/lifecycle/runtime.py` 标注
   `DEPRECATED per ADR-031`，保留仅为兼容既有导入路径。

4. **治理默认生效。** 权限门默认开启；规则语义调整为"无匹配规则 → 放行并记账"
   （`implicit allow`），显式 deny / ask 规则与 `pre_dispatch` 钩子否决默认全部有效。
   "能否被派发"交回 agent 解析层（未注册 / 未安装 → not found），不再由权限门承担。
   每次派发写入 `run.policy` 审计事件（判定、理由、命中规则、是否隐式放行）。

5. **诚实标注边界。** 本 ADR 不承诺 OS 级隔离：MAOP 目前不提供容器级沙箱
   （`core/security/sandbox.py` 自述边界为建议性、命令以完整宿主权限运行）。
   治理承诺的范围是**主派发链**（`delegate/drivers.py`），其余 spawn 点
   （工具执行、CLI 适配器框架、探测扫描等）不在本 ADR 承诺内。

## Consequences

**正面**

- 产品叙事与代码/决策记录第一次一致；新增贡献者不会再被 ADR-013 引到"再造一套 agent 运行时"上。
- 治理能力从"用户自己找到开关打开"变成"默认生效"，且每条判定都留痕。
- 维护面收窄：外部 CLI 生态的进步由上游负责，MAOP 专注编排、治理与观测。

**代价与风险**

- `POST /api/subagent/spawn` 默认返回 503（明确提示，非裸异常）；既有依赖该端点的用法需改走外部 CLI 委派。
- 权限门默认开后，任何显式 deny 规则都会立即生效——这是预期行为，但升级后可能出现"原来能跑现在被拒"。
  逃生舱：`MAOP_PERMISSION_ENFORCE=0`。
- 委派能力暂时变弱：MAOP 自身不再能"自产子 agent"，跨 agent 协作要靠外部 CLI 适配器之间的编排。

## Supersession

- **完全取代 ADR-013** 的"LLM 直连主路径 + CLI 降级"决策与"CLI driver 标记 deprecated"表述。
- **保留 ADR-013 的有效结论**：CLI 驱动不删除、既有 CLI 集成测试全部保留、
  LLM 直连作为 provider 抽象仍然存在（仅用于对话 / 分析 / 建议生成，不承担 agent 执行引擎角色）。
- ADR-013 正文保持原样不改写，仅在顶部加指向本 ADR 的 superseded 标记，以保留历史决策链路。

## References

- 评估报告：`deliverables/MAOP-治理层定位评估-20261201.md`
- 设计方案：`deliverables/MAOP-D1D2-治理默认开-设计方案-v3.md`
- 相关文档：`docs/product-consolidation.md` §1、`docs/technical-whitepaper.md`、
  `docs/quickstart.md`、`docs/adr/013-agent-llm-direct-cli-fallback.md`
