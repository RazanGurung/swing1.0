import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { PAGES } from '../pages.js';
import { API, FLAT, NAV } from '../nav.js';

// Snapshots produced by the real risk engine from a SYNTHETIC Central ledger (never production data).
const snap = (n) => JSON.parse(readFileSync(new URL(`./fixtures/risk/${n}.json`, import.meta.url), 'utf8'));
const env = (n) => ({ state: 'ok', freshness: { stale: false }, data: snap(n).data });
const api = () => ({
  rkSummary: env('summary'), rkStatus: env('status'), rkCurrent: env('current-risk'), rkLeverage: env('leverage'), rkAllocation: env('allocation'),
  rkPortfolios: env('portfolios'), rkDrawdown: env('drawdown'), rkComparisons: env('comparisons'), rkLearning: env('learning'), rkIncidents: env('incidents'), rkTrades: env('trades'),
});
const ctx = (over = {}) => ({ api: { ...api(), ...over }, now: Date.now(), ui: {} });
const IDS = ['rk_overview', 'rk_current', 'rk_leverage', 'rk_allocation', 'rk_drawdown', 'rk_compare', 'rk_trades', 'rk_learning', 'rk_engine'];

describe('risk and capital intelligence pages', () => {
  it('are routable, grouped, and every data key has a risk endpoint', () => {
    expect(NAV.some((g) => g.items.some((i) => i.heading === 'Risk & Capital Intelligence'))).toBe(true);
    for (const id of IDS) {
      expect(PAGES[id]).toBeTruthy();
      expect(FLAT.some((i) => i.id === id)).toBe(true);
      for (const k of PAGES[id].needs) expect(API[k], `${id} needs ${k}`).toMatch(/^\/api\/research\/risk\//);
    }
  });
  it('render the engine’s real snapshot shape without placeholder text', () => {
    for (const id of IDS) {
      const html = PAGES[id].render(ctx());
      expect(html.length, id).toBeGreaterThan(200);
      expect(html, id).not.toMatch(/\[object Object\]|undefined|NaN|Infinity/);
    }
  });
  it('shows the shadow-only indicator and the 20× ceiling on every page', () => {
    for (const id of IDS) {
      const html = PAGES[id].render(ctx());
      expect(html, id).toContain('SHADOW RESEARCH ONLY');
      expect(html, id).toMatch(/20×/);
    }
  });
  it('never claims an improvement without a completed review', () => {
    const html = PAGES.rk_overview.render(ctx());
    expect(html).toContain('Insufficient evidence');
    expect(html).not.toMatch(/improvement confirmed|statistically supported/i);
  });
  it('lists all 21 leverage candidates with the reasons a leverage was rejected', () => {
    const html = PAGES.rk_current.render(ctx());
    expect(html).toMatch(/All 21 leverage candidates, 0× to 20×/);
    expect(html).toContain('Why this leverage');
    expect(html).toMatch(/Risk budget exceeded|Insufficient evidence|High uncertainty/);
  });
  it('shows a missing funding rate or liquidation figure as unavailable, never as zero', () => {
    const c = snap('current-risk');
    const d = c.data.assets.BTC.decisions['adaptive_leverage@1'];
    d.candidates.forEach((x) => { x.funding_usd = null; x.liquidation_distance = null; });
    const html = PAGES.rk_current.render(ctx({ rkCurrent: { state: 'ok', freshness: { stale: false }, data: c.data } }));
    expect(html).toContain('Unavailable');
  });
  it('keeps reconstructed and prospective evidence apart', () => {
    const html = PAGES.rk_compare.render(ctx());
    expect(html).toContain('prospective evidence');
    expect(html).toContain('reconstructed evidence');
    expect(html).toContain('Level 3');
  });
  it('shows an unconnected optional integration as such', () => {
    const html = PAGES.rk_engine.render(ctx());
    expect(html).toMatch(/Not connected|not_connected/i);
    expect(html).toContain('Production activation: disabled');
  });
  it('degrades to explicit states when the engine has not published', () => {
    for (const id of IDS) {
      const out = PAGES[id].render({ api: Object.fromEntries(PAGES[id].needs.map((k) => [k, { state: 'unavailable', message: 'not published' }])), now: Date.now(), ui: {} });
      expect(out, id).toContain('not published');
    }
  });
  it('escapes untrusted text', () => {
    const l = snap('learning');
    l.data.findings[0].finding = '<img src=x onerror=alert(1)>';
    const html = PAGES.rk_learning.render(ctx({ rkLearning: { state: 'ok', freshness: { stale: false }, data: l.data } }));
    expect(html).not.toContain('<img src=x');
    expect(html).toContain('&lt;img');
  });
});
