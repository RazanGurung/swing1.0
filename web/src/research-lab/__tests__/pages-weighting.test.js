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
});
const ctx = (over = {}) => ({ api: { ...api(), ...over }, now: Date.now(), ui: {} });
const IDS = ['wt_overview', 'wt_weights', 'wt_reliability', 'wt_regimes', 'wt_compare', 'wt_learning', 'wt_engine'];

describe('dynamic model weighting pages', () => {
  it('are routable, grouped, and every data key has a weighting endpoint', () => {
    expect(NAV.some((g) => g.group === 'Dynamic Model Weighting')).toBe(true);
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
    expect(html).toContain('All 13 shadow policies');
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
  it('keeps regime weighting visibly not connected rather than inventing a matrix', () => {
    const html = PAGES.wt_regimes.render(ctx());
    expect(html).toMatch(/NOT CONNECTED/i);
    expect(html).toContain('Nothing is simulated');
  });
  it('separates historical reconstruction from prospective evidence and marks financial results not connected', () => {
    const html = PAGES.wt_compare.render(ctx());
    expect(html).toContain('Historical reconstruction (not prospective)');
    expect(html).toContain('Not connected');
    expect(html).toContain('No review has completed');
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
