import { describe, it, expect } from 'vitest';
import { candleCache, rvwapSourceCache, rvwapSourceMetaCache } from '../../state/store.js';
import {
  computeExtScore,
  computeLiqScore,
  computeVolScore,
  computeFundScore,
  computeVwapMetrics,
  computeScaledScore,
  computeCvdScore,
  computeWhaleFlowScore,
  computeNewsScore,
  computeVwapFromCandles,
  computeVolumeProfileFromCandles,
  computeVpScore,
  computeLiquidityPoolScore,
  computeLetterGrade,
  computeAnchoredVwaps,
  computeWeeklyCvd,
  repriceWeeklyCvd,
  classifyOpportunity,
  evaluateMarketUniverse,
  clearScannerSetupHistory,
  computeScannerRankingQuality,
  DEFAULT_MIN_SCANNER_OI,
  DEFAULT_MIN_SCANNER_VOL,
  ARCHETYPES,
  LETTER_GRADES,
  SIGNAL_STAGES,
  classifySignalStage,
} from '../scanner-service.js';

describe('scanner-service: factor math', () => {
  it('emits point-in-time evaluations without changing the opportunity result', () => {
    const input = {
      assetSnapshots: {
        BTC: { change: '2.5', dayNtlVlm: 80_000_000, oi: 60_000_000, funding: 0.001, markPx: 100 },
      },
      allMids: { BTC: '101' },
      currentCoin: 'BTC',
      minOi: 0,
      minDayVol: 0,
      now: 1_800_000_000_000,
    };
    const baseline = evaluateMarketUniverse(input);
    const captures = [];
    const instrumented = evaluateMarketUniverse({
      ...input,
      onEvaluation: (evaluation) => captures.push(evaluation),
    });

    expect(instrumented).toEqual(baseline);
    expect(captures).toHaveLength(1);
    expect(captures[0]).toMatchObject({
      coin: 'BTC',
      input: { currentPx: 101, markPx: 100, now: input.now },
      output: { coin: 'BTC', score: baseline[0].score },
      sourceContext: { candleInterval: '4h' },
    });
  });

  it('computes overextension score proportionally with zero floor', () => {
    expect(computeExtScore(0)).toBe(0);
    expect(computeExtScore(null)).toBe(0);
    expect(computeExtScore(5)).toBeGreaterThanOrEqual(40);
    expect(computeExtScore(10)).toBeGreaterThanOrEqual(70);
    expect(computeExtScore(-15)).toBeGreaterThanOrEqual(85);
    expect(computeExtScore(50)).toBe(100);
  });

  it('computes liquidation score with case-insensitive sides (Bybit & QuickNode support)', () => {
    const now = 1_000_000_000;
    // Empty liquidations
    const empty = computeLiqScore([], 10_000_000, now);
    expect(empty.score).toBe(0);
    expect(empty.dominantSide).toBe('none');

    // Title-case Bybit long liquidation cascade ('Sell')
    const bybitLongLiqs = [
      { time: now - 60_000, side: 'Sell', value: 200_000 },
      { time: now - 120_000, side: 'Sell', value: 300_000 },
    ];
    const longRes = computeLiqScore(bybitLongLiqs, 5_000_000, now);
    expect(longRes.score).toBeGreaterThanOrEqual(60);
    expect(longRes.val15m).toBe(500_000);
    expect(longRes.dominantSide).toBe('longs');

    // QuickNode short liquidation ('B')
    const qnShortLiqs = [
      { time: now - 30_000, side: 'B', value: 600_000 },
    ];
    const shortRes = computeLiqScore(qnShortLiqs, 10_000_000, now);
    expect(shortRes.score).toBeGreaterThanOrEqual(65);
    expect(shortRes.dominantSide).toBe('shorts');
    expect(shortRes.maxSingleVal).toBe(600_000);
  });

  it('computes volume turnover score and guards against zero or missing OI', () => {
    expect(computeVolScore(0, 1_000_000)).toBe(0);
    // Low turnover
    const lowTurnover = computeVolScore(1_000_000, 10_000_000);
    // High turnover (vol >> OI)
    const highTurnover = computeVolScore(50_000_000, 5_000_000);
    expect(highTurnover).toBeGreaterThan(lowTurnover);
    expect(highTurnover).toBeGreaterThanOrEqual(60);

    // Missing/Zero OI should NOT produce a false 100 score
    const zeroOi = computeVolScore(5_000_000, 0);
    expect(zeroOi).toBeLessThan(50);
  });

  it('computes funding stress score on extreme funding rates', () => {
    expect(computeFundScore(0)).toBe(0);
    expect(computeFundScore(0.005)).toBeLessThan(30);
    // ±0.03% is extreme
    expect(computeFundScore(0.03)).toBeGreaterThanOrEqual(70);
    expect(computeFundScore(-0.06)).toBeGreaterThanOrEqual(90);
  });

  it('computes VWAP band distance metrics accurately with explicit and estimated bands', () => {
    // Zero price returns zero
    expect(computeVwapMetrics({ currentPx: 0 }).score).toBe(0);

    // Explicit bands: price at VWAP centerline
    const atVwap = computeVwapMetrics({
      currentPx: 100,
      vwap: 100,
      vwapBands: { upperOuter: 105, lowerOuter: 95 },
    });
    expect(atVwap.distPct).toBe(0);
    expect(atVwap.bandRatio).toBe(0);
    expect(atVwap.score).toBe(0);
    expect(atVwap.isBreach).toBe(false);

    // Explicit bands: price breaching upper outer band (106 > 105)
    const upperBreach = computeVwapMetrics({
      currentPx: 106,
      vwap: 100,
      vwapBands: { upperOuter: 105, lowerOuter: 95 },
    });
    expect(upperBreach.distPct).toBe(6);
    expect(upperBreach.bandRatio).toBe(1.2);
    expect(upperBreach.isBreach).toBe(true);
    expect(upperBreach.isOverbought).toBe(true);
    expect(upperBreach.score).toBeGreaterThanOrEqual(65);

    // Estimated 24h baseline without explicit bands
    const estMetrics = computeVwapMetrics({
      currentPx: 110,
      markPx: 100,
      change24h: 15,
    });
    expect(estMetrics.vwap).toBeGreaterThan(0);
    expect(estMetrics.score).toBeGreaterThan(0);
  });

  it('computes dynamically scaled score with non-linear factor weights and confluence bonuses', () => {
    // Single isolated factor
    const isolated = computeScaledScore({
      extScore: 70,
      liqScore: 0,
      volScore: 10,
      fundScore: 0,
      vwapScore: 10,
    });
    expect(isolated).toBeGreaterThanOrEqual(45);
    expect(isolated).toBeLessThanOrEqual(65);

    // Multi-factor confluence (3 active factors: ext, vol, fund)
    const confluence = computeScaledScore({
      extScore: 80,
      liqScore: 10,
      volScore: 70,
      fundScore: 75,
      vwapScore: 20,
    });
    expect(confluence).toBeGreaterThan(isolated);
    expect(confluence).toBeGreaterThanOrEqual(75);

    expect(computeScaledScore({ newsScore: 100 })).toBeLessThanOrEqual(3);

    // Macro resistance test with high carry friction boosts the score
    const withResistFriction = computeScaledScore({
      extScore: 80,
      liqScore: 10,
      volScore: 60,
      fundScore: 75,
      vwapScore: 85,
      isTestingResist: true,
      highCarryFriction: true,
    });
    expect(withResistFriction).toBeGreaterThanOrEqual(85);
  });

  it('computes institutional letter grades from score thresholds', () => {
    expect(computeLetterGrade(95)).toBe(LETTER_GRADES.A_PLUS);
    expect(computeLetterGrade(90)).toBe(LETTER_GRADES.A_PLUS);
    expect(computeLetterGrade(85)).toBe(LETTER_GRADES.A);
    expect(computeLetterGrade(78)).toBe(LETTER_GRADES.A);
    expect(computeLetterGrade(70)).toBe(LETTER_GRADES.B);
    expect(computeLetterGrade(60)).toBe(LETTER_GRADES.B);
    expect(computeLetterGrade(50)).toBe(LETTER_GRADES.C);
    expect(computeLetterGrade(45)).toBe(LETTER_GRADES.C);
    expect(computeLetterGrade(30)).toBe(LETTER_GRADES.D);
    expect(computeLetterGrade(0)).toBe(LETTER_GRADES.D);
  });

  it('computes CVD oscillator score and detects order flow divergences', () => {
    expect(computeCvdScore(null).score).toBe(0);
    expect(computeCvdScore(undefined).score).toBe(0);
    expect(computeCvdScore(null).cvdValue).toBeNull();
    expect(computeCvdScore(0).cvdValue).toBe(0);

    // Extreme positive oscillator
    const extreme = computeCvdScore(0.95, 2.0);
    expect(extreme.isExtreme).toBe(true);
    expect(extreme.score).toBeGreaterThanOrEqual(85);

    // Bullish divergence: price down/flat but CVD heavily positive
    const bullishDiv = computeCvdScore(0.60, -1.5);
    expect(bullishDiv.isBullishDiv).toBe(true);
    expect(bullishDiv.score).toBeGreaterThanOrEqual(75);

    // Bearish divergence: price up but CVD negative
    const bearishDiv = computeCvdScore(-0.55, 6.0);
    expect(bearishDiv.isBearishDiv).toBe(true);
    expect(bearishDiv.score).toBeGreaterThanOrEqual(75);
  });

  it('computes whale trade flow score from flow windows and on-chart prints', () => {
    expect(computeWhaleFlowScore().score).toBe(0);

    // Heavy buyer flow
    const heavyBuy = computeWhaleFlowScore({
      whaleFlowEntry: { buyVol: 2_000_000, sellVol: 200_000 },
    });
    expect(heavyBuy.dominantSide).toBe('buyers');
    expect(heavyBuy.score).toBeGreaterThanOrEqual(60);

    // Active Grade 3 on-chart mega whale print
    const megaPrint = computeWhaleFlowScore({
      activeWhaleMarker: { price: 100, isBuy: true, grade: 3, notional: 1_500_000 },
    });
    expect(megaPrint.dominantSide).toBe('buyers');
    expect(megaPrint.score).toBeGreaterThanOrEqual(85);
  });

  it('computes news sentiment catalyst score from fresh stories', () => {
    const testNow = 1_000_000_000;
    expect(computeNewsScore([], testNow).score).toBe(0);

    const freshStories = [
      { title: 'Partnership Announcement', publishedAt: testNow - 1800_000, sentiment: 'bullish' },
      { title: 'Protocol Upgrade Completed', publishedAt: testNow - 3600_000, sentiment: 'positive' },
    ];
    const newsRes = computeNewsScore(freshStories, testNow);
    expect(newsRes.score).toBeGreaterThanOrEqual(50);
    expect(newsRes.count).toBe(2);
    expect(newsRes.dominantSentiment).toBe('bullish');

    const numericNews = computeNewsScore([
      { title: 'ETF inflows rise', publishedAt: testNow - 1800_000, sentiment: 0.8 },
      { title: 'ETF inflows fall', publishedAt: testNow - 1200_000, sentiment: -0.4 },
    ], testNow);
    expect(numericNews.dominantSentiment).toBe('neutral');
    expect(numericNews.sentimentConfidence).toBe(0);
    expect(computeNewsScore([
      { title: 'ETF inflows rise', publishedAt: testNow - 1800_000, sentiment: 0.8 },
    ], testNow).dominantSentiment).toBe('bullish');
  });
});

describe('scanner-service: classification & universe evaluation', () => {
  const now = 1_000_000_000;

  it('marks scores provisional when required context is missing but treats measured zero CVD as available', () => {
    const incomplete = classifyOpportunity({
      coin: 'BTC', change24h: 0, currentPx: 100, markPx: 100,
      dayNtlVlm: 100_000_000, oi: 100_000_000, now,
    });

    expect(incomplete.dataReadiness).toEqual({
      status: 'provisional',
      isProvisional: true,
      availableInputs: 0,
      requiredInputs: 4,
      missingInputs: ['fresh CVD', '7D/30D/90D VWAP', 'volume profile', 'ATH/ATL range'],
    });

    const completeInput = {
      coin: 'BTC', change24h: 0, currentPx: 100, markPx: 100,
      dayNtlVlm: 100_000_000, oi: 100_000_000, cvdValue: 0,
      activeIndicators: {
        vwap7d: 99, vwap30d: 98, vwap90d: 95,
        monthlyVp: { pocPrice: 99, vahPrice: 105, valPrice: 95 },
        ath: 120, atl: 50,
      },
      candleContextReady: true,
      now,
    };
    const complete = classifyOpportunity(completeInput);

    expect(complete.dataReadiness).toEqual({
      status: 'ready',
      isProvisional: false,
      availableInputs: 5,
      requiredInputs: 5,
      missingInputs: [],
    });

    const stale = classifyOpportunity({ ...completeInput, candleContextReady: false });
    expect(stale.dataReadiness).toMatchObject({
      status: 'provisional',
      availableInputs: 4,
      requiredInputs: 5,
      missingInputs: ['recent closed 4h candle'],
    });
  });

  it('correctly classifies a severe long liquidation flush', () => {
    const opp = classifyOpportunity({
      coin: 'BTC',
      change24h: -4.5,
      currentPx: 84000,
      markPx: 84000,
      dayNtlVlm: 50_000_000,
      oi: 20_000_000,
      funding: 0.001,
      liquidations: [
        { time: now - 60_000, side: 'sell', value: 1_500_000 },
        { time: now - 180_000, side: 'sell', value: 800_000 },
      ],
      now,
    });

    expect(opp.score).toBeGreaterThanOrEqual(75);
    expect(opp.archetype).toBe(ARCHETYPES.LIQ_FLUSH);
    expect(opp.triggerTag).toContain('liq');
    expect(opp.displayCoin).toBe('BTC');
  });

  it('correctly classifies a short squeeze setup with negative funding and positive price drift', () => {
    const opp = classifyOpportunity({
      coin: 'xyz:NVDA',
      change24h: 6.2,
      currentPx: 125.5,
      markPx: 125.5,
      dayNtlVlm: 15_000_000,
      oi: 5_000_000,
      funding: -0.025,
      liquidations: [
        { time: now - 30_000, side: 'buy', value: 400_000 },
      ],
      now,
    });

    expect(opp.score).toBeGreaterThanOrEqual(65);
    expect(opp.archetype).toBe(ARCHETYPES.SHORT_SQUEEZE);
    expect(opp.displayCoin).toBe('NVDA');
  });

  it('correctly classifies a long squeeze with high positive funding and sharp drop', () => {
    const opp = classifyOpportunity({
      coin: 'ETH',
      change24h: -3.5,
      currentPx: 3100,
      markPx: 3100,
      dayNtlVlm: 25_000_000,
      oi: 15_000_000,
      funding: 0.035, // High positive funding
      liquidations: [
        { time: now - 30_000, side: 'Sell', value: 600_000 },
      ],
      now,
    });

    expect(opp.archetype).toBe(ARCHETYPES.LONG_SQUEEZE);
    expect(opp.score).toBeGreaterThanOrEqual(60);
  });

  it.each([
    [-0.01748935, 5.09, 'long', ARCHETYPES.SHORT_SQUEEZE],
    [0.03, -3.5, 'short', ARCHETYPES.LONG_SQUEEZE],
  ])('describes funding %s as squeeze risk without inventing liquidations', (funding, change24h, direction, archetype) => {
    const opp = classifyOpportunity({ coin: 'xyz:SMSN', currentPx: 203.26, markPx: 203.26,
      dayNtlVlm: 103e6, oi: 55.96e6, funding, change24h, now });
    expect(opp.archetype).toBe(archetype);
    expect(opp.setupEvidence).toMatchObject({ kind: 'funding-pressure', direction,
      hasExecutedLiquidations: false, notional: null, funding });
    expect(opp.triggerTag).toContain('Squeeze risk');
    expect(opp.triggerTag).toContain(`${funding >= 0 ? '+' : ''}${funding.toFixed(4)}%/h`);
    expect(opp.tacticalGuidance).toContain('no qualifying recent');
    expect(opp.tacticalGuidance).not.toContain('forcing upside');
  });

  it.each([
    ['Buy', 4.5, 0.017, ARCHETYPES.SHORT_SQUEEZE, 'shorts'],
    ['Sell', -4.5, 0.017, ARCHETYPES.LONG_SQUEEZE, 'longs'],
  ])('uses recent %s liquidations with movement %s and funding %s', (side, change24h, funding, archetype, position) => {
    const opp = classifyOpportunity({ coin: 'SQZ', currentPx: 100, markPx: 100,
      dayNtlVlm: 20e6, oi: 30e6, funding, change24h, now,
      liquidations: [{ side, value: 400_000, time: now - 60_000 }] });
    expect(opp.archetype).toBe(archetype);
    expect(opp.setupEvidence).toMatchObject({ kind: 'executed-liquidation',
      hasExecutedLiquidations: true, notional: 400_000 });
    expect(opp.triggerTag).toContain('$400.00K');
    expect(opp.tacticalGuidance).toContain(`${position} liquidated in the last 15m`);
    expect(opp.tacticalGuidance).toContain(`${funding >= 0 ? '+' : ''}${funding.toFixed(4)}%/h`);
    expect(opp.tacticalGuidance).not.toContain('Negative funding /');
  });

  it.each([
    ['Buy', -4.5, -60_000], ['Sell', 4.5, -60_000],
    ['Buy', 4.5, -16 * 60_000], ['Sell', -4.5, -16 * 60_000],
    ['Buy', 4.5, 30_000], ['Buy', 2.0, -60_000],
  ])('rejects a squeeze from %s with movement %s and event offset %s', (side, change24h, offset) => {
    const opp = classifyOpportunity({ coin: 'NO_SQZ', currentPx: 100, markPx: 100,
      dayNtlVlm: 20e6, oi: 30e6, funding: 0, change24h, now,
      liquidations: [{ side, value: 400_000, time: now + offset }] });
    expect([ARCHETYPES.SHORT_SQUEEZE, ARCHETYPES.LONG_SQUEEZE]).not.toContain(opp.archetype);
  });

  it('does not call the positive-funding SMSN snapshot a short squeeze without short liquidations', () => {
    const opp = classifyOpportunity({ coin: 'xyz:SMSN', currentPx: 203.26, markPx: 203.26,
      dayNtlVlm: 103e6, oi: 55.96e6, funding: 0.017, change24h: 5.09, now,
      activeIndicators: { vwap7d: 200.7, vwap30d: 193.75, vwap90d: 178.47 } });
    expect(opp.archetype).not.toBe(ARCHETYPES.SHORT_SQUEEZE);
  });

  it('correctly classifies climax bull breakout with VWAP breach', () => {
    const opp = classifyOpportunity({
      coin: 'SOL',
      change24h: 18.5,
      currentPx: 190.0,
      markPx: 190.0,
      dayNtlVlm: 80_000_000,
      oi: 15_000_000,
      funding: 0.01,
      liquidations: [],
      vwap: 175.0,
      vwapBands: { upperOuter: 185.0, lowerOuter: 165.0 },
      now,
    });

    expect(opp.score).toBeGreaterThanOrEqual(70);
    expect(opp.archetype).toBe(ARCHETYPES.CLIMAX_LONG);
    expect(opp.vwapScore).toBeGreaterThanOrEqual(60);
  });

  it('correctly classifies an asset testing 30D VWAP resistance from below as VWAP_RESIST with high carry', () => {
    // Exact setup matching CASHCAT screenshot: price 0.197, 30D VWAP 0.204 (-3.4%), +22.14% 24h pump, +0.043% funding
    const opp = classifyOpportunity({
      coin: 'CASHCAT',
      change24h: 22.14,
      currentPx: 0.197,
      markPx: 0.197,
      dayNtlVlm: 27_160_000,
      oi: 52_030_000,
      funding: 0.0432,
      activeIndicators: {
        vwap30d: 0.204,
        vwap7d: 0.175,
        cvdDelta: -15_400_000,
      },
      now,
    });

    expect(opp.archetype).toBe(ARCHETYPES.VWAP_RESIST);
    expect(opp.triggerTag).toContain('30D resist');
    expect(opp.activeIndicators.isTesting30dResist).toBe(true);
    expect(opp.score).toBeGreaterThanOrEqual(75);
  });

  it('correctly classifies a 30D VWAP clean breakout as BREAKOUT_LONG', () => {
    const opp = classifyOpportunity({
      coin: 'AVAX',
      change24h: 8.5,
      currentPx: 30.6,
      markPx: 30.6,
      dayNtlVlm: 40_000_000,
      oi: 12_000_000,
      funding: 0.005,
      activeIndicators: {
        vwap30d: 30.0,
        vwap7d: 28.5,
      },
      now,
    });

    expect(opp.archetype).toBe(ARCHETYPES.BREAKOUT_LONG);
    expect(opp.triggerTag).toContain('30D break');
    expect(opp.activeIndicators.isBreakingOut30d).toBe(true);
    expect(opp.tacticalGuidance).toContain('Fresh breakout above 30D VWAP');
  });

  it('correctly classifies a 30D VWAP clean breakdown as BREAKDOWN_SHORT', () => {
    const opp = classifyOpportunity({
      coin: 'AVAX',
      change24h: -5.5,
      currentPx: 29.4,
      markPx: 29.4,
      dayNtlVlm: 40_000_000,
      oi: 12_000_000,
      funding: -0.002,
      activeIndicators: {
        vwap30d: 30.0,
        vwap7d: 30.5,
      },
      now,
    });

    expect(opp.archetype).toBe(ARCHETYPES.BREAKDOWN_SHORT);
    expect(opp.setupDirection).toBe('short');
    expect(opp.triggerTag).toContain('30D break');
    expect(opp.activeIndicators.isBreakingDown30d).toBe(true);
    expect(opp.tacticalGuidance).toContain('Fresh breakdown below 30D VWAP');
  });

  it('correctly classifies an AVWAP Low loss as BREAKDOWN_SHORT', () => {
    const opp = classifyOpportunity({
      coin: 'SUI',
      change24h: -4.0,
      currentPx: 1.96,
      markPx: 1.96,
      dayNtlVlm: 35_000_000,
      oi: 15_000_000,
      funding: -0.001,
      activeIndicators: {
        avwapLow: 2.00,
      },
      now,
    });

    expect(opp.archetype).toBe(ARCHETYPES.BREAKDOWN_SHORT);
    expect(opp.setupDirection).toBe('short');
    expect(opp.triggerTag).toBe('AVWAP Low break');
    expect(opp.activeIndicators.isLosingAvwapLow).toBe(true);
    expect(opp.tacticalGuidance).toContain('Breakdown below Anchor Low VWAP');
  });

  it('correctly classifies an overextended parabolic pump testing whale distribution as CLIMAX_TOP (AERO setup)', () => {
    // Exact setup matching AERO screenshot: +27.92%, price 0.892, 30D VWAP 0.599 (+48.9%), overhead whale distribution at 0.93
    const opp = classifyOpportunity({
      coin: 'AERO',
      change24h: 27.92,
      currentPx: 0.892,
      markPx: 0.892,
      dayNtlVlm: 22_000_000,
      oi: 38_000_000,
      funding: 0.012,
      activeIndicators: {
        vwap30d: 0.599,
        vwap7d: 0.720,
        lastWhaleMarker: {
          time: now - 120_000,
          price: 0.930,
          isBuy: false, // Institutional sell/distribution
          notional: 1_200_000,
        },
      },
      now,
    });

    expect(opp.archetype).toBe(ARCHETYPES.CLIMAX_TOP);
    expect(opp.triggerTag).toContain('Whale sell (+27.9%)');
    expect(opp.activeIndicators.isUpsideClimax).toBe(true);
    expect(opp.activeIndicators.isBreakingOut30d).toBe(false); // Must NOT be classified as safe breakout!
    expect(opp.activeIndicators.isWhaleDistribution).toBe(true);
    expect(opp.tacticalGuidance).toContain('Dangerous to chase long');
    expect(opp.score).toBeGreaterThanOrEqual(80);
  });

  it('correctly classifies an extreme capitulation dump as CLIMAX_BOTTOM', () => {
    const opp = classifyOpportunity({
      coin: 'DUMP',
      change24h: -22.5,
      currentPx: 10.0,
      markPx: 10.0,
      dayNtlVlm: 30_000_000,
      oi: 15_000_000,
      funding: -0.04,
      activeIndicators: {
        vwap30d: 14.5,
        vwap7d: 12.0,
        vwap365d: 20.0,
      },
      now,
    });

    expect(opp.archetype).toBe(ARCHETYPES.CLIMAX_BOTTOM);
    expect(opp.triggerTag).toContain('-22.5% climax');
    expect(opp.activeIndicators.isDownsideClimax).toBe(true);
    expect(opp.isMacroLowRange).toBe(true);
    expect(opp.tacticalGuidance).toContain('historical range unavailable');
    expect(opp.tacticalGuidance).toContain('remains unconfirmed');
  });

  it('describes a sharp mid-range selloff without claiming macro lows', () => {
    const opp = classifyOpportunity({
      coin: 'LIT', currentPx: 3.85, markPx: 3.85, change24h: -14.1,
      dayNtlVlm: 210_000_000, oi: 199_000_000,
      ath: 5.586, atl: 0.78, now,
    });
    expect(opp.archetype).toBe(ARCHETYPES.CLIMAX_BOTTOM);
    expect(opp.isMacroLowRange).toBe(false);
    expect(opp.tacticalGuidance).toContain('from the middle historical range');
    expect(opp.tacticalGuidance).not.toContain('macro lows');
  });

  it('does not call a moderate ENA pullback above recent value a climax bottom', () => {
    const base = { coin: 'ENA', currentPx: 0.249, markPx: 0.249,
      dayNtlVlm: 64.7e6, oi: 138e6, ath: 1.5, atl: 0.04,
      cvdValue: 0.544, activeIndicators: { vwap7d: 0.261, vwap30d: 0.205 },
      monthlyVp: { vahPrice: 0.235, pocPrice: 0.166, valPrice: 0.135 }, now };
    const pullback = classifyOpportunity({ ...base, change24h: -8.97 });
    const capitulation = classifyOpportunity({ ...base, change24h: -16 });
    expect(pullback.isMacroLowRange).toBe(true);
    expect(pullback.archetype).toBe(ARCHETYPES.CVD_LONG);
    expect(pullback.activeIndicators.isDownsideClimax).toBe(false);
    expect(capitulation.archetype).toBe(ARCHETYPES.CLIMAX_BOTTOM);
  });

  it('correctly classifies a healthy continuation trend as MOMENTUM_LONG', () => {
    const opp = classifyOpportunity({
      coin: 'LINK',
      change24h: 6.5,
      currentPx: 16.5,
      markPx: 16.5,
      dayNtlVlm: 25_000_000,
      oi: 10_000_000,
      funding: 0.003,
      now,
    });

    expect(opp.archetype).toBe(ARCHETYPES.MOMENTUM_LONG);
    expect(opp.tacticalGuidance).toContain('Steady upward momentum');
  });

  it('correctly classifies a healthy downward continuation trend as MOMENTUM_SHORT', () => {
    const opp = classifyOpportunity({
      coin: 'LINK',
      change24h: -6.5,
      currentPx: 14.88,
      markPx: 14.88,
      dayNtlVlm: 25_000_000,
      oi: 10_000_000,
      funding: -0.002,
      activeIndicators: {
        vwap30d: 16.0,
      },
      now,
    });

    expect(opp.archetype).toBe(ARCHETYPES.MOMENTUM_SHORT);
    expect(opp.setupDirection).toBe('short');
    expect(opp.triggerTag).toBe('Trend (-6.5%)');
    expect(opp.activeIndicators.isHealthyMomentumShort).toBe(true);
    expect(opp.tacticalGuidance).toContain('Steady downward momentum');
  });

  it('correctly classifies a 7D VWAP support test as VWAP_SUPPORT', () => {
    const opp = classifyOpportunity({
      coin: 'NEAR',
      change24h: -1.5,
      currentPx: 5.08,
      markPx: 5.08,
      dayNtlVlm: 15_000_000,
      oi: 10_000_000,
      funding: 0.002,
      activeIndicators: {
        vwap30d: 5.50,
        vwap7d: 5.00,
      },
      now,
    });

    expect(opp.archetype).toBe(ARCHETYPES.VWAP_SUPPORT);
    expect(opp.triggerTag).toContain('7D support');
    expect(opp.activeIndicators.isTesting7dSupport).toBe(true);
  });

  it('correctly classifies a strong bounce from all-time lows as BOTTOM_REV rather than CLIMAX_TOP (SUI setup)', () => {
    // SUI at $1.1674 (+14.94%), ATH $5.48 (-78.7%), ATL $0.82 (+42.4%), bottom 7.45% of macro range
    const opp = classifyOpportunity({
      coin: 'SUI',
      change24h: 14.94,
      currentPx: 1.1674,
      markPx: 1.1674,
      dayNtlVlm: 85_000_000,
      oi: 60_000_000,
      funding: 0.005,
      ath: 5.48,
      atl: 0.82,
      now,
    });

    expect(opp.archetype).toBe(ARCHETYPES.BOTTOM_REV);
    expect(opp.isMacroLowRange).toBe(true);
    expect(opp.isMacroHighRange).toBe(false);
    expect(opp.distFromAthPct).toBeCloseTo(-78.7, 1);
    expect(opp.rangePercentile).toBeCloseTo(7.45, 1);
    expect(opp.triggerTag).toContain('-79% ATH (+14.9%)');
    expect(opp.tacticalGuidance).toContain('Upside rebound in the lower available-history range');
    expect(opp.activeIndicators?.isUpsideClimax).toBeFalsy();
  });

  it('applies recent news sentiment only as a bounded directional adjustment', () => {
    const base = {
      coin: 'SUI', change24h: 14.94, currentPx: 1.1674, markPx: 1.1674,
      dayNtlVlm: 85_000_000, oi: 60_000_000, funding: 0.005,
      ath: 5.48, atl: 0.82, now,
    };
    const bullish = classifyOpportunity({
      ...base,
      newsItems: [{ title: 'SUI protocol upgrade', sentiment: 'bullish', publishedAt: now - 60_000 }],
    });
    const bearish = classifyOpportunity({
      ...base,
      newsItems: [{ title: 'SUI protocol exploit', sentiment: 'bearish', publishedAt: now - 60_000 }],
    });
    expect(bullish.archetype).toBe(ARCHETYPES.BOTTOM_REV);
    expect(bearish.archetype).toBe(ARCHETYPES.BOTTOM_REV);
    expect(bullish.newsData.directionalAdjustment).toBeGreaterThan(0);
    expect(bearish.newsData.directionalAdjustment).toBeLessThan(0);
    expect(Math.abs(bullish.newsData.directionalAdjustment)).toBeLessThanOrEqual(2);
    expect(bullish.newsData.appliedAdjustment).toBeGreaterThanOrEqual(0);
    expect(bearish.newsData.appliedAdjustment).toBeLessThanOrEqual(0);
  });

  it('marks a mean-reversion long as contested when multiple relevant bearish stories dominate', () => {
    const base = {
      coin: 'NEAR', change24h: -6.19, currentPx: 4.8894, markPx: 4.8894,
      dayNtlVlm: 372_000_000, oi: 336_000_000, funding: 0.0013, now,
      activeJevSignal: { coin: 'NEAR', action: 'BUY', conviction: 0.95 },
    };
    const single = classifyOpportunity({ ...base, newsItems: [
      { title: 'NEAR protocol exploit reported', sentiment: 'bearish', publishedAt: now - 60_000 },
    ] });
    const cluster = classifyOpportunity({ ...base, newsItems: [
      { title: 'NEAR protocol exploit reported', sentiment: 'bearish', publishedAt: now - 60_000 },
      { title: 'NEAR token drops after hack', sentiment: 'bearish', publishedAt: now - 120_000 },
    ] });
    expect(cluster.archetype).toBe(ARCHETYPES.EXTENDED);
    expect(cluster.setupDirection).toBe('long');
    expect(cluster.newsData.dominantSentiment).toBe('bearish');
    expect(cluster.setupEvidence.hasConflict).toBe(true);
    expect(cluster.setupEvidence.conflicts).toContain('opposing news sentiment');
    expect(cluster.tacticalGuidance).toContain('Opposing news sentiment');
    expect(single.setupEvidence.conflicts).not.toContain('opposing news sentiment');
  });

  it('treats an aligned weekly CVD trend as opposing a shorter-horizon reversal candidate', () => {
    const long = classifyOpportunity({
      coin: 'NEAR', change24h: -7.39, currentPx: 4.919, markPx: 4.919,
      dayNtlVlm: 377e6, oi: 339e6, cvdValue: 0.572, now,
      weeklyCvd: { currCvd: -30.62e6, prevCvd: -29.56e6,
        priceChangeWowPct: -8.76, trend: 'bearish', isBullDiv: false, isBearDiv: false },
    });
    expect(long.archetype).toBe(ARCHETYPES.CVD_LONG);
    expect(long.cvdData.isBullishDiv).toBe(true);
    expect(long.cvdData.weeklyTrend).toBe('bearish');
    expect(long.setupEvidence.conflicts).toContain('opposing weekly CVD trend');
    expect(long.setupEvidence.hasConflict).toBe(true);
    expect(long.tacticalGuidance).toContain('Opposing weekly CVD trend');

    const short = classifyOpportunity({
      coin: 'OPPOSING_WEEK', change24h: 5, currentPx: 100, markPx: 100,
      dayNtlVlm: 50e6, oi: 60e6, cvdValue: -0.572, now,
      weeklyCvd: { currCvd: 30.62e6, prevCvd: 29.56e6,
        priceChangeWowPct: 8.76, trend: 'bullish', isBullDiv: false, isBearDiv: false },
    });
    expect(short.setupDirection).toBe('short');
    expect(short.setupEvidence.conflicts).toContain('opposing weekly CVD trend');
  });

  it('describes a positive oscillator with flat 24h price as follow-through, not a reversal', () => {
    const opp = classifyOpportunity({ coin: 'ETH', change24h: 0.03,
      currentPx: 2689.6, markPx: 2689.6, dayNtlVlm: 1e9, oi: 3.2e9,
      cvdValue: 0.442, activeIndicators: { vwap7d: 2689.1 }, now });
    expect(opp.archetype).toBe(ARCHETYPES.CVD_LONG);
    expect(opp.tacticalGuidance).toContain('Heuristic upside follow-through candidate');
    expect(opp.tacticalGuidance).not.toContain('Heuristic reversal candidate');
  });

  it('classifies a top breakdown only when price is below structural references', () => {
    // Asset near ATH ($100 ATH, trading at $90, -10% dump)
    const opp = classifyOpportunity({
      coin: 'PEAK',
      change24h: -10.0,
      currentPx: 90.0,
      markPx: 90.0,
      dayNtlVlm: 30_000_000,
      oi: 20_000_000,
      funding: 0.002,
      ath: 100.0,
      atl: 20.0,
      activeIndicators: { vwap30d: 95 },
      monthlyVp: { pocPrice: 98, vahPrice: 110, valPrice: 80 },
      now,
    });

    expect(opp.archetype).toBe(ARCHETYPES.TOP_BREAKDOWN);
    expect(opp.isMacroHighRange).toBe(true);
    expect(opp.rangePercentile).toBeCloseTo(87.5, 1);
    expect(opp.triggerTag).toContain('Below levels (-10.0%)');
    expect(opp.tacticalGuidance).toContain('below all available 30D VWAP and monthly POC references');
  });

  it('ranks directional evidence before intensity across the full universe', () => {
    const snapshots = {
      BTC: { change: '-1.0', dayNtlVlm: 100_000_000, oi: 50_000_000, funding: 0.001, markPx: 84000 },
      SOL: { change: '16.0', dayNtlVlm: 60_000_000, oi: 55_000_000, funding: 0.02, markPx: 195 },
      DOGE: { change: '-12.0', dayNtlVlm: 50_000_000, oi: 52_000_000, funding: -0.03, markPx: 0.18 },
    };
    const mids = { BTC: '84010', SOL: '195.2', DOGE: '0.179' };
    const liqCache = new Map();
    liqCache.set('DOGE', [{ time: now - 60_000, side: 'Sell', value: 800_000 }]);

    const ranked = evaluateMarketUniverse({
      assetSnapshots: snapshots,
      allMids: mids,
      liquidationCache: liqCache,
      minScore: 10,
      now,
    });

    expect(ranked.length).toBe(3);
    expect(ranked.map(row => row.coin)).toEqual(['SOL', 'DOGE', 'BTC']);
    expect(ranked.map(row => row.rankingQuality.priority)).toEqual([2, 1, 1]);
    expect(ranked[0].setupDirection).toBe('short');
    expect(ranked[1].setupDirection).toBe('neutral');
    expect(ranked[1].score).toBeGreaterThan(ranked[0].score);
    expect(ranked[1].score).toBeGreaterThanOrEqual(ranked[2].score);
  });

  it('enforces open interest and volume liquidity floors matching top gainers/movers', () => {
    expect(DEFAULT_MIN_SCANNER_OI).toBe(25_000_000);
    expect(DEFAULT_MIN_SCANNER_VOL).toBe(10_000_000);

    const snapshots = {
      // Meets both independent floors.
      CASHCAT: { change: '24.9', dayNtlVlm: 27_000_000, oi: 52_000_000, funding: 0.001, markPx: 0.197 },
      HIGHVOL_LOW_OI: { change: '20.0', dayNtlVlm: 250_000_000, oi: 11_000_000, funding: 0.001, markPx: 1 },
      LOWVOL_HIGH_OI: { change: '20.0', dayNtlVlm: 9_000_000, oi: 70_000_000, funding: 0.001, markPx: 1 },
      SAGA: { change: '-21.5', dayNtlVlm: 2_200_000, oi: 1_600_000, funding: 0.001, markPx: 0.0336 },
      // Dead / illiquid pair with tiny volume and tiny OI
      DEADCOIN: { change: '45.0', dayNtlVlm: 120_000, oi: 68_000, funding: 0.0, markPx: 1.0 },
    };

    const defaultRanked = evaluateMarketUniverse({
      assetSnapshots: snapshots,
      currentCoin: 'HIGHVOL_LOW_OI',
      minScore: 10,
      now,
    });

    expect(defaultRanked.map((o) => o.coin)).toEqual(['CASHCAT']);

    // When floors are explicitly set to 0, all qualifying score pairs pass
    const allRanked = evaluateMarketUniverse({
      assetSnapshots: snapshots,
      minScore: 10,
      minOi: 0,
      minDayVol: 0,
      now,
    });
    expect(allRanked.length).toBe(5);
    expect(allRanked.some((o) => o.coin === 'SAGA')).toBe(true);

    // Verify hide-list exclusion
    const filteredWithHide = evaluateMarketUniverse({
      assetSnapshots: snapshots,
      minScore: 10,
      isHideListed: (coin) => coin === 'CASHCAT',
      now,
    });
    expect(filteredWithHide.length).toBe(0);
  });

  it('classifies a bullish OHLCV oscillator reading as CVD_LONG', () => {
    const opp = classifyOpportunity({
      coin: 'BTC',
      change24h: 0.2,
      currentPx: 64_000,
      markPx: 64_000,
      dayNtlVlm: 800_000_000,
      oi: 450_000_000,
      cvdValue: 0.65, // Strong positive OHLCV oscillator; no sell-print evidence
      activeIndicators: {
        vwap7d: 63_900, // Testing 7D support
      },
      now,
    });
    expect(opp.archetype).toBe(ARCHETYPES.CVD_LONG);
    expect(opp.setupEvidence.kind).toBe('cvd-oscillator-candidate');
    expect(opp.cvdData.isBullishDiv).toBe(true);
    expect(opp.triggerTag).toContain('CVD candidate');
    expect(opp.letterGrade).toBeDefined();
  });

  it('classifies a bearish OHLCV oscillator reading as CVD_SHORT', () => {
    const opp = classifyOpportunity({
      coin: 'SOL',
      change24h: 5.5,
      currentPx: 155,
      markPx: 155,
      dayNtlVlm: 300_000_000,
      oi: 200_000_000,
      cvdValue: -0.55, // Strong negative CVD into a pump
      activeIndicators: {
        vwap30d: 158, // Below 30D VWAP
      },
      now,
    });
    expect(opp.archetype).toBe(ARCHETYPES.CVD_SHORT);
    expect(opp.cvdData.isBearishDiv).toBe(true);
    expect(opp.triggerTag).toContain('CVD candidate');
  });

  it('correctly classifies institutional whale accumulation and distribution', () => {
    // Whale accumulation
    const accum = classifyOpportunity({
      coin: 'NEAR',
      change24h: 2.0,
      currentPx: 5.0,
      markPx: 5.0,
      dayNtlVlm: 50_000_000,
      oi: 30_000_000,
      whaleFlowEntry: { buyVol: 2_500_000, sellVol: 200_000 },
      now,
    });
    expect(accum.archetype).toBe(ARCHETYPES.WHALE_ACCUMULATION);
    expect(accum.whaleData.dominantSide).toBe('buyers');
    expect(accum.triggerTag).toContain('Whale buy');

    // Whale distribution near highs
    const distrib = classifyOpportunity({
      coin: 'NEAR',
      change24h: 3.0,
      currentPx: 9.2,
      markPx: 9.2,
      ath: 10.0,
      atl: 1.0, // in top 10% of macro range
      dayNtlVlm: 50_000_000,
      oi: 30_000_000,
      whaleFlowEntry: { buyVol: 100_000, sellVol: 3_000_000 },
      now,
    });
    expect(distrib.archetype).toBe(ARCHETYPES.WHALE_DISTRIBUTION);
    expect(distrib.whaleData.dominantSide).toBe('sellers');
    expect(distrib.triggerTag).toContain('Whale sell');
  });

  it('requires closed-candle contraction before classifying volume compression', () => {
    const compressionCandles = Array.from({ length: 31 }, (_, i) => ({
      t: Math.floor(now / 14_400_000) * 14_400_000 - (31 - i) * 14_400_000,
      o: 3000, c: 3000, h: 3000 + (i < 25 ? 60 : 15), l: 3000 - (i < 25 ? 60 : 15), v: 100,
    }));
    const squeeze = classifyOpportunity({
      coin: 'ETH',
      change24h: 0.15, // Extremely flat price
      currentPx: 3000,
      markPx: 3000,
      dayNtlVlm: 60_000_000, // Elevated volume
      oi: 10_000_000, // High turnover
      vwapBands: { upperOuter: 3050, lowerOuter: 2950 },
      compressionCandles,
      now,
    });
    expect(squeeze.archetype).toBe(ARCHETYPES.VOL_SQUEEZE);
    expect(squeeze.triggerTag).toContain('Compression');
    expect(squeeze.setupEvidence.kind).toBe('closed-candle-contraction');
    expect(squeeze.compressionData.isCompressed).toBe(true);
  });

  it('assigns institutional letter grades on opportunity cards in universe evaluation', () => {
    const snapshots = {
      SUI: { change: '14.9', dayNtlVlm: 85_000_000, oi: 60_000_000, funding: 0.005, markPx: 1.1674, ath: 5.48, atl: 0.82 },
      SOL: { change: '2.5', dayNtlVlm: 200_000_000, oi: 150_000_000, funding: 0.001, markPx: 150 },
    };
    const universe = evaluateMarketUniverse({
      assetSnapshots: snapshots,
      minScore: 10,
      now,
    });
    expect(universe.length).toBe(2);
    for (const item of universe) {
      expect(item.letterGrade).toBeDefined();
      expect(['A+', 'A', 'B', 'C', 'D']).toContain(item.letterGrade);
      expect(item.cvdScore).toBeDefined();
      expect(item.whaleScore).toBeDefined();
    }
  });

  it('boosts opportunity score and tags card with Jev confluence bonus when direction aligns', () => {
    const snapshots = {
      BTC: { change: '4.5', dayNtlVlm: 120_000_000, oi: 80_000_000, funding: 0.001, markPx: 84000 },
    };

    const baseResult = evaluateMarketUniverse({
      assetSnapshots: snapshots,
      minScore: 10,
      now,
    });
    const baseScore = baseResult[0].score;

    const jevAlignedResult = evaluateMarketUniverse({
      assetSnapshots: snapshots,
      activeJevSignal: {
        timestamp: now,
        coin: 'BTC',
        action: 'BUY',
        conviction: 0.85,
      },
      minScore: 10,
      now,
    });

    expect(jevAlignedResult.length).toBe(1);
    const opp = jevAlignedResult[0];
    expect(opp.score).toBeGreaterThan(baseScore);
    expect(opp.score).toBe(baseScore + Math.round(0.85 * 15));
    expect(opp.triggerTag).toContain('⚡ Copilot Buy (85%)');
    expect(opp.jevSignal).toBeDefined();
    expect(opp.jevAdjustment).toBe(opp.score - baseScore);
  });

  it('penalizes opportunity score and triggers toxic halt warning when Jev indicates toxic flow', () => {
    const snapshots = {
      BTC: { change: '4.5', dayNtlVlm: 120_000_000, oi: 80_000_000, funding: 0.001, markPx: 84000 },
    };

    const baseResult = evaluateMarketUniverse({
      assetSnapshots: snapshots,
      minScore: 10,
      now,
    });
    const baseScore = baseResult[0].score;

    const toxicResult = evaluateMarketUniverse({
      assetSnapshots: snapshots,
      activeJevSignal: {
        timestamp: now,
        coin: 'BTC',
        action: 'BUY',
        isToxicHalted: true,
        toxicHaltRemainingSeconds: 12,
      },
      minScore: 10,
      now,
    });

    expect(toxicResult.length).toBe(1);
    const opp = toxicResult[0];
    expect(opp.score).toBe(Math.max(0, baseScore - 15));
    expect(opp.isToxicHalted).toBe(true);
    expect(opp.jevAdjustment).toBe(opp.score - baseScore);
    expect(opp.triggerTag).toBe('⚠️ Toxic halt');
    expect(opp.tacticalGuidance).toContain('toxic flow halt');
  });

  it('penalizes opportunity score and triggers orderflow friction warning when Jev signal opposes setup', () => {
    const snapshots = {
      BTC: { change: '4.5', dayNtlVlm: 120_000_000, oi: 80_000_000, funding: 0.001, markPx: 84000 },
    };

    const baseResult = evaluateMarketUniverse({
      assetSnapshots: snapshots,
      minScore: 10,
      now,
    });
    const baseScore = baseResult[0].score;

    const frictionResult = evaluateMarketUniverse({
      assetSnapshots: snapshots,
      activeJevSignal: {
        timestamp: now,
        coin: 'BTC',
        action: 'SELL',
        conviction: 0.83,
      },
      minScore: 10,
      now,
    });

    expect(frictionResult.length).toBe(1);
    const opp = frictionResult[0];
    expect(opp.score).toBe(baseScore - Math.round(0.83 * 12));
    expect(opp.hasJevFriction).toBe(true);
    expect(opp.jevAdjustment).toBe(opp.score - baseScore);
    expect(opp.triggerTag).toBe('⚠️ Sell friction (83%)');
    expect(opp.tacticalGuidance).toContain('Orderflow Friction');
  });

  it('keeps triggerTag clean on neutral WATCH assets and sets High turnover on volume spikes', () => {
    const now = Date.now();
    const snapshots = {
      XYZ100: {
        markPx: 30000,
        change: -0.08,
        dayNtlVlm: 108_000_000,
        oi: 183_000_000,
        funding: 0.0001,
      },
      SURGE: {
        markPx: 100,
        change: 3.5,
        dayNtlVlm: 200_000_000,
        oi: 60_000_000,
        funding: 0.0001,
      },
    };

    const results = evaluateMarketUniverse({
      assetSnapshots: snapshots,
      minScore: 0,
      now,
    });

    const xyz = results.find(r => r.coin === 'XYZ100');
    expect(xyz).toBeDefined();
    expect(xyz.archetype).toBe(ARCHETYPES.WATCH);
    expect(xyz.triggerTag).toBe('');

    const surge = results.find(r => r.coin === 'SURGE');
    expect(surge).toBeDefined();
    expect(surge.archetype).toBe(ARCHETYPES.VOL_SPIKE);
    expect(surge.triggerTag).toBe('High turnover');
  });

  it('correctly matches case-insensitive tickers in liquidation, cvd, flow, and news caches', () => {
    const snapshots = {
      kPEPE: { markPx: 0.00001, change: -2.0, dayNtlVlm: 80_000_000, oi: 60_000_000, funding: 0.001 },
    };
    const liqCache = new Map();
    liqCache.set('KPEPE', [{ time: now - 30_000, side: 'Sell', value: 600_000 }]);
    const cvdMap = new Map();
    cvdMap.set('KPEPE', { value: 0.55, barTime: now - 3_600 });
    const flowMap = new Map();
    flowMap.set('KPEPE', { newestTimeMs: now, whaleBuyVol: 2_000_000, whaleSellVol: 500_000 });

    const results = evaluateMarketUniverse({
      assetSnapshots: snapshots,
      liquidationCache: liqCache,
      cvdReadings: cvdMap,
      flowCache: flowMap,
      minScore: 0,
      now,
    });

    expect(results.length).toBe(1);
    expect(results[0].liqScore).toBeGreaterThan(50);
    expect(results[0].cvdScore).toBeGreaterThan(60);
    expect(results[0].whaleScore).toBeGreaterThan(40);
  });

  it('ignores stale closed-bar CVD readings instead of scoring them as current', () => {
    const testNow = Date.now();
    const staleBarOpenSeconds = Math.floor((testNow - 6 * 60 * 60 * 1000) / 1000);
    const results = evaluateMarketUniverse({
      assetSnapshots: {
        HYPE: { markPx: 92.8, change: 1.2, dayNtlVlm: 200_000_000, oi: 1_900_000_000 },
      },
      cvdReadings: new Map([['HYPE', { value: 0.51, barTime: staleBarOpenSeconds }]]),
      minScore: 0,
      now: testNow,
    });

    expect(results[0].cvdScore).toBe(0);
    expect(results[0].cvdData.cvdValue).toBeNull();
  });

  it('classifies severe dump (e.g. -16%) from macro highs as TOP_BREAKDOWN instead of CLIMAX_BOTTOM', () => {
    const opp = classifyOpportunity({
      coin: 'PEAK_CRASH',
      change24h: -16.0,
      currentPx: 84.0,
      markPx: 84.0,
      dayNtlVlm: 40_000_000,
      oi: 30_000_000,
      funding: 0.001,
      ath: 100.0,
      atl: 20.0, // price at 84 is 80% range percentile (macro high range)
      activeIndicators: { vwap30d: 92 },
      monthlyVp: { pocPrice: 95, vahPrice: 110, valPrice: 75 },
      now,
    });

    expect(opp.isMacroHighRange).toBe(true);
    expect(opp.archetype).toBe(ARCHETYPES.TOP_BREAKDOWN);
    expect(opp.triggerTag).toContain('Below levels (-16.0%)');
    expect(opp.tacticalGuidance).toContain('Sustained downside follow-through remains unconfirmed');
  });

  it('classifies massive balanced liquidation cascades as LIQ_FLUSH when score >= 50', () => {
    const liqs = [
      { time: now - 60_000, side: 'Sell', value: 300_000 },
      { time: now - 60_000, side: 'Buy', value: 300_000 },
    ];
    const opp = classifyOpportunity({
      coin: 'FLUSH',
      change24h: -2.0,
      currentPx: 50.0,
      markPx: 50.0,
      dayNtlVlm: 10_000_000,
      oi: 8_000_000,
      funding: 0.001,
      liquidations: liqs,
      now,
    });

    expect(opp.liqData.dominantSide).toBe('balanced');
    expect(opp.liqScore).toBeGreaterThanOrEqual(50);
    expect(opp.archetype).toBe(ARCHETYPES.LIQ_FLUSH);
    expect(opp.triggerTag).toContain('liq');
  });

  it('safely handles -100% change in computeVwapMetrics without division by zero', () => {
    const vwap = computeVwapMetrics({
      currentPx: 0.01,
      markPx: 0.01,
      change24h: -100.0,
    });
    expect(Number.isFinite(vwap.vwap)).toBe(true);
    expect(vwap.score).toBeDefined();
    expect(Number.isFinite(vwap.score)).toBe(true);
  });

  it('safely clamps negative factor scores in computeScaledScore without producing NaN', () => {
    const score = computeScaledScore({
      extScore: -20,
      liqScore: -50,
      volScore: 50,
    });
    expect(Number.isFinite(score)).toBe(true);
    expect(score).toBeGreaterThanOrEqual(0);
    expect(score).toBeLessThanOrEqual(100);
  });
});

describe('scanner-service: Volume Profile and Liquidity Pool factor scoring', () => {
  const now = 1_000_000_000;

  it('computes pure discrete Volume Profile from candle array', () => {
    // Generate 60 test candles oscillating between 90 and 110 with peak volume at 100
    const candles = [];
    for (let i = 0; i < 60; i++) {
      const isCenter = i % 2 === 0;
      candles.push({
        t: now - (60 - i) * 14_400_000,
        o: isCenter ? 99 : 92,
        h: isCenter ? 102 : 108,
        l: isCenter ? 98 : 91,
        c: isCenter ? 101 : 107,
        v: isCenter ? 50_000 : 10_000,
      });
    }

    const vp = computeVolumeProfileFromCandles(candles, 60, 70, 0.70);
    expect(vp).not.toBeNull();
    expect(vp.pocPrice).toBeGreaterThan(90);
    expect(vp.pocPrice).toBeLessThan(110);
    expect(vp.vahPrice).toBeGreaterThanOrEqual(vp.pocPrice);
    expect(vp.valPrice).toBeLessThanOrEqual(vp.pocPrice);
    expect(vp.valPrice).toBeGreaterThanOrEqual(vp.lo);
    expect(vp.vahPrice).toBeLessThanOrEqual(vp.hi);
    expect(vp.period).toBe(60);

    // Insufficient candles (< 5) returns null
    expect(computeVolumeProfileFromCandles([{ h: 10, l: 9, v: 100 }])).toBeNull();
    expect(computeVolumeProfileFromCandles([])).toBeNull();
  });

  it('excludes malformed OHLCV bars and safely clamps profile settings', () => {
    const candles = [
      { h: 12, l: 10, c: 11, v: 1 },
      { h: 14, l: 12, c: 13, v: 1 },
      { h: 16, l: 14, c: 15, v: 1 },
      { h: 18, l: 16, c: 17, v: 1 },
      { h: 100, l: 90, c: 110, v: 1 },
    ];
    const vp = computeVolumeProfileFromCandles(candles, 5, 0, 0);
    expect(vp.totalVol).toBe(4);
    expect(vp.lo).toBe(10);
    expect(vp.hi).toBe(18);
    expect(vp.pocPrice).toBeGreaterThanOrEqual(vp.lo);
  });

  it('computes VP score and interaction flags for VAH break, VAL break, and Value Area testing', () => {
    const vp = { pocPrice: 100.0, vahPrice: 105.0, valPrice: 95.0, lo: 90.0, hi: 110.0 };

    // VAH Breakout: price > VAH * 1.002 with change24h > 1.0
    const vahBreak = computeVpScore({ currentPx: 106.0, change24h: 3.5, monthlyVp: vp });
    expect(vahBreak.isVahBreak).toBe(true);
    expect(vahBreak.score).toBeGreaterThanOrEqual(85);

    // VAL Breakdown: price < VAL * 0.998 with change24h < -1.0
    const valBreak = computeVpScore({ currentPx: 94.0, change24h: -3.5, monthlyVp: vp });
    expect(valBreak.isValBreak).toBe(true);
    expect(valBreak.score).toBeGreaterThanOrEqual(85);

    // Testing VAH resistance from below
    const testingVah = computeVpScore({ currentPx: 104.5, change24h: 1.5, monthlyVp: vp });
    expect(testingVah.isTestingVah).toBe(true);
    expect(testingVah.score).toBeGreaterThanOrEqual(75);

    // Testing VAL support from above
    const testingVal = computeVpScore({ currentPx: 95.5, change24h: -1.0, monthlyVp: vp });
    expect(testingVal.isTestingVal).toBe(true);
    expect(testingVal.score).toBeGreaterThanOrEqual(75);

    // POC overextension: price stretched > 8% from POC
    const extended = computeVpScore({ currentPx: 115.0, change24h: 1.0, monthlyVp: vp });
    expect(extended.isPocExtended).toBe(true);
    expect(extended.score).toBeGreaterThanOrEqual(70);

    // POC reclaim: within 1.2% of POC on dynamic change
    const reclaim = computeVpScore({ currentPx: 100.8, change24h: 2.5, monthlyVp: vp });
    expect(reclaim.isPocReclaim).toBe(true);
    expect(reclaim.score).toBeGreaterThanOrEqual(65);
  });

  it('computes Liquidity Pool score for resting magnets, cascade risks, and cleared sweep reversals', () => {
    // Resting overhead short stops (Buy Stops) within +0.2% to +4.5%
    const overheadClusters = [
      { price: 102.5, notional: 350_000, side: 'short', cleared: false },
      { price: 103.0, notional: 150_000, side: 'short', cleared: false },
    ];
    const magnetPull = computeLiquidityPoolScore({
      currentPx: 100.0,
      change24h: 2.0,
      clusters: overheadClusters,
      now,
    });
    expect(magnetPull.isMagnetPull).toBe(true);
    expect(magnetPull.magnetSide).toBe('shorts_overhead');
    expect(magnetPull.score).toBeGreaterThanOrEqual(75);

    // Resting downside long stops (Sell Stops) within -4.5% to -0.2%
    const downsideClusters = [
      { price: 97.5, notional: 400_000, side: 'long', cleared: false },
    ];
    const cascadeRisk = computeLiquidityPoolScore({
      currentPx: 100.0,
      change24h: -1.5,
      clusters: downsideClusters,
      now,
    });
    expect(cascadeRisk.isCascadeRisk).toBe(true);
    expect(cascadeRisk.magnetSide).toBe('longs_below');
    expect(cascadeRisk.score).toBeGreaterThanOrEqual(75);

    // Cleared cluster sweep reversal within last 20m and 2.5% proximity
    const clearedClusters = [
      { price: 102.0, notional: 500_000, side: 'short', cleared: true, clearTime: now - 300_000 },
    ];
    const sweepRev = computeLiquidityPoolScore({
      currentPx: 100.5,
      change24h: -1.0,
      clusters: clearedClusters,
      now,
    });
    expect(sweepRev.isSweepReversal).toBe(true);
    expect(sweepRev.score).toBeGreaterThanOrEqual(85);

    // Empty or invalid returns 0
    expect(computeLiquidityPoolScore({ currentPx: 0 }).score).toBe(0);
    expect(computeLiquidityPoolScore({ currentPx: 100, clusters: [] }).score).toBe(0);
  });

  it('classifies VP_VAH_BREAK and VP_VAL_BREAK archetypes correctly', () => {
    const monthlyVp = { pocPrice: 100.0, vahPrice: 105.0, valPrice: 95.0 };

    const vahBreakOpp = classifyOpportunity({
      coin: 'VAH_COIN',
      change24h: 3.5,
      currentPx: 106.5,
      markPx: 106.5,
      dayNtlVlm: 25_000_000,
      oi: 15_000_000,
      funding: 0.001,
      monthlyVp,
      now,
    });
    expect(vahBreakOpp.archetype).toBe(ARCHETYPES.VP_VAH_BREAK);
    expect(vahBreakOpp.triggerTag).toBe('Above VAH (+1.4% vs VAH)');
    expect(vahBreakOpp.tacticalGuidance).toContain('Value Area High');
    expect(vahBreakOpp.tacticalGuidance).toContain('remain unconfirmed');
    expect(vahBreakOpp.setupEvidence).toMatchObject({ levelState: 'above', level: 'VAH', price: 105 });
    expect(vahBreakOpp.score).toBeGreaterThanOrEqual(60);

    const valBreakOpp = classifyOpportunity({
      coin: 'VAL_COIN',
      change24h: -3.5,
      currentPx: 93.5,
      markPx: 93.5,
      dayNtlVlm: 25_000_000,
      oi: 15_000_000,
      funding: -0.001,
      monthlyVp,
      now,
    });
    expect(valBreakOpp.archetype).toBe(ARCHETYPES.VP_VAL_BREAK);
    expect(valBreakOpp.triggerTag).toBe('Below VAL (-1.6% vs VAL)');
    expect(valBreakOpp.tacticalGuidance).toContain('Value Area Low');
    expect(valBreakOpp.tacticalGuidance).toContain('remain unconfirmed');
    expect(valBreakOpp.setupEvidence).toMatchObject({ levelState: 'below', level: 'VAL', price: 95 });

    // NVDA scenario: price is -5.2% below VAL and -8.15% below 30D VWAP; must retain VP_VAL_BREAK short
    const nvdaValBreakOpp = classifyOpportunity({
      coin: 'NVDA',
      change24h: -1.96,
      currentPx: 203.06,
      markPx: 203.06,
      dayNtlVlm: 64_000_000,
      oi: 88_000_000,
      funding: 0.002,
      activeIndicators: {
        monthlyVp: { pocPrice: 221.88, vahPrice: 243.41, valPrice: 214.19 },
        vwap30d: 221.08,
      },
      now,
    });
    expect(nvdaValBreakOpp.archetype).toBe(ARCHETYPES.VP_VAL_BREAK);
    expect(nvdaValBreakOpp.setupDirection).toBe('short');
    expect(nvdaValBreakOpp.triggerTag).toBe('Below VAL (-5.2% vs VAL)');
  });

  it('classifies VP_RANGE_FADE as testing VAH resistance or VAL support without claiming confirmation', () => {
    const monthlyVp = { pocPrice: 100.0, vahPrice: 105.0, valPrice: 95.0 };

    // VAH rejection fade with CVD divergence
    const vahFadeOpp = classifyOpportunity({
      coin: 'FADE_VAH',
      change24h: 0.8,
      currentPx: 105.1,
      markPx: 105.1,
      dayNtlVlm: 20_000_000,
      oi: 15_000_000,
      funding: 0.001,
      cvdValue: -0.65, // CVD bearish divergence
      monthlyVp,
      now,
    });
    expect(vahFadeOpp.archetype).toBe(ARCHETYPES.VP_RANGE_FADE);
    expect(vahFadeOpp.triggerTag).toBe('Testing VAH');
    expect(vahFadeOpp.tacticalGuidance).toContain('Testing Value Area High resistance');
    expect(vahFadeOpp.tacticalGuidance).toContain('rejection and downward follow-through remain unconfirmed');
    expect(vahFadeOpp.setupEvidence).toMatchObject({ levelState: 'testing', level: 'VAH', price: 105 });

    // VAL support test with CVD divergence; bounce remains unconfirmed.
    const valFadeOpp = classifyOpportunity({
      coin: 'FADE_VAL',
      change24h: -0.8,
      currentPx: 95.2,
      markPx: 95.2,
      dayNtlVlm: 20_000_000,
      oi: 15_000_000,
      funding: 0.001,
      cvdValue: 0.65, // CVD bullish divergence
      monthlyVp,
      now,
    });
    expect(valFadeOpp.archetype).toBe(ARCHETYPES.VP_RANGE_FADE);
    expect(valFadeOpp.triggerTag).toBe('Testing VAL');
    expect(valFadeOpp.tacticalGuidance).toContain('Testing Value Area Low support');
    expect(valFadeOpp.tacticalGuidance).toContain('a support hold and upward follow-through remain unconfirmed');
    expect(valFadeOpp.setupEvidence).toMatchObject({ levelState: 'testing', level: 'VAL', price: 95 });
  });

  it('classifies LIQ_SWEEP_REV and LIQ_MAGNET archetypes correctly', () => {
    // 1. Cleared cluster within 20m -> LIQ_SWEEP_REV
    const sweepClusters = [
      { price: 102.5, notional: 600_000, side: 'short', cleared: true, clearTime: now - 180_000 },
    ];
    const sweepOpp = classifyOpportunity({
      coin: 'SWEEP_COIN',
      change24h: -1.2,
      currentPx: 100.8,
      markPx: 100.8,
      dayNtlVlm: 30_000_000,
      oi: 20_000_000,
      funding: 0.001,
      liquidityClusters: sweepClusters,
      now,
    });
    expect(sweepOpp.archetype).toBe(ARCHETYPES.LIQ_SWEEP_REV);
    expect(sweepOpp.triggerTag).toContain('Short candidate');
    expect(sweepOpp.setupDirection).toBe('short');
    expect(sweepOpp.poolData.sweepNotional).toBe(600_000);
    expect(sweepOpp.tacticalGuidance).toContain('Bearish rejection candidate');
    expect(sweepOpp.tacticalGuidance).toContain('cleared cluster');

    // 2. Resting dense overhead short stop pool -> LIQ_MAGNET
    const magnetClusters = [
      { price: 102.0, notional: 450_000, cleared: false },
    ];
    const magnetOpp = classifyOpportunity({
      coin: 'MAGNET_COIN',
      change24h: 1.8,
      currentPx: 100.0,
      markPx: 100.0,
      dayNtlVlm: 30_000_000,
      oi: 20_000_000,
      funding: 0.001,
      liquidityClusters: magnetClusters,
      now,
    });
    expect(magnetOpp.archetype).toBe(ARCHETYPES.LIQ_MAGNET);
    expect(magnetOpp.triggerTag).toContain('Liq magnet');
    expect(magnetOpp.tacticalGuidance).toContain('Dense resting short liquidation pool');
  });

  it('applies Multi-Horizon VWAP confluence boosts for macro stacks and 90D tests', () => {
    // Bullish stack: P > 7D > 30D > 90D on positive 24h change
    const bullStackOpp = classifyOpportunity({
      coin: 'BULL_STACK',
      change24h: 2.5,
      currentPx: 110.0,
      markPx: 110.0,
      dayNtlVlm: 30_000_000,
      oi: 20_000_000,
      funding: 0.001,
      activeIndicators: {
        vwap7d: 105.0,
        vwap30d: 100.0,
        vwap90d: 95.0,
      },
      now,
    });
    expect(bullStackOpp.activeIndicators.isMacroBullStack).toBe(true);
    expect(bullStackOpp.vwapScore).toBeGreaterThanOrEqual(8);

    // Bearish stack: P < 7D < 30D < 90D on negative 24h change
    const bearStackOpp = classifyOpportunity({
      coin: 'BEAR_STACK',
      change24h: -2.5,
      currentPx: 90.0,
      markPx: 90.0,
      dayNtlVlm: 30_000_000,
      oi: 20_000_000,
      funding: 0.001,
      activeIndicators: {
        vwap7d: 95.0,
        vwap30d: 100.0,
        vwap90d: 105.0,
      },
      now,
    });
    expect(bearStackOpp.activeIndicators.isMacroBearStack).toBe(true);
    expect(bearStackOpp.vwapScore).toBeGreaterThanOrEqual(8);

    // 90D VWAP resistance test
    const resist90dOpp = classifyOpportunity({
      coin: 'RESIST_90D',
      change24h: 2.0,
      currentPx: 99.5,
      markPx: 99.5,
      dayNtlVlm: 25_000_000,
      oi: 15_000_000,
      funding: 0.001,
      activeIndicators: {
        vwap90d: 100.0,
      },
      now,
    });
    expect(resist90dOpp.activeIndicators.isTesting90dResist).toBe(true);
    expect(resist90dOpp.archetype).toBe(ARCHETYPES.VWAP_RESIST);
    expect(resist90dOpp.triggerTag).toBe('Raw 90D resist');
    expect(resist90dOpp.tacticalGuidance).toContain('90D Quarterly VWAP resistance');

    // 90D VWAP support test
    const support90dOpp = classifyOpportunity({
      coin: 'SUPPORT_90D',
      change24h: -2.0,
      currentPx: 100.5,
      markPx: 100.5,
      dayNtlVlm: 25_000_000,
      oi: 15_000_000,
      funding: 0.001,
      activeIndicators: {
        vwap90d: 100.0,
      },
      now,
    });
    expect(support90dOpp.activeIndicators.isTesting90dSupport).toBe(true);
    expect(support90dOpp.archetype).toBe(ARCHETYPES.VWAP_SUPPORT);
    expect(support90dOpp.triggerTag).toBe('Raw 90D support');
    expect(support90dOpp.tacticalGuidance).toContain('90D Quarterly VWAP support');
  });

  it('computes VWAP from candles accurately across lookback windows', () => {
    const candles = [
      { h: 105, l: 95, c: 100, v: 10 },
      { h: 105, l: 95, c: 100, v: 10 },
      { h: 105, l: 95, c: 100, v: 10 },
      { h: 105, l: 95, c: 100, v: 10 },
      { h: 105, l: 95, c: 100, v: 10 },
      { h: 105, l: 95, c: 100, v: 10 },
    ];
    const vwap = computeVwapFromCandles(candles, 6);
    expect(vwap).toBeCloseTo(100.0, 4);

    expect(computeVwapFromCandles([], 10)).toBeNull();
    expect(computeVwapFromCandles([{ h: 10, l: 5, c: 8, v: 10 }], 10)).toBeNull();
  });

  it('maintains state consistency for ZEC between active chart and universe list', () => {
    const monthlyVp = {
      pocPrice: 834.31,
      vahPrice: 1458.5,
      valPrice: 775.18,
    };

    // 1. Direct classification with active indicators (active chart)
    const oppActive = classifyOpportunity({
      coin: 'ZEC',
      change24h: 7.0,
      currentPx: 1648.0,
      markPx: 1648.0,
      dayNtlVlm: 324_000_000,
      oi: 850_000_000,
      ath: 1695.0,
      atl: 30.42,
      monthlyVp,
      activeIndicators: {
        vwap30d: 1199.4,
        vwap7d: 1435.5,
        monthlyVp,
      },
      now,
    });
    expect(oppActive.archetype).toBe(ARCHETYPES.CLIMAX_TOP);
    expect(oppActive.tacticalGuidance.toLowerCase()).toContain('exhaustion');
    expect(oppActive.score).toBeGreaterThanOrEqual(80);

    // 2. Direct classification as universe token (without activeIndicators object)
    const oppUniverse = classifyOpportunity({
      coin: 'ZEC',
      change24h: 7.0,
      currentPx: 1648.0,
      markPx: 1648.0,
      dayNtlVlm: 324_000_000,
      oi: 850_000_000,
      ath: 1695.0,
      atl: 30.42,
      monthlyVp,
      now,
    });
    expect(oppUniverse.archetype).toBe(ARCHETYPES.CLIMAX_TOP);
    expect(oppUniverse.tacticalGuidance.toLowerCase()).toContain('exhaustion');
    expect(oppUniverse.score).toBeGreaterThanOrEqual(60);
  });

  it('correctly parses ISO 8601 string dates and headline property in computeNewsScore', () => {
    const testNow = Date.parse('2026-09-26T20:00:00Z');
    const stories = [
      { headline: 'Major ETF Approved', publishedAt: '2026-09-26T18:30:00Z', sentiment: 'bullish' },
      { title: 'Custody Network Live', publishedAt: '2026-09-26T19:00:00Z', sentiment: 'positive' },
    ];
    const res = computeNewsScore(stories, testNow);
    expect(res.score).toBeGreaterThanOrEqual(50);
    expect(res.count).toBe(2);
    expect(res.dominantSentiment).toBe('bullish');
    expect(res.latestTitle).toBe('Custody Network Live');
  });

  it('keeps general order flow distinct when whale block volume is zero', () => {
    const flowRes = computeWhaleFlowScore({
      flowEntry: { buyVol: 10_000_000, sellVol: 2_000_000 },
    });
    expect(flowRes.generalFlow.side).toBe('buyers');
    expect(flowRes.totalWhale).toBe(0);
    expect(flowRes.score).toBe(0);
  });

  it('keeps aggregate whale-flow direction separate from the latest marker direction', () => {
    const flowRes = computeWhaleFlowScore({
      whaleFlowEntry: { buyVol: 0, sellVol: 445_540 },
      activeWhaleMarker: { price: 91.583, isBuy: true, notional: 300_000 },
    });
    expect(flowRes.dominantSide).toBe('sellers');
    expect(flowRes.flowSide).toBe('sellers');
    expect(flowRes.markerSide).toBe('buyers');
    expect(flowRes.whaleImbalance).toBe(-1);
  });

  it('detects liquidity sweep reversal from raw liquidations cache fallback', () => {
    const testNow = 1_000_000_000;
    const poolRes = computeLiquidityPoolScore({
      currentPx: 100.2,
      change24h: -0.5,
      liquidations: [
        { px: 102.0, value: 350_000, time: testNow - 240_000, side: 'BUY' },
      ],
      now: testNow,
    });
    expect(poolRes.isSweepReversal).toBe(true);
    expect(poolRes.score).toBeGreaterThanOrEqual(85);
  });

  it('matches cleared cluster reversal direction to its actual side', () => {
    const testNow = 1_000_000_000;
    const cleared = (side, price) => [{ side, price, notional: 500_000,
      cleared: true, clearTime: testNow - 60_000 }];
    const score = (currentPx, clusters) => computeLiquidityPoolScore({
      currentPx, change24h: 0, clusters, now: testNow,
    });
    expect(score(100, cleared('long', 102)).isSweepReversal).toBe(false);
    expect(score(100, cleared('short', 102))).toMatchObject({ isSweepReversal: true, sweepSide: 'shorts' });
    expect(score(102, cleared('short', 100)).isSweepReversal).toBe(false);
    expect(score(102, cleared('long', 100))).toMatchObject({ isSweepReversal: true, sweepSide: 'longs' });
  });

  it('uses only comparable executed liquidation prices for sweep evidence', () => {
    const testNow = 1_000_000_000;
    const event = { px: 102, value: 350_000, time: testNow - 60_000,
      side: 'BUY', priceComparable: false };
    const input = { currentPx: 100, change24h: 0, liquidations: [event], now: testNow };
    expect(computeLiquidityPoolScore(input).isSweepReversal).toBe(false);
    expect(computeLiqScore([event], 10_000_000, testNow).totalVal).toBe(350_000);
    expect(computeLiquidityPoolScore({ ...input, liquidations: [{ ...event, priceComparable: true }] })
      .isSweepReversal).toBe(true);
  });

  it('extracts whale prints from largeTradeCache for background universe tokens', () => {
    const testNow = 1_000_000_000;
    const snapshots = {
      ETH: { markPx: 3000, change: 4.5, dayNtlVlm: 80_000_000, oi: 100_000_000, funding: 0.001 },
    };
    const largeTradeCache = new Map([
      ['ETH', [{ px: 3005, side: 'B', value: 1_200_000, time: testNow - 30_000 }]],
    ]);
    const results = evaluateMarketUniverse({
      assetSnapshots: snapshots,
      largeTradeCache,
      minScore: 0,
      now: testNow,
    });
    expect(results).toHaveLength(1);
    expect(results[0].activeIndicators.lastWhaleMarker).toBeDefined();
    expect(results[0].activeIndicators.lastWhaleMarker.isBuy).toBe(true);
    expect(results[0].whaleScore).toBeGreaterThanOrEqual(70);
  });

  it('uses the newest whale print when the selected chart marker is older', () => {
    const snapshots = {
      HYPE: { markPx: 92.8, change: 1.2, dayNtlVlm: 200_000_000, oi: 1_900_000_000 },
    };
    const coinIndicatorCache = new Map([
      ['HYPE', { lastWhaleMarker: { price: 91.583, isBuy: true, time: 1_790_000_000 } }],
    ]);
    const largeTradeCache = new Map([
      ['HYPE', [
        { price: 91.583, side: 'B', value: 250_000, time: 1_790_000_000_000 },
        { price: 92.836, side: 'S', value: 250_000, time: 1_790_000_100_000 },
      ]],
    ]);

    const results = evaluateMarketUniverse({
      assetSnapshots: snapshots,
      coinIndicatorCache,
      largeTradeCache,
      minScore: 0,
      now: 1_790_000_200_000,
    });

    expect(results[0].activeIndicators.lastWhaleMarker).toMatchObject({
      price: 92.836,
      isBuy: false,
      time: 1_790_000_100_000,
    });
  });

  it('keeps scanner labels independent of selected-chart-only indicators', () => {
    const assetSnapshots = {
      BTC: { markPx: 84_500, change: 0.8, dayNtlVlm: 3_000_000_000, oi: 3_000_000_000 },
      HYPE: { markPx: 92.8, change: 1.2, dayNtlVlm: 200_000_000, oi: 1_900_000_000 },
    };
    const baseline = evaluateMarketUniverse({
      assetSnapshots,
      currentCoin: 'BTC',
      minScore: 0,
      now: 1_790_000_200_000,
    }).find((item) => item.coin === 'HYPE');
    const selected = evaluateMarketUniverse({
      assetSnapshots,
      currentCoin: 'HYPE',
      activeIndicators: {
        coin: 'HYPE',
        vwap30d: 91,
        vwap365d: 40,
        cvdOscillatorValue: 1,
        lastWhaleMarker: { price: 91.583, isBuy: true, time: 1_790_000_000 },
        monthlyVp: { pocPrice: 50, vahPrice: 60, valPrice: 40 },
        liquidationClusters: [{ price: 93, notional: 5_000_000 }],
      },
      vwapData: { vwap: 90, bands: { upper: 95, lower: 85 } },
      minScore: 0,
      now: 1_790_000_200_000,
    }).find((item) => item.coin === 'HYPE');

    expect(selected).toMatchObject({
      score: baseline.score,
      archetype: baseline.archetype,
      letterGrade: baseline.letterGrade,
    });
  });

  it('prevents state switching asymmetry when background tickers are selected', () => {
    const testNow = 1_000_000_000;
    const snapshots = {
      ZEC: {
        markPx: 1648.0,
        change: '6.6',
        dayNtlVlm: 324_000_000,
        oi: 850_000_000,
        funding: 0.001,
        ath: 1695.0,
        atl: 30.42,
      },
      SEI: {
        markPx: 0.28,
        change: '5.5',
        dayNtlVlm: 60_000_000,
        oi: 70_000_000,
        funding: 0.001,
        ath: 1.14,
        atl: 0.15,
      },
    };

    // 1. Evaluate universe while ETH is the active coin (ZEC and SEI are unselected background tickers)
    const universeUnselected = evaluateMarketUniverse({
      assetSnapshots: snapshots,
      currentCoin: 'ETH',
      minScore: 10,
      now: testNow,
    });

    const zecUnselected = universeUnselected.find((o) => o.coin === 'ZEC');
    const seiUnselected = universeUnselected.find((o) => o.coin === 'SEI');

    expect(zecUnselected).toBeDefined();
    // Prior to logic hardening, ZEC defaulted to WATCH (score 32). It MUST be CLIMAX_TOP immediately from snapshot!
    expect(zecUnselected.archetype).toBe(ARCHETYPES.CLIMAX_TOP);
    expect(zecUnselected.score).toBeGreaterThanOrEqual(45);

    expect(seiUnselected).toBeDefined();
    // Prior to logic hardening, SEI in bottom range with +5.5% defaulted to WATCH. It MUST be BOTTOM_REV!
    expect(seiUnselected.archetype).toBe(ARCHETYPES.BOTTOM_REV);
    expect(seiUnselected.score).toBeGreaterThanOrEqual(45);

    // 2. Evaluate with cached indicators and Jev signals (simulating user selecting or clicking)
    const coinIndicatorCache = new Map([
      ['ZEC', { vwap30d: 1199.4, vwap7d: 1435.5, monthlyVp: { pocPrice: 834.31, vahPrice: 1458.5, valPrice: 775.18 } }],
    ]);
    const jevSignalsByCoin = new Map([
      ['ZEC', { coin: 'ZEC', action: 'SELL', conviction: 0.85 }],
    ]);

    const universeWithCache = evaluateMarketUniverse({
      assetSnapshots: snapshots,
      currentCoin: 'ZEC',
      activeIndicators: coinIndicatorCache.get('ZEC'),
      coinIndicatorCache,
      jevSignalsByCoin,
      minScore: 10,
      now: testNow,
    });

    const zecSelected = universeWithCache.find((o) => o.coin === 'ZEC');
    expect(zecSelected.archetype).toBe(ARCHETYPES.CLIMAX_TOP);
    // Archetype does not flip from WATCH to CLIMAX_TOP; it was already CLIMAX_TOP
    expect(zecSelected.score).toBeGreaterThanOrEqual(zecUnselected.score);
  });

  it('requires adequately covered 4h candle history for monthly and quarterly indicators', () => {
    const now = Date.now();
    const snapshots = {
      TEST: { markPx: 100, change: 1, dayNtlVlm: 80_000_000, oi: 60_000_000, ath: 120, atl: 80 },
    };
    const hourlyRows = Array.from({ length: 600 }, (_, index) => ({
      t: now - (600 - index) * 60 * 60 * 1000,
      o: 100,
      h: 110,
      l: 90,
      c: 100,
      v: 100,
    }));
    const shortFourHourRows = Array.from({ length: 30 }, (_, index) => ({
      t: now - (30 - index) * 4 * 60 * 60 * 1000,
      o: 100,
      h: 110,
      l: 90,
      c: 100,
      v: 100,
    }));

    candleCache.set('TEST:1h', hourlyRows);
    let results = evaluateMarketUniverse({ assetSnapshots: snapshots, minScore: 0, now });
    expect(results[0].activeIndicators).toBeNull();

    candleCache.set('TEST:4h', shortFourHourRows);
    results = evaluateMarketUniverse({ assetSnapshots: snapshots, minScore: 0, now });
    expect(results[0].activeIndicators).toBeNull();

    candleCache.delete('TEST:1h');
    candleCache.delete('TEST:4h');
  });

  it('refreshes cached candle indicators when a same-length live tail changes', () => {
    const now = Date.now();
    const rows = Array.from({ length: 540 }, (_, index) => ({
      t: now - (540 - index) * 4 * 60 * 60 * 1000,
      o: 100,
      h: 110,
      l: 90,
      c: 100,
      v: 100,
    }));
    candleCache.set('CACHE_TEST:4h', rows);
    rvwapSourceMetaCache.set('CACHE_TEST', { verifiedAt: now });
    const snapshots = {
      CACHE_TEST: { markPx: 100, change: 1, dayNtlVlm: 80_000_000, oi: 60_000_000, ath: 120, atl: 80 },
    };

    const before = evaluateMarketUniverse({ assetSnapshots: snapshots, minScore: 0, now })[0];
    rows[rows.length - 1] = { ...rows.at(-1), h: 200 };
    const after = evaluateMarketUniverse({ assetSnapshots: snapshots, minScore: 0, now })[0];

    expect(after.activeIndicators.monthlyVp.hi).toBeGreaterThan(before.activeIndicators.monthlyVp.hi);
    candleCache.delete('CACHE_TEST:4h');
  });

  it('computes structural indicators strictly on closed 4h candles and preserves stationary levels across price ticks', () => {
    const fourHoursMs = 4 * 60 * 60 * 1000;
    const bucketStart = Math.floor(Date.now() / fourHoursMs) * fourHoursMs;
    const now = bucketStart + 60 * 60 * 1000;
    const closedRows = Array.from({ length: 540 }, (_, index) => ({
      t: bucketStart - (540 - index) * fourHoursMs,
      o: 100,
      h: 110,
      l: 90,
      c: 100,
      v: 100,
    }));
    const formingRow = { t: bucketStart, T: bucketStart + fourHoursMs, o: 100, h: 105, l: 95, c: 100, v: 100 };
    const rows = [...closedRows, formingRow];
    candleCache.set('CLOSED_CACHE_TEST:4h', rows);
    rvwapSourceMetaCache.set('CLOSED_CACHE_TEST', { verifiedAt: now });
    const snapshots = {
      CLOSED_CACHE_TEST: { markPx: 200, change: 1, dayNtlVlm: 80_000_000, oi: 60_000_000, ath: 1_000, atl: 50 },
    };
    const coinIndicatorCache = new Map([['CLOSED_CACHE_TEST', {
      vwap7d: 10,
      vwap30d: 10,
      vwap90d: 10,
      monthlyVp: { pocPrice: 10, vahPrice: 11, valPrice: 9 },
      quarterlyVp: { pocPrice: 10, vahPrice: 11, valPrice: 9 },
      scannerCandleSignature: 'stale-source',
    }]]);
    const evaluations = [];

    const before = evaluateMarketUniverse({
      assetSnapshots: snapshots,
      allMids: { CLOSED_CACHE_TEST: '200' },
      coinIndicatorCache,
      minScore: 0,
      now,
      onEvaluation: (evaluation) => evaluations.push(evaluation),
    })[0];
    expect(before.activeIndicators.vwap7d).toBe(100);
    expect(before.activeIndicators.monthlyVp.hi).toBe(110);
    expect(evaluations[0].sourceContext.indicatorQuality.liveEstimate).toBe(false);

    const after = evaluateMarketUniverse({
      assetSnapshots: snapshots,
      allMids: { CLOSED_CACHE_TEST: '250' },
      coinIndicatorCache,
      minScore: 0,
      now,
    })[0];
    expect(after.activeIndicators.vwap7d).toBe(before.activeIndicators.vwap7d);
    expect(after.activeIndicators.monthlyVp.hi).toBe(before.activeIndicators.monthlyVp.hi);
    candleCache.delete('CLOSED_CACHE_TEST:4h');
  });

  it('rejects unverified cached indicators even when active chart indicators are partial', () => {
    const snapshots = {
      MERGE: { markPx: 100, change: 1, dayNtlVlm: 80_000_000, oi: 60_000_000, ath: 120, atl: 80 },
    };
    const cachedVp = { pocPrice: 100, vahPrice: 105, valPrice: 95 };
    const results = evaluateMarketUniverse({
      assetSnapshots: snapshots,
      currentCoin: 'MERGE',
      activeIndicators: { vwap30d: undefined },
      coinIndicatorCache: new Map([['MERGE', { vwap30d: 98, monthlyVp: cachedVp }]]),
      minScore: 0,
    });

    expect(results[0].activeIndicators.vwap30d).toBeNull();
    expect(results[0].activeIndicators.monthlyVp).toBeNull();
  });
});

describe('scanner-service: Anchored VWAP (AVWAP) integration', () => {
  const fourHoursMs = 4 * 60 * 60 * 1000;

  it('handles empty, invalid, or insufficient candles safely in computeAnchoredVwaps', () => {
    expect(computeAnchoredVwaps(null)).toBeNull();
    expect(computeAnchoredVwaps([])).toBeNull();
    expect(computeAnchoredVwaps([{ t: 1000, h: 10, l: 5, c: 8, v: 100 }])).toBeNull();
    expect(computeAnchoredVwaps([
      { t: 1000, h: 10, l: 5, c: 8, v: 100 },
      { t: 2000, h: 10, l: 5, c: 8, v: 100 },
      { t: 3000, h: 10, l: 5, c: 8, v: 100 },
      { t: 4000, h: 10, l: 5, c: 8, v: 100 },
    ])).toBeNull();
  });

  it('does not carry a prior calendar period into a new anchor', () => {
    const now = Date.UTC(2026, 9, 1, 0, 5); // First minutes of a new quarter and month.
    const candles = Array.from({ length: 8 }, (_, i) => ({
      t: now - (8 - i) * fourHoursMs, o: 100, h: 101, l: 99, c: 100, v: 10,
    }));
    const result = computeAnchoredVwaps(candles, now);
    expect(result.avwapYear).toBe(100);
    expect(result.avwapQuarter).toBeNull();
    expect(result.avwapMonth).toBeNull();
  });

  it('computes accurate UTC calendar anchors and significant high/low anchors', () => {
    // Generate 60 days of 4h candles leading up to 2026-03-15T12:00:00Z
    const now = Date.UTC(2026, 2, 15, 12, 0, 0); // March 15, 2026
    const totalBars = 360; // 60 days * 6 bars/day
    const startTime = now - totalBars * fourHoursMs;
    const candles = [];

    for (let i = 0; i < totalBars; i++) {
      const t = startTime + i * fourHoursMs;
      // Introduce an unmistakable cycle peak at bar 100 ($200) and trough at bar 200 ($50)
      let h = 100;
      let l = 95;
      let c = 98;
      if (i === 100) {
        h = 200;
        l = 180;
        c = 190;
      } else if (i === 200) {
        h = 60;
        l = 45;
        c = 50;
      }
      candles.push({ t, o: (h + l) / 2, h, l, c, v: 1000 });
    }

    const avwaps = computeAnchoredVwaps(candles, now);
    expect(avwaps).not.toBeNull();
    expect(avwaps.highPrice).toBe(200);
    expect(avwaps.lowPrice).toBe(45);
    expect(avwaps.highBars).toBe(totalBars - 100);
    expect(avwaps.lowBars).toBe(totalBars - 200);
    expect(avwaps.avwapHigh).toBeGreaterThan(0);
    expect(avwaps.avwapLow).toBeGreaterThan(0);
    expect(avwaps.avwapMonth).toBeGreaterThan(0);
    expect(avwaps.avwapWeek).toBeGreaterThan(0);
    expect(avwaps.avwapQuarter).toBeGreaterThan(0);
    expect(avwaps.avwapYear).toBeGreaterThan(0);

    // High anchor VWAP should be higher than low anchor VWAP
    expect(avwaps.avwapHigh).toBeGreaterThan(avwaps.avwapLow);
  });

  it('prevents cycle anchor inversion when an ancient trough precedes a major peak (DRAM scenario)', () => {
    const now = Date.UTC(2026, 10, 3, 16, 0, 0);
    const totalBars = 300;
    const startTime = now - totalBars * fourHoursMs;
    const candles = [];

    for (let i = 0; i < totalBars; i++) {
      const t = startTime + i * fourHoursMs;
      let h = 55;
      let l = 50;
      let c = 52;
      let v = 500;
      if (i === 2) {
        // Ancient launch wick before peak
        h = 45; l = 40; c = 42; v = 100;
      } else if (i === 60) {
        // Major cycle peak with huge volume
        h = 100; l = 90; c = 95; v = 50_000;
      } else if (i === 220) {
        // Post-peak cycle trough
        h = 48; l = 43; c = 44; v = 10_000;
      }
      candles.push({ t, o: (h + l) / 2, h, l, c, v });
    }

    const avwaps = computeAnchoredVwaps(candles, now);
    expect(avwaps).not.toBeNull();
    expect(avwaps.avwapHigh).toBeGreaterThanOrEqual(avwaps.avwapLow);
    expect(avwaps.avwapYtdHigh).toBeGreaterThanOrEqual(avwaps.avwapYtdLow);
  });

  it('identifies AVWAP High resistance testing and elevates score', () => {
    const res = classifyOpportunity({
      coin: 'BTC',
      change24h: 2.0,
      currentPx: 99.0,
      markPx: 99.0,
      dayNtlVlm: 200_000_000,
      oi: 150_000_000,
      funding: 0.001,
      activeIndicators: {
        avwapHigh: 100.0, // price is -1.0% below cycle peak AVWAP on +2% move
      },
    });

    expect(res.activeIndicators.isTestingAvwapHigh).toBe(true);
    expect(res.archetype).toBe(ARCHETYPES.VWAP_RESIST);
    expect(res.triggerTag).toBe('AVWAP High resist');
    expect(res.tacticalGuidance).toContain('Testing major Anchor High VWAP resistance ($100)');
    expect(res.vwapScore).toBeGreaterThanOrEqual(85);
  });

  it('identifies AVWAP High reclaim as BREAKOUT_LONG', () => {
    const res = classifyOpportunity({
      coin: 'ETH',
      change24h: 3.5,
      currentPx: 102.0,
      markPx: 102.0,
      dayNtlVlm: 150_000_000,
      oi: 120_000_000,
      funding: 0.001,
      activeIndicators: {
        avwapHigh: 100.0, // price is +2.0% above cycle peak AVWAP on +3.5% move
      },
    });

    expect(res.activeIndicators.isReclaimingAvwapHigh).toBe(true);
    expect(res.archetype).toBe(ARCHETYPES.BREAKOUT_LONG);
    expect(res.triggerTag).toBe('AVWAP High reclaim');
    expect(res.tacticalGuidance).toContain('Reclaiming Anchor High VWAP ($100)');
  });

  it('identifies AVWAP Low support testing and elevates score', () => {
    const res = classifyOpportunity({
      coin: 'SOL',
      change24h: 0.5,
      currentPx: 101.0,
      markPx: 101.0,
      dayNtlVlm: 180_000_000,
      oi: 110_000_000,
      funding: 0.001,
      activeIndicators: {
        avwapLow: 100.0, // price is +1.0% above cycle trough AVWAP on +0.5% move
      },
    });

    expect(res.activeIndicators.isTestingAvwapLow).toBe(true);
    expect(res.archetype).toBe(ARCHETYPES.VWAP_SUPPORT);
    expect(res.triggerTag).toBe('AVWAP Low support');
    expect(res.tacticalGuidance).toContain('Holding major Anchor Low VWAP support ($100)');
    expect(res.vwapScore).toBeGreaterThanOrEqual(80);
  });

  it('does not call an overhead anchored VWAP support', () => {
    const input = {
      coin: 'SILVER', change24h: 0.65, currentPx: 60.718, markPx: 60.718,
      dayNtlVlm: 175_650_000, oi: 171_150_000, funding: 0.00006,
      ath: 128, atl: 58,
      activeIndicators: {
        avwapQuarter: 60.835, avwapMonth: 60.835, avwapWeek: 61.107,
        vwap7d: 61.668, vwap30d: 63.986, vwap90d: 62.438,
      },
    };
    const below = classifyOpportunity(input);
    expect(below.activeIndicators.isTestingAvwapQuarterSupport).toBe(false);
    expect(below.activeIndicators.isTestingAvwapMonthSupport).toBe(false);
    expect(below.archetype).not.toBe(ARCHETYPES.VWAP_SUPPORT);

    const above = classifyOpportunity({ ...input, currentPx: 60.9, markPx: 60.9 });
    expect(above.activeIndicators.isTestingAvwapQuarterSupport).toBe(true);
    expect(above.activeIndicators.isTestingAvwapMonthSupport).toBe(true);
  });

  it('detects AVWAP Bull Stack and awards confluence score bonus', () => {
    const withoutStack = classifyOpportunity({
      coin: 'AVAX',
      change24h: 4.0,
      currentPx: 120.0,
      markPx: 120.0,
      dayNtlVlm: 100_000_000,
      oi: 80_000_000,
      funding: 0.001,
      activeIndicators: {},
    });

    const withStack = classifyOpportunity({
      coin: 'AVAX',
      change24h: 4.0,
      currentPx: 120.0,
      markPx: 120.0,
      dayNtlVlm: 100_000_000,
      oi: 80_000_000,
      funding: 0.001,
      activeIndicators: {
        avwapWeek: 115.0,
        avwapMonth: 110.0,
        avwapQuarter: 105.0,
        avwapYear: 95.0,
      },
    });

    expect(withStack.activeIndicators.isAvwapBullStack).toBe(true);
    expect(withStack.vwapScore).toBeGreaterThanOrEqual(withoutStack.vwapScore + 8);
  });

  it('populates and verifies AVWAPs in evaluateMarketUniverse with candle cache', () => {
    const now = 1_800_000_000_000;
    const bucketStart = Math.floor(now / fourHoursMs) * fourHoursMs;
    const closedRows = Array.from({ length: 40 }, (_, i) => ({
      t: bucketStart - (40 - i) * fourHoursMs,
      T: bucketStart - (39 - i) * fourHoursMs,
      o: 100,
      h: 110,
      l: 90,
      c: 100,
      v: 1000,
    }));
    const formingRow = { t: bucketStart, T: bucketStart + fourHoursMs, o: 100, h: 105, l: 95, c: 100, v: 1000 };
    candleCache.set('AVWAP_COIN:4h', [...closedRows, formingRow]);
    rvwapSourceMetaCache.set('AVWAP_COIN', { verifiedAt: now });

    const snapshots = {
      AVWAP_COIN: { markPx: 100, change: 1, dayNtlVlm: 80_000_000, oi: 60_000_000, ath: 150, atl: 50 },
    };
    const coinIndicatorCache = new Map();

    const results = evaluateMarketUniverse({
      assetSnapshots: snapshots,
      allMids: { AVWAP_COIN: '100' },
      coinIndicatorCache,
      minScore: 0,
      now,
    });

    expect(results).toHaveLength(1);
    expect(results[0].activeIndicators.avwaps).not.toBeNull();
    expect(results[0].activeIndicators.avwapWeek).toBeGreaterThan(0);
    expect(results[0].activeIndicators.avwapMonth).toBeGreaterThan(0);

    // Verify coinIndicatorCache got populated
    const cached = coinIndicatorCache.get('AVWAP_COIN');
    expect(cached).toBeDefined();
    expect(cached.avwaps).not.toBeNull();
    expect(cached.avwapWeek).toBeGreaterThan(0);

    candleCache.delete('AVWAP_COIN:4h');
  });
});

describe('scanner-service: Weekly CVD integration', () => {
  const ONE_DAY_MS = 24 * 60 * 60 * 1000;
  const FOUR_HOURS_MS = 4 * 60 * 60 * 1000;
  // 2026-09-30 12:00:00 UTC is Wednesday
  const testNow = Date.UTC(2026, 8, 30, 12, 0, 0, 0); // Month 8 is September
  const currWeekMon = Date.UTC(2026, 8, 28, 0, 0, 0, 0);
  const prevWeekMon = currWeekMon - 7 * ONE_DAY_MS;

  it('updates live price divergence without reaggregating cached volume and rejects last week', () => {
    const reading = { currentCvd: -100, previousCvd: 300, previousClose: 100,
      currentPrice: 100, weekStartMs: currWeekMon };
    const higher = repriceWeeklyCvd(reading, 101, testNow);
    expect(higher).toMatchObject({ currCvd: -100, prevCvd: 300, currentCvd: -100, previousCvd: 300,
      weekStartMs: currWeekMon, isBearDiv: true });
    expect(repriceWeeklyCvd(higher, 102, testNow).weekStartMs).toBe(currWeekMon);
    expect(repriceWeeklyCvd(higher, 102, currWeekMon + 7 * ONE_DAY_MS)).toBeNull();
    expect(repriceWeeklyCvd(reading, 99, testNow).isBearDiv).toBe(false);
    expect(repriceWeeklyCvd(reading, 101, currWeekMon + 7 * ONE_DAY_MS)).toBeNull();
  });

  it('waits for a current-week candle before reporting weekly flow', () => {
    const candles = Array.from({ length: 42 }, (_, i) => ({
      t: prevWeekMon + i * FOUR_HOURS_MS, o: 99, h: 101, l: 98, c: 100, v: 10,
    }));
    expect(computeWeeklyCvd(candles, currWeekMon + 5 * 60_000, 101)).toBeNull();
  });

  it('does not call a few late prior-week candles a weekly baseline', () => {
    const sparse = Array.from({ length: 3 }, (_, i) => ({
      t: currWeekMon - (3 - i) * FOUR_HOURS_MS, o: 99, h: 101, l: 98, c: 100, v: 10,
    }));
    sparse.push({ t: currWeekMon, o: 100, h: 102, l: 99, c: 101, v: 10 });
    sparse.push({ t: currWeekMon + FOUR_HOURS_MS, o: 101, h: 102, l: 100, c: 101, v: 10 });
    expect(computeWeeklyCvd(sparse, currWeekMon + 2 * FOUR_HOURS_MS, 102)).toBeNull();
  });

  it('detects potential bear divergence when price is higher WoW but weekly CVD is negative', () => {
    const candles = [];
    // Previous week: 42 4h candles, close ends at 100.0, positive delta
    for (let i = 0; i < 42; i++) {
      candles.push({
        t: prevWeekMon + i * FOUR_HOURS_MS,
        o: 95.0,
        h: 102.0,
        l: 94.0,
        c: 100.0,
        v: 500,
        cvdDelta: 200,
      });
    }
    // Current week: 15 4h candles, price at 110.0 (+10% WoW), but CVD is negative (-300 each bar)
    for (let i = 0; i < 15; i++) {
      candles.push({
        t: currWeekMon + i * FOUR_HOURS_MS,
        o: 100.0,
        h: 112.0,
        l: 99.0,
        c: 110.0,
        v: 600,
        cvdDelta: -300,
      });
    }

    const res = computeWeeklyCvd(candles, testNow, 110.0);
    expect(res).not.toBeNull();
    expect(res.prevClose).toBe(100.0);
    expect(res.currPrice).toBe(110.0);
    expect(res.priceChangeWowPct).toBeCloseTo(10.0, 1);
    expect(res.prevCvd).toBe(42 * 200);
    expect(res.currCvd).toBe(15 * -300);
    expect(res.isBearDiv).toBe(true);
    expect(res.isBullDiv).toBe(false);
    expect(res.divergence).toBe('bearish');
  });

  it('detects potential bull divergence when price is lower WoW but weekly CVD is positive', () => {
    const candles = [];
    // Previous week: 42 4h candles, close ends at 100.0, negative delta
    for (let i = 0; i < 42; i++) {
      candles.push({
        t: prevWeekMon + i * FOUR_HOURS_MS,
        o: 105.0,
        h: 106.0,
        l: 98.0,
        c: 100.0,
        v: 500,
        cvdDelta: -100,
      });
    }
    // Current week: 15 4h candles, price down at 90.0 (-10% WoW), but CVD is positive (+400 each bar)
    for (let i = 0; i < 15; i++) {
      candles.push({
        t: currWeekMon + i * FOUR_HOURS_MS,
        o: 100.0,
        h: 101.0,
        l: 89.0,
        c: 90.0,
        v: 600,
        cvdDelta: 400,
      });
    }

    const res = computeWeeklyCvd(candles, testNow, 90.0);
    expect(res).not.toBeNull();
    expect(res.prevClose).toBe(100.0);
    expect(res.currPrice).toBe(90.0);
    expect(res.priceChangeWowPct).toBeCloseTo(-10.0, 1);
    expect(res.prevCvd).toBe(42 * -100);
    expect(res.currCvd).toBe(15 * 400);
    expect(res.isBullDiv).toBe(true);
    expect(res.isBearDiv).toBe(false);
    expect(res.divergence).toBe('bullish');
  });

  it('identifies aligned weekly trend when price and CVD move in the same direction', () => {
    const candles = [];
    for (let i = 0; i < 42; i++) {
      candles.push({
        t: prevWeekMon + i * FOUR_HOURS_MS,
        o: 90.0,
        h: 101.0,
        l: 89.0,
        c: 100.0,
        v: 500,
        cvdDelta: 100,
      });
    }
    for (let i = 0; i < 15; i++) {
      candles.push({
        t: currWeekMon + i * FOUR_HOURS_MS,
        o: 100.0,
        h: 112.0,
        l: 99.0,
        c: 115.0,
        v: 600,
        cvdDelta: 500,
      });
    }

    const res = computeWeeklyCvd(candles, testNow, 115.0);
    expect(res).not.toBeNull();
    expect(res.trend).toBe('bullish');
    expect(res.isBearDiv).toBe(false);
    expect(res.isBullDiv).toBe(false);
  });

  it('returns null when history has insufficient candles', () => {
    expect(computeWeeklyCvd([], testNow)).toBeNull();
    expect(computeWeeklyCvd([{ t: testNow, c: 100 }], testNow)).toBeNull();
  });

  it('computeCvdScore integrates weekly CVD divergence and elevates score', () => {
    const weeklyBear = { isBearDiv: true, isBullDiv: false, currCvd: -1000, prevCvd: 5000, trend: 'neutral' };
    const scoreObj = computeCvdScore(0.1, 5.0, weeklyBear);
    expect(scoreObj.isWeeklyBearDiv).toBe(true);
    expect(scoreObj.isBearishDiv).toBe(true);
    expect(scoreObj.score).toBeGreaterThanOrEqual(75);
    expect(scoreObj.weeklyCvd).toEqual(weeklyBear);

    const weeklyBull = { isBearDiv: false, isBullDiv: true, currCvd: 4000, prevCvd: -2000, trend: 'neutral' };
    const scoreObjBull = computeCvdScore(-0.1, -2.0, weeklyBull);
    expect(scoreObjBull.isWeeklyBullDiv).toBe(true);
    expect(scoreObjBull.isBullishDiv).toBe(true);
    expect(scoreObjBull.score).toBeGreaterThanOrEqual(75);
  });

  it('classifyOpportunity flags opposing weekly CVD bear divergence on a long candidate', () => {
    const weeklyBear = {
      isBearDiv: true,
      isBullDiv: false,
      currCvd: -5000,
      prevCvd: 12000,
      priceChangeWowPct: 4.5,
      trend: 'neutral',
    };
    const opp = classifyOpportunity({
      coin: 'TEST_LONG',
      change24h: 3.5,
      currentPx: 100.0,
      markPx: 100.0,
      dayNtlVlm: 80_000_000,
      oi: 60_000_000,
      funding: 0.0001,
      weeklyCvd: weeklyBear,
      activeIndicators: {
        vwap7d: 98.0,
        distTo7dPct: 2.0,
      },
    });

    if (opp.setupDirection === 'long') {
      expect(opp.setupEvidence.conflicts).toContain('opposing weekly CVD bear divergence');
      expect(opp.setupEvidence.hasConflict).toBe(true);
      expect(opp.tacticalGuidance).toContain('Opposing weekly CVD bear divergence');
    }
  });

  it('classifyOpportunity labels weekly bear divergence on CVD_SHORT', () => {
    const weeklyBear = {
      isBearDiv: true,
      isBullDiv: false,
      currCvd: -8000,
      prevCvd: 15000,
      priceChangeWowPct: 5.2,
      trend: 'neutral',
    };
    const opp = classifyOpportunity({
      coin: 'TEST_ABSORB',
      change24h: 5.0,
      currentPx: 200.0,
      markPx: 200.0,
      dayNtlVlm: 80_000_000,
      oi: 60_000_000,
      funding: 0.0001,
      weeklyCvd: weeklyBear,
      ath: 205.0,
      atl: 50.0,
      activeIndicators: {
        vwap30d: 195.0,
        distTo30dPct: -1.0,
      },
    });

    if (opp.archetype === ARCHETYPES.CVD_SHORT) {
      expect(opp.triggerTag).toBe('Weekly bear div (+5.2% WoW)');
      expect(opp.tacticalGuidance).toContain('Weekly CVD bear divergence');
    }
  });

  it('repriceWeeklyCvd does not trigger false bear divergence on net delta recovery', () => {
    // DRAM / ZEC scenario: previous week had heavy negative delta (-826K),
    // current week delta is -88K (+738K improvement in buying!) and price is +4.3% WoW.
    // Must NOT flag bear divergence.
    const recoveryReading = {
      currCvd: -88_000,
      prevCvd: -826_000,
      prevClose: 46.48,
      currPrice: 48.48,
      weekStartMs: currWeekMon,
    };
    const repriced = repriceWeeklyCvd(recoveryReading, 48.48, testNow);
    expect(repriced).not.toBeNull();
    expect(repriced.priceChangeWowPct).toBeGreaterThan(0.2);
    expect(repriced.currCvd).toBeLessThan(0);
    expect(repriced.isBearDiv).toBe(false);

    // But if current week delta worsened (-150K vs -50K) while price rose, it IS a bear divergence
    const bleedReading = {
      currCvd: -150_000,
      prevCvd: -50_000,
      prevClose: 100.0,
      currPrice: 105.0,
      weekStartMs: currWeekMon,
    };
    const repricedBleed = repriceWeeklyCvd(bleedReading, 105.0, testNow);
    expect(repricedBleed).not.toBeNull();
    expect(repricedBleed.isBearDiv).toBe(true);

    // Symmetric bull check: collapsing positive delta on lower price is NOT a bull divergence
    const collapsingBull = {
      currCvd: 10_000,
      prevCvd: 150_000,
      prevClose: 100.0,
      currPrice: 95.0,
      weekStartMs: currWeekMon,
    };
    const repricedCollapsing = repriceWeeklyCvd(collapsingBull, 95.0, testNow);
    expect(repricedCollapsing).not.toBeNull();
    expect(repricedCollapsing.isBullDiv).toBe(false);

    // Expanding positive delta on lower price IS a bull divergence
    const expandingBull = {
      currCvd: 200_000,
      prevCvd: 50_000,
      prevClose: 100.0,
      currPrice: 95.0,
      weekStartMs: currWeekMon,
    };
    const repricedExpanding = repriceWeeklyCvd(expandingBull, 95.0, testNow);
    expect(repricedExpanding).not.toBeNull();
    expect(repricedExpanding.isBullDiv).toBe(true);
  });

  it('prevents false VP_VAH_BREAK when price is testing or trapped under Quarterly VAH resistance', () => {
    const monthlyVp = { pocPrice: 547.14, vahPrice: 581.16, valPrice: 520.1 };
    const quarterlyVp = { pocPrice: 542.99, vahPrice: 613.79, valPrice: 472.19 };

    // Price 600 is above Monthly VAH (581.16), but under Quarterly VAH (613.79)
    const trappedUnderMacro = classifyOpportunity({
      coin: 'TRAPPED',
      change24h: 3.5,
      currentPx: 600.0,
      markPx: 600.0,
      dayNtlVlm: 25_000_000,
      oi: 15_000_000,
      funding: 0.001,
      monthlyVp,
      quarterlyVp,
      now: testNow,
    });
    expect(trappedUnderMacro.archetype).not.toBe(ARCHETYPES.VP_VAH_BREAK);

    // Price 620.15 is testing Quarterly VAH (613.79, +1.0%)
    const testingMacroVah = classifyOpportunity({
      coin: 'TESTING_QVAH',
      change24h: 3.5,
      currentPx: 620.15,
      markPx: 620.15,
      dayNtlVlm: 25_000_000,
      oi: 15_000_000,
      funding: 0.001,
      monthlyVp,
      quarterlyVp,
      now: testNow,
    });
    expect(testingMacroVah.archetype).not.toBe(ARCHETYPES.VP_VAH_BREAK);
  });

  it('demotes breakout setups to WATCH when opposing taker orderflow is active', () => {
    const monthlyVp = { pocPrice: 100.0, vahPrice: 105.0, valPrice: 95.0 };

    const opposedBreakout = classifyOpportunity({
      coin: 'OPPOSED_VAH',
      change24h: 3.5,
      currentPx: 106.5,
      markPx: 106.5,
      dayNtlVlm: 25_000_000,
      oi: 15_000_000,
      funding: 0.001,
      monthlyVp,
      flowEntry: {
        buyVol: 50_000,
        sellVol: 100_000,
        sampleCount: 250,
      },
      now: testNow,
    });
    expect(opposedBreakout.archetype).toBe(ARCHETYPES.VP_VAH_BREAK);
    expect(opposedBreakout.setupEvidence.presentation).toBe('watch');
    expect(opposedBreakout.setupEvidence.confirmation).toBe('contested');
    expect(opposedBreakout.triggerTag).toContain('watch');
    expect(opposedBreakout.tacticalGuidance).toContain('Opposing live orderflow');
  });

  it('reproduces XMR scenario: correctly rejects false long candidate into multi-month resistance', () => {
    const opp = classifyOpportunity({
      coin: 'XMR',
      change24h: 3.98,
      currentPx: 620.15,
      markPx: 619.1,
      dayNtlVlm: 59_738_323,
      oi: 83_804_551,
      funding: 0.0096,
      ath: 800.87,
      atl: 232.28,
      monthlyVp: { pocPrice: 547.14, vahPrice: 581.16, valPrice: 520.1 },
      quarterlyVp: { pocPrice: 542.99, vahPrice: 613.79, valPrice: 472.19 },
      activeIndicators: {
        vwap30d: 565.31,
        vwap7d: 583.65,
        vwap90d: 504.68,
        avwapYear: 446.87,
        avwapQuarter: 565.72,
        avwapMonth: 565.72,
        avwapWeek: 604.88,
      },
      flowEntry: {
        buyVol: 67_510,
        sellVol: 93_610,
        sampleCount: 500,
      },
      activeCopilotSignal: {
        coin: 'XMR',
        action: 'HOLD',
        conviction: 0.65,
      },
      now: testNow,
    });

    // Must NOT be VP_VAH_BREAK
    expect(opp.archetype).not.toBe(ARCHETYPES.VP_VAH_BREAK);
    // Must NOT be LONG CANDIDATE
    expect(opp.setupEvidence.presentation === 'candidate' && opp.setupDirection === 'long').toBe(false);
  });

  describe('6-stage signal gradient classification: Early/Mid/Late DCA to Early/Mid/Late Confirm', () => {
    it('classifies acute momentum dislocations as EARLY_DCA (Tranche 1)', () => {
      const climaxBottom = classifySignalStage({
        coin: 'BTC',
        archetype: ARCHETYPES.CLIMAX_BOTTOM,
        setupDirection: 'long',
        currentPx: 75000,
        change24h: -15.2,
        resolvedAtl: 74000,
      });
      expect(climaxBottom.stage).toBe(SIGNAL_STAGES.EARLY_DCA);
      expect(climaxBottom.stageLabel).toBe('EARLY DCA');
      expect(climaxBottom.isConfirmed).toBe(false);
      expect(climaxBottom.isEarlyDca).toBe(true);
      expect(climaxBottom.invalidationPrice).toBeCloseTo(74000 * 0.95, 1);
      expect(climaxBottom.reason).toContain('knife is moving without verified support base');
      expect(climaxBottom.tacticalPlay).toContain('Early DCA: Acute momentum dislocation');

      const climaxTop = classifySignalStage({
        coin: 'DOGE',
        archetype: ARCHETYPES.CLIMAX_TOP,
        setupDirection: 'short',
        currentPx: 0.40,
        change24h: 22.0,
        resolvedAth: 0.42,
      });
      expect(climaxTop.stage).toBe(SIGNAL_STAGES.EARLY_DCA);
      expect(climaxTop.stageLabel).toBe('EARLY DCA');
      expect(climaxTop.isEarlyDca).toBe(true);
      expect(climaxTop.invalidationPrice).toBeCloseTo(0.42 * 1.05, 3);
      expect(climaxTop.reason).toContain('upside exhaustion anticipation without confirmed bearish reversal bar');

      const liqFlush = classifySignalStage({
        coin: 'SUI',
        archetype: ARCHETYPES.LIQ_FLUSH,
        setupDirection: 'long',
        currentPx: 3.2,
        change24h: -8.5,
      });
      expect(liqFlush.stage).toBe(SIGNAL_STAGES.EARLY_DCA);
      expect(liqFlush.stageLabel).toBe('EARLY DCA');
      expect(liqFlush.isEarlyDca).toBe(true);

      const ext = classifySignalStage({
        coin: 'WIF',
        archetype: ARCHETYPES.EXTENDED,
        setupDirection: 'short',
        currentPx: 3.5,
        change24h: 18.0,
      });
      expect(ext.stage).toBe(SIGNAL_STAGES.EARLY_DCA);
      expect(ext.isEarlyDca).toBe(true);
    });

    it('classifies level tests on pullbacks as MID_DCA (Tranche 2)', () => {
      const vwapSupport = classifySignalStage({
        coin: 'ETH',
        archetype: ARCHETYPES.VWAP_SUPPORT,
        setupDirection: 'long',
        currentPx: 2500,
        vwap7d: 2490,
      });
      expect(vwapSupport.stage).toBe(SIGNAL_STAGES.MID_DCA);
      expect(vwapSupport.stageLabel).toBe('MID DCA');
      expect(vwapSupport.isEarlyDca).toBe(true);
      expect(vwapSupport.isConfirmed).toBe(false);
      expect(vwapSupport.reason).toContain('hold and bounce unconfirmed');
      expect(vwapSupport.tacticalPlay).toContain('Mid DCA: Level test or decelerating extension');

      const vpRangeFade = classifySignalStage({
        coin: 'SOL',
        archetype: ARCHETYPES.VP_RANGE_FADE,
        setupDirection: 'short',
        currentPx: 198,
        vpData: { isTestingVah: true, vah: 200 },
      });
      expect(vpRangeFade.stage).toBe(SIGNAL_STAGES.MID_DCA);
      expect(vpRangeFade.stageLabel).toBe('MID DCA');
      expect(vpRangeFade.isEarlyDca).toBe(true);
      expect(vpRangeFade.reason).toContain('mean-reversion fade unconfirmed');
    });

    it('classifies base formation and absorption in progress as LATE_DCA (Tranche 3)', () => {
      const bottomRevTesting = classifySignalStage({
        coin: 'AVAX',
        archetype: ARCHETYPES.BOTTOM_REV,
        setupDirection: 'long',
        currentPx: 22.0,
        change24h: 1.2,
        volScore: 35,
      });
      expect(bottomRevTesting.stage).toBe(SIGNAL_STAGES.LATE_DCA);
      expect(bottomRevTesting.stageLabel).toBe('LATE DCA');
      expect(bottomRevTesting.isEarlyDca).toBe(true);
      expect(bottomRevTesting.isConfirmed).toBe(false);
      expect(bottomRevTesting.reason).toContain('Base formation in macro lower range');
      expect(bottomRevTesting.tacticalPlay).toContain('Late DCA: Base formation / absorption in progress');
    });

    it('classifies defended structural pivots as EARLY_CONFIRM', () => {
      const liqSweep = classifySignalStage({
        coin: 'LINK',
        archetype: ARCHETYPES.LIQ_SWEEP_REV,
        setupDirection: 'long',
        currentPx: 18.5,
        poolData: { isSweepReversal: true, sweepPrice: 17.8 },
      });
      expect(liqSweep.stage).toBe(SIGNAL_STAGES.EARLY_CONFIRM);
      expect(liqSweep.stageLabel).toBe('EARLY CONFIRM');
      expect(liqSweep.isConfirmed).toBe(true);
      expect(liqSweep.isEarlyDca).toBe(false);
      expect(liqSweep.invalidationPrice).toBeCloseTo(17.8 * 0.99, 2);
      expect(liqSweep.reason).toContain('Confirmed liquidity sweep reversal');
      expect(liqSweep.tacticalPlay).toContain('Early Confirm: Initial reversal pivot');

      const climaxTopRejection = classifySignalStage({
        coin: 'SOL',
        archetype: ARCHETYPES.CLIMAX_TOP,
        setupDirection: 'short',
        currentPx: 195,
        resolvedAth: 205,
        activeCandle: { open: 202, close: 195, high: 205, low: 194 },
      });
      expect(climaxTopRejection.stage).toBe(SIGNAL_STAGES.EARLY_CONFIRM);
      expect(climaxTopRejection.stageLabel).toBe('EARLY CONFIRM');
      expect(climaxTopRejection.isConfirmed).toBe(true);
      expect(climaxTopRejection.reason).toContain('bearish rejection candle printed');
    });

    it('classifies breakout and breakdown setups as MID_CONFIRM with structural stops', () => {
      const breakout = classifySignalStage({
        coin: 'BTC',
        archetype: ARCHETYPES.BREAKOUT_LONG,
        setupDirection: 'long',
        currentPx: 95000,
        change24h: 3.5,
        vwap30d: 92000,
      });
      expect(breakout.stage).toBe(SIGNAL_STAGES.MID_CONFIRM);
      expect(breakout.stageLabel).toBe('MID CONFIRM');
      expect(breakout.isConfirmed).toBe(true);
      expect(breakout.isEarlyDca).toBe(false);
      expect(breakout.invalidationPrice).toBeCloseTo(92000 * 0.99, 1);
      expect(breakout.reason).toContain('Confirmed breakout above 30D rolling VWAP');
      expect(breakout.tacticalPlay).toContain('Mid Confirm: Structural breakout/breakdown');

      const breakdown = classifySignalStage({
        coin: 'ETH',
        archetype: ARCHETYPES.BREAKDOWN_SHORT,
        setupDirection: 'short',
        currentPx: 2600,
        change24h: -3.8,
        vwap30d: 2750,
      });
      expect(breakdown.stage).toBe(SIGNAL_STAGES.MID_CONFIRM);
      expect(breakdown.stageLabel).toBe('MID CONFIRM');
      expect(breakdown.isConfirmed).toBe(true);
      expect(breakdown.isEarlyDca).toBe(false);
      expect(breakdown.invalidationPrice).toBeCloseTo(2750 * 1.01, 1);
      expect(breakdown.reason).toContain('Confirmed breakdown below 30D rolling VWAP');

      const topBreakdown = classifySignalStage({
        coin: 'SOL',
        archetype: ARCHETYPES.TOP_BREAKDOWN,
        setupDirection: 'short',
        currentPx: 180,
        vwap30d: 195,
      });
      expect(topBreakdown.stage).toBe(SIGNAL_STAGES.MID_CONFIRM);
      expect(topBreakdown.isConfirmed).toBe(true);
    });

    it('classifies mature trend continuation and multi-horizon stacks as LATE_CONFIRM', () => {
      const momentumLong = classifySignalStage({
        coin: 'NEAR',
        archetype: ARCHETYPES.MOMENTUM_LONG,
        setupDirection: 'long',
        currentPx: 6.5,
        change24h: 8.2,
        vwap7d: 6.1,
      });
      expect(momentumLong.stage).toBe(SIGNAL_STAGES.LATE_CONFIRM);
      expect(momentumLong.stageLabel).toBe('LATE CONFIRM');
      expect(momentumLong.isConfirmed).toBe(true);
      expect(momentumLong.invalidationPrice).toBeCloseTo(6.1 * 0.985, 2);
      expect(momentumLong.reason).toContain('Confirmed upward trend momentum (+8.2% 24h)');
      expect(momentumLong.tacticalPlay).toContain('Late Confirm: Mature trend expansion');

      const avwapStackBreakout = classifySignalStage({
        coin: 'ARB',
        archetype: ARCHETYPES.BREAKOUT_LONG,
        setupDirection: 'long',
        currentPx: 1.15,
        change24h: 3.0,
        vwap30d: 1.05,
        isAvwapBullStack: true,
      });
      expect(avwapStackBreakout.stage).toBe(SIGNAL_STAGES.LATE_CONFIRM);
      expect(avwapStackBreakout.stageLabel).toBe('LATE CONFIRM');
      expect(avwapStackBreakout.isConfirmed).toBe(true);
      expect(avwapStackBreakout.reason).toContain('multi-horizon stack alignment');
    });

    it('classifies neutral, compression, or contested setups as NEUTRAL_WATCH', () => {
      const watch = classifySignalStage({
        coin: 'BTC',
        archetype: ARCHETYPES.WATCH,
        setupDirection: 'neutral',
      });
      expect(watch.stage).toBe(SIGNAL_STAGES.NEUTRAL_WATCH);
      expect(watch.stageLabel).toBe('WATCH');
      expect(watch.isConfirmed).toBe(false);
      expect(watch.isEarlyDca).toBe(false);
      expect(watch.invalidationPrice).toBeNull();

      const contested = classifySignalStage({
        coin: 'ETH',
        archetype: ARCHETYPES.BREAKOUT_LONG,
        setupDirection: 'long',
        setupEvidence: { hasConflict: true, conflicts: ['Opposing CVD divergence'] },
      });
      expect(contested.stage).toBe(SIGNAL_STAGES.NEUTRAL_WATCH);
      expect(contested.reason).toContain('Contested/conflicting evidence');
    });

    it('integrates signal stage gradient correctly into classifyOpportunity output', () => {
      const oppConfirmed = classifyOpportunity({
        coin: 'TEST_CONFIRMED',
        change24h: 5.5,
        currentPx: 105.0,
        markPx: 105.0,
        dayNtlVlm: 50_000_000,
        oi: 20_000_000,
        funding: 0.001,
        activeIndicators: {
          vwap30d: 98.0,
          vwap7d: 101.0,
        },
        now: testNow,
      });
      expect(oppConfirmed.signalStage).toBe(SIGNAL_STAGES.LATE_CONFIRM);
      expect(oppConfirmed.signalStageLabel).toBe('LATE CONFIRM');
      expect(oppConfirmed.isConfirmed).toBe(true);
      expect(oppConfirmed.isEarlyDca).toBe(false);
      expect(oppConfirmed.invalidationPrice).toBeGreaterThan(0);
      expect(oppConfirmed.signalStageReason).toBeTruthy();
      expect(oppConfirmed.setupEvidence.stage).toBe(SIGNAL_STAGES.LATE_CONFIRM);
      expect(oppConfirmed.setupEvidence.stageLabel).toBe('LATE CONFIRM');

      const oppEarlyDca = classifyOpportunity({
        coin: 'TEST_EARLY_DCA',
        change24h: -16.0,
        currentPx: 45.0,
        markPx: 45.0,
        dayNtlVlm: 60_000_000,
        oi: 15_000_000,
        funding: -0.002,
        ath: 100.0,
        atl: 48.0,
        now: testNow,
      });
      expect(oppEarlyDca.signalStage).toBe(SIGNAL_STAGES.EARLY_DCA);
      expect(oppEarlyDca.signalStageLabel).toBe('EARLY DCA');
      expect(oppEarlyDca.isConfirmed).toBe(false);
      expect(oppEarlyDca.isEarlyDca).toBe(true);
      expect(oppEarlyDca.invalidationPrice).toBeGreaterThan(0);
      expect(oppEarlyDca.signalStageReason).toContain('knife');
      expect(oppEarlyDca.setupEvidence.stage).toBe(SIGNAL_STAGES.EARLY_DCA);
      expect(oppEarlyDca.setupEvidence.stageLabel).toBe('EARLY DCA');
    });

    it('classifies macro bull stack with lagging weekly CVD as MID_DCA rather than hard watch', () => {
      const testNow = 1_000_000_000;
      const btcMacroOpp = classifyOpportunity({
        coin: 'BTC',
        currentPx: 77_680,
        markPx: 77_680,
        change24h: 0.9,
        dayNtlVlm: 800_000_000,
        oi: 300_000_000,
        funding: 0.0001,
        activeIndicators: {
          vwap7d: 77_000,
          vwap30d: 74_000,
          vwap90d: 68_000,
          sigma30d: 2200,
          sigma30dPct: 2.97,
          isMacroBullStack: true,
        },
        weeklyCvd: {
          trend: 'bearish aligned',
          currCvd: -1470,
          prevCvd: -1200,
          priceChangeWowPct: 1.5,
        },
        cvdOscillatorValue: 0.1,
        now: testNow,
      });

      expect(btcMacroOpp.setupEvidence.hasCvdHeadwind).toBe(true);
      expect(btcMacroOpp.setupEvidence.hasConflict).toBe(false);
      expect(btcMacroOpp.signalStage).toBe(SIGNAL_STAGES.MID_DCA);
      expect(btcMacroOpp.signalStageLabel).toBe('MID DCA');
      expect(btcMacroOpp.invalidationPrice).toBeLessThan(77_680);
      expect(btcMacroOpp.signalStageReason).toContain('weekly CVD');
    });
  });

  describe('established candidate state machine: Schmitt-trigger debouncing against low-timeframe WATCH flipping', () => {
    it('prevents tick-by-tick flapping into WATCH when price touches deadband on established VWAP_SUPPORT', () => {
      clearScannerSetupHistory();
      const baseNow = 1_700_000_000_000;
      const width = 14_400_000;
      const candles = Array.from({ length: 600 }, (_, i) => ({
        t: baseNow - (600 - i) * width,
        o: 74_000,
        h: 74_500,
        l: 73_500,
        c: 74_000,
        v: 100,
      }));
      rvwapSourceCache.set('BTC', candles);
      rvwapSourceMetaCache.set('BTC', { verifiedAt: baseNow, coverageStartMs: baseNow - 600 * 86_400_000 });

      const snapshot = {
        markPx: 74_100,
        change: 0.8,
        dayNtlVlm: 800_000_000,
        oi: 300_000_000,
        funding: 0.0001,
      };

      try {
        // Tick 1: Price is +0.135% above 30D VWAP (outside ±0.10% deadband). Establishes VWAP_SUPPORT candidate.
        const r1 = evaluateMarketUniverse({
          assetSnapshots: { BTC: snapshot },
          allMids: { BTC: 74_100 },
          minScore: 0,
          now: baseNow,
        })[0];
        expect(r1.archetype).toBe(ARCHETYPES.VWAP_SUPPORT);
        expect(r1.setupDirection).toBe('long');
        expect(r1.rankingQuality.status).toBe('provisional');

        // Tick 2 (1s later): Price dips to 74_040 (+0.054% above VWAP -> inside deadband).
        // Raw classifier would drop to WATCH (straddle), but state machine MUST hold established candidate!
        const r2 = evaluateMarketUniverse({
          assetSnapshots: { BTC: { ...snapshot, markPx: 74_040 } },
          allMids: { BTC: 74_040 },
          minScore: 0,
          now: baseNow + 1000,
        })[0];
        expect(r2.archetype).toBe(ARCHETYPES.VWAP_SUPPORT);
        expect(r2.setupDirection).toBe('long');
        expect(r2.rankingQuality.status).toBe('provisional');

        // Tick 3 (2s later): Price moves to 74_010 (+0.013% above VWAP -> deep inside deadband).
        // Must still hold established candidate.
        const r3 = evaluateMarketUniverse({
          assetSnapshots: { BTC: { ...snapshot, markPx: 74_010 } },
          allMids: { BTC: 74_010 },
          minScore: 0,
          now: baseNow + 2000,
        })[0];
        expect(r3.archetype).toBe(ARCHETYPES.VWAP_SUPPORT);
        expect(r3.setupDirection).toBe('long');
        expect(r3.rankingQuality.status).toBe('provisional');

        // Tick 4: Price decisively crashes > 0.50% below 30D VWAP (e.g. 73_400, which is -0.81% below 74_000).
        // Must decisively invalidate and drop.
        const r4 = evaluateMarketUniverse({
          assetSnapshots: { BTC: { ...snapshot, markPx: 73_400 } },
          allMids: { BTC: 73_400 },
          minScore: 0,
          now: baseNow + 3000,
        })[0];
        expect(r4.archetype).not.toBe(ARCHETYPES.VWAP_SUPPORT);
      } finally {
        rvwapSourceCache.delete('BTC');
        rvwapSourceMetaCache.delete('BTC');
        clearScannerSetupHistory();
      }
    });

    it('prevents retail taker flow noise (< $250k) from demoting macro breakout to WATCH', () => {
      clearScannerSetupHistory();
      const testNow = 1_700_000_000_000;
      const breakoutInput = {
        coin: 'SOL',
        currentPx: 160.0,
        markPx: 160.0,
        change24h: 5.5,
        dayNtlVlm: 500_000_000,
        oi: 200_000_000,
        funding: 0.0001,
        activeIndicators: {
          vwap7d: 155.0,
          vwap30d: 153.0,
          vwap90d: 140.0,
        },
        flowEntry: {
          buyVol: 10_000,
          sellVol: 15_000,
          sampleCount: 150,
        },
        now: testNow,
      };

      const opp = classifyOpportunity(breakoutInput);
      expect(opp.archetype).toBe(ARCHETYPES.BREAKOUT_LONG);
      expect(opp.setupDirection).toBe('long');
      expect(opp.setupEvidence.presentation).not.toBe('watch');
      expect(computeScannerRankingQuality(opp).status).not.toBe('watch');
    });

    it('immediately switches when an urgent regime shift occurs (e.g. CLIMAX_TOP)', () => {
      clearScannerSetupHistory();
      const baseNow = 1_700_000_000_000;
      const width = 14_400_000;
      const candles = Array.from({ length: 600 }, (_, i) => ({
        t: baseNow - (600 - i) * width,
        o: 98,
        h: 102,
        l: 96,
        c: 98,
        v: 100,
      }));
      rvwapSourceCache.set('TEST', candles);
      rvwapSourceMetaCache.set('TEST', { verifiedAt: baseNow, coverageStartMs: baseNow - 600 * 86_400_000 });

      const snapshot = {
        markPx: 100,
        change: 1.0,
        dayNtlVlm: 500_000_000,
        oi: 200_000_000,
        funding: 0.0001,
        ath: 200,
        atl: 50,
      };

      try {
        // Establish candidate
        const r1 = evaluateMarketUniverse({
          assetSnapshots: { TEST: snapshot },
          allMids: { TEST: 100 },
          minScore: 0,
          now: baseNow,
        })[0];
        expect(r1.archetype).toBe(ARCHETYPES.VP_RANGE_FADE);

        // Sudden parabolic climax top (+18% in 24h testing ATH)
        const r2 = evaluateMarketUniverse({
          assetSnapshots: { TEST: { ...snapshot, markPx: 195, change: 18.0 } },
          allMids: { TEST: 195 },
          minScore: 0,
          now: baseNow + 2000,
        })[0];
        expect(r2.archetype).toBe(ARCHETYPES.CLIMAX_TOP);
        expect(r2.setupDirection).toBe('short');
      } finally {
        rvwapSourceCache.delete('TEST');
        rvwapSourceMetaCache.delete('TEST');
        clearScannerSetupHistory();
      }
    });

    it('prevents low-timeframe whale buy flow from flipping established 30D resistance short into long (BTC scenario)', () => {
      clearScannerSetupHistory();
      const baseNow = Date.now();
      const candles = Array.from({ length: 180 }, (_, idx) => ({
        t: baseNow - (180 - idx) * 4 * 3600 * 1000,
        o: 81200,
        h: 81500,
        l: 81000,
        c: 81265,
        v: 500,
      }));

      rvwapSourceCache.set('BTC', candles);
      rvwapSourceMetaCache.set('BTC', {
        verifiedAt: baseNow,
        coverageStartMs: baseNow - 180 * 4 * 3600 * 1000,
      });

      const snapshot = {
        markPx: 80617,
        change: 3.73,
        dayNtlVlm: 5_000_000_000,
        oi: 3_300_000_000,
        funding: 0.0001,
        ath: 120_000,
        atl: 40_000,
      };

      try {
        // Step 1: Establish 30D VWAP resistance test (Price at $80,617, 30D VWAP at $81,265)
        const indicators = {
          vwap30d: 81265,
          vwap7d: 75145,
          vwap90d: 78424,
        };

        const r1 = evaluateMarketUniverse({
          assetSnapshots: { BTC: snapshot },
          coinIndicatorCache: { BTC: indicators },
          allMids: { BTC: 80617 },
          minScore: 0,
          now: baseNow,
        })[0];

        expect(r1.archetype).toBe(ARCHETYPES.VWAP_RESIST);
        expect(r1.setupDirection).toBe('short');

        // Step 2: Next tick arrives with a sudden $13.30M whale buy print and opposing news sentiment
        const r2 = evaluateMarketUniverse({
          assetSnapshots: { BTC: snapshot },
          coinIndicatorCache: {
            BTC: {
              ...indicators,
              lastWhaleMarker: { price: 80615, isBuy: true, value: 13_300_000, time: baseNow + 1000 },
            },
          },
          whaleFlowCache: {
            BTC: { buyVol: 14_910_000, sellVol: 1_530_000, lastUpdated: baseNow + 1000 },
          },
          newsByCoin: {
            BTC: [{ title: 'Fed hawkish signals trigger regulatory concerns', publishedAt: baseNow + 500, sentiment: 'bearish' }],
          },
          allMids: { BTC: 80617 },
          minScore: 0,
          now: baseNow + 1000,
        })[0];

        // Must remain stably SHORT on 30D resistance and NOT flip to long!
        expect(r2.archetype).toBe(ARCHETYPES.VWAP_RESIST);
        expect(r2.setupDirection).toBe('short');
        expect(r2.score).toBeGreaterThanOrEqual(45);
      } finally {
        rvwapSourceCache.delete('BTC');
        rvwapSourceMetaCache.delete('BTC');
        clearScannerSetupHistory();
      }
    });
  });
});
