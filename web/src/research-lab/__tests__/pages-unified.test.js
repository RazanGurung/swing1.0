import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { PAGES, extraNeeds } from '../pages.js';
import { API, FLAT, NAV } from '../nav.js';
import { UNIFIED_BANNER } from '../pages-unified.js';

// Real engine snapshots from SYNTHETIC data (Fusion, Decision Evaluation) plus documents shaped like the other publications; these tests check aggregation and honesty, not performance.
const snap = (d, n) => JSON.parse(readFileSync(new URL(`./fixtures/${d}/${n}.json`, import.meta.url), 'utf8'));
const env = (d, n) => ({ state: 'ok', freshness: { stale: false, generated_at: '2027-01-15T08:00:00Z', age_seconds: 120 }, data: snap(d, n).data });
const ok = (data) => ({ state: 'ok', freshness: { stale: false, generated_at: '2027-01-15T08:00:00Z', age_seconds: 120 }, data });
const api = (over = {}) => ({
  fuStatus: env('fusion', 'status'), fuOverview: env('fusion', 'overview'), fuHealth: env('fusion', 'health'), fuVerify: env('fusion', 'verification'), fuLearning: env('fusion', 'learning'), fuMistakes: env('fusion', 'mistakes'),
  fuContrib: env('fusion', 'contributions'), fuDecisions: env('fusion', 'decisions'), fuLeverage: env('fusion', 'leverage'), fuCorrections: env('fusion', 'corrections'),
  deSummary: env('decision-evaluation', 'summary'), dePatterns: env('decision-evaluation', 'patterns'), deDecisions: env('decision-evaluation', 'decisions'), deQuestions: env('decision-evaluation', 'questions'), deEvolution: env('decision-evaluation', 'evolution'),
  pmSummary: ok({ mode: 'OBSERVE_ONLY', overall_verdict: 'LEARNING_IN_PROGRESS', candidates_by_state: { PROSPECTIVE_SHADOW_RUNNING: 1 }, limitations: ['the independent promotion gate needs 100 matched opportunities and 16 prospective weeks'] }),
  pmKnowledge: ok({ producers: [{ producer: 'fusion', name: 'Fusion candidates', connection: 'CONNECTED_AND_CONSUMED', blockers: [] }, { producer: 'rehabilitation', name: 'rehabilitation', connection: 'DISCONNECTED', blockers: ['shadow-only by database constraint'] }], history: [] }),
  pmImprovement: ok({ history: [], overall: 'NO_AUTONOMOUS_CHANGE' }), pmEvidence: ok({ findings: [] }), pmChampions: ok({ bundles: [] }), pmRollbacks: ok({ checks: [], requests: [] }),
  pmCandidates: ok({ candidates: [{ candidate_id: 'PC-1', state: 'PROSPECTIVE_SHADOW_RUNNING', changes: { min_edge: [0.02, 0.021] }, gate: { verdict: 'GATE_BLOCKED' }, failures: [] }] }),
  ecSummary: ok({ mode: 'OBSERVE_ONLY', challengers: 1, calibration: { status: 'INSUFFICIENT_EVIDENCE', n: 12 }, claims: { self_improvement_claimed: false } }), ecMistakes: ok({ patterns: [{ pattern: 'OVERCONFIDENCE', events: 2 }] }),
  ecIntegration: ok({ consumers: [{ engine: 'promotion-lab', state: 'NO_ECONOMICS_RECEIVER', note: 'needs protocol v2' }] }), ecChallengers: ok({ challengers: [{ challenger_id: 'EC-1', state: 'REJECTED_INEFFECTIVE', spec: { changes: { calib_slope: [1, 0.8] } }, events: [{ reason: 'cannot change a rejection' }], experiments: [] }] }),
  ecExpectedValue: ok({ rows: [] }), ecActions: ok({ rows: [{ best: { action: 'NO_TRADE' } }, { best: { action: 'LONG', leverage: 3 } }] }),
  rpSummary: ok({ mode: 'HISTORICAL_RESEARCH_ONLY' }), rpExperiments: ok({ experiments: [{ experiment_id: 'EXP-1', kind: 'BASELINE', decisions: 48, invalidated: false, outcomes: [{ evidence_level: 'LEVEL_1_CANDLE', n: 12 }] }] }),
  rpCoverage: ok({ totals: { missing: 3, conflicts: 0, unrecoverable_gaps: 1 }, capability_matrix: { BTC: { '2024-05': { level: 'LEVEL_1_CANDLE', counts: { candles: 180, books: 0, marks: 0, funding: 0 } } } } }),
  rpParity: ok({ note: 'no aggregate parity score', latest_gates: [{ gate: 'DATA_PARITY', status: 'PASS', comparable: 40 }] }),
  rkPortfolios: ok({ policies: [{ policy_id: 'risk-1', role: 'CANDIDATE', kind: 'SHADOW', decisions: 10, trades: 4, evidence_label: 'EARLY_OBSERVATION', verdict: 'INSUFFICIENT_EVIDENCE' }] }),
  exPolicies: ok({ policies: [{ policy_id: 'ex-1', role: 'CANDIDATE', kind: 'SHADOW', decisions: 10, resolved: 3, evidence_label: 'EARLY_OBSERVATION' }] }),
  ...over,
});
const ctx = (over = {}, ui = {}) => ({ api: api(over), now: Date.now(), ui });
const IDS = ['ux_executive', 'ux_decisions', 'ux_lifecycle', 'ux_registry', 'ux_campaign', 'ux_health'];
const gated = (id) => Object.fromEntries(PAGES[id].needs.map((k) => [k, { state: 'unavailable', message: 'x', data: {} }]));

describe('unified navigation', () => {
  it('organises the lab into the twelve sections with every page reachable exactly once', () => {
    expect(NAV.map((g) => g.group)).toEqual(['01 Executive Overview', '02 Market Data', '03 AI Research', '04 Specialist Agents', '05 Central Brain', '06 Trade Management', '07 Paper Trading',
      '08 Performance Evaluation', '09 Autonomous Learning', '10 Knowledge & Skills', '11 Independent Verification', '12 System Health']);
    const keys = FLAT.map((i) => i.key);
    expect(new Set(keys).size).toBe(keys.length);
    for (const id of IDS) { expect(PAGES[id], id).toBeTruthy(); expect(FLAT.some((i) => i.id === id), id).toBe(true); }
    for (const id of IDS) for (const k of PAGES[id].needs) expect(API[k], `${id} needs ${k}`).toMatch(/^\/api\/research\//);
  });
  it('kept every page that existed before the regrouping', () => {
    for (const id of ['command', 'intel_overview', 'pt_overview', 'central', 'fu_overview', 'de_overview', 'lv_overview', 'rehab_overview', 'wt_overview', 'rk_overview', 'ex_overview', 'mr_overview', 'ec_overview', 'pm_overview', 'rp_overview', 'verify', 'coverage', 'workers']) {
      expect(FLAT.some((i) => i.id === id), id).toBe(true);
    }
  });
});

describe('unified pages', () => {
  it('render published shapes without placeholder text and carry the read-only banner, also when nothing is published', () => {
    for (const id of IDS) {
      const html = PAGES[id].render(ctx());
      expect(html, id).toContain(UNIFIED_BANNER);
      expect(html, id).not.toMatch(/\[object Object\]|undefined|NaN|Infinity/);
      const empty = PAGES[id].render(ctx(gated(id)));
      expect(empty, `${id} unpublished`).toContain(UNIFIED_BANNER);
      expect(empty, `${id} unpublished`).not.toMatch(/\[object Object\]|undefined|NaN|Infinity/);
    }
  });
  it('answers the nine executive questions and never reports an improvement that no engine validated', () => {
    const html = PAGES.ux_executive.render(ctx());
    for (const q of ['Is JEV currently operating?', 'Is JEV profitable?', 'Is JEV improving?', 'What has it learned?', 'What mistakes is it repeating?', 'Which models contribute positively?', 'Which models are disconnected?', 'What is preventing further improvement?', 'Why is JEV trading or abstaining?']) expect(html).toContain(q);
    expect(html).toMatch(/not established/i);
    expect(html).not.toMatch(/VALIDATED_IMPROVEMENT|rl-tone-active" >validated improvement/i);
    expect(html).toMatch(/never summed|never added/i);
  });
  it('lists each paper portfolio separately and publishes no combined balance', () => {
    const html = PAGES.ux_executive.render(ctx());
    expect(html).toContain('Existing Central Intelligence');
    expect(html).not.toMatch(/>\s*(Total|Combined|Aggregate) (paper )?(equity|balance)/i);
  });
  it('marks unpublished portfolio figures unavailable, not zero', () => {
    const html = PAGES.ux_executive.render(ctx());
    expect(html).toMatch(/Not published/);
  });
  it('separates decision quality from financial outcome in the decision explorer', () => {
    const html = PAGES.ux_decisions.render(ctx());
    expect(html).toMatch(/Successful execution/);
    expect(html).toMatch(/Correct abstention/);
    expect(html).toMatch(/Missed opportunity/);
    expect(html).toMatch(/Loss investigation/);
    expect(html).toMatch(/Decision quality/);
    expect(html).toMatch(/profitable trade can still be a poor decision/);
  });
  it('shows the lifecycle with real counts and names disconnected stages', () => {
    const html = PAGES.ux_lifecycle.render(ctx());
    expect(html).toMatch(/Root-cause analysis/);
    expect(html).toMatch(/Post-promotion monitoring/);
    expect(html).toMatch(/Disconnected/i);
    expect(html).toMatch(/No economics receiver/i);
    expect(html).toMatch(/PC-1/);
    expect(html).toMatch(/0\.02 → 0\.021/);
  });
  it('distinguishes engine statuses and says what NOT_DEPLOYED can and cannot mean', () => {
    const html = PAGES.ux_registry.render(ctx());
    expect(html).toMatch(/observe only/);
    expect(html).toMatch(/not deployed/);
    expect(html).toMatch(/cannot distinguish/);
  });
  it('states honestly that the historical campaign exporter is not deployed', () => {
    const html = PAGES.ux_campaign.render(ctx());
    expect(html).toMatch(/not publishing to this dashboard/);
    expect(html).toMatch(/Evidence classes are never mixed/);
    expect(html).toMatch(/never portfolio returns/);
    const pub = PAGES.ux_campaign.render(ctx({ hcSummary: ok({ batches_total: 40, batches_complete: 12, batches_failed: 1, batches_deferred: 2, holdout_from: '2026-07-01', eta_utc: '2027-02-01T00:00:00Z' }), hcBatches: ok({ batches: [{ batch: 'B1', status: 'COMPLETE' }] }) }));
    expect(pub).toMatch(/Batches complete/);
    expect(pub).toContain('2026-07-01');
  });
  it('lists telemetry that does not exist instead of inventing it', () => {
    const html = PAGES.ux_health.render(ctx());
    expect(html).toMatch(/Telemetry that does not exist/);
    expect(html).toMatch(/Mark price coverage/);
  });
  it('has no control that could trade, promote, roll back or edit anything', () => {
    for (const id of IDS) expect(PAGES[id].render(ctx()), id).not.toMatch(/<form|<input|<select|<textarea|<button/i);
  });
});

describe('paper trading portfolio selector', () => {
  it('adds risk, entry/exit and economics views that are labelled hypothetical, not executed positions', () => {
    for (const v of ['risk', 'execution', 'economics']) {
      expect(extraNeeds('pt_overview', { ptView: v }).length, v).toBe(1);
      const html = PAGES.pt_overview.render(ctx({}, { ptView: v }));
      expect(html, v).toMatch(/HYPOTHETICAL/);
      expect(html, v).toMatch(/Risk Intelligence/);
    }
    expect(PAGES.pt_overview.render(ctx({}, { ptView: 'economics' }))).toMatch(/Preferred no trade/);
  });
  it('shows an unpublished shadow engine as unpublished', () => {
    const html = PAGES.pt_overview.render(ctx({ rkPortfolios: { state: 'unavailable', message: 'x', data: {} } }, { ptView: 'risk' }));
    expect(html).toMatch(/has not published/);
  });
});
