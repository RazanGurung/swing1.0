import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { PAGES } from '../pages.js';

// Actual economics publications from the observe-only Ubuntu deployment (9769c56-observe2, 2026-12-29). Aggregates only.
const doc = (n) => JSON.parse(readFileSync(new URL(`./fixtures/economics-live/${n}.json`, import.meta.url), 'utf8')).data;
const ok = (data) => ({ state: 'ok', freshness: { stale: false, generated_at: '2026-12-29T03:55:55Z', age_seconds: 60 }, data });
const api = (over = {}) => ({ ecSummary: ok(doc('summary')), ecComparisons: ok(doc('comparisons')), ecCosts: ok(doc('costs')), ecHealth: ok(doc('health')), ecIntegration: ok(doc('integration')), ...over });
const text = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
const row = (t, label) => new RegExp(`${label}\\s+(\\S+)`).exec(t)?.[1];

describe('economics evidence ledger on the real observe-only publication', () => {
  const t = text(PAGES.ec_overview.render({ api: api(), now: Date.now(), ui: {} }));
  const s = doc('summary');

  it('lists the observed and matured counts exactly as published', () => {
    expect(row(t, 'Opportunities observed')).toBe(String(s.opportunities));
    expect(row(t, 'Matured \\(outcome known\\)')).toBe(String(s.matured));
  });

  it('keeps matured historical comparisons apart from prospective ones, and shows the prospective zero as zero', () => {
    const hist = Math.max(...doc('comparisons').rows.filter((r) => r.evidence_class.startsWith('HISTORICAL')).map((r) => r.matched));
    expect(row(t, 'Matured historical comparisons')).toBe(String(hist));
    expect(row(t, 'Prospective economics comparisons')).toBe('0');
    expect(t).toMatch(/can never become prospective/);
    expect(t).toMatch(/never summed/);
  });

  it('reports qualifying cost pairs, proposals and incidents separately', () => {
    expect(row(t, 'Qualifying execution-cost pairs')).toBe('0');
    expect(t).toMatch(/12 are needed before the cost estimate is calibrated/);
    expect(row(t, 'Challenger proposals')).toBe('0');
    expect(row(t, 'Incidents')).toBe('0');
    expect(t).not.toMatch(/\[object Object\]|undefined|NaN/);
  });

  it('shows an unpublished figure as unavailable, never as zero', () => {
    const none = { state: 'unavailable', message: 'x', data: {} };
    const u = text(PAGES.ec_overview.render({ api: api({ ecComparisons: none, ecCosts: none, ecHealth: none }), now: Date.now(), ui: {} }));
    expect(row(u, 'Prospective economics comparisons')).not.toBe('0');
    expect(row(u, 'Qualifying execution-cost pairs')).not.toBe('0');
    expect(row(u, 'Incidents')).not.toBe('0');
    expect(row(u, 'Opportunities observed')).toBe(String(doc('summary').opportunities));
  });
});
