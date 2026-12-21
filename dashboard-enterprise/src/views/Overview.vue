<template>
  <div class="overview">
    <!-- 2026-09-01 IA 修复：移除 OnboardingWizard —— 与全局 CoachMarks 构成
         双引导（两套独立 localStorage key，两个全屏遮罩叠在首页右侧内容上，
         一号用户实报"右边你自己看看"）。CoachMarks（分步聚光）是唯一首访
         引导；其缺的"创建 Agent/打开对话"快捷入口已由下方 .ov-actions 承担。
         组件文件保留供将来回收，但不再挂载。 -->
    <PageHeader>
      <template #badges>
        <Badge v-if="edition.edition" :tone="edition.edition === 'enterprise' ? 'brand' : 'neutral'">{{ t('view.overview.edition.' + edition.edition) }}</Badge>
      </template>
      <span v-if="lastUpdated" class="freshness" :class="{ stale: isStale }">
        {{ t('view.overview.updated') }} {{ freshnessText }}
      </span>
      <button class="refresh-btn" :class="{ 'pulse-once': pulsing }" :disabled="loading" :title="t('common.refresh')" @click="refresh">
        <AppIcon name="refresh" :size="15" />
        <span>{{ t('common.refresh') }}</span>
      </button>
    </PageHeader>

    <!-- 企业版/能力门被拦（深链）时的一次性轻提示：告知「为何被弹回首页」 -->
    <div v-if="showEnterpriseNotice" class="ov-notice" role="note">
      <AppIcon name="info" :size="14" />
      <span>{{ t('view.overview.enterpriseRequiredNotice') }}</span>
    </div>
    <div v-if="showFrozenNotice" class="ov-notice" role="note">
      <AppIcon name="info" :size="14" />
      <span>{{ t('view.overview.legacySurfaceFrozenNotice') }}</span>
    </div>

    <!-- Error state -->
    <Card v-if="error" icon="alert-triangle" :title="t('view.overview.loadError')">
      <p class="muted">{{ error }}</p>
      <template #actions><button class="link-btn" @click="refresh">{{ t('common.retry') }}</button></template>
    </Card>

    <!-- ── 层 1: Hero strip — 健康结论 + 关键运行态,一屏之内给答案 ──
         首载 data 尚未回来时，此前直接渲染 "— 活跃智能体 · — 个任务运行中"，
         慢网/弱机下与"数据丢失"不可分辨（模板别处的注释写着"skeleton only on
         first load"，但 hero 条自己并没有骨架分支）。这里补上骨架态与错误态。 -->
    <div v-if="error" class="ov-hero ov-hero--down" role="alert">
      <span class="ov-hero__dot" aria-hidden="true"></span>
      <span class="ov-hero__status">{{ t('view.overview.loadError') }}</span>
      <span class="ov-hero__fresh muted">{{ error }}</span>
    </div>
    <div v-else-if="loading && !data" class="ov-hero ov-hero--skeleton" aria-busy="true">
      <span class="ov-hero__dot ov-hero__dot--pending" aria-hidden="true"></span>
      <Skeleton width="96px" height="14px" />
      <span class="ov-hero__sep" aria-hidden="true"></span>
      <Skeleton width="180px" height="14px" />
    </div>
    <div v-else class="ov-hero" :class="heroTone">
      <span class="ov-hero__dot" aria-hidden="true"></span>
      <span class="ov-hero__status">{{ heroLabel }}</span>
      <span class="ov-hero__sep" aria-hidden="true"></span>
      <span class="ov-hero__kpi">
        {{ data?.agents_total ?? '—' }} {{ t('view.overview.statActiveAgents') }}
        · {{ data?.delegations_total ?? '—' }} {{ t('view.overview.heroTasksRunning') }}
      </span>
    </div>

    <!-- ── 层 2: Action 磁贴 — 引导用户"下一步做什么" ── -->
    <nav class="ov-actions" :aria-label="t('view.overview.quickActions.ariaLabel')">
      <router-link v-for="a in quickActions" :key="a.to" :to="a.to" class="ov-action">
        <AppIcon :name="a.icon" :size="16" class="ov-action__icon" />
        <span class="ov-action__label">{{ t(a.label) }}</span>
      </router-link>
    </nav>

    <!-- KPI grid — only real runtime metrics (no codebase vanity numbers).
         空数据降级（hallmark empty-data gate）：系统尚未产生活动时，全零指标卡只是
         占位感，换成一条说明条 + 行动指引；运行时事实（版本/uptime/平台）仍保留。 -->
    <div v-if="!idleSystem" class="stats-grid">
      <div v-for="s in stats" :key="s.label" class="stat-cell">
        <StatCard
          :label="s.label" :value="s.value" :unit="s.unit" :icon="s.icon" :tone="s.tone" :accent="s.accent" :loading="loading"
          :yoy="s.yoy" :mom="s.mom" :yoy-label="s.yoyLabel" :mom-label="s.momLabel"
        />
      </div>
    </div>
    <div v-else class="ov-idle">
      <AppIcon name="moon" :size="16" />
      <span class="ov-idle__title">{{ t('view.overview.idleTitle') }}</span>
      <span class="ov-idle__hint">{{ t('view.overview.noActivityHint') }}</span>
    </div>

    <!-- Main rows（idle 时隐藏：健康指标与近期委派同为全零/空，留着只是占位） -->
    <div v-if="!error && !idleSystem" class="row">
      <!-- System health -->
      <!-- 首载 data 未回时角标露 "0%" 等于替数据下结论，先撤掉 -->
      <Card icon="cpu" :title="t('view.overview.systemHealth')" :badge="data ? healthScore + '%' : null" :badge-tone="healthTone">
        <div v-if="loading" class="health-skel">
          <Skeleton v-for="n in 4" :key="n" height="14px" />
        </div>
        <template v-else>
          <div v-for="m in healthMetrics" :key="m.label" class="metric">
            <div class="metric__head">
              <span class="metric__label">{{ m.label }}</span>
              <span class="metric__val">{{ m.display }}</span>
            </div>
            <div class="metric__bar"><div class="metric__fill" :style="{ width: m.pct + '%', background: m.color }"></div></div>
          </div>
        </template>
      </Card>

      <!-- Recent delegations -->
      <Card icon="activity" :title="t('view.overview.recentDelegations')" :badge="data ? (data.recent_delegations || []).length + '' : null" badge-tone="info">
        <DataTable
          v-if="!loading"
          :rows="data?.recent_delegations || []"
          :loading="loading"
          :sortable="true"
          :empty-text="t('view.overview.noRecentDelegations')"
          :max-height="320"
        />
        <div v-else class="tbl-skel"><Skeleton v-for="n in 5" :key="n" height="14px" /></div>
      </Card>
    </div>

    <!-- ── 层 3: 图表 (2/3) + 活动流 (1/3) 并排 — 上下文不再独占整行（idle 时隐藏） ── -->
    <div v-if="!error && !idleSystem" class="ov-split">
      <Card icon="activity" :title="t('view.overview.throughput')">
        <div class="chart-box">
          <div v-if="loading && !data" class="blk"><Skeleton v-for="n in 4" :key="n" height="14px" /></div>
          <Line v-else-if="chartData.labels.length" :data="chartData" :options="chartOptions" />
          <EmptyState v-else icon="activity" :title="t('view.overview.noTimeseries')" :description="t('view.overview.throughputUnavailable')" />
        </div>
      </Card>

      <div class="activity-feed">
        <!-- 首载时 recentEvents 恒为空数组，不加 loading 分支会把"加载中"
             渲染成"暂无近期活动"（与空数据同形，不可分辨）。 -->
        <div v-if="activityLoading" class="blk">
          <Skeleton v-for="n in 3" :key="n" height="14px" />
        </div>
        <template v-else>
          <div v-for="(ev, i) in recentEvents" :key="i" class="activity-item">
            <div class="activity-dot"></div>
            <div class="activity-body">
              <div class="activity-header">
                <span class="activity-title">{{ ev.title }}</span>
                <span class="activity-time">{{ ev.time }}</span>
              </div>
              <p class="activity-desc">{{ ev.desc }}</p>
            </div>
          </div>
          <!-- 2026-09-01: 空活动流此前是一块无提示的空白卡（用户看到"右边不对劲"
               的一部分）—— 明确告知什么会产生内容 + 去哪产生。 -->
          <EmptyState
            v-if="!recentEvents.length"
            icon="activity"
            :title="t('view.overview.noActivity')"
            :description="t('view.overview.noActivityHint')"
          />
        </template>
      </div>
    </div>

    <!-- System info -->
    <div v-if="!error" class="row">
      <Card icon="server" :title="t('view.overview.runtime')">
        <div v-if="loading" class="info-skel"><Skeleton v-for="n in 5" :key="n" height="14px" /></div>
        <dl v-else class="info-list">
          <div class="info-row"><dt>{{ t('common.version') }}</dt><dd>{{ data.version }}</dd></div>
          <div class="info-row"><dt>{{ t('common.uptime') }}</dt><dd>{{ data.uptime }}</dd></div>
          <div class="info-row"><dt>{{ t('view.overview.dtPython') }}</dt><dd>{{ data.python_ver }}</dd></div>
          <div class="info-row"><dt>{{ t('common.platform') }}</dt><dd>{{ data.platform }}</dd></div>
        </dl>
      </Card>
    </div>

    <!-- Failure ranking -->
    <div v-if="!error && (data?.fail_ranking || []).length" class="row">
      <Card icon="alert-triangle" :title="t('view.overview.failureRanking')" badge-tone="fail" :badge="(data.fail_ranking || []).length + ''">
        <DataTable
          :rows="data.fail_ranking"
          :columns="failColumns"
          :sortable="true"
          :empty-text="t('view.overview.noFailures')"
          :max-height="320"
        />
      </Card>
    </div>

    <!-- Degradations (real, from edition store) -->
    <Card v-if="edition.hasDegradations" icon="alert-triangle" :title="t('view.overview.activeDegradations')" badge-tone="warn">
      <div v-for="d in edition.degradations" :key="d.backend" class="degrade">
        <Badge tone="warn">{{ d.backend }}</Badge>
        <span class="muted">{{ d.requested }} → {{ d.fallback }}</span>
        <span class="faint">· {{ d.reason }}</span>
      </div>
    </Card>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted, watch } from 'vue';
import { Line } from 'vue-chartjs';
import {
  Chart as ChartJS, LineElement, PointElement, LinearScale, CategoryScale, Tooltip, Filler,
} from 'chart.js';
import { useApiStore } from '../stores/api.js';
import { useEditionStore } from '../stores/edition.js';
import { useI18n } from '../i18n';
import { useRoute, useRouter } from 'vue-router';
import AppIcon from '../components/AppIcon.vue';
import PageHeader from '../components/PageHeader.vue';
import Card from '../components/Card.vue';
import StatCard from '../components/StatCard.vue';
import Badge from '../components/Badge.vue';
import DataTable from '../components/DataTable.vue';
import Skeleton from '../components/Skeleton.vue';
import EmptyState from '../components/EmptyState.vue';
// 2026-09-01: OnboardingWizard import removed — CoachMarks is the single
// first-visit guide (see template comment above).
import { cssVar, cssVarAlpha } from '../utils/chartTokens.js';
import { baseLineOptions } from '../utils/chartOptions.js';

ChartJS.register(LineElement, PointElement, LinearScale, CategoryScale, Tooltip, Filler);

const api = useApiStore();
const edition = useEditionStore();
const { t } = useI18n();
const route = useRoute();
const router = useRouter();

// 企业版/能力门被拦（深链）时静默弹回 /home 的轻提示：
// 让用户知道「为何被弹回」，而非无提示地落在首页。
// 必须 watch 而非只查一次：已在 /home 时再次被拦（SPA 二次深链）组件不重建、
// setup 不重跑，一次性 if 会让 query 残留且提示不更新（E2E cold-load 用例实测抓到）。
// immediate 覆盖冷首载；清 query 后 watch 再触发（notice=undefined）不会重置
// 已显示的提示；reload 后无 query 则不显示（一次性语义）。
const showEnterpriseNotice = ref(false);
const showFrozenNotice = ref(false);
watch(() => route.query.notice, (notice) => {
  if (notice === 'enterprise_required') {
    showEnterpriseNotice.value = true;
    // 清掉 query，避免刷新/分享时残留提示
    router.replace({ query: {} });
  } else if (notice === 'legacy_surface_frozen') {
    showFrozenNotice.value = true;
    router.replace({ query: {} });
  }
}, { immediate: true });

const data = ref(null);
const loading = ref(true);
const error = ref('');
const lastUpdated = ref(null);
const pulsing = ref(false);
let refreshTimer = null;
let pulseTimer = null;

// Activity timeline data — loaded from /api/info/activity
const recentEvents = ref([]);
const activityLoading = ref(true);

async function loadActivity() {
  try {
    const res = await api.get('/api/info/activity?limit=8');
    if (res && res.status === 'ok' && Array.isArray(res.events)) {
      recentEvents.value = res.events;
    }
  } catch (e) {
    // Non-critical: activity feed degrades gracefully, no error banner
    console.warn('[overview] activity feed unavailable:', e.message);
  } finally {
    activityLoading.value = false;
  }
}

const isStale = computed(() => {
  if (!lastUpdated.value) return false;
  return Date.now() - lastUpdated.value.getTime() > 90000;
});
const freshnessText = computed(() => {
  if (!lastUpdated.value) return '—';
  const s = Math.floor((Date.now() - lastUpdated.value.getTime()) / 1000);
  if (s < 5) return t('common.justNow');
  if (s < 60) return t('common.secondsAgo', { n: s });
  if (s < 3600) return t('common.minutesAgo', { n: Math.floor(s / 60) });
  return t('common.hoursAgo', { n: Math.floor(s / 3600) });
});

// ── Hero strip: 健康结论 + 关键运行态 ──
// 结论来自 degradation 日志 + success_rate,与 edition.degradations 联动
const heroTone = computed(() => {
  if (error.value) return 'ov-hero--down';
  if (edition.hasDegradations && edition.degradations.length > 0) return 'ov-hero--degraded';
  const sr = data.value?.success_rate;
  if (sr !== null && sr !== undefined && sr < 80) return 'ov-hero--degraded';
  return 'ov-hero--healthy';
});
const heroLabel = computed(() => {
  switch (heroTone.value) {
    case 'ov-hero--down': return t('view.overview.heroDown');
    case 'ov-hero--degraded': return t('view.overview.heroDegraded');
    default: return t('view.overview.heroHealthy');
  }
});

// ── Quick actions: 4 个最高频入口,与 topbar 动作一一对应 ──
const quickActions = [
  { to: '/run?tab=structured', label: 'view.overview.actionRun', icon: 'play' },
  { to: '/run?tab=chat', label: 'view.overview.actionChat', icon: 'chat' },
  { to: '/capability/agents', label: 'view.overview.actionAgents', icon: 'bot' },
  { to: '/operate/logs', label: 'view.overview.actionLogs', icon: 'scroll' },
];

// Dedup palette: 10 visually distinct accent colors, one per KPI, so the
// colored left borders never repeat within the grid. Values reference theme
// tokens (var(--chart-N)) so charts follow the active dark/light theme.
const ACCENTS = [
  'var(--chart-1)', 'var(--chart-2)', 'var(--chart-3)', 'var(--chart-4)', 'var(--chart-5)',
  'var(--chart-6)', 'var(--chart-7)', 'var(--chart-8)', 'var(--chart-9)', 'var(--chart-10)',
];

const stats = computed(() => {
  const d = data.value || {};
  const yl = t('view.overview.yoy');
  const ml = t('view.overview.mom');
  return [
    { label: t('view.overview.statActiveAgents'), value: d.agents_total ?? '—', icon: 'bot', tone: 'brand', accent: ACCENTS[0] },
    { label: t('view.overview.statDelegations'), value: d.delegations_total ?? '—', icon: 'activity', tone: 'info', accent: ACCENTS[1], yoy: d.delegations_yoy ?? null, mom: d.delegations_mom ?? null, yoyLabel: yl, momLabel: ml },
    { label: t('view.overview.statSuccessRate'), value: d.success_rate !== null && d.success_rate !== undefined ? Number(d.success_rate).toFixed(1) : '—', unit: '%', icon: 'check-circle', tone: 'success', accent: ACCENTS[2], yoy: d.success_rate_yoy ?? null, mom: d.success_rate_mom ?? null, yoyLabel: yl, momLabel: ml },
    { label: t('view.overview.statAvgLatency'), value: d.avg_latency_ms !== null && d.avg_latency_ms !== undefined ? Math.round(d.avg_latency_ms) : '—', unit: 'ms', icon: 'gauge', tone: 'warn', accent: ACCENTS[3] },
  ];
});

const healthScore = computed(() => {
  const r = data.value?.success_rate;
  return r !== null && r !== undefined ? Math.round(r) : 0;
});
const healthTone = computed(() => (healthScore.value >= 95 ? 'success' : healthScore.value >= 80 ? 'warn' : 'fail'));
const healthMetrics = computed(() => {
  const d = data.value || {};
  const sr = d.success_rate !== null && d.success_rate !== undefined ? Math.round(d.success_rate) : 0;
  const lat = d.avg_latency_ms !== null && d.avg_latency_ms !== undefined ? Math.round(d.avg_latency_ms) : 0;
  return [
    { label: t('view.overview.statSuccessRate'), display: sr + '%', pct: sr, color: 'linear-gradient(90deg, var(--success), var(--success-strong))' },
    { label: t('view.overview.statAvgLatency'), display: lat + ' ms', pct: Math.min(100, Math.round(lat / 10)), color: 'linear-gradient(90deg, var(--warn), var(--warn-strong))' },
    { label: t('view.overview.metricAgentsOnline'), display: String(d.agents_total ?? 0), pct: Math.min(100, (d.agents_total || 0) * 10), color: 'linear-gradient(90deg, var(--brand), var(--brand-strong))' },
    { label: t('view.overview.metricDelegations'), display: String(d.delegations_total ?? 0), pct: Math.min(100, (d.delegations_total || 0)), color: 'linear-gradient(90deg, var(--info), var(--info-strong))' },
  ];
});

const failColumns = computed(() => [
  { key: 'agent', label: t('view.overview.colAgent'), type: 'text' },
  { key: 'error', label: t('view.overview.colError'), type: 'text' },
  { key: 'count', label: t('view.overview.colCount'), type: 'num', align: 'right' },
  { key: 'rate', label: t('view.overview.colRate'), type: 'badge', align: 'right' },
]);

// ── Time-series normalization (shape unknown → defensive) ───────────────
function normalizeTimeseries(ts) {
  if (!Array.isArray(ts) || !ts.length) return { labels: [], values: [] };
  const first = ts[0];
  if (typeof first === 'number') return { labels: ts.map((_, i) => '#' + i), values: ts };
  if (first && typeof first === 'object') {
    const tKey = ['ts', 't', 'time', 'timestamp'].find((k) => first[k] !== null && first[k] !== undefined);
    const vKey = ['count', 'value', 'throughput', 'n', 'total', 'delegations'].find((k) => typeof first[k] === 'number');
    if (tKey && vKey) {
      return { labels: ts.map((r) => fmtTick(r[tKey])), values: ts.map((r) => r[vKey]) };
    }
    const numKey = Object.keys(first).find((k) => typeof first[k] === 'number');
    if (numKey) return { labels: ts.map((_, i) => '#' + i), values: ts.map((r) => r[numKey]) };
  }
  return { labels: [], values: [] };
}
function fmtTick(t) {
  const d = new Date(typeof t === 'number' ? t : String(t));
  if (isNaN(d.getTime())) return String(t);
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}
const _ts = computed(() => normalizeTimeseries(data.value?.timeseries));

// Theme-aware chart colors: shared composable reads CSS vars at compute time,
// so charts follow dark/light theme switches without a remount.
function chartBrand()     { return cssVar('--chart-1', '#0d9488'); }
function chartMuted()     { return cssVar('--text-muted', '#9aa3b2'); }
function chartGridColor() { return cssVar('--border-subtle', 'rgba(163,173,190,.15)'); }
function chartBrandFill() { return cssVarAlpha('--chart-1', .14); }

const chartData = computed(() => ({
  labels: _ts.value.labels,
  datasets: [{
    data: _ts.value.values,
    borderColor: chartBrand(),
    backgroundColor: chartBrandFill(),
    borderWidth: 2,
    fill: true,
    tension: 0.35,
    pointRadius: 0,
    pointHoverRadius: 4,
  }],
}));

// 空数据降级判定：委派/智能体/近期事件/故障/时序全部为空 ⇒ 系统尚未产出任何
// 活动，KPI 全零卡与健康卡只剩占位感，整区降级为一条说明条。运行时信息不受影响。
const idleSystem = computed(() => {
  const d = data.value;
  if (!d) return false;
  return !(
    Number(d.delegations_total || 0) > 0 ||
    Number(d.agents_total || 0) > 0 ||
    (d.recent_delegations || []).length > 0 ||
    (d.fail_ranking || []).length > 0 ||
    chartData.value.labels.length > 0
  );
});
const chartOptions = computed(() => baseLineOptions({
  muted: chartMuted(),
  grid: chartGridColor(),
  legendVisible: false,
}));

async function load() {
  error.value = '';
  if (!data.value) loading.value = true; // skeleton only on first load
  try {
    const d = await api.get('/api/overview');
    data.value = d;
    lastUpdated.value = new Date();
  } catch (e) {
    if (!data.value) error.value = e.message || t('view.overview.loadFailed');
  } finally {
    loading.value = false;
  }
  // L5: Load activity feed in parallel (non-critical, no error banner)
  loadActivity();
}
function refresh() {
  pulsing.value = true;
  if (pulseTimer) clearTimeout(pulseTimer);
  pulseTimer = setTimeout(() => (pulsing.value = false), 320);
  load();
}

onMounted(async () => {
  await edition.fetchEdition().catch(() => {});
  await load();
  refreshTimer = setInterval(load, 30000);
});
onUnmounted(() => { if (refreshTimer) clearInterval(refreshTimer); if (pulseTimer) clearTimeout(pulseTimer); });
</script>

<style scoped>
/* MAOS 升级提示 banner */
.upgrade-banner {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-3);
  background: var(--brand-soft);
  border: 1px solid var(--brand-faint);
  border-radius: var(--r-md);
  font-size: var(--fs-sm);
  color: var(--text);
}
.upgrade-banner :deep(svg) { color: var(--brand-strong); flex-shrink: 0; }
.upgrade-link {
  font-weight: 600;
  color: var(--brand-strong);
  text-decoration: none;
  white-space: nowrap;
}
.upgrade-link:hover { text-decoration: underline; }

/* ── Hero strip — 全宽状态条: 描边卡片风, 与全站 workbench 语言一致 ── */
.ov-notice {
  display: inline-flex; align-items: center; gap: 8px;
  padding: 8px 14px; margin-bottom: var(--sp-4);
  background: var(--brand-faint); border: 1px solid var(--brand-soft);
  border-radius: var(--r-md); color: var(--text-muted); font-size: var(--fs-sm);
}
.ov-hero {
  display: flex;
  align-items: center;
  gap: var(--sp-3);
  padding: var(--sp-3) var(--sp-4);
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--r-lg);
}
/* 首载骨架态：dot 用中性色而非 success/warn/fail——健康结论还没算出来，
   提前给颜色等于替数据下结论。 */
.ov-hero--skeleton { color: var(--text-faint); }
.ov-hero__dot--pending { background: var(--text-faint); }
.ov-hero__dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}
.ov-hero--healthy .ov-hero__dot { background: var(--success); }
.ov-hero--degraded .ov-hero__dot { background: var(--warn); }
.ov-hero--down .ov-hero__dot { background: var(--fail); }
.ov-hero__status { font-size: var(--fs-md); font-weight: 600; color: var(--text); }
.ov-hero__sep { width: 1px; height: 14px; background: var(--border); flex-shrink: 0; }
.ov-hero__kpi { font-size: var(--fs-sm); color: var(--text-muted); font-variant-numeric: tabular-nums; }

/* ── Plan-Execute-Verify 叙事 (企业版差异化) ───────────────────────────
 * 设计语言对齐 workbench: 1px 描边卡片, 无阴影/无渐变, 中性灰底。
 * 三阶段用 grid 横排, 每阶段一张卡片; 阶段间用 chevron + "then" 连接。
 * 响应式: ≤1200px 切两列, ≤700px 切单列, 连接符在窄屏下隐藏。 */
.ov-pev {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--r-lg);
  padding: var(--sp-4);
  display: flex;
  flex-direction: column;
  gap: var(--sp-3);
}
.ov-pev__head {
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
}
.ov-pev__title-row {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
}
.ov-pev__title-icon {
  color: var(--brand-strong);
  width: 28px;
  height: 28px;
  display: grid;
  place-items: center;
  border-radius: var(--r-sm);
  background: var(--brand-soft);
  border: 1px solid var(--brand-faint);
  flex-shrink: 0;
}
.ov-pev__title {
  font-size: var(--fs-lg);
  font-weight: 600;
  color: var(--text);
  letter-spacing: -0.01em;
  margin: 0;
}
.ov-pev__subtitle {
  font-size: var(--fs-sm);
  color: var(--text-muted);
  margin: 0;
}
.ov-pev__phases {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  grid-template-columns: 1fr 1fr 1fr;
  gap: var(--sp-3);
  position: relative;
}
.ov-pev__phase {
  position: relative;
  display: flex;
  align-items: flex-start;
  gap: var(--sp-3);
  padding: var(--sp-3);
  background: var(--surface-2);
  border: 1px solid var(--border-subtle);
  border-radius: var(--r-md);
  min-height: 88px;
  transition: border-color var(--motion) var(--ease);
}
.ov-pev__phase:hover { border-color: var(--border-strong); }
.ov-pev__phase--plan    { border-left: 3px solid var(--brand); }
.ov-pev__phase--execute { border-left: 3px solid var(--info); }
.ov-pev__phase--verify  { border-left: 3px solid var(--success); }
.ov-pev__icon-wrap {
  flex-shrink: 0;
  width: 36px;
  height: 36px;
  display: grid;
  place-items: center;
  border-radius: var(--r-md);
  background: var(--surface);
  border: 1px solid var(--border);
}
.ov-pev__phase--plan    .ov-pev__icon { color: var(--brand-strong); }
.ov-pev__phase--execute .ov-pev__icon { color: var(--info); }
.ov-pev__phase--verify  .ov-pev__icon { color: var(--success); }
.ov-pev__phase-body {
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
  min-width: 0;
  flex: 1;
}
.ov-pev__phase-head {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  flex-wrap: wrap;
}
.ov-pev__phase-title {
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--text);
}
.ov-pev__phase-desc {
  font-size: var(--fs-sm);
  color: var(--text-muted);
  line-height: 1.5;
  margin: 0;
}
.ov-pev__connector {
  position: absolute;
  right: -28px;
  top: 50%;
  transform: translateY(-50%);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  color: var(--text-faint);
  pointer-events: none;
  z-index: var(--z-raised);
}
.ov-pev__connector-label {
  font-size: var(--fs-2xs);
  font-weight: 600;
  letter-spacing: .04em;
  text-transform: uppercase;
  color: var(--text-faint);
}
.ov-pev__phase--last .ov-pev__connector { display: none; }

/* ── Quick actions — 4 磁贴, 视觉上是明确的"按钮卡" ── */
.ov-actions {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--sp-3);
}
.ov-action {
  display: flex;
  align-items: center;
  gap: var(--sp-3);
  padding: var(--sp-3) var(--sp-4);
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--r-lg);
  color: var(--text);
  font-size: var(--fs-sm);
  font-weight: 500;
  text-decoration: none;
  transition: border-color var(--motion) var(--ease), background var(--motion) var(--ease), color var(--motion) var(--ease);
  min-height: 44px;
}
.ov-action:hover {
  border-color: var(--brand);
  color: var(--brand-strong);
}
.ov-action:hover .ov-action__icon { color: var(--brand-strong); }
.ov-action:focus-visible {
  outline: 2px solid var(--brand);
  outline-offset: 2px;
}
.ov-action__icon {
  display: grid;
  place-items: center;
  width: 30px;
  height: 30px;
  flex-shrink: 0;
  border-radius: var(--r-md);
  background: var(--brand-soft);
  color: var(--brand-strong);
  transition: inherit;
}
.ov-action__label { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

/* ── Split tier — 图表 2/3 + 活动流 1/3 ── */
.ov-split {
  display: grid;
  grid-template-columns: 2fr 1fr;
  gap: var(--sp-4);
  align-items: stretch;
}
.ov-split > * { min-width: 0; margin-bottom: 0; }
.ov-split .activity-feed { margin-bottom: 0; }

@media (max-width: 900px) {
  .ov-actions { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .ov-pev__phases { grid-template-columns: 1fr 1fr; }
  .ov-pev__phase--last { grid-column: 1 / -1; }
  .ov-pev__connector { display: none; }
  .ov-split { grid-template-columns: 1fr; }
  .ov-hero__kpi { display: none; }
}
@media (max-width: 640px) {
  .ov-pev__phases { grid-template-columns: 1fr; }
  .ov-pev__phase--last { grid-column: auto; }

  .ov-actions { grid-template-columns: 1fr; }
}

/* ── 视觉增强: Sparkline 迷你火花线图 ───────────────────────────
 * 每张 StatCard 下方紧贴一条 sparkline, 视觉上是卡片的延伸。
 * 用 1px 描边 + 圆角下半, 与全站 workbench 语言一致 (无阴影/无渐变底)。 */
.stat-cell {
  display: flex;
  flex-direction: column;
}
.stat-spark {
  margin-top: -1px;
  padding: 0 var(--sp-4) var(--sp-2);
  background: var(--surface);
  border: 1px solid var(--border);
  border-top: none;
  border-radius: 0 0 var(--r-lg) var(--r-lg);
}
.stat-spark__svg {
  width: 100%;
  height: 24px;
  display: block;
}
.stat-spark__line {
  fill: none;
  stroke-width: 1.5;
  stroke-linejoin: round;
  stroke-linecap: round;
  opacity: var(--op-hover);
}
.stat-spark__area {
  opacity: var(--op-overlay);
}
</style>
