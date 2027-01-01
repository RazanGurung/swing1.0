import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { PAGES } from '../pages.js';
import { API, FLAT, NAV } from '../nav.js';
import { runEvidence } from '../engine-health.js';

// Real engine snapshots produced from SYNTHETIC ledgers (never production data).
const fx = (p) => JSON.parse(readFileSync(new URL(`./fixtures/${p}.json`, import.meta.url), 'utf8'));
const env = (p, extra = {}) => ({ state: 'ok', freshness: { stale: false, age_seconds: 60, generated_at: '2026-12-25T18:00:00Z' }, data: fx(p).data, ...extra });
const ok = (data) => ({ state: 'ok', freshness: { stale: false, age_seconds: 60, generated_at: '2026-12-25T18:00:00Z' }, data });
const rehabSummary = ok({
  monitored_models: 20, underperforming: 0, eligible: 2, awaiting_evidence: 18, candidates_generated: 6, failed: 6, in_shadow: 0, successful: 0, shadow_predictions: 0, open_cycles: 0,
  conclusion: 'NO CONFIRMED IMPROVEMENT', engine: { software: 'r', protocol: 'p', last_success: '2026-12-25T17:55:00Z', last_attempt: '2026-12-25T18:00:00Z', last_attempt_status: 'RUNNING' },
});
const base = () => ({
  rehabSummary, rehabStatus: ok({ unresolved_incidents: 0, production_activation: 'disabled by protocol (level 3)', engine: {} }), rehabLearning: ok({ entries: [{ id: 'm1', conclusion: 'Shrinkage did not help', status: 'CLOSED', evidence_n: 12, recorded_at: '2026-12-25T10:00:00Z' }] }),
  wtSummary: env('weighting/summary'), wtStatus: env('weighting/status'), wtLearning: env('weighting/learning'), wtNet: env('weighting/netpaper'),
  rkSummary: env('risk/summary'), rkStatus: env('risk/status'), rkLearning: env('risk/learning'),
  exSummary: env('execution/summary'), exStatus: env('execution/status'), exLearning: env('execution/learning'),
  rgSummary: env('regime/summary'), rgHealth: env('regime/health'), rgLearning: env('regime/learning'),
  central: env('api-central'),
});
const ctx = (over = {}) => ({ api: { ...base(), ...over }, now: Date.now(), ui: {} });
const render = (over) => PAGES.intel_overview.render(ctx(over));

describe('intelligence overview', () => {
  it('is routable and every data key maps to a real endpoint', () => {
    expect(PAGES.intel_overview).toBeTruthy();
    expect(FLAT.some((i) => i.id === 'intel_overview')).toBe(true);
    expect(NAV.find((g) => g.group === '01 Executive Overview').items.some((i) => i.id === 'intel_overview')).toBe(true);
    for (const k of PAGES.intel_overview.needs) expect(API[k], k).toMatch(/^\/api\/research\//);
  });
  it('renders all five engines and Central without placeholder text', () => {
    const html = render();
    for (const n of ['Model Rehabilitation', 'Dynamic Model Weighting', 'Risk &amp; Capital Intelligence', 'Entry &amp; Exit Intelligence', 'Market Regime Intelligence', 'Central Intelligence']) expect(html).toContain(n);
    expect(html).not.toMatch(/\[object Object\]|undefined|NaN|Infinity/);
  });
  it('labels active versus experimental and never calls an experiment active', () => {
    const html = render();
    expect(html).toContain('Active paper portfolio');
    expect(html).toContain('Shadow research only');
    expect(html).toContain('Integration disabled');
    expect(html).toMatch(/none of them changes a Central order/i);
  });
  it('computes counts from the snapshots, never hardcoded', () => {
    const a = render();
    const b = render({ rehabSummary: ok({ ...rehabSummary.data, monitored_models: 7 }) });
    expect(a).toContain('>20<');
    expect(b).toContain('>7<');
  });
  it('does not add counts of different kinds together', () => {
    const html = render();
    expect(html).toContain('not independent');
    expect(html).toContain('never added together');
    expect(html).toContain('The independent unit of evidence');
  });
  it('does not misreport a RUNNING snapshot as a live running engine', () => {
    const html = render();
    expect(html).not.toMatch(/currently running|(?<!that an )engine is running/i);
    expect(html).toMatch(/published (while|during) a run/i);
  });
  it('lists financial portfolios without ranking them', () => {
    const html = render();
    expect(html).toContain('listed, never ranked');
    expect(html).not.toMatch(/leaderboard|best performing/i);
  });
  it('keeps the others working when one engine is unavailable', () => {
    for (const key of [['rehabSummary', 'rehabStatus', 'rehabLearning'], ['wtSummary', 'wtStatus', 'wtLearning', 'wtNet'], ['rkSummary', 'rkStatus', 'rkLearning'], ['exSummary', 'exStatus', 'exLearning'], ['rgSummary', 'rgHealth', 'rgLearning']]) {
      const over = Object.fromEntries(key.map((k) => [k, { state: 'unavailable', message: 'x', data: {}, freshness: { stale: true } }]));
      const html = render(over);
      expect(html).toContain('Report unavailable');
      expect(html.length).toBeGreaterThan(1500);
      expect(html).not.toMatch(/\[object Object\]|undefined|NaN/);
    }
  });
  it('shows a stale snapshot as stale', () => {
    const stale = { ...env('risk/summary'), freshness: { stale: true, age_seconds: 99999, generated_at: '2026-12-20T00:00:00Z' } };
    const stat = { ...env('risk/status'), freshness: { stale: true, age_seconds: 99999, generated_at: '2026-12-20T00:00:00Z' } };
    expect(render({ rkSummary: stale, rkStatus: stat })).toContain('Report stale');
  });
  it('shows empty evidence as waiting, not as zero results or errors', () => {
    const html = render({ rehabLearning: ok({ entries: [] }), wtLearning: ok({ entries: [] }), rkLearning: ok({ findings: [], memory: [] }), exLearning: ok({ findings: [] }), rgLearning: ok({ memory: [] }) });
    expect(html).toContain('Nothing has been recorded yet');
  });
  it('escapes hostile text from a published finding', () => {
    const html = render({ rehabLearning: ok({ entries: [{ id: 'x', conclusion: '<img src=x onerror=alert(1)>', status: 'CLOSED' }] }) });
    expect(html).not.toContain('<img src=x');
    expect(html).toContain('&lt;img');
  });
  it('shows Central paper equity and a derived (not published) net result', () => {
    const html = render();
    expect(html).toContain('equity − initial');
  });
  it('does not show unfinished engines as operational', () => {
    const html = render();
    // All five finished engines have their own navigation group; a Trade Attribution engine does not exist yet and must not appear.
    expect(html).not.toMatch(/Trade Attribution/);
    expect(NAV.some((g) => /Attribution/.test(g.group) || g.items.some((i) => /Attribution/.test(i.heading || '')))).toBe(false);
  });
  it('covers exactly the five finished engines, each with a navigation group and an overview link', () => {
    const groups = NAV.flatMap((g) => g.items).map((i) => i.engine || i.heading).filter(Boolean);
    for (const g of ['Model Rehabilitation', 'Dynamic Model Weighting', 'Risk & Capital Intelligence', 'Entry & Exit Intelligence', 'Market Regime Intelligence']) expect(groups, g).toContain(g);
    const html = render();
    for (const page of ['rehab_overview', 'wt_overview', 'rk_overview', 'ex_overview', 'mr_overview']) expect(html, page).toContain(`data-rl-go="${page}"`);
  });
  it('states the shadow-only mode for the new engines and does not present regime or execution results as improvements', () => {
    const html = render();
    expect(html.match(/Shadow research only/g).length).toBeGreaterThanOrEqual(5);
    expect(html).toMatch(/Insufficient evidence/i);
    expect(html).not.toMatch(/validated improvement/i);
  });
});

describe('experimental labelling', () => {
  it('puts the same shadow-research statement on every experimental page', () => {
    const a = {
      ...base(), wtCurrent: env('weighting/current'), wtReliability: env('weighting/reliability'), wtCorr: env('weighting/correlations'), wtRegimes: env('weighting/regimes'),
      wtPolicies: { state: 'ok', freshness: { stale: false }, items: fx('weighting/policies').items }, wtComparisons: env('weighting/comparisons'), wtDiag: env('weighting/diagnostics'),
      wtPerf: env('weighting/performance'), wtIncidents: env('weighting/incidents'), rkCurrent: env('risk/current-risk'), rkLeverage: env('risk/leverage'),
    };
    for (const id of ['rehab_overview', 'wt_overview', 'wt_weights', 'wt_reliability', 'wt_compare', 'wt_engine', 'rk_overview', 'rk_current', 'rk_leverage', 'rk_engine']) {
      const html = PAGES[id].render({ api: a, now: Date.now(), ui: {} });
      expect(html, id).toContain('SHADOW RESEARCH ONLY');
    }
  });
});

describe('degraded snapshots', () => {
  it('never renders an engine page from a mixed-generation snapshot', () => {
    const resp = { state: 'degraded', message: 'being replaced', data: {}, freshness: { stale: false } };
    const html = PAGES.rk_overview.render(ctx({ rkSummary: resp, rkStatus: resp }));
    expect(html).toContain('being republished');
    expect(html).not.toContain('Policies, lifetime');
  });
  it('labels it on the overview without hiding the other engines', () => {
    const resp = { state: 'degraded', message: 'm', data: {}, freshness: { stale: false } };
    const html = render({ rkSummary: resp });
    expect(html).toContain('Snapshot inconsistent');
    expect(html).toContain('Dynamic Model Weighting');
  });
});

describe('execution evidence', () => {
  it('separates the facts and never says a stale RUNNING snapshot is running', () => {
    const x = runEvidence({ last_success: 'a', last_attempt: 'b', last_attempt_status: 'RUNNING' }, { age_seconds: 4000, stale: true, generated_at: 'c' });
    expect(x.lastCompleted).toBe('a');
    expect(x.lastAttempted).toBe('b');
    expect(x.interpretation).toMatch(/too old to show that anything is running now/);
  });
  it('flags a derived next run and reports a failed attempt', () => {
    const x = runEvidence({ last_attempt_status: 'FAILED', next_expected: { at: 't', derived_from: 'timer calendar' } }, { age_seconds: 5 });
    expect(x.nextDerived).toBe(true);
    expect(x.tone).toBe('warn');
  });
  it('invents nothing when no evidence exists', () => {
    const x = runEvidence({}, null);
    expect(x.lastCompleted).toBeNull();
    expect(x.interpretation).toMatch(/not published any execution evidence/);
  });
});
