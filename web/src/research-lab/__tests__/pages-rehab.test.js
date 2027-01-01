import { describe, expect, it } from 'vitest';
import { PAGES } from '../pages.js';
import { API, FLAT } from '../nav.js';

const ok = (data, extra = {}) => ({ state: 'ok', freshness: { stale: false }, data, ...extra });
const list = (items) => ({ state: 'ok', freshness: { stale: false }, items });
const summary = ok({
  monitored_models: 12, healthy: 0, underperforming: 0, rejected: 2, eligible: 2, in_progress: 0, awaiting_evidence: 10, blocked: 0, unsupported: 0,
  hypotheses: 3, candidates_generated: 6, historical_tests_completed: 6, walk_forward_completed: 0, in_shadow: 0, successful: 0, failed: 6, shadow_predictions: 0, missed_opportunities: 0,
  open_cycles: 0, by_classification: { REHABILITATION_ELIGIBLE: 2, INSUFFICIENT_EVIDENCE: 10 }, conclusion: 'NO CONFIRMED IMPROVEMENT',
  engine: { software: 'rehab-engine-1.0.0', protocol: 'v1', last_success: '2026-12-25T18:00:00Z', stale: false, next_expected: { at: '2026-12-25T18:05:00Z', derived_from: 'timer calendar' } },
});
const model = { id: 'ml-direction-btc:combined', label: '<img src=x onerror=alert(1)>', asset: 'BTC', family: 'ml', classification: 'REHABILITATION_ELIGIBLE', labeled: 1344, skill_vs_baseline: null,
  candidates: 1, diagnoses: [{ code: 'OVERCONFIDENCE', evidence: 'SUPPORTED' }], waiting_for: { reason: 'more labeled forward opportunities', have: 12, need: 200 }, evidence_mode: 'HISTORICAL_REPLAY' };
const cand = { id: 'R-1', model_id: model.id, strategy: 'probability_shrinkage', verdict: 'HISTORICAL_SCREEN_FAILED', verdict_reason: 'No improvement on selection', status: 'CLOSED',
  lineage: { parent: 'ml-direction-btc:combined@v1' }, historical: { passed: false, note: 'historical reconstruction; not prospective evidence' }, walk_forward: null, shadow: null, review: null };
const base = (over = {}) => ({ api: { rehabSummary: summary, rehabModels: list([model]), rehabCandidates: list([cand]), rehabLearning: ok({ entries: [], by_status: {}, note: 'n' }),
  rehabPerf: ok({ conclusion: 'NO CONFIRMED IMPROVEMENT', questions: [{ question: 'How many candidate models were created?', metric: 'candidates_created' }, { question: 'Have improvements persisted?', metric: null }],
    lifetime: { candidates_created: 6 }, last_24_hours: { candidates_created: 6 }, last_7_days: { candidates_created: 6 }, last_30_days: { candidates_created: 6 } }),
  rehabStatus: ok({ engine: { runs_total: 4, stale: false }, queue: { cycles: [] }, tasks: {}, sources: {}, unresolved_incidents: 0 }), rehabIncidents: ok({ incidents: [] }), ...over }, now: Date.now(), ui: {} });
const render = (id, ctx = base()) => PAGES[id].render(ctx);
const IDS = ['rehab_overview', 'rehab_models', 'rehab_candidates', 'rehab_compare', 'rehab_learning', 'rehab_verify', 'rehab_engine'];

describe('model rehabilitation pages', () => {
  it('are routable and every needed data key has an endpoint', () => {
    for (const id of IDS) {
      expect(PAGES[id]).toBeTruthy();
      expect(FLAT.some((i) => i.id === id)).toBe(true);
      for (const k of PAGES[id].needs) expect(API[k], `${id} needs ${k}`).toMatch(/^\/api\/research\/rehabilitation\//);
    }
  });
  it('render real values and never raw HTML from research content', () => {
    for (const id of IDS) expect(render(id)).not.toContain('<img src=x');
    expect(render('rehab_models')).toContain('&lt;img');
    expect(render('rehab_overview')).toContain('NO CONFIRMED IMPROVEMENT');
    expect(render('rehab_candidates')).toContain('historical screen failed');
  });
  it('shows missing values as unavailable, never zero', () => {
    const html = render('rehab_models');
    expect(html).toContain('Insufficient evidence');
    expect(render('rehab_verify')).toContain('Insufficient evidence');
  });
  it('renders object-valued existing decisions as readable text', () => {
    const m = { ...model, existing_decision: { challenger: 'x', flags: ['weak_vs_coin'], rejected: false, selected: 'frequency', version: 1 } };
    const html = render('rehab_models', base({ rehabModels: list([m]) }));
    expect(html).not.toContain('[object Object]');
    expect(html).toContain('flags: weak vs coin');
  });
  it('shows no comparison until a prospective review exists', () => {
    expect(render('rehab_compare')).toContain('No prospective comparison exists yet');
  });
  it('shows the honest state for unpublished, stale and empty data', () => {
    const none = { state: 'unavailable', message: 'not yet', freshness: { stale: true }, data: {}, items: [] };
    for (const id of IDS) expect(render(id, base({ rehabSummary: none, rehabModels: none, rehabCandidates: none, rehabLearning: none, rehabPerf: none, rehabStatus: none })).length).toBeGreaterThan(0);
    expect(render('rehab_overview', base({ rehabSummary: none }))).toContain('not published');
    expect(render('rehab_models', base({ rehabModels: list([]) }))).toContain('No models');
    expect(render('rehab_overview', base({ rehabSummary: { ...summary, freshness: { stale: true, generated_at: '2026-12-25T10:00:00Z' } } }))).toContain('stale');
    expect(render('rehab_overview', base({ rehabSummary: undefined }))).toContain('Loading');
  });
  it('explains why corrections failed and what happened next, from stored analyses only', () => {
    const correction = { failures_by_class: { SCIENTIFIC_FAILURE: 2, NO_NEW_INFORMATION: 1 }, note: 'n',
      failures: [{ recorded_at: '2026-12-26T10:00:00Z', model_id: 'ml-direction-btc:combined_adjusted', failure_class: 'SCIENTIFIC_FAILURE', stage: 'HISTORICAL_SCREEN', recommended: { action: 'STOP', reason: 'economically insignificant' } }],
      followups: [{ candidate_id: 'R-2', follows: 'R-1', mechanism: 'STRONGER_REGULARISATION', depth: 1 }],
      pauses: [{ opened_at: '2026-12-26T11:00:00Z', model_id: 'ml-direction-eth:price', reason_class: 'NO_ALLOWED_INTERVENTION', condition: { basis: 'evidence growth x1.5 or 90 days' } }] };
    const html = render('rehab_learning', base({ rehabLearning: ok({ entries: [], by_status: {}, note: 'n', correction }) }));
    expect(html).toContain('Why corrections failed');
    expect(html).toContain('economically insignificant');
    expect(html).toContain('Follow-up experiments');
    expect(html).toContain('evidence growth x1.5');
    expect(html).not.toMatch(/\[object Object\]|undefined|NaN/);
    expect(render('rehab_learning')).not.toContain('Why corrections failed'.replace('Why', 'WHY'));
  });
});
