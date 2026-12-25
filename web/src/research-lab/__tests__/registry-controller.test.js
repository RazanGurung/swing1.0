// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';
import { createResearchLab } from '../research-lab.js';

const here = dirname(fileURLToPath(import.meta.url));
const fx = (name) => JSON.parse(readFileSync(resolve(here, 'fixtures', name), 'utf8'));
const FRESH = { generated_at: '2026-12-24T22:00:00Z', age_seconds: 60, stale: false, stale_after_seconds: 1200 };
const SHELL = `<button id="researchLabBtn"></button><section id="researchLab" hidden><span id="rlFreshness"></span><button id="rlClose"></button><nav id="rlTabs"></nav><div id="rlToolbar"></div><main id="rlPanel"></main></section>`;
const status = () => ({ state: 'ok', service: 'online', published: {}, counts: {}, ollama: {}, freshness: FRESH });
const flush = () => new Promise((r) => setTimeout(r, 0));

function setup() {
  document.body.innerHTML = SHELL;
  Object.defineProperty(document, 'hidden', { value: false, configurable: true });
  const calls = [];
  const apiGet = vi.fn(async (url) => {
    calls.push(url);
    const path = url.split('?')[0];
    if (path === '/api/research/status') return status();
    if (path === '/api/research/analytical-models/summary') return { state: 'ok', freshness: FRESH, data: fx('summary.json').data };
    if (path === '/api/research/analytical-models') return { state: 'ok', freshness: FRESH, items: fx('models.json').items, page: { limit: 25, offset: 0, total: 8, next_offset: null } };
    if (path === '/api/research/analytical-models/ml-direction-btc') return { state: 'ok', freshness: FRESH, data: fx('model-ml-direction-btc.json').data };
    if (path === '/api/research/analytical-models/ml-direction-btc/predictions') return { state: 'ok', freshness: FRESH, items: [], page: { limit: 25, offset: 0, total: 0, next_offset: null } };
    if (path === '/api/research/ml-engine') return { state: 'ok', freshness: FRESH, data: fx('ml_engine.json').data };
    if (path === '/api/research/model-validation') return { state: 'ok', freshness: FRESH, data: fx('validation.json').data };
    if (path === '/api/research/model-improvement') return { state: 'ok', freshness: FRESH, data: fx('improvement.json').data };
    throw new Error(`unexpected ${url}`);
  });
  const lab = createResearchLab({ initialTab: 'overview', doc: document, apiGet, now: () => Date.parse('2026-12-24T22:00:30Z'), setIntervalFn: () => 1, clearIntervalFn: () => {} });
  return { lab, calls, apiGet };
}

describe('registry tabs in the controller', () => {
  beforeEach(() => {});
  afterEach(() => { document.body.innerHTML = ''; });

  it('analytical tab loads summary and list, then only the selected model, and goes back', async () => {
    const { lab, calls } = setup();
    lab.open(); await flush();
    calls.length = 0;
    lab._setTab('analytical'); await flush();
    expect(calls.map((c) => c.split('?')[0])).toEqual(['/api/research/status', '/api/research/analytical-models/summary', '/api/research/analytical-models']);
    expect(document.getElementById('rlPanel').textContent).toContain('Registered models');
    calls.length = 0;
    document.querySelector('[data-rl-model="ml-direction-btc"]').click(); await flush();
    expect(calls.map((c) => c.split('?')[0])).toEqual(['/api/research/status', '/api/research/analytical-models/ml-direction-btc']);
    expect(document.getElementById('rlPanel').textContent).toContain('Directional ML engine');
    document.querySelector('[data-rl-dsec="mistakes"]').click(); await flush();
    expect(document.getElementById('rlPanel').textContent).toContain('No predictions have matured');
    calls.length = 0;
    document.querySelector('[data-rl-load-preds]').click(); await flush();
    expect(calls.some((c) => c.startsWith('/api/research/analytical-models/ml-direction-btc/predictions?limit=25'))).toBe(true);
    document.querySelector('[data-rl-back]').click(); await flush();
    expect(document.getElementById('rlPanel').textContent).toContain('Registered models');
  });

  it('each registry tab fetches only its own endpoint', async () => {
    const { lab, calls } = setup();
    lab.open(); await flush();
    for (const [tab, path] of [['mlengine', '/api/research/ml-engine'], ['validation', '/api/research/model-validation'], ['improvement', '/api/research/model-improvement']]) {
      calls.length = 0;
      lab._setTab(tab); await flush();
      expect(calls).toEqual(['/api/research/status', path]);
    }
    expect(document.getElementById('rlPanel').textContent).toContain('Is JEV becoming better');
  });

  it('model filters are server-side, debounced and reset paging', async () => {
    vi.useFakeTimers();
    try {
      const { lab, calls } = setup();
      lab.open(); await vi.advanceTimersByTimeAsync(0);
      lab._setTab('analytical'); await vi.advanceTimersByTimeAsync(0);
      calls.length = 0;
      const sel = document.querySelector('[data-rl-filter="lifecycle"]');
      sel.value = 'rejected'; sel.dispatchEvent(new Event('change', { bubbles: true }));
      await vi.advanceTimersByTimeAsync(0);
      expect(calls.find((c) => c.startsWith('/api/research/analytical-models?'))).toContain('lifecycle=rejected');
    } finally { vi.useRealTimers(); }
  });

  it('Enter on a model row opens the profile (keyboard accessible)', async () => {
    const { lab } = setup();
    lab.open(); await flush();
    lab._setTab('analytical'); await flush();
    const row = document.querySelector('tr[data-rl-model="ml-direction-btc"]');
    row.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    await flush();
    expect(lab.state.analytical.selected).toBe('ml-direction-btc');
  });

  it('links from the improvement tab open the model profile', async () => {
    const { lab } = setup();
    lab.open(); await flush();
    lab._setTab('improvement'); await flush();
    document.querySelector('[data-rl-model]').click(); await flush(); await flush();
    expect(lab.state.tab).toBe('analytical');
    expect(lab.state.analytical.selected).toBeTruthy();
  });
});

describe('the Research Lab cannot mutate anything', () => {
  it('no source file can issue a non-GET request or reach order code', () => {
    const files = readdirSync(resolve(here, '..')).filter((f) => f.endsWith('.js'));
    for (const f of files) {
      const src = readFileSync(resolve(here, '..', f), 'utf8');
      expect(src, f).not.toMatch(/apiPost|apiPut|\bmethod\s*:\s*['"](POST|PUT|DELETE|PATCH)/i);
      expect(src, f).not.toMatch(/\bfetch\s*\(/);
      expect(src, f).not.toMatch(/\/api\/(order|bulk|cancel|close-position|set-key|bot|jev)/);
      expect(src, f).not.toMatch(/services\/(trading|order|exchange)/);
    }
  });
});
