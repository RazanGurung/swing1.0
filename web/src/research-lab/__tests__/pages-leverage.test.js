import { describe, expect, it } from 'vitest';
import { readFileSync, readdirSync } from 'node:fs';
import { PAGES, extraNeeds } from '../pages.js';
import { API, FLAT, NAV } from '../nav.js';
import { LEVERAGE_BANNER } from '../pages-leverage.js';

// Snapshots produced by the real leverage engine from SYNTHETIC data (never production data); regenerate with leverage-lab/tests/make_frontend_fixtures.py.
const dir = new URL('./fixtures/leverage/', import.meta.url);
const snap = (n) => JSON.parse(readFileSync(new URL(`${n}.json`, dir), 'utf8'));
const env = (n) => ({ state: 'ok', freshness: { stale: false }, data: snap(n).data });
const oppId = readdirSync(new URL('opportunities/', dir))[0].replace('.json', '');
const api = () => ({
  lvSummary: env('summary'), lvCoverage: env('coverage'), lvOpps: env('opportunities'), lvPerf: env('leverage-performance'), lvMargin: env('margin-performance'), lvHeat: env('heatmap'),
  lvNotional: env('fixed-notional'), lvEqual: env('equal-risk'), lvLiq: env('liquidations'), lvRegimes: env('regimes'), lvPortfolios: env('portfolios'), lvEquity: env('equity'),
  lvLearning: env('learning'), lvMistakes: env('mistakes'), lvChallengers: env('challengers'), lvExperiments: env('experiments'), lvPromotions: env('promotions'), lvRollbacks: env('rollbacks'),
  lvEval: env('evaluation'), lvVersions: env('versions'), lvHealth: env('health'),
  lvOpp: { state: 'ok', freshness: { stale: false }, data: JSON.parse(readFileSync(new URL(`opportunities/${oppId}.json`, dir), 'utf8')).data },
  lvReplay: { state: 'ok', freshness: { stale: false }, data: JSON.parse(readFileSync(new URL(`replay/${oppId}.json`, dir), 'utf8')).data },
});
const ctx = (over = {}, ui = {}) => ({ api: { ...api(), ...over }, now: Date.now(), ui });
const IDS = ['lv_overview', 'lv_leverage', 'lv_heatmap', 'lv_margin', 'lv_opps', 'lv_liq', 'lv_portfolios', 'lv_regimes', 'lv_mistakes', 'lv_learning', 'lv_verify', 'lv_coverage', 'lv_health'];

describe('leverage and margin intelligence pages', () => {
  it('are routable, grouped, and every data key has a leverage endpoint', () => {
    expect(IDS).toHaveLength(13);
    expect(NAV.some((g) => g.items.some((i) => i.heading === 'Leverage & Margin Intelligence'))).toBe(true);
    for (const id of IDS) {
      expect(PAGES[id], id).toBeTruthy();
      expect(FLAT.some((i) => i.id === id)).toBe(true);
      for (const k of PAGES[id].needs) expect(API[k], `${id} needs ${k}`).toMatch(/^\/api\/research\/leverage\//);
    }
  });
  it('render the engine’s real snapshot shape without placeholder text', () => {
    for (const id of IDS) {
      const html = PAGES[id].render(ctx({}, { lvOpp: oppId }));
      expect(html.length, id).toBeGreaterThan(200);
      expect(html, id).not.toMatch(/\[object Object\]|undefined|NaN|Infinity/);
    }
  });
  it('states the isolation banner on every page, including a gated one', () => {
    for (const id of IDS) {
      expect(PAGES[id].render(ctx()), id).toContain(LEVERAGE_BANNER);
      const gated = PAGES[id].render(ctx(Object.fromEntries(PAGES[id].needs.map((k) => [k, { state: 'unavailable', message: 'x', data: {} }]))));
      expect(gated, `${id} gated`).toContain(LEVERAGE_BANNER);
    }
    expect(LEVERAGE_BANNER).toContain('MAXIMUM LEVERAGE 20×');
  });
  it('has no control that could trade, and only buttons for exploration', () => {
    for (const id of IDS) {
      const html = PAGES[id].render(ctx({}, { lvOpp: oppId }));
      expect(html, id).not.toMatch(/<form|<input|<select|<textarea/i);
      expect(html, id).not.toMatch(/\b(place order|close position|deposit|withdraw|execute)\b|>\s*(buy|sell)\s*</i);
    }
  });
  it('lists every leverage from 1× to 20× and every margin on the grid', () => {
    const lev = PAGES.lv_leverage.render(ctx());
    for (let l = 1; l <= 20; l += 1) expect(lev).toContain(`${l}×`);
    const heat = PAGES.lv_heatmap.render(ctx());
    for (const m of snap('heatmap').data.margins_usd) expect(heat).toContain(`$${m}`);
    expect((heat.match(/data-rl-lvcell=/g) || []).length).toBeGreaterThan(200);
  });
  it('lets the heatmap switch metric and context, and shows the selected cell with its opportunities', () => {
    const base = PAGES.lv_heatmap.render(ctx());
    expect(base).toContain('data-rl-lvmetric="win_rate"');
    expect(base).toContain('data-rl-lvctx="BTC"');
    const alt = PAGES.lv_heatmap.render(ctx({}, { lvMetric: 'liq_rate', lvCtx: 'ETH' }));
    expect(alt).not.toEqual(base);
    expect(alt).toMatch(/Liquidation rate/);
    const cell = Object.keys(snap('heatmap').data.drilldown)[0];
    const sel = PAGES.lv_heatmap.render(ctx({}, { lvCell: cell }));
    expect(sel).toContain('data-rl-lvopp=');
    expect(sel).toMatch(/aria-pressed="true"/);
  });
  it('never claims an improvement from descriptive statistics', () => {
    const html = PAGES.lv_overview.render(ctx());
    expect(html).toMatch(/not evidence of improvement/);
    expect(html).not.toMatch(/Validated improvement/i);
    expect(PAGES.lv_verify.render(ctx())).toMatch(/16-week requirement is frozen/);
  });
  it('shows the coverage claim honestly', () => {
    const html = PAGES.lv_coverage.render(ctx());
    expect(html).toMatch(/Coverage claim/);
    const partial = snap('coverage').data;
    partial.leverages_with_settled_evidence = [1, 2, 3];
    partial.coverage_claim = 'settled evidence exists for leverages [1, 2, 3]; the rest are registered but not yet settled or infeasible';
    expect(PAGES.lv_coverage.render(ctx({ lvCoverage: { state: 'ok', freshness: {}, data: partial } }))).toMatch(/not yet settled/);
  });
  it('shows missing evidence as such rather than zero', () => {
    const html = PAGES.lv_verify.render(ctx());
    expect(html).toMatch(/Insufficient evidence/);
    expect(html).toMatch(/rl-absent/);
  });
  it('renders an opportunity with its replay, decisions and per-leverage best and worst', () => {
    const html = PAGES.lv_opps.render(ctx({}, { lvOpp: oppId }));
    expect(html).toContain(oppId);
    expect(html).toMatch(/Price replay/);
    expect(html).toMatch(/Portfolio decisions for this opportunity/);
    expect(html).toMatch(/Every leverage, best and worst margin/);
    expect(html).toContain('data-rl-lvstep="20"');
  });
  it('replay steps reveal more of the path', () => {
    const full = PAGES.lv_opps.render(ctx({}, { lvOpp: oppId }));
    const early = PAGES.lv_opps.render(ctx({}, { lvOpp: oppId, lvStep: 5 }));
    expect(early).toMatch(/replay position 5 of/);
    expect(full).not.toMatch(/replay position 5 of/);
  });
  it('shows a missing opportunity record as unavailable with a reason', () => {
    const html = PAGES.lv_opps.render(ctx({ lvOpp: { state: 'unavailable', message: 'This record is not in the current snapshot.', data: {} } }, { lvOpp: 'O-ffffffffffffffffffffffff' }));
    expect(html).toMatch(/not in the current snapshot|unavailable/i);
  });
  it('renders mistakes and challengers when they exist', () => {
    const mk = snap('mistakes').data;
    mk.by_kind = { OVERLEVERAGE: 6 };
    mk.patterns = [{ pattern: 'OVERLEVERAGE|BTC|HIGH|chop', kind: 'OVERLEVERAGE', n: 6, regret: 120 }];
    mk.recent = [{ kind: 'OVERLEVERAGE', original_leverage: 10, original_margin_usd: 500, realized_net_pnl: -80, alternative_leverage: 3, alternative_margin_usd: 500, alternative_net_pnl: 5, estimated_regret: 85, recurrence_count: 6, validation_status: 'RECURRING_NEEDS_VALIDATION', evidence_quality: 'POSITION_SPECIFIC_SIMULATION (settled alternative)' }];
    const html = PAGES.lv_mistakes.render(ctx({ lvMistakes: { state: 'ok', freshness: {}, data: mk } }));
    expect(html).toMatch(/OVERLEVERAGE|Overleverage/i);
    expect(html).toMatch(/Recurring needs validation/i);
    const ch = [{ candidate_id: 'C-1', policy_id: 'challenger-1@1', hypothesis: 'reduces x', stage: 'PROSPECTIVE_SHADOW', status: 'ACTIVE' }];
    expect(PAGES.lv_learning.render(ctx({ lvChallengers: { state: 'ok', freshness: {}, data: { items: ch, events: [] } } }))).toContain('challenger-1@1');
  });
  it('escapes hostile text from a snapshot', () => {
    const d = snap('opportunities').data;
    d.items[0].regime = '<img src=x onerror=alert(1)>';
    const html = PAGES.lv_opps.render(ctx({ lvOpps: { state: 'ok', freshness: {}, data: d } }));
    expect(html).not.toContain('<img src=x');
  });
  it('adds only the optional paper-trading research views', () => {
    const lv = ['leverage', 'margin', 'joint'];
    for (const v of lv) {
      expect(extraNeeds('pt_overview', { ptView: v })).toEqual(['lvPortfolios']);
      const html = PAGES.pt_overview.render(ctx({}, { ptView: v }));
      expect(html).toContain(LEVERAGE_BANNER);
      expect(html).toMatch(/Leverage Research/);
      expect(html).toMatch(/separate from Central and from Fusion/);
    }
    expect(extraNeeds('pt_overview', { ptView: 'central' })).toEqual([]);
    expect(extraNeeds('pt_overview', {})).toEqual([]);
    const sel = PAGES.pt_overview.render(ctx({}, { ptView: 'leverage' }));
    for (const label of ['Existing Central', 'Decision Fusion', 'Portfolio Comparison', 'Leverage Research', 'Dynamic Margin Research', 'Joint Optimization Research']) expect(sel).toContain(label);
  });
});
