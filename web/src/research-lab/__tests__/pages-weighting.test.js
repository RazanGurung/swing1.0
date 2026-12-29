import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { PAGES } from '../pages.js';
import { API, FLAT, NAV } from '../nav.js';

// Snapshots produced by the real weighting engine from a SYNTHETIC Central ledger (never production data).
const snap = (n) => JSON.parse(readFileSync(new URL(`./fixtures/weighting/${n}.json`, import.meta.url), 'utf8'));
const env = (n) => { const f = snap(n); return f.items ? { state: 'ok', freshness: { stale: false }, items: f.items } : { state: 'ok', freshness: { stale: false }, data: f.data }; };
const api = () => ({
  wtSummary: env('summary'), wtCurrent: env('current'), wtReliability: env('reliability'), wtCorr: env('correlations'), wtRegimes: env('regimes'), wtPolicies: env('policies'),
  wtComparisons: env('comparisons'), wtLearning: env('learning'), wtPerf: env('performance'), wtStatus: env('status'), wtIncidents: env('incidents'),
  wtDiag: env('diagnostics'), wtNet: env('netpaper'), wtIntegrations: env('integrations'),
});
const ctx = (over = {}) => ({ api: { ...api(), ...over }, now: Date.now(), ui: {} });
const IDS = ['wt_overview', 'wt_weights', 'wt_reliability', 'wt_regimes', 'wt_compare', 'wt_diagnostics', 'wt_netroi', 'wt_learning', 'wt_engine'];

describe('dynamic model weighting pages', () => {
  it('are routable, grouped, and every data key has a weighting endpoint', () => {
    expect(NAV.some((g) => g.items.some((i) => i.heading === 'Dynamic Model Weighting'))).toBe(true);
    for (const id of IDS) {
      expect(PAGES[id]).toBeTruthy();
      expect(FLAT.some((i) => i.id === id)).toBe(true);
      for (const k of PAGES[id].needs) expect(API[k], `${id} needs ${k}`).toMatch(/^\/api\/research\/weighting\//);
    }
  });
  it('render the engine’s real snapshot shape without placeholder text', () => {
    for (const id of IDS) {
      const html = PAGES[id].render(ctx());
      expect(html.length, id).toBeGreaterThan(200);
      expect(html, id).not.toMatch(/\[object Object\]|undefined|NaN/);
    }
  });
  it('states that nothing is active and Central stays the only live weighting', () => {
    expect(PAGES.wt_overview.render(ctx())).toContain('Shadow mode only');
    expect(PAGES.wt_weights.render(ctx())).toContain('Central (active)');
  });
  it('lists every model with Central’s weight beside the shadow policies', () => {
    const html = PAGES.wt_weights.render(ctx());
    for (const m of ['Price', 'Activity', 'Combined', 'Structure', 'Levels', 'Volume reference']) expect(html.toLowerCase()).toContain(m.toLowerCase());
    expect(html).toContain('equal family');
    expect(html).toMatch(/All \d+ shadow policies/);
  });
  it('never shows an unmeasured value as zero', () => {
    const c = snap('correlations');
    c.data.assets.BTC.pairs[0].forecast_correlation = null;
    const html = PAGES.wt_reliability.render(ctx({ wtCorr: { state: 'ok', freshness: { stale: false }, data: c.data } }));
    expect(html).toContain('Insufficient evidence');
    const r = snap('reliability');
    r.data.assets.BTC[0].skill_vs_coin = null;
    expect(PAGES.wt_reliability.render(ctx({ wtReliability: { state: 'ok', freshness: { stale: false }, data: r.data } }))).toContain('Insufficient evidence');
  });
  it('shows the regime matrix when labels are connected and a visible not-connected state when they are not', () => {
    const html = PAGES.wt_regimes.render(ctx());
    expect(html).toContain('CONNECTED');
    expect(html).toContain('BTC skill by regime');
    expect(html).toContain('regime-v1');
    const r = snap('regimes');
    const off = { ...r.data, status: 'NOT_CONNECTED', matrix: {}, taxonomy: null, labelled_observations: null, policies: [], provenance: {} };
    const html2 = PAGES.wt_regimes.render(ctx({ wtRegimes: { state: 'ok', freshness: { stale: false }, data: off } }));
    expect(html2).toMatch(/NOT CONNECTED/i);
    expect(html2).toContain('Nothing is simulated');
  });
  it('separates historical reconstruction from prospective evidence and points to the net ROI page for financial results', () => {
    const html = PAGES.wt_compare.render(ctx());
    expect(html).toContain('Historical reconstruction (not prospective)');
    expect(html).toContain('Net paper performance is reported');
    expect(html).toContain('No review has completed');
  });
  it('labels every diagnostic window preliminary and never as confirmed improvement', () => {
    const html = PAGES.wt_diagnostics.render(ctx());
    expect(html).toContain('PRELIMINARY');
    expect(html).toContain('not statistically confirmed');
    for (const w of ['24 hours', '7 days', '30 days', '60 days', 'Lifetime']) expect(html).toContain(w);
    expect(html).toContain('16');
    expect(html).not.toMatch(/accepted|verified improvement|proven/i);
  });
  it('answers the net ROI question against Central, equal weighting and the individual models', () => {
    const html = PAGES.wt_netroi.render(ctx());
    expect(html).toContain('Do dynamic weighting policies improve net ROI?');
    for (const t of ['Central Intelligence (actual trades)', 'Equal weighting', 'Individual models', 'Dynamic weighting policies', 'Paired net PnL comparisons']) expect(html).toContain(t);
    expect(html).toContain('never changes a verdict');
    expect(html).toMatch(/budget stop/i);
  });
  it('shows no net ROI table, and no zero, when there are no reference trades', () => {
    const n = snap('netpaper');
    const bare = { status: 'NO_REFERENCE_TRADES', answer: 'INSUFFICIENT_EVIDENCE', answer_note: 'Central has not closed a paper trade yet.', label: n.data.label, strategies: [] };
    const html = PAGES.wt_netroi.render(ctx({ wtNet: { state: 'ok', freshness: { stale: false }, data: bare } }));
    expect(html).toContain('INSUFFICIENT EVIDENCE');
    expect(html).not.toContain('<table');
    expect(html).not.toMatch(/\+0\.00%/);
  });
  it('lists each optional integration with its contract and what it is used for', () => {
    const html = PAGES.wt_engine.render(ctx());
    expect(html).toContain('regime-v1');
    expect(html).toContain('Used by weighting');
    expect(html).toContain('rehabilitation-v1');
    expect(html).toContain('attribution-v1');
  });
  it('escapes research text instead of rendering it', () => {
    const p = snap('policies');
    p.items[0].id = '<img src=x onerror=alert(1)>';
    const html = PAGES.wt_compare.render(ctx({ wtPolicies: { state: 'ok', freshness: { stale: false }, items: p.items } }));
    expect(html).not.toContain('<img src=x');
    expect(html).toContain('&lt;img');
  });
  it('handles unavailable, empty and stale states honestly', () => {
    for (const id of IDS) {
      const a = Object.fromEntries(Object.keys(api()).map((k) => [k, { state: 'unavailable', message: 'not published' }]));
      expect(PAGES[id].render({ api: a, now: Date.now(), ui: {} }), id).toContain('not published');
    }
    const stale = { ...env('summary'), freshness: { stale: true, generated_at: '2026-12-01T00:00:00Z' } };
    expect(PAGES.wt_overview.render(ctx({ wtSummary: stale }))).toContain('stale');
  });
});
