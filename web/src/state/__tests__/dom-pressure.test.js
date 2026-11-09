import { describe, it, expect } from 'vitest';
import { DOM_MAX_PRINTS, getDomPressure, ingestDomPressureTrades, observeDomBook, describeDomResponse } from '../dom-pressure.js';
import { pruneMarketCoinCaches } from '../market-trades.js';

const base = 1000000;
const book = { bids: [{ px: 100, sz: 2 }, { px: 99.95, sz: 1 }], asks: [{ px: 100.02, sz: 1 }, { px: 100.07, sz: 1 }] };
const trade = (time, side = 'B', px = 100, sz = 10) => ({ time, side, px, sz });
const read = (market, now, extra = {}) => getDomPressure(market, 'BTC', { epoch: 1, now, ...extra });
function cover(market, until) {
  for (let now = base; now <= until; now += 1000) observeDomBook(market, 'BTC', book, 1, now);
}

describe('visual DOM time windows', () => {
  it('expires exact boundaries without new prints and preserves session state', () => {
    const market = { domTradeCache: new Map([['BTC', new Map([['100', { buyVol: 10 }]])]]) };
    cover(market, base + 30000);
    ingestDomPressureTrades(market, 'BTC', [trade(base), trade(base + 1, 'A'), trade(base + 30000)], 1, base + 30000);
    expect(read(market, base + 30000)).toMatchObject({ count: 2, buy: 1000, sell: 1000, ready: true });
    expect(read(market, base + 30001)).toMatchObject({ count: 1, sell: 0 });
    expect(read(market, base + 61000)).toMatchObject({ count: 0, ready: false });
    expect(market.domTradeCache.get('BTC').get('100').buyVol).toBe(10);
  });

  it('independently derives 10/30/60s windows from timestamped, out-of-order prints', () => {
    const market = {};
    cover(market, base + 60000);
    ingestDomPressureTrades(market, 'BTC', [trade(base + 55000), trade(base + 5000), trade(base + 45000, 'A')], 1, base + 60000);
    expect(read(market, base + 60000, { windowMs: 10000 }).count).toBe(1);
    expect(read(market, base + 60000).count).toBe(2);
    expect(read(market, base + 60000, { windowMs: 60000 }).count).toBe(3);
    expect(read(market, base + 60000).levels.get(100)).toMatchObject({ buyVol: 10, sellVol: 10 });
  });

  it('samples whales in the same interval and uses the published flow threshold', () => {
    const market = { flowMetaCache: new Map([['BTC', { whaleFlowThresholdUsd: 50000 }]]) };
    cover(market, base + 30000);
    ingestDomPressureTrades(market, 'BTC', [trade(base + 1000, 'B', 100, 500), trade(base + 1000, 'A'), trade(base, 'A', 100, 2000)], 1, base + 30000);
    expect(read(market, base + 30000)).toMatchObject({ whaleCount: 1, whaleBuy: 50000, whaleSell: 0, count: 2 });
    market.flowMetaCache.get('BTC').whaleFlowThresholdUsd = 100000;
    expect(read(market, base + 30000).whaleCount).toBe(0);
  });

  it('keeps expiry and capacity chronological across ordered, late and internally reordered batches', () => {
    const market = {};
    const now = base + 60000;
    ingestDomPressureTrades(market, 'BTC', [trade(now - 5000), trade(now - 4000)], 1, now);
    ingestDomPressureTrades(market, 'BTC', [trade(now - 3000), trade(now - 2000)], 1, now);
    ingestDomPressureTrades(market, 'BTC', [trade(now - 4500, 'A'), trade(now - 1000), trade(now - 3500, 'A')], 1, now);
    expect(market.domPressureCache.get('BTC').prints.map(print => print.time))
      .toEqual([-5000, -4500, -4000, -3500, -3000, -2000, -1000].map(offset => now + offset));
    expect(read(market, now + 56000, { windowMs: 60000 })).toMatchObject({ count: 4, buy: 3000, sell: 1000 });
    ingestDomPressureTrades(market, 'BTC', Array.from({ length: DOM_MAX_PRINTS }, (_, i) => trade(now + 56000 + i)), 1, now + 68000);
    expect(market.domPressureCache.get('BTC').prints[0].time).toBe(now + 56000);
    expect(market.domPressureCache.get('BTC').prints).toHaveLength(DOM_MAX_PRINTS);
  });

  it('rejects invalid quantities, side and future times', () => {
    const market = {};
    const prints = [trade(base), trade(base, '?'), trade(base, 'B', -1), trade(base, 'B', Infinity), trade(base, 'A', 100, -1), trade(base + 3000)];
    ingestDomPressureTrades(market, 'BTC', prints, 1, base);
    expect(read(market, base).count).toBe(1);
  });

  it('warms after epoch changes and gaps; symbols have independent coverage', () => {
    const market = {};
    cover(market, base + 30000);
    expect(read(market, base + 30000).ready).toBe(true);
    observeDomBook(market, 'BTC', book, 1, base + 40000);
    expect(read(market, base + 40000).ready).toBe(false);
    observeDomBook(market, 'BTC', book, 2, base + 41000);
    expect(read(market, base + 41000).count).toBe(0);
    expect(getDomPressure(market, 'ETH', { epoch: 2, now: base + 41000 }).ready).toBe(false);
  });

  it('bounds dense activity and surfaces incomplete coverage instead of claiming a full window', () => {
    const market = {};
    cover(market, base + 30000);
    ingestDomPressureTrades(market, 'BTC', Array.from({ length: DOM_MAX_PRINTS + 5 }, (_, i) => trade(base + 5000 + i)), 1, base + 30000);
    expect(market.domPressureCache.get('BTC').prints).toHaveLength(DOM_MAX_PRINTS);
    expect(read(market, base + 30000)).toMatchObject({ limited: true, ready: false });
    pruneMarketCoinCaches(market, []);
    expect(market.domPressureCache.size).toBe(0);
  });

  it('compares price response over a covered common window and handles opposing movement', () => {
    const market = {};
    cover(market, base + 30000);
    observeDomBook(market, 'BTC', { bids: [{ px: 101, sz: 1 }], asks: [{ px: 101.02, sz: 1 }] }, 1, base + 30500);
    ingestDomPressureTrades(market, 'BTC', Array.from({ length: 5 }, () => trade(base + 29000)), 1, base + 30500);
    const flow = read(market, base + 30500);
    expect(flow.returnBps).toBeGreaterThan(90);
    expect(describeDomResponse(flow)).toBe('BUY PRESSURE · ADVANCING');
    expect(describeDomResponse({ ...flow, returnBps: -10 })).toBe('BUY PRESSURE · OPPOSED');
    expect(describeDomResponse({ ...flow, returnBps: 0 })).toBe('BUY PRESSURE · STALLED');
    expect(describeDomResponse({ ...flow, ready: false })).toBe('WARMING');
    expect(describeDomResponse({ ...flow, count: 1 })).toBe('THIN SAMPLE');
    expect(describeDomResponse({ ...flow, buy: 100, sell: 100 })).toBe('MIXED');
  });
});

