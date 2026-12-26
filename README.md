# MAOP — Multi-Agent Orchestration & Governance Layer

> Plan-Execute-Verify orchestration for external CLI agents, with a
> governance control plane, delegation ledger, and real-time dashboard.

> **定位说明**：MAOP 是**多 Agent 编排与治理层**——通过 Plan-Execute-Verify 循环编排**外部 CLI agent**（`config/agents.yaml` 共 15 个顶层条目），而非自研 agent 运行时。内置 LLM provider 用于对话、分析与建议生成，不承担 agent 执行引擎角色。
>
> **定位的决策记录**：[ADR-031](docs/adr/031-governance-layer-positioning.md)（2026-12-01，取代 ADR-013 的"LLM 直连主路径"决策）。该 ADR 同时确立了治理默认生效的原则（权限门默认开、无规则放行并记账、每次派发留 `run.policy` 审计）。
>
> **适配器计数口径**（2026-12-21 用脚本核对 `config/agents.yaml`）：顶层共 **15** 个条目 = **13 个第三方 CLI 条目**（其中 `omniroute` 虽 `enabled: true` 但 `cli: ''`，派发时返回 `exit_code=-1`，不算开箱可用；实际可用第三方 CLI 为 12 个）+ **1 个自研适配器**（`doc-pipeline`，`driver: python`，不是第三方 CLI）+ **1 个 MAOP 自引用**（`max_self_ref_depth=3` 防递归）。能力矩阵/超时/SLA 见该文件。
>
> **治理聚焦面（ADR-032，2026-12-21）**：对外产品面已收敛为「外部 CLI agent 的委托与治理」。旧**记忆 / 向量检索 / 知识图谱 / 自我演化 / 工具市场**的 UI 与 API 已**默认下线**（API 返回 HTTP 410）；代码与数据保留，需要临时回滚时设 `MAOP_LEGACY_SURFACES_ENABLED=1`（API）与 `VITE_MAOP_NAV_PROFILE=full`（前端）。本 README 中涉及这些旧面的段落（能力表、Use Case 3、Dashboard、Core Modules）是**历史描述**，现状以 [ADR-032](docs/adr/032-governance-surface-freeze-and-os-sandbox-boundary.md) 为准。

## Architecture

```
Entry (maop.ps1 / cli.py)
  → Orchestrator (maop_loop.py + engine.py)
    → Dispatcher (delegate/dispatcher.py [shim] + delegate/dispatch_core.py + maop_plan.py)
      → Infrastructure (core/)
        → Data Layer (SQLite + JSON + YAML)
```

**Five-Layer Architecture:**

| Layer | Components | Purpose |
|-------|-----------|---------|
| Entry | `maop.ps1`, `cli.py` | CLI & startup |
| Orchestration | `maop_loop.py`, `engine.py` | Phase pipeline & DAG workflows |
| Dispatch | `delegate/dispatcher.py`, `delegate/dispatch_core.py`, `maop_plan.py` | Config-driven agent routing |
| Infrastructure | `core/` (11 files + 17 subpackages) | Shared services & utilities |
| Data | SQLite, JSON, YAML | Persistence & configuration |

> **定位提醒（ADR-031，2026-12-01）**：对外产品面是**外部 CLI agent 的编排与治理层**。
> **治理能力在 Infrastructure 层**——`core/agent/delegation`（委托账本 / 审批 CAS /
> DAG 幂等 / 成本快照）、`core/security`（派发门 / 审计）、`core/tenant`（隔离）、
> `core/cost_*` + `budget_guard`（成本与预算）。Orchestration 层的 PEV 循环
> （`maop_loop`）是历史资产，不作为"自研 agent 运行时"出售；个人版内置 LLM provider
> 只承担对话/分析/建议，不承担 agent 执行引擎角色。

## 双版架构（Dual Edition）

MAOP 自 2026-07-20 起采用 **单一代码库 + 运行时 Edition 检测** 的双版架构（详见 [ADR-016](docs/adr/016-dual-edition-architecture.md)），同一套核心代码同时服务两类用户。自 2026-08-20 起进一步采用 **双仓库物理隔离**（详见 [ADR-017](docs/adr/017-dual-repo-isolation.md)），企业代码移至私有仓库 [MAOS](https://github.com/Levango7/MAOS)：

- **个人版 (Personal)**：MIT 许可，零配置开箱即用，面向个人开发者和小团队
- **企业版 (Enterprise)**：Commercial 许可，面向企业客户，提供 RBAC / 多租户 / SSO / 审计 / HA 等企业级能力

### 能力对比

| 能力 | Personal | Enterprise |
|------|----------|------------|
| 多代理编排 (Multi-Agent Orchestration) | ✓ | ✓ |
| MCP Hub | ✓ | ✓ |
| 三层记忆 (Three-Layer Memory) | 已下线（ADR-032） | 已下线（ADR-032） |
| 向量检索 (Vector Search) | 已下线（ADR-032） | 已下线（ADR-032） |
| 预算守卫 (Budget Guard) | ✓ | ✓ |
| 熔断器 (Circuit Breaker) | ✓ | ✓ |
| 热重载 (Hot Reload) | ✓ | ✓ |
| 插件系统 (Plugin System) | ✓ | ✓ |
| RBAC 角色权限 | ✗ | ✓ |
| SSO (OIDC + SAML) 单点登录 | ✗ | ✓ |
| PostgreSQL 持久化 | ✗ | ✓ |
| Redis 高可用缓存 | ✗ | ✓ |
| Vault 密钥管理 | ✗ | ✓ |
| 多租户隔离 (Tenant Isolation) | ✗ | ✓ |
| Audit Log 审计日志 | ✗ | ✓ |
| n8n 集成 | ✗ | ✓ |
| RabbitMQ 消息队列 | ✗ | ✓ (可选依赖 pika) |
| etcd 分布式 KV | ✗ | ○ (planned, 可选依赖 etcd3) |
| License CRL 在线撤销 | ✗ | ✓ |
| 通知中心 (Email/Webhook/InApp + WS 实时推送) | ✗ | ✓ |
| Vue Dashboard 企业版路由 | ✗ | ✓ |

> 编排外部 CLI agent（口径：15 个顶层条目 = 13 个第三方 CLI 条目 + 1 个自研 doc-pipeline + 1 个 MAOP 自引用，已用脚本核实；`omniroute` 的 cli 为空，不算开箱可用）。非自研运行时。

> Enterprise = Personal ∪ Enterprise 独占能力；企业版包含所有功能。

### Edition 检测优先级

通过 `maop/config/edition.py` 的 `detect_edition()` 检测，优先级：

1. `set_edition()` 程序覆盖（测试 / 灰度）
2. `MAOP_EDITION` 环境变量
3. `maop.enterprise` 可导入 → 进入 ENTERPRISE **候选**，仍须 license 校验通过才判 ENTERPRISE（缺失/无效保持 `PERSONAL` 并记录降级）
4. 默认 `PERSONAL`

### FeatureFlag 统一 Gate

所有 edition 相关能力差异通过 `FeatureFlag` 枚举统一 gate，**禁止**在其他模块直接比较 `get_edition() == ENTERPRISE`：

```python
from maop.config.edition import has_feature, FeatureFlag, require_feature

if has_feature(FeatureFlag.RBAC):
    # 企业版逻辑
else:
    # 个人版逻辑或跳过

require_feature(FeatureFlag.SSO)  # 个人版抛 FeatureNotAvailable
```

### License 配置

企业版通过 Ed25519 license key 校验激活：

| 场景 | 行为 |
|------|------|
| 无 `MAOP_LICENSE_KEY` | honor-system 模式 + 警告日志（向后兼容） |
| key 有效 | 激活 ENTERPRISE |
| key 无效 / 过期 | 降级 PERSONAL + error 日志 + 7 天宽限期 |

```bash
# 配置 license（企业版）
$env:MAOP_LICENSE_KEY = "your-license-key-here"
maop start
```

License 颁发指南见 [docs/enterprise/license-issuance-guide.md](docs/enterprise/license-issuance-guide.md)。

### 后端默认值差异

| 后端类型 | Personal | Enterprise |
|----------|----------|------------|
| storage | sqlite | postgresql |
| cache | memory | redis |
| queue | sqlite | redis（默认；rabbitmq 可通过 `MAOP_QUEUE_BACKEND=rabbitmq` 启用，可选依赖 pika） |
| kv | sqlite | sqlite（默认；etcd 可通过 `MAOP_KV_BACKEND=etcd` 启用，可选依赖 etcd3） |
| secret | local | vault |

企业版后端不可用时自动降级到个人版后端（通过 `record_degradation()` 记录）。

### 双包发布 + 双仓库隔离

自 2026-08-20 起（[ADR-017](docs/adr/017-dual-repo-isolation.md)），企业代码物理隔离到私有仓库：

| 仓库 | 可见性 | 许可 | 内容 |
|------|--------|------|------|
| [Levango7/MAOP](https://github.com/Levango7/MAOP) | Public | MIT | 核心 + 个人版 |
| [Levango7/MAOS](https://github.com/Levango7/MAOS) | **Private**（商业闭源） | Commercial | 企业版模块（`maop/enterprise/` 下 29 个 .py） |

- `maop-orchestrator`（MIT）：核心 + 个人版功能，**不含** `maop/enterprise/`
- `maop-enterprise`（Commercial，**私有仓库**）：依赖 `maop-orchestrator`，提供 `maop/enterprise/` 模块。分发方式：由厂商直接交付 wheel，或授权客户用带 token 的 `gh release download` / Releases 页面下载（私有仓库的 Releases **不对外匿名可下**）

```bash
# 个人版（不含企业代码）——已发布到 PyPI（2026-10-10 起，maop-orchestrator 5.3.0 首次上线）：
pip install maop-orchestrator
# 备选 A：从 GitHub 子目录安装（跟着 master 走）：
pip install "maop-orchestrator @ git+https://github.com/Levango7/MAOP.git@master#subdirectory=py"
# 备选 B：装 Release 附件（每个 tag 由 CI 的 Release Assets 作业自动构建并挂载）。
# 下面这条是实测可装的：2026-11-12 从 v5.7.0 的 tag 提交构建，干净 venv（CPython 3.14）里
# `pip install` 该 wheel 后 `import maop` 报 5.7.0、`maop --help` 正常输出
# （wheel 3,809,597 B / sdist 4,889,931 B，与 Release 附件与 PyPI 回读一致）：
pip install "https://github.com/Levango7/MAOP/releases/download/v5.7.0/maop_orchestrator-5.7.0-py3-none-any.whl"
# 企业版（私有仓库）：安装厂商交付的 wheel，或授权后用 gh 下载
gh release download enterprise-v<版本> --repo Levango7/MAOS --pattern "*.whl"   # 需 gh auth login
pip install ./maop_enterprise-<版本>-py3-none-any.whl
```

`maop.enterprise` 可导入**不等于**企业版已激活。`detect_edition()`（`py/maop/config/edition.py`）把可导入仅当作 ENTERPRISE 候选，随后由 `maop.enterprise.license.LicenseValidator` 校验 `MAOP_LICENSE_KEY` 或 `data/license.key`；缺失或无效则保持 `PERSONAL` 并记录降级。2026-08-11 之前 import 即调用 `set_edition(Edition.ENTERPRISE)` 的存在即激活机制是公开绕过路径，已移除；`maop/enterprise/__init__.py` 现在只做 license 感知日志与模块完整性校验。

### 版本兼容地板（MAOP ↔ MAOS）

两个包共享 `maop.enterprise` 命名空间，且 MAOP 直接 import 它
（如 `dashboard/routers/notifications.py` 导入 `maop.enterprise.notification.models`），
因此二者是**双向锁步**关系。当前声明：

| MAOP | 要求 MAOS | 依据 |
|---|---|---|
| **≥ 5.2.1** | **≥ `enterprise-v5.2.3`** | MAOS `enterprise-v5.2.3` 起"空 `tenant_id` 不再等于所有租户"（`f9cbc70`），MAOP 的通知列表端点据此改为显式传 `all_tenants=True`（`a09146b`）。**旧 MAOS 配新 MAOP**：低版本不接受该参数；**新 MAOS 配旧 MAOP**：admin 的渠道/规则/模板列表恒空。 |

> 这条约束**无法用 pip 依赖表达**——`maop-enterprise` 是私有包，既不在
> `maop-orchestrator` 的依赖里，也不会从 PyPI 解析（`pyproject.toml` 的 `[enterprise]`
> extra 只列企业模块所需的第三方依赖）。故以本节 + CHANGELOG 声明为准，
> 并由 `py/tests/test_maos_version_floor.py` 守卫其不被静默删除。

**运行时强制检查**（2026-10-28 实施）：企业版激活（license 校验通过）后，
`py/maop/config/edition.py` 的 `_check_maos_version_floor()` 读取
`importlib.metadata.version("maop-enterprise")`，低于
`MIN_MAOS_VERSION`（当前 `5.2.3`）即抛 `RuntimeError` 并给出升级命令——
`pip install --no-deps`、手工拼 wheel、旧 venv 残留绕过安装期约束时，
不会等到第一次调用通知列表才 500。读不到版本（裁剪 wheel / editable 元数据
缺失）只告警不阻断；测试运行器内降级为 ERROR 日志；联调可用
`MAOP_SKIP_MAOS_VERSION_CHECK=1` 临时跳过。

反向约束在 MAOS 侧：`maop-enterprise` 的 `pyproject.toml` 声明
`maop-orchestrator>=5.2.1,<6.0.0`。注意 **MAOS 的 `.py` 源码受完整性
manifest 签名保护**，任何改动（含这类校验代码）都必须由持离线生产私钥方重签
`_integrity_manifest.json` 才能过 CI 的 release guard（`scripts/test_signing_key.pem`
在信任锚轮换后已不配对打包公钥）——故版本校验落在 MAOP 一侧实施。

> **开发者注意**：开发企业版功能需要同时 clone 两个仓库：
> ```bash
> git clone https://github.com/Levango7/MAOP.git
> git clone https://github.com/Levango7/MAOS.git
> cd MAOP/py && pip install -e .
> cd ../../MAOS && pip install -e .
> ```

### 分布式执行边界

分布式执行（多机 worker / Redis Streams 任务队列 / DAG 节点级分发）是企业版（MAOS HA）特性。

个人版仅支持单进程执行，适用于单机/小团队场景。如需分布式执行能力，请升级到企业版。

具体而言：
- `maop worker start` 命令在个人版下会明确提示"需企业版授权"并以非零退出码退出，不会静默启动分布式 worker。
- `worker/agent_executor.py` 与 `worker/distributed_worker.py` 的代码仅在企业版激活时运行；个人版下这些模块的覆盖率盲区不阻断交付（因不启用）。

## Quick Start

### 方式 A：从 wheel 安装（个人版推荐）

```bash
pip install maop-orchestrator
maop init                 # 写入 ~/.maop：默认 config + 预构建 Dashboard
maop start                # 打开 http://127.0.0.1:9079
maop run --task "refactor auth module"
maop delegate submit --app kilo --task "review this repo" --scopes read   # 治理层委托
maop delegate list        # 委托链追溯（show <id> 看授权链）
```

首次 `maop start` 在个人版 + 回环地址下自动进入 **owner 模式**（仅本机免登录）；
数据、日志与配置都在 `~/.maop`，不会写入 site-packages。远程监听仍要求认证。

### 方式 B：从源码运行（开发）

```bash
cd py && pip install -e .
cd ../dashboard-enterprise && npm install && npm run build && cd ..
maop start --port 9079
maop run --task "refactor auth module"
maop health
pytest py/tests
```

> **Security Notes for Development:**
> - `start.sh` defaults to `127.0.0.1` — do NOT set `MAOP_HOST=0.0.0.0` without `MAOP_AUTH=1`
> - Never commit `.env` files (see `.gitignore`)
> - Run `make lint` before committing (includes ruff + mypy)
> - For production: use `docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d`

**Choose your starting point:**

| Goal | Command | Learn more |
|------|---------|------------|
| Run a quick task | `maop run --task "..."` | [Use Case 1](#1-personal-developer--multi-agent-coordination) |
| Delegate with traceability | `maop delegate submit --app kilo --scopes read ...` | [治理层委托](#治理层委托maop-delegate) |
| Deploy with auth | `MAOP_AUTH=1 maop start` | [Use Case 2](#2-enterprise-deployment--rbac--multi-tenant) |
| Chat with memory | Open dashboard → Chat tab | [Use Case 3](#3-tool-calling--memory-augmented-chat) |
| View costs | Dashboard → Overview → Cost | [Cost Tracking](#cost-tracking) |
| Activate enterprise | `MAOP_LICENSE_KEY=... maop start` | [双版架构](#双版架构dual-edition) |

## 治理层委托（`maop delegate`）

MAOP 作为治理层（Queen 控制平面，不执行）：每笔委托有 **请求权限声明**
（`scopes`，准入时做子集校验；仅请求 `read` 时须 adapter 声明 read enforcement，
并使用一次性只读影子 workdir，可选 Linux `os_sandbox_unshare` namespace 强化，
其余仍不是 OS 级运行时权限）、可选人工审批、产物归属
与 root→leaf 授权链，全部落本地账本可追溯。详见
[委托 scopes 语义](./docs/delegation-scope-semantics.md)。

```bash
maop delegate submit --app kilo --task "fix the bug" --scopes read,write
maop delegate submit --app codebuddy --task "review PR" --approval   # 待审批
maop delegate approve <delegation_id>                                # 批准并执行
maop delegate reject  <delegation_id>                                # 拒绝（终态）
maop delegate list                                                   # 最近委托
maop delegate show <delegation_id>                                   # 详情 + 授权链
maop delegate dag submit --nodes-file dag.json                       # 多步 DAG（整链审批）
```

连接参数（每个子命令通用）：`--base-url`（env `MAOP_DASHBOARD_URL`，默认
`http://127.0.0.1:9079`）、`--api-key`（env `MAOP_API_KEY`）、`--json`、
`--http-timeout`。

## Use Cases

### 1. Personal Developer — Multi-Agent Coordination

Orchestrate multiple agents for a complex refactoring task:

```bash
# Define agents with complementary capabilities
# config/agents.yaml already includes coder, analyst, reviewer

# Run a task that requires planning + coding + review
maop run --task "refactor auth module to use JWT"

# Monitor real-time progress via dashboard
# Open http://localhost:9079 -> Overview tab shows live delegation
# Real-time updates via WebSocket at /ws
# (HTTP SSE transport is active at /api/chat/stream; see ADR-006 for design history)
```

**Key features used:**
- Dynamic routing: agent selected by capability match + regex scoring
- Circuit breaker: auto-failover if an agent fails repeatedly
- Three-layer memory: context preserved across agent handoffs（ADR-032 已默认下线）
- Plan-Execute-Verify loop: auto-validation after each step

### 2. Enterprise Deployment — RBAC + Multi-Tenant

Deploy with authentication and role-based access control:

```bash
# Enable authentication
$env:MAOP_AUTH = "1"
$env:MAOP_JWT_SECRET = "your-secret-key"
maop start --port 9079

# Login as admin (password is printed to console on first launch; set MAOP_ADMIN_PASSWORD to override)
# First launch auto-generates admin password

# Create tenants and assign roles via dashboard
# -> Settings -> RBAC -> Add Tenant
# -> Settings -> RBAC -> Add User with role (admin/operator/viewer)

# Governance boundaries in this build:
# - Delegation ledger rows are tenant-scoped; /api/engine writes consume the
#   enterprise api_calls quota when tenant isolation is enabled
# - Tenant lifecycle (suspended/terminated/unknown) blocks delegation submit/approve;
#   read APIs and every legacy endpoint do NOT yet have full tenant isolation
# - read-only scopes use a disposable shadow workdir (optional Linux namespace
#   sandbox); other scopes remain admission declarations, not an OS sandbox
# - When AUDIT_LOG is enabled, all HTTP write requests and governance lifecycle
#   events are mirrored into the enterprise hash chain; internal DB writes outside
#   HTTP are still not covered
```

**Key features used:**
- JWT authentication with persistent revocation blacklist
- RBAC roles (credential base roles ∪ RBAC grants; see docs/rbac-effective-roles.md)
- Tenant-scoped delegation ledger, lifecycle gates and write-quota middleware
- Enterprise hash-chain audit for all HTTP write requests plus governance lifecycle events
- TLS support for production (MAOP_TLS=1)

> **Optional backends (RabbitMQ / etcd):** these are documented capabilities
> but are **off by default**. Enable them in production by adding the matching
> Compose profile and the corresponding env override:
> ```bash
> # RabbitMQ queue backend (needs optional `pika` dep, MAOP_QUEUE_BACKEND=rabbitmq)
> docker compose -f docker-compose.yml -f docker-compose.prod.yml \
>   --profile rabbitmq up -d
> # etcd distributed KV backend (needs optional `etcd3` dep, MAOP_KV_BACKEND=etcd)
> docker compose -f docker-compose.yml -f docker-compose.prod.yml \
>   --profile etcd up -d
> ```

### 3. Tool Calling + Memory-Augmented Chat

> **注（ADR-032）**：三层记忆 / 知识图谱 / 多模态记忆的 API 与界面已默认 410 下线；本节当前仍有效的是 Chat + MCP 工具调用。

Build a knowledge-augmented assistant:

```bash
# Start dashboard
maop start

# Via Chat UI (http://localhost:9079 -> Chat tab):
# 1. Ask: "Summarize the auth module's design"
# 2. Agent uses MCP tools to read files
# 3. Three-layer memory stores the conversation context
# 4. Follow-up: "What are the security risks?"
# 5. Agent retrieves episodic memory from previous turn

# Via API:
curl -X POST http://localhost:9079/api/chat `
  -H "Content-Type: application/json" `
  -d '{"message": "Analyze the routing algorithm", "stream": true}'
# Returns streaming response with real-time output
```

**Key features used:**
- MCP integration: Stdio/WebSocket/HTTP SSE transports (SSE active at /api/chat/stream; ADR-006 superseded)
- Three-layer memory: Working (current turn) -> Episodic (conversation) -> Semantic (knowledge graph)（ADR-032 已默认下线）
- Tool lifecycle: register -> enable -> call -> disable
- Streaming: WebSocket for bidirectional + HTTP SSE for unidirectional real-time output (SSE at /api/chat/stream; ADR-006 superseded)

**Multimodal memory（已按 ADR-032 默认下线；以下为历史说明）(personal edition, CLIP):** with the `[multimodal]` extra
installed (`pip install maop-orchestrator[multimodal]`), images uploaded in chat
are embedded into the same 512-dim CLIP space as text and become searchable
across modalities ("find the screenshot with the red error banner"). Uploads
return immediately; embedding runs on a background batch queue, and a graceful
shutdown flushes what is pending. Without the extra the space still runs on a
deterministic **non-semantic** fallback (logged as degraded) and upload
auto-indexing stays off, so nothing changes for existing deployments — see
`MAOP_MULTIMODAL_PROVIDER` / `MAOP_MULTIMODAL_AUTO_INDEX` in
[docs/configuration.md](docs/configuration.md) and ADR-022.
Measure how well it actually retrieves with `maop eval multimodal`
(NDCG@5 over a labelled synthetic corpus: ~0.87 with CLIP, ~0.10 on the
non-semantic fallback — see docs/audits/m22-b4-retrieval-quality.md).

## Cost Tracking

MAOP includes built-in cost tracking for LLM API usage:

```bash
# View cost summary via dashboard
# -> Overview tab -> Cost section shows:
#   - Total cost (today / week / month)
#   - Cost per agent
#   - Cost trend chart

# Via API
curl http://localhost:9079/api/cost/summary
# Returns: {"status": "ok", "summary": {"total_tokens": 0, "total_cost_usd": 0.0,
#                                      "total_calls": 0, "by_model": {...},
#                                      "by_agent": {...}, "by_session": {...}}}
# 字段定义见 core/cost_tracker.py::CostSummary；支持 ?session_id= / ?agent=
# / ?start_date= / ?end_date= 过滤（2026-10-05 与实现核对更正：此前这里写的是
# 无信封的 {"today","week","month"...}，两层都不对——既没有 today/week/month
# 字段，响应体外还有 status/summary 信封）。

# Set budget limits
curl -X PUT http://localhost:9079/api/cost/budget `
  -d '{"daily_limit": 10.0, "monthly_limit": 200.0}'
# When budget exceeded, dispatcher blocks new delegations (exit_code=-6)
```

**How it works:**
- `CostTracker` records token counts (input/output) and estimated cost per call
- `BudgetGuard` enforces daily/monthly limits — excess requests return `exit_code=-6`
- Cost data stored in SQLite `budget_ledger` table
- Dashboard auto-refreshes every 30s
## Configuration

Agents are defined in `config/agents.yaml`:

```yaml
agents:
  - name: coder
    driver: openai
    model: gpt-4
    capabilities: [code, debug, refactor]
  - name: analyst
    driver: anthropic
    model: claude-3
    capabilities: [analyze, summarize]
```

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `MAOP_HOME` | `~/.maop` | 可写安装目录（`maop init` 写入 config/data/dashboard） |
| `MAOP_ROOT_DIR` | auto-detect | 运行根目录；未设置时依次探测源码仓库与 `MAOP_HOME` |
| `MAOP_ENV` | development | Environment (development/production) |
| `MAOP_JWT_SECRET` | — | JWT secret (required in production) |
| `MAOP_OTEL_ENABLED` | 0 | Enable OpenTelemetry tracing |
| `MAOP_OTEL_EXPORTER` | none | OTel exporter (otlp/console/none) |
| `MAOP_TLS` | 0 | Enable TLS |
| `MAOP_JSON_LOG` | 0 | Enable JSON structured logging |
| `MAOP_PLUGIN_STRICT_CHECKSUM` | 0 | Enforce plugin checksum validation |
| `MAOP_DRY_RUN_ENFORCE` | 0 | 强制 deploy/pipeline/fileops 路由声明 dry-run（fail-closed：执行器尚无信号产出，开启会使这些任务卡在 verify；详见 `.env.example`） |
| `MAOP_EDITION` | auto-detect | 强制 edition（personal/enterprise），覆盖自动检测 |
| `MAOP_LICENSE_KEY` | — | 企业版 license key（缺失时 honor-system，无效时降级 personal + 7 天宽限期） |

## Dashboard

Web dashboard at `http://localhost:9079` with:

- Agent status & monitoring with availability charts
- Performance metrics with latency distribution & radar charts
- Cost tracking with trend analysis & agent cost breakdown
- Real-time streaming for task execution (WebSocket + HTTP SSE)
- ~~Memory search & knowledge graph visualization~~（ADR-032 默认 410 下线）
- ~~Self-evolution suggestions & analysis~~（ADR-032 默认 410 下线）
- Multi-tenant support with per-tenant quotas (enforced on covered API paths; see the governance matrix)

前端源码位于 `dashboard-enterprise/`（Vue 3 + Vite），构建产物输出到 `dashboard/dist-enterprise/`。原生 JS 版本已于 v4 移除（git history 留存）。

> **技术栈说明**：Vue 3 是前端框架（声明式 UI、组件化、响应式数据），Vite 是构建工具（dev server + 生产打包）。两者配合使用，无冲突。详见 [DESIGN_RULES.md 第 10 节](docs/DESIGN_RULES.md)。

## Core Modules

| Module | Description |
|--------|-------------|
| `core/reliability/services.py` | Service container & dependency injection |
| `core/backends/db_utils.py` | Connection pool & unified SQLite access |
| `core/agent/evolution/phases.py` | Phase context & result models |
| `core/monitoring/otel.py` | OpenTelemetry native tracing integration |
| `core/agent/delegation/a2a.py` | Agent-to-Agent (A2A) protocol implementation |
| `core/evolution/regression.py` | CI/CD regression testing & persona simulation（ADR-032 已默认下线） |
| `core/security/byok.py` | Bring-Your-Own-Key gateway |
| `core/evolution/skill_version.py` | Skill Git-based version management（ADR-032 已默认下线） |
| `core/tenant/manager.py` | Multi-tenant isolation & quota management（RLS/配额/审计子模块见 `core/tenant/`） |
| `core/reliability/event_bus.py` | Async event bus |
| `core/reliability/circuit_breaker.py` | Circuit breaker pattern |
| `core/memory/vector.py` | Vector store for semantic search（ADR-032 已默认下线） |
| `core/reliability/streaming.py` | Streaming infrastructure (WebSocket + HTTP SSE at /api/chat/stream；ADR-006 的"SSE 删除"决定已于 2026-07-21 被 Python 重写取代，SSE 回归) |
| `core/security/` | 安全子包：认证、授权、加密、密钥管理等安全相关能力（2026-07 新增；core/ 现有 17 个子包，见架构表） |
| `config/edition.py` | Dual-edition 注册表与 FeatureFlag gate（[ADR-016](docs/adr/016-dual-edition-architecture.md)） |
| `enterprise/` | 企业版扩展模块（rbac/tenant/audit/sso/ha/license/n8n 等，仅 `maop-enterprise` 包含） |

## Development

```bash
# Lint
python -m ruff check py/maop/

# Type check
python -m mypy py/maop/ --ignore-missing-imports

# Test
python -m pytest py/tests/ -v

# Build frontend (Vue dashboard)
cd dashboard-enterprise && npm run build
```

## Decision Records

Key architectural decisions in [docs/adr/](docs/adr/README.md):
- [ADR-001](docs/adr/001-python-yaml-bridge.md) — Python YAML bridge
- [ADR-002](docs/adr/002-server-merge-orchestrator-deprecation.md) — Server merge + orchestrator deprecation
- [ADR-003](docs/adr/003-mock-fallback-removal.md) — Dashboard mock fallback removal
- [ADR-004](docs/adr/004-security-hardening.md) — Security hardening
- [ADR-005](docs/adr/005-powershell-retention.md) — PowerShell retention
- [ADR-006](docs/adr/006-sse-removal-sync-architecture.md) — SSE removal + sync architecture (Superseded)
- [ADR-007](docs/adr/007-cache-warmup-fix.md) — Cache persistence + warmup fix
- [ADR-008](docs/adr/008-dual-arch-scheduling-audit.md) — Dual-arch scheduling audit
- [ADR-009](docs/adr/009-python-primary-engine.md) — Python primary engine architecture
- [ADR-010](docs/adr/010-bugfix-batch.md) — Batch bugfix (critical/high/medium)
- [ADR-011](docs/adr/011-state-unification.md) — State source unification
- [ADR-012](docs/adr/012-routing-refactor.md) — Config-driven routing refactor
- [ADR-013](docs/adr/013-agent-llm-direct-cli-fallback.md) — Agent LLM direct + CLI fallback
- [ADR-014](docs/adr/014-ha-single-instance-status.md) — HA 单实例状态（Superseded by ADR-015）
- [ADR-015](docs/adr/015-distributed-ha-redis-lease.md) — 分布式 HA Redis 租约
- [ADR-016](docs/adr/016-dual-edition-architecture.md) — 双版架构（Personal / Enterprise）
- [ADR-017](docs/adr/017-dual-repo-isolation.md) — 双仓库物理隔离

## 版本说明

MAOP 个人版（v5.9.0）为单机/小团队设计，包含 Agent 编排、委托治理与工具集成能力（旧记忆/演化/市场面已按 ADR-032 默认下线）。

**企业版功能**（RBAC、多租户、SSO、配额管理、审计日志、分布式执行等）由独立的商业包 **MAOS**（`maop-enterprise`）提供，需商业授权。个人版不包含这些功能。

如需企业版功能，请联系获取 MAOS 商业 license。

## License

MIT License — see [LICENSE](LICENSE) for details.

> **Enterprise Edition Note**: `maop-enterprise` 包及其 `maop/enterprise/` 模块（位于私有仓 [Levango7/MAOS](https://github.com/Levango7/MAOS)，本仓不含该目录）遵循 Commercial 许可，详见 [docs/enterprise/license-issuance-guide.md](docs/enterprise/license-issuance-guide.md)。
