import { afterEach, describe, expect, it } from 'vitest';
import { rvwapSourceCache, rvwapSourceMetaCache } from '../../state/store.js';
import { computeAnchoredVwaps, computeWeeklyCvd, computeVwapFromCandles,
  computeVolumeProfileFromCandles, evaluateMarketUniverse } from '../scanner-service.js';

const interval = 14_400_000;
const now = Date.UTC(2026, 9, 8, 14, 1);
function history(count = 800) {
  const bucket = Math.floor(now / interval) * interval;
  return Array.from({ length: count }, (_, index) => {
    const t = bucket - (count - 1 - index) * interval;
    const o = 100 + Math.sin(index / 17) * 4;
    return { t, T: t + interval - 1, o: String(o), h: String(o + 2), l: String(o - 2),
      c: String(o + 0.1), v: String((index % 11 + 1) / 7), cvdDelta: (index % 9 - 4) / 13 };
  });
}
afterEach(() => { rvwapSourceCache.delete('INCREMENTAL'); rvwapSourceMetaCache.delete('INCREMENTAL'); });

describe('scanner incremental indicator parity', () => {
  it('uses adopted source objects after a retired equivalent history is mutated', () => {
    const original = history();
    const meta = { verifiedAt: now, verifiedFromMs: original[0].t, coverageStartMs: original[0].t, gapFromMs: 0, tailUpdatedAt: now };
    rvwapSourceCache.set('INCREMENTAL', original); rvwapSourceMetaCache.set('INCREMENTAL', meta);
    const input = { now, minScore: 0, coinIndicatorCache: new Map(), assetSnapshots: {
      INCREMENTAL: { markPx: 101, change: 2, oi: 60e6, dayNtlVlm: 80e6, ath: 300, atl: 50 } } };
    evaluateMarketUniverse(input);
    const adopted = original.map(row => ({ ...row }));
    rvwapSourceCache.set('INCREMENTAL', adopted);
    Object.assign(original[original.length - 20], { h: '185', c: '181', v: '999999' });
    const evaluations = [];
    evaluateMarketUniverse({ ...input, allMids: { INCREMENTAL: '250' }, onEvaluation: row => evaluations.push(row) });
    const expected = adopted.slice(0, -1);
    expect(evaluations[0].input.activeIndicators.monthlyVp).toEqual(computeVolumeProfileFromCandles(expected, 180));
    expect(evaluations[0].input.activeIndicators.quarterlyVp).toEqual(computeVolumeProfileFromCandles(expected, 540));
  });
  it('preserves exact forward-sum results through changing tails, extrema, volume and delta', () => {
    const rows = history(), original = rows.at(-1);
    const anchor = {}, weekly = {}, vwap = {}, profile = {};
    for (let index = 0; index < 120; index++) {
      const price = 99 + (index % 37) / 3;
      rows[rows.length - 1] = { ...original, o: String(price), h: String(price + 2), l: String(price - 3),
        c: String(price + (index % 3) / 7), v: String(index % 13 ? (index + 1) / 19 : 0),
        cvdDelta: index % 7 ? String((index - 60) / 17) : null };
      expect(computeAnchoredVwaps(rows, now, anchor)).toEqual(computeAnchoredVwaps(rows, now));
      expect(computeWeeklyCvd(rows, now, price, weekly)).toEqual(computeWeeklyCvd(rows, now, price));
      expect(computeVwapFromCandles(rows, 180, vwap)).toEqual(computeVwapFromCandles(rows, 180));
      expect(computeVolumeProfileFromCandles(rows, 180, 70, 0.70, profile))
        .toEqual(computeVolumeProfileFromCandles(rows, 180));
    }
  });

  it('reuses calendar aggregates only within their actual year/quarter/month/week', () => {
    const rows = history(), anchor = {}, weekly = {};
    for (const at of [Date.UTC(2026, 8, 30, 23, 59), Date.UTC(2026, 9, 1, 0, 1),
      Date.UTC(2026, 9, 4, 23, 59), Date.UTC(2026, 9, 5, 0, 1),
      Date.UTC(2026, 11, 31, 23, 59), Date.UTC(2027, 0, 1, 0, 1), NaN]) {
      expect(computeAnchoredVwaps(rows, at, anchor)).toEqual(computeAnchoredVwaps(rows, at));
      expect(computeWeeklyCvd(rows, at, 101, weekly)).toEqual(computeWeeklyCvd(rows, at, 101));
    }
  });

  it('preserves sorted fallback and validity policy with unordered or malformed rows', () => {
    const rows = history(100);
    [rows[2], rows[40]] = [rows[40], rows[2]];
    rows[10].c = 'bad'; rows[11].v = '0'; rows[12].cvdDelta = 'bad';
    for (const tail of [{ c: 'bad' }, { v: 'bad' }, { t: rows[0].t }, { v: '0' }, { cvdDelta: Infinity }]) {
      const input = [...rows.slice(0, -1), { ...rows.at(-1), ...tail }];
      expect(computeAnchoredVwaps(input, now, {})).toEqual(computeAnchoredVwaps(input, now));
      expect(computeWeeklyCvd(input, now, 101, {})).toEqual(computeWeeklyCvd(input, now, 101));
      expect(computeVwapFromCandles(input, 42, {})).toEqual(computeVwapFromCandles(input, 42));
      expect(computeVolumeProfileFromCandles(input, 42, 17, 0.5, {}))
        .toEqual(computeVolumeProfileFromCandles(input, 42, 17, 0.5));
    }
  });

  it('invalidates incremental prefix state for an in-place correction and rejects expired proof', () => {
    const rows = history();
    const meta = { verifiedAt: now, verifiedFromMs: rows[0].t, coverageStartMs: rows[0].t, gapFromMs: 0, tailUpdatedAt: now };
    rvwapSourceCache.set('INCREMENTAL', rows); rvwapSourceMetaCache.set('INCREMENTAL', meta);
    const input = { now, minScore: 0, coinIndicatorCache: new Map(),
      assetSnapshots: { INCREMENTAL: { markPx: 101, change: 2, oi: 60e6, dayNtlVlm: 80e6, ath: 120, atl: 80 } } };
    evaluateMarketUniverse(input);
    Object.assign(rows[rows.length - 20], { o: '150', h: '155', l: '140', c: '151', v: '123456', cvdDelta: '-12345' });
    const evaluations = [];
    evaluateMarketUniverse({ ...input, onEvaluation: row => evaluations.push(row) });
    const actual = evaluations[0].input.activeIndicators;
    const expectedRows = rows.slice(0, -1);
    expect(actual.avwaps).toEqual(computeAnchoredVwaps(expectedRows, now));
    expect(actual.monthlyVp).toEqual(computeVolumeProfileFromCandles(expectedRows, 180));
    expect(actual.vwap30d).toEqual(computeVwapFromCandles(expectedRows, 180));
    expect(actual.vwap7d).toEqual(computeVwapFromCandles(expectedRows, 42));
    const expired = [];
    evaluateMarketUniverse({ ...input, now: now + 15 * 60_000, onEvaluation: row => expired.push(row) });
    expect(expired[0].input.activeIndicators.avwaps).toBeNull();
    expect(expired[0].input.monthlyVp).toBeNull();
  });
});
