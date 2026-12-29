# 治理执行面矩阵（2026-12-21 快照；2026-12-25 更新 SQLite fallback 写锁；2026-12-26 补 chat / maop run 租户入口门；2026-12-27 旧入口 scopes 严格模式；2026-12-28 默认严格；2026-12-29 owner-only 读可见性）

图例：`enforced` 表示代码拦截且本次有回归测试；`recorded` 表示只留痕不保证拦得住；
`partial` / `missing` 表示边界未全接或未实现。**不是法律合规认证**。

| 入口 | 权限 | scopes | 审批 | 预算 | env | actor | 防篡改链 | 租户生命周期 | 配额 |
|---|---|---|---|---|---|---|---|---|---|
| `POST /api/engine/delegate` | enforced（治理动作 RBAC：viewer 只读、operator 提交/取消、admin 审批） | partial：准入子集 + **仅 read 时要求 adapter 的 `read_enforcement` 声明并走只读影子 workdir**；可选 `os_sandbox_unshare`；其余 admission-only 并记 `run.policy` | enforced | enforced（Dispatcher；默认 500 次/日、4h/日；USD 与 unpriced 策略可配） | enforced（`MAOP_ENV_STRICT`） | enforced（ledger requested_by + events） | enforced（生命周期事件 → `EnterpriseAuditLogger` 哈希链，AUDIT_LOG 开启时） | enforced（企业 edition；suspended/terminated/unknown/空租户/空登记表拒绝） | enforced（企业租户写入经 QuotaMiddleware，资源 `api_calls`） |
| `POST /api/engine/delegate-dag` | enforced | partial（同上；仅当**全部节点**为 read-only 且 workdir 存在才走影子） | enforced | enforced（Dispatcher） | enforced | enforced | enforced | enforced（提交时逐节点） | enforced |
| `POST /api/engine/delegate/{id}/approve` | enforced | partial（执行期同上） | enforced（CAS；重启对账处理 approved+compiled 中间态） | enforced | enforced | enforced（decided_by） | enforced | enforced | enforced |
| `POST /api/engine/delegate/{id}/reject` | enforced | n/a | enforced | n/a | n/a | enforced（decided_by + 事件） | enforced | missing（安全动作不强制 gate，管理员可随时拒绝） | enforced |
| `POST /api/engine/delegate/{id}/cancel` | enforced | n/a | n/a | n/a | n/a | enforced（事件 actor） | enforced | missing（安全动作不强制 gate） | enforced |
| `POST /api/engine/delegate-dag/{id}/approve` | enforced | partial（执行期全链判定） | enforced（整链 CAS） | enforced | enforced | enforced | enforced | enforced | enforced |
| `GET /api/engine/delegations*`、`GET /api/engine/delegate-dags/*` | enforced（治理动作 RBAC 的 read actions） | n/a | n/a | n/a | n/a | n/a | read-only | tenant filter on ledger rows（enforced）；**默认 off，`MAOP_GOVERNANCE_OWNER_ONLY=1` 时非管理员再按 `requested_by=认证 actor`（list/detail+chain/DAG/stats 同口径；空 owner/actor 不可见）** | n/a |
| `POST /api/dag/execute`（旧 DAG） | enforced（`require_admin`） | partial：顶层 `scopes` + `workdir`；**默认要求显式 `scopes`（省略在 Engine/Dispatcher 前 400）**；提供时逐 agent 节点做 AgentCard 子集校验并走只读影子；仅显式 `MAOP_LEGACY_SCOPES_REQUIRED=0` 才回退 `legacy_unscoped` 兼容路径 | missing（旧 DAG 无委托审批） | enforced（Dispatcher） | enforced | recorded（run_events） | enforced（所有 HTTP 写 → EnterpriseAuditLogger 哈希链） | enforced（`execution_block_reason`） | enforced（`^/api/dag/(execute\|auto-split)$` → `api_calls`） |
| `POST /api/bridge/call` | enforced（`require_admin`） | partial：**默认要求显式 `scopes`（省略在 Engine/Dispatcher 前 400）**；提供时做 AgentCard 子集校验 + 只读影子；仅显式 `MAOP_LEGACY_SCOPES_REQUIRED=0` 才回退 `legacy_unscoped` 兼容路径 | missing | enforced（第一批已改走 Dispatcher） | enforced（Dispatcher） | recorded（run_events） | enforced（HTTP 写进企业哈希链） | enforced（`execution_block_reason` + `tenant_context`） | enforced（`^/api/bridge/call$` → `api_calls`） |

## 说明与测试对照

- **scopes 只读影子**：`py/tests/test_scope_enforcement.py`。只有 `read` 时要求
  adapter 的 `read_enforcement=readonly_workdir_shadow` 声明（未声明 403），并走
  只读影子 workdir（显式 workdir 复制；无 workdir 用空临时目录；不存在 409）。
  只保护原 workdir 不被写；绝对路径、网络、凭据、命令都不是沙箱边界。含其他 scope
  时仍只做准入，并写 `run.policy(gate=scope, decision=admission_only*)`。
  可选 `read_enforcement=os_sandbox_unshare`（Linux）：`py/tests/test_scope_sandbox.py`
  证明 user/mount/net/pid namespace 下 workspace 与根文件系统只读、/tmp 为 tmpfs、
  无外网；缺 `unshare`/非 Linux 时 fail-closed。**当前六个 adapter 仍默认 shadow**，
  尚未逐个真实 CLI dogfood（本机 WSL 的 Windows CLI 在 Linux namespace 下
  interop 失败，所以未切换默认）。`sandbox_unavailable_reason`/`wrap_cli_command`
  现在对 WSL `/mnt/<drive>/`/`.exe` interop CLI 提前 fail-closed 并提示用原生 Linux
  安装或 shadow；不会静默降级。原生 Linux CLI 的真实任务验收仍未完成
  （2026-12-21 仅验证临时安装的原生 opencode 2.6.6 能在 sealed_scope 下
  `--version` 启动；无外网/空 HOME 凭据使完整模型任务未通过，见
  `docs/audits/os-sandbox-2026-12-21.md`）。
- **治理动作 RBAC**：`py/tests/test_governance_rbac.py`。`GovernanceAction` 见
  `docs/governance-action-rbac.md`；viewer/operator 首次获得有界的读/提交/取消，
  approve/reject 仍要 admin/superadmin；`/api/engine/run*` 仍 `require_admin`。
  另加对象级所有权：operator 只能取消自己 `requested_by` 的委托（admin/superadmin
  例外）；提交人不能 approve/reject 自己的委托或整条 DAG（actor 非空时生效）。
  **2026-12-29 对象级读可见性**：`test_delegation_owner_visibility.py`。
  `MAOP_GOVERNANCE_OWNER_ONLY=1`（默认 0，`MAOPSettings.governance_owner_only`）开启后，
  viewer/operator 的委托列表、详情+chain、DAG 查询、stats 只返回 `requested_by==actor`
  的记录；admin/superadmin 全量；空 actor/owner 对非管理员不可见；不可见详情/DAG 404；
  列表先过滤再 limit。默认仍租户内全可见；不改提交/审批/取消权限，也不等价于全端点
  租户隔离。
- **租户 agent/model ACL（2026-12-29）**：`py/tests/test_tenant_agent_model_acl.py`。
  默认关闭 `MAOP_TENANT_ACL_ENFORCE`；开启且企业 `TENANT_ISOLATION` 时，中央
  `Dispatcher` 在 driver 前按当前 `tenant_context()` 检查企业 Tenant 的
  `metadata.allowed_agents` / `metadata.allowed_models`：非空列表外的 agent/model
  拒绝（exit 126 + `run.policy(gate=tenant_acl, decision=deny)`），缺省/空列表不限制；
  空 tenant、registry 不可用、未登记、非法策略、非空 model 名单但 model 无法解析均
  fail-closed；model 取 `_effective_model.model_name` 否则 `config.model`，外部 CLI
  自选模型不能保证可核验。策略通过管理员 `PUT /api/tenant/{tenant_id}/policy` 写
  Tenant.metadata（`null` 不改 / `[]` 清限制）；`run_with_scope_enforcement` 传播
  tenant_context。**仍不是配额或全端点 tenant isolation/RLS**。
- **租户调度配额（2026-12-29）**：`py/tests/test_tenant_dispatch_quota.py`。默认关闭
  `MAOP_TENANT_QUOTA_ENFORCE`；开启且企业 `TENANT_ISOLATION` 时，Dispatcher 在所有
  前置门通过后、driver 前对当前 `tenant_context()` 调用既有 `billing_service.consume_quota(
  tenant_id, "dispatches", 1)`（QuotaManager 原子检查+计数）：无配额/hard_limit=0 放行
  但计数，超硬限 exit 126 + `run.policy(gate=tenant_quota, decision=deny)`；空 tenant /
  配额层异常 fail-closed；一次顶层 dispatch 只扣一次，不重复扣 `api_calls`、失败不退款。
  **只做调度的 `dispatches` 资源，不是全量资源配额**；不接 `Tenant.quota` / core
  `check_resource_quota` 影子源，不做并发槽位/agent 数/存储配额或全端点隔离。
- **预算**：`py/tests/test_budget_gate.py`；默认 starter caps `budget_daily_call_limit=500`、
  `budget_daily_wall_seconds=14400`（可用 env / settings 改，0 关闭该维度）。USD 限额
  仍默认 0（不设 USD 上限）；一旦设 USD 限额，未登记价格的模型默认拒绝
  （`budget_unpriced_policy=deny`），可设 `allow`；预算检查自身异常默认放行并记
  `bypass_error`，`budget_fail_closed=true` 时拒绝。`cost_entries.latency_ms` 现在从
  dispatch duration 写入，`BudgetStatus.daily_calls/daily_wall_seconds` 可读。
  `BudgetStatus` 另暴露 `daily_calls_priced` / `daily_calls_unpriced` /
  `daily_call_limit` / `daily_wall_limit_seconds` / `unpriced_call_cost_usd`；成本页
  显示今日 call/wall 用量，并在今日有未计价调用时提示 USD 合计不含其真实花费。
  **15 个 adapter 的 model 仍未登记单价**，所以 USD 预算的真实成本基础仍不完整。
- **旧入口**：`py/tests/test_legacy_entry_governance.py`。`/api/dag/execute` 与
  `/api/bridge/call` 新增可选 `scopes`（旧 DAG 另可选 `workdir`）；提供时做
  AgentCard 子集校验，read-only 走同一影子执行；不提供时写
  `run.policy(gate=scope, decision=legacy_unscoped)` 并保持兼容。bridge 现在
  也过 tenant lifecycle 与 `tenant_context`。两者修改类配额 pattern 已加入；
  旧 DAG 仍无审批机制。**2026-12-27** 引入
  `MAOP_LEGACY_SCOPES_REQUIRED`（`MAOPSettings.legacy_scopes_required`），
  **2026-12-28 默认由 0 翻为 1**：两入口默认省略 `scopes` 在 Engine / Dispatcher 之前
  直接 HTTP 400，不再写 `legacy_unscoped` 后执行；只有显式设 0 才恢复兼容路径
  （省略时额外记 `[governance.scope] legacy_unscoped` WARNING，并被
  `delegation_scorecard.py` 计为 `legacy_unscoped`，全局口径、窗口内、不可读为 n/a）。
  默认翻转前本地可得记分牌 `legacy_unscoped=0`（不是所有外部部署的证明）。
  显式 `scopes` 的空数组/AgentCard 校验/read-only 影子语义不变；回归见
  `test_legacy_scope_strict_mode.py`。**仍只是准入声明的必填要求，不是完整运行时权限/沙箱**。
- **租户**：`py/tests/test_tenant_governance_hardening.py`、`test_dag_tenant_attribution.py`。
  企业 `TENANT_ISOLATION` 开启时空 tenant / 空登记表 fail-closed；原先只覆盖
  `/api/engine` 的提交/批准与旧 DAG/bridge 的既有 gate，**不是所有端点**。
  **2026-12-26 补门**：`POST /api/chat`（含 `stream=true`）与 `POST /api/chat/stream`
  进入 ChatEngine / 记忆 / LLM / Dispatcher 前，以及 `maop run --tenant-id`
  进入 `MaopLoop` 前，统一复用 `tenant_service.execution_block_reason`。
  HTTP 身份只取认证态 `request.state.tenant_id`（`ChatRequestBody` 无租户字段，
  请求体伪造无效）；CLI 只接受显式 `--tenant-id`，operator 从
  `MaopTaskSpec.tenant` 透传。拒绝发生在任何 engine / agent / LLM 调用之前
  （chat 403，CLI `[BLOCK]` + 退出 1）；放行时 `tenant_context` 覆盖
  `ChatEngine.chat` / `chat_stream` 与 `MaopLoop.run`，结束后恢复。
  回归见 `test_tenant_entry_lifecycle_gates.py`。覆盖范围仍仅为这两条入口的
  **生命周期门与身份传播**；quota 或状态隔离不在本段，per-agent/model ACL 见
  2026-12-29 条。
  TenantManager 30s TTL 从 PG 重载（`MAOP_TENANT_RELOAD_TTL_S`）；**无 PG 时**在
  MAOP 侧自动挂 SQLite write-through fallback（`tenant_registry` 表，见
  `test_tenant_sqlite_fallback.py`），新 worker/重启后恢复租户状态，TTL 可见其它
  worker 的写入。SQLite fallback 用 `BEGIN IMMEDIATE` 包住整个 load→mutate→write，
  同机跨进程写者串行化（4 进程并发同名 create 只有 1 个成功）；仍是单机文件，
  不是跨主机租约；并发首次打开时 WAL 切换的瞬时 `SQLITE_BUSY` 有界重试。
- **配额**：`py/tests/test_tenant_governance_hardening.py`。企业 QuotaMiddleware 的
  `path_patterns` 增加 `^/api/engine/` → `api_calls`；只在企业开关开启且中间件
  初始化成功时强制，**不是新独立 quota 资源**。
- **审批恢复**：`py/tests/test_delegation_stale.py`；启动对账处理 `dispatched` 及
  `status=compiled AND approval_state in (approved, not_required)`；周期清扫同型。
  仍不能判断多 worker 下“已批准未 dispatched”的旧行究竟有无执行上下文，所以
  启动对账只在单 worker 时运行，多 worker 依赖 timeout+grace 清扫。
- **防篡改链**：`py/tests/test_governance_audit_bridge.py`。治理事件镜像到
  `EnterpriseAuditLogger`（category=delegation，action=agent_execute，metadata 带 event_kind）。
  所有 HTTP POST/PUT/PATCH/DELETE 请求也镜像为
  `AuditAction.API_CALL`（category=http_write，metadata 有 method/path/status/latency/roles，
  不含 request body/query）；helper 在 `maop/core/security/audit_chain.py`。
  MAOS 5.2.4 的 `EnterpriseAuditLogger.log` 直接把 Enum 传进 `str()` 摘要导致
  `verify_chain` 失败；MAOP 在 store 边界做了运行时枚举值归一化 shim（不改
  integrity-signed 的 MAOS 文件）。这是兼容补丁，MAOS 上游修好后应移除。
- **自动收敛审计（2026-12-28）**：`py/tests/test_delegation_auto_transition_audit.py`。
  启动对账 / 超时清扫把 `delegation_ledger` 的 `dispatched` 或
  `compiled(approved/not_required)` 改为 `failed`、`compiled(rejected)` 改为 `canceled`
  时，逐条写 `run_events(kind=auto_transition)` 并镜像到企业哈希链：payload 含
  `actor=system`、`trigger=startup_reconcile|stale_sweep`、`from_status`、`to_status`、
  `tenant_id`、`delegation_id`、`result=failure`；不写 task 正文。仅对本次
  `UPDATE ... RETURNING *` 实际改成的行通知（0 行 / 重复调用不重复记）；审计 sink 失败
  逐行 warning 且不回滚 DB。**仍非跨库事务**：DB commit 后、审计写成功前进程崩溃会
  留下缺口；不回填历史行，也不覆盖其它非 HTTP DB 写。`cancel_dispatched` 的 HTTP
  路径已有 HTTP 写审计 + `canceled` 事件，本批不再重复。
- **HTTP 访问审计**：`test_audit_middleware_wiring.py` 证明生产
  `setup_security_middleware` 明确 `add_middleware(AuditMiddleware, enabled=True)`；
  所有请求写 `maop.audit` 结构化日志（含身份/角色/租户/状态/延迟）；HTTP 写请求另进
  上面的 hash chain。**内部非 HTTP DB 写**不在链内。
- **仍缺**：除上述租户生命周期门之外的所有端点 tenant isolation / 对象级权限与资源隔离、
  云厂商价格/未计价覆盖、旧 DAG 无审批、除 delegation 自动收敛外的非 HTTP 内部写
  操作的 hash chain、OS 沙箱的默认启用与真实 CLI dogfood；更细粒度 DAG 对象可见性
  默认未开启（已实现 `MAOP_GOVERNANCE_OWNER_ONLY=1` owner-only opt-in，默认仍租户内全可见）。
  旧入口的显式兼容逃生舱（`MAOP_LEGACY_SCOPES_REQUIRED=0`）仍可按运维选择绕过
  scopes 必填；矩阵的默认口径是 **默认已拒绝省略 scopes**。
  不要把矩阵外的格子当成有保证。
