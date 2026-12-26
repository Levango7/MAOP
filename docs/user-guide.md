# MAOP 用户指南

> Multi Agents Orchestration Platform — 多智能体编排平台用户指南

## 第1章 概述

### 1.1 MAOP 是什么

MAOP（Multi Agents Orchestration Platform）是一个企业级多智能体编排平台，提供：

- 多 LLM 后端统一接入与路由
- MCP（Model Context Protocol）工具接入（工具市场面已按 ADR-032 默认下线）
- 多租户隔离与 RBAC 权限
- GDPR 合规与数据主体权利
- LDAP/Active Directory 集成
- 组织层级树与权限继承
- Agent 生命周期管理与自愈
- 委托治理：scopes 权限声明、人工审批、委托账本、DAG 幂等、审计哈希链（对外产品面）
- ~~三层记忆系统（短期 / 长期 / 向量）~~（ADR-032 已默认下线）

> **治理聚焦面（ADR-032，2026-12-21）**：旧记忆 / 向量检索 / 知识图谱 / 自我演化 / 工具市场的 API 与界面已**默认下线**（API 返回 HTTP 410）；代码与数据保留，回滚开关见 [ADR-032](adr/032-governance-surface-freeze-and-os-sandbox-boundary.md)。

### 1.2 系统要求

| 组件 | 最低版本 | 推荐 |
|------|---------|------|
| Python | 3.10 | 3.11+ |
| SQLite | 3.35 | 3.40+ |
| PostgreSQL | 13 | 15+（可选） |
| Node.js | 18 | 20+（仅 Dashboard） |

### 1.3 版本说明

MAOP 个人版（v5.9.0）为单机/小团队设计，包含 Agent 编排、委托治理与工具集成能力（旧记忆/演化/市场面已按 ADR-032 默认下线）。

**企业版功能**（RBAC、多租户、SSO、配额管理、审计日志、分布式执行等）由独立的商业包 **MAOS**（`maop-enterprise`）提供，需商业授权。个人版不包含这些功能。

如需企业版功能，请联系获取 MAOS 商业 license。

## 第2章 安装

### 2.1 pip 安装

```bash
pip install maop-orchestrator
maop init      # 创建 ~/.maop（默认配置 + 预构建 Dashboard）
maop start     # 个人版本机默认 owner 模式，无需登录
```

### 2.2 源码安装

命令示例：从源码安装 MAOP

```bash
git clone https://github.com/Levango7/MAOP.git
cd MAOP
pip install -e "py[dev]"
cd dashboard-enterprise && npm install && npm run build
```

### 2.3 可选依赖

以 `py/pyproject.toml` 为准，当前只有以下 extras：

| extras | 用途 |
|--------|------|
| `[dev]` | pytest / ruff / mypy 等开发工具 |
| `[ml]` | sentence-transformers / hnswlib |
| `[multimodal]` | CLIP 图像嵌入（torch + transformers；对应能力已按 ADR-032 默认下线） |
| `[otel]` | OpenTelemetry |
| `[postgresql]` | PostgreSQL + pgvector |
| `[enterprise]` | 企业模块所需第三方依赖（企业代码本身在私有仓 MAOS） |
| `[saml]` / `[etcd]` | 可选 SSO / etcd 后端 |

> `[all]`、`[ldap]`、`[vector]`、`[dashboard]` 在本版本**不存在**，此前文档写错，已更正。

## 第3章 配置

### 3.1 环境变量

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `MAOP_DATA_DIR` | `./data` | 数据目录 |
| `MAOP_DB_BACKEND` | `sqlite` | 数据库后端 |
| `MAOP_DATABASE_URL` | — | 数据库 URL |
| `MAOP_SQLITE_BUSY_TIMEOUT_MS` | `10000` | SQLite busy timeout |
| `MAOP_DB_PER_MODULE` | `0` | 是否每模块独立 DB |
| `HF_HUB_OFFLINE` | `0` | HuggingFace 离线模式 |

### 3.2 配置文件

MAOP 使用 YAML 配置文件，默认位于 `config/` 目录：

- `config/agents.yaml` — Agent 定义
- `config/models.yaml` — LLM 后端配置
- `config/mcp_servers.yaml`、`config/rules.yaml`、`config/tool_whitelist.yaml` — MCP 服务器、规则与工具白名单

租户不靠 YAML 配置：由企业版 TenantManager 管理，经 `/api/tenants/*` 端点增删查，状态持久化在 SQLite。

#### 3.2.1 CLI 原生 usage 出口（`usage_format`）

每个 agent 条目可声明 `usage_format`，与 `cli_args` 中的 `{usage_file}` 占位符**成对**出现，用于读取 CLI 自己的机器可读 usage 出口（而非 MAOP 自定义的 `[USAGE]` 协议行）。

- **已注册格式**：当前仅 `copilot`（GitHub Copilot CLI 的 `--usage-output-file`，解析 `tokenDetails`）。其余 CLI（codex/cline/cursor 等）无原生 usage 出口接线，不声明即不启用。
- **取值链**（权威口径）：原生 usage 文件（实测）→ `[USAGE]` 协议行（agent 自报）→ CJK 文本启发式（估算，成本侧标 `tokens_source=estimated`）。
- **契约**：
  - 有 `{usage_file}` 无 `usage_format` → 启动 WARN，占位符原样传给 CLI（不静默替换成空路径）。
  - 有 `usage_format` 无 `{usage_file}` → 当前无 warning，格式不生效。
  - 格式名必须对应已注册解析器；未注册格式解析返回空，退回协议行/启发式路径。
- **新增格式步骤**：在 `py/maop/core/agent/usage_protocol.py` 的 `_USAGE_FILE_PARSERS` 注册解析器，并在 `config/agents.yaml` 声明 `usage_format`、在 `cli_args` 加入 `{usage_file}`。成对契约与解析器存在性由 `py/tests/test_usage_config_contract.py` 守。

### 3.3 多租户配置

代码示例：创建租户（Python）

```python
from maop.core.tenant import TenantManager

mgr = TenantManager(root_dir="./data")
mgr.create_tenant(
    "tenant-001",
    display_name="Acme Corp",
    quota_tokens=1_000_000,
    allowed_models=["gpt-4", "claude-3"],
)
```

## 第4章 使用

### 4.1 启动服务

命令示例：启动 MAOP API 服务

```bash
maop start --host 0.0.0.0 --port 9079
```

### 4.2 组织层级

代码示例：创建组织树（Python）

```python
from maop.core.tenant.hierarchy import OrganizationHierarchy

h = OrganizationHierarchy("./data/maop.db")
h.create_organization("root", name="总部")
h.create_organization("eng", name="工程部", parent_id="root")
h.create_organization("eng-ai", name="AI 团队", parent_id="eng")

# 设置权限（子组织自动继承）
h.set_permissions("root", ["read", "deploy"])
h.set_permissions("eng", ["?["ci/cd"])

# 检查有效权限
eff = h.get_effective_permissions("eng-ai")
print(eff.permissions)  # ['ci/cd', 'deploy', 'read']
```

### 4.3 GDPR 合规

代码示例：处理数据主体访问请求（Python）

```python
from maop.core.tenant.compliance import GDPRComplianceManager

gdpr = GDPRComplianceManager("./data")

# Article 15: 知情权
request, report = gdpr.access_request("user-123", tenant_id="t1")

# Article 17: 删除权
request, report = gdpr.right_to_erasure("user-123", tenant_id="t1")

# Article 20: 数据可携权
request, report = gdpr.data_portability("user-123", tenant_id="t1")
```

### 4.4 LDAP 集成

代码示例：从 LDAP 同步用户（Python）

```python
from maop.core.security.ldap_provider import (
    LDAPConfig, LDAPProvider, GroupRoleMapping,
)

config = LDAPConfig(
    server_url="ldap://dc.example.com:389",
    bind_dn="cn=admin,dc=example,dc=com",
    bind_password="secret",
    user_base_dn="ou=users,dc=example,dc=com",
)

provider = LDAPProvider(config, group_mappings=[
    GroupRoleMapping(
        group_dn_pattern="cn=admins,ou=groups,dc=example,dc=com",
        role="admin",
    ),
])

# 同步用户
result = provider.sync_users()
print(f"synced={result.synced}, created={result.created}")

# 认证
auth = provider.authenticate("alice", "password")
print(f"authenticated={auth4uth.authenticated}, roles={auth.roles}")
```

### 4.5 分布式执行

分布式执行（多机 worker / Redis Streams 任务队列 / DAG 节点级分发）是企业版（MAOS HA）特性。

个人版仅支持单进程执行，适用于单机/小团队场景。如需分布式执行能力，请升级到企业版。

在个人版下执行 `maop worker start` 会明确提示"需企业版授权"并以非零退出码退出，不会静默启动分布式 worker。

## 第5章 治理层委托（Delegation Governance）

MAOP 是**外部 CLI agent 的编排与治理层**（ADR-031）：不提供 agent 运行时，只负责编译委托
规格、把关审批、追溯委托链与产物归属。

### 5.1 核心概念

- **委托规格（DelegationSpec）**：delegator / delegatee（应用 + subagent）/ task /
  scopes（请求权限声明；仅 read 时需 adapter 声明并走只读影子 workdir，其余仅准入）/ approval_required / dag_id + node_id / idempotency_key。
- **审批**：请求 scopes 为空 ⇒ 默认进入 `pending_approval`（不执行）；显式 `approval_required`
  强制审批。仅 pending 可批准/拒绝（事务化 CAS：并发批准唯一赢家执行，败者 409）。
- **委托链**：每笔委托登记 delegator/delegatee/scopes/审批状态/产物 hash + 归属/parent 链，
  可沿 parent 回溯完整授权路径（跨租户在边界截断）。
- **多步 DAG**：多个委托节点 + depends_on 拓扑执行；整链审批；DAG 级幂等键。

> **scopes 当前语义**：准入时与 AgentCard 的允许声明做子集校验。仅请求 `read`
> 时 adapter 必须声明 `read_enforcement=readonly_workdir_shadow`；执行在一次性只读
> 影子 workdir 中（显式 workdir 复制，未给则空临时目录，不会继承 cwd）。
> 其他 scopes 或网络/命令/凭据访问仍不受限制，这不是 OS 级沙箱。
> 见 [委托 scopes 语义](./delegation-scope-semantics.md)。

### 5.2 HTTP API（`/api/engine`，需 admin 角色）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/delegate` | 提交委托规格（scopes 空 ⇒ pending_approval） |
| GET | `/delegations?limit=` | 最近委托列表（limit 1–200） |
| GET | `/delegations/stats` | 治理记分牌：总数 / 完成 / 失败 / 孤儿 / 待审批（2026-12-16） |
| GET | `/delegations/{id}` | 详情 + root→leaf 授权链 + `cost_usd` 现算 |
| POST | `/delegate/{id}/approve` | 批准并执行（仅 pending；并发 CAS） |
| POST | `/delegate/{id}/reject` | 拒绝（终态，不执行） |
| POST | `/delegate/{id}/cancel` | 取消执行中委托（仅 dispatched；本进程立即取消并清理进程树；跨 worker 由执行方轮询账本后取消，`cancel_signal=false` 只表示本进程未直接发信号） |
| POST | `/delegate-dag` | 提交多步 DAG（`idempotency_key` 可选） |
| POST | `/delegate-dag/{dag_id}/approve` | 整链审批 + 拓扑执行 |
| GET | `/delegate-dags/{dag_id}` | DAG 全部节点状态 |

### 5.3 CLI（`maop delegate`）

```bash
maop delegate submit --app kilo --task "fix the bug" --scopes read,write
maop delegate submit --app codebuddy --task "review PR" --approval
maop delegate approve <id>        # 批准并执行
maop delegate reject <id>         # 拒绝（终态）
maop delegate cancel <id>         # 取消执行中委托（仅 dispatched，孤儿兜底）
maop delegate list                # 最近委托
maop delegate show <id>           # 详情：授权链 / tenant / usage / cost
maop delegate dag submit --nodes-file dag.json --idempotency-key k1
maop delegate dag show <dag_id> / dag approve <dag_id>
```

连接参数：`--base-url`（env `MAOP_DASHBOARD_URL`）/ `--api-key`（env `MAOP_API_KEY`）/
`--json` / `--http-timeout`。

### 5.4 dashboard

「委托链」页：列表（审批/状态徽标）、详情（规格 / 授权链 / 生命周期事件 / DAG 节点 /
租户 / 用量 / 成本）、pending 委托的批准/拒绝按钮、「新建 DAG」内联表单。

### 5.5 租户与成本

- **租户隔离**：委托写/读/审批全链按认证上下文 `tenant_id` 过滤——跨租户 id 一律 404；
  个人版（空租户）不参与过滤；幂等键租户内唯一。
- **用量与成本**：单笔委托完成时把 usage 快照（prompt/completion tokens + model）落链；
  详情 API 按 `models.yaml` 定价现算 `cost_usd`——**`null` = 未计价**（模型未登记定价），
  与 `$0`（免费模型）严格区分。

### 5.6 边界（诚实）

- 不提供 agent 运行时；自研 LLM 子 agent 默认停用（`MAOP_SUBAGENT_LLM=1` 临时恢复）。
- DAG 逐节点成本：节点执行拿到 usage（adapter 的 `[USAGE]` 协议行/原生出口）时，
  `GET /delegate-dags/{dag_id}` 按该节点账本现算 `cost_usd`；没有 usage 的节点为
  未计价（`null`，不是 $0）。整单 usage 仍保留在 result 级。
- 跨项目委托（外部应用接入）暂缓，等对方成熟。

## 第6章 故障排查

### 6.1 常见问题

| 问题 | 原因 | 解决方案 |
|------|------|---------|
| `WinError 5` 权限拒绝 | Windows temp 目录权限 | 设置 `MAOP_DATA_DIR` |
| `sqlite3.OperationalError: database is locked` | 并发写入冲突 | 增大 `MAOP_SQLITE_BUSY_TIMEOUT_MS` |
| `ImportError: ldap3` | 未安装 LDAP 库 | `pip install maop-orchestrator[ldap]` |
| `HuggingFace Hub 超时` | 网络问题 | 设置 `HF_HUB_OFFLINE=1` |

### 6.2 日志

日志默认输出到 stderr，可通过 `MAOP_LOG_LEVEL` 调整级别：

```bash
export MAOP_LOG_LEVEL=DEBUG
```
