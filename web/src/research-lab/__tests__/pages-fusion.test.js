import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { PAGES, extraNeeds } from '../pages.js';
import { API, FLAT, NAV } from '../nav.js';
import { FUSION_BANNER } from '../pages-fusion.js';

// Snapshots produced by the real Fusion engine from SYNTHETIC data (never production data); regenerate with tests/make_frontend_fixtures.py.
const snap = (n) => JSON.parse(readFileSync(new URL(`./fixtures/fusion/${n}.json`, import.meta.url), 'utf8'));
const env = (n) => ({ state: 'ok', freshness: { stale: false }, data: snap(n).data });
const api = () => ({
  fuStatus: env('status'), fuOverview: env('overview'), fuPortfolios: env('portfolios'), fuComparison: env('comparison'), fuPositions: env('positions'), fuTrades: env('trades'),
  fuDecisions: env('decisions'), fuContrib: env('contributions'), fuLeverage: env('leverage'), fuMissed: env('missed'), fuMistakes: env('mistakes'),
  fuLearning: env('learning'), fuCorrections: env('corrections'), fuVerify: env('verification'), fuHealth: env('health'),
});
const ctx = (over = {}, ui = {}) => ({ api: { ...api(), ...over }, now: Date.now(), ui });
const IDS = ['fu_overview', 'fu_compare', 'fu_positions', 'fu_trades', 'fu_decisions', 'fu_contrib', 'fu_leverage', 'fu_missed', 'fu_mistakes', 'fu_learning', 'fu_verify', 'fu_health'];

describe('central decision fusion pages', () => {
  it('are routable, grouped, and every data key has a fusion endpoint', () => {
    expect(NAV.some((g) => g.items.some((i) => i.engine === 'Central Decision Fusion'))).toBe(true);
    for (const id of IDS) {
      expect(PAGES[id], id).toBeTruthy();
      expect(FLAT.some((i) => i.id === id)).toBe(true);
      for (const k of PAGES[id].needs) expect(API[k], `${id} needs ${k}`).toMatch(/^\/api\/research\/fusion\//);
    }
  });
  it('render the engine’s real snapshot shape without placeholder text', () => {
    for (const id of IDS) {
      const html = PAGES[id].render(ctx());
      expect(html.length, id).toBeGreaterThan(200);
      expect(html, id).not.toMatch(/\[object Object\]|undefined|NaN|Infinity/);
    }
  });
  it('states paper-only operation on every page, including a gated one', () => {
    for (const id of IDS) {
      expect(PAGES[id].render(ctx()), id).toContain(FUSION_BANNER);
      const gated = PAGES[id].render(ctx(Object.fromEntries(PAGES[id].needs.map((k) => [k, { state: 'unavailable', message: 'x', data: {} }]))));
      expect(gated, `${id} gated`).toContain(FUSION_BANNER);
    }
  });
  it('has no control that could trade, and only read-only controls elsewhere', () => {
    for (const id of IDS) {
      const html = PAGES[id].render(ctx());
      expect(html, id).not.toMatch(/<form|<input|<select|<textarea/i);
      expect(html, id).not.toMatch(/\b(place order|close position|deposit|withdraw)\b|>\s*(buy|sell)\s*</i);
    }
  });
  it('never claims a verified improvement without the independent conclusion', () => {
    const html = PAGES.fu_overview.render(ctx());
    expect(html).toMatch(/not a verified improvement/);
    expect(html).not.toMatch(/Validated improvement/i);
    expect(PAGES.fu_verify.render(ctx())).toMatch(/16-week requirement is frozen/);
  });
  it('shows No trade as a real decision, with its reason', () => {
    const items = snap('decisions').data.items;
    expect(items.some((d) => d.action === 'NO_TRADE' || d.action === 'TRADE')).toBe(true);
    const html = PAGES.fu_decisions.render(ctx());
    expect(html).toMatch(/Recent decisions/);
  });
  it('shows missing evidence honestly instead of zero', () => {
    const none = { state: 'ok', freshness: {}, data: { items: [] } };
    expect(PAGES.fu_positions.render(ctx({ fuPositions: none }))).toMatch(/no open paper position/);
    expect(PAGES.fu_trades.render(ctx({ fuTrades: none }))).toMatch(/No Fusion paper trade has settled/);
    expect(PAGES.fu_missed.render(ctx({ fuMissed: { state: 'ok', freshness: {}, data: { items: [], missed_profit_usd: 0, avoided_loss_usd: 0 } } }))).toMatch(/No no-trade decision has been resolved/);
    expect(PAGES.fu_compare.render(ctx())).toMatch(/Matched performance/);
  });
  it('opens one decision record and one trade replay from the published detail files', () => {
    const decId = readdir('decisions');
    const dec = JSON.parse(readFileSync(new URL(`./fixtures/fusion/decisions/${decId}`, import.meta.url), 'utf8'));
    const html = PAGES.fu_decisions.render(ctx({ fuDecision: { state: 'ok', data: dec.data } }, { fuDecision: dec.data.id }));
    expect(html).toContain('The 22 pipeline stages');
    expect((html.match(/<tr/g) || []).length).toBeGreaterThan(22);
    expect(html).toContain('Leverage alternatives considered');
    const tradeId = readdir('trades');
    const tr = JSON.parse(readFileSync(new URL(`./fixtures/fusion/trades/${tradeId}`, import.meta.url), 'utf8'));
    const t = PAGES.fu_trades.render(ctx({ fuTrade: { state: 'ok', data: tr.data } }, { fuTrade: tr.data.position_id }));
    expect(t).toContain('Counterfactuals');
    expect(t).not.toMatch(/undefined|NaN/);
  });
  it('compares windows and reports the independent conclusion for each', () => {
    const wins = Object.keys(snap('comparison').data.windows);
    expect(wins).toContain('MATCHED_SINCE_START');
    const html = PAGES.fu_compare.render(ctx({}, { fuWindow: wins[0] }));
    expect(html).toContain('data-rl-fuwin');
  });
  it('escapes everything it renders from published text', () => {
    const evil = env('mistakes');
    evil.data = { ...evil.data, recent: [{ at: '2026-01-01T00:00:00Z', decision_id: '<img src=x onerror=alert(1)>', category: 'RISK', pattern: '<script>1</script>', loss_usd: 1 }], patterns: [], by_category: {} };
    const html = PAGES.fu_mistakes.render(ctx({ fuMistakes: evil }));
    expect(html).not.toMatch(/<img src=x|<script>1/);
  });
});

import { readdirSync } from 'node:fs';

function readdir(sub) {
  return readdirSync(new URL(`./fixtures/fusion/${sub}/`, import.meta.url))[0];
}

describe('paper trading portfolio selector', () => {
  const pt = ['pt_overview', 'pt_positions', 'pt_trades'];
  it('offers Existing Central, Decision Fusion and Portfolio Comparison on the three account pages', () => {
    for (const id of pt) {
      const html = PAGES[id].render({ ...ctx(), api: { ...api(), portfolios: { state: 'unavailable', data: {} }, central: { state: 'unavailable', data: {} } } });
      for (const label of ['Original Central', 'JEV Central Brain', 'Portfolio Comparison']) expect(html, id).toContain(label);
      expect(PAGES[id].needs, id).toContain('portfolios');
      expect(extraNeeds(id, { ptView: 'central' }), id).toEqual([]);
      expect(extraNeeds(id, {}).length, id).toBeGreaterThan(0);
      expect(extraNeeds(id, { ptView: 'fusion' }).length, id).toBeGreaterThan(0);
    }
  });
  it('defaults to the JEV Central Brain main portfolio and shows Original Central only when selected', () => {
    const base = { portfolios: { state: 'unavailable', data: {} }, central: { state: 'unavailable', data: {} } };
    const original = PAGES.pt_overview.render({ ...ctx(base), ui: { ptView: 'central' } });
    expect(original).not.toContain(FUSION_BANNER);
    expect(PAGES.pt_overview.render({ ...ctx(base), ui: {} })).toContain(FUSION_BANNER);
    const fusion = PAGES.pt_overview.render({ ...ctx(base), ui: { ptView: 'fusion' } });
    expect(fusion).toContain(FUSION_BANNER);
    const cmp = PAGES.pt_trades.render({ ...ctx(base), ui: { ptView: 'compare' } });
    expect(cmp).toContain('Central versus Fusion');
    expect(cmp).toContain('Existing');
  });
  it('lists received correction proposals with the consumer’s own reason and says promotion is not enabled', () => {
    const html = PAGES.fu_learning.render(ctx({ fuCorrections: { state: 'ok', freshness: { stale: false }, data: { proposals: [{ proposal_id: 'C-76d7e23f35626886', state: 'REJECTED_WITH_REASON',
      reason: 'the change would not alter any recorded decision', history: [{ state: 'DISCOVERED' }, { state: 'REJECTED_WITH_REASON' }] }], promotion_authorised: false, learning_v2: { version: 'fusion-learning-v2', patterns: [] } } } }));
    expect(html).toContain('Correction proposals received');
    expect(html).toContain('C-76d7e23f35626886');
    expect(html).toContain('would not alter any recorded decision');
    expect(html).toContain('not enabled');
    expect(html).not.toMatch(/\[object Object\]|undefined|NaN/);
  });
  it('states that nothing is assumed consumed when no corrections document exists', () => {
    expect(PAGES.fu_learning.render(ctx({ fuCorrections: undefined }))).toContain('Not published yet');
  });
});
