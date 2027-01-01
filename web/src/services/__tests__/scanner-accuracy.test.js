import { afterEach, describe, expect, it } from 'vitest';
import { AppState, rvwapSourceCache, rvwapSourceMetaCache } from '../../state/store.js';
import { setAssetSnapshot, getCoin24hChange } from '../../state/market-state.js';
import { ARCHETYPES, classifyOpportunity, computeLiquidityPoolScore, computeScaledScore,
  computeScannerRankingQuality, computeVwapMetrics, evaluateMarketUniverse } from '../scanner-service.js';

const now = Date.UTC(2026, 9, 13, 18, 1), width = 14_400_000;
const bucket = Math.floor(now / width) * width;
const coin = 'ACCURACY';
const snapshot = { markPx: 100, change: 1, dayNtlVlm: 80e6, oi: 60e6, ath: 200, atl: 50, updatedAt: now };
const rows = Array.from({ length: 600 }, (_, i) => ({ t: bucket - (600 - i) * width,
  o: 100, h: 102, l: 98, c: 100, v: 100 }));
function scan(extra = {}, candles = rows) {
  rvwapSourceCache.set(coin, candles);
  rvwapSourceMetaCache.set(coin, { verifiedAt: now, verifiedFromMs: candles[0]?.t,
    coverageStartMs: now - 600 * 86_400_000, gapFromMs: 0 });
  return evaluateMarketUniverse({ assetSnapshots: { [coin]: snapshot }, now, minScore: 0,
    cvdReadings: { [coin]: { value: 0, barTime: Math.floor(now / 3_600_000) * 3600 - 3600, finalized: true } }, ...extra })[0];
}
afterEach(() => {
  rvwapSourceCache.delete(coin); rvwapSourceMetaCache.delete(coin);
  delete AppState.market.assetSnapshots[coin];
});

describe('scanner accuracy repair regressions', () => {
  it('reconstructs the prior-day price from the current price and its repriced change', () => {
    const input = { coin, currentPx: 110, markPx: 100, change24h: 10, dayNtlVlm: 80e6, oi: 60e6, now };
    const result = classifyOpportunity(input);
    expect(result.vwapMetrics.vwap).toBeCloseTo((100 + 2 * 110) / 3);
    expect(result.vwapMetrics).toEqual(computeVwapMetrics({ currentPx: 110, markPx: 110, change24h: 10 }));
    expect(result.score).toBe(classifyOpportunity({ ...input, markPx: 110 }).score);
  });

  it('does not double-apply a fallback close change to a retained rich snapshot mark', () => {
    AppState.market.assetSnapshots[coin] = { ...snapshot, change: 0, updatedAt: now - 60_000 };
    const args = { assetSnapshots: AppState.market.assetSnapshots, allMids: { [coin]: 110 },
      lastPriceUpdateAt: { [coin]: now }, minScore: 0, now };
    const before = evaluateMarketUniverse(args)[0];
    const retained = setAssetSnapshot(coin, '10.00');
    const after = evaluateMarketUniverse(args)[0];
    expect(getCoin24hChange(coin)).toBe('10.00');
    expect(retained).toMatchObject({ markPx: 100, change: 0, updatedAt: now - 60_000 });
    expect(before.change24h).toBeCloseTo(10);
    expect(after.change24h).toBeCloseTo(10);
    expect(after.score).toBe(before.score);
    expect(after.vwapMetrics.vwap).toBeCloseTo((100 + 2 * 110) / 3);
  });

  it.each([null, { buyVol: 3e6, sellVol: 0, newestTimeMs: now }])(
    'does not treat the absorbed sell print as opposition to the absorption hypothesis (%s)', (whales) => {
      const args = { largeTradeCache: { [coin]: [{ px: 99, side: 'A', value: 100e3, time: now - 10_000 }] },
        flowCache: { [coin]: { buyVol: 5e6, sellVol: 1e6, newestTimeMs: now } },
        whaleFlowCache: { [coin]: whales } };
      const result = scan(args);
      expect(result.archetype).toBe(ARCHETYPES.ABSORPTION_LONG);
      expect(result.dataReadiness.status).toBe('ready');
      expect(result.setupEvidence).toMatchObject({ hasConflict: false, conflicts: [] });
      expect(result.rankingQuality.status).toBe('candidate');
      const opposed = scan({ ...args, activeJevSignal: { coin, action: 'SELL', conviction: 0.9, timestamp: now } });
      expect(opposed.setupEvidence.conflicts).toContain('opposing Copilot pressure');
      expect(opposed.rankingQuality.status).toBe('watch');
    });

  it('classifies an absorbed whale buy print with seller-dominated order flow as ABSORPTION_SHORT without self-conflict', () => {
    const args = {
      assetSnapshots: { [coin]: { ...snapshot, change: -1 } },
      largeTradeCache: { [coin]: [{ px: 101, side: 'B', value: 150e3, time: now - 10_000 }] },
      flowCache: { [coin]: { buyVol: 1e6, sellVol: 5e6, newestTimeMs: now } },
      whaleFlowCache: { [coin]: { buyVol: 0, sellVol: 3e6, newestTimeMs: now } },
    };
    const result = scan(args);
    expect(result.archetype).toBe(ARCHETYPES.ABSORPTION_SHORT);
    expect(result.setupDirection).toBe('short');
    expect(result.setupEvidence).toMatchObject({ kind: 'buy-print-and-trade-flow', hasConflict: false, conflicts: [] });
    expect(result.rankingQuality.status).toBe('candidate');
    expect(result.tacticalGuidance).toContain('buy-print absorption');
    expect(result.activeIndicators.isWhaleAbsorptionShort).toBe(true);
  });

  it('maintains monotonic and symmetric heuristic VWAP bandRatio when vwapBands is absent', () => {
    const up8 = computeVwapMetrics({ currentPx: 108, markPx: 108, change24h: 8 });
    const down8 = computeVwapMetrics({ currentPx: 92, markPx: 92, change24h: -8 });
    const up16 = computeVwapMetrics({ currentPx: 116, markPx: 116, change24h: 16 });
    const up25 = computeVwapMetrics({ currentPx: 125, markPx: 125, change24h: 25 });
    expect(up8.bandRatio).toBeCloseTo(down8.bandRatio, 6);
    expect(up16.bandRatio).toBeGreaterThan(up8.bandRatio);
    expect(up25.bandRatio).toBeGreaterThan(up16.bandRatio);
    expect(up16.bandRatio).toBeGreaterThanOrEqual(1.35);
    expect(up16.isBreach).toBe(true);
  });

  it('caps price-only confluence when zero non-price factors are active', () => {
    const priceOnly = computeScaledScore({ extScore: 70, vwapScore: 70, vpScore: 70 });
    const withIndependent = computeScaledScore({ extScore: 70, vwapScore: 70, vpScore: 70, volScore: 45 });
    // Price-only has 3 price factors >= 40, capped at 2 activeFactors (no 1.10x 3-factor boost => 61 instead of 67)
    expect(priceOnly).toBe(61);
    // Adding an independent non-price factor unlocks the 4-factor (1.16x) confluence multiplier
    expect(withIndependent).toBeGreaterThan(priceOnly);
  });

  it('resolves case-insensitive allMids and invalidates cached candle extremes on interior mutation', () => {
    const mixedCoin = 'kPepe';
    const customRows = rows.map((r) => ({ ...r }));
    rvwapSourceCache.set(mixedCoin.toUpperCase(), customRows);
    rvwapSourceMetaCache.set(mixedCoin.toUpperCase(), {
      verifiedAt: now,
      verifiedFromMs: customRows[0].t,
      coverageStartMs: now - 600 * 86_400_000,
      gapFromMs: 0,
    });
    const baseSnap = { markPx: 100, change: 1, dayNtlVlm: 80e6, oi: 60e6, updatedAt: now - 30_000 };
    const first = evaluateMarketUniverse({
      assetSnapshots: { [mixedCoin]: baseSnap },
      allMids: { KPEPE: 105 },
      lastPriceUpdateAt: { KPEPE: now },
      minScore: 0,
      now,
    })[0];
    expect(first.currentPx).toBe(105);
    expect(first.ath).toBe(102);
    expect(first.atl).toBe(98);

    // Mutate an interior candle high/low without changing first/last/mid timestamps
    customRows[200] = { ...customRows[200], h: 250, l: 40 };
    const second = evaluateMarketUniverse({
      assetSnapshots: { [mixedCoin]: baseSnap },
      allMids: { KPEPE: 105 },
      lastPriceUpdateAt: { KPEPE: now },
      minScore: 0,
      now,
    })[0];
    expect(second.ath).toBe(250);
    expect(second.atl).toBe(40);
    rvwapSourceCache.delete(mixedCoin.toUpperCase());
    rvwapSourceMetaCache.delete(mixedCoin.toUpperCase());
  });

  it('uses independently verified sparse 30D/90D horizons while leaving undersampled 7D provisional', () => {
    const sparse = rows.filter((_, i) => i % 25 === 0);
    sparse[sparse.length - 1] = { ...rows.at(-1), v: 800_000 };
    expect(sparse).toHaveLength(24);
    const result = scan({}, sparse);
    expect(result.activeIndicators).toMatchObject({ vwap30d: 100, vwap90d: 100, vwap7d: null });
    expect(result.dataReadiness.isProvisional).toBe(true);
    expect(result.dataReadiness.missingInputs).toContain('7D/30D/90D VWAP');
    rvwapSourceMetaCache.set(coin, { verifiedAt: now, coverageStartMs: sparse[0].t, gapFromMs: sparse[0].t });
    expect(evaluateMarketUniverse({ assetSnapshots: { [coin]: snapshot }, now, minScore: 0 })[0]
      .activeIndicators?.vwap90d ?? null).toBeNull();
  });

  it.each([
    { venue: 'bybit', priceKind: 'bankruptcy', priceComparable: true },
    { venue: 'bybit', priceKind: 'execution', priceComparable: true },
    { venue: 'external', priceKind: 'execution', priceComparable: true },
    { venue: 'hyperliquid', priceKind: 'bankruptcy', priceComparable: true },
    { venue: 'hyperliquid', priceKind: 'execution', priceComparable: false },
  ])('retains liquidation activity without asserting a native price rejection for %s', (provenance) => {
    const liq = { time: now - 60_000, px: 99, value: 200e3, side: 'Sell', ...provenance };
    const result = scan({ assetSnapshots: { [coin]: { ...snapshot, change: 0 } }, liquidationCache: { [coin]: [liq] } });
    expect(result.liqData.totalVal).toBe(200e3);
    expect(result.liqScore).toBeGreaterThan(0);
    expect(result.poolData).toMatchObject({ isSweepReversal: false, sweepPrice: null, sweepNotional: 0, poolNotional: 0 });
    expect(result.archetype).not.toBe(ARCHETYPES.LIQ_SWEEP_REV);
    const native = computeLiquidityPoolScore({ currentPx: 100, now, liquidations: [{ ...liq, venue: 'hyperliquid', priceKind: 'execution', priceComparable: true }] });
    expect(native).toMatchObject({ isSweepReversal: true, sweepSide: 'longs', sweepPrice: 99, sweepNotional: 200e3 });
  });

  it.each([1, -1])('attributes a moving pool to its own side even when the opposite pool is larger (%s)', (change24h) => {
    const up = change24h > 0;
    const result = computeLiquidityPoolScore({ currentPx: 100, change24h,
      clusters: [{ price: 103, notional: up ? 300e3 : 3e6 }, { price: 97, notional: up ? 3e6 : 300e3 }] });
    expect(result).toMatchObject({ magnetSide: up ? 'shorts_overhead' : 'longs_below', poolNotional: 300e3,
      nearestDistPct: up ? 3 : -3, isMagnetPull: up, isCascadeRisk: !up });
  });

  it('ignores a near unqualified row for distance and proximity scoring', () => {
    const clusters = [{ price: 100.1, notional: 1 }, { price: 104, notional: 1e6 }];
    const result = computeLiquidityPoolScore({ currentPx: 100, clusters });
    expect(result).toMatchObject({ poolNotional: 1e6, nearestDistPct: 4, score: 45 });
  });

  it('does not let an irrelevant estimate suppress an observed native liquidation rejection', () => {
    const result = computeLiquidityPoolScore({ currentPx: 100, now,
      clusters: [{ price: 200, notional: 1e6 }],
      liquidations: [{ time: now - 1000, px: 99, value: 200e3, side: 'Sell', venue: 'hyperliquid', priceKind: 'execution' }] });
    expect(result).toMatchObject({ isSweepReversal: true, sweepPrice: 99, poolNotional: 0 });
  });

  it('keeps an oscillator-only distance hypothesis WATCH and leaves matching weekly divergence eligible', () => {
    const ready = { status: 'ready', isProvisional: false, requiredInputs: 5, availableInputs: 5, missingInputs: [] };
    const base = { coin, currentPx: 100, change24h: -0.21, cvdValue: 0.7,
      dayNtlVlm: 3.5e9, oi: 3.1e9, activeIndicators: { vwap7d: 99.7 }, now };
    const result = classifyOpportunity(base);
    expect(result.archetype).toBe(ARCHETYPES.CVD_LONG);
    expect(result.setupEvidence.kind).toBe('cvd-oscillator-candidate');
    expect(computeScannerRankingQuality({ ...result, dataReadiness: ready }).status).toBe('watch');
    const weekly = classifyOpportunity({ ...base, weeklyCvd: {
      weekStartMs: Date.UTC(2026, 9, 12), currCvd: 200, prevCvd: -100,
      prevClose: 102, currentPrice: 100, priceChangeWowPct: -2, cvdChangeWow: 300,
      isBullDiv: true, isBearDiv: false, trend: 'mixed' } });
    expect(weekly.setupEvidence.kind).toBe('weekly-cvd-candidate');
    expect(computeScannerRankingQuality({ ...weekly, dataReadiness: ready }).status).toBe('candidate');
  });

  it('prioritizes VWAP_SUPPORT over oscillator-only CVD proxy in a Macro Bull Stack', () => {
    const ready = { status: 'ready', isProvisional: false, requiredInputs: 5, availableInputs: 5, missingInputs: [] };
    const bullStack = {
      coin,
      currentPx: 103.04,
      change24h: -0.23,
      cvdValue: 0.637,
      dayNtlVlm: 164e6,
      oi: 199e6,
      activeIndicators: {
        vwap7d: 102.04,
        vwap30d: 96.48,
        vwap90d: 90.55,
      },
      now,
    };
    const result = classifyOpportunity(bullStack);
    expect(result.archetype).toBe(ARCHETYPES.VWAP_SUPPORT);
    expect(result.setupDirection).toBe('long');
    expect(computeScannerRankingQuality({ ...result, dataReadiness: ready }).status).toBe('candidate');
  });

  it('blocks CVD_LONG when weekly CVD is bearish aligned in a Macro Bear Stack', () => {
    const bearStack = {
      coin,
      currentPx: 3883.3,
      change24h: -2.76,
      cvdValue: -0.891,
      dayNtlVlm: 70e6,
      oi: 307e6,
      ath: 5600,
      atl: 3800,
      activeIndicators: {
        vwap7d: 3997.3,
        vwap30d: 4096.2,
        vwap90d: 4296.6,
      },
      weeklyCvd: {
        currCvd: -8700,
        prevCvd: -9910,
        priceChangeWowPct: -2.93,
        trend: 'Bearish aligned',
        isBullDiv: false,
        isBearDiv: false,
      },
      now,
    };
    const result = classifyOpportunity(bearStack);
    expect(result.archetype).not.toBe(ARCHETYPES.CVD_LONG);
  });
});
