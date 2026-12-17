// Tests for Delegations.vue — delegation chain read-only trace view.
//
// The payloads mirror the real endpoints:
//   GET /api/engine/delegations?limit=100  → {status, delegations[], count}
//   GET /api/engine/delegations/{id}       → {delegation, chain[]}
//   GET /api/runs/{trace_id}               → {status, data:{events[]}} (404 when none)
// Every row is a delegation_ledger row: scopes/depends_on are JSON strings
// (the ledger stores json.dumps), created/updated are ISO-ish text columns.

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import Delegations from '../views/Delegations.vue';

// Mock the confirm dialog composable so reject flows can be driven deterministically.
const { mockShowConfirm } = vi.hoisted(() => ({ mockShowConfirm: vi.fn() }));
vi.mock('../composables/useConfirm.js', () => ({
  useConfirm: () => ({ showConfirm: mockShowConfirm }),
}));

const mountOptions = {
  global: {
    stubs: {
      PageHeader: { template: '<slot />' },
    },
  },
};

function producerRow(overrides = {}) {
  return {
    delegation_id: 'd-1',
    parent_delegation_id: '',
    delegator: 'zcode',
    delegatee_app: 'kilo',
    delegatee_subagent: 'default',
    task: 'audit backends',
    scopes: '["read"]',
    approval_state: 'not_required',
    status: 'completed',
    artifact_id: 'abc123def456',
    artifact_owner: 'kilo',
    trace_id: 'd-1',
    timeout: 300,
    depends_on: '[]',
    workdir: '',
    created: '2026-11-30 10:00:00',
    updated: '2026-11-30 10:00:01',
    ...overrides,
  };
}

describe('Delegations.vue', () => {
  let originalFetch;

  beforeEach(() => {
    setActivePinia(createPinia());
    originalFetch = global.fetch;
    global.__VITEST__ = true;
    if (typeof window !== 'undefined') window.__VITEST__ = true;
    mockShowConfirm.mockReset();
    mockShowConfirm.mockResolvedValue(true);
  });

  afterEach(() => {
    global.fetch = originalFetch;
    delete global.__VITEST__;
    if (typeof window !== 'undefined') delete window.__VITEST__;
  });

  function mockFetch(routes, statusByUrl = {}) {
    const calls = [];
    global.fetch = vi.fn((url, init) => {
      const u = String(url);
      calls.push({
        url: u,
        method: (init && init.method) || 'GET',
        body: (init && init.body) || null,
      });
      const body = routes[u] ?? {};
      const status = statusByUrl[u] ?? 200;
      return Promise.resolve({
        ok: status >= 200 && status < 300,
        status,
        json: () => Promise.resolve(body),
        text: () => Promise.resolve(JSON.stringify(body)),
      });
    });
    return calls;
  }

  function defaultRoutes(overrides = {}) {
    return {
      '/api/engine/delegations?limit=100': { status: 'ok', delegations: [], count: 0 },
      '/api/engine/delegations/stats': {
        total: 0, completed: 0, failed: 0, dispatched: 0, pending_approval: 0, by_status: {},
      },
      ...overrides,
    };
  }

  async function mountView() {
    const wrapper = mount(Delegations, mountOptions);
    await flushPromises();
    await flushPromises();
    return wrapper;
  }

  it('renders the delegations-view root element', async () => {
    mockFetch(defaultRoutes());
    const wrapper = await mountView();
    expect(wrapper.find('.delegations-view').exists()).toBe(true);
    wrapper.unmount();
  });

  it('renders the governance stats strip from /delegations/stats', async () => {
    mockFetch(defaultRoutes({
      '/api/engine/delegations/stats': {
        total: 9, completed: 3, failed: 6, dispatched: 0, pending_approval: 0, by_status: {},
      },
    }));
    const wrapper = await mountView();
    const strip = wrapper.find('[data-testid="delegation-stats"]');
    expect(strip.exists()).toBe(true);
    const text = strip.text();
    expect(text).toContain('9');
    expect(text).toContain('3');
    expect(text).toContain('6');
    wrapper.unmount();
  });

  it('shows empty state when there are no delegations', async () => {
    mockFetch(defaultRoutes());
    const wrapper = await mountView();
    expect(wrapper.text()).toContain('No delegations yet');
    wrapper.unmount();
  });

  it('renders delegation rows when the list endpoint returns data', async () => {
    mockFetch(defaultRoutes({
      '/api/engine/delegations?limit=100': {
        status: 'ok',
        delegations: [
          producerRow(),
          producerRow({ delegation_id: 'd-2', delegatee_app: 'cline', task: 'review PR', status: 'dispatched' }),
        ],
        count: 2,
      },
    }));
    const wrapper = await mountView();
    const rows = wrapper.findAll('.dl-table__row');
    expect(rows.length).toBe(2);
    expect(wrapper.text()).toContain('kilo');
    expect(wrapper.text()).toContain('cline');
    expect(wrapper.text()).toContain('audit backends');
    wrapper.unmount();
  });

  it('parses the JSON-string scopes the ledger stores', async () => {
    mockFetch(defaultRoutes({
      '/api/engine/delegations?limit=100': {
        status: 'ok',
        delegations: [producerRow({ scopes: '["read","write"]' })],
        count: 1,
      },
    }));
    const wrapper = await mountView();
    expect(wrapper.find('.dl-table__scopes').text()).toBe('read, write');
    wrapper.unmount();
  });

  it('shows empty scopes as a dash', async () => {
    mockFetch(defaultRoutes({
      '/api/engine/delegations?limit=100': {
        status: 'ok',
        delegations: [producerRow({ scopes: '[]' })],
        count: 1,
      },
    }));
    const wrapper = await mountView();
    expect(wrapper.find('.dl-table__scopes').text()).toBe('—');
    wrapper.unmount();
  });

  it('renders status and approval badges', async () => {
    mockFetch(defaultRoutes({
      '/api/engine/delegations?limit=100': {
        status: 'ok',
        delegations: [
          producerRow({ delegation_id: 'd-1', status: 'completed', approval_state: 'not_required' }),
          producerRow({ delegation_id: 'd-2', status: 'failed', approval_state: 'pending' }),
        ],
        count: 2,
      },
    }));
    const wrapper = await mountView();
    const badges = wrapper.findAll('.badge');
    const texts = badges.map((b) => b.text());
    expect(texts).toContain('Completed');
    expect(texts).toContain('Failed');
    expect(texts).toContain('Pending');
    wrapper.unmount();
  });

  it('opens the detail drawer and requests the chain and the run timeline', async () => {
    const calls = mockFetch(defaultRoutes({
      '/api/engine/delegations?limit=100': {
        status: 'ok', delegations: [producerRow()], count: 1,
      },
      '/api/engine/delegations/d-1': {
        delegation: producerRow(),
        chain: [
          producerRow({ delegation_id: 'd-0', task: 'parent-task', parent_delegation_id: '' }),
          producerRow({ delegation_id: 'd-1', parent_delegation_id: 'd-0' }),
        ],
      },
      '/api/runs/d-1': {
        status: 'ok',
        data: { events: [{ kind: 'dispatched', status: 'dispatched', agent: 'kilo' }] },
      },
    }));
    const wrapper = await mountView();
    await wrapper.find('button[aria-label="Chain"]').trigger('click');
    await flushPromises();
    await flushPromises();
    const chainCall = calls.find((c) => c.url === '/api/engine/delegations/d-1');
    const runCall = calls.find((c) => c.url === '/api/runs/d-1');
    expect(chainCall).toBeTruthy();
    expect(runCall).toBeTruthy();
    wrapper.unmount();
  });

  it('renders the authorization chain from root to current', async () => {
    mockFetch(defaultRoutes({
      '/api/engine/delegations?limit=100': {
        status: 'ok', delegations: [producerRow()], count: 1,
      },
      '/api/engine/delegations/d-1': {
        delegation: producerRow(),
        chain: [
          producerRow({ delegation_id: 'd-0', task: 'parent-task' }),
          producerRow({ delegation_id: 'd-1', parent_delegation_id: 'd-0' }),
        ],
      },
      '/api/runs/d-1': { status: 'ok', data: { events: [] } },
    }));
    const wrapper = await mountView();
    await wrapper.find('button[aria-label="Chain"]').trigger('click');
    await flushPromises();
    await flushPromises();
    // DetailDrawer teleports to document.body — query outside the wrapper subtree.
    const nodes = document.querySelectorAll('.dd-chain__node');
    expect(nodes.length).toBe(2);
    expect(document.body.textContent).toContain('parent-task');
    wrapper.unmount();
  });

  it('shows tenant and usage tokens in the detail panel', async () => {
    mockFetch(defaultRoutes({
      '/api/engine/delegations?limit=100': {
        status: 'ok', delegations: [producerRow()], count: 1,
      },
      '/api/engine/delegations/d-1': {
        delegation: producerRow({
          tenant_id: 'tenant-a',
          usage_json: '{"prompt_tokens": 100, "completion_tokens": 23, "total_tokens": 123, "model": "m1"}',
        }),
        chain: [producerRow()],
        cost_usd: 0.000146,
      },
      '/api/runs/d-1': { status: 'ok', data: { events: [] } },
    }));
    const wrapper = await mountView();
    await wrapper.find('button[aria-label="Chain"]').trigger('click');
    await flushPromises();
    await flushPromises();
    const text = document.body.textContent;
    expect(text).toContain('tenant-a');
    expect(text).toContain('100 in / 23 out / 123 total / m1');
    expect(text).toContain('$0.000146');
    wrapper.unmount();
  });

  it('creates a delegation DAG from the inline panel', async () => {
    const calls = mockFetch(defaultRoutes({
      '/api/engine/delegations?limit=100': {
        status: 'ok', delegations: [], count: 0,
      },
      '/api/engine/delegate-dag': {
        status: 'pending_approval', dag_id: 'dag-new', node_ids: ['plan'],
      },
    }));
    const wrapper = await mountView();
    const openBtn = wrapper.findAll('button').find(
      (b) => b.text().includes('New DAG') || b.text().includes('新建 DAG'),
    );
    expect(openBtn).toBeTruthy();
    await openBtn.trigger('click');
    await flushPromises();
    const inputs = wrapper.findAll('.dag-form__node .input');
    await inputs[0].setValue('plan');
    await inputs[1].setValue('kilo');
    await inputs[2].setValue('plan the work');
    await inputs[3].setValue('read');
    await inputs[4].setValue('audit');
    const submitBtn = wrapper.findAll('button').find(
      (b) => b.text().includes('Submit DAG') || b.text().includes('提交 DAG'),
    );
    expect(submitBtn).toBeTruthy();
    await submitBtn.trigger('click');
    await flushPromises();
    await flushPromises();
    const call = calls.find((c) => c.url === '/api/engine/delegate-dag' && c.method === 'POST');
    expect(call).toBeTruthy();
    const payload = JSON.parse(call.body);
    expect(payload.delegator).toBe('dashboard');
    expect(payload.nodes).toHaveLength(1);
    expect(payload.nodes[0]).toMatchObject({
      node_id: 'plan',
      delegatee_app: 'kilo',
      task: 'plan the work',
      scopes: ['read'],
      depends_on: ['audit'],
    });
    wrapper.unmount();
  });

  it('treats a 404 run timeline as an empty event list, not an error', async () => {
    mockFetch(
      defaultRoutes({
        '/api/engine/delegations?limit=100': {
          status: 'ok', delegations: [producerRow()], count: 1,
        },
        '/api/engine/delegations/d-1': { delegation: producerRow(), chain: [producerRow()] },
      }),
      { '/api/runs/d-1': 404 },
    );
    const wrapper = await mountView();
    await wrapper.find('button[aria-label="Chain"]').trigger('click');
    await flushPromises();
    await flushPromises();
    // DetailDrawer teleports to document.body — query outside the wrapper subtree.
    expect(document.body.textContent).toContain('No lifecycle events recorded');
    expect(document.body.textContent).not.toContain('Failed to load events');
    wrapper.unmount();
  });

  it('does not crash when the list endpoint fails', async () => {
    global.fetch = vi.fn(() => Promise.resolve({
      ok: false, status: 500,
      json: () => Promise.resolve({}),
      text: () => Promise.resolve(''),
    }));
    const wrapper = await mountView();
    expect(wrapper.find('.delegations-view').exists()).toBe(true);
    expect(wrapper.text()).toContain('Failed to load delegations');
    wrapper.unmount();
  });

  // ── Approval actions (pending → approved / rejected) ─────────────

  function pendingRoutes() {
    const pendingRow = producerRow({ delegation_id: 'd-pending', approval_state: 'pending', status: 'compiled' });
    return defaultRoutes({
      '/api/engine/delegations?limit=100': { status: 'ok', delegations: [pendingRow], count: 1 },
      '/api/engine/delegations/d-pending': { delegation: pendingRow, chain: [pendingRow] },
      '/api/runs/d-pending': { status: 'ok', data: { events: [] } },
      '/api/engine/delegate/d-pending/approve': { status: 'ok', delegation_id: 'd-pending' },
      '/api/engine/delegate/d-pending/reject': { status: 'rejected', delegation_id: 'd-pending' },
    });
  }

  async function openPendingDetail(wrapper) {
    await wrapper.find('button[aria-label="Chain"]').trigger('click');
    await flushPromises();
    await flushPromises();
  }

  it('shows approve/reject buttons only while pending approval', async () => {
    mockFetch(pendingRoutes());
    const wrapper = await mountView();
    await openPendingDetail(wrapper);
    const actions = document.querySelector('.dd-actions');
    expect(actions).toBeTruthy();
    expect(actions.textContent).toContain('Approve');
    expect(actions.textContent).toContain('Reject');
    wrapper.unmount();
  });

  it('hides approval actions for non-pending delegations', async () => {
    mockFetch(defaultRoutes({
      '/api/engine/delegations?limit=100': { status: 'ok', delegations: [producerRow()], count: 1 },
      '/api/engine/delegations/d-1': { delegation: producerRow(), chain: [producerRow()] },
      '/api/runs/d-1': { status: 'ok', data: { events: [] } },
    }));
    const wrapper = await mountView();
    await wrapper.find('button[aria-label="Chain"]').trigger('click');
    await flushPromises();
    await flushPromises();
    expect(document.querySelector('.dd-actions')).toBeNull();
    wrapper.unmount();
  });

  it('calls the approve endpoint on approve', async () => {
    const calls = mockFetch(pendingRoutes());
    const wrapper = await mountView();
    await openPendingDetail(wrapper);
    const approveBtn = [...document.querySelectorAll('.dd-actions button')].find((b) => b.textContent.includes('Approve'));
    await approveBtn.click();
    await flushPromises();
    const approveCall = calls.find((c) => c.url === '/api/engine/delegate/d-pending/approve');
    expect(approveCall).toBeTruthy();
    expect(approveCall.method).toBe('POST');
    wrapper.unmount();
  });

  it('calls the reject endpoint only after confirm', async () => {
    const calls = mockFetch(pendingRoutes());
    const wrapper = await mountView();
    await openPendingDetail(wrapper);
    const rejectBtn = [...document.querySelectorAll('.dd-actions button')].find((b) => b.textContent.includes('Reject'));
    await rejectBtn.click();
    await flushPromises();
    expect(mockShowConfirm).toHaveBeenCalled();
    const rejectCall = calls.find((c) => c.url === '/api/engine/delegate/d-pending/reject');
    expect(rejectCall).toBeTruthy();
    wrapper.unmount();
  });

  it('does not call reject when the confirm is cancelled', async () => {
    mockShowConfirm.mockResolvedValue(false);
    const calls = mockFetch(pendingRoutes());
    const wrapper = await mountView();
    await openPendingDetail(wrapper);
    const rejectBtn = [...document.querySelectorAll('.dd-actions button')].find((b) => b.textContent.includes('Reject'));
    await rejectBtn.click();
    await flushPromises();
    expect(mockShowConfirm).toHaveBeenCalled();
    expect(calls.find((c) => c.url === '/api/engine/delegate/d-pending/reject')).toBeFalsy();
    wrapper.unmount();
  });

  // ── DAG display (multi-step delegations) ─────────────────────────

  function dagRoutes() {
    const planRow = producerRow({ delegation_id: 'd-plan', node_id: 'plan', dag_id: 'dag-1', status: 'completed' });
    const execRow = producerRow({
      delegation_id: 'd-exec', node_id: 'exec', dag_id: 'dag-1',
      status: 'completed', depends_on: '["plan"]',
    });
    return defaultRoutes({
      '/api/engine/delegations?limit=100': { status: 'ok', delegations: [planRow, execRow], count: 2 },
      '/api/engine/delegations/d-plan': { delegation: planRow, chain: [planRow] },
      '/api/runs/d-plan': { status: 'ok', data: { events: [] } },
      '/api/engine/delegate-dags/dag-1': { status: 'ok', dag_id: 'dag-1', nodes: [planRow, execRow] },
    });
  }

  it('shows a DAG badge for delegations that belong to a DAG', async () => {
    mockFetch(dagRoutes());
    const wrapper = await mountView();
    const badges = wrapper.findAll('.dl-dag-badge');
    expect(badges.length).toBe(2);
    expect(badges[0].text()).toContain('DAG:plan');
    wrapper.unmount();
  });

  it('loads and renders DAG nodes in the detail drawer', async () => {
    const calls = mockFetch(dagRoutes());
    const wrapper = await mountView();
    await wrapper.findAll('button[aria-label="Chain"]')[0].trigger('click');
    await flushPromises();
    await flushPromises();
    expect(calls.find((c) => c.url === '/api/engine/delegate-dags/dag-1')).toBeTruthy();
    const rows = document.querySelectorAll('.dd-dag__row');
    expect(rows.length).toBe(2);
    expect(document.body.textContent).toContain('plan');
    wrapper.unmount();
  });

  it('does not request DAG nodes for single delegations', async () => {
    const calls = mockFetch(defaultRoutes({
      '/api/engine/delegations?limit=100': { status: 'ok', delegations: [producerRow()], count: 1 },
      '/api/engine/delegations/d-1': { delegation: producerRow(), chain: [producerRow()] },
      '/api/runs/d-1': { status: 'ok', data: { events: [] } },
    }));
    const wrapper = await mountView();
    await wrapper.find('button[aria-label="Chain"]').trigger('click');
    await flushPromises();
    await flushPromises();
    expect(calls.find((c) => c.url.includes('/delegate-dags/'))).toBeFalsy();
    wrapper.unmount();
  });
});
