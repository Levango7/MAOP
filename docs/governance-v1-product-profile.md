# 治理 v1 导航收敛 profile（2026-12-21）

## 做了什么

Web 侧栏现在默认使用 **governance** 导航档位（`dashboard-enterprise/src/nav.js`）：

- 只显示治理主线：首页、执行、治理、能力、运维、系统，以及企业版的「管理」组；
- 隐藏旧折叠组：能力扩展、记忆与检索、运维扩展、其他、系统与文档扩展；
- 治理组的第一个入口仍是 Delegations；所有旧路由、`matchPaths` 重定向和深链保持
  可用，页面没有删除，后端端点也没有关闭。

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

- 这是**导航收敛**，不是功能删除或 API 下线。旧页面仍可通过 URL 访问；后端
  memory/chat/evolution/market 等能力没有变更。这也意味着“冻结/下线”仍需单独
  产品决策与迁移计划，不能把本 profile 当成后端能力已移除。
- `filterNavByEdition` 未传 profile 时保持 `full`，避免直接调用该工具的既有
  测试/调用方行为变化；只有真实 `App.vue` 默认切到 `governance`。
- 测试：`src/__tests__/nav-narrowing.test.js` 新档位守卫（个人版/企业版分组、
  Delegations 首位、旧路由仍在 raw nav），`nav-coverage.test.js` 继续保证所有
  路由在导航单源中有可达记录；生产构建通过。

## 为什么是这一步

此前的治理矩阵和 dogfood 结论表明，真正承重的是 submit→approve/reject→execute/
cancel→query→audit 与成本/租户/权限；旧功能面过宽会淹没主路径且增加误导性承诺。
本步先把**用户看到的入口**收敛到治理主线，同时保留可逆的 `full` 开关和所有深链，
为后续真正的页面下线/API 废弃提供连续过渡。
