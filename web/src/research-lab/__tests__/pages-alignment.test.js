// Prepared during the testing freeze; NOT yet executed.
import { describe, it, expect } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import { PAGES } from '../pages.js';
import { classify, decisionLineage } from '../pages-lifecycle.js';
import { fusionMembers, explicitRegistryLink } from '../pages-specialists.js';
import { deriveArchitecture } from '../architecture.js';

const F = path.join(__dirname, 'fixtures');
const rd = (p) => { const f = path.join(F, p); if (!fs.existsSync(f)) return null; const j = JSON.parse(fs.readFileSync(f, 'utf8')); return { state: 'ok', data: j.data ?? j, freshness: { stale: false, generated_at: j.generated_at } }; };
const api = () => ({ fuStatus: rd('fusion/status.json'), fuOverview: rd('fusion/overview.json'), fuHealth: rd('fusion/health.json'), fuContrib: rd('fusion/contributions.json'), fuVerify: rd('fusion/verification.json'),
  fuDecisions: rd('fusion/decisions.json'), fuCorrections: rd('fusion/corrections.json'), rgCurrent: rd('regime/current.json'), wtCurrent: rd('weighting/current.json'), wtReliability: rd('weighting/reliability.json'),
  deQuestions: rd('decision-evaluation/questions.json'), deLineage: rd('decision-evaluation/lineage.json'), deEvolution: rd('decision-evaluation/evolution.json'), deHealth: rd('decision-evaluation/health.json'), models: rd('models.json') });

describe('classification', () => {
  it('distinguishes zero from not published', () => {
    expect(classify({ count: 0 })).toBe('WAITING_FOR_EVIDENCE');
    expect(classify({ count: null, published: false })).toBe('CONFIGURED_UNCONFIRMED');
    expect(classify({ count: 3 })).toBe('CONFIRMED_BY_RECORDS');
    expect(classify({ count: null, inSource: 'unknown', published: false })).toBe('UNSUPPORTED_BY_PUBLICATIONS');
    expect(classify({ count: 0, inSource: false })).toBe('MISSING');
  });
  it('an empty step is disabled, a step with records stays confirmed', () => {
    expect(classify({ count: 0, disabled: true })).toBe('DISABLED');
    expect(classify({ count: 4, disabled: true })).toBe('CONFIRMED_BY_RECORDS');
  });
});

describe('specialist profiles', () => {
  it('keeps registered models and Fusion members as separate populations', () => {
    const a = api();
    const members = fusionMembers(a);
    expect(members.length).toBeGreaterThan(0);
    for (const m of members) expect(explicitRegistryLink(m.name, a)).toBeNull(); // fixtures: no id equals a member name
    const h = PAGES.ux_specialists.render({ api: a, ui: { sp: members[0].name } });
    expect(h).toContain('No explicit link to a registry model is published');
    expect(h).not.toMatch(/undefined|NaN|\[object/);
  });
});

describe('decision lineage', () => {
  it('follows identity only and reports what is missing', () => {
    const a = api();
    const rid = a.deQuestions.data.items[0].body.decision_references[0];
    expect(decisionLineage(a, { review_id: rid }).proposals.length).toBeGreaterThan(0);
    const none = decisionLineage(a, { review_id: 'R-not-cited' });
    expect(none.proposals).toHaveLength(0);
    expect(none.missing.length).toBeGreaterThan(0);
    expect(decisionLineage(a, null).missing.length).toBeGreaterThan(0);
  });
});

describe('availability is not consultation', () => {
  it('reports AVAILABLE_UNCONFIRMED when an engine was available but never consulted', () => {
    const a = api();
    for (const d of a.fuDecisions.data.items) for (const e of d.engines || []) if (e.engine === 'risk') { e.status = 'AVAILABLE'; e.used = false; e.fallback = null; }
    a.fuContrib.data.engines.risk = { decisions: 2, used: 0, fallbacks: {} };
    expect(deriveArchitecture(a).connections.find((c) => c.id === 'c15').conn.status).toBe('AVAILABLE_UNCONFIRMED');
  });
});

describe('production-shaped evidence (synthetic input, not product values)', () => {
  const prod = () => {
    const a = api();
    a.fuContrib.data.engines = { rehabilitation: { decisions: 68, used: 68, fallbacks: {} }, knowledge: { decisions: 68, used: 68, fallbacks: { EMPTY_POLICY_NO_ACTIVE_RULES: 68 } }, regime: { decisions: 68, used: 40, fallbacks: { REGIME_UNKNOWN: 28 } },
      weighting: { decisions: 68, used: 0, fallbacks: { CONSERVATIVE_BASELINE: 68 } }, risk: { decisions: 68, used: 0, fallbacks: { NOT_REACHED: 68 } }, execution: { decisions: 68, used: 0, fallbacks: { NOT_REACHED: 68 } } };
    a.fuContrib.data.effects = { 'fusion-ablation-no-rehabilitation': { kind: 'ABLATION', matched: 68, forecast_changed: 30, uncertainty_changed: 30, action_changed: 0, size_changed: 0 },
      'fusion-ablation-no-weighting': { kind: 'ABLATION', matched: 68, forecast_changed: 0, uncertainty_changed: 68, action_changed: 0, size_changed: 0 } };
    a.deHealth = { state: 'ok', data: { health: { state: 'WATCH', findings: [{ code: 'FUSION_ABSTENTION_REPLAY_STALLED', severity: 'WATCH', detail: 'x' }] } }, freshness: { stale: false } };
    a.deSummary = { state: 'ok', data: { generated_at: '2027-01-01T00:00:00Z' }, freshness: { stale: false } };   // the component's own publication is present and fresh, so health is what lowers the status
    a.evaluation = null; return a;
  };
  it('separates consulted, available-but-unused, and influential', () => {
    const by = Object.fromEntries(deriveArchitecture(prod()).components.map((c) => [c.id, c]));
    expect(by.rehab.connected.status).toBe('CONSUMPTION_CONFIRMED');
    expect(by.rehab.contributing.status).toBe('FORECAST_CHANGED');
    expect(by.weighting.connected.status).not.toBe('CONSUMPTION_CONFIRMED');
    expect(by.weighting.contributing.detail).toMatch(/fallback path, not a working component/);
    expect(by.knowledge.contributing.status).toBe('CONSULTED_NO_OBSERVED_EFFECT');
    expect(by.risk.connected.status).not.toBe('CONSUMPTION_CONFIRMED');
  });
  it('application health outranks a healthy timer', () => {
    expect(deriveArchitecture(prod()).components.find((c) => c.id === 'evaluation').running.status).toBe('DEGRADED');
  });
  it('keeps promotion findings and the Fusion knowledge policy as two components', () => {
    const ids = deriveArchitecture({}).components.map((c) => c.id);
    expect(ids).toContain('knowledge'); expect(ids).toContain('findings');
  });
});

describe('overview and lifecycle pages', () => {
  it('render all six overview sections and the pipelines without unresolved tokens', () => {
    const a = api();
    const h = PAGES.ux_executive.render({ api: a, ui: {} });
    for (const t of ['System operational status', 'Interactive intelligence workflow', 'Central Brain financial performance', 'BTC and ETH assessments', 'What JEV is learning', 'What requires attention']) expect(h).toContain(t);
    expect(h).toContain('not live recommendations');
    for (const id of ['ux_correction_flow', 'ux_research_flow']) expect(PAGES[id].render({ api: a, ui: {} })).not.toMatch(/undefined|NaN|\[object/);
  });
});
