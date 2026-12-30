import { describe, expect, it } from 'vitest';
import { PAGES } from '../pages.js';
import { API, FLAT, NAV } from '../nav.js';
import { PROMOTION_BANNER } from '../pages-promotion.js';

// Documents shaped exactly like the promotion controller's publication (promotionlab/publish.py), built from SYNTHETIC values: these tests check rendering and honesty, not performance.
const ok = (data) => ({ state: 'ok', freshness: { stale: false }, data });
const gateReqs = [{ requirement: 'MIN_MATCHED', passed: false, detail: '60 matched opportunities, at least 100 required' }, { requirement: 'MODE_PERMITS_AUTHORISATION', passed: true, detail: 'ok' }];
const cand = (over = {}) => ({ candidate_id: 'PC-cand-001', category: 'MINIMUM_EDGE', destination: 'fusion-lab', supported: true, changes: { min_edge: [0.02, 0.021] }, parent_policy: 'primary@1', origin: 'AUTONOMOUS',
  state: 'PROSPECTIVE_SHADOW_RUNNING', history: [], bundle: { digest: 'a'.repeat(64), version: 1 }, gate: { verdict: 'GATE_BLOCKED', at_ms: 1_800_000_000_000, requirements: gateReqs }, failures: [], ...over });
const api = (over = {}) => ({
  pmSummary: ok({ mode: 'OBSERVE_ONLY', automatic_promotion_status: 'DISABLED', overall_verdict: 'LEARNING_IN_PROGRESS', plain_language: 'JEV is testing corrections in shadow and collecting prospective evidence. No improvement is established.',
    champion: 'primary@1', previous_champion: null, frozen_benchmark: 'frozen_baseline@1', candidates_by_state: { PROSPECTIVE_SHADOW_RUNNING: 1 }, requests: { issued: 0, consumed: 0, rejected: 0, rollbacks_issued: 0 },
    hard_limits: { max_leverage: 20 }, limitations: ['the independent promotion gate needs 100 matched opportunities and 16 prospective weeks'], last_autonomous_action: { at_ms: 1_800_000_000_000, candidate_id: 'PC-cand-001', to_state: 'PROSPECTIVE_SHADOW_RUNNING', reason: 'synchronised' } }),
  pmHealth: ok({ mode: 'OBSERVE_ONLY', protocol_ok: true, fusion_readable: true, receiver_present: true, cooldown_until_ms: null, last_run: { status: 'OK', started_ms: 1_800_000_000_000, finished_ms: 1_800_000_001_000 },
    producers: { fusion: { state: 'CONNECTED', records: 3, source: '/x' } }, incidents: [], pending_requests: [], track_a: { note: 'never touches Track A' } }),
  pmAudit: ok({ runs: [{ started_ms: 1_800_000_000_000, mode: 'OBSERVE_ONLY', status: 'OK', error: null }], mode_log: [] }),
  pmKnowledge: ok({ producers: [{ producer: 'fusion', name: 'Fusion candidates', connection: 'CONNECTED_AND_CONSUMED', received: 3, quarantined: 0, consumed_as_candidates: 3, evidence_classes: { PROSPECTIVE_SHADOW: 3 }, destination: 'Fusion paper policy', blockers: [], last_seen: 1_800_000_000_000 },
    { producer: 'depth-evidence', name: 'Depth evidence bridge', connection: 'CONNECTED_BUT_INELIGIBLE', received: 2, quarantined: 1, consumed_as_candidates: 0, evidence_classes: { HISTORICAL_EXECUTION_SIMULATION: 1 }, destination: 'research evidence only', blockers: ['historical evidence cannot support a paper promotion'], last_seen: 1 },
    { producer: 'analytical-models', name: 'analytical-models', connection: 'DISCONNECTED', received: 0, quarantined: 0, consumed_as_candidates: 0, evidence_classes: {}, destination: 'none', blockers: ['no adapter'], last_seen: null }],
    history: [{ first_seen_ms: 1_800_000_000_000, producer: 'fusion', source_record: 'cand-001', evidence_class: 'PROSPECTIVE_SHADOW', independent_count: 0, status: 'SCREENED' }] }),
  pmCandidates: ok({ candidates: [cand(), cand({ candidate_id: 'PC-cand-002', state: 'ROLLED_BACK', gate: null, failures: [{ classification: 'POST_PROMOTION_REGRESSION', follow_up: 'REGIME_SPECIFIC_INVESTIGATION' }] })], supported_types: ['MINIMUM_EDGE'], unsupported_types: ['ENTRY_TIMING', 'LEVERAGE_SELECTION'] }),
  pmEvidence: ok({ findings: [{ producer: 'fusion', source_record: 'cand-001', evidence_class: 'PROSPECTIVE_SHADOW', independent_count: 0, dimensions: { data_quality: 'CLEAN', downstream_feasibility: 'VERIFIED' }, permitted: { permitted: { PAPER_PROMOTION: 'NO' } } }],
    opportunities: { counted: 1, excluded: 1, scenarios_counted_as_zero_extra: 734 } }),
  pmChampions: ok({ current: { portfolio: 'fusion-challenger-001', policy: { policy_id: 'challenger-001@1', params: { min_edge: 0.021, risk_aversion: 0.9 } } }, previous: { portfolio: 'fusion-primary', policy: { policy_id: 'primary@1', params: { min_edge: 0.02, risk_aversion: 0.9 } } },
    frozen: { policy: { policy_id: 'frozen_baseline@1', params: {} } }, entries_paused: false, central: { note: 'Central is never affected.' }, bundles: [{ version: 1, policy_id: 'challenger-001@1', candidate_id: 'PC-cand-001', digest: 'b'.repeat(64), body: { changes: { min_edge: [0.02, 0.021] } }, receipt: { verified: 1 } }] }),
  pmRollbacks: ok({ checks: [{ at_ms: 1_800_000_000_000, subject: 'PC-cand-001', versus: 'primary@1', verdict: 'NOT_DETERIORATING' }], requests: [], previous_safe_policy: 'primary@1' }),
  pmLineage: ok({ items: [{ candidate_id: 'PC-cand-001', finding: { producer: 'fusion', source_record: 'cand-001', evidence_class: 'PROSPECTIVE_SHADOW' }, transitions: [{ state: 'DISCOVERED', at_ms: 1 }], requests: [{ kind: 'AUTHORISE_PROMOTION', state: 'ISSUED' }], receipts: [{ verified: 1 }], failures: [], verdict: 'LEARNING_IN_PROGRESS' }] }),
  pmImprovement: ok({ overall: 'NO_AUTONOMOUS_CHANGE', plain_language: 'JEV has not changed any policy on its own yet.', history: [], origin_counts: { AUTONOMOUS: 2 }, interventions: [{ at_ms: 1, origin: 'USER_DIRECTED', description: 'mode set', ref: 'OBSERVE_ONLY' }], note: 'infrastructure repairs are never counted' }),
  ...over,
});
const IDS = ['pm_overview', 'pm_knowledge', 'pm_pipeline', 'pm_champions', 'pm_evidence', 'pm_lineage', 'pm_rollback', 'pm_improvement', 'pm_health'];
const ctx = (over) => ({ api: api(over), now: Date.now(), ui: {} });

describe('autonomous evolution & promotion pages', () => {
  it('are routable in one group and every data key is a promotion endpoint', () => {
    expect(NAV.flatMap((g) => g.items).filter((i) => i.heading === 'Autonomous Evolution & Promotion')).toHaveLength(1);
    for (const id of IDS) {
      expect(PAGES[id], id).toBeTruthy();
      expect(FLAT.some((i) => i.id === id)).toBe(true);
      for (const k of PAGES[id].needs) expect(API[k], `${id} needs ${k}`).toMatch(/^\/api\/research\/promotion\//);
    }
  });
  it('render the published shape without placeholder text and carry the read-only banner, also when gated', () => {
    for (const id of IDS) {
      const html = PAGES[id].render(ctx());
      expect(html, id).toContain(PROMOTION_BANNER);
      expect(html, id).not.toMatch(/\[object Object\]|undefined|NaN|Infinity/);
      const gated = PAGES[id].render(ctx(Object.fromEntries(PAGES[id].needs.map((k) => [k, { state: 'unavailable', message: 'x', data: {} }]))));
      expect(gated, id).toContain(PROMOTION_BANNER);
    }
  });
  it('answers the headline question in plain language and never claims improvement without evidence', () => {
    const html = PAGES.pm_overview.render(ctx());
    expect(html).toContain('Is JEV currently improving');
    expect(html).toContain('No improvement is established');
    expect(html).toContain('16 prospective weeks');
    expect(html).not.toContain('Verified autonomous improvement');
  });
  it('has no control that could promote, roll back, edit or override anything', () => {
    for (const id of IDS) {
      const html = PAGES[id].render(ctx());
      expect(html, id).not.toMatch(/<button|<form|<input|<select|onclick=/i);
    }
  });
  it('shows exactly which requirements remain and distinguishes connected-but-ineligible producers', () => {
    const html = PAGES.pm_pipeline.render(ctx());
    expect(html).toContain('Remaining requirements');
    expect(html).toContain('min matched');
    expect(html).not.toContain('mode permits authorisation');
    const kc = PAGES.pm_knowledge.render(ctx());
    expect(kc).toContain('connected but ineligible');
    expect(kc).toContain('disconnected');
    expect(kc).toContain('historical evidence cannot support a paper promotion');
  });
  it('lists unsupported candidate types as such', () => {
    const html = PAGES.pm_pipeline.render(ctx());
    expect(html).toContain('entry timing');
    expect(html).toContain('leverage selection');
  });
  it('shows the champion diff and the activation receipt, and says Central is unaffected', () => {
    const html = PAGES.pm_champions.render(ctx());
    expect(html).toContain('challenger-001@1');
    expect(html).toContain('primary@1');
    expect(html).toContain('Verified');
    expect(html).toContain('Central is never affected');
  });
  it('shows nothing numeric for an empty controller and says so', () => {
    const none = { pmCandidates: ok({ candidates: [], supported_types: [], unsupported_types: [] }), pmLineage: ok({ items: [] }), pmRollbacks: ok({ checks: [], requests: [], previous_safe_policy: null }) };
    expect(PAGES.pm_pipeline.render(ctx(none))).toContain('No candidates yet');
    expect(PAGES.pm_lineage.render(ctx(none))).toContain('No lineage yet');
    expect(PAGES.pm_rollback.render(ctx(none))).toContain('no policy has been promoted');
  });
  it('shows what the counts really are, never zero for an unknown, and never lets reporting-only findings read as blocking', () => {
    const integrity = ok({ census: [
      { component: 'decision-evaluation', available: true, raw_records: 432, unique_observations: 196, unique_opportunities: 185, independent_evidence: 185, redundant_revisions: 236, empty_evidence: null, quarantined_evidence: null },
      { component: 'leverage', available: false, reason: 'not readable', raw_records: null, unique_observations: null, unique_opportunities: null, independent_evidence: null }],
    findings: [{ finding_id: 'IF-1', component: 'decision-evaluation', kind: 'REDUNDANT_REVISIONS', severity: 'MEDIUM', state: 'CLOSED', material: false, observed: '432 revisions hold 196 distinct contents' },
      { finding_id: 'IF-2', component: 'studies', kind: 'STUDY_POPULATION_OVERLAP', severity: 'HIGH', state: 'GATE_BLOCKED', material: true, observed: '6944 study records describe 3472 opportunities' }], open: ['IF-2'], definitions: { note: 'unknown values are shown as not available, never as zero' } });
    const html = PAGES.pm_improvement.render(ctx({ pmIntegrity: integrity }));
    expect(html).toContain('Integrity investigations (1 open)');
    expect(html).toContain('No (reporting only)');
    expect(html).toContain('Yes, until verified');
    expect(html).toContain('Unavailable');
    expect(html).not.toMatch(/\[object Object\]|undefined|NaN|Infinity/);
    expect(PAGES.pm_improvement.render(ctx({ pmIntegrity: { state: 'unavailable', data: {} } }))).toContain('publisher upgrade pending');
  });
  it('escapes everything it receives', () => {
    const html = PAGES.pm_health.render(ctx({ pmHealth: ok({ mode: 'OBSERVE_ONLY', protocol_ok: true, fusion_readable: true, receiver_present: true, producers: {}, pending_requests: [], track_a: {},
      incidents: [{ at_ms: 1, kind: 'X', ref: '"><script>', detail: '<img src=x onerror=1>' }] }) }));
    expect(html).not.toContain('<img src=x');
    expect(html).not.toContain('<script>');
  });
});
