import { createRouter, createWebHistory } from 'vue-router';
import { useEditionStore } from '../stores/edition.js';
import { fetchWithTimeout } from '../stores/api.js';
import { isFrozenSurfacePath } from '../nav.js';

// 能力名 → edition store 里的探针状态字段 / 补探 action。
// 未登记的能力名按"未知"放行：宁可多一次 404 体验，也不凭猜测改用户能走的路。
const CAPABILITY_PROBES = {
  notifications: { state: 'notificationsAvailable', check: 'checkNotificationsAvailability' },
  n8n: { state: 'n8nAvailable', check: 'checkN8nAvailability' },
};

const routes = [
  // ═══ 2026-09-01 信息架构重设计：5 组任务流导航（一号用户驱动）═══
  // 每个顶层路径挂载现有 View（零 View 改动），旧路径全部 301 重定向。
  // 设计原则：用户任务流（看状态/做事/记忆/能力/运维）而非后端模块罗列。

  // ── 首页 ──
  { path: '/home', name: 'overview', component: () => import('../views/Overview.vue') },
  { path: '/home/tasks', name: 'tasks', component: () => import('../views/Tasks.vue') },

  // ── 执行 ──
  { path: '/run', name: 'run', component: () => import('../views/Run.vue') },
  { path: '/run/agents', name: 'dispatch', component: () => import('../views/ControlPanel.vue') },
  // IA 优化: WorkflowEditor 纳入执行组（原 /workflow-editor 重定向至此）
  { path: '/run/workflow', name: 'workflow', component: () => import('../views/WorkflowEditor.vue') },
  // 委托链视图：治理控制平面的只读追溯（委托列表 + 授权链回溯 + 生命周期事件）
  { path: '/run/delegations', name: 'delegations', component: () => import('../views/Delegations.vue') },

  // ── 记忆 ──
  { path: '/memory', name: 'memory', component: () => import('../views/ThreeLayerMemory.vue') },
  { path: '/memory/search', name: 'search', component: () => import('../views/Search.vue') },
  { path: '/memory/graph', name: 'knowledge-graph', component: () => import('../views/KnowledgeGraph.vue') },

  // ── 能力 ──
  { path: '/capability/agents', name: 'agents', component: () => import('../views/Agents.vue') },
  { path: '/capability/skills', name: 'skills', component: () => import('../views/Tools.vue') },
  { path: '/capability/market', name: 'skill-market', component: () => import('../views/SkillMarket.vue') },
  { path: '/capability/models', name: 'models', component: () => import('../views/Models.vue') },
  // IA 优化: Evolve 纳入能力组（原 /evolve 重定向至此）
  { path: '/capability/evolve', name: 'evolve', component: () => import('../views/Evolve.vue') },
  // ── 能力扩展：工具/插件/代理编排 ──
  { path: '/capability/mcp', name: 'mcp', component: () => import('../views/McpManager.vue') },
  { path: '/capability/plugins', name: 'plugins', component: () => import('../views/Plugins.vue') },
  { path: '/capability/subagents', name: 'subagents', component: () => import('../views/Subagents.vue') },
  { path: '/capability/routing', name: 'routing-rules', component: () => import('../views/RoutingRules.vue') },
  { path: '/capability/scheduling', name: 'scheduling', component: () => import('../views/Scheduling.vue') },
  { path: '/capability/protocols', name: 'protocols', component: () => import('../views/Protocols.vue') },
  { path: '/capability/worktrees', name: 'worktrees', component: () => import('../views/Worktrees.vue') },
  { path: '/capability/agent-proxy', name: 'agent-proxy', component: () => import('../views/AgentProxy.vue') },
  { path: '/capability/agent-registry', name: 'agent-registry', component: () => import('../views/AgentRegistry.vue') },
  { path: '/capability/agent-versions', name: 'agent-versions', component: () => import('../views/AgentVersions.vue') },
  { path: '/capability/examples', name: 'examples', component: () => import('../views/Examples.vue') },
  { path: '/capability/credential-vault', name: 'credential-vault', component: () => import('../views/CredentialVault.vue') },
  { path: '/capability/long-running-tasks', name: 'long-running-tasks', component: () => import('../views/LongRunningTasks.vue') },
  { path: '/capability/agent-billing', name: 'agent-billing', component: () => import('../views/AgentBilling.vue') },
  { path: '/capability/agent-gateway', name: 'agent-gateway', component: () => import('../views/AgentGateway.vue') },
  { path: '/capability/agent-recommend', name: 'agent-recommend', component: () => import('../views/AgentRecommend.vue') },

  // ── 运维 ──
  { path: '/operate', name: 'monitor', component: () => import('../views/Monitor.vue') },
  { path: '/operate/logs', name: 'logs', component: () => import('../views/Logs.vue') },
  { path: '/operate/tracing', name: 'observability', component: () => import('../views/Observability.vue') },
  { path: '/operate/cost', name: 'cost', component: () => import('../views/Cost.vue') },
  // ── 运维扩展：协作/告警/集成 ──
  { path: '/operate/debate', name: 'debate', component: () => import('../views/Debate.vue') },
  { path: '/operate/blackboard', name: 'blackboard', component: () => import('../views/Blackboard.vue') },
  { path: '/operate/alerts', name: 'alert-rules', component: () => import('../views/AlertRules.vue') },
  { path: '/operate/webhooks', name: 'webhooks', component: () => import('../views/Webhooks.vue') },
  { path: '/operate/integrations', name: 'integrations', component: () => import('../views/Integrations.vue'), meta: { requiresCapability: 'n8n' } },

  // ── 分析（IA 新增组：数据分析仪表盘）──
  { path: '/analysis', name: 'analysis', component: () => import('../views/Analysis.vue') },

  // ── 反馈（IA 新增组：用户反馈评价）──
  { path: '/feedback', name: 'feedback', component: () => import('../views/Feedback.vue') },

  // ── 管理（企业版专属，守卫保持不变）──
  { path: '/audit', name: 'audit', component: () => import('../views/Audit.vue'), meta: { requiresEnterprise: true } },
  { path: '/rbac', name: 'rbac', component: () => import('../views/RBAC.vue'), meta: { requiresEnterprise: true } },
  { path: '/tenants', name: 'tenants', component: () => import('../views/Tenants.vue'), meta: { requiresEnterprise: true } },
  { path: '/licenses', name: 'licenses', component: () => import('../views/Licenses.vue'), meta: { requiresEnterprise: true } },
  { path: '/sso', name: 'sso', component: () => import('../views/SsoProviders.vue'), meta: { requiresEnterprise: true } },
  { path: '/quotas', name: 'quotas', component: () => import('../views/Quotas.vue'), meta: { requiresEnterprise: true } },
  { path: '/apikeys', name: 'apikeys', component: () => import('../views/ApiKeys.vue'), meta: { requiresEnterprise: true } },
  { path: '/users', name: 'users', component: () => import('../views/Users.vue'), meta: { requiresEnterprise: true } },

  // ── 设置 ──
  // 通知中心的后端（notifications router + schemas）在商业 overlay 里，没有企业包
  // 时整块端点不存在。收件箱的读端点对任何已登录用户开放，所以按"能力探针"挡
  // （只有实测 404 才挡）；配置页的端点全部 require_admin，继续按企业版守卫。
  { path: '/settings', name: 'settings', component: () => import('../views/Settings.vue') },
  { path: '/notifications', name: 'notifications', component: () => import('../views/Notifications.vue'), meta: { requiresCapability: 'notifications' } },
  { path: '/notifications/config', name: 'notification-config', component: () => import('../views/NotificationConfig.vue'), meta: { requiresEnterprise: true } },
  { path: '/docs', name: 'docs', component: () => import('../views/Docs.vue') },

  // ═══ 旧路径 301 重定向（书签/深链/外部链接兼容，零断链）═══
  // 公开分享页：不需要登录（App.vue 对 /share/* 不弹登录窗）。
  // token 本身就是凭证，页面上只有只读摘要。
  { path: '/share/:token', name: 'share', component: () => import('../views/ShareView.vue') },

  { path: '/', redirect: '/home' },
  { path: '/control', redirect: { path: '/run', query: { tab: 'structured' } } },
  { path: '/chat', redirect: { path: '/run', query: { tab: 'chat' } } },
  { path: '/agents', redirect: '/capability/agents' },
  { path: '/tasks', redirect: '/home/tasks' },
  { path: '/search', redirect: '/memory/search' },
  // P2-175: VectorSearch.vue 是遗留独立页面（未注册路由），已被 Search.vue（/memory/search）替代。
  // 保留组件文件供测试覆盖，旧 /vector 路径重定向到统一搜索入口。
  { path: '/vector', redirect: '/memory/search' },
  { path: '/knowledge-graph', redirect: '/memory/graph' },
  { path: '/tools', redirect: '/capability/skills' },
  { path: '/models', redirect: '/capability/models' },
  { path: '/monitor', redirect: '/operate' },
  { path: '/logs', redirect: '/operate/logs' },
  { path: '/observability', redirect: '/operate/tracing' },
  { path: '/cost', redirect: '/operate/cost' },
  { path: '/skill-market', redirect: '/capability/market' },
  { path: '/skill-editor', redirect: '/capability/skills' },
  // IA 优化: workflow-editor 纳入执行组 → /run/workflow（旧路径重定向）
  { path: '/workflow-editor', redirect: '/run/workflow' },
  // IA 优化: evolve 纯入能力组 → /capability/evolve（旧路径重定向）
  { path: '/evolve', redirect: '/capability/evolve' },
  // P2-175: EvolutionHistory.vue 是 Evolve.vue 的嵌入组件（<EvolutionHistory embedded />），
  // 非独立路由页面，故不注册独立路由。旧路径重定向到 Evolve 的 history tab。
  { path: '/evolution-history', redirect: { path: '/capability/evolve', query: { tab: 'history' } } },

  // P1-3 fix: catch-all 404 路由改为显示 404 提示页，3 秒后自动返回首页。
  // 原静默重定向（redirect: { name: 'overview' }）无反馈，用户不知道页面不存在。
  // 现在显示明确提示 + 倒计时，体验更友好且保留 SPA 深链容错。
  { path: '/:pathMatch(.*)*', name: 'not-found', component: () => import('../views/NotFound.vue') },
];

const router = createRouter({
  history: createWebHistory(),
  routes,
});

export default router;

// P1-4: 高频路由预加载策略。
// 当用户进入任意页面时，在浏览器空闲时段（requestIdleCallback）预取
// 高频访问路由的 chunk，缩短后续跳转的首屏耗时。
// 仅在支持 requestIdleCallback 的浏览器启用，避免在不支持的环境抛错。
// 一号用户实测修复（2026-08-31）：原集合含 'chat'，但 /chat 是无 name 的
// redirect 路由（重定向到 /run）——router.resolve({name:'chat'}) 每次页面
// 加载都抛 Uncaught Error（vendor-vue resolve 报错）。改为预取真实存在的
// overview + run（迭代 A 合并后 Chat 被吸收进 Run）。
const PREFETCH_ROUTES = new Set(['overview', 'run']);
const prefetched = new Set();
function prefetchHighFrequencyRoutes() {
  if (typeof window === 'undefined') return;
  const schedule =
    window.requestIdleCallback ||
    ((cb) => setTimeout(cb, 1200));
  schedule(() => {
    for (const name of PREFETCH_ROUTES) {
      if (prefetched.has(name)) continue;
      const route = router.resolve({ name });
      if (!route || !route.matched.length) continue;
      // 触发懒加载组件的 import()，将 chunk 加入浏览器缓存
      const components = route.matched.map((m) => m.components?.default);
      // P2-8 fix: 仅当所有组件 chunk 都成功加载时才标记为已预加载，
      // 避免部分 import 失败后仍 add(name) 导致后续不再重试预加载。
      Promise.all(
        components
          .filter((c) => typeof c === 'function')
          .map((c) => Promise.resolve(c()).catch(() => undefined)),
      ).then((results) => { if (results.every((r) => r !== undefined)) prefetched.add(name); });
    }
  });
}

// P1-4 fix: vue-router 4.x 移除了 onReady（3.x API），改用 isReady().then()
router.isReady().then(() => {
  prefetchHighFrequencyRoutes();
});

// P2-21 / P1-H1: Enterprise edition route guard.
// Reads the live edition store (the single source of truth). Falls back to
// a persisted localStorage snapshot for the cold-load case where navigation
// runs before the async fetch completes.
//
// P1-H1 安全修复: 冷加载默认改为 'personal'（安全失败模式）。后端未就绪时
// 绝不对企业版路由放行，个人版用户无法绕过企业版路由守卫。后端
// /api/info/config 就绪后由 hydrateEditionFromConfig() 异步 hydrate store，
// 后续 SPA 导航使用真实 edition。
const VALID_EDITIONS = new Set(['enterprise', 'personal']);

let editionConfigHydrated = false;
// 异步从后端 /api/info/config 获取 edition 并 hydrate store。fire-and-forget：
// 不阻塞当前导航，完成后影响后续 SPA 导航。冷加载守卫不等后端，直接用
// store/localStorage/personal-default 同步决策。
function hydrateEditionFromConfig() {
  if (editionConfigHydrated) return;
  editionConfigHydrated = true;
  // M5 fix: 使用 fetchWithTimeout 添加超时保护，防止后端无响应时 hydrate 永久挂起
  // P2-10: 刻意不使用 withAuth —— /api/info/config 是公开端点，无需认证即可访问。
  // 在冷加载场景下用户可能尚未登录，使用 withAuth 反而会因缺少 cookie 导致请求失败。
  fetchWithTimeout('/api/info/config')
    .then((res) => (res.ok ? res.json() : null))
    .then((data) => {
      if (!data || !VALID_EDITIONS.has(data.edition)) return;
      try {
        const st = useEditionStore();
        if (st) {
          // R7 fix: 通过 store action hydrate，避免直接修改 Pinia state。
          // hydrateEdition 内部会同步持久化 localStorage 快照。
          st.hydrateEdition(data);
        }
      } catch { /* ignore */ }
    })
    .catch(() => {});
}

router.beforeEach((to) => {
  // 产品面冻结：默认 governance 档位下旧记忆/市场/演化深链不再渲染，回到首页
  // 并给出一次性提示；full 档位恢复路由，API 还需 MAOP_LEGACY_SURFACES_ENABLED=1。
  if (isFrozenSurfacePath(to.path, import.meta.env.VITE_MAOP_NAV_PROFILE || 'governance')) {
    return { path: '/home', query: { notice: 'legacy_surface_frozen' } };
  }

  // ── 登录认证守卫 ──
  // 本项目无独立登录页（/login 路由），登录通过 App.vue 中的 auth overlay
  // （模态对话框）实现。因此不在此处做路由级 requiresAuth 重定向——
  // 未登录时由 App.vue 的 auth overlay 拦截并展示登录表单，
  // 登录成功后 overlay 关闭，用户继续访问目标路由。
  // 如未来新增独立登录页，可在此添加：
  //   if (to.meta.requiresAuth !== false) {
  //     const loggedIn = !!localStorage.getItem('maop_user');
  //     if (!loggedIn) return { name: 'login' };
  //   }

  // 能力门：探针判定"端点整块不存在"才挡，未知放行并顺手补一次探针——结果
  // 在 store 里缓存，不会每次导航都发请求。不能套用下面的 edition 判断：
  // edition 端点是 admin-only，企业版的普通用户只会拿到 personal，可他读收件箱
  // 的权限本来就有；n8n 集成同理是 overlay 注册与否的问题，不是 edition 字符串。
  if (to.meta.requiresCapability) {
    const probe = CAPABILITY_PROBES[to.meta.requiresCapability];
    let available = null;
    if (probe) {
      try {
        const st = useEditionStore();
        available = st[probe.state];
        if (available === null) st[probe.check]();
      } catch { /* ignore */ }
    }
    if (available === false) return { path: '/home', query: { notice: 'enterprise_required' } };
  }

  if (!to.meta.requiresEnterprise) return true;
  // 安全默认: 'personal' —— 冷加载/后端未就绪时不放行企业版路由
  let editionVal = 'personal';
  try {
    const st = useEditionStore();
    if (st && st.edition && VALID_EDITIONS.has(st.edition)) editionVal = st.edition;
    else {
      const snap = JSON.parse(localStorage.getItem('maop_edition') || '{}');
      editionVal = VALID_EDITIONS.has(snap.edition) ? snap.edition : 'personal';
    }
  } catch { /* ignore */ }
  // 触发后端 config hydrate（不阻塞本次导航），供后续 SPA 导航使用真实 edition
  hydrateEditionFromConfig();
  // P2-7 fix: 直接重定向到 /home，避免 / → /home 的二次重定向。
  if (editionVal !== 'enterprise') return { path: '/home', query: { notice: 'enterprise_required' } };
  return true;
});

// P1-4: 路由解析完成后再次触发预加载（覆盖 onReady 未触发的场景）
router.afterEach(() => {
  prefetchHighFrequencyRoutes();
});
