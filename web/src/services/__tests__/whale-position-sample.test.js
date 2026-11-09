import { describe, it, expect } from 'vitest';
import { normalizeWhalePositionGrowth } from '../whale-position-growth.js';
import { normalizeWhaleSample, positionChangeKind } from '../whale-position-sample.js';
import { applyWhalePositionSnapshot, getEligibleWhalePosition } from '../../state/market-trades.js';

const now = 1791554400000;
const wallet = id => `0x${String(id).padStart(40, '0')}`;
function sampleFixture() {
  const rows = [
    { wallet: wallet(1), status: 'verified', exposureEligible: true, comparisonEligible: true, beforeSize: 1, afterSize: 3, fromMs: now-60_000, toMs: now },
    { wallet: wallet(2), status: 'verified', exposureEligible: true, comparisonEligible: true, beforeSize: 1, afterSize: 0, fromMs: now-120_000, toMs: now-60_000 },
  ];
  const event = { wallet: wallet(1), coin: 'BTC', kind: 'add-long', beforeSize: 1, afterSize: 3,
    fromMs: now-60_000, toMs: now, price: 100_000, quoteMs: now };
  event.id = `BTC:${event.wallet}:${event.fromMs}:${event.toMs}`;
  return { version: 2, source: 'hyperliquid-clearinghouse', revision: 10, coin: 'BTC', status: 'ready',
    asOfMs: now, oldestObservationMs: now-120_000, verifiedThroughMs: now-60_000,
    sampledWallets: 2, verifiedWallets: 2, longAddedUsd: 200_000, shortAddedUsd: 0, longReducedUsd: 100_000, shortReducedUsd: 0,
    longNetUsd: 100_000, shortNetUsd: 0, longAddingWallets: 1, shortAddingWallets: 0,
    sample: { version: 1, price: 100_000, quoteMs: now, exposureWallets: 2, comparisonWallets: 2,
      longExposureUsd: 300_000, shortExposureUsd: 0, longReducingWallets: 1, shortReducingWallets: 0,
      longAddingWallets: 1, shortAddingWallets: 0,
      openedWallets: 0, closedWallets: 1, flippedWallets: 0, longLargestShare: 1, shortLargestShare: 0,
      longNetExLargestUsd: -100_000, shortNetExLargestUsd: 0, minSpanMs: 60_000, maxSpanMs: 60_000,
      wallets: rows, events: [event] } };
}

describe('wallet exposure and observed transitions', () => {
  it('validates full exposure, concentration against positive additions, and offset reductions', () => {
    const growth = normalizeWhalePositionGrowth(sampleFixture(), now, 'BTC');
    expect(growth).toMatchObject({ isEligible: true, direction: 'long', sample: {
      longExposureUsd: 300_000, exposureWallets: 2, longReducingWallets: 1, closedWallets: 1,
      longLargestShare: 1, longNetExLargestUsd: -100_000, minSpanMs: 60_000 } });
    expect(growth.sample.wallets).toHaveLength(2);
    expect(growth.sample.events[0]).toMatchObject({ kind: 'add-long', longDeltaUsd: 200_000, shortDeltaUsd: 0 });
  });

  it('exposes current holdings with one observation while growth is warming', () => {
    const raw = sampleFixture();
    Object.assign(raw, { status: 'warming', sampledWallets: 1, verifiedWallets: 0,
      longAddingWallets: 0, longAddedUsd: 0, longReducedUsd: 0, longNetUsd: 0 });
    const row = { ...raw.sample.wallets[0], beforeSize: 3, fromMs: now, status: 'warming', comparisonEligible: false };
    Object.assign(raw.sample, { wallets: [row], events: [], exposureWallets: 1, comparisonWallets: 0,
      longAddingWallets: 0, longReducingWallets: 0, closedWallets: 0, longLargestShare: 0, longNetExLargestUsd: 0, minSpanMs: 0, maxSpanMs: 0 });
    const growth = normalizeWhalePositionGrowth(raw, now, 'BTC');
    expect(growth).toMatchObject({ isEligible: false, direction: 'none', sample: { longExposureUsd: 300_000, exposureWallets: 1 } });
    expect(growth.sample.events).toHaveLength(0);
  });

  it('expires exposure per wallet without turning stale growth into current evidence', () => {
    const growth = normalizeWhalePositionGrowth(sampleFixture(), now+31_000, 'BTC');
    expect(growth.isEligible).toBe(false);
    expect(growth.revision).toBe(10);
    expect(growth.sample).toMatchObject({ exposureWallets: 1, exposureStatus: 'partial', comparisonWallets: 1 });
    expect(growth.sample.wallets[1].status).toBe('stale');
    const expired = normalizeWhalePositionGrowth(sampleFixture(), now+91_000, 'BTC');
    expect(expired.sample).toBeUndefined();
  });

  it('rejects fabricated coverage, duplicated wallets, bad prices and contradictory statistics', () => {
    for (const mutate of [
      s => { s.wallets[1].wallet = s.wallets[0].wallet; },
      s => { s.longExposureUsd += 100_000; }, s => { s.longLargestShare = 5; },
      s => { s.price = Infinity; }, s => { s.exposureWallets = 3; },
      s => { s.wallets[0].toMs = now+6000; }, s => { s.wallets[0].comparisonEligible = false; },
      s => { s.wallets[0].wallet = wallet(0); }, s => { s.events = Array(21).fill(s.events[0]); },
    ]) {
      const raw = sampleFixture(); mutate(raw.sample);
      const growth = normalizeWhalePositionGrowth(raw, now, 'BTC');
      expect(growth.sample).toBeNull();
      expect(growth.isEligible).toBe(true);
    }
  });

  it('deduplicates event previews and excludes invalid, old or incorrectly classified transitions', () => {
    const raw = sampleFixture(), event = raw.sample.events[0];
    raw.sample.events = [event, event, { ...event, kind: 'open-long' }, { ...event, coin: 'xyz:BTC' }, { ...event, price: NaN }];
    expect(normalizeWhalePositionGrowth(raw, now, 'BTC').sample.events).toHaveLength(1);
    expect(normalizeWhaleSample(raw.sample, now+601_000, 'BTC', 2, now).events).toHaveLength(0);
  });

  it('classifies flips, opens, reductions and exits from signed sizes', () => {
    for (const [before, after, kind] of [[0,2,'open-long'], [0,-2,'open-short'], [2,0,'close-long'], [-2,0,'close-short'],
      [2,-2,'flip-long-short'], [-2,2,'flip-short-long'], [2,3,'add-long'], [-2,-3,'add-short'],
      [3,2,'reduce-long'], [-3,-2,'reduce-short'], [2,2,'']]) expect(positionChangeKind(before, after)).toBe(kind);
  });
});

describe('independent wallet transport', () => {
  it('updates wallets without creating or renewing a trade-flow sample', () => {
    const market = {}, raw = sampleFixture();
    expect(applyWhalePositionSnapshot(market, 'BTC', raw, { marketEpoch: 2, now })).toBe(true);
    expect(market.flowFreshnessCache).toBeUndefined();
    expect(market.flowCache).toBeUndefined();
    const connection = { marketEpoch: 2, marketState: 'connected', acceptedTradeCoins: ['BTC'] };
    expect(getEligibleWhalePosition(market, 'BTC', connection)).toBe(raw);
    for (const override of [{ marketEpoch: 3 }, { marketState: 'reconnecting' }, { acceptedTradeCoins: [] }]) {
      expect(getEligibleWhalePosition(market, 'BTC', { ...connection, ...override })).toBeNull();
    }
  });

  it('rejects replay, older epochs, stale/future frames and wrong assets', () => {
    const market = {}, raw = sampleFixture();
    applyWhalePositionSnapshot(market, 'BTC', raw, { marketEpoch: 2, now });
    for (const [payload, epoch] of [[raw,2], [{ ...raw, revision: 9 },2], [{ ...raw, revision: 12 },1],
      [{ ...raw, revision: 12, asOfMs: now+6000 },2], [{ ...raw, revision: 12, asOfMs: now-91_000 },2],
      [{ ...raw, revision: 12, coin: 'xyz:BTC' },2], [{ ...raw, revision: Infinity },2]]) {
      expect(applyWhalePositionSnapshot(market, 'BTC', payload, { marketEpoch: epoch, now })).toBe(false);
    }
    expect(applyWhalePositionSnapshot(market, 'BTC', { ...raw, revision: 1 }, { marketEpoch: 3, now })).toBe(true);
  });

  it('keeps the full sample when newer compact trade annotations arrive', () => {
    const market = {}, raw = sampleFixture();
    applyWhalePositionSnapshot(market, 'BTC', raw, { marketEpoch: 2, now });
    const { sample, ...compact } = raw;
    expect(applyWhalePositionSnapshot(market, 'BTC', { ...compact, revision: 11 }, { marketEpoch: 2, now })).toBe(false);
    expect(market.whalePositionCache.get('BTC').raw.sample).toBe(sample);
    expect(applyWhalePositionSnapshot(market, 'BTC', { ...raw, revision: 12 }, { marketEpoch: 2, now })).toBe(true);
    expect(applyWhalePositionSnapshot(market, 'BTC', { ...compact, revision: 1 }, { marketEpoch: 3, now })).toBe(true);
  });
});
