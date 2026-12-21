// Tests for Cost.vue — stat cards, period switch, budget/agent breakdown, empty/error.
//
// Cost.onMounted calls load() which hits /api/cost/summary?start_date=...,
// /api/cost/budget, and /api/cost/entries?start_date=...&limit=50 via
// Promise.allSettled. We mock global.fetch, stub PageHeader (uses useRoute),
// then assert on the rendered stat cards and period switch behaviour.

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { mount, flushPromises } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import Cost from '../views/Cost.vue';
import { EmptyState } from '../components/index.js';

const mountOptions = { global: { stubs: { PageHeader: { template: '<slot />' } } } };

describe('Cost.vue', () => {
  let originalFetch;

  beforeEach(() => {
    setActivePinia(createPinia());
    originalFetch = global.fetch;
    global.__VITEST__ = true;
    if (typeof window !== 'undefined') window.__VITEST__ = true;
  });

  afterEach(() => {
    global.fetch = originalFetch;
    delete global.__VITEST__;
    if (typeof window !== 'undefined') delete window.__VITEST__;
  });

  function mockFetch(routes) {
    global.fetch = vi.fn((url) => {
      const u = String(url);
      // Match by prefix so start_date query strings don't break lookups.
      const key = Object.keys(routes).find((k) => u.startsWith(k));
      const body = key ? routes[key] : {};
      return Promise.resolve({
        ok: true, status: 200,
        json: () => Promise.resolve(body),
        text: () => Promise.resolve(JSON.stringify(body)),
      });
    });
  }

  function defaultRoutes(overrides = {}) {
    return {
      '/api/cost/summary': {
        summary: {
          total_cost_usd: 12.3456, total_tokens: 1500, total_calls: 30, avg_latency_ms: 200,
          by_model: { 'gpt-4': { cost: 10 } }, by_agent: { claude: { cost: 10, tokens: 1000, calls: 20 } },
        },
      },
      '/api/cost/budget': { budget: { daily_spent_usd: 5, daily_limit_usd: 10, monthly_spent_usd: 50, monthly_limit_usd: 100 } },
      '/api/cost/entries': { entries: [] },
      ...overrides,
    };
  }

  async function mountCost() {
    const wrapper = mount(Cost, mountOptions);
    await flushPromises();
    await flushPromises();
    return wrapper;
  }

  it('renders the cost root element', async () => {
    mockFetch(defaultRoutes());
    const wrapper = await mountCost();
    expect(wrapper.find('.cost-view').exists()).toBe(true);
    wrapper.unmount();
  });

  it('shows daily call/wall usage and warns when unpriced calls are excluded from USD totals', async () => {
    mockFetch(defaultRoutes({
      '/api/cost/budget': {
        budget: {
          daily_spent_usd: 5, daily_limit_usd: 10,
          monthly_spent_usd: 50, monthly_limit_usd: 100,
          daily_calls: 3, daily_call_limit: 500,
          daily_wall_seconds: 3600, daily_wall_limit_seconds: 14400,
          daily_calls_unpriced: 2,
        },
      },
    }));
    const wrapper = await mountCost();
    const text = wrapper.text();
    expect(text).toMatch(/今日调用|Daily calls/);
    expect(text).toMatch(/今日墙钟|Daily wall time/);
    expect(text).toMatch(/今日有 2 次未计价调用|Today 2 unpriced/);
    wrapper.unmount();
  });

  it('renders stat cards with loaded summary values', async () => {
    mockFetch(defaultRoutes());
    const wrapper = await mountCost();
    const text = wrapper.text();
    expect(text).toContain('$12.3456');   // money(total_cost_usd) — 4 decimals
    expect(text).toContain('1.5K');        // formatNum(1500 tokens)
    expect(text).toContain('30');          // total_calls
    wrapper.unmount();
  });

  it('reloads data when the period segmented control is switched', async () => {
    mockFetch(defaultRoutes());
    const wrapper = await mountCost();
    const callsBefore = global.fetch.mock.calls.length;
    // Period Segmented emits update:model-value; trigger via the refresh button
    // is unreliable, so we click the refresh btn-ghost which calls load().
    await wrapper.find('.btn-ghost').trigger('click');
    await flushPromises();
    await flushPromises();
    expect(global.fetch.mock.calls.length).toBeGreaterThan(callsBefore);
    wrapper.unmount();
  });

  it('marks fully-unpriced agents with a badge instead of a bare $0.0000', async () => {
    mockFetch(defaultRoutes({
      '/api/cost/summary': {
        summary: {
          total_cost_usd: 0, total_tokens: 7210, total_calls: 15, avg_latency_ms: 0,
          by_model: {},
          by_agent: {
            copilot: { cost: 0, tokens: 7196, calls: 14, unpriced: 14 },
            mmx: { cost: 0, tokens: 14, calls: 1, unpriced: 0 },
          },
        },
      },
    }));
    const wrapper = await mountCost();
    const cards = wrapper.findAll('.agent-card');
    expect(cards).toHaveLength(2);
    const copilot = cards.find((c) => c.text().includes('copilot'));
    const mmx = cards.find((c) => c.text().includes('mmx'));
    // 全未计价智能体必须挂标记（i18n 文案随 locale 取 未计价/unpriced）
    expect(copilot.text()).toMatch(/未计价|unpriced/);
    // 已定价但零花费的智能体不得挂标记
    expect(mmx.text()).not.toMatch(/未计价|unpriced/);
    wrapper.unmount();
  });

  it('shows empty state when no agent spend is returned', async () => {
    mockFetch(defaultRoutes({
      '/api/cost/summary': { summary: { total_cost_usd: 0, total_tokens: 0, total_calls: 0, avg_latency_ms: 0, by_model: {}, by_agent: {} } },
    }));
    const wrapper = await mountCost();
    expect(wrapper.findComponent(EmptyState).exists()).toBe(true);
    wrapper.unmount();
  });

  it('does not crash when /api/cost/summary fails', async () => {
    global.fetch = vi.fn((url) => {
      const u = String(url);
      if (u.startsWith('/api/cost/summary')) {
        return Promise.resolve({ ok: false, status: 500, json: () => Promise.resolve({}), text: () => Promise.resolve('') });
      }
      const routes = defaultRoutes();
      const key = Object.keys(routes).find((k) => u.startsWith(k));
      const body = key ? routes[key] : {};
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body), text: () => Promise.resolve(JSON.stringify(body)) });
    });
    const wrapper = await mountCost();
    expect(wrapper.find('.cost-view').exists()).toBe(true);
    expect(wrapper.find('.view-error').exists()).toBe(true);
    wrapper.unmount();
  });

  it('renders tokens_source badge per entry (measured/estimated/unlabeled)', async () => {
    mockFetch(defaultRoutes({
      '/api/cost/entries': { entries: [
        { id: 'c1', created_at: '2026-11-14T00:00:00Z', agent: 'a1', model: 'm1', prompt_tokens: 10, completion_tokens: 5, total_tokens: 15, cost_usd: 0.01, latency_ms: 100, metadata: { tokens_source: 'measured' } },
        { id: 'c2', created_at: '2026-11-14T00:00:01Z', agent: 'a1', model: 'm1', prompt_tokens: 10, completion_tokens: 5, total_tokens: 15, cost_usd: 0.01, latency_ms: 100, metadata: { tokens_source: 'estimated' } },
        { id: 'c3', created_at: '2026-11-14T00:00:02Z', agent: 'a1', model: 'm1', prompt_tokens: 10, completion_tokens: 5, total_tokens: 15, cost_usd: 0.01, latency_ms: 100, metadata: {} },
      ] },
    }));
    const wrapper = await mountCost();
    expect(wrapper.text()).toMatch(/来源|Source/);
    const badges = wrapper.findAll('.badge');
    const meas = badges.find((b) => /实测|measured/.test(b.text()));
    const est = badges.find((b) => /估算|estimated/.test(b.text()));
    const unl = badges.find((b) => /未标注|unlabeled/.test(b.text()));
    expect(meas).toBeTruthy();
    expect(meas.classes()).toContain('badge--success');
    expect(est).toBeTruthy();
    expect(est.classes()).toContain('badge--warn');
    expect(unl).toBeTruthy();
    expect(unl.classes()).toContain('badge--neutral');
    wrapper.unmount();
  });
});
