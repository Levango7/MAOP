# 治理 v1 聚焦 profile 与旧表面可逆下线（2026-12-21）

## 做了什么

Web 侧栏默认使用 **governance** 导航档位（`dashboard-enterprise/src/nav.js`）：

- 只显示治理主线：首页、执行、治理、能力、运维、系统，以及企业版的「管理」组；
- 隐藏旧折叠组：能力扩展、记忆与检索、运维扩展、其他、系统与文档扩展；
- 治理组的第一个入口仍是 Delegations；
- 默认档位下，旧记忆检索页（`/memory` 及子路径、`/search`、`/vector`、
  `/knowledge-graph`）、技能市场（`/capability/market`、`/skill-market`）和自演化页
  （`/capability/evolve`、`/evolve`、`/evolution-history`）的**深链**由路由守卫
  回到首页并显示一次性冻结提示；
- **旧 API 也默认下线为 HTTP 410**：`maop/dashboard/_legacy_surfaces.py` 的 app
  级依赖拦截 memory/neural、evolution/evolve、vector/graph、knowledge、
  chat memory、MCP marketplace tools 和 agent 作用域的 memory/evolve/upgrade；
  `/api/v1` 别名与所有 HTTP 方法同样覆盖。详见
  [ADR-032](./adr/032-governance-surface-freeze-and-os-sandbox-boundary.md)。

实现：`filterNavByEdition(navList, edition, capabilities, profile='governance')`；
`App.vue` 读取构建期变量 `VITE_MAOP_NAV_PROFILE`，未设置时默认 `governance`。

## 回滚（两段式）

需要**同时**设置后端运行期开关和前端构建期开关：

```bash
# 后端
MAOP_LEGACY_SURFACES_ENABLED=1 maop start

# 前端重新构建
cd dashboard-enterprise
VITE_MAOP_NAV_PROFILE=full npm run build
```

只设置前者：API 可访问，默认 UI 仍隐藏/拦截；只设置后者：旧页面路由恢复，但 API
仍默认 410。`MAOP_LEGACY_SURFACES_ENABLED` 在请求时读取（不是 import 时固化），
测试通过 `tests/conftest.py` 的 `setdefault` 保留已有 legacy router 测试，另由
`tests/test_legacy_surface_retirement.py` 删除变量来验证生产默认 410。

## 边界

- 这是**可逆下线**，不是删除：路由、组件、后端端点实现和数据库都保留；未删除任何
  数据。回滚需上述两个变量，且回滚后不会返回生产默认的 410。
- 保留 `/api/chat` 本体（嵌入 `/run`）与 `/api/mcp/servers` 等相邻能力；没有被门禁
  拦截的 Agent CRUD、delegation/audit 主链不受影响。
- `filterNavByEdition` 未传 profile 时保持 `full`，只有真实 `App.vue` 默认切到
  `governance`。
- 测试：`nav-narrowing.test.js`（档位与冻结路径）、`router.test.js`（深链回首页、
  full 恢复）、`Overview.test.js`（冻结提示）、`test_legacy_surface_retirement.py`
  （路径分类、410、v1 别名与 `MAOP_LEGACY_SURFACES_ENABLED=1` 回滚）以及原有
  legacy router 套件回归。

## 为什么是这一步

治理 main chain 真正承重的是 submit→approve/reject→execute/cancel→query→audit
与成本/租户/权限；旧记忆、自演化与技能市场不是治理依赖，且默认 UI 曾仍有多条
可达入口造成产品承诺混杂。可逆下线把默认入口和 API 收回治理主线，同时保留实现
与数据以便观察后决定是否永久清理。
