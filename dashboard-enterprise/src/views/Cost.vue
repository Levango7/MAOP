<template>
  <div class="cost-view">
    <PageHeader>
      <Segmented
        :model-value="period"
        :options="periodOptions"
        size="sm"
        @update:model-value="onPeriodChange"
      />
      <button class="btn-ghost" :class="{ 'is-busy': loading }" :disabled="loading" @click="load">
        <AppIcon name="refresh" :size="15" />
        <span>{{ t('common.refresh') }}</span>
      </button>
    </PageHeader>

    <div class="stat-row">
      <StatCard
        :label="t('view.cost.stat.totalCost')"
        :value="money(summary.total_cost_usd)"
        icon="dollar"
        tone="brand"
        :loading="loading"
      />
      <StatCard
        :label="t('view.cost.stat.totalTokens')"
        :value="formatNum(summary.total_tokens)"
        icon="box"
        tone="info"
        :loading="loading"
      />
      <StatCard
        :label="t('view.cost.stat.totalCalls')"
        :value="formatNum(summary.total_calls)"
        icon="activity"
        tone="success"
        :loading="loading"
      />
      <StatCard
        :label="t('view.cost.stat.avgLatency')"
        :value="summary.total_calls > 0 ? (summary.avg_latency_ms || 0).toFixed(0) : '—'"
        :unit="summary.total_calls > 0 ? 'ms' : ''"
        icon="gauge"
        tone="warn"
        :loading="loading"
      />
    </div>
    <!-- 无法计价的条目 cost_usd 必然是 0.0，与"这次真免费"在账面上同形。
         有这类条目时必须显式说明，否则合计金额会被读成真实总花费。
         只用共享类（pages.css 单一权威，本文件不引入 scoped 样式）。 -->
    <p
      v-if="!loading && summary.unpriced_entries"
      class="muted"
      :title="t('view.cost.unpricedTitle')"
      style="display:flex; align-items:center; gap:var(--sp-2); margin:0 0 var(--sp-4); font-size:var(--fs-sm); color:var(--warn);"
    >
      <AppIcon name="alert-triangle" :size="14" aria-hidden="true" />
      <span>{{ summary.unpriced_entries }} {{ t('view.cost.unpricedHint') }}</span>
    </p>

    <div class="grid-2">
      <Card :title="t('view.cost.budgetStatus')" icon="shield" :margin-bottom="0">
        <template #actions>
          <button v-if="!editing" class="btn-ghost" @click="startEdit">
            <AppIcon name="gear" :size="14" />
            <span>{{ t('view.cost.editBudget') }}</span>
          </button>
          <Badge v-if="!loading" :tone="budget.daily_over_budget || budget.monthly_over_budget ? 'fail' : 'success'">
            {{ budget.daily_over_budget || budget.monthly_over_budget ? t('view.cost.overBudget') : t('view.cost.withinBudget') }}
          </Badge>
        </template>
        <div v-if="loading" class="blk">
          <Skeleton block height="14px" />
          <Skeleton block height="14px" />
        </div>
        <div v-else-if="editing" class="budget-edit">
          <div class="field">
            <label>{{ t('view.cost.dailyLimit') }}</label>
            <input v-model.number="form.daily_limit_usd" class="input" type="number" min="0" step="0.01" />
          </div>
          <div class="field">
            <label>{{ t('view.cost.monthlyLimit') }}</label>
            <input v-model.number="form.monthly_limit_usd" class="input" type="number" min="0" step="0.01" />
          </div>
          <div class="field">
            <label>{{ t('view.cost.alertThreshold') }}</label>
            <input v-model.number="form.alert_threshold" class="input" type="number" min="0" max="100" step="1" />
          </div>
          <p class="budget-edit__hint">{{ t('view.cost.unlimitedHint') }}</p>
          <div class="budget-edit__actions">
            <button class="btn-primary" :disabled="saving" @click="saveBudget">{{ t('view.cost.save') }}</button>
            <button class="btn-ghost" :disabled="saving" @click="cancelEdit">{{ t('view.cost.cancel') }}</button>
          </div>
        </div>
        <div v-else class="budget">
          <div class="budget__row">
            <span class="budget__label">{{ t('view.cost.daily') }}</span>
            <div class="budget__track"><div class="budget__fill" :class="{ 'is-over': budget.daily_over_budget }" :style="{ width: dailyPct + '%' }" /></div>
            <span class="budget__val">{{ money(budget.daily_spent_usd) }} <span class="muted">/ {{ budget.daily_limit_usd ? money(budget.daily_limit_usd) : t('view.cost.noLimit') }}</span></span>
          </div>
          <div class="budget__row">
            <span class="budget__label">{{ t('view.cost.monthly') }}</span>
            <div class="budget__track"><div class="budget__fill" :class="{ 'is-over': budget.monthly_over_budget }" :style="{ width: monthlyPct + '%' }" /></div>
            <span class="budget__val">{{ money(budget.monthly_spent_usd) }} <span class="muted">/ {{ budget.monthly_limit_usd ? money(budget.monthly_limit_usd) : t('view.cost.noLimit') }}</span></span>
          </div>
          <div class="budget__row">
            <span class="budget__label">{{ t('view.cost.dailyCalls') }}</span>
            <span class="budget__val">{{ budget.daily_calls || 0 }} <span class="muted">/ {{ budget.daily_call_limit || t('view.cost.noLimit') }}</span></span>
          </div>
          <div class="budget__row">
            <span class="budget__label">{{ t('view.cost.dailyWall') }}</span>
            <span class="budget__val">{{ ((budget.daily_wall_seconds || 0) / 3600).toFixed(2) }}h <span class="muted">/ {{ budget.daily_wall_limit_seconds ? (budget.daily_wall_limit_seconds / 3600).toFixed(2) + 'h' : t('view.cost.noLimit') }}</span></span>
          </div>
          <p
            v-if="budget.daily_calls_unpriced"
            class="muted"
            style="margin:var(--sp-2) 0 0; font-size:var(--fs-sm); color:var(--warn);"
          >
            {{ t('view.cost.budgetUnpricedHint', { count: budget.daily_calls_unpriced }) }}
          </p>
        </div>
      </Card>

      <Card :title="t('view.cost.costByModel')" icon="cpu" :margin-bottom="0">
        <div v-if="loading" class="blk"><Skeleton block height="14px" /><Skeleton block height="14px" /><Skeleton block height="14px" /></div>
        <EmptyState v-else-if="!modelKeys.length" icon="cpu" :title="t('view.cost.noModelSpend')" :description="t('view.cost.noModelSpendDesc')" />
        <ul v-else class="breakdown">
          <li v-for="m in modelKeys" :key="m" class="breakdown__item">
            <span class="breakdown__name">
              <span class="breakdown__model">{{ m }}</span>
              <Badge v-if="modelUnpriced(m)" tone="warn" :title="t('view.cost.unpricedTitle')">{{ t('view.cost.unpriced') }}</Badge>
            </span>
            <div class="breakdown__track"><div class="breakdown__fill" :style="{ width: modelPct(m) + '%' }" /></div>
            <span class="breakdown__val">{{ money(summary.by_model[m].cost) }}</span>
          </li>
        </ul>
      </Card>
    </div>

    <Card :title="t('view.cost.costByAgent')" icon="bot" margin-bottom="var(--sp-4)" class="margin-top">
      <div v-if="loading" class="blk"><Skeleton block height="14px" /><Skeleton block height="14px" /></div>
      <EmptyState v-else-if="!agentKeys.length" icon="bot" :title="t('view.cost.noAgentSpend')" :description="t('view.cost.noAgentSpendDesc')" />
      <div v-else class="agent-grid">
        <div v-for="a in agentKeys" :key="a" class="agent-card">
          <span class="agent-card__name">
            {{ a || t('view.cost.unknown') }}
            <Badge v-if="agentUnpriced(a)" tone="warn" :title="t('view.cost.unpricedTitle')">{{ t('view.cost.unpriced') }}</Badge>
          </span>
          <span class="agent-card__cost">{{ money(summary.by_agent[a].cost) }}</span>
          <span class="agent-card__meta">{{ formatNum(summary.by_agent[a].tokens) }} {{ t('view.cost.tokens') }} · {{ summary.by_agent[a].calls }} {{ t('view.cost.calls') }}</span>
        </div>
      </div>
    </Card>

    <Card :title="t('view.cost.recentEntries')" icon="clipboard" :margin-bottom="0">
      <template #actions>
        <Badge v-if="!loading" tone="neutral">{{ entries.length }} {{ t('view.cost.shown') }}</Badge>
      </template>
      <DataTable
        v-if="!loading"
        :columns="entryCols"
        :rows="entryRows"
        :empty-text="t('view.cost.noEntries')"
        compact
      />
      <div v-else class="blk"><Skeleton block height="14px" /><Skeleton block height="14px" /><Skeleton block height="14px" /></div>
      <p class="muted">{{ t('view.cost.sourceNote') }}</p>
    </Card>

    <p v-if="error" class="view-error">
      <AppIcon name="alert-triangle" :size="14" /> {{ error }}
    </p>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue';
import { useApiStore } from '../stores/api.js';
import { useI18n } from '../i18n';
import { useToast } from '../composables/useToast.js';
import AppIcon from '../components/AppIcon.vue';
import Card from '../components/Card.vue';
import StatCard from '../components/StatCard.vue';
import Badge from '../components/Badge.vue';
import DataTable from '../components/DataTable.vue';
import Segmented from '../components/Segmented.vue';
import Skeleton from '../components/Skeleton.vue';
import EmptyState from '../components/EmptyState.vue';
import PageHeader from '../components/PageHeader.vue';

const api = useApiStore();
const { t } = useI18n();
const toast = useToast();


const period = ref('7d');
const loading = ref(false);
const error = ref(null);
const summary = ref({
  total_cost_usd: 0, total_tokens: 0, total_calls: 0, avg_latency_ms: 0,
  by_model: {}, by_agent: {},
});
const budget = ref({});
const entries = ref([]);

const editing = ref(false);
const saving = ref(false);
const form = ref({ daily_limit_usd: 0, monthly_limit_usd: 0, alert_threshold: 80 });

const periodOptions = [
  { value: '7d', label: t('view.cost.period7d') },
  { value: '30d', label: t('view.cost.period30d') },
  { value: '90d', label: t('view.cost.period90d') },
];

const modelKeys = computed(() => Object.keys(summary.value.by_model || {}));
const agentKeys = computed(() => Object.keys(summary.value.by_agent || {}));

const dailyPct = computed(() => {
  const lim = budget.value.daily_limit_usd;
  if (!lim) return 0;
  return Math.min(100, ((Number(budget.value.daily_spent_usd) || 0) / lim) * 100);
});
const monthlyPct = computed(() => {
  const lim = budget.value.monthly_limit_usd;
  if (!lim) return 0;
  return Math.min(100, ((Number(budget.value.monthly_spent_usd) || 0) / lim) * 100);
});
function modelPct(m) {
  const info = summary.value.by_model?.[m];
  const total = summary.value.total_cost_usd;
  if (!info || !total) return 0;
  return Math.min(100, (info.cost / total) * 100);
}
// 该模型的条目是否全部无法计价（models.yaml 未收录）——此时 $0.0000 是
// "无从取价"，不是"免费"，必须与有价模型区分开（2026-11-08）。
function modelUnpriced(m) {
  const info = summary.value.by_model?.[m];
  return !!info && info.unpriced > 0 && info.unpriced >= info.calls;
}
// 该智能体的条目是否全部无法计价——与 modelUnpriced 同判据。by_agent 维度此前裸显
// $0.0000 与"免费"同形（批 5 运行时 S-1，2026-11-09）。
function agentUnpriced(a) {
  const info = summary.value.by_agent?.[a];
  return !!info && info.unpriced > 0 && info.unpriced >= info.calls;
}
// 单条明细是否无法计价。判据与后端 _entry_unpriced 保持一致：priced=false，
// 或（历史行无 priced 键时）provider 为空。
function entryUnpriced(e) {
  const m = e.metadata || {};
  if ('priced' in m) return !m.priced;
  return !String(m.provider || '').trim();
}
// tokens_source 四态呈现（2026-11-14 审计发现 A：台账已写、前端零渲染）。
// 无键＝历史行或未标注路径＝未知，与 estimated（已知是启发式）分开，不谎报。
function entrySource(e) {
  const s = String((e.metadata || {}).tokens_source || '').trim();
  return (s === 'measured' || s === 'mixed' || s === 'estimated') ? s : '';
}
function sourceLabel(raw) {
  if (raw === 'measured') return t('view.cost.source.measured');
  if (raw === 'mixed') return t('view.cost.source.mixed');
  if (raw === 'estimated') return t('view.cost.source.estimated');
  return t('view.cost.source.unlabeled');
}
function sourceTone(raw) {
  if (raw === 'measured') return 'success';
  if (raw === 'mixed') return 'info';
  if (raw === 'estimated') return 'warn';
  return 'neutral';
}

const entryCols = [
  { key: 'time', label: t('view.cost.col.time'), type: 'time', width: '180px' },
  { key: 'agent', label: t('view.cost.col.agent'), width: '160px' },
  { key: 'model', label: t('common.model'), width: '160px' },
  { key: 'tokens', label: t('view.cost.col.tokens'), type: 'num', align: 'right' },
  { key: 'source', label: t('view.cost.col.source'), type: 'badge', tone: (val, row) => sourceTone(row.source_raw), width: '110px' },
  { key: 'cost', label: t('view.cost.col.cost'), type: 'num', align: 'right' },
  { key: 'latency', label: t('common.latency'), align: 'right', width: '100px' },
];
const entryRows = computed(() =>
  entries.value.map((e) => ({
    id: e.id,
    time: e.created_at,
    agent: e.agent || '—',
    model: e.model || '—',
    tokens: formatNum(e.total_tokens),
    source: sourceLabel(entrySource(e)),
    source_raw: entrySource(e),
    // 无法计价（models.yaml 未收录该模型）时不显示 $0.0000，改显示「未计价」：
    // 否则账面与"这次真免费"完全同形，总成本会被读错（2026-11-08）。
    cost: entryUnpriced(e) ? t('view.cost.unpriced') : formatUSD(e.cost_usd || 0, 6),
    latency: (e.latency_ms ?? 0) + 'ms',
  }))
);

function formatUSD(v, digits = 2) {
  return new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', minimumFractionDigits: digits, maximumFractionDigits: digits }).format(Number(v) || 0);
}
function money(v) { return formatUSD(v, 4); }
function formatNum(n) {
  const v = Number(n) || 0;
  if (v >= 1_000_000) return (v / 1_000_000).toFixed(1) + 'M';
  if (v >= 1_000) return (v / 1_000).toFixed(1) + 'K';
  return String(v);
}

function startEdit() {
  form.value = {
    daily_limit_usd: budget.value.daily_limit_usd || 0,
    monthly_limit_usd: budget.value.monthly_limit_usd || 0,
    alert_threshold: Math.round((budget.value.alert_threshold ?? 0.8) * 100),
  };
  editing.value = true;
}

function cancelEdit() {
  editing.value = false;
}

async function saveBudget() {
  saving.value = true;
  try {
    const res = await api.put('/api/cost/budget', {
      daily_limit_usd: Number(form.value.daily_limit_usd) || 0,
      monthly_limit_usd: Number(form.value.monthly_limit_usd) || 0,
      alert_threshold: (Number(form.value.alert_threshold) || 0) / 100,
    });
    budget.value = res.budget || budget.value;
    editing.value = false;
    toast.success(t('view.cost.saved'));
  } catch (e) {
    toast.error(t('view.cost.saveFailed') + ': ' + (e.message || ''));
  } finally {
    saving.value = false;
  }
}

function onPeriodChange(v) {
  period.value = v;
  load();
}

async function load() {
  loading.value = true;
  error.value = null;
  const days = { '7d': 7, '30d': 30, '90d': 90 }[period.value] || 7;
  const start = new Date(Date.now() - days * 86400000).toISOString().slice(0, 10);
  const [s, b, e] = await Promise.allSettled([
    api.get(`/api/cost/summary?start_date=${start}`),
    api.get('/api/cost/budget'),
    api.get(`/api/cost/entries?start_date=${start}&limit=50`),
  ]);
  if (s.status === 'fulfilled') summary.value = s.value.summary || summary.value;
  else error.value = (error.value || '') + t('view.cost.summaryFailed') + ' ';
  if (b.status === 'fulfilled') budget.value = b.value.budget || {};
  else error.value = (error.value || '') + t('view.cost.budgetFailed') + ' ';
  if (e.status === 'fulfilled') entries.value = e.value.entries || [];
  else error.value = (error.value || '') + t('view.cost.entriesFailed') + ' ';
  if (error.value) error.value = error.value.trim();
  loading.value = false;
}

onMounted(load);
</script>

