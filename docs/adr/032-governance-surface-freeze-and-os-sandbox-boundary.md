# ADR-032: 治理聚焦面的可逆下线与 OS 沙箱边界（2026-12-21）

## Status

Accepted (2026-12-21) — 用户授权先冻结、后再次明确“那就先下线吧”；并要求给出 OS 沙箱取舍建议。
同日实现从“仅 UI 冻结”升级为“UI 冻结 + 旧 API 默认 410 下线”。

## Context

- ADR-031 把 MAOP 定位为**外部 CLI agent 的编排与治理层**。该层真正需要的是
  委托账本、审批/拒绝、scope、成本/预算、RBAC/租户与审计链——不是三层通用记忆、
  自演化/AB 实验或技能市场。
- 旧页面并非已被彻底删除：`docs/product-consolidation.md` 曾把记忆/演化/技能
  市场列为核心或 B 级，ROADMAP 也有多模态记忆条目，后端和测试仍有引用；Chat
  还嵌入在执行页 `/run`。用户确认“先下线”后，仍选择**可逆下线**：保留代码、
  测试与数据，默认不对外提供，设置回滚变量才恢复。
- OS 沙箱 `os_sandbox_unshare` 被设计为无外网、`HOME=/tmp/home` 无凭据。
  2026-12-21 临时安装原生 Linux `opencode` 2.6.6 后，`--version` 在真实
  `_run_cli` + `sealed_scope` 中 exit 0，但完整 `run` 任务 exit 1。为让它联网而给
  unshare 加网络/凭据透传，会把一个自洽的强隔离边界改成难以解释的半沙箱。

## Decision

### 1. 旧 UI 表面：默认冻结，可逆恢复

- 默认 `governance` 档位下，下列深链经路由守卫回到
  `/home?notice=legacy_surface_frozen`，Overview 显示一次性提示：
  `/memory` 及其子路径、`/search`、`/vector`、`/knowledge-graph`、
  `/capability/market`、`/skill-market`、`/capability/evolve`、`/evolve`、
  `/evolution-history`。
- `VITE_MAOP_NAV_PROFILE=full` 恢复旧侧栏与这些路由的访问（守卫在 full 下不拦截）。

### 2. 旧 API 表面：默认 HTTP 410，app 级统一门禁

- `maop.dashboard._legacy_surfaces.reject_retired_legacy_surface` 作为 FastAPI
  app 级依赖注册在 `server.app` 上；默认对下列已注册路由（包括 `/api/v1/...`
  别名、全部 HTTP 方法）返回 **410 Gone**：
  - `/api/memory/*`、`/api/neural/*`
  - `/api/evolution/*`、`/api/evolve/*`
  - `/api/vector/*`、`/api/graph/*`、`/api/knowledge/*`、`/api/knowledge-graph`
  - `/api/chat/memory/*`
  - `/api/mcp/marketplace/tools*`
  - `/api/agents/upgrade/status`、`/api/agents/{name}/memory*`，以及同一 agent 前缀
    下的 evolve、evolution-status、upgrade、upgrade/check 子路径
- 响应带 `X-MAOP-Legacy-Surface: retired`；没有删除路由、组件或数据。
- **回滚**需同时设置：后端 `MAOP_LEGACY_SURFACES_ENABLED=1`，前端
  `VITE_MAOP_NAV_PROFILE=full`（构建期）。二者版本不同步时，UI 恢复但 API 仍
  410（或相反），这是显式的两段式回滚边界。
- 不受门禁影响：`/api/engine/*` 委托/审批/审计、`/api/audit/*`、正常 Agent CRUD、
  `/api/chat` 本体、`/api/mcp/servers` 等治理主链与相邻能力。Chat 仍留 `/run`。
- 不删除数据/数据库。若未来清理，需要另外的迁移/备份确认与使用量证据。
- 现有 Playwright E2E 是旧全量页面的回归套件，`playwright.config.js` 的
  webServer 环境使用回滚档位（`VITE_MAOP_NAV_PROFILE=full` +
  `MAOP_LEGACY_SURFACES_ENABLED=1`）；默认冻结/410 由前端单元测试与
  `test_legacy_surface_retirement.py` 覆盖。

### 3. OS 沙箱：保持严格离线 opt-in，不向 unshare 注入网络/凭据

- 六个已配置 read-only adapter 的默认仍是 `readonly_workdir_shadow`；不得因为
  原生 CLI 能 `--version` 就切换。
- `os_sandbox_unshare` 继续保持：只读 root/workdir、tmpfs /tmp、无外网、空 HOME；
  只适用于离线安全 CLI 的显式 opt-in。
- 如果未来要验证/交付“联网真实 CLI 的 OS 隔离”，应另建 **OCI 容器**
  （Docker/Podman 等）后端，显式声明每 adapter 的网络与凭据挂载策略，并以真实
  CLI 任务 dogfood 证明后再考虑默认。不使用 MAOP 旧的抽象 `ContainerRuntime`，
  不给当前 unshare 加 `--net` / 继承宿主机 HOME。
- 当前不投入容器后端；`batch-os` 以产品决定 retired，非“真实端到端已通过”。

## Consequences

- 默认 UI 不再渲染旧记忆/技能市场/自演化页面，深链回首页并提示。
- 默认旧 API 返回 410；HTTP 方法和 v1 别名都覆盖，调用方可迁移到主治理链。
- 保留完整源码、路由定义、测试与数据；回滚为后端运行期变量 + 前端构建期变量。
- 数据未删、Chat 保留、MCP servers 可用；这些是“下线旧表面”，不是全量重构。
- `batch-os` retired：OS 沙箱联网真实任务未验收且不阻塞本决策；未来容器后端
  属于独立工作项。当前交付以可验证的 shadow 边界为准。

## References

- [ADR-031](031-governance-layer-positioning.md)
- [治理 v1 产品 profile](../governance-v1-product-profile.md)
- [OS 沙箱原生 CLI 启动探测](../audits/os-sandbox-2026-12-21.md)
