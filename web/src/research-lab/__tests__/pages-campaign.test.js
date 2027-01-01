import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { PAGES } from '../pages.js';
import { summarizeAccuracy, progressOf, verdictOf, knownCount } from '../campaign-stats.js';

// The fixtures are the actual files the Ubuntu campaign exporter published on 2026-12-29 (aggregates only). The exact figures are not asserted
// as constants of the product: tests derive their expectations from the rows themselves.
const doc = (n) => JSON.parse(readFileSync(new URL(`./fixtures/campaign/${n}.json`, import.meta.url), 'utf8'));
const ok = (data, f = {}) => ({ state: 'ok', freshness: { stale: false, generated_at: '2026-12-29T03:52:40Z', age_seconds: 300, ...f }, data });
const real = () => ({ hcSummary: ok(doc('summary').data), hcBatches: ok(doc('batches').data), hcAccuracy: ok(doc('accuracy').data), hcHoldout: ok(doc('holdout').data) });
const render = (api) => PAGES.ux_campaign.render({ api, now: Date.now(), ui: {} });
const text = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');

describe('campaign statistics', () => {
  it('keeps unknown counts unknown and never turns them into zero', () => {
    expect(knownCount(undefined)).toBeNull();
    expect(knownCount(null)).toBeNull();
    expect(knownCount(0)).toBe(0);
    const p = progressOf({ batches_total: 42, batches_complete: 18, batches_failed: 0 });
    expect(p.failed).toBe(0);
    expect(p.deferred).toBeNull();
    expect(p.failedOrDeferred).toBeNull(); // one part is missing, so no combined figure
    expect(p.pending).toBe(24);
    expect(p.pct).toBeCloseTo((18 / 42) * 100, 6);
    expect(progressOf({}).pending).toBeNull();
    expect(progressOf({ batches_failed: 1, batches_deferred: 2 }).failedOrDeferred).toBe(3);
  });

  it('weights the combined Brier figures by matched forecasts and reports deterioration as such', () => {
    const rows = [
      { week_start_ms: 1, asset: 'BTC', n: 10, brier_original: 0.25, brier_corrected: 0.2 },
      { week_start_ms: 1, asset: 'ETH', n: 30, brier_original: 0.25, brier_corrected: 0.3 },
      { week_start_ms: 2, asset: 'BTC', n: 10, brier_original: 0.2, brier_corrected: 0.2 },
      { week_start_ms: 2, asset: 'ETH', n: 10, brier_original: 0.25, brier_corrected: 0.2 },
      { week_start_ms: 3, asset: 'BTC', n: 0, brier_original: 0.2, brier_corrected: 0.1 }, // no matched forecasts: excluded
      { week_start_ms: 3, asset: 'ETH', n: 5, brier_original: null, brier_corrected: 0.1 }, // missing value: excluded
    ];
    const a = summarizeAccuracy(rows);
    expect(a.excluded).toBe(2);
    expect(a.all.matched).toBe(60);
    expect(a.all.original).toBeCloseTo((0.25 * 10 + 0.25 * 30 + 0.2 * 10 + 0.25 * 10) / 60, 9);
    expect(a.all.corrected).toBeCloseTo((0.2 * 10 + 0.3 * 30 + 0.2 * 10 + 0.2 * 10) / 60, 9);
    expect(a.all.diff).toBeCloseTo(a.all.corrected - a.all.original, 9);
    const eth = a.perAsset.find((x) => x.label === 'ETH');
    expect(eth.weeks).toBe(2);
    expect(eth.improved).toBe(1);
    expect(eth.deteriorated).toBe(1);
    expect(a.all.weeks).toBe(2); // calendar weeks, not asset-weeks
    expect(verdictOf(a.all.diff)).toBe('deteriorated'); // week 1 dominates and is worse
    expect(verdictOf(null)).toBe('unavailable');
    expect(summarizeAccuracy([]).all.diff).toBeNull();
  });
});

describe('historical campaign page with the real exporter publication', () => {
  const api = real();
  const html = render(api);
  const t = text(html);

  it('shows the published totals and the derived pending count and completion', () => {
    const s = api.hcSummary.data;
    expect(t).toContain(`of ${s.batches_total} planned`);
    expect(t).toMatch(new RegExp(`Pending\\s+${s.batches_total - s.batches_complete}\\b`));
    expect(t).toContain(`${((s.batches_complete / s.batches_total) * 100).toFixed(1)}%`);
    expect(t).toContain(s.holdout_from);
    expect(t).not.toMatch(/\[object Object\]|undefined|NaN|Infinity/);
  });

  it('shows a published zero as zero, and no invented completion estimate', () => {
    expect(api.hcSummary.data.batches_failed).toBe(0);
    expect(t).toMatch(/Failed attempts\s+0/);
    expect(t).toMatch(/Deferred attempts\s+0/);
    expect(t).toMatch(/Estimated completion\s+Not published/i);
  });

  it('explains that a healthy exporter does not prove the campaign is moving', () => {
    expect(t).toMatch(/healthy exporter does not prove the campaign is moving/i);
  });

  it('states what Brier means and refuses to turn it into a profitability claim', () => {
    expect(t).toMatch(/lower is better/i);
    expect(t).toMatch(/does not show that trading would have been more profitable/i);
    expect(t).toMatch(/Combined \(weighted by matched forecasts\)/);
    expect(t).toMatch(/Paired difference/);
    expect(t).toMatch(/Weeks improved/);
    expect(t).toMatch(/Weeks deteriorated/);
  });

  it('marks the pilot week as excluded and reports both assets separately', () => {
    expect(t).toMatch(/pilot\) week is excluded/i);
    expect(t).toMatch(/\bBTC\b/);
    expect(t).toMatch(/\bETH\b/);
  });
});

describe('historical campaign page with missing counters', () => {
  it('shows an absent failed or deferred counter as unavailable, never zero, and withholds the combined figure', () => {
    const s = { ...doc('summary').data };
    delete s.batches_failed;
    delete s.batches_deferred;
    const t = text(render({ ...real(), hcSummary: ok(s) }));
    expect(t).not.toMatch(/Failed attempts\s+0\b/);
    expect(t).not.toMatch(/Deferred attempts\s+0\b/);
    expect(t).not.toMatch(/Failed \+ deferred\s+0\b/);
    expect(t).toMatch(/not reported by the exporter/);
    expect(t).toMatch(/incomplete: one or both counts are not published/);
  });

  it('shows one known and one unknown counter separately', () => {
    const s = { ...doc('summary').data, batches_failed: 2 };
    delete s.batches_deferred;
    const t = text(render({ ...real(), hcSummary: ok(s) }));
    expect(t).toMatch(/Failed attempts\s+2/);
    expect(t).not.toMatch(/Failed \+ deferred\s+2\b/);
  });

  it('renders unavailable, not zero, when the exporter has published nothing', () => {
    const none = { state: 'unavailable', message: 'x', data: {} };
    const t = text(render({ hcSummary: none, hcBatches: none, hcAccuracy: none, hcHoldout: none }));
    expect(t).toMatch(/not publishing to this dashboard/i);
    expect(t).not.toMatch(/Failed attempts\s+0/);
  });

  it('flags a stale exporter publication', () => {
    const t = text(render({ ...real(), hcSummary: ok(doc('summary').data, { stale: true, age_seconds: 200000 }) }));
    expect(t).toMatch(/stale/i);
  });

  it('survives malformed accuracy rows', () => {
    const t = text(render({ ...real(), hcAccuracy: ok({ rows: [null, { asset: 'BTC' }, { asset: 'BTC', n: 'x', brier_original: 'a' }] }) }));
    expect(t).not.toMatch(/\[object Object\]|undefined|NaN/);
    expect(t).toMatch(/3 row\(s\) with missing values were excluded/);
  });
});
