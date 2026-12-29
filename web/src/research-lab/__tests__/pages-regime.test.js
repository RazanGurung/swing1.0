import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { PAGES } from '../pages.js';
import { API, FLAT, NAV } from '../nav.js';

// Snapshots produced by the real regime engine from SYNTHETIC candles (never production data).
const snap = (n) => JSON.parse(readFileSync(new URL(`./fixtures/regime/${n}.json`, import.meta.url), 'utf8'));
const env = (n) => ({ state: 'ok', freshness: { stale: false }, data: snap(n).data });
const api = () => ({
  rgSummary: env('summary'), rgCurrent: env('current'), rgTimeline: env('timeline'), rgTransitions: env('transitions'), rgForecasts: env('forecasts'),
  rgModels: env('model-context'), rgRisk: env('risk-context'), rgExecution: env('execution-context'), rgTrades: env('performance'), rgLearning: env('learning'),
  rgExperiments: env('experiments'), rgEvaluation: env('evaluation'), rgIntegrations: env('integrations'), rgHealth: env('health'),
});
const ctx = (over = {}) => ({ api: { ...api(), ...over }, now: Date.now(), ui: {} });
const IDS = ['mr_overview', 'mr_timeline', 'mr_transitions', 'mr_models', 'mr_integration', 'mr_risk', 'mr_trades', 'mr_learning', 'mr_eval', 'mr_health'];

describe('market regime intelligence pages', () => {
  it('are routable, grouped, and every data key has a regime endpoint', () => {
    expect(NAV.some((g) => g.items.some((i) => i.heading === 'Market Regime Intelligence'))).toBe(true);
    for (const id of IDS) {
      expect(PAGES[id]).toBeTruthy();
      expect(FLAT.some((i) => i.id === id)).toBe(true);
      for (const k of PAGES[id].needs) expect(API[k], `${id} needs ${k}`).toMatch(/^\/api\/research\/regime\//);
    }
  });
  it('render the engine’s real snapshot shape without placeholder text', () => {
    for (const id of IDS) {
      const html = PAGES[id].render(ctx());
      expect(html.length, id).toBeGreaterThan(200);
      expect(html, id).not.toMatch(/\[object Object\]|undefined|NaN|Infinity/);
    }
  });
  it('states shadow-only operation on every page', () => {
    for (const id of IDS) {
      const html = PAGES[id].render(ctx());
      expect(html, id).toContain('SHADOW RESEARCH ONLY');
      expect(html, id).toContain('NO ACTIVE TRADING INFLUENCE');
    }
  });
  it('never claims validated improvement without a completed review', () => {
    const html = PAGES.mr_overview.render(ctx());
    expect(html).toMatch(/Insufficient evidence/i);
    expect(html).not.toMatch(/Validated improvement/i);
  });
  it('labels confidence as uncalibrated and keeps reconstruction apart from prospective evidence', () => {
    expect(PAGES.mr_overview.render(ctx())).toMatch(/uncalibrated margin/);
    const html = PAGES.mr_timeline.render(ctx());
    expect(html).toMatch(/Historical reconstruction/);
    expect(html).toMatch(/never counted as prospective evidence/);
  });
  it('shows missing evidence honestly instead of zero', () => {
    const html = PAGES.mr_integration.render(ctx());
    expect(html).toMatch(/Awaiting data|rl-absent/);
    expect(PAGES.mr_models.render(ctx({ rgModels: { state: 'ok', freshness: {}, data: { models_by_regime: { rows: [], unlabelled: 0 } } } }))).toMatch(/No settled model observation/);
  });
  it('shows the 20× ceiling on the risk page and no control that could trade', () => {
    const html = PAGES.mr_risk.render(ctx());
    expect(html).toMatch(/20×/);
    expect(html).not.toMatch(/<button|<form|<input/i);
  });
  it('degrades to an explicit state when a snapshot is unavailable, degraded or stale', () => {
    for (const state of ['unavailable', 'degraded', 'invalid']) {
      const html = PAGES.mr_overview.render(ctx({ rgSummary: { state, message: 'x', data: {} } }));
      expect(html).toMatch(/not published|republished|rejected/);
    }
    const stale = PAGES.mr_timeline.render(ctx({ rgTimeline: { ...env('timeline'), freshness: { stale: true, generated_at: '2021-02-10T12:00:00Z' } } }));
    expect(stale).toMatch(/stale/);
  });
  it('escapes untrusted text', () => {
    const d = snap('health').data;
    d.sources = [{ source: '<img src=x onerror=alert(1)>', status: 'available', detail: '<script>1</script>', latest_source_ms: 1 }];
    const html = PAGES.mr_health.render(ctx({ rgHealth: { state: 'ok', freshness: {}, data: d } }));
    expect(html).not.toMatch(/<img src=x|<script>1/);
  });
});
