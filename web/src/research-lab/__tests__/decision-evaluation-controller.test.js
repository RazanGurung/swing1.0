// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';
import { createResearchLab } from '../research-lab.js';

// Drives the real controller against the engine's real (synthetic) decision evaluation snapshots: navigation, matrix filtering and the decision drill-down.
const here = dirname(fileURLToPath(import.meta.url));
const fx = (n) => JSON.parse(readFileSync(resolve(here, 'fixtures', 'decision-evaluation', n), 'utf8'));
const SHELL = `<button id="researchLabBtn"></button><section id="researchLab" hidden><span id="rlFreshness"></span><span id="rlMenuLabel"></span><button id="rlClose"></button>
<nav id="rlTabs"></nav><div id="rlToolbar"></div><main id="rlPanel"></main></section>`;
const FRESH = { generated_at: '2026-12-25T18:00:00Z', age_seconds: 30, stale: false, stale_after_seconds: 10800 };
const flush = () => new Promise((r) => setTimeout(r, 0));
const text = () => document.getElementById('rlPanel').textContent;
const html = () => document.getElementById('rlPanel').innerHTML;
const known = new Set(readdirSync(resolve(here, 'fixtures/decision-evaluation/detail')).map((f) => f.replace('.json', '')));
const decisions = fx('decisions.json').data.items;
const withDetail = decisions.find((r) => known.has(r.review_id) && r.action === 'NO_TRADE');

function setup({ missing = false } = {}) {
  document.body.innerHTML = SHELL;
  Object.defineProperty(document, 'hidden', { value: false, configurable: true });
  const calls = [];
  const apiGet = vi.fn(async (url) => {
    calls.push(url);
    const path = url.split('?')[0];
    if (path === '/api/research/status') return { state: 'ok', service: 'online', published: {}, counts: {}, ollama: {}, freshness: FRESH };
    if (path === '/api/research/portfolios') return { state: 'ok', freshness: FRESH, data: {} };
    if (path === '/api/research/central') return { state: 'ok', freshness: FRESH, data: {} };
    if (missing && path.startsWith('/api/research/decision-evaluation/')) { const e = new Error('404'); e.status = 404; throw e; }
    const d = /^\/api\/research\/decision-evaluation\/detail\/(.+)$/.exec(path);
    if (d) {
      const key = decodeURIComponent(d[1]);
      if (!known.has(key)) { const e = new Error('404'); e.status = 404; throw e; }
      return { state: 'ok', freshness: FRESH, data: fx(`detail/${key}.json`).data };
    }
    const s = /^\/api\/research\/decision-evaluation\/([a-z-]+)$/.exec(path);
    if (s) return { state: 'ok', freshness: FRESH, data: fx(`${s[1]}.json`).data };
    throw new Error(`unexpected ${url}`);
  });
  const lab = createResearchLab({ doc: document, apiGet, now: () => Date.parse('2026-12-25T18:10:00Z'), setIntervalFn: () => 1, clearIntervalFn: () => {} });
  return { lab, calls };
}
const open = async (lab) => { lab.open(); await flush(); await flush(); };
const go = async (tab) => { document.querySelector(`[data-rl-tab="${tab}"]`).click(); await flush(); await flush(); };

describe('Decision Evaluation in the controller', () => {
  afterEach(() => { document.body.innerHTML = ''; });
  it('lists the four pages and fetches only the evaluation endpoints a page needs', async () => {
    const { lab, calls } = setup();
    await open(lab);
    for (const id of ['de_overview', 'de_abstention', 'de_learning', 'de_verify']) expect(document.querySelector(`[data-rl-tab="${id}"]`), id).toBeTruthy();
    await go('de_abstention');
    expect(calls.filter((c) => c.includes('/decision-evaluation/')).sort()).toEqual(['/api/research/decision-evaluation/abstentions', '/api/research/decision-evaluation/thresholds']);
    expect(text()).toContain('MAXIMUM LEVERAGE 20×');
  });
  it('filters the decision list by an outcome-matrix cell without refetching, and clears it', async () => {
    const { lab, calls } = setup();
    await open(lab);
    await go('de_overview');
    const n = calls.length;
    const total = document.querySelectorAll('[data-rl-dereview]').length;
    const cell = document.querySelector('[data-rl-dematrix]');
    cell.click();
    await flush();
    const filtered = document.querySelectorAll('[data-rl-dereview]').length;
    expect(filtered).toBeGreaterThan(0);
    expect(filtered).toBeLessThan(total);
    expect(document.querySelector(`[data-rl-dematrix="${cell.dataset.rlDematrix}"]`).getAttribute('aria-pressed')).toBe('true');
    document.querySelector('.rl-chipbtn[data-rl-dematrix=""]').click();
    await flush();
    expect(document.querySelectorAll('[data-rl-dereview]').length).toBe(total);
    expect(calls.length).toBe(n);
  });
  it('opens one decision on demand and shows why it was rejected', async () => {
    const { lab, calls } = setup();
    await open(lab);
    await go('de_overview');
    expect(calls.some((c) => c.includes('/decision-evaluation/detail/'))).toBe(false);
    document.querySelector(`[data-rl-dereview="${withDetail.review_id}"]`).click();
    await flush(); await flush();
    expect(calls.filter((c) => c.includes('/decision-evaluation/detail/'))).toEqual([`/api/research/decision-evaluation/detail/${withDetail.review_id}`]);
    expect(text()).toContain('Why it did not trade');
    expect(text()).toContain('Alternatives used');
  });
  it('reports a decision that is not in the current snapshot instead of inventing one', async () => {
    const { lab } = setup();
    await open(lab);
    await go('de_overview');
    const row = decisions.find((r) => !known.has(r.review_id));
    if (!row) return;
    document.querySelector(`[data-rl-dereview="${row.review_id}"]`).click();
    await flush(); await flush();
    expect(text()).toContain('not in the current snapshot');
  });
  it('shows an unpublished engine as unpublished, not as zero', async () => {
    const { lab } = setup({ missing: true });
    await open(lab);
    await go('de_verify');
    expect(text()).not.toMatch(/undefined|NaN|\[object/);
    expect(text()).toMatch(/not published|unavailable/i);
  });
});
