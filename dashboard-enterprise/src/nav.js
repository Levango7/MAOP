/**
 * Single source of truth for navigation + page header metadata.
 *
 * ── 2026-12-13 导航收窄（批次 3，产品收口）─────────────────────────
 * 背景：能力组一屏 19 项、运维 9 项、分析/反馈各占一整组——治理主路径被
 * 淹没（见 docs/audits/product-gap-2026-12-12.md 批次 3）。
 *
 * 只改导航层：路由全部保留（59 条 + 301 重定向零改动），页面一个不删，
 * 企业守卫不变。分组结构 = 主线组（始终可见）+ 可折叠组（collapsible:
 * true，默认收起；当前路由所在组自动展开；展开状态 localStorage 记忆）。
 *
 *   首页        Overview / Tasks
 *   执行        Run / Workflow / Dispatch
 *   治理        Delegations（治理控制面第一入口）/ Cost / Audit* / Quotas*
 *   能力        Agents / Models
 *   运维        Monitor / Logs
 *   系统        Settings
 *   ── 折叠 ── 能力扩展(18) / 记忆与检索(3) / 运维扩展(6) / 其他(2) /
 *              管理(企业 6) / 系统与文档(3)
 *
 * 旧结构（2026-09-01 五组任务流）与旧路由 301 重定向全部保留，深链不断。
 *
 * ── 2026-12-21 治理聚焦 profile ─────────────────────────────────
 * `filterNavByEdition(..., profile='governance')` 只保留治理主链所在分组；
 * 旧折叠组（能力扩展/记忆检索/运维扩展/其他/系统扩展）不再进入侧栏，路由与
 * 页面仍在，深链不断。`VITE_MAOP_NAV_PROFILE=full` 可在构建期恢复全量导航。
 */

export const GOVERNANCE_NAV_SECTIONS = new Set([
  'nav.group.home',
  'nav.group.run',
  'nav.group.governance',
  'nav.group.capability',
  'nav.group.operate',
  'nav.group.admin',
  'nav.group.system',
]);

/**
 * 2026-12-21 产品面冻结（可逆）：默认 governance 档位下，旧记忆检索页、
 * 技能市场、自演化页的深链也回到首页并提示，不再只靠隐藏侧栏。
 * 组件、路由定义与持久数据保留；后端 API 默认 410（见 ADR-032）。
 * `VITE_MAOP_NAV_PROFILE=full` 恢复全量导航与页面路由，同时设置
 * `MAOP_LEGACY_SURFACES_ENABLED=1` 才恢复 API。
 */
export const FROZEN_SURFACE_PATHS = [
  '/memory',
  '/search',
  '/vector',
  '/knowledge-graph',
  '/capability/market',
  '/skill-market',
  '/capability/evolve',
  '/evolve',
  '/evolution-history',
];

export function isFrozenSurfacePath(path, profile = 'governance') {
  if (profile === 'full') return false;
  const normalized = String(path || '').replace(/\/+$/, '') || '/';
  return FROZEN_SURFACE_PATHS.some(
    (prefix) => normalized === prefix || normalized.startsWith(`${prefix}/`),
  );
}

export const nav = [
  // ── 首页 ─────────────────────────────────────────────────────
  { section: 'nav.group.home' },
  { to: '/home', label: 'nav.overview', icon: 'overview', subtitle: 'nav.overview.subtitle' },
  { to: '/home/tasks', label: 'nav.tasks', icon: 'scroll', subtitle: 'nav.tasks.subtitle' },

  // ── 执行 ─────────────────────────────────────────────────────
  { section: 'nav.group.run' },
  { to: '/run', label: 'nav.run', icon: 'play', subtitle: 'nav.run.subtitle', matchPaths: ['/control', '/chat'] },
  { to: '/run/workflow', label: 'nav.workflow', icon: 'layers', subtitle: 'nav.workflow.subtitle', matchPaths: ['/workflow-editor'] },
  { to: '/run/agents', label: 'nav.dispatch', icon: 'route', subtitle: 'nav.dispatch.subtitle', matchPaths: ['/agents'] },

  // ── 治理（2026-12-13 新组：治理控制面的第一入口）──────────────
  { section: 'nav.group.governance' },
  { to: '/run/delegations', label: 'nav.delegations', icon: 'git-commit', subtitle: 'nav.delegations.subtitle' },
  { to: '/operate/cost', label: 'nav.cost', icon: 'dollar', subtitle: 'nav.cost.subtitle' },
  { to: '/audit', label: 'nav.audit', icon: 'history', subtitle: 'nav.audit.subtitle', enterprise: true },
  { to: '/quotas', label: 'nav.quotas', icon: 'gauge', subtitle: 'nav.quotas.subtitle', enterprise: true },

  // ── 能力（主线：目录与模型）──────────────────────────────────
  { section: 'nav.group.capability' },
  { to: '/capability/agents', label: 'nav.agents', icon: 'bot', subtitle: 'nav.agents.subtitle' },
  { to: '/capability/models', label: 'nav.models', icon: 'database', subtitle: 'nav.models.subtitle', matchPaths: ['/models'] },

  // ── 能力扩展（折叠）──────────────────────────────────────────
  { section: 'nav.group.capabilityMore', collapsible: true },
  { to: '/capability/skills', label: 'nav.skills', icon: 'beaker', subtitle: 'nav.skills.subtitle', matchPaths: ['/tools', '/skill-editor'] },
  { to: '/capability/market', label: 'nav.skillMarket', icon: 'archive', subtitle: 'nav.skillMarket.subtitle', matchPaths: ['/skill-market'] },
  { to: '/capability/evolve', label: 'nav.evolve', icon: 'sparkles', subtitle: 'nav.evolve.subtitle', matchPaths: ['/evolve', '/evolution-history'] },
  { to: '/capability/mcp', label: 'nav.mcp', icon: 'plug', subtitle: 'nav.mcp.subtitle' },
  { to: '/capability/plugins', label: 'nav.plugins', icon: 'box', subtitle: 'nav.plugins.subtitle' },
  { to: '/capability/subagents', label: 'nav.subagents', icon: 'cpu', subtitle: 'nav.subagents.subtitle' },
  { to: '/capability/routing', label: 'nav.routing', icon: 'filter', subtitle: 'nav.routing.subtitle' },
  { to: '/capability/scheduling', label: 'nav.scheduling', icon: 'clock', subtitle: 'nav.scheduling.subtitle' },
  { to: '/capability/protocols', label: 'nav.protocols', icon: 'radio', subtitle: 'nav.protocols.subtitle' },
  { to: '/capability/worktrees', label: 'nav.worktrees', icon: 'git-compare', subtitle: 'nav.worktrees.subtitle' },
  { to: '/capability/agent-proxy', label: 'nav.agentProxy', icon: 'arrow-left-right', subtitle: 'nav.agentProxy.subtitle' },
  { to: '/capability/agent-versions', label: 'nav.agentVersions', icon: 'git-branch', subtitle: 'nav.agentVersions.subtitle' },
  { to: '/capability/credential-vault', label: 'nav.credentialVault', icon: 'key', subtitle: 'nav.credentialVault.subtitle' },
  { to: '/capability/long-running-tasks', label: 'nav.longRunningTasks', icon: 'timer', subtitle: 'nav.longRunningTasks.subtitle' },
  { to: '/capability/examples', label: 'nav.examples', icon: 'file', subtitle: 'nav.examples.subtitle' },
  { to: '/capability/agent-registry', label: 'nav.agentRegistry', icon: 'grid', subtitle: 'nav.agentRegistry.subtitle' },
  { to: '/capability/agent-billing', label: 'nav.agentBilling', icon: 'chart', subtitle: 'nav.agentBilling.subtitle' },
  { to: '/capability/agent-gateway', label: 'nav.agentGateway', icon: 'share-nodes', subtitle: 'nav.agentGateway.subtitle' },
  // 注：/capability/agent-recommend 不进 nav（AgentRecommend.vue 已作为
  // AgentRegistry 的 recommend tab 嵌入，独立路由是冗余别名，保留只为深链不断）。

  // ── 记忆与检索（折叠）────────────────────────────────────────
  { section: 'nav.group.memory', collapsible: true },
  { to: '/memory', label: 'nav.memory', icon: 'brain', subtitle: 'nav.memory.subtitle' },
  { to: '/memory/search', label: 'nav.search', icon: 'search', subtitle: 'nav.search.subtitle', matchPaths: ['/vector'] },
  { to: '/memory/graph', label: 'nav.knowledgeGraph', icon: 'network', subtitle: 'nav.knowledgeGraph.subtitle', matchPaths: ['/knowledge-graph'] },

  // ── 运维（主线）──────────────────────────────────────────────
  { section: 'nav.group.operate' },
  { to: '/operate', label: 'nav.monitor', icon: 'heart-pulse', subtitle: 'nav.monitor.subtitle' },
  { to: '/operate/logs', label: 'nav.logs', icon: 'file-text', subtitle: 'nav.logs.subtitle' },

  // ── 运维扩展（折叠）──────────────────────────────────────────
  { section: 'nav.group.operateMore', collapsible: true },
  { to: '/operate/tracing', label: 'nav.observability', icon: 'zap', subtitle: 'nav.observability.subtitle', matchPaths: ['/observability'] },
  { to: '/operate/debate', label: 'nav.debate', icon: 'message-square', subtitle: 'nav.debate.subtitle' },
  { to: '/operate/blackboard', label: 'nav.blackboard', icon: 'clipboard', subtitle: 'nav.blackboard.subtitle' },
  { to: '/operate/alerts', label: 'nav.alertRules', icon: 'alert', subtitle: 'nav.alertRules.subtitle' },
  { to: '/operate/webhooks', label: 'nav.webhooks', icon: 'link', subtitle: 'nav.webhooks.subtitle' },
  { to: '/operate/integrations', label: 'nav.integrations', icon: 'share2', subtitle: 'nav.integrations.subtitle', capability: 'n8n' },

  // ── 其他（分析 / 反馈，折叠）─────────────────────────────────
  { section: 'nav.group.other', collapsible: true },
  { to: '/analysis', label: 'nav.analysis', icon: 'activity', subtitle: 'nav.analysis.subtitle' },
  { to: '/feedback', label: 'nav.feedback', icon: 'star', subtitle: 'nav.feedback.subtitle' },

  // ── 管理（企业；个人版整组隐藏，企业版默认折叠）───────────────
  { section: 'nav.group.admin', enterprise: true, collapsible: true },
  { to: '/users', label: 'nav.users', icon: 'user', subtitle: 'nav.users.subtitle', enterprise: true },
  { to: '/rbac', label: 'nav.rbac', icon: 'shield', subtitle: 'nav.rbac.subtitle', enterprise: true },
  { to: '/tenants', label: 'nav.tenants', icon: 'building', subtitle: 'nav.tenants.subtitle', enterprise: true },
  { to: '/apikeys', label: 'nav.apikeys', icon: 'lock', subtitle: 'nav.apikeys.subtitle', enterprise: true },
  { to: '/sso', label: 'nav.sso', icon: 'log-in', subtitle: 'nav.sso.subtitle', enterprise: true },
  { to: '/licenses', label: 'nav.licenses', icon: 'check-circle', subtitle: 'nav.licenses.subtitle', enterprise: true },

  // ── 系统（主线：设置；其余折叠）──────────────────────────────
  { section: 'nav.group.system' },
  { to: '/settings', label: 'nav.settings', icon: 'gear', subtitle: 'nav.settings.subtitle' },

  { section: 'nav.group.systemMore', collapsible: true },
  { to: '/notifications', label: 'nav.notifications', icon: 'inbox', subtitle: 'nav.notifications.subtitle', capability: 'notifications' },
  { to: '/notifications/config', label: 'nav.notificationConfig', icon: 'wrench', subtitle: 'nav.notificationConfig.subtitle', enterprise: true },
  { to: '/docs', label: 'nav.docs', icon: 'book-open', subtitle: 'nav.docs.subtitle' },
];

/**
 * nav 过滤:
 *   - enterprise:true —— 非企业版隐藏（含整组 section，个人版"管理"组整组消失）；
 *   - capability:'x' —— 只在探针明确判定不可用（false）时隐藏，未知（null）保持可见。
 *
 * @param {Array<object>} navList
 * @param {string} edition
 * @param {{[name: string]: (boolean|null|undefined)}} [capabilities={}] 探针结果
 * @param {'full'|'governance'} [profile='full'] 导航档位；governance 隐藏旧折叠组
 */
export function filterNavByEdition(navList, edition, capabilities = {}, profile = 'full') {
  const keep = (item) => !(item.enterprise && edition !== 'enterprise')
    && !(item.capability && capabilities[item.capability] === false);
  const filtered = [];
  let sectionAllowed = true;
  for (const item of navList) {
    if (item.section) {
      sectionAllowed = profile !== 'governance' || GOVERNANCE_NAV_SECTIONS.has(item.section);
      if (sectionAllowed) filtered.push(item);
    } else if (sectionAllowed && keep(item)) {
      filtered.push(item);
    }
  }
  const result = [];
  for (let i = 0; i < filtered.length; i++) {
    const item = filtered[i];
    if (item.section) {
      const hasVisibleChild = filtered.slice(i + 1).some((n) => !n.section);
      if (hasVisibleChild) result.push(item);
    } else {
      result.push(item);
    }
  }
  return result;
}

/**
 * 按 section 把（已过滤的）nav 列表切成导航组。
 *
 * 返回 `[{ section, collapsible, enterprise, items }]`；无子项的组被丢弃，
 * 与 filterNavByEdition 的"空组不渲染"语义一致。
 *
 * @param {Array<object>} items filterNavByEdition 的输出
 * @returns {Array<{section: string, collapsible: boolean, enterprise: boolean, items: Array<object>}>}
 */
export function groupNav(items) {
  const groups = [];
  let current = null;
  for (const item of items) {
    if (item.section) {
      current = {
        section: item.section,
        collapsible: !!item.collapsible,
        enterprise: !!item.enterprise,
        items: [],
      };
      groups.push(current);
    } else if (current) {
      current.items.push(item);
    }
  }
  return groups.filter((g) => g.items.length > 0);
}

/**
 * 单个 nav 项是否匹配当前路由（与 App.vue 的 isActive 同口径）。
 */
export function itemMatchesPath(item, path) {
  if (!path || !item || !item.to) return false;
  if (item.to === '/') return path === '/';
  if (path === item.to || path.startsWith(item.to + '/')) return true;
  if (Array.isArray(item.matchPaths)
    && item.matchPaths.some((p) => path === p || path.startsWith(p + '/'))) return true;
  return false;
}

/**
 * 折叠组是否包含当前路由 —— 用于「当前页所在组默认展开」。
 */
export function groupHasActive(group, path) {
  return group.items.some((item) => itemMatchesPath(item, path));
}

/**
 * Resolve page metadata from a route path.
 *
 * Exact match first, then prefix. `/` (legacy overview) maps to /home via
 * router redirect, so we match both here for safety.
 */
export function getPageMeta(path) {
  if (!path) return null;
  if (path === '/' || path === '/home') return nav.find((n) => n.to === '/home') || null;
  const exact = nav.find((n) => n.to === path);
  if (exact) return exact;
  return nav.find((n) => n.to && n.to !== '/home' && path.startsWith(n.to)) || null;
}
