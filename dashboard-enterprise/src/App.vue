<template>
  <!-- 三段式布局 (T-UI 2026-09-30): 顶栏通栏 fixed (z-index:10) 品牌大标题常驻;
       侧栏 fixed 从顶栏下方开始 (top: var(--topbar-h)), 只占顶栏与页脚之间的内容带;
       内容区用 padding 腾位 (push 语义)。移动端 <900px 侧栏变 drawer 抽屉。 -->
  <div class="app-layout" :class="{ 'rail': ui.rail && !isMobile, 'sidebar-open': sidebarOpen && isMobile }">
    <!-- 顶栏: 全宽 fixed, 不被侧栏覆盖 -->
    <TopBar />

    <!-- Mobile drawer backdrop -->
    <div v-if="sidebarOpen && isMobile" class="sidebar-backdrop" @click="closeSidebar"></div>

    <nav class="sidebar" :aria-label="t('a11y.mainNavigation')" @click="onSidebarClick">
      <div class="sidebar-head">
        <button
          class="sidebar-toggle"
          :title="ui.rail ? t('action.expandSidebar') : t('action.collapseSidebar')"
          :aria-label="ui.rail ? t('action.expandSidebar') : t('action.collapseSidebar')"
          :aria-expanded="isMobile ? sidebarOpen : !ui.rail"
          @click="toggleRail"
        >
          <AppIcon :name="ui.rail ? 'panelright' : 'panelleft'" :size="16" />
        </button>
      </div>
      <div class="nav-scroll">
        <div v-for="group in navGroups" :key="group.section" class="nav-group">
          <button
            v-if="group.collapsible"
            type="button"
            class="nav-section nav-section-toggle"
            :data-nav-group="group.section"
            :aria-expanded="isGroupOpen(group)"
            :title="isGroupOpen(group) ? t('nav.less') : t('nav.more')"
            @click.stop="toggleGroup(group)"
          >
            <span class="nav-section-label">{{ t(group.section) }}</span>
            <AppIcon class="nav-chev" :class="{ open: isGroupOpen(group) }" name="chevron-right" :size="12" />
          </button>
          <div v-else class="nav-section">{{ t(group.section) }}</div>
          <div v-show="isGroupOpen(group)">
            <router-link
              v-for="item in group.items"
              :key="item.to"
              :to="item.to"
              class="nav-link"
              :title="t(item.label)"
              :class="{ 'router-link-active': isActive(item) }"
              :aria-current="isActive(item) ? 'page' : undefined"
            >
              <AppIcon class="nav-icon" :name="item.icon" :size="18" />
              <span class="nav-label">{{ t(item.label) }}</span>
            </router-link>
          </div>
        </div>
      </div>
    </nav>

    <main class="content">

      <button
        v-if="isMobile"
        class="hamburger-btn"
        :aria-expanded="sidebarOpen"
        :aria-label="t('a11y.toggleNavigation')"
        @click="toggleSidebar"
      >
        <span></span><span></span><span></span>
      </button>
      <div class="content-shell">
        <div v-if="renderError" class="fatal-error" role="alert">
          <AppIcon name="alert-triangle" :size="28" />
          <h2>{{ t('error.somethingWrong') }}</h2>
          <p>{{ renderError }}</p>
          <button class="btn-primary" @click="renderError = null; $router.go(0)">{{ t('error.reload') }}</button>
        </div>
        <router-view v-else v-slot="{ Component }">
          <component :is="Component" class="view-enter" />
        </router-view>
      </div>
      <AppFooter :version="version" />
    </main>

    <div v-if="authExpired" class="auth-overlay" role="dialog" aria-modal="true" :aria-label="t('a11y.loginDialog')" @keydown.esc="authExpired = false">
      <div class="auth-card">
        <div class="auth-card__icon" aria-hidden="true"><AppIcon name="bot" :size="26" /></div>
        <h3>{{ loginTitle }}</h3>
        <p v-if="loginError" class="login-error" role="alert">{{ loginError }}</p>
        <form @submit.prevent="doLogin">
          <div>
            <label for="login-username">{{ t('auth.username') }}</label>
            <input id="login-username" v-model="loginUsername" type="text" :placeholder="t('auth.username')" autocomplete="username" :disabled="loginLoading" />
          </div>
          <div>
            <label for="login-password">{{ t('auth.password') }}</label>
            <input id="login-password" v-model="loginPassword" type="password" :placeholder="t('auth.password')" autocomplete="current-password" :disabled="loginLoading" />
          </div>
          <button type="submit" :disabled="loginLoading || !loginUsername || !loginPassword">
            {{ loginLoading ? t('auth.signingIn') : t('auth.signIn') }}
          </button>
        </form>
      </div>
    </div>

    <Toast />
    <ConfirmDialog />
    <CoachMarks />
    <CommandPalette />
    <!-- MAOP 独有特效组件: 顶部加载条 -->
    <MaopLoadingBar />
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted, onErrorCaptured, watchEffect } from 'vue';
import { useEditionStore } from './stores/edition.js';
import { useApiStore, clearAuthKeys } from './stores/api.js';
import { useRealtimeStore } from './stores/realtime.js';
import { useUiStore } from './stores/ui.js';
import AppIcon from './components/AppIcon.vue';
import TopBar from './components/TopBar.vue';
import Toast from './components/Toast.vue';
import ConfirmDialog from './components/ConfirmDialog.vue';
import AppFooter from './components/AppFooter.vue';
import CoachMarks from './components/CoachMarks.vue';
import CommandPalette from './components/CommandPalette.vue';
// MAOP 独有特效组件: 顶部加载条
import MaopLoadingBar from './components/MaopLoadingBar.vue';
import { useRouteLoadingBar } from './composables/useMaopEffects.js';
import { useI18n } from './i18n/index.js';
import { nav, filterNavByEdition, groupNav, groupHasActive } from './nav.js';

// 个人版隐藏企业版菜单项 (RFC-001 修正): 所见即所得, 不再"点了被弹走"
// 通知收件箱这类"装了企业包才有端点"的入口走能力探针，探针没回之前保持可见。
const visibleNav = computed(() =>
  filterNavByEdition(nav, edition.edition, {
    notifications: edition.notificationsAvailable,
    n8n: edition.n8nAvailable,
  }, import.meta.env.VITE_MAOP_NAV_PROFILE || 'governance'));

// ── Nav group collapse（2026-12-13 批次 3 导航收窄）──────────────────
// 主线组始终可见；collapsible 组默认收起，当前路由所在组自动展开，
// 用户显式展开/收起后按 localStorage 记忆（rail 窄栏模式全部展开，
// 标题本就隐藏，折叠无意义）。
const NAV_EXPANDED_KEY = 'maop_nav_expanded';
function readExpandedMap() {
  try {
    const raw = localStorage.getItem(NAV_EXPANDED_KEY);
    const parsed = raw ? JSON.parse(raw) : {};
    return parsed && typeof parsed === 'object' ? parsed : {};
  } catch { return {}; }
}
const expandedGroups = ref(readExpandedMap());
const navGroups = computed(() => groupNav(visibleNav.value));
function isGroupOpen(group) {
  if (!group.collapsible || ui.rail) return true;
  const override = expandedGroups.value[group.section];
  if (typeof override === 'boolean') return override;
  return groupHasActive(group, route.path);
}
function toggleGroup(group) {
  expandedGroups.value = {
    ...expandedGroups.value,
    [group.section]: !isGroupOpen(group),
  };
  try {
    localStorage.setItem(NAV_EXPANDED_KEY, JSON.stringify(expandedGroups.value));
  } catch { /* 存储被拒/满：仅保留内存态，不阻断导航 */ }
}

const edition = useEditionStore();
const api = useApiStore();
const realtime = useRealtimeStore();
const ui = useUiStore();
const { t } = useI18n();

// ── Global error boundary ──────────────────────────────────────────
// Catch any render-time or lifecycle error in a view so a single
// component failure no longer blanks the entire app (white screen).
const renderError = ref(null);
onErrorCaptured((err, instance, info) => {
  console.error('[view-error]', info, err);
  renderError.value = (err && err.message) ? err.message : String(err);
  // Return false so the error is not propagated further up the tree.
  return false; // suppress render error propagation — error card is shown
});

const version = ref(typeof __APP_VERSION__ !== 'undefined' ? __APP_VERSION__ : 'unknown');
const authExpired = ref(false);
// 一号用户实测修复（2026-08-31）：body[data-auth-open] 让 CoachMarks 知道
// 登录弹窗在前，暂停引导遮罩（否则 .cm-scrim 同 z-index 后挂载压住登录
// 表单，submit 发不出去 → 登录无限循环）。
watchEffect(() => {
  if (typeof document !== 'undefined') {
    document.body.dataset.authOpen = authExpired.value ? '1' : '0';
    document.title = `MAOP · ${edition.isEnterprise ? 'Enterprise' : 'Personal'}`;
  }
});
const loginUsername = ref('');
const loginPassword = ref('');
const loginError = ref('');
const loginLoading = ref(false);
const loginTitle = ref(t('auth.signIn'));
const authEnabled = ref(false);

// ── User profile (from localStorage after auth) ──────────────────────
function getStoredUser() { try { return localStorage.getItem('maop_user') || ''; } catch { return ''; } }
function getStoredRoles() {
  try { const r = localStorage.getItem('maop_roles'); return r ? JSON.parse(r) : []; } catch { return []; }
}
const userName = ref(getStoredUser());
const userRoles = ref(getStoredRoles());

// Admin detection: roles in localStorage OR auth-disabled runs (superuser).
const isAdmin = ref(false);
function computeAdmin() {
  try {
    const rolesStr = localStorage.getItem('maop_roles');
    if (rolesStr) {
      const roles = JSON.parse(rolesStr);
      if (Array.isArray(roles) && roles.some((r) => r === 'admin' || r === 'superadmin')) { isAdmin.value = true; return; }
    }
  } catch { /* ignore */ }
  if (authEnabled.value === false) { isAdmin.value = true; return; }
  isAdmin.value = localStorage.getItem('maop_user') === 'admin';
}

// ── Theme / density / rail now live in the shared ui store (stores/ui.js) ─
function toggleRail() { ui.toggleRail(); }

// ── Mobile drawer ─────────────────────────────────────────────────────────
const sidebarOpen = ref(false);
const isMobile = ref(false);
const MOBILE_BREAKPOINT = 900;
function checkMobile() {
  if (typeof window === 'undefined') return;
  isMobile.value = window.innerWidth < MOBILE_BREAKPOINT;
  if (!isMobile.value) sidebarOpen.value = false;
}
function toggleSidebar() { sidebarOpen.value = !sidebarOpen.value; }
function closeSidebar() { sidebarOpen.value = false; }
function onSidebarClick(e) {
  if (isMobile.value && sidebarOpen.value && e.target.closest('.nav-link')) closeSidebar();
}

// Nav active state: matchPaths (e.g. /evolution-history highlights /evolve)
import { useRoute, useRouter } from 'vue-router';
const route = useRoute();
function isActive(item) {
  if (!item.to) return false;
  if (item.to === '/') return route.path === '/';
  if (route.path === item.to || route.path.startsWith(item.to + '/')) return true;
  if (Array.isArray(item.matchPaths) && item.matchPaths.some((p) => route.path === p || route.path.startsWith(p + '/'))) return true;
  return false;
}

// ── Route lazy-chunk loading feedback ────────────────────────────────────
// 2026-11-08 实测缺陷：router 有 55 处动态 import()（路由级分包），首次进入
// 某路由时 chunk 还没到位，`<router-view>` 整块空白 4–10 秒——用户看到的是
// "页面坏了"，而不是"在加载"。
//
// 修法不是新造轮子：MaopLoadingBar.vue（顶部 2px 流动条）、全局事件
// maop-loading-start/stop、useLoadingBar() **三样此前都已存在，且组件已渲染在
// 下方模板里**，缺的只是"谁在导航时触发它"——全仓零调用点，属零件齐全的死
// 接线。触发器与兜底逻辑抽在 useMaopEffects.useRouteLoadingBar()，此处只调用
// （另有钉子测试 src/__tests__/route-loading-bar.test.js 钉住行为）。
const router = useRouter();
useRouteLoadingBar(router);


// ── Navigation ────────────────────────────────────────────────────────────
// `nav` is imported from ./nav.js (single source of truth shared with PageHeader).

// ── Auth flows ───────────────────────────────────────────────────────────
// Proactive: when auth is enabled and no token exists, show the login
// overlay immediately with a "Sign In" title — don't wait for 401 errors
// to trickle in and flash empty pages at the user.
function showLoginIfRequired() {
  // 公开分享页不需要登录：token 本身就是授权。若这里也弹登录窗，
  // 收链接的人根本看不到内容，分享功能等于不存在。
  if (route.path.startsWith('/share/')) return false;

  // 一号用户实测修复（2026-08-31 循环最后主因）：M6 改版后 authToken() 恒
  // 空（token 由 httpOnly cookie 承载，前端不可读）——用它判断登录态等于
  // 永远未登录，每次加载必弹窗。改用 isLoggedIn()（按 user 存在性判断）。
  if (authEnabled.value && !api.isLoggedIn()) {
    authExpired.value = true;
    loginTitle.value = t('auth.signIn');
    loginError.value = '';
    return true;
  }
  return false;
}
// Reactive: a 401 was intercepted by the api store. Only say "Session
// Expired" when the user actually had a token before; otherwise it's a
// first-visit sign-in.
function onUnauthorized() {
  // M6: token 由 httpOnly cookie 承载，authToken() 恒空 —— 以登录用户
  // 信息存在性判断“此前已登录”，才能正确显示 Session Expired 提示。
  const hadToken = api.isLoggedIn();
  authExpired.value = true;
  loginTitle.value = hadToken ? t('auth.sessionExpired') : t('auth.signIn');
  loginError.value = '';
}
async function doLogin() {
  loginLoading.value = true;
  loginError.value = '';
  try {
    const r = await fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: loginUsername.value, password: loginPassword.value }),
    });
    const data = await r.json();
    if (r.ok && data.status === 'ok' && data.token) {
      api.setAuthToken(data.token, data.username);
      if (data.username) localStorage.setItem('maop_user', data.username);
      if (data.roles) localStorage.setItem('maop_roles', JSON.stringify(data.roles));
      // Sync reactive refs
      userName.value = data.username || getStoredUser();
      userRoles.value = data.roles || getStoredRoles();
      authExpired.value = false;
      loginPassword.value = '';
      if (typeof window !== 'undefined' && window.location) window.location.reload();
    } else {
      loginError.value = data.error || t('auth.loginFailed');
    }
  } catch (e) {
    loginError.value = e.message || t('auth.networkError');
  } finally {
    loginLoading.value = false;
  }
}
async function checkAuthEnabled() {
  try {
    const d = await api.get('/api/auth/status');
    authEnabled.value = d && d.auth_enabled === true;
    try { localStorage.setItem('maop_auth_enabled', String(authEnabled.value)); } catch { /* ignore */ }
    // If backend says auth is enabled and the cookie session is dead
    // (has_token:false) while we still show a logged-in user, clear the
    // stale user info so showLoginIfRequired() can trigger the login
    // overlay immediately. M6: presence = isLoggedIn(), not authToken()
    // (token lives in an httpOnly cookie and is unreadable from JS).
    if (authEnabled.value && d && d.has_token === false && api.isLoggedIn()) {
      // 一条口径：cookie 已死就把所有"谁在登录"派生的缓存一起清掉，
      // 否则 maop_roles / maop_edition 会带着上一个身份继续渲染。
      clearAuthKeys();
    }
  } catch { authEnabled.value = false; }
}

onMounted(async () => {
  if (typeof window !== 'undefined') {
    window.addEventListener('maop:unauthorized', onUnauthorized);
    window.addEventListener('resize', checkMobile);
    // Global Esc: forward to the topmost open modal (a11y baseline — modals that
    // use v-modal-a11y listen for this and close).
    window.addEventListener('keydown', onGlobalEsc);
  }
  // Sync user profile from localStorage (may be pre-populated by prior session)
  userName.value = getStoredUser();
  userRoles.value = getStoredRoles();
  checkMobile();
  // Check auth status FIRST — if login is required, show the overlay
  // immediately and skip the data-fetching calls that would just 401.
  await checkAuthEnabled();
  if (showLoginIfRequired()) return;
  await edition.fetchEdition();
  // 通知引擎装没装，只有问它自己的端点才算数（edition 端点是 admin-only）。
  // 不 await：入口先按"未知"渲染，探针回来后响应式收掉。
  edition.checkNotificationsAvailability();
  computeAdmin();
  try {
    const d = await api.get('/api/health');
    if (d) {
      version.value = d.version || (typeof __APP_VERSION__ !== 'undefined' ? __APP_VERSION__ : 'unknown');
    }
  } catch { /* ignore */ }
  realtime.connect();
});

// Global Esc handler: finds the currently open modal (marked by v-modal-a11y)
// and dispatches a bubbling 'modal:escape' event on it. Views listen via
// @modal:escape on the same overlay element to run their close logic.
function onGlobalEsc(e) {
  if (e.key !== 'Escape') return;
  const openModals = document.querySelectorAll('[data-modal-root="true"]');
  if (!openModals.length) return;
  const topmost = openModals[openModals.length - 1];
  topmost.dispatchEvent(new CustomEvent('modal:escape', { bubbles: true, cancelable: true }));
}

onUnmounted(() => {
  if (typeof window !== 'undefined') {
    window.removeEventListener('maop:unauthorized', onUnauthorized);
    window.removeEventListener('resize', checkMobile);
    window.removeEventListener('keydown', onGlobalEsc);
  }
  realtime.disconnect();
});
</script>

<style>
/* MAOP 独有微交互样式 (去AI同质化): 卡片微抬/页面位移/骨架脉冲/品牌下划线/呼吸灯 */
@import './styles/maop-motion.css';

:root { color-scheme: dark; }
* { margin: 0; padding: 0; box-sizing: border-box; }

/* 层叠覆盖布局 (2026-08-13 按用户指定重构):
 * 顶栏通栏 fixed (z-index:10) 始终可见, 品牌大标题常驻; 侧栏 fixed (z-index:20)
 * 从顶栏下方开始 (top: var(--topbar-h)), 只占顶栏与页脚之间的内容带,
 * 折叠 (rail) 时收窄为 64px。内容区用 padding-top/padding-left 腾位, 过渡平滑。
 */
.app-layout {
  /* 顶栏与侧栏均为 fixed, 不需要 flex row; 内容区用 padding 腾位 */
  min-height: 100vh;
  position: relative;
}

/* ── Sidebar ─────────────────────────────────────────────────────── */
/* 侧栏: fixed 全高但从顶栏下方开始, 与顶栏互不覆盖 (T-UI 2026-09-30:
   废弃"侧栏盖品牌区"的层叠设计——品牌区随展开消失的观感差, 用户拍板顶栏是顶栏)。
   移动端 <900px 此 top 值同样生效: drawer 抽屉从顶栏下方滑入。 */
.sidebar {
  position: fixed;
  top: var(--topbar-h);
  left: 0;
  bottom: 0;
  width: var(--sidebar-w);
  z-index: 20;
  background: var(--bg2);
  padding: 0;
  display: flex;
  flex-direction: column;
  border-right: 1px solid var(--border);
  transition: width var(--motion) var(--ease);
}

/* 侧栏头部: 仅放折叠按钮。展开时按钮靠左, rail 时居中。
   侧栏已从顶栏下方开始, 头部不再与顶栏对齐, 取紧凑行高
   (44px = 密度基准 --row-h 36 + 8, 无精确 token, 顶栏同类微调口径)。 */
.sidebar-head {
  display: flex;
  align-items: center;
  height: 44px;
  padding: 0 var(--sp-3);
  flex-shrink: 0;
  position: relative;
}
/* 柔和过渡带: 用渐变取代硬分割线, 侧栏头部与导航区视觉连续 */
.sidebar-head::after {
  content: '';
  position: absolute;
  left: var(--sp-3);
  right: var(--sp-3);
  bottom: 0;
  height: 1px;
  background: linear-gradient(90deg, transparent, var(--border) 20%, var(--border) 80%, transparent);
  opacity: .5;
  pointer-events: none;
}
.sidebar-toggle {
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  flex-shrink: 0;
  background: transparent;
  border: 1px solid var(--border);
  border-radius: var(--r-md);
  color: var(--text-muted);
  cursor: pointer;
  transition: color var(--motion) var(--ease), background var(--motion) var(--ease), border-color var(--motion) var(--ease);
}
.sidebar-toggle:hover {
  color: var(--text);
  background: var(--surface-2);
  border-color: var(--border-strong);
}
.sidebar-toggle:active { transform: scale(.96); }

.nav-scroll { flex: 1; overflow-y: auto; padding: var(--sp-2) 0; }
.nav-section {
  font-size: var(--fs-xs); font-weight: 700; color: var(--text-faint);
  text-transform: uppercase; letter-spacing: .08em;
  padding: var(--sp-4) var(--sp-4) var(--sp-2);
  position: relative;
}
.nav-section::after {
  content: "";
  position: absolute;
  left: 18px; right: 18px;
  bottom: 0;
  height: 1px;
  background: var(--border-subtle);
  opacity: 0;
}
.nav-section:not(:first-of-type) {
  border-top: 1px solid var(--border-subtle, var(--border));
  margin-top: 6px;
}
/* 折叠组标题（2026-12-13 导航收窄）：button 与 .nav-section 同外观,
   右侧 chevron 指示展开态; rail 窄栏模式下标题隐藏、组全展开。 */
.nav-section-toggle {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-2);
  width: 100%;
  background: transparent;
  border: 0;
  border-top: 1px solid var(--border-subtle, var(--border));
  margin-top: 6px;
  cursor: pointer;
  font-family: inherit;
  text-align: left;
}
.nav-section-toggle:hover { color: var(--text-muted); }
.nav-section-toggle .nav-chev {
  flex-shrink: 0;
  color: var(--text-faint);
  transition: transform .15s ease;
}
.nav-section-toggle .nav-chev.open { transform: rotate(90deg); }
.nav-link {
  display: flex; align-items: center; gap: var(--sp-3);
  padding: var(--sp-2) var(--sp-4); color: var(--text-muted); text-decoration: none;
  font-size: var(--fs-base); font-weight: 500; border-radius: 0;
  border-left: 3px solid transparent;
  transition: color var(--motion) var(--ease), background var(--motion) var(--ease), border-color var(--motion) var(--ease), padding-left var(--motion) var(--ease);
  position: relative;
  margin: 1px 0;
}
.nav-link:hover {
  color: var(--text); background: var(--surface-2);
  padding-left: var(--sp-5);
}
.nav-link.router-link-active {
  /* 激活项文字用正文色保证可读（亮色主题 teal-700 压在 brand-soft 上仅 3.97:1）；
   * 品牌色只承担左侧色条、圆点与图标这些非文本指示（≥3:1）。 */
  color: var(--text); background: var(--brand-soft);
  border-left-color: var(--brand);
  font-weight: 600;
  padding-left: var(--sp-4);
}
.nav-link.router-link-active::before {
  content: '';
  position: absolute;
  left: 0; top: 0; bottom: 0;
  width: 2px;
  background: var(--brand);
  /* JB 精修: 去掉 box-shadow 发光 — 纯粹的 1px 色条就是全部装饰 */
}
.nav-link.router-link-active::after {
  content: '';
  position: absolute;
  right: 12px;
  top: 50%;
  transform: translateY(-50%);
  width: 4px; height: 4px;
  border-radius: 50%;
  background: var(--brand);
  /* 同步去发光 */
}
.nav-icon { flex-shrink: 0; color: inherit; transition: transform var(--motion) var(--ease); }
.nav-link:hover .nav-icon { transform: scale(1.08); }
.nav-link.router-link-active .nav-icon { color: var(--brand-strong); }


/* ── Rail (collapsed) state ─────────────────────────────────────── */
.app-layout.rail .sidebar { width: var(--rail-w); }
.app-layout.rail .content { padding-left: var(--rail-w); }
.app-layout.rail .nav-label,
.app-layout.rail .nav-section { display: none; }
.app-layout.rail .nav-link { justify-content: center; padding: 10px 0; gap: 0; }
.app-layout.rail .sidebar-head { justify-content: center; padding: 0; }

/* 层级分离: 顶栏与内容同明度(--surface), 侧栏下沉到 --bg2,
   形成 "侧栏(最暗) < 卡片/顶栏(中) < hover(最亮)" 的视觉阶梯。
   顶栏下沿与侧栏右缘的分界线让两个区域在第一眼就分开。 */
.app-layout > .topbar { border-bottom: 1px solid var(--border-strong); }

/* ── Content (padding 给顶栏与侧栏腾位) ─────────────────────────── */
/* 顶栏 fixed 全宽 (z-index:10) + 侧栏 fixed 自顶栏下方 (z-index:20) 均脱离文档流,
   内容区用 padding-top/padding-left 腾位; rail 时 padding-left 随侧栏宽度收窄。
   页脚 (AppFooter) 在 .content 内、位于侧栏右侧——侧栏只占顶栏与页脚之间的内容带。 */
.content {
  padding-top: var(--topbar-h);
  padding-left: var(--sidebar-w);
  min-height: 100vh;
  overflow-y: auto;
  position: relative;
  display: flex;
  flex-direction: column;
  transition: padding-left var(--motion) var(--ease);
}
/* Centered, max-width shell so content aligns consistently on wide screens;
   the footer is pinned to the bottom via margin-top:auto inside this shell. */
.content-shell { flex: 1; min-height: 0; display: flex; flex-direction: column; width: 100%; max-width: var(--maxw); margin: 0 auto; padding: var(--sp-2) var(--content-pad) var(--content-pad); }

/* ── Auth overlay ───────────────────────────────────────────────── */
.auth-overlay {
  /* 一号用户实测修复：登录框必须压过一切 UI（含同为 z-modal 的 CoachMarks
     Teleport —— 后挂载者同层居上曾把 .cm-scrim 盖在登录表单上）。 */
  position: fixed; inset: 0; z-index: 110;
  display: flex; align-items: center; justify-content: center;
  background: var(--overlay-scrim);
  backdrop-filter: blur(8px);
  animation: maop-view-in var(--motion) var(--ease) both;
}
.auth-card {
  position: relative;
  background: var(--card-sheen), var(--surface);
  border: 1px solid var(--border-strong, var(--border));
  border-radius: var(--r-xl);
  padding: var(--sp-6);
  max-width: 420px; width: calc(100% - 32px);
  text-align: center;
  box-shadow: var(--shadow-lg);
  animation: maop-view-in var(--motion) var(--ease-out) both;
}
.auth-card::before {
  content: ''; position: absolute; top: 0; left: 0; right: 0; height: 1px;
  background: linear-gradient(90deg, transparent, var(--brand-faint) 30%, var(--brand) 50%, var(--brand-faint) 70%, transparent);
  border-radius: var(--r-xl) var(--r-xl) 0 0; pointer-events: none;
}
.auth-card__icon {
  display: grid; place-items: center;
  width: 52px; height: 52px; margin: 0 auto var(--sp-4);
  border-radius: var(--r-full);
  background: linear-gradient(135deg, var(--brand-soft), var(--brand-faint));
  border: 1px solid var(--brand-faint);
  color: var(--brand-strong);
}
.auth-card h3 { margin-bottom: var(--sp-2); color: var(--text); font-size: var(--fs-lg); font-weight: 700; letter-spacing: -0.01em; }
.auth-card p { color: var(--text-muted); font-size: var(--fs-sm); margin-bottom: var(--sp-4); line-height: 1.5; }
.auth-card button[type="submit"] {
  background: var(--brand); color: var(--brand-contrast);
  border: 1px solid var(--brand); border-radius: var(--r-md);
  padding: var(--sp-3) var(--sp-4); font-size: var(--fs-sm); font-weight: 600;
  width: 100%; margin-top: var(--sp-3); cursor: pointer;
  transition: background var(--motion) var(--ease), box-shadow var(--motion) var(--ease), transform var(--motion) var(--ease);
}
.auth-card button[type="submit"]:hover:not(:disabled) {
  background: var(--brand-solid-hover); border-color: var(--brand-solid-hover);
  box-shadow: 0 4px 14px color-mix(in srgb, var(--brand) 35%, transparent);
  transform: translateY(-1px);
}
.auth-card button[type="submit"]:disabled { opacity: .5; cursor: not-allowed; }
.auth-card form { display: flex; flex-direction: column; gap: var(--sp-3); text-align: left; }
.auth-card form label { display: block; font-size: var(--fs-xs); font-weight: 600; color: var(--text-muted); text-transform: uppercase; letter-spacing: .04em; margin-bottom: 4px; }
.auth-card input {
  width: 100%; box-sizing: border-box;
  background: var(--bg); border: 1px solid var(--border); border-radius: var(--r-md);
  padding: var(--sp-3) var(--sp-4); color: var(--text); font-size: var(--fs-sm); font-family: inherit;
  transition: border-color var(--motion) var(--ease), box-shadow var(--motion) var(--ease);
}
.auth-card input:focus { outline: none; border-color: var(--brand); box-shadow: 0 0 0 3px var(--brand-soft); }
.auth-card input::placeholder { color: var(--text-faint); }
.login-error {
  color: var(--fail-strong); font-size: var(--fs-xs); margin-bottom: var(--sp-2);
  padding: var(--sp-2) var(--sp-3); border-radius: var(--r-sm);
  background: var(--fail-soft); border: 1px solid color-mix(in srgb, var(--fail) 25%, transparent);
}

/* ── Responsive: sidebar becomes a slide-in drawer ──────────────── */
.hamburger-btn {
  display: none; flex-direction: column; justify-content: center; gap: 4px;
  width: 38px; height: 38px; background: var(--surface); border: 1px solid var(--border);
  border-radius: var(--r-md); padding: 0 8px; margin-bottom: 12px; position: sticky; top: 12px; z-index: var(--z-toast, 100);
  transition: background var(--motion) var(--ease);
}
.hamburger-btn:hover { background: var(--surface-2); }
.hamburger-btn span { display: block; width: 22px; height: 2px; background: var(--text); border-radius: 1px; transition: transform var(--motion) var(--ease), opacity var(--motion) var(--ease); }
.sidebar-open .hamburger-btn span:nth-child(1) { transform: translateY(6px) rotate(45deg); }
.sidebar-open .hamburger-btn span:nth-child(2) { opacity: 0; }
.sidebar-open .hamburger-btn span:nth-child(3) { transform: translateY(-6px) rotate(-45deg); }

.sidebar-backdrop { position: fixed; inset: 0; background: var(--overlay-scrim); z-index: var(--z-overlay, 98); animation: maop-view-in var(--motion) var(--ease); }

@media (max-width: 899px) {
  /* 侧栏变为 drawer: z-index:30, 从顶栏下方滑入滑出 (top 承自桌面基类,
     同样不遮挡顶栏——汉堡按钮与品牌留在顶栏内可点)。此处仅覆盖 z-index 与 transform。 */
  .sidebar {
    z-index: 30;
    transform: translateX(-100%);
    transition: transform var(--motion-slow) var(--ease);
    box-shadow: var(--shadow-lg);
  }
  .sidebar-open .sidebar { transform: translateX(0); }
  /* 移动端侧栏为浮层 drawer, 不占位, 内容区无需 padding-left */
  .content { padding-left: 0; }
  /* hamburger: 粘在顶栏下方 12px 处 (而非视口顶部 12px), 避免滚动时浮在顶栏上
     遮挡顶栏内容。z-index 35: 高于 sidebar drawer(30) 使 X 按钮可点击关闭,
     低于 backdrop(80) 不干扰遮罩层。 */
  .hamburger-btn {
    display: flex;
    top: calc(var(--topbar-h) + 12px);
    z-index: 35;
  }
  .content-shell { padding: 16px; }
}
</style>
