// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';
import { createResearchLab } from '../research-lab.js';

// Drives the real controller against the engine's real (synthetic) Fusion snapshots: navigation, detail loading, and the Paper Trading selector.
const here = dirname(fileURLToPath(import.meta.url));
const fx = (n) => JSON.parse(readFileSync(resolve(here, 'fixtures', n), 'utf8'));
const SHELL = `<button id="researchLabBtn"></button><section id="researchLab" hidden><span id="rlFreshness"></span><span id="rlMenuLabel"></span><button id="rlClose"></button>
<nav id="rlTabs"></nav><div id="rlToolbar"></div><main id="rlPanel"></main></section>`;
const FRESH = { generated_at: '2026-12-25T18:00:00Z', age_seconds: 30, stale: false, stale_after_seconds: 2700 };
const flush = () => new Promise((r) => setTimeout(r, 0));
const text = () => document.getElementById('rlPanel').textContent;
const first = (d) => readdirSync(resolve(here, 'fixtures/fusion', d))[0];

function setup({ noFusion = false } = {}) {
  document.body.innerHTML = SHELL;
  Object.defineProperty(document, 'hidden', { value: false, configurable: true });
  const calls = [];
  const doc = (n) => ({ state: 'ok', freshness: FRESH, data: fx(`fusion/${n}.json`).data });
  const apiGet = vi.fn(async (url) => {
    calls.push(url);
    const path = url.split('?')[0];
    if (path === '/api/research/status') return { state: 'ok', service: 'online', published: {}, counts: {}, ollama: {}, freshness: FRESH };
    if (path === '/api/research/portfolios') return { ...fx('api-portfolios.json'), freshness: FRESH };
    if (path === '/api/research/central') return { ...fx('api-central.json'), freshness: FRESH };
    if (noFusion && path.startsWith('/api/research/fusion/')) { const e = new Error('404'); e.status = 404; throw e; }
    const m = /^\/api\/research\/fusion\/(decision|trade)\/(.+)$/.exec(path);
    if (m) {
      const dir = m[1] === 'decision' ? 'decisions' : 'trades';
      if (decodeURIComponent(m[2]) + '.json' !== first(dir)) { const e = new Error('404'); e.status = 404; throw e; }
      return { state: 'ok', freshness: FRESH, data: fx(`fusion/${dir}/${first(dir)}`).data };
    }
    const s = /^\/api\/research\/fusion\/([a-z]+)$/.exec(path);
    if (s) return doc({ contributions: 'contributions', verification: 'verification' }[s[1]] || s[1]);
    throw new Error(`unexpected ${url}`);
  });
  const lab = createResearchLab({ doc: document, apiGet, now: () => Date.parse('2026-12-25T18:10:00Z'), setIntervalFn: () => 1, clearIntervalFn: () => {} });
  return { lab, calls };
}
const open = async (lab) => { lab.open(); await flush(); await flush(); };
const go = async (tab) => { document.querySelector(`[data-rl-tab="${tab}"]`).click(); await flush(); await flush(); };

describe('Central Decision Fusion in the controller', () => {
  afterEach(() => { document.body.innerHTML = ''; });
  it('lists the twelve pages and fetches only the fusion endpoints a page needs', async () => {
    const { lab, calls } = setup();
    await open(lab);
    expect([...document.querySelectorAll('[data-rl-tab^="fu_"]')].length).toBe(12);
    calls.length = 0;
    await go('fu_overview');
    expect(calls.sort()).toEqual(['/api/research/fusion/overview', '/api/research/fusion/status', '/api/research/status']);
    expect(text()).toContain('AUTONOMOUS PAPER TRADING ONLY / NO REAL FUNDS / NO CONTROL OVER EXISTING CENTRAL');
  });
  it('opens a decision record and a trade replay on demand', async () => {
    const { lab, calls } = setup();
    await open(lab);
    await go('fu_decisions');
    document.querySelector(`[data-rl-fudec="${first('decisions').replace('.json', '')}"]`).click(); await flush(); await flush(); await flush();
    expect(calls.some((c) => c.startsWith('/api/research/fusion/decision/D-'))).toBe(true);
    expect(text()).toContain('The 22 pipeline stages');
    await go('fu_trades');
    const id = first('trades').replace('.json', '');
    document.querySelector(`[data-rl-futrade="${id}"]`).click();
    await flush(); await flush(); await flush();
    expect(text()).toContain('Counterfactuals');
  });
  it('switches the Paper Trading page between JEV Central Brain (default), Original Central and the comparison', async () => {
    const { lab, calls } = setup();
    await open(lab);
    calls.length = 0;
    await go('pt_positions');
    expect(calls.some((c) => c.startsWith('/api/research/fusion/positions'))).toBe(true);
    expect(text()).toContain('AUTONOMOUS PAPER TRADING ONLY');
    document.querySelector('[data-rl-ptview="central"]').click(); await flush(); await flush();
    expect(text()).toContain('Open simulated positions');
    document.querySelector('[data-rl-ptview="fusion"]').click(); await flush(); await flush();
    expect(text()).toContain('AUTONOMOUS PAPER TRADING ONLY');
    document.querySelector('[data-rl-ptview="compare"]').click(); await flush(); await flush();
    expect(text()).toContain('Central versus Fusion');
    document.querySelector('[data-rl-ptview="central"]').click(); await flush(); await flush();
    expect(text()).toContain('Open simulated positions');
    expect(text()).not.toContain('AUTONOMOUS PAPER TRADING ONLY');
  });
  it('shows an older backend without the fusion API as unavailable instead of breaking', async () => {
    const { lab } = setup({ noFusion: true });
    await open(lab);
    await go('fu_health');
    expect(text()).toContain('AUTONOMOUS PAPER TRADING ONLY');
    expect(text()).toContain('not available on the running server build');
    document.querySelector('[data-rl-tab="pt_overview"]').click(); await flush(); await flush();
    document.querySelector('[data-rl-ptview="fusion"]').click(); await flush(); await flush();
    expect(text()).toContain('Original Central');
    expect(text()).toContain('not available on the running server build');
  });
});
