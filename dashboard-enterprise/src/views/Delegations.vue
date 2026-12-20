<template>
  <div class="delegations-view">
    <ListPageLayout>
      <template #actions>
        <button class="btn-primary" type="button" @click="toggleCreate">
          <AppIcon name="plus" :size="15" />
          <span>{{ t('view.delegations.create.open') }}</span>
        </button>
        <button class="btn-ghost" :class="{ 'is-busy': loading }" :disabled="loading" @click="loadList">
          <AppIcon name="refresh" :size="15" />
          <span>{{ t('view.delegations.list.refresh') }}</span>
        </button>
      </template>
      <template #content>
        <!-- ── 治理记分牌（2026-12-16）：来自 /delegations/stats 的真实账本聚合 ── -->
        <div v-if="stats" class="stats-strip" data-testid="delegation-stats">
          <div class="stats-strip__item">
            <span class="stats-strip__label">{{ t('view.delegations.stats.total') }}</span>
            <span class="stats-strip__value">{{ stats.total }}</span>
          </div>
          <div class="stats-strip__item">
            <span class="stats-strip__label">{{ t('view.delegations.stats.completed') }}</span>
            <span class="stats-strip__value stats-strip__value--ok">{{ stats.completed }}</span>
          </div>
          <div class="stats-strip__item">
            <span class="stats-strip__label">{{ t('view.delegations.stats.failed') }}</span>
            <span class="stats-strip__value stats-strip__value--bad">{{ stats.failed }}</span>
          </div>
          <div class="stats-strip__item">
            <span class="stats-strip__label">{{ t('view.delegations.stats.pending') }}</span>
            <span class="stats-strip__value">{{ stats.pending_approval }}</span>
          </div>
        </div>
        <!-- ── DAG create panel (inline; no modal component dependency) ── -->
        <Card
          v-if="showCreate"
          :title="t('view.delegations.create.title')"
          icon="git-branch"
          margin-bottom="var(--sp-4)"
        >
          <div class="dag-form">
            <div class="dag-form__meta">
              <label class="dag-form__label">
                <span>{{ t('view.delegations.create.delegator') }}</span>
                <input v-model="dagForm.delegator" class="input" type="text" />
              </label>
              <label class="dag-form__label">
                <span>{{ t('view.delegations.create.workdir') }}</span>
                <input
                  v-model="dagForm.workdir"
                  class="input"
                  type="text"
                  :placeholder="t('view.delegations.create.workdirHint')"
                />
              </label>
            </div>
            <p class="dag-form__hint muted" role="note">
              {{ t('view.delegations.create.scopesHint') }}
            </p>
            <div
              v-for="(node, i) in dagForm.nodes"
              :key="i"
              class="dag-form__node"
            >
              <input
                v-model="node.node_id"
                class="input"
                type="text"
                :placeholder="t('view.delegations.create.nodeId')"
                :aria-label="t('view.delegations.create.nodeId')"
              />
              <input
                v-model="node.delegatee_app"
                class="input"
                type="text"
                :placeholder="t('view.delegations.create.app')"
                :aria-label="t('view.delegations.create.app')"
              />
              <input
                v-model="node.task"
                class="input dag-form__task"
                type="text"
                :placeholder="t('view.delegations.create.task')"
                :aria-label="t('view.delegations.create.task')"
              />
              <input
                v-model="node.scopes"
                class="input"
                type="text"
                :placeholder="t('view.delegations.create.scopes')"
                :aria-label="t('view.delegations.create.scopes')"
              />
              <input
                v-model="node.depends_on"
                class="input"
                type="text"
                :placeholder="t('view.delegations.create.dependsOn')"
                :aria-label="t('view.delegations.create.dependsOn')"
              />
              <button
                class="icon-btn"
                type="button"
                :aria-label="t('view.delegations.create.removeNode')"
                :disabled="dagForm.nodes.length <= 1"
                @click="removeNode(i)"
              >
                <AppIcon name="trash" :size="14" />
              </button>
            </div>
            <div class="dag-form__actions">
              <button class="btn-ghost" type="button" @click="addNode">
                <AppIcon name="plus" :size="14" />
                <span>{{ t('view.delegations.create.addNode') }}</span>
              </button>
              <span class="dag-form__spacer"></span>
              <button class="btn-ghost" type="button" @click="toggleCreate">
                {{ t('view.delegations.create.cancel') }}
              </button>
              <button class="btn-primary" type="button" :disabled="createBusy" @click="submitDag">
                <span>{{ createBusy ? t('view.delegations.create.submitting') : t('view.delegations.create.submit') }}</span>
              </button>
            </div>
          </div>
        </Card>
        <Card :title="t('view.delegations.list.title')" icon="git-commit" margin-bottom="var(--sp-4)">
          <div v-if="loading" class="blk">
            <Skeleton block height="44px" />
            <Skeleton block height="44px" />
            <Skeleton block height="44px" />
          </div>
          <EmptyState
            v-else-if="errors.list"
            icon="alert-triangle"
            tone="fail"
            :title="t('view.delegations.list.failedLoad')"
            :description="errors.list"
          />
          <EmptyState
            v-else-if="!rows.length"
            icon="route"
            :title="t('view.delegations.list.empty')"
            :description="t('view.delegations.list.emptyHint')"
          />
          <div v-else class="dl-table" role="table" :aria-label="t('view.delegations.list.title')">
            <div class="dl-table__head" role="row">
              <div class="dl-table__th" role="columnheader">{{ t('view.delegations.col.id') }}</div>
              <div class="dl-table__th" role="columnheader">{{ t('view.delegations.col.route') }}</div>
              <div class="dl-table__th" role="columnheader">{{ t('view.delegations.col.task') }}</div>
              <div class="dl-table__th" role="columnheader">{{ t('view.delegations.col.scopes') }}</div>
              <div class="dl-table__th" role="columnheader">{{ t('view.delegations.col.approval') }}</div>
              <div class="dl-table__th" role="columnheader">{{ t('view.delegations.col.status') }}</div>
              <div class="dl-table__th dl-table__th--act" role="columnheader">{{ t('view.delegations.col.actions') }}</div>
            </div>
            <div v-for="d in rows" :key="d.delegation_id" class="dl-table__row" role="row">
              <div class="dl-table__td" role="cell">
                <span class="dl-table__id mono" :title="d.delegation_id">{{ shortId(d.delegation_id) }}</span>
                <span v-if="d.dag_id" class="dl-dag-badge" :title="d.dag_id">
                  {{ t('view.delegations.dag.badge') }}:{{ d.node_id }}
                </span>
              </div>
              <div class="dl-table__td" role="cell">
                <span class="dl-table__route">{{ d.delegator }} → {{ d.delegatee_app }}<span v-if="d.delegatee_subagent" class="muted">/{{ d.delegatee_subagent }}</span></span>
              </div>
              <div class="dl-table__td" role="cell">
                <span class="dl-table__task" :title="d.task">{{ d.task || '—' }}</span>
              </div>
              <div class="dl-table__td" role="cell">
                <span class="dl-table__scopes muted">{{ scopesLabel(d.scopes) }}</span>
              </div>
              <div class="dl-table__td" role="cell">
                <Badge :tone="approvalTone(d.approval_state)">{{ approvalLabel(d.approval_state) }}</Badge>
              </div>
              <div class="dl-table__td" role="cell">
                <Badge :tone="statusTone(d.status)">{{ statusLabel(d.status) }}</Badge>
              </div>
              <div class="dl-table__td dl-table__td--act" role="cell">
                <button
                  class="icon-btn"
                  type="button"
                  :aria-label="t('view.delegations.action.chain')"
                  @click="openDetail(d)"
                >
                  <AppIcon name="file-text" :size="14" />
                </button>
              </div>
            </div>
          </div>
        </Card>
      </template>
    </ListPageLayout>

    <!-- ── Detail drawer: spec + authorization chain + lifecycle events ── -->
    <DetailDrawer
      :open="showDetail"
      :title="t('view.delegations.detail.title')"
      icon="git-commit"
      @close="closeDetail"
    >
      <div v-if="detailLoading" class="blk">
        <Skeleton block height="20px" />
        <Skeleton block height="20px" />
        <Skeleton block height="20px" />
      </div>
      <EmptyState
        v-else-if="detailError"
        icon="alert-triangle"
        tone="fail"
        :title="t('view.delegations.detail.failedLoad')"
        :description="detailError"
      />
      <div v-else-if="detail" class="dd">
        <!-- Spec -->
        <section class="dd__section">
          <h4 class="dd__h">{{ t('view.delegations.detail.section.info') }}</h4>
          <dl class="dd__grid">
            <div class="dd__field"><dt>{{ t('view.delegations.detail.field.delegator') }}</dt><dd>{{ detail.delegator }}</dd></div>
            <div class="dd__field"><dt>{{ t('view.delegations.detail.field.delegatee') }}</dt><dd>{{ detail.delegatee_app }}<span v-if="detail.delegatee_subagent">/{{ detail.delegatee_subagent }}</span></dd></div>
            <div class="dd__field dd__field--wide"><dt>{{ t('view.delegations.detail.field.task') }}</dt><dd>{{ detail.task || '—' }}</dd></div>
            <div class="dd__field"><dt>{{ t('view.delegations.detail.field.scopes') }}</dt><dd>{{ scopesLabel(detail.scopes) }}</dd></div>
            <div class="dd__field"><dt>{{ t('view.delegations.detail.field.approval') }}</dt><dd><Badge :tone="approvalTone(detail.approval_state)">{{ approvalLabel(detail.approval_state) }}</Badge></dd></div>
            <div class="dd__field"><dt>{{ t('view.delegations.detail.field.status') }}</dt><dd><Badge :tone="statusTone(detail.status)">{{ statusLabel(detail.status) }}</Badge></dd></div>
            <div class="dd__field"><dt>{{ t('view.delegations.detail.field.artifactOwner') }}</dt><dd>{{ detail.artifact_owner || '—' }}</dd></div>
            <div class="dd__field"><dt>{{ t('view.delegations.detail.field.artifactId') }}</dt><dd class="mono">{{ detail.artifact_id || '—' }}</dd></div>
            <div class="dd__field"><dt>{{ t('view.delegations.detail.field.tenant') }}</dt><dd class="mono">{{ detail.tenant_id || '—' }}</dd></div>
            <div class="dd__field"><dt>{{ t('view.delegations.detail.field.usage') }}</dt><dd class="mono">{{ usageLabel(detail.usage_json) }}</dd></div>
            <div class="dd__field"><dt>{{ t('view.delegations.detail.field.cost') }}</dt><dd class="mono">{{ costLabel(detail) }}</dd></div>
            <div class="dd__field dd__field--wide"><dt>{{ t('view.delegations.detail.field.traceId') }}</dt><dd class="mono">{{ detail.trace_id || detail.delegation_id }}</dd></div>
            <div v-if="detail.dag_id" class="dd__field dd__field--wide"><dt>{{ t('view.delegations.detail.dag.id') }}</dt><dd class="mono">{{ detail.dag_id }}<span v-if="detail.node_id"> / {{ detail.node_id }}</span></dd></div>
            <div class="dd__field"><dt>{{ t('view.delegations.detail.field.created') }}</dt><dd class="muted">{{ detail.created || '—' }}</dd></div>
            <div class="dd__field"><dt>{{ t('view.delegations.detail.field.updated') }}</dt><dd class="muted">{{ detail.updated || '—' }}</dd></div>
          </dl>
        </section>

        <!-- Approval actions (only while pending approval) -->
        <section v-if="detail.approval_state === 'pending'" class="dd__section dd-actions">
          <button class="btn-primary" type="button" :disabled="!!actionBusy" @click="doApprove">
            <AppIcon name="check" :size="14" />
            <span>{{ actionBusy === 'approve' ? t('view.delegations.action.approving') : t('view.delegations.action.approve') }}</span>
          </button>
          <button class="btn-danger" type="button" :disabled="!!actionBusy" @click="doReject">
            <AppIcon name="x" :size="14" />
            <span>{{ actionBusy === 'reject' ? t('view.delegations.action.rejecting') : t('view.delegations.action.reject') }}</span>
          </button>
        </section>

        <!-- Authorization chain (root → current) -->
        <section class="dd__section">
          <h4 class="dd__h">{{ t('view.delegations.detail.section.chain') }}</h4>
          <ol class="dd-chain">
            <li v-for="(node, i) in chain" :key="node.delegation_id" class="dd-chain__node">
              <div class="dd-chain__marker" :class="{ 'is-current': i === chain.length - 1 }"></div>
              <div class="dd-chain__body">
                <div class="dd-chain__route">
                  {{ node.delegator }} → {{ node.delegatee_app }}<span v-if="node.delegatee_subagent" class="muted">/{{ node.delegatee_subagent }}</span>
                  <span class="dd-chain__tag muted">{{ i === 0 ? t('view.delegations.detail.chain.root') : (i === chain.length - 1 ? t('view.delegations.detail.chain.current') : '') }}</span>
                </div>
                <div class="dd-chain__task muted">{{ node.task || '—' }}</div>
                <div class="dd-chain__meta">
                  <Badge :tone="statusTone(node.status)">{{ statusLabel(node.status) }}</Badge>
                  <span class="dd-chain__scopes muted">{{ scopesLabel(node.scopes) }}</span>
                </div>
              </div>
            </li>
          </ol>
        </section>

        <!-- Delegation DAG (multi-step) -->
        <section v-if="detail.dag_id" class="dd__section">
          <h4 class="dd__h">{{ t('view.delegations.detail.section.dag') }}</h4>
          <EmptyState
            v-if="dagError"
            icon="alert-triangle"
            tone="fail"
            :title="t('view.delegations.detail.dag.failedLoad')"
            :description="dagError"
          />
          <ol v-else class="dd-dag">
            <li v-for="n in dagNodes" :key="n.delegation_id" class="dd-dag__row">
              <span class="dd-dag__node mono">{{ n.node_id }}</span>
              <span class="dd-dag__route muted">{{ n.delegator }} → {{ n.delegatee_app }}</span>
              <Badge :tone="statusTone(n.status)">{{ statusLabel(n.status) }}</Badge>
              <span v-if="depsLabel(n.depends_on)" class="dd-dag__dep muted">← {{ depsLabel(n.depends_on) }}</span>
            </li>
          </ol>
        </section>

        <!-- Lifecycle events -->
        <section class="dd__section">
          <h4 class="dd__h">{{ t('view.delegations.detail.section.events') }}</h4>
          <EmptyState
            v-if="eventsError"
            icon="alert-triangle"
            tone="fail"
            :title="t('view.delegations.detail.events.failedLoad')"
            :description="eventsError"
          />
          <EmptyState
            v-else-if="!events.length"
            icon="clock"
            :title="t('view.delegations.detail.events.empty')"
          />
          <ol v-else class="dd-events">
            <li v-for="(e, i) in events" :key="i" class="dd-events__row">
              <span class="dd-events__kind">{{ e.kind }}</span>
              <Badge :tone="statusTone(e.status)">{{ e.status }}</Badge>
              <span class="dd-events__agent muted">{{ e.agent || '—' }}</span>
            </li>
          </ol>
        </section>
      </div>
    </DetailDrawer>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue';
import { useApiStore } from '../stores/api.js';
import { useI18n } from '../i18n';
import { useToast } from '../composables/useToast.js';
import { useConfirm } from '../composables/useConfirm.js';
import ListPageLayout from '../components/ListPageLayout.vue';
import AppIcon from '../components/AppIcon.vue';
import Card from '../components/Card.vue';
import Badge from '../components/Badge.vue';
import Skeleton from '../components/Skeleton.vue';
import EmptyState from '../components/EmptyState.vue';
import DetailDrawer from '../components/DetailDrawer.vue';

const api = useApiStore();
const { t } = useI18n();
const toast = useToast();
const { showConfirm } = useConfirm();

// ── List state ────────────────────────────────────────────────────
const loading = ref(false);
const errors = ref({ list: null });
const rows = ref([]);

async function loadList() {
  loading.value = true;
  errors.value = { list: null };
  try {
    const data = await api.get('/api/engine/delegations?limit=100');
    rows.value = data.delegations || [];
  } catch (err) {
    rows.value = [];
    errors.value = { list: (err && err.message) || t('view.delegations.list.failedLoad') };
  } finally {
    loading.value = false;
  }
}

// ── DAG create state (inline panel, POST /api/engine/delegate-dag) ──
const showCreate = ref(false);
const createBusy = ref(false);
const dagForm = ref({
  delegator: 'dashboard',
  workdir: '',
  nodes: [{ node_id: '', delegatee_app: '', task: '', scopes: '', depends_on: '' }],
});

function toggleCreate() {
  showCreate.value = !showCreate.value;
}

function addNode() {
  dagForm.value.nodes.push({
    node_id: '', delegatee_app: '', task: '', scopes: '', depends_on: '',
  });
}

function removeNode(i) {
  if (dagForm.value.nodes.length <= 1) return;
  dagForm.value.nodes.splice(i, 1);
}

function csvList(raw) {
  return String(raw || '')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
}

async function submitDag() {
  if (createBusy.value) return;
  const nodes = dagForm.value.nodes.map((n) => ({
    node_id: String(n.node_id || '').trim(),
    delegatee_app: String(n.delegatee_app || '').trim(),
    task: n.task,
    scopes: csvList(n.scopes),
    depends_on: csvList(n.depends_on),
  }));
  if (nodes.some((n) => !n.node_id || !n.delegatee_app)) {
    toast.error(t('view.delegations.create.invalid'));
    return;
  }
  createBusy.value = true;
  try {
    const resp = await api.post('/api/engine/delegate-dag', {
      delegator: dagForm.value.delegator || 'dashboard',
      workdir: String(dagForm.value.workdir || '').trim(),
      nodes,
    });
    if (resp && resp.status === 'duplicate') {
      toast.success(t('view.delegations.create.duplicate'));
    } else if (resp && resp.status === 'pending_approval') {
      toast.success(t('view.delegations.create.pending'));
    } else {
      toast.success(t('view.delegations.create.success'));
    }
    showCreate.value = false;
    dagForm.value = {
      delegator: dagForm.value.delegator,
      workdir: '',
      nodes: [{ node_id: '', delegatee_app: '', task: '', scopes: '', depends_on: '' }],
    };
    await loadList();
  } catch (err) {
    toast.error((err && err.message) || t('view.delegations.create.failed'));
  } finally {
    createBusy.value = false;
  }
}

// ── Detail drawer state ───────────────────────────────────────────
const showDetail = ref(false);
const detailLoading = ref(false);
const detailError = ref('');
const detail = ref(null);
const chain = ref([]);
const events = ref([]);
const eventsError = ref('');
const dagNodes = ref([]);
const dagError = ref('');

async function openDetail(d) {
  showDetail.value = true;
  detailLoading.value = true;
  detailError.value = '';
  detail.value = null;
  chain.value = [];
  events.value = [];
  eventsError.value = '';
  const traceId = d.trace_id || d.delegation_id;
  try {
    const data = await api.get(`/api/engine/delegations/${encodeURIComponent(d.delegation_id)}`);
    detail.value = data.delegation || d;
    // cost_usd 是 API 现算值、放在响应顶层（不属于账本行）——并入详情对象展示。
    if (detail.value && data.cost_usd !== undefined) {
      detail.value = { ...detail.value, cost_usd: data.cost_usd };
    }
    chain.value = data.chain || [];
  } catch (err) {
    detailError.value = (err && err.message) || t('view.delegations.detail.failedLoad');
  } finally {
    detailLoading.value = false;
  }
  // Lifecycle events are best-effort: a delegation that has not been
  // dispatched records no run_events (endpoint answers 404) — that is a
  // normal empty state, not an error.
  try {
    const runData = await api.get(`/api/runs/${encodeURIComponent(traceId)}`);
    events.value = (runData && runData.data && runData.data.events) || [];
  } catch (err) {
    if (err && err.status === 404) {
      events.value = [];
    } else {
      eventsError.value = (err && err.message) || t('view.delegations.detail.events.failedLoad');
    }
  }
  // DAG nodes — only when this delegation belongs to a multi-step DAG.
  dagNodes.value = [];
  dagError.value = '';
  const dagId = (detail.value && detail.value.dag_id) || d.dag_id || '';
  if (dagId) {
    try {
      const dagData = await api.get(`/api/engine/delegate-dags/${encodeURIComponent(dagId)}`);
      dagNodes.value = (dagData && dagData.nodes) || [];
    } catch (err) {
      dagError.value = (err && err.message) || t('view.delegations.detail.dag.failedLoad');
    }
  }
}

function closeDetail() {
  showDetail.value = false;
  detail.value = null;
  chain.value = [];
  events.value = [];
  eventsError.value = '';
  dagNodes.value = [];
  dagError.value = '';
}

// ── Approval actions (pending → approved / rejected) ──────────────
const actionBusy = ref('');

async function doApprove() {
  if (!detail.value) return;
  actionBusy.value = 'approve';
  try {
    await api.post(`/api/engine/delegate/${encodeURIComponent(detail.value.delegation_id)}/approve`);
    toast.success(t('view.delegations.action.approveSuccess'));
    await openDetail(detail.value);
    await loadList();
  } catch (err) {
    toast.error((err && err.message) || t('view.delegations.action.failed'));
  } finally {
    actionBusy.value = '';
  }
}

async function doReject() {
  if (!detail.value) return;
  const ok = await showConfirm({
    message: t('view.delegations.action.confirmReject'),
    tone: 'danger',
  });
  if (!ok) return;
  actionBusy.value = 'reject';
  try {
    await api.post(`/api/engine/delegate/${encodeURIComponent(detail.value.delegation_id)}/reject`);
    toast.success(t('view.delegations.action.rejectSuccess'));
    await openDetail(detail.value);
    await loadList();
  } catch (err) {
    toast.error((err && err.message) || t('view.delegations.action.failed'));
  } finally {
    actionBusy.value = '';
  }
}

// ── Formatters ────────────────────────────────────────────────────
function shortId(id) {
  const s = String(id || '');
  return s.length > 12 ? `${s.slice(0, 12)}…` : s;
}

function depsLabel(dependsOn) {
  let arr = dependsOn;
  if (typeof dependsOn === 'string') {
    try { arr = JSON.parse(dependsOn || '[]'); } catch { arr = []; }
  }
  if (!Array.isArray(arr) || !arr.length) return '';
  return arr.join(', ');
}

function scopesLabel(scopes) {
  let arr = scopes;
  if (typeof scopes === 'string') {
    try { arr = JSON.parse(scopes || '[]'); } catch { arr = []; }
  }
  if (!Array.isArray(arr) || !arr.length) return '—';
  return arr.join(', ');
}

function usageLabel(raw) {
  if (!raw) return '—';
  let usage = raw;
  if (typeof raw === 'string') {
    try { usage = JSON.parse(raw); } catch { return '—'; }
  }
  if (!usage || typeof usage !== 'object') return '—';
  const pick = (...keys) => keys.map((k) => usage[k]).find((v) => v != null);
  const parts = [];
  const tokensIn = pick('prompt_tokens', 'input_tokens');
  const tokensOut = pick('completion_tokens', 'output_tokens');
  if (tokensIn != null) parts.push(`${tokensIn} in`);
  if (tokensOut != null) parts.push(`${tokensOut} out`);
  if (usage.total_tokens != null) parts.push(`${usage.total_tokens} total`);
  if (usage.model) parts.push(String(usage.model));
  return parts.length ? parts.join(' / ') : '—';
}

function costLabel(d) {
  if (!d) return '—';
  if (d.cost_usd == null) return t('view.delegations.detail.unpriced');
  return `$${Number(d.cost_usd).toFixed(6)}`;
}

function normalizeStatus(s) {
  return String(s || '').toLowerCase();
}

function statusLabel(s) {
  const n = normalizeStatus(s);
  const key = `view.delegations.status.${n}`;
  const label = t(key);
  return label === key ? t('view.delegations.status.unknown') : label;
}

function statusTone(s) {
  const n = normalizeStatus(s);
  if (n === 'completed') return 'success';
  if (n === 'failed') return 'fail';
  if (n === 'dispatched') return 'info';
  return 'neutral';
}

function approvalLabel(s) {
  const n = String(s || '').toLowerCase();
  const key = `view.delegations.approval.${n}`;
  const label = t(key);
  return label === key ? t('view.delegations.approval.unknown') : label;
}

function approvalTone(s) {
  const n = String(s || '').toLowerCase();
  if (n === 'approved') return 'success';
  if (n === 'pending') return 'info';
  return 'neutral';
}

const stats = ref(null);
// 治理记分牌（2026-12-16）：/delegations/stats 聚合；失败不阻断列表（stats 为辅助面）。
async function loadStats() {
  try {
    stats.value = await api.get('/api/engine/delegations/stats');
  } catch {
    stats.value = null;
  }
}

onMounted(() => {
  loadList();
  loadStats();
});
</script>

<style scoped>
/* 治理记分牌（2026-12-16）：4 格统计条，描边卡片风（无阴影，与列表页一致） */
.stats-strip {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: var(--sp-2);
  margin-bottom: var(--sp-4);
}
@media (max-width: 720px) {
  .stats-strip { grid-template-columns: repeat(2, 1fr); }
}
.stats-strip__item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: var(--sp-3) var(--sp-4);
  border: 1px solid var(--border);
  border-radius: var(--r-md);
  background: var(--bg2);
}
.stats-strip__label {
  font-size: var(--fs-xs);
  color: var(--text-faint);
  text-transform: uppercase;
  letter-spacing: .06em;
}
.stats-strip__value {
  font-size: 22px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: var(--text);
}
.stats-strip__value--ok { color: var(--success, #16a34a); }
.stats-strip__value--bad { color: var(--danger, #dc2626); }

.blk { display: flex; flex-direction: column; gap: var(--sp-2); }
.muted { color: var(--text-muted); }
.mono { font-family: var(--font-mono); font-size: var(--fs-xs); }

/* DAG create panel */
.dag-form__meta { display: flex; gap: var(--sp-4); margin-bottom: var(--sp-4); flex-wrap: wrap; }
.dag-form__hint { margin: 0 0 var(--sp-3); font-size: var(--fs-xs); }
.dag-form__label {
  display: flex; flex-direction: column; gap: var(--sp-1);
  font-size: var(--fs-xs); color: var(--text-muted); flex: 1; min-width: 220px;
}
.dag-form__node {
  display: flex; gap: var(--sp-2); margin-bottom: var(--sp-2);
  align-items: center; flex-wrap: wrap;
}
.dag-form__node .input { flex: 1; min-width: 120px; }
.dag-form__task { flex: 2 !important; min-width: 200px !important; }
.dag-form__actions { display: flex; gap: var(--sp-2); margin-top: var(--sp-4); align-items: center; }
.dag-form__spacer { flex: 1; }

.btn-ghost {
  display: inline-flex; align-items: center; gap: var(--sp-1);
  background: var(--surface-2); color: var(--text);
  border: 1px solid var(--border); border-radius: var(--r-md);
  padding: 7px var(--sp-3); font-size: var(--fs-sm); font-weight: 600;
  cursor: pointer; transition: opacity var(--motion) var(--ease);
}
.btn-ghost:hover { opacity: .9; }
.btn-ghost:disabled { opacity: .5; cursor: not-allowed; }
.icon-btn {
  display: grid; place-items: center;
  width: 28px; height: 28px;
  background: var(--surface-2); border: 1px solid var(--border);
  border-radius: var(--r-sm); color: var(--text-muted); cursor: pointer;
  transition: color var(--motion) var(--ease), border-color var(--motion) var(--ease);
}
.icon-btn:hover { color: var(--text); border-color: var(--border-strong); }

/* ── Delegation table ──────────────────────────────────────────── */
.dl-table {
  width: 100%;
  border: 1px solid var(--border-subtle);
  border-radius: var(--r-md);
  overflow: hidden;
}
.dl-table__head,
.dl-table__row {
  display: grid;
  grid-template-columns: 130px 1.3fr 1.5fr 1fr 120px 110px 70px;
  align-items: center;
  gap: var(--sp-2);
}
.dl-table__head {
  background: var(--surface-2);
  padding: var(--sp-2) var(--sp-3);
  border-bottom: 1px solid var(--border-strong);
}
.dl-table__th {
  font-size: var(--fs-xs);
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: .03em;
  color: var(--text-muted);
}
.dl-table__th--act { text-align: right; }
.dl-table__row {
  padding: var(--sp-3);
  border-bottom: 1px solid var(--border-subtle);
  transition: background var(--motion) var(--ease);
}
.dl-table__row:hover { background: var(--surface-2); }
.dl-table__row:last-child { border-bottom: none; }
.dl-table__td { min-width: 0; }
.dl-table__id { color: var(--text-faint); }
.dl-table__route { font-weight: 600; color: var(--text); font-size: var(--fs-sm); }
.dl-table__task {
  color: var(--text-muted); font-size: var(--fs-sm);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.dl-table__scopes {
  font-size: var(--fs-xs);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.dl-table__td--act { display: flex; gap: var(--sp-1); justify-content: flex-end; }

/* ── Detail drawer ─────────────────────────────────────────────── */
.dd { display: flex; flex-direction: column; gap: var(--sp-5); }
.dd__section { display: flex; flex-direction: column; gap: var(--sp-2); }
.dd__h { margin: 0; font-size: var(--fs-sm); font-weight: 700; color: var(--text); }
.dd__grid {
  display: grid; grid-template-columns: 1fr 1fr; gap: var(--sp-3);
  margin: 0;
}
.dd__field { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.dd__field--wide { grid-column: 1 / -1; }
.dd__field dt { font-size: var(--fs-xs); color: var(--text-muted); }
.dd__field dd { margin: 0; font-size: var(--fs-sm); color: var(--text); word-break: break-word; }

/* approval actions */
.dd-actions { flex-direction: row; gap: var(--sp-3); }
.btn-primary {
  display: inline-flex; align-items: center; gap: var(--sp-1);
  background: var(--brand); color: var(--brand-contrast);
  border: none; border-radius: var(--r-md);
  padding: 7px var(--sp-4); font-size: var(--fs-sm); font-weight: 600;
  cursor: pointer; transition: opacity var(--motion) var(--ease);
}
.btn-primary:hover { opacity: .9; }
.btn-primary:disabled { opacity: .5; cursor: not-allowed; }
.btn-danger {
  display: inline-flex; align-items: center; gap: var(--sp-1);
  background: var(--fail); color: var(--brand-contrast);
  border: none; border-radius: var(--r-md);
  padding: 7px var(--sp-4); font-size: var(--fs-sm); font-weight: 600;
  cursor: pointer; transition: opacity var(--motion) var(--ease);
}
.btn-danger:hover { opacity: .9; }
.btn-danger:disabled { opacity: .5; cursor: not-allowed; }

/* authorization chain */
.dd-chain { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
.dd-chain__node { display: flex; gap: var(--sp-3); position: relative; padding-bottom: var(--sp-4); }
.dd-chain__node:last-child { padding-bottom: 0; }
.dd-chain__node::before {
  content: ''; position: absolute; left: 5px; top: 14px; bottom: 0;
  width: 1px; background: var(--border);
}
.dd-chain__node:last-child::before { display: none; }
.dd-chain__marker {
  flex: none; width: 11px; height: 11px; margin-top: 4px;
  border-radius: 50%; background: var(--surface-2);
  border: 2px solid var(--border-strong);
}
.dd-chain__marker.is-current { border-color: var(--brand); background: var(--brand); }
.dd-chain__body { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.dd-chain__route { font-size: var(--fs-sm); font-weight: 600; color: var(--text); }
.dd-chain__tag { font-size: var(--fs-xs); margin-left: var(--sp-1); }
.dd-chain__task { font-size: var(--fs-xs); }
.dd-chain__meta { display: flex; align-items: center; gap: var(--sp-2); margin-top: 2px; }
.dd-chain__scopes { font-size: var(--fs-xs); }

/* lifecycle events */
.dd-events { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: var(--sp-2); }
.dd-events__row {
  display: flex; align-items: center; gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-3);
  background: var(--surface-2); border: 1px solid var(--border-subtle);
  border-radius: var(--r-sm);
}
.dd-events__kind { font-size: var(--fs-sm); font-weight: 600; color: var(--text); }
.dd-events__agent { font-size: var(--fs-xs); margin-left: auto; }

/* DAG */
.dl-dag-badge {
  display: inline-block; margin-left: var(--sp-1);
  font-size: var(--fs-xs); color: var(--brand);
  border: 1px solid var(--brand); border-radius: var(--r-sm);
  padding: 0 4px;
}
.dd-dag { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: var(--sp-2); }
.dd-dag__row {
  display: flex; align-items: center; gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-3);
  background: var(--surface-2); border: 1px solid var(--border-subtle);
  border-radius: var(--r-sm);
}
.dd-dag__node { color: var(--brand); font-weight: 600; }
.dd-dag__route { font-size: var(--fs-xs); }
.dd-dag__dep { font-size: var(--fs-xs); margin-left: auto; }

@media (max-width: 1100px) {
  .dl-table__head,
  .dl-table__row { grid-template-columns: 110px 1.3fr 1fr 110px 70px; }
  .dl-table__th:nth-child(4),
  .dl-table__td:nth-child(4),
  .dl-table__th:nth-child(3),
  .dl-table__td:nth-child(3) { display: none; }
}
@media (max-width: 640px) {
  .dl-table__head,
  .dl-table__row { grid-template-columns: 1.3fr 110px 70px; }
  .dl-table__th:nth-child(1),
  .dl-table__td:nth-child(1),
  .dl-table__th:nth-child(5),
  .dl-table__td:nth-child(5) { display: none; }
}
</style>
