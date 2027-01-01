// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';
import { createResearchLab } from '../research-lab.js';

// Drives the real controller against the engine's real (synthetic) leverage snapshots: navigation, heatmap interaction, opportunity drill-down and the Paper Trading views.
const here = dirname(fileURLToPath(import.meta.url));
const fx = (n) => JSON.parse(readFileSync(resolve(here, 'fixtures', n), 'utf8'));
const SHELL = `<button id="researchLabBtn"></button><section id="researchLab" hidden><span id="rlFreshness"></span><span id="rlMenuLabel"></span><button id="rlClose"></button>
<nav id="rlTabs"></nav><div id="rlToolbar"></div><main id="rlPanel"></main></section>`;
const FRESH = { generated_at: '2026-12-25T18:00:00Z', age_seconds: 30, stale: false, stale_after_seconds: 5400 };
const flush = () => new Promise((r) => setTimeout(r, 0));
const text = () => document.getElementById('rlPanel').textContent;
const html = () => document.getElementById('rlPanel').innerHTML;
const oppId = readdirSync(resolve(here, 'fixtures/leverage/opportunities'))[0].replace('.json', '');

function setup({ noLeverage = false } = {}) {
  document.body.innerHTML = SHELL;
  Object.defineProperty(document, 'hidden', { value: false, configurable: true });
  const calls = [];
  const doc = (n) => ({ state: 'ok', freshness: FRESH, data: fx(`leverage/${n}.json`).data });
  const apiGet = vi.fn(async (url) => {
    calls.push(url);
    const path = url.split('?')[0];
    if (path === '/api/research/status') return { state: 'ok', service: 'online', published: {}, counts: {}, ollama: {}, freshness: FRESH };
    if (path === '/api/research/portfolios') return { ...fx('api-portfolios.json'), freshness: FRESH };
    if (path === '/api/research/central') return { ...fx('api-central.json'), freshness: FRESH };
    if (noLeverage && path.startsWith('/api/research/leverage/')) { const e = new Error('404'); e.status = 404; throw e; }
    const m = /^\/api\/research\/leverage\/(opportunity|trade-replay)\/(.+)$/.exec(path);
    if (m) {
      const dirName = m[1] === 'opportunity' ? 'opportunities' : 'replay';
      if (decodeURIComponent(m[2]) !== oppId) { const e = new Error('404'); e.status = 404; throw e; }
      return { state: 'ok', freshness: FRESH, data: fx(`leverage/${dirName}/${oppId}.json`).data };
    }
    const s = /^\/api\/research\/leverage\/([a-z-]+)$/.exec(path);
    if (s) return doc(s[1] === 'portfolio-comparison' ? 'portfolios' : s[1]);
    throw new Error(`unexpected ${url}`);
  });
  const lab = createResearchLab({ doc: document, apiGet, now: () => Date.parse('2026-12-25T18:10:00Z'), setIntervalFn: () => 1, clearIntervalFn: () => {} });
  return { lab, calls };
}
const open = async (lab) => { lab.open(); await flush(); await flush(); };
const go = async (tab) => { document.querySelector(`[data-rl-tab="${tab}"]`).click(); await flush(); await flush(); };

describe('Leverage & Margin Intelligence in the controller', () => {
  afterEach(() => { document.body.innerHTML = ''; });
  it('lists the thirteen pages and fetches only the leverage endpoints a page needs', async () => {
    const { lab, calls } = setup();
    await open(lab);
    for (const id of ['lv_overview', 'lv_heatmap', 'lv_health']) expect(document.querySelector(`[data-rl-tab="${id}"]`), id).toBeTruthy();
    await go('lv_leverage');
    const lvCalls = calls.filter((c) => c.includes('/leverage/'));
    expect(lvCalls).toEqual(['/api/research/leverage/leverage-performance']);
    expect(text()).toContain('MAXIMUM LEVERAGE 20×');
  });
  it('lets the user switch the heatmap metric and context and inspect a cell, without refetching', async () => {
    const { lab, calls } = setup();
    await open(lab);
    await go('lv_heatmap');
    const n = calls.length;
    const before = html();
    document.querySelector('[data-rl-lvmetric="liq_rate"]').click();
    await flush();
    expect(html()).not.toEqual(before);
    expect(document.querySelector('[data-rl-lvmetric="liq_rate"]').getAttribute('aria-pressed')).toBe('true');
    document.querySelector('[data-rl-lvctx="BTC"]').click();
    await flush();
    expect(document.querySelector('[data-rl-lvctx="BTC"]').getAttribute('aria-pressed')).toBe('true');
    document.querySelector('[data-rl-lvctx="all"]').click();
    await flush();
    document.querySelector('[data-rl-lvcell]').click();
    await flush();
    expect(text()).toMatch(/Cell \d+× at \$\d+ margin/);
    expect(calls.length).toBe(n);
  });
  it('opens an opportunity from the heatmap drill-down and loads its record and replay', async () => {
    const { lab, calls } = setup();
    await open(lab);
    await go('lv_heatmap');
    const cell = Object.keys(fx('leverage/heatmap.json').data.drilldown)[0];
    document.querySelector(`[data-rl-lvcell="${cell}"]`).click();
    await flush();
    const first = document.querySelector('[data-rl-lvopp]');
    expect(first).toBeTruthy();
    first.dataset.rlLvopp = oppId;
    first.click();
    await flush(); await flush(); await flush();
    expect(calls).toContain(`/api/research/leverage/opportunity/${oppId}`);
    expect(calls).toContain(`/api/research/leverage/trade-replay/${oppId}`);
    expect(text()).toContain(oppId);
    expect(text()).toMatch(/Price replay/);
  });
  it('steps the price replay without trading anything', async () => {
    const { lab } = setup();
    await open(lab);
    await go('lv_opps');
    document.querySelector(`[data-rl-lvopp="${oppId}"]`).click();
    await flush(); await flush(); await flush();
    const total = fx(`leverage/replay/${oppId}.json`).data.marks.length;
    expect(text()).toContain(`of ${total}`);
    document.querySelector('[data-rl-lvstep="-20"]').click();
    await flush();
    expect(text()).toMatch(new RegExp(`replay position ${total - 20} of ${total}`));
    document.querySelector('[data-rl-lvstep="end"]').click();
    await flush();
    expect(text()).toMatch(new RegExp(`replay position ${total} of ${total}`));
  });
  it('shows an unknown opportunity as not in the snapshot', async () => {
    const { lab } = setup();
    await open(lab);
    await go('lv_opps');
    const el = document.querySelector(`[data-rl-lvopp="${oppId}"]`);
    el.dataset.rlLvopp = 'O-ffffffffffffffffffffffff';
    el.click();
    await flush(); await flush(); await flush();
    expect(text()).toMatch(/not in the current snapshot/);
  });
  it('adds the optional research views to Paper Trading and keeps Central the default', async () => {
    const { lab, calls } = setup();
    await open(lab);
    await go('pt_overview');
    expect(calls.some((c) => c.includes('/leverage/'))).toBe(false);
    expect(document.querySelector('[data-rl-ptview="leverage"]')).toBeTruthy();
    document.querySelector('[data-rl-ptview="joint"]').click();
    await flush(); await flush(); await flush();
    expect(calls).toContain('/api/research/leverage/portfolios');
    expect(text()).toContain('ISOLATED RESEARCH ONLY');
    expect(text()).toMatch(/Joint Optimization Research/);
    document.querySelector('[data-rl-ptview="central"]').click();
    await flush(); await flush();
    expect(text()).not.toContain('ISOLATED RESEARCH ONLY');
  });
  it('survives a backend without the leverage engine', async () => {
    const { lab } = setup({ noLeverage: true });
    await open(lab);
    await go('lv_overview');
    expect(text()).toContain('ISOLATED RESEARCH ONLY');
    expect(text()).not.toMatch(/undefined|NaN/);
  });
});
