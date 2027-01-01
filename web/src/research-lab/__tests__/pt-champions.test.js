import { describe, expect, it } from 'vitest';
import { PAGES, extraNeeds } from '../pages.js';
import { PT_VIEWS, championRoles } from '../pages-fusion.js';

// SYNTHETIC documents shaped like fusion-lab/publish.py overview.json and promotion-lab champions.json: they check rendering and honesty only.
const ok = (data) => ({ state: 'ok', freshness: { stale: false }, data });
const pf = (id, role, policy, roi) => ({ portfolio_id: id, role, kind: role, policy_id: policy, roi, realized_usd: roi * 1000, metrics: { trades: 12, max_drawdown: 0.03, liquidations: 0 } });
const overview = (over = {}) => ok({ primary: 'fusion-challenger-001', previous_primary: 'fusion-primary', central: { roi: 0.01, trades: 40, max_drawdown: 0.05, liquidations: 0 },
  portfolios: [pf('fusion-primary', 'PRIMARY', 'primary@1', 0.02), pf('fusion-frozen-baseline', 'FROZEN', 'frozen_baseline@1', 0.01), pf('fusion-challenger-001', 'CHALLENGER', 'challenger-001@1', 0.03), pf('fusion-challenger-002', 'CHALLENGER', 'challenger-002@1', 0.0)], ...over });
const champions = ok({ current: { portfolio: 'fusion-challenger-001', policy: { policy_id: 'challenger-001@1', params: { min_edge: 0.021, risk_aversion: 0.9 } } },
  previous: { portfolio: 'fusion-primary', policy: { policy_id: 'primary@1', params: { min_edge: 0.02, risk_aversion: 0.9 } } }, frozen: {}, bundles: [] });
const ctx = (api = {}) => ({ api: { fuOverview: overview(), pmChampions: champions, ...api }, now: Date.now(), ui: { ptView: 'champions' } });

describe('Paper Trading: Champion & Challengers view', () => {
  it('is a selector option and requests the promotion champion data', () => {
    expect(PT_VIEWS.some(([k]) => k === 'champions')).toBe(true);
    for (const tab of ['pt_overview', 'pt_positions', 'pt_trades']) expect(extraNeeds(tab, { ptView: 'champions' })).toContain('pmChampions');
    expect(extraNeeds('pt_overview', { ptView: 'central' })).toEqual([]);
  });
  it('labels each portfolio by its role right now, never by a guess', () => {
    const roles = Object.fromEntries(championRoles(ctx()).map((r) => [r.portfolio_id, r.selection]));
    expect(roles['fusion-challenger-001']).toBe('Current champion');
    expect(roles['fusion-primary']).toBe('Previous champion');
    expect(roles['fusion-frozen-baseline']).toBe('Frozen Fusion (permanent benchmark)');
    expect(roles['fusion-challenger-002']).toBe('Challenger');
  });
  it('shows the policy versions, the parameter change, and says Central is unchanged', () => {
    const html = PAGES.pt_overview.render(ctx());
    expect(html).toContain('challenger-001@1');
    expect(html).toContain('Previous champion');
    expect(html).toContain('min edge');
    expect(html).toContain('Existing Central');
    expect(html).toContain('NO REAL FUNDS');
    expect(html).not.toMatch(/\[object Object\]|undefined|NaN|Infinity/);
  });
  it('still renders from Fusion alone when the promotion controller publishes nothing, and says so', () => {
    const html = PAGES.pt_overview.render(ctx({ pmChampions: { state: 'unavailable', message: 'x', data: {} } }));
    expect(html).toContain('not publishing yet');
    expect(html).toContain('Current champion');
    expect(html).toContain('Parameter comparison unavailable');
    expect(html).not.toContain('No promotion has happened');
  });
  it('says nothing was promoted when there is only one champion', () => {
    const only = ok({ current: { portfolio: 'fusion-primary', policy: { policy_id: 'primary@1', params: {} } }, previous: null, frozen: {}, bundles: [] });
    const html = PAGES.pt_overview.render(ctx({ fuOverview: overview({ primary: 'fusion-primary', previous_primary: null }), pmChampions: only }));
    expect(html).toContain('No promotion has happened');
  });
  it('has no control that could promote or change anything, and escapes input', () => {
    const html = PAGES.pt_overview.render(ctx({ fuOverview: overview({ portfolios: [pf('<img src=x onerror=1>', 'CHALLENGER', '"><script>', 0.01)] }) }));
    expect(html).not.toContain('<img src=x');
    expect(html).not.toContain('<script>');
    expect(html.replace(/<button type="button" class="rl-chipbtn[^>]*>[^<]*<\/button>/g, '')).not.toMatch(/<button|<form|<input|<select/i);
  });
  it('adds the role and policy strip above positions and trades', () => {
    for (const id of ['pt_positions', 'pt_trades']) {
      const html = PAGES[id].render(ctx({ fuPositions: ok({ positions: [] }), fuTrades: ok({ trades: [] }), fuComparison: ok({}) }));
      expect(html).toContain('Policy version and role of each portfolio');
      expect(html).toContain('Current champion');
    }
  });
});
