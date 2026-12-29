import { describe, expect, it } from 'vitest';
import { PAGES } from '../pages.js';
import { API, FLAT, NAV } from '../nav.js';
import { ECONOMICS_BANNER } from '../pages-economics.js';

// Shaped like the economics engine's publication (economicslab/publish.py), built from SYNTHETIC values: these tests check rendering and honesty, not performance.
const ok = (data) => ({ state: 'ok', freshness: { stale: false }, data });
const est = { ev_unit: -0.0011229, gross: 0.0001587, cost_used: 0.0012816, p_dir: 0.5088, break_even_p: 0.57175 };
const api = (over = {}) => ({
  ecSummary: ok({ mode: 'OBSERVE_ONLY', opportunities: 24, matured: 12, complete: 10, calibration: { status: 'INSUFFICIENT_EVIDENCE', n: 12, method: 'IDENTITY' }, patterns: 0, challengers: 1, floors: { promotion_min_matched: 100, promotion_min_weeks: 16 },
    claims: { profitability_claimed: false, self_improvement_claimed: false, note: 'No profitability or improvement claim is made from observation, tests or backtests.' } }),
  ecIntegration: ok({ consumers: [{ engine: 'fusion-lab', state: 'ECONOMICS_PARAMETERS_SUPPORTED_DEFAULT_OFF', note: 'x' }, { engine: 'promotion-lab', state: 'NO_ECONOMICS_RECEIVER', note: 'y' }] }),
  ecExpectedValue: ok({ rows: [{ opp_id: 'o1', asset: 'BTC', target_ms: 1_800_000_000_000, incumbent: est, economics: est, realised_r_dir: null }] }),
  ecAbstentions: ok({ rows: [{ opp_id: 'o1', asset: 'BTC', target_ms: 1_800_000_000_000, estimate: est, outcome: null }],
    accounting: { verdict: 'ABSTAINING_AVOIDED_NET_LOSS', would_have_gained: 1, would_have_lost: 3, missed_value_usd: 2.5, avoided_loss_usd: 7.5, net_value_of_abstaining_usd: 5, rejected_matured: 4, basis: 'fixed notional', caveat: 'accounting only' } }),
  ecCalibration: ok({ models: [{ created_ms: 1_800_000_000_000, method: 'IDENTITY', status: 'INSUFFICIENT_EVIDENCE', n: 12, evidence: {} }] }),
  ecMistakes: ok({ patterns: [{ pattern: 'OVERCONFIDENCE', events: 2, first_ms: 1, latest_ms: 2 }] }),
  ecChallengers: ok({ challengers: [{ challenger_id: 'EC-abc', family: 'CALIBRATED_PROBABILITY', state: 'REJECTED_INEFFECTIVE', spec: { changes: { calib_slope: [1, 0.8] } }, created_ms: 1 }] }),
  ecActions: ok({ rows: [{ opp_id: 'o1', asset: 'BTC', target_ms: 1_800_000_000_000, fusion_action: 'NO_TRADE', best: { action: 'NO_TRADE' }, considered: 121, any_positive_ev: false }] }),
  ecCosts: ok({ estimates: [{ at_ms: 1, status: 'INSUFFICIENT_EVIDENCE', n: 3, body: { status: 'INSUFFICIENT_EVIDENCE', n: 3, needed: 12, scale: 1, interval: null, excluded: 'funding is not calibrated' } }] }),
  ecComparisons: ok({ rows: [{ subject: 'economics_calibrated', evidence_class: 'PROSPECTIVE_SHADOW_LEVEL1', matched: 12, verdict: 'INSUFFICIENT_EVIDENCE', body: { reason: 'too few' } }] }),
  ecHealth: ok({ runs: [{ started_ms: 1, mode: 'OBSERVE_ONLY', status: 'OK' }], incidents: [] }),
  ecProvenance: ok({ protocol_version: 'economics-protocol-v1', protocol_sha256: 'a'.repeat(64), ev_version: 'economics@1' }),
  ...over,
});
const IDS = ['ec_overview', 'ec_ev', 'ec_rejected', 'ec_calibration', 'ec_mistakes', 'ec_challengers', 'ec_verify'];
const ctx = (over) => ({ api: api(over), now: Date.now(), ui: {} });

describe('trade economics pages', () => {
  it('are routable in one group and every data key is an economics endpoint', () => {
    expect(NAV.flatMap((g) => g.items).filter((i) => i.heading === 'Trade Economics Intelligence')).toHaveLength(1);
    for (const id of IDS) {
      expect(PAGES[id], id).toBeTruthy();
      expect(FLAT.some((i) => i.id === id)).toBe(true);
      for (const k of PAGES[id].needs) expect(API[k], `${id} needs ${k}`).toMatch(/^\/api\/research\/economics\//);
    }
  });
  it('render the published shape without placeholder text and carry the read-only banner, also when gated', () => {
    for (const id of IDS) {
      const html = PAGES[id].render(ctx());
      expect(html, id).toContain(ECONOMICS_BANNER);
      expect(html, id).not.toMatch(/\[object Object\]|undefined|NaN|Infinity/);
      const gated = PAGES[id].render(ctx(Object.fromEntries(PAGES[id].needs.map((k) => [k, { state: 'unavailable', message: 'x', data: {} }]))));
      expect(gated, id).toContain(ECONOMICS_BANNER);
    }
  });
  it('shows a rejected opportunity with its break-even probability and never claims improvement', () => {
    const html = PAGES.ec_rejected.render(ctx());
    expect(html).toContain('57.17%');
    expect(PAGES.ec_overview.render(ctx())).toContain('No profitability or improvement claim');
    expect(PAGES.ec_overview.render(ctx())).not.toMatch(/validated improvement achieved|self-improving/i);
  });
  it('shows abstention accounting, joint action preference and cost status without claiming improvement', () => {
    expect(PAGES.ec_rejected.render(ctx())).toContain('Net value of abstaining');
    expect(PAGES.ec_ev.render(ctx())).toContain('No trade');
    expect(PAGES.ec_calibration.render(ctx())).toContain('insufficient evidence');
    expect(PAGES.ec_challengers.render(ctx())).toContain('Matched comparison');
  });
  it('shows absent evidence as absent, not zero', () => {
    const html = PAGES.ec_ev.render(ctx());
    expect(html).toContain('not matured');
  });
  it('has no control that could edit a policy, change a mode or activate anything', () => {
    for (const id of IDS) expect(PAGES[id].render(ctx()), id).not.toMatch(/<button|<form|<input|method="post"/i);
  });
});
