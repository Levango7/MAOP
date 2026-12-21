# ADR-032: 治理聚焦面的可逆冻结与 OS 沙箱边界（2026-12-21）

## Status

Accepted (2026-12-21) — 用户授权：“这些你确定没有用的话，不符合现有的产品决策，
你可以选择冻结/下线”，并要求给出 OS 沙箱取舍建议。

## Context

- ADR-031 把 MAOP 定位为**外部 CLI agent 的编排与治理层**；默认 `governance`
  档位已隐藏旧折叠导航，但 `/memory*`、`/capability/market`、
  `/capability/evolve` 等深链仍能渲染，看起来像仍对外承诺的常规能力。
- 这些表面并非已证明无用：`docs/product-consolidation.md` 曾把记忆/演化/技能市场
  列为核心或 B 级，ROADMAP 也有多模态记忆条目，后端和测试仍有引用；Chat 还嵌入
  在执行页 `/run` 中。没有足够的使用量证据支持删除组件、清数据或关闭 API。
- OS 沙箱 `os_sandbox_unshare` 被设计为无外网、`HOME=/tmp/home` 无凭据。
  2026-12-21 临时安装原生 Linux `opencode` 2.6.6 后，`--version` 在真实
  `_run_cli` + `sealed_scope` 中 exit 0，但完整 `run` 任务 exit 1。为让它联网而给
  unshare 加网络/凭据透传，会把一个自洽的强隔离边界改成难以解释的半沙箱。

## Decision

### 1. 旧 UI 表面：可逆冻结，不在没有使用证据时删除

- 默认 `governance` 档位下，下列深链经路由守卫回到
  `/home?notice=legacy_surface_frozen`，Overview 显示一次性提示：
  `/memory` 及其子路径、`/search`、`/vector`、`/knowledge-graph`、
  `/capability/market`、`/skill-market`、`/capability/evolve`、`/evolve`、
  `/evolution-history`。
- `VITE_MAOP_NAV_PROFILE=full` 同时恢复旧侧栏与这些路由的访问（守卫在 full 下
  不拦截），用于评估和回滚。
- 不删除组件、API、数据；不关闭后端 memory/evolution/market 端点；不把 Chat 从
  `/run` 移除。**这是 UI 冻结，不是 API 下线/数据删除。** 真正下线需另外拿使用
  证据、迁移说明和用户确认。

### 2. OS 沙箱：保持严格离线 opt-in，不向 unshare 注入网络/凭据

- 六个已配置 read-only adapter 的默认仍是 `readonly_workdir_shadow`；不得因为
  原生 CLI 能 `--version` 就切换。
- `os_sandbox_unshare` 继续保持：只读 root/workdir、tmpfs /tmp、无外网、空 HOME；
  只适用于离线安全 CLI 的显式 opt-in。
- 如果未来要验证/交付“联网真实 CLI 的 OS 隔离”，应另建**容器后端**，显式声明
  每 adapter 的网络和凭据挂载策略，并以真实 CLI 任务 dogfood 证明后再考虑默认。
  不通过给当前 unshare 加 `--net` / 继承宿主机 HOME 来实现。

## Consequences

- 默认 UI 不再渲染旧记忆/技能市场/自演化页面，深链有提示，不再“默默可达”。
- 保留 full 逃生舱与全部后端数据，回滚只改构建期变量。
- API 下线、数据清理、Chat 去留仍未决定；不能从 UI 冻结推断已完成。
- OS 沙箱的真实联网任务验收暂不宣称；`batch-os` 仍 blocked，等待原生 Linux +
  容器/凭据策略。当前先以可验证的 shadow 边界交付。

## References

- [ADR-031](031-governance-layer-positioning.md)
- [治理 v1 产品 profile](../governance-v1-product-profile.md)
- [OS 沙箱原生 CLI 启动探测](../audits/os-sandbox-2026-12-21.md)
