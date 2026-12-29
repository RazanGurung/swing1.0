import { describe, expect, it } from 'vitest';
import { PAGES } from '../pages.js';
import { API, FLAT, NAV } from '../nav.js';
import { REPLAY_BANNER } from '../pages-replay.js';

// Documents shaped exactly like the replay engine's publication (replaylab/publish.py), built from SYNTHETIC numbers: these tests check rendering and honesty, not performance.
const ok = (data) => ({ state: 'ok', freshness: { stale: false }, data });
const labels = { coverage: 'HISTORICAL RESEARCH: what the canonical stores contain', experiments: 'HISTORICAL RESEARCH / SIMULATED PORTFOLIO', outcomes: 'SIMULATED PORTFOLIO' };
const exp = (over = {}) => ({
  experiment_id: 'EXP-1', kind: 'BASELINE', decisions: 48, random_seed: 0, invalidated: false, body: { generation: 'abc123' },
  outcomes: [{ evidence_level: 'LEVEL_1_CANDLE', n: 12, pnl_conservative: -310.5, pnl_optimistic: 120.25, pnl_confirmed: null }], ...over,
});
const api = (over = {}) => ({
  rpSummary: ok({ state: 'OK', mode: 'HISTORICAL_RESEARCH_ONLY', hard_limits: { max_leverage: 20 }, labels, stores: { candles: true, events: false, feed: false }, protocol: 'replay-v1', protocol_sha: 'a'.repeat(64) }),
  rpExperiments: ok({ experiments: [exp()] }),
  rpCoverage: ok({ totals: { missing: 3, conflicts: 0, unrecoverable_gaps: 1 }, venue_note: 'the canonical store does not record the venue',
    capability_matrix: { BTC: { '2024-05': { level: 'LEVEL_1_CANDLE', counts: { candles: 180, books: 0, marks: 0, funding: 0 } }, '2024-06': { level: 'LEVEL_3_EXECUTION', counts: { candles: 180, books: 8000, marks: 4000, funding: 720 } } } } }),
  rpParity: ok({ note: 'no aggregate parity score is published', latest_gates: [{ gate: 'DATA_PARITY', status: 'PASS', comparable: 40, quarantined: 0, reasons: '[]' }, { gate: 'DECISION_PARITY', status: 'INSUFFICIENT_EVIDENCE', comparable: 2, quarantined: 0, reasons: '["fewer than 20 comparable cases"]' }] }),
  rpVerification: ok({ findings: [{ finding_id: 'F-1', subject: 'adaptive', versus: 'frozen', classification: 'HISTORICAL_IMPROVEMENT', experiment_id: 'EXP-1', created_ms: 1_700_000_000_000 }], holdout_access: [] }),
  rpIncidents: ok({ incidents: [{ at_ms: 1_700_000_000_000, experiment_id: 'EXP-1', kind: 'LEVEL3_SETTLEMENT_FAULT', ref: 'BTC:5', detail: 'x', invalidates: 0 }] }),
  ...over,
});
const IDS = ['rp_overview', 'rp_coverage', 'rp_experiments', 'rp_parity', 'rp_verify', 'rp_health'];
const ctx = (over) => ({ api: api(over), now: Date.now(), ui: {} });

describe('historical replay pages', () => {
  it('are routable in one group and every data key is a replay endpoint', () => {
    expect(NAV.flatMap((g) => g.items).filter((i) => i.heading === 'Historical Replay & Learning')).toHaveLength(1);
    for (const id of IDS) {
      expect(PAGES[id], id).toBeTruthy();
      expect(FLAT.some((i) => i.id === id)).toBe(true);
      for (const k of PAGES[id].needs) expect(API[k], `${id} needs ${k}`).toMatch(/^\/api\/research\/replay\//);
    }
  });
  it('render the published shape without placeholder text and carry the historical banner, also when gated', () => {
    for (const id of IDS) {
      const html = PAGES[id].render(ctx());
      expect(html, id).toContain(REPLAY_BANNER);
      expect(html, id).not.toMatch(/\[object Object\]|undefined|NaN|Infinity/);
      const gated = PAGES[id].render(ctx(Object.fromEntries(PAGES[id].needs.map((k) => [k, { state: 'unavailable', message: 'x', data: {} }]))));
      expect(gated, id).toContain(REPLAY_BANNER);
    }
  });
  it('shows a candle-bounded result as an interval and never as a confirmed point result', () => {
    const html = PAGES.rp_experiments.render(ctx());
    expect(html).toContain('conservative … optimistic');
    expect(html).toContain('−$310.50');
    expect(html).toContain('+$120.25');
    expect(html).toContain('never live paper trading');
  });
  it('shows nothing numeric for an empty database and says so', () => {
    const none = { rpSummary: ok({ state: 'NO_DATA', mode: 'HISTORICAL_RESEARCH_ONLY', hard_limits: { max_leverage: 20 }, labels, stores: {} }), rpExperiments: ok({ experiments: [] }), rpCoverage: ok({ state: 'NO_DATA' }) };
    expect(PAGES.rp_overview.render(ctx(none))).toContain('Nothing has been replayed yet');
    expect(PAGES.rp_experiments.render(ctx(none))).toContain('No experiments have been run');
    expect(PAGES.rp_coverage.render(ctx(none))).toContain('No coverage audit');
  });
  it('states that replay cannot validate an improvement and that an unread holdout is untouched only until it is read', () => {
    const html = PAGES.rp_verify.render(ctx());
    expect(html).toContain('16 prospective weeks');
    expect(html).toContain('never opened');
    const read = PAGES.rp_verify.render(ctx({ rpVerification: ok({ findings: [], holdout_access: [{ purpose: 'FINAL_EVALUATION', n: 2 }] }) }));
    expect(read).toContain('opened 2×');
    expect(read).not.toContain('never opened');
  });
  it('escapes everything it receives', () => {
    const html = PAGES.rp_health.render(ctx({ rpIncidents: ok({ incidents: [{ at_ms: 1, experiment_id: '<img src=x onerror=1>', kind: 'X', ref: '"><script>', detail: '<b>', invalidates: 1 }] }) }));
    expect(html).not.toContain('<img src=x');
    expect(html).not.toContain('<script>');
  });
});
