# 治理 v1 聚焦 profile 与旧 UI 冻结（2026-12-21）

## 做了什么

Web 侧栏现在默认使用 **governance** 导航档位（`dashboard-enterprise/src/nav.js`）：

- 只显示治理主线：首页、执行、治理、能力、运维、系统，以及企业版的「管理」组；
- 隐藏旧折叠组：能力扩展、记忆与检索、运维扩展、其他、系统与文档扩展；
- 治理组的第一个入口仍是 Delegations；
- 在默认档位下，旧记忆检索页（`/memory` 及子路径、`/search`、`/vector`、
  `/knowledge-graph`）、技能市场（`/capability/market`、`/skill-market`）和自演化页
  （`/capability/evolve`、`/evolve`、`/evolution-history`）的**深链也被路由守卫
  冻结**：回到首页并显示一次性提示。`VITE_MAOP_NAV_PROFILE=full` 同时恢复旧侧栏
  与这些页面的访问。页面组件、后端 API 与数据均保留，详见
  [ADR-032](./adr/032-governance-surface-freeze-and-os-sandbox-boundary.md)。

实现：`filterNavByEdition(navList, edition, capabilities, profile='governance')`；
`App.vue` 读取构建期变量 `VITE_MAOP_NAV_PROFILE`，未设置时默认 `governance`。
设为 `full` 可恢复 2026-12-13 的完整侧栏：

```bash
cd dashboard-enterprise
VITE_MAOP_NAV_PROFILE=full npm run build
```

（Vite 只暴露 `VITE_` 前缀的构建期变量；`npm run build` 输出目录不变，由
`vite.config.js` 决定。）

## 边界

- 默认档位是**可逆的 UI 冻结**，不是 API 下线或数据删除：只要设置 full，旧页面
  路由与侧栏即恢复；后端 memory/chat/evolution/market 等端点没有关闭，Chat 仍
  嵌入执行页 `/run`。没有使用量证据前不删除组件/数据；真正 API 下线仍需单独的
  使用证据、迁移说明与确认。
- `filterNavByEdition` 未传 profile 时保持 `full`，避免直接调用该工具的既有
  测试/调用方行为变化；只有真实 `App.vue` 默认切到 `governance`。
- 测试：`src/__tests__/nav-narrowing.test.js` 新档位守卫与冻结路径判定
  （个人版/企业版分组、Delegations 首位、旧路由仍在 raw nav），
  `src/__tests__/router.test.js` 验证 governance 深链回首页、full 恢复，
  `src/__tests__/Overview.test.js` 验证冻结提示；`nav-coverage.test.js` 继续保证
  所有路由在导航单源中有可达记录；生产构建通过。

## 为什么是这一步

此前的治理矩阵和 dogfood 结论表明，真正承重的是 submit→approve/reject→execute/
cancel→query→audit 与成本/租户/权限；旧功能面过宽会淹没主路径且增加误导性承诺。
本步先把**用户看到的入口**收敛到治理主线，同时保留可逆的 `full` 开关和所有深链，
为后续真正的页面下线/API 废弃提供连续过渡。
