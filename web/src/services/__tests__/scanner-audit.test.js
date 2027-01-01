import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { candleCache, rvwapSourceCache, rvwapSourceMetaCache } from '../../state/store.js';
import { classifyOpportunity, computeLiquidityPoolScore, computeVwapFromCandles, computeCompressionMetrics, computeNewsScore, evaluateMarketUniverse } from '../scanner-service.js';

const now = 1_800_000_000_000;
const base = {
  assetSnapshots: { AUDIT: { markPx: 100, change: 2, dayNtlVlm: 80e6, oi: 60e6 } },
  minScore: 0, now,
};
const evaluate = (extra = {}) => evaluateMarketUniverse({ ...base, ...extra })[0];
const bars = () => Array.from({ length: 550 }, (_, i) => ({
  t: now - (550 - i) * 14_400_000, o: 100, h: 101, l: 99, c: 100, v: 10,
}));

beforeEach(() => rvwapSourceMetaCache.set('AUDIT', { verifiedAt: now }));
afterEach(() => { candleCache.delete('AUDIT:4h'); rvwapSourceCache.delete('AUDIT'); rvwapSourceMetaCache.delete('AUDIT'); });

describe('scanner audit regressions', () => {
  it('invalidates old indicator evidence after signature eviction and same-array corrections', () => {
    const at = Date.UTC(2026, 9, 8, 14, 1), duration = 14_400_000;
    const bucket = Math.floor(at / duration) * duration;
    const rows = Array.from({ length: 550 }, (_, i) => ({ t: bucket - (550 - i) * duration,
      o: 100, h: 101, l: 99, c: 100, v: 10 }));
    const meta = { verifiedAt: at, coverageStartMs: rows[0].t, gapFromMs: 0 };
    rvwapSourceCache.set('AUDIT', rows);
    rvwapSourceMetaCache.set('AUDIT', meta);
    const indicators = new Map();
    evaluate({ now: at, coinIndicatorCache: indicators });
    const first = indicators.get('AUDIT').scannerCandleSignature;
    evaluate({ now: at + 1000, coinIndicatorCache: indicators });
    expect(indicators.get('AUDIT').scannerCandleSignature).toBe(first);
    expect(indicators.get('AUDIT').scannerIndicatorsUpdatedAt).toBe(at);
    const otherCoins = Array.from({ length: 132 }, (_, i) => `EVICT${i}`);
    try {
      for (const coin of otherCoins) {
        rvwapSourceCache.set(coin, rows);
        rvwapSourceMetaCache.set(coin, meta);
      }
      evaluateMarketUniverse({ now: at, minScore: 0, assetSnapshots: Object.fromEntries(otherCoins.map(coin => [coin, base.assetSnapshots.AUDIT])) });
      Object.assign(rows[10], { o: 80, h: 81, l: 79, c: 80, v: 10000 });
      const result = evaluate({ now: at + 2000, coinIndicatorCache: indicators });
      expect(indicators.get('AUDIT').scannerCandleSignature).not.toBe(first);
      expect(result.activeIndicators.avwapHigh).not.toBe(100);
    } finally {
      for (const coin of otherCoins) { rvwapSourceCache.delete(coin); rvwapSourceMetaCache.delete(coin); }
    }
  });
  it.each([110, null])('uses monthly support wording independently of 7D VWAP (%s)', (vwap7d) => {
    const result = classifyOpportunity({ coin: 'AUDIT', currentPx: 101, change24h: 0,
      activeIndicators: { vwap7d, avwapMonth: 100, avwapWeek: 120,
        avwapQuarter: 120, avwapYear: 120, avwapHigh: 120, avwapLow: 120 }, now });
    expect(result.archetype).toBe('VWAP SUPPORT');
    expect(result.activeIndicators.isTesting7dSupport).toBe(false);
    expect(result.triggerTag).toBe('AVWAP Mo support');
    expect(result.tacticalGuidance).toContain('Monthly Open Anchored VWAP support ($100)');
  });

  it('keeps a verified sparse monthly-support market from aborting the universe', () => {
    const at = Date.UTC(2026, 10, 8, 20, 1), month = Date.UTC(2026, 10, 1), duration = 14_400_000;
    const rows = Array.from({ length: 550 }, (_, i) => ({ t: month - (550 - i) * duration,
      o: 130, h: 131, l: i === 0 ? 50 : 129, c: 130, v: 100 }));
    for (const [t, price, v] of [[month, 100, 1000], [Date.UTC(2026, 10, 8, 12), 120, 10], [Date.UTC(2026, 10, 8, 16), 120, 10]]) {
      rows.push({ t, o: price, h: price + 1, l: price - 1, c: price, v });
    }
    rvwapSourceCache.set('AUDIT', rows);
    rvwapSourceMetaCache.set('AUDIT', { verifiedAt: at, verifiedFromMs: rows.at(-1).t,
      coverageStartMs: at - 600 * 86_400_000, gapFromMs: 0 });
    const result = evaluate({ now: at, assetSnapshots: { AUDIT: { markPx: 101, change: 0, dayNtlVlm: 20e6, oi: 60e6 } } });
    expect(result.activeIndicators.vwap7d).toBeNull();
    expect(result.triggerTag).toBe('AVWAP Mo support');
    expect(result.dataReadiness.isProvisional).toBe(true);
  });

  it('refreshes weekly fallback direction immediately after delta-only candle revisions', () => {
    const at = Date.UTC(2026, 9, 8, 14, 1), duration = 14_400_000;
    const bucket = Math.floor(at / duration) * duration, week = Date.UTC(2026, 9, 5);
    const rows = Array.from({ length: 550 }, (_, i) => {
      const t = bucket - (550 - i) * duration;
      return { t, o: 100, h: 101, l: 99, c: 100, v: 10, cvdDelta: t >= week ? 10 : 0 };
    });
    rvwapSourceCache.set('AUDIT', rows);
    rvwapSourceMetaCache.set('AUDIT', { verifiedAt: at, coverageStartMs: rows[0].t, gapFromMs: 0 });
    const input = { now: at, coinIndicatorCache: new Map(),
      assetSnapshots: { AUDIT: { markPx: 101, change: 0, dayNtlVlm: 20e6, oi: 60e6 } },
      cvdReadings: new Map([['AUDIT', { value: 0, barTime: Math.floor(at / 3_600_000) * 3600 - 3600, finalized: true }]]) };
    expect(evaluate(input).setupDirection).toBe('long');
    rvwapSourceCache.set('AUDIT', rows.map(row => ({ ...row, cvdDelta: row.t >= week ? -10 : 0 })));
    const result = evaluate({ ...input, now: at + 1000 });
    expect(result.cvdData.weeklyCvd.currCvd).toBe(-210);
    expect(result.setupDirection).toBe('short');
    expect(result.dataReadiness.availableInputs).toBe(5);
  });

  it('refreshes anchored VWAP when a candle older than 90 days is corrected', () => {
    const at = Date.UTC(2026, 9, 8, 14, 1), duration = 14_400_000;
    const bucket = Math.floor(at / duration) * duration;
    const rows = Array.from({ length: 1000 }, (_, i) => ({ t: bucket - (1000 - i) * duration,
      o: 100, h: 101, l: 99, c: 100, v: 10 }));
    rvwapSourceCache.set('AUDIT', rows);
    rvwapSourceMetaCache.set('AUDIT', { verifiedAt: at, coverageStartMs: rows[0].t, gapFromMs: 0 });
    const input = { now: at, coinIndicatorCache: new Map() };
    expect(evaluate(input).activeIndicators.avwapYear).toBe(100);
    // Correction lands in-place, retaining array identity and the 90D tail.
    Object.assign(rows[10], { o: 80, h: 81, l: 79, c: 80, v: 10000 });
    expect(evaluate({ ...input, now: at + 1000 }).activeIndicators.avwapYear).toBeCloseTo(89.99499749874937);
  });

  it('calls the AAVE move an extended recovery after price has left its recent value area', () => {
    const result = classifyOpportunity({ coin: 'AAVE', currentPx: 167.83, change24h: 13.68,
      dayNtlVlm: 39.7e6, oi: 85.7e6, ath: 666.8, atl: 25.887, cvdValue: 1,
      activeIndicators: { vwap7d: 152.5, vwap30d: 138.89, vwap90d: 113.32 },
      monthlyVp: { pocPrice: 125.29, vahPrice: 149.18, valPrice: 123.04 }, now });
    expect(result.isMacroLowRange).toBe(true);
    expect(result.archetype).toBe('RECOVERY RALLY');
    expect(result.setupDirection).toBe('long');
    expect(result.triggerTag).toBe('Recovery (+13.7%)');
    expect(result.tacticalGuidance).toContain('no longer a fresh bottom test');
  });

  it('keeps the ZEC upper-range drop a pullback until both available levels are below price', () => {
    const base = { coin: 'ZEC', currentPx: 1392.3, change24h: -8.96,
      dayNtlVlm: 796e6, oi: 667e6, ath: 1695, atl: 30.42,
      cvdValue: 0.11, monthlyVp: { pocPrice: 1494.2, vahPrice: 1695, valPrice: 1124.9 }, now };
    const pullback = classifyOpportunity({ ...base,
      activeIndicators: { vwap30d: 1269.5, vwap90d: 928.72 } });
    expect(pullback.archetype).toBe('TOP PULLBACK');
    expect(pullback.setupEvidence.levelState).toBe('pullback');
    expect(pullback.tacticalGuidance).toContain('level breakdown remains unconfirmed');
    const belowBoth = classifyOpportunity({ ...base,
      activeIndicators: { vwap30d: 1450, vwap90d: 928.72 } });
    expect(belowBoth.archetype).toBe('TOP BREAKDOWN');
    expect(belowBoth.setupEvidence.levelState).toBe('below-references');
    expect(belowBoth.tacticalGuidance).toContain('follow-through remains unconfirmed');
  });

  it('describes BTC whale selling as large public-trade pressure without assigning trader identity', () => {
    const result = classifyOpportunity({ coin: 'BTC', currentPx: 82983, change24h: -0.87,
      dayNtlVlm: 2.39e9, oi: 2.97e9, ath: 126297, atl: 9808.6,
      whaleFlowEntry: { buyVol: 0, sellVol: 6.87e6 }, now });
    expect(result.archetype).toBe('WHALE DISTRIBUTION');
    expect(result.tacticalGuidance).toContain('Large public-trade sell volume dominates');
    expect(result.tacticalGuidance).toContain('Trader identity and sustained distribution remain unconfirmed');
    expect(result.tacticalGuidance).not.toContain('Institutional');
  });

  it('leaves the SMSN price-above-VAH setup unconfirmed without institutional claims', () => {
    const result = classifyOpportunity({ coin: 'xyz:SMSN', currentPx: 203.35, change24h: 4.05,
      dayNtlVlm: 95.7e6, oi: 55.9e6, cvdValue: 0.695,
      monthlyVp: { pocPrice: 183.2, vahPrice: 199.57, valPrice: 179.17 },
      activeIndicators: { vwap7d: 201.58, vwap30d: 193.75, vwap90d: 182.15 }, now });
    expect(result.archetype).toBe('VP VAH BREAK');
    expect(result.triggerTag).toContain('Above VAH');
    expect(result.setupEvidence).toMatchObject({ levelState: 'above', confirmation: 'candidate' });
    expect(result.tacticalGuidance).toContain('sustained hold above VAH');
    expect(result.tacticalGuidance).not.toContain('institutional');
  });

  it('makes the WTI VAL fade a watch candidate when observed whale flow and Jev both oppose', () => {
    const result = classifyOpportunity({ coin: 'xyz:CL', currentPx: 90.264, change24h: -2.81,
      dayNtlVlm: 301e6, oi: 140e6, cvdValue: -0.505,
      whaleFlowEntry: { buyVol: 0, sellVol: 395e3 },
      monthlyVp: { pocPrice: 91.013, vahPrice: 97.535, valPrice: 89.565 },
      activeIndicators: { vwap7d: 92.873, vwap30d: 93.861, vwap90d: 85.193 },
      activeJevSignal: { coin: 'xyz:CL', action: 'SELL', conviction: 0.92 }, now });
    expect(result.archetype).toBe('VP RANGE FADE');
    expect(result.setupEvidence).toMatchObject({ direction: 'long', confirmation: 'contested',
      presentation: 'watch', levelState: 'testing', hasConflict: true,
      conflicts: ['opposing whale flow', 'opposing Copilot pressure'] });
    expect(result.triggerTag).toContain('watch');
    expect(result.tacticalGuidance).toContain('Multiple observed signals oppose');
  });

  it('keeps the silver VAL test unconfirmed and does not mistake oscillator distance for opposing volume', () => {
    const result = classifyOpportunity({ coin: 'xyz:SILVER', currentPx: 60.916, change24h: -1.01,
      dayNtlVlm: 110e6, oi: 157.87e6, funding: 0.0006, ath: 122, atl: 54.817,
      cvdValue: -0.499, monthlyVp: { pocPrice: 61.229, vahPrice: 65.897, valPrice: 60.249 },
      activeIndicators: { vwap7d: 62.997, vwap30d: 64.555, vwap90d: 62.461 },
      activeJevSignal: { coin: 'xyz:SILVER', action: 'BUY', conviction: 0.65 }, now });
    expect(result.archetype).toBe('VP RANGE FADE');
    expect(result.setupEvidence).toMatchObject({ direction: 'long', confirmation: 'candidate',
      levelState: 'testing', level: 'VAL', price: 60.249, hasConflict: false,
      conflicts: [] });
    expect(result.hasJevFriction).toBe(false);
    expect(result.tacticalGuidance).toContain('Testing Value Area Low support ($60.249)');
    expect(result.tacticalGuidance).toContain('a support hold and upward follow-through remain unconfirmed');
    expect(result.cvdData.cvdValue).toBe(-0.499);
    expect(result.tacticalGuidance).not.toContain('Opposing CVD oscillator');
    expect(result.tacticalGuidance).not.toContain('support bounce');
  });

  it.each([
    ['long', -0.35, false], ['long', -0.349, false], ['long', 0.65, false],
    ['short', 0.35, false], ['short', 0.349, false], ['short', -0.65, false],
    ['long', 0, false], ['long', null, false], ['short', NaN, false],
  ])('does not treat oscillator sign as signed-flow opposition for a %s candidate (%s)', (direction, cvdValue, conflict) => {
    const long = direction === 'long';
    const result = classifyOpportunity({ coin: 'AUDIT', currentPx: long ? 95.2 : 105.1,
      change24h: long ? -0.8 : 0.8, dayNtlVlm: 20e6, oi: 30e6, cvdValue,
      monthlyVp: { pocPrice: long ? 102 : 98, vahPrice: 105, valPrice: 95 }, now });
    expect(result.archetype).toBe('VP RANGE FADE');
    expect(result.setupDirection).toBe(direction);
    expect(result.setupEvidence.hasConflict).toBe(conflict);
    expect(result.setupEvidence.conflicts.includes('opposing CVD oscillator')).toBe(conflict);
  });

  it.each([-0.65, 0.65])('does not flag CVD as opposing a neutral setup (%s)', (cvdValue) => {
    const result = classifyOpportunity({ coin: 'AUDIT', currentPx: 100, change24h: 0,
      dayNtlVlm: 20e6, oi: 30e6, cvdValue, now });
    expect(result.setupDirection).toBe('neutral');
    expect(result.setupEvidence.conflicts).toEqual([]);
  });

  const compressionBars = (recentWidth = 0.5) => Array.from({ length: 31 }, (_, i) => ({
    t: Math.floor(now / 14_400_000) * 14_400_000 - (31 - i) * 14_400_000,
    o: 100, c: 100, h: 100 + (i < 25 ? 2 : recentWidth), l: 100 - (i < 25 ? 2 : recentWidth), v: 10,
  }));

  it('measures contraction and excludes forming candles from the decision', () => {
    const bars = compressionBars();
    const metrics = computeCompressionMetrics(bars, now);
    expect(metrics).toMatchObject({ status: 'measured', isCompressed: true });
    expect(metrics.atrRatio).toBeCloseTo(0.25);
    expect(metrics.rangeRatio).toBeCloseTo(0.25);
    const forming = { t: Math.floor(now / 14_400_000) * 14_400_000, o: 100, c: 120, h: 140, l: 90, v: 100 };
    expect(computeCompressionMetrics([...bars, forming], now)).toEqual(computeCompressionMetrics(bars, now));
    expect(computeCompressionMetrics(compressionBars(2), now).isCompressed).toBe(false);
    expect(computeCompressionMetrics(compressionBars(3), now).isCompressed).toBe(false);
  });

  it.each(['missing', 'gap', 'stale', 'zero-volume', 'invalid', 'expansion'])('rejects compression with %s candle evidence', (kind) => {
    const bars = compressionBars();
    if (kind === 'missing') bars.pop();
    if (kind === 'gap') bars[15].t -= 14_400_000;
    if (kind === 'stale') bars.forEach(row => { row.t -= 14_400_000; });
    if (kind === 'zero-volume') bars[30].v = 0;
    if (kind === 'invalid') bars[30].c = 110;
    if (kind === 'expansion') { bars[30].h = 105; bars[30].l = 95; }
    expect(computeCompressionMetrics(bars, now).isCompressed).toBe(false);
  });

  it('labels the NEAR small-net-move example as turnover until contraction is measured', () => {
    const opp = classifyOpportunity({ coin: 'NEAR', currentPx: 4.9881, markPx: 4.9881, change24h: 1.6,
      dayNtlVlm: 351e6, oi: 341.9e6, ath: 20.642, atl: 0.83681,
      activeIndicators: { vwap7d: 4.7833, vwap30d: 3.7878, vwap90d: 3.2139 }, now });
    expect(opp.archetype).toBe('HIGH TURNOVER');
    expect(opp.setupDirection).toBe('neutral');
    expect(opp.tacticalGuidance).toContain('contraction is unavailable');
    expect(opp.compressionData.isCompressed).toBe(false);
  });

  it('uses verified closed candles for compression and captures that evidence for replay', () => {
    const captures = [];
    candleCache.set('AUDIT:4h', compressionBars());
    const result = evaluateMarketUniverse({ ...base, assetSnapshots: {
      AUDIT: { markPx: 100, change: 0.2, dayNtlVlm: 90e6, oi: 60e6 },
    }, onEvaluation: row => captures.push(row) })[0];
    expect(result.archetype).toBe('VOL SQUEEZE');
    expect(result.compressionData.isCompressed).toBe(true);
    expect(captures[0].input.compressionCandles).toHaveLength(31);
    rvwapSourceMetaCache.set('AUDIT', { verifiedAt: now - 20 * 60_000 });
    const expired = evaluateMarketUniverse({ ...base, assetSnapshots: {
      AUDIT: { markPx: 100, change: 0.2, dayNtlVlm: 90e6, oi: 60e6 },
    } })[0];
    expect(expired.archetype).toBe('HIGH TURNOVER');
    expect(expired.compressionData.status).toBe('unavailable');
  });

  it('keeps retail promotions, unrelated tickers, and duplicate headlines out of catalyst scoring', () => {
    const stories = [
      { title: 'Samsung 65-inch QN70H price drops to $897.99', publishedAt: now - 30_000, sentiment: 'bullish' },
      { title: 'Samsung soundbar discount on Amazon', publishedAt: now - 30_000, sentiment: 'bullish' },
      { title: 'Bitcoin ETF inflows rise', publishedAt: now - 30_000, sentiment: 'bullish' },
      { title: 'Samsung earnings rise on foundry demand - Reuters', publishedAt: now - 30_000, sentiment: 'bullish' },
      { title: 'Samsung earnings rise on foundry demand - Bloomberg', publishedAt: now - 40_000, sentiment: 'bullish' },
    ];
    expect(computeNewsScore(stories, now, 'xyz:SMSN')).toMatchObject({ count: 1, excludedCount: 3, duplicateCount: 1, dominantSentiment: 'bullish' });
    expect(computeNewsScore([...stories].reverse(), now, 'xyz:SMSN')).toEqual(computeNewsScore(stories, now, 'xyz:SMSN'));
    expect(computeNewsScore([stories[2]], now, 'NEAR').score).toBe(0);
    expect(computeNewsScore([{ title: 'NEAR Protocol launches ETF', publishedAt: now - 60_000 }], now, 'NEAR').count).toBe(1);
    expect(computeNewsScore([{ title: 'Oil price falls as crude exports surge', publishedAt: now - 60_000 }], now, 'xyz:CL').count).toBe(1);
  });

  it('explains a BTC long-liquidation bounce using the executed event, including opposing whale flow', () => {
    const result = classifyOpportunity({
      coin: 'BTC', currentPx: 83838, change24h: 1.01, dayNtlVlm: 2.31e9, oi: 2.89e9,
      liquidations: [{ px: 83580, value: 198_920, side: 'Sell', time: now - 120_000 }],
      whaleFlowEntry: { buyVol: 0, sellVol: 3.2e6 }, now,
    });
    expect(result.archetype).toBe('LIQ SWEEP REV');
    expect(result.setupDirection).toBe('long');
    expect(result.poolData.poolNotional).toBe(0);
    expect(result.poolData).toMatchObject({
      sweepSide: 'longs', sweepNotional: 198_920, sweepPrice: 83580,
      sweepTime: now - 120_000, sweepAgeMs: 120_000, sweepSource: 'executed-liquidation',
    });
    expect(result.setupEvidence).toMatchObject({
      direction: 'long', confirmation: 'candidate', notional: 198_920,
      kind: 'executed-liquidation', hasConflict: true, price: 83580,
    });
    expect(result.triggerTag).toBe('Long candidate · $198.92K liq');
    expect(result.tacticalGuidance).toContain('longs liquidated');
    expect(result.tacticalGuidance).toContain('2m ago');
    expect(result.tacticalGuidance).toContain('0.31% above');
    expect(result.tacticalGuidance).toContain('hold above $83580');
    expect(result.tacticalGuidance).toContain('below $83580 invalidates');
    expect(result.tacticalGuidance).toContain('Opposing whale flow: $3.20M sellers');
    expect(result.tacticalGuidance).not.toContain('$0.00');
    expect(result.tacticalGuidance).not.toContain('high-conviction');
  });

  it('separates cleared cluster evidence from remaining pools and normalizes cluster timestamps', () => {
    const result = computeLiquidityPoolScore({ currentPx: 100, change24h: -0.5, now,
      clusters: [
        { price: 101, notional: 600_000, side: 'short', cleared: true, clearTime: (now - 180_000) / 1000 },
        { price: 103, notional: 900_000, side: 'short' },
      ],
    });
    expect(result).toMatchObject({
      isSweepReversal: true, sweepSide: 'shorts', sweepNotional: 600_000,
      sweepPrice: 101, sweepTime: now - 180_000, sweepAgeMs: 180_000,
      sweepSource: 'cleared-cluster', poolNotional: 900_000,
    });
  });

  it('uses the newest rejection consistently across input order and identifies mixed directions', () => {
    const liquidations = [
      { px: 99, value: 200_000, side: 'A', time: now - 180_000 },
      { px: 101, value: 300_000, side: 'B', time: now - 60_000 },
    ];
    const options = { currentPx: 100, change24h: 0, now };
    const result = computeLiquidityPoolScore({ ...options, liquidations });
    expect(result).toEqual(computeLiquidityPoolScore({ ...options, liquidations: [...liquidations].reverse() }));
    expect(result).toMatchObject({ sweepSide: 'shorts', sweepPrice: 101, sweepNotional: 300_000, sweepHasConflict: true });
    const opp = classifyOpportunity({ coin: 'BTC', ...options, liquidations });
    expect(opp.setupDirection).toBe('short');
    expect(opp.setupEvidence.hasConflict).toBe(true);
    expect(opp.tacticalGuidance).toContain('Mixed evidence');
    expect(opp.tacticalGuidance).toContain('hold below $101');
    expect(opp.tacticalGuidance).toContain('above $101 invalidates');
  });

  it('expires sweep evidence and rejects future, missing-time, tiny and nonfinite events', () => {
    for (const event of [
      { time: now - 20 * 60_000 - 1 }, { time: now + 1 }, { time: 0 },
      { value: 99_999 }, { value: Infinity }, { px: Infinity },
    ]) {
      expect(computeLiquidityPoolScore({ currentPx: 100, now,
        liquidations: [{ px: 101, value: 300_000, side: 'B', time: now - 60_000, ...event }],
      })).toMatchObject({ isSweepReversal: false, sweepSide: 'none', sweepNotional: 0, sweepPrice: null });
    }
    const result = computeLiquidityPoolScore({ currentPx: 100, now,
      liquidations: [{ px: 101, value: 300_000, side: 'B', time: (now - 60_000) / 1000 }],
    });
    expect(result).toMatchObject({ isSweepReversal: true, sweepAgeMs: 60_000 });
  });

  it('expires old flow windows and whale prints', () => {
    const result = evaluate({
      flowCache: new Map([['AUDIT', { buyVol: 20e6, newestTimeMs: now - 3_600_001 }]]),
      whaleFlowCache: new Map([['AUDIT', { buyVol: 5e6, newestTimeMs: now - 3_600_001 }]]),
      largeTradeCache: new Map([['AUDIT', [{ px: 100, value: 2e6, side: 'B', time: now - 3_600_001 }]]]),
    });
    expect(result.whaleScore).toBe(0);
  });

  it('does not promote a small large-trade print to a whale signal', () => {
    const result = evaluate({ largeTradeCache: new Map([['AUDIT', [
      { px: 100, value: 5000, side: 'B', time: now - 1000 },
    ]]]) });
    expect(result.whaleScore).toBe(0);
  });

  it('excludes flow from disconnected or previous-connection subscriptions', () => {
    const flowCache = new Map([['AUDIT', { whaleBuyVol: 20e6, newestTimeMs: now }]]);
    expect(evaluate({ flowCache, isFlowEligible: () => true }).whaleScore).toBeGreaterThan(0);
    expect(evaluate({ flowCache, isFlowEligible: () => false }).whaleScore).toBe(0);
  });

  it('expires cached Jev confluence and toxic halts', () => {
    const result = evaluate({ jevSignalsByCoin: new Map([['AUDIT', {
      coin: 'AUDIT', action: 'BUY', conviction: 1, isToxicHalted: true,
      timestamp: now - 61_000, toxicHaltRemainingSeconds: 15,
    }]]) });
    expect(result.jevSignal).toBeNull();
    expect(result.isToxicHalted).toBe(false);
  });

  it('does not revive stale CVD through the indicator cache', () => {
    const assetSnapshots = { AUDIT: { markPx: 83838, change: 0.5, dayNtlVlm: 2.31e9, oi: 2.89e9 } };
    const liquidationCache = new Map([['AUDIT', [{ px: 83580, value: 198_920, side: 'Sell', time: now - 120_000 }]]]);
    const fresh = evaluate({ assetSnapshots, liquidationCache,
      cvdReadings: new Map([['AUDIT', { value: -0.65, barTime: (now - 3_600_000) / 1000 }]]) });
    expect(fresh.setupDirection).toBe('long');
    expect(fresh.cvdData.cvdValue).toBe(-0.65);
    expect(fresh.setupEvidence.conflicts).not.toContain('opposing CVD oscillator');
    const result = evaluate({
      assetSnapshots, liquidationCache,
      cvdReadings: new Map([['AUDIT', { value: -1, barTime: (now - 6 * 3_600_000) / 1000 }]]),
      coinIndicatorCache: new Map([['AUDIT', { cvdOscillatorValue: -1 }]]),
    });
    expect(result.cvdData.cvdValue).toBeNull();
    expect(result.setupEvidence.conflicts).not.toContain('opposing CVD oscillator');
  });

  it('preserves a measured zero CVD in a Map', () => {
    expect(evaluate({ cvdReadings: new Map([['AUDIT', 0]]) }).cvdData.cvdValue).toBe(0);
  });

  it('invalidates candle indicators when unchanged history becomes stale', () => {
    candleCache.set('AUDIT:4h', bars());
    const cache = new Map();
    expect(evaluate({ coinIndicatorCache: cache }).activeIndicators.vwap90d).toBe(100);
    const stale = evaluate({ coinIndicatorCache: cache, now: now + 12 * 3_600_000 });
    expect(stale.activeIndicators.vwap90d).toBeNull();
    expect(stale.vpData.score).toBe(0);
  });

  it('invalidates indicators after a historical correction outside the last six bars', () => {
    const rows = bars();
    candleCache.set('AUDIT:4h', rows);
    const cache = new Map();
    const first = evaluate({ coinIndicatorCache: cache }).activeIndicators.vwap30d;
    rows[500] = { ...rows[500], h: 200, c: 200, v: 1e6 };
    expect(evaluate({ coinIndicatorCache: cache }).activeIndicators.vwap30d).toBeGreaterThan(first);
  });

  it('rejects invalid live prices instead of ranking an unpriced market', () => {
    expect(evaluateMarketUniverse({ ...base, assetSnapshots: {
      BAD: { markPx: 'Infinity', change: 20, oi: 1e9, dayNtlVlm: 1e9 },
    } })).toEqual([]);
  });

  it('expires market snapshots and ignores stale mids', () => {
    expect(evaluateMarketUniverse({ ...base, assetSnapshots: {
      AUDIT: { ...base.assetSnapshots.AUDIT, updatedAt: now - 300_001 },
    } })).toEqual([]);
    expect(evaluate({ allMids: { AUDIT: 200 }, lastPriceUpdateAt: { AUDIT: now - 60_001 } }).currentPx).toBe(100);
  });

  it('keeps the 24h change consistent with the live price and snapshot baseline', () => {
    expect(evaluate({ allMids: { AUDIT: 110 } }).change24h).toBeCloseTo(12.2);
  });

  it('treats a Jev buy as friction against an upside-extension fade', () => {
    const result = classifyOpportunity({ coin: 'AUDIT', currentPx: 103, vwap: 100,
      vwapBands: { upperOuter: 102, lowerOuter: 98 }, change24h: 3,
      activeJevSignal: { coin: 'AUDIT', action: 'BUY', conviction: 0.9 },
    });
    expect(result.archetype).toBe('EXTENDED');
    expect(result.hasJevFriction).toBe(true);
  });

  it('excludes malformed candles from VWAP', () => {
    const rows = bars().slice(-5);
    rows.push({ h: Infinity, l: 99, c: 100, v: 10 });
    expect(computeVwapFromCandles(rows)).toBe(100);
  });

  it('does not count executed liquidations as resting pools', () => {
    const result = computeLiquidityPoolScore({ currentPx: 100, change24h: 2, now,
      liquidations: [{ px: 102, value: 1e6, side: 'B', time: now - 30 * 60_000 }],
    });
    expect(result.poolNotional).toBe(0);
    expect(result.isMagnetPull).toBe(false);
    expect(result.score).toBe(0);
  });

  it('does not call a future cleared cluster a reversal', () => {
    expect(computeLiquidityPoolScore({ currentPx: 100, now,
      clusters: [{ price: 101, notional: 1e6, cleared: true, clearTime: now + 3_600_000 }],
    }).isSweepReversal).toBe(false);
  });

  it('preserves the negative sign on below-VWAP trigger telemetry', () => {
    const result = classifyOpportunity({ coin: 'AUDIT', currentPx: 95, vwap: 100,
      vwapBands: { upperOuter: 102, lowerOuter: 98 }, change24h: -3 });
    expect(result.triggerTag).toBe('-5.0% vwap');
  });
});

describe('live scanner findings', () => {
  it.each([
    { buyVol: 300006, sellVol: 1632213, isBuy: true, side: 'sellers', archetype: 'WHALE DISTRIBUTION' },
    { buyVol: 32810785, sellVol: 9991569, isBuy: false, side: 'buyers', archetype: 'WHALE ACCUMULATION' },
  ])('keeps $side aggregate direction when a small opposing print arrives', ({ buyVol, sellVol, isBuy, side, archetype }) => {
    const result = classifyOpportunity({ coin: 'AUDIT', currentPx: 100, change24h: 0,
      whaleFlowEntry: { buyVol, sellVol },
      activeIndicators: { lastWhaleMarker: { price: 100, notional: 100_000, isBuy } }, now });
    expect(result.whaleData).toMatchObject({ dominantSide: side, hasConflict: true, evidenceSource: 'whale-flow', markerScore: 55 });
    expect(result.whaleData.score).toBe(result.whaleData.flowScore);
    expect(result.whaleData.directionalNotional).toBe(side === 'buyers' ? buyVol : sellVol);
    expect(result.archetype).toBe(archetype);
  });

  it('uses only print intensity when aggregate flow is balanced', () => {
    const result = classifyOpportunity({ coin: 'AUDIT', currentPx: 100,
      whaleFlowEntry: { buyVol: 50e6, sellVol: 50e6 },
      activeIndicators: { lastWhaleMarker: { price: 100, notional: 100_000, isBuy: true } }, now });
    expect(result.whaleData).toMatchObject({ score: 55, evidenceSource: 'print', directionalNotional: 100_000 });
    expect(result.archetype).not.toBe('WHALE ACCUMULATION');
  });

  it('requires source verification even when a complete-looking candle series exists', () => {
    candleCache.set('AUDIT:4h', bars());
    rvwapSourceMetaCache.delete('AUDIT');
    const result = evaluate();
    expect(result.dataReadiness.isProvisional).toBe(true);
    expect(result.activeIndicators?.vwap7d ?? null).toBeNull();
  });

  it('does not let a partial bar age into a verified closed bar at a 4h boundary', () => {
    const partial = { t: now, T: now + 14_400_000 - 1, o: 100, h: 105, l: 99, c: 101, v: 5 };
    candleCache.set('AUDIT:4h', [...bars(), partial]);
    const verification = now + 14_400_000 - 30_000;
    rvwapSourceMetaCache.set('AUDIT', { verifiedAt: verification });
    expect(evaluate({ now: verification }).activeIndicators.vwap7d).toBeGreaterThan(0);
    const afterBoundary = evaluate({ now: now + 14_400_000 + 1 });
    expect(afterBoundary.dataReadiness.isProvisional).toBe(true);
    expect(afterBoundary.activeIndicators?.vwap7d ?? null).toBeNull();
    rvwapSourceMetaCache.set('AUDIT', { verifiedAt: now + 14_400_000 + 1 });
    expect(evaluate({ now: now + 14_400_000 + 1 }).activeIndicators.vwap7d).toBeGreaterThan(0);
  });

  it('invalidates unchanged HTTP results carrying old source verification', () => {
    candleCache.set('AUDIT:4h', bars());
    const cache = new Map();
    expect(evaluate({ coinIndicatorCache: cache }).activeIndicators.vwap7d).toBe(100);
    rvwapSourceMetaCache.set('AUDIT', { verifiedAt: now, loadedAt: now + 900_001 });
    expect(evaluate({ now: now + 900_001, coinIndicatorCache: cache }).activeIndicators.vwap7d).toBeNull();
  });

  it('keeps a measured zero CVD input eligible', () => {
    const barTime = (now - 3_600_000) / 1000;
    const result = evaluate({ cvdReadings: new Map([['AUDIT', { value: 0, barTime, receivedAtMs: now - 1 }]]) });
    expect(result.cvdData.cvdValue).toBe(0);
  });
});
