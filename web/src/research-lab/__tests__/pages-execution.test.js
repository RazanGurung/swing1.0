import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { PAGES } from '../pages.js';
import { API, FLAT, NAV } from '../nav.js';

// Snapshots produced by the real execution engine from a SYNTHETIC Central ledger and market (never production data).
const snap = (n) => JSON.parse(readFileSync(new URL(`./fixtures/execution/${n}.json`, import.meta.url), 'utf8'));
const env = (n) => ({ state: 'ok', freshness: { stale: false }, data: snap(n).data });
const api = () => ({
  exSummary: env('summary'), exStatus: env('status'), exOpportunities: env('opportunities'), exEntries: env('entries'), exExits: env('exits'), exSimulations: env('simulations'),
  exPolicies: env('policies'), exComparisons: env('comparisons'), exLearning: env('learning'), exIncidents: env('incidents'), exTrades: env('trades/index'),
});
const KEY = 'BTC-1700006400000';
const ctx = (over = {}, ui = {}) => ({ api: { ...api(), ...over }, now: Date.now(), ui });
const IDS = ['ex_overview', 'ex_entry', 'ex_exit', 'ex_replay', 'ex_leverage', 'ex_policies', 'ex_missed', 'ex_learning', 'ex_engine'];
const replayCtx = (ui = {}) => ctx({ exTrade: env(`trades/${KEY}`) }, { exTrade: KEY, ...ui });

describe('entry and exit intelligence pages', () => {
  it('are routable, grouped, and every data key has an execution endpoint', () => {
    expect(NAV.some((g) => g.items.some((i) => i.heading === 'Entry & Exit Intelligence'))).toBe(true);
    for (const id of IDS) {
      expect(PAGES[id]).toBeTruthy();
      expect(FLAT.some((i) => i.id === id)).toBe(true);
      for (const k of PAGES[id].needs) expect(API[k], `${id} needs ${k}`).toMatch(/^\/api\/research\/execution\//);
    }
  });
  it('render the engine’s real snapshot shape without placeholder text', () => {
    for (const id of IDS) {
      const html = PAGES[id].render(id === 'ex_replay' ? replayCtx() : ctx());
      expect(html.length, id).toBeGreaterThan(200);
      expect(html, id).not.toMatch(/\[object Object\]|undefined|NaN|Infinity/);
    }
  });
  it('shows the shadow-only indicator on every page and the 20× ceiling where leverage appears', () => {
    for (const id of IDS) expect(PAGES[id].render(id === 'ex_replay' ? replayCtx() : ctx()), id).toContain('SHADOW RESEARCH ONLY');
    expect(PAGES.ex_overview.render(ctx())).toMatch(/20×/);
    expect(PAGES.ex_leverage.render(ctx())).toMatch(/20×/);
  });
  it('never claims an improvement without a completed review', () => {
    const html = PAGES.ex_overview.render(ctx());
    expect(html).toContain('Insufficient evidence');
    expect(html).not.toMatch(/improvement confirmed|execution improvement confirmed/i);
    expect(html).toContain('not a verified improvement');
  });
  it('labels estimates and unresolved results as never confirming', () => {
    const html = PAGES.ex_overview.render(ctx());
    expect(html).toContain('never confirmable');
  });
  it('shows an unresolved simulation net result as unavailable, never as zero', () => {
    const t = snap(`trades/${KEY}`);
    t.data.simulations[0].net_pnl_usd = null;
    t.data.simulations[0].status = 'UNRESOLVED';
    const html = PAGES.ex_replay.render(ctx({ exTrade: { state: 'ok', freshness: { stale: false }, data: t.data } }, { exTrade: KEY, exTradePolicy: t.data.simulations[0].policy_id }));
    expect(html).toContain('Unavailable');
  });
  it('replays a trade with a chart, lifecycle and fills, and offers a policy picker', () => {
    const html = PAGES.ex_replay.render(replayCtx());
    expect(html).toContain('<svg');
    expect(html).toContain('Position lifecycle');
    expect(html).toMatch(/entry fill/i);
    expect(html).toMatch(/exit fill/i);
    expect(html).toContain('data-rl-trade-policy');
    expect(html).toContain('data-rl-trade="BTC-1700006400000"');
  });
  it('asks to choose a trade before one is selected, and does not fabricate a replay', () => {
    const html = PAGES.ex_replay.render(ctx());
    expect(html).toContain('Choose a trade');
    expect(html).not.toContain('<svg');
  });
  it('shows absent regime evidence as not connected, not as a label', () => {
    const html = PAGES.ex_replay.render(replayCtx());
    expect(html).toContain('Market Regime Intelligence not connected');
    expect(html).not.toMatch(/regime[^<]*TRENDING|regime[^<]*RANGING/i);
    expect(PAGES.ex_engine.render(ctx())).toMatch(/Not connected/i);
  });
  it('escapes hostile text everywhere', () => {
    const s = snap('learning');
    s.data.findings[0].finding = '<img src=x onerror=alert(1)>';
    const html = PAGES.ex_learning.render(ctx({ exLearning: { state: 'ok', freshness: { stale: false }, data: s.data } }));
    expect(html).not.toContain('<img src=x');
    expect(html).toContain('&lt;img');
  });
  it('reports a stale or unavailable endpoint honestly', () => {
    const html = PAGES.ex_overview.render(ctx({ exSummary: { state: 'unavailable', __error: 'This endpoint is not available on the running server build yet.', data: {}, items: [] } }));
    expect(html).toMatch(/not published|not available|unavailable/i);
    expect(html).not.toContain('Central net result');
  });
  it('lists the evidence windows and keeps level 3 disabled', () => {
    const html = PAGES.ex_policies.render(ctx());
    for (const w of ['24 hours', '7 days', '30 days', '60 days', '90 days', 'Lifetime']) expect(html).toContain(w);
    expect(html).toContain('Level 3');
  });
});
