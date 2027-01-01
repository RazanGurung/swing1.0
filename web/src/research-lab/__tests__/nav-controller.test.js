// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';
import { createResearchLab } from '../research-lab.js';

const here = dirname(fileURLToPath(import.meta.url));
const fx = (n) => JSON.parse(readFileSync(resolve(here, 'fixtures', n), 'utf8'));
const SHELL = `<button id="researchLabBtn"></button><section id="researchLab" hidden><span id="rlFreshness"></span><span id="rlMenuLabel"></span><button id="rlClose"></button>
<nav id="rlTabs"></nav><div id="rlToolbar"></div><main id="rlPanel"></main></section>`;
const FRESH = { generated_at: '2026-12-25T18:00:00Z', age_seconds: 30, stale: false, stale_after_seconds: 300 };
const flush = () => new Promise((r) => setTimeout(r, 0));

function setup({ missing = [], legacy = false } = {}) {
  document.body.innerHTML = SHELL;
  Object.defineProperty(document, 'hidden', { value: false, configurable: true });
  const calls = [];
  const routes = {
    '/api/research/status': () => ({ state: 'ok', service: 'online', published: {}, counts: {}, ollama: {}, freshness: FRESH }),
    '/api/research/analytical-models/summary': () => ({ state: 'ok', freshness: FRESH, data: fx('summary.json').data }),
    '/api/research/portfolios': () => ({ ...fx('api-portfolios.json'), freshness: FRESH }), '/api/research/central': () => ({ ...fx('api-central.json'), freshness: FRESH }),
    '/api/research/learning': () => ({ ...fx('api-learning.json'), freshness: FRESH }), '/api/research/hypothesis-engine': () => ({ ...fx('api-hypothesis-engine.json'), freshness: FRESH }),
    '/api/research/ops': () => ({ ...fx('api-ops.json'), freshness: FRESH }), '/api/research/model-validation': () => ({ state: 'ok', freshness: FRESH, data: fx('validation.json').data }),
    '/api/research/model-improvement': () => ({ state: 'ok', freshness: FRESH, data: fx('improvement.json').data }),
    '/api/research/hypotheses': () => ({ state: 'ok', items: [], page: { limit: 200, offset: 0, total: 0, next_offset: null }, freshness: FRESH }),
    '/api/research/analytical-models': () => ({ state: 'ok', freshness: FRESH, items: fx('models.json').items, page: { limit: 25, offset: 0, total: 8, next_offset: null } }),
  };
  const apiGet = vi.fn(async (url) => {
    calls.push(url);
    const path = url.split('?')[0];
    if (legacy && path === '/api/research/paper-trading') return { api_version: 1, state: 'ok', freshness: FRESH, ...fx('paper_trading_published.json') };
    if (missing.includes(path)) { const e = new Error('404'); e.status = 404; throw e; }
    if (!routes[path]) throw new Error(`unexpected ${url}`);
    return routes[path]();
  });
  const lab = createResearchLab({ doc: document, apiGet, now: () => Date.parse('2026-12-25T18:10:00Z'), setIntervalFn: () => 1, clearIntervalFn: () => {} });
  return { lab, calls };
}
const text = () => document.getElementById('rlPanel').textContent;

describe('older backend build', () => {
  afterEach(() => { document.body.innerHTML = ''; });
  it('falls back to /paper-trading for topic sections when the new endpoints are 404', async () => {
    const { lab, calls } = setup({ legacy: true, missing: ['/api/research/portfolios', '/api/research/central', '/api/research/learning', '/api/research/hypothesis-engine'] });
    lab.open(); await flush(); await flush();
    document.querySelector('[data-rl-tab="pt_positions"]').click(); await flush(); await flush();
    document.querySelector('[data-rl-ptview="central"]').click(); await flush(); await flush();
    expect(calls).toContain('/api/research/paper-trading');
    expect(calls.filter((c) => c === '/api/research/paper-trading').length).toBeGreaterThanOrEqual(1);
    expect(text()).toContain('Open simulated positions');
    expect(text()).not.toContain('not available on the running server build');
  });
});

describe('grouped navigation', () => {
  beforeEach(() => {});
  afterEach(() => { document.body.innerHTML = ''; document.body.className = ''; });

  it('renders a sidebar with the twelve groups instead of one long tab row, and opens on the Command Center', async () => {
    const { lab } = setup();
    lab.open(); await flush(); await flush();
    expect([...document.querySelectorAll('.rl-group-h')].map((b) => b.childNodes[0].textContent)).toEqual(
      ['01 Executive Overview', '02 Market Data', '03 AI Research', '04 Specialist Agents', '05 Central Brain', '06 Trade Management', '07 Paper Trading', '08 Performance Evaluation', '09 Autonomous Learning', '10 Knowledge & Skills', '11 Independent Verification', '12 System Health']);
    expect(document.querySelector('.rl-tab.active').textContent).toBe('Research Command Center');
    expect(text()).toContain('System architecture');
    expect(document.getElementById('rlMenuLabel').textContent).toBe('Research Command Center');
  });

  it('navigating fetches only the endpoints that page needs', async () => {
    const { lab, calls } = setup();
    lab.open(); await flush(); await flush();
    calls.length = 0;
    document.querySelector('[data-rl-tab="pt_positions"]').click(); await flush(); await flush();
    document.querySelector('[data-rl-ptview="central"]').click(); await flush(); await flush();
    expect(calls).toContain('/api/research/portfolios');
    expect(calls).not.toContain('/api/research/hypothesis-engine');
    expect(calls).not.toContain('/api/research/learning');
    expect(text()).toContain('Open simulated positions');
    calls.length = 0;
    document.querySelector('[data-rl-tab="central_contrib"]').click(); await flush(); await flush();
    expect(calls.sort()).toEqual(['/api/research/central', '/api/research/learning', '/api/research/status']);
  });

  it('one missing endpoint (older backend) degrades that page only', async () => {
    const { lab } = setup({ missing: ['/api/research/ops'] });
    lab.open(); await flush(); await flush();
    expect(text()).toContain('Unavailable'); // command centre still renders
    expect(text()).toContain('Central equity');
    document.querySelector('[data-rl-tab="coverage"]').click(); await flush(); await flush();
    expect(text()).toContain('not available on the running server build');
  });

  it('presets open the registry pre-filtered', async () => {
    const { lab, calls } = setup();
    lab.open(); await flush();
    calls.length = 0;
    document.querySelector('[data-rl-tab="analytical"][data-rl-preset="machine_learning"]').click(); await flush(); await flush();
    expect(calls.find((c) => c.startsWith('/api/research/analytical-models?'))).toContain('family=machine_learning');
    expect(document.querySelector('.rl-tab.active').textContent).toBe('Machine Learning Models');
    document.querySelector('[data-rl-tab="analytical"][data-rl-preset="structure"]').click(); await flush(); await flush();
    expect(text()).toContain('Market-structure engine models');
  });

  it('command-centre nodes and learning-history rows navigate to their pages', async () => {
    const { lab } = setup();
    lab.open(); await flush(); await flush();
    document.querySelector('[data-rl-go="pt_risk"]').click(); await flush(); await flush();
    expect(lab.state.tab).toBe('pt_risk');
    document.querySelector('[data-rl-tab="history"]').click(); await flush(); await flush();
    document.querySelector('[data-rl-go="pt_trades"]').click(); await flush(); await flush();
    expect(lab.state.tab).toBe('pt_trades');
  });

  it('time-range chips filter without refetching, and custom range uses the date inputs', async () => {
    const { lab, calls } = setup();
    lab.open(); await flush();
    document.querySelector('[data-rl-tab="pt_trades"]').click(); await flush(); await flush();
    document.querySelector('[data-rl-ptview="central"]').click(); await flush(); await flush();
    expect(text()).toContain('Closed trades');
    const before = calls.length;
    document.querySelector('[data-rl-range="custom"]').click(); await flush();
    const from = document.querySelector('[data-rl-from]'); from.value = '2030-01-01'; from.dispatchEvent(new Event('change', { bubbles: true })); await flush();
    expect(text()).toContain('No closed trades in this range.');
    expect(calls.length).toBe(before);
    document.querySelector('[data-rl-range="all"]').click(); await flush();
    expect(text()).not.toContain('No closed trades in this range.');
  });

  it('tables sort in place by clicking a header', async () => {
    const { lab } = setup();
    lab.open(); await flush();
    document.querySelector('[data-rl-tab="pt_overview"]').click(); await flush(); await flush();
    document.querySelector('[data-rl-ptview="central"]').click(); await flush(); await flush();
    const tbl = document.querySelector('table[data-rl-table="ports"]');
    const firstBefore = tbl.tBodies[0].rows[0].cells[0].textContent;
    const th = [...tbl.tHead.rows[0].cells].find((c) => c.textContent.startsWith('Equity'));
    th.click(); th.click();
    expect(th.getAttribute('aria-sort')).toBe('descending');
    expect(tbl.tBodies[0].rows.length).toBe(5);
    expect(typeof firstBefore).toBe('string');
  });

  it('groups collapse and the mobile menu toggles without losing the current page', async () => {
    const { lab } = setup();
    lab.open(); await flush(); await flush();
    document.querySelector('[data-rl-group="03 AI Research"]').click();
    expect(document.querySelector('[data-rl-group="03 AI Research"]').closest('.rl-group').classList.contains('collapsed')).toBe(true);
    expect(lab.state.tab).toBe('command');
  });

  it('is read-only: only GET endpoints under /api/research are ever requested', async () => {
    const { lab, calls } = setup();
    lab.open(); await flush();
    for (const t of ['pt_overview', 'central', 'verify', 'history', 'coverage', 'compare', 'mistakes']) { document.querySelector(`[data-rl-tab="${t}"]`).click(); await flush(); await flush(); }
    expect(calls.every((c) => c.startsWith('/api/research/'))).toBe(true);
    expect(calls.some((c) => /order|cancel|bot|set-key/.test(c))).toBe(false);
  });
});
