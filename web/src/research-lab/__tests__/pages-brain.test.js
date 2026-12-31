import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { PAGES } from '../pages.js';
import { improvementState, IMPROVEMENT_STATES, brainFinancial, brainAssetPanels, improvementPanel, brainStatusStrip } from '../pages-brain.js';

const snap = (d, n) => JSON.parse(readFileSync(new URL(`./fixtures/${d}/${n}.json`, import.meta.url), 'utf8'));
const env = (d, n, mut) => { const data = snap(d, n).data; if (mut) mut(data); return { state: 'ok', freshness: { stale: false, generated_at: '2027-01-15T08:00:00Z', age_seconds: 60 }, data }; };
const ok = (data) => ({ state: 'ok', freshness: { stale: false, generated_at: '2027-01-15T08:00:00Z', age_seconds: 60 }, data });
const ctx = (over = {}) => ({ now: Date.now(), ui: {}, api: { fuStatus: env('fusion', 'status'), fuOverview: env('fusion', 'overview'), fuHealth: env('fusion', 'health'), fuVerify: env('fusion', 'verification'), fuLearning: env('fusion', 'learning'),
  pmSummary: ok({ mode: 'OBSERVE_ONLY' }), ecSummary: ok({ calibration: { status: 'INSUFFICIENT_EVIDENCE', n: 12 } }), ...over } });

describe('V3 improvement states', () => {
  it('maps published verdicts to the six allowed states and never invents improvement', () => {
    expect(improvementState('')).toBe('INSUFFICIENT EVIDENCE');
    expect(improvementState('INSUFFICIENT_EVIDENCE')).toBe('INSUFFICIENT EVIDENCE');
    expect(improvementState('NO_MEASURABLE_IMPROVEMENT')).toBe('NO MEASURABLE IMPROVEMENT');
    expect(improvementState('PRELIMINARY_IMPROVEMENT')).toBe('PRELIMINARY IMPROVEMENT');
    expect(improvementState('VERIFIED_AUTONOMOUS_IMPROVEMENT')).toBe('VALIDATED IMPROVEMENT');
    expect(improvementState('DETERIORATION_DETECTED')).toBe('DETERIORATION');
    expect(improvementState('LEARNING_IN_PROGRESS')).toBe('UNDER INVESTIGATION');
    expect(improvementState('SOMETHING_UNKNOWN')).toBe('INSUFFICIENT EVIDENCE');
    for (const v of ['', 'x', 'NO_CLAIM_MADE']) expect(IMPROVEMENT_STATES).toContain(improvementState(v));
  });
});

describe('V3 homepage sections', () => {
  it('shows the main portfolio\u2019s own financials, labelling unrealized P&L as not published', () => {
    const h = brainFinancial(ctx());
    expect(h).toContain('Current equity');
    expect(h).toContain('Unrealized P&amp;L');
    expect(h).toMatch(/does not publish it/);
  });
  it('says so when the main portfolio has no executed trades and never shows Central instead', () => {
    const c = ctx({ fuOverview: env('fusion', 'overview', (d) => { const p = d.portfolios.find((x) => x.portfolio_id === d.primary); p.metrics.resolved = 0; d.open_positions = []; d.central = { net_pnl: 9999 }; }) });
    const h = brainFinancial(c);
    expect(h).toContain('zero executed trades');
    expect(h).not.toContain('9,999');
  });
  it('shows an unavailable state, not zeros, when the portfolio is not published', () => {
    const h = brainFinancial(ctx({ fuOverview: { state: 'unavailable', data: {} } }));
    expect(h).toContain('has not been published');
    expect(h).not.toMatch(/\$0\.00/);
  });
  it('labels asset panels as the last recorded assessment, not a live recommendation', () => {
    const h = brainAssetPanels(ctx());
    expect(h).toContain('last recorded assessment, not a live recommendation');
    expect(h).toContain('BTC');
    expect(h).toContain('ETH');
  });
  it('does not report the reasoning layer as active', () => {
    expect(brainStatusStrip(ctx())).toMatch(/Reasoning &amp; Deliberation/);
    expect(brainStatusStrip(ctx())).not.toMatch(/Reasoning[^<]*<\/div>[^]*ACTIVE/);
  });
  it('the improvement panel offers no composite score', () => {
    const h = improvementPanel(ctx());
    expect(h).toContain('No composite score');
    expect(h).not.toMatch(/\d+%\s*complete/i);
  });
  it('the executive page renders the V3 sections without leaking undefined', () => {
    const html = PAGES.ux_executive.render(ctx());
    expect(html).toContain('JEV Central Brain');
    expect(html).not.toContain('undefined');
    expect(html).not.toContain('NaN');
  });
});
