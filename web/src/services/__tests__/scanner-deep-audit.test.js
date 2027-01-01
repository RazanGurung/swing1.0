import { describe, expect, it } from 'vitest';
import {
  ARCHETYPES,
  SIGNAL_STAGES,
  classifyOpportunity,
  classifySignalStage,
  computeAnchoredVwaps,
  computeCvdScore,
  compareScannerOpportunities,
  computeScannerRankingQuality,
  describeVwapLevel,
} from '../scanner-service.js';

const now = 1_800_000_000_000;

describe('Scanner Deep Audit: Invalidation & Boundary Invariants', () => {
  it('guarantees long invalidationPrice is strictly below currentPx for all long archetypes', () => {
    // 1. MOMENTUM_LONG where 7d VWAP is above currentPx (e.g. down-week bounce)
    const momLong = classifyOpportunity({
      coin: 'BTC',
      currentPx: 100,
      change24h: 5.0,
      dayNtlVlm: 80e6,
      oi: 60e6,
      activeIndicators: { vwap7d: 110, vwap30d: 93 }, // distTo30dPct = 7.5% > 6.0% (not BREAKOUT_LONG)
      now,
    });
    expect(momLong.archetype).toBe(ARCHETYPES.MOMENTUM_LONG);
    expect(momLong.invalidationPrice).toBeLessThan(100);
    expect(momLong.invalidationPrice).toBeCloseTo(98.5);

    // 2. BREAKOUT_LONG where anchor level is above current price
    const boLong = classifyOpportunity({
      coin: 'SOL',
      currentPx: 100,
      change24h: 4.0,
      dayNtlVlm: 80e6,
      oi: 60e6,
      activeIndicators: { vwap30d: 98, avwapHigh: 105 },
      now,
    });
    expect(boLong.setupDirection).toBe('long');
    expect(boLong.invalidationPrice).toBeLessThan(100);

    // 3. BOTTOM_REV where currentPx breached below prior ATL
    const botRev = classifyOpportunity({
      coin: 'XPL',
      currentPx: 0.05,
      change24h: 12.0,
      ath: 1.0,
      atl: 0.06, // atl higher than currentPx
      dayNtlVlm: 20e6,
      oi: 60e6,
      now,
    });
    expect(botRev.archetype).toBe(ARCHETYPES.BOTTOM_REV);
    expect(botRev.invalidationPrice).toBeLessThan(0.05);

    // 4. RECOVERY_RALLY where ATL or POC is above currentPx
    const recRally = classifyOpportunity({
      coin: 'HYPE',
      currentPx: 20,
      change24h: 10.0,
      ath: 100,
      atl: 22,
      dayNtlVlm: 50e6,
      oi: 60e6,
      monthlyVp: { vah: 15, val: 8, poc: 10, totalVolume: 1e6 },
      now,
    });
    expect(recRally.archetype).toBe(ARCHETYPES.RECOVERY_RALLY);
    expect(recRally.invalidationPrice).toBeLessThan(20);

    // 5. ABSORPTION_LONG where whale marker price is above currentPx
    const absLong = classifyOpportunity({
      coin: 'ETH',
      currentPx: 100,
      change24h: 2.0,
      dayNtlVlm: 80e6,
      oi: 60e6,
      whaleFlowEntry: { buyVol: 5e6, sellVol: 1e6 },
      flowEntry: { buyVol: 5e6, sellVol: 1e6 },
      activeIndicators: {
        lastWhaleMarker: { price: 99, isBuy: false, value: 500e3 },
      },
      now,
    });
    expect(absLong.archetype).toBe(ARCHETYPES.ABSORPTION_LONG);
    expect(absLong.invalidationPrice).toBeLessThan(100);
  });

  it('guarantees short invalidationPrice is strictly above currentPx for all short archetypes', () => {
    // 1. MOMENTUM_SHORT where 7d VWAP is below currentPx
    const momShort = classifyOpportunity({
      coin: 'NEAR',
      currentPx: 100,
      change24h: -5.0,
      dayNtlVlm: 80e6,
      oi: 60e6,
      activeIndicators: { vwap7d: 90, vwap30d: 110 }, // distTo30dPct = -9.09% < -6.0% (not BREAKDOWN_SHORT)
      now,
    });
    expect(momShort.archetype).toBe(ARCHETYPES.MOMENTUM_SHORT);
    expect(momShort.invalidationPrice).toBeGreaterThan(100);
    expect(momShort.invalidationPrice).toBeCloseTo(101.5);

    // 2. BREAKDOWN_SHORT
    const bdShort = classifyOpportunity({
      coin: 'DOGE',
      currentPx: 100,
      change24h: -5.0,
      dayNtlVlm: 80e6,
      oi: 60e6,
      activeIndicators: { vwap30d: 102 },
      now,
    });
    expect(bdShort.archetype).toBe(ARCHETYPES.BREAKDOWN_SHORT);
    expect(bdShort.invalidationPrice).toBeGreaterThan(100);

    // 3. TOP_BREAKDOWN
    const topBd = classifyOpportunity({
      coin: 'AVAX',
      currentPx: 100,
      change24h: -9.0,
      ath: 105,
      atl: 10,
      dayNtlVlm: 80e6,
      oi: 60e6,
      activeIndicators: { vwap30d: 102 },
      monthlyVp: { poc: 103, vah: 105, val: 95 },
      now,
    });
    expect(topBd.archetype).toBe(ARCHETYPES.TOP_BREAKDOWN);
    expect(topBd.invalidationPrice).toBeGreaterThan(100);

    // 4. CLIMAX_TOP confirmed with bearish rejection candle
    const climTop = classifyOpportunity({
      coin: 'SUI',
      currentPx: 100,
      change24h: 22.0,
      ath: 102,
      atl: 10,
      dayNtlVlm: 80e6,
      oi: 60e6,
      activeCandle: { open: 104, close: 100, high: 106, low: 99 },
      now,
    });
    expect(climTop.archetype).toBe(ARCHETYPES.CLIMAX_TOP);
    expect(climTop.isConfirmed).toBe(true);
    expect(climTop.signalStage).toBe(SIGNAL_STAGES.EARLY_CONFIRM);
    expect(climTop.invalidationPrice).toBeGreaterThan(100);
    expect(climTop.invalidationPrice).toBeGreaterThanOrEqual(106);
  });

  it('guarantees DCA boundaries never cross current market price', () => {
    // CLIMAX_BOTTOM DCA boundary should be below current price
    const botDca = classifySignalStage({
      coin: 'CRV',
      archetype: ARCHETYPES.CLIMAX_BOTTOM,
      setupDirection: 'long',
      setupEvidence: { kind: 'market-snapshot' },
      currentPx: 1.0,
      change24h: -16.0,
      resolvedAtl: 1.05, // Prior ATL is above currentPx because price broke down to new ATL
    });
    expect(botDca.isEarlyDca).toBe(true);
    expect(botDca.invalidationPrice).toBeLessThan(1.0);

    // CLIMAX_TOP DCA boundary should be above current price
    const topDca = classifySignalStage({
      coin: 'PENDLE',
      archetype: ARCHETYPES.CLIMAX_TOP,
      setupDirection: 'short',
      setupEvidence: { kind: 'market-snapshot' },
      currentPx: 10.0,
      change24h: 25.0,
      resolvedAth: 9.5, // Prior ATH is below currentPx because price made new ATH
    });
    expect(topDca.isEarlyDca).toBe(true);
    expect(topDca.invalidationPrice).toBeGreaterThan(10.0);

    // VWAP_SUPPORT DCA boundary should be below current price even if active support is above
    const vwapSuppDca = classifySignalStage({
      coin: 'BTC',
      archetype: ARCHETYPES.VWAP_SUPPORT,
      setupDirection: 'long',
      setupEvidence: { kind: 'candle-levels' },
      currentPx: 100.0,
      activeVwapSupportLevel: 102.0, // VWAP is slightly above market
    });
    expect(vwapSuppDca.invalidationPrice).toBeLessThan(100.0);

    // VWAP_RESIST DCA boundary should be above current price even if active resistance is below
    const vwapResDca = classifySignalStage({
      coin: 'ETH',
      archetype: ARCHETYPES.VWAP_RESIST,
      setupDirection: 'short',
      setupEvidence: { kind: 'candle-levels' },
      currentPx: 100.0,
      activeVwapResistLevel: 98.0, // VWAP is slightly below market
    });
    expect(vwapResDca.invalidationPrice).toBeGreaterThan(100.0);
  });

  it('formats squeeze funding percentage accurately without 10,000x double scaling', () => {
    const squeezeDca = classifySignalStage({
      coin: 'SOL',
      archetype: ARCHETYPES.SHORT_SQUEEZE,
      setupDirection: 'long',
      setupEvidence: { kind: 'funding-pressure', funding: -0.025 },
      currentPx: 100,
      change24h: 3.5,
      fundScore: 60,
    });
    expect(squeezeDca.reason).toContain('-0.025%/h');
    expect(squeezeDca.reason).not.toContain('-2.500%/h');
    expect(squeezeDca.reason).not.toContain('-250');
  });

  it('confirms CLIMAX_BOTTOM into EARLY CONFIRM when a bullish reversal candle prints off lows', () => {
    const confirmedBot = classifyOpportunity({
      coin: 'LDO',
      currentPx: 2.0,
      change24h: -15.0,
      ath: 10.0,
      atl: 1.5,
      dayNtlVlm: 80e6,
      oi: 60e6,
      activeCandle: { open: 1.90, close: 2.05, high: 2.10, low: 1.85 },
      now,
    });
    expect(confirmedBot.archetype).toBe(ARCHETYPES.CLIMAX_BOTTOM);
    expect(confirmedBot.isConfirmed).toBe(true);
    expect(confirmedBot.signalStage).toBe(SIGNAL_STAGES.EARLY_CONFIRM);
    expect(confirmedBot.invalidationPrice).toBeLessThan(2.0);
    expect(confirmedBot.invalidationPrice).toBeLessThanOrEqual(1.85);
    expect(confirmedBot.signalStageReason).toContain('bullish reversal candle');
  });

  it('generates rich late DCA scaling telemetry for WHALE_ACCUMULATION and WHALE_DISTRIBUTION', () => {
    const whaleAccum = classifyOpportunity({
      coin: 'NEAR',
      currentPx: 5.0,
      change24h: 1.5,
      dayNtlVlm: 80e6,
      oi: 60e6,
      whaleFlowEntry: { buyVol: 3e6, sellVol: 200e3 },
      activeIndicators: {
        lastWhaleMarker: { price: 4.90, isBuy: true, value: 800e3 },
      },
      now,
    });
    expect(whaleAccum.archetype).toBe(ARCHETYPES.WHALE_ACCUMULATION);
    expect(whaleAccum.signalStage).toBe(SIGNAL_STAGES.LATE_DCA);
    expect(whaleAccum.signalStageReason).toContain('Whale accumulation in progress');
    expect(whaleAccum.invalidationPrice).toBeLessThan(5.0);
  });

  it('prioritizes real ABSORPTION_LONG over generic CVD_LONG proxy when whale sell print is absorbed', () => {
    const absorbedOpp = classifyOpportunity({
      coin: 'OP',
      currentPx: 10.2,
      change24h: 1.0,
      cvdValue: 0.60, // Would otherwise trigger CVD_LONG
      dayNtlVlm: 80e6,
      oi: 60e6,
      flowEntry: { buyVol: 5e6, sellVol: 1e6 },
      whaleFlowEntry: { buyVol: 3e6, sellVol: 500e3 },
      activeIndicators: {
        lastWhaleMarker: { price: 10.0, isBuy: false, value: 250e3 },
      },
      now,
    });
    expect(absorbedOpp.archetype).toBe(ARCHETYPES.ABSORPTION_LONG);
    expect(absorbedOpp.isConfirmed).toBe(true);
  });

  it('detects bearish CVD divergence on moderate positive expansion (+2% to +4%)', () => {
    const cvdDiv = computeCvdScore(-0.50, 2.5);
    expect(cvdDiv.isBearishDiv).toBe(true);
    expect(cvdDiv.score).toBeGreaterThanOrEqual(75);
  });

  it('ranks higher-priority ready candidates above provisional or watch setups', () => {
    const highQuality = {
      score: 75,
      dayNtlVlm: 100e6,
      coin: 'BTC',
      rankingQuality: { priority: 4, status: 'candidate' },
    };
    const lowerPriority = {
      score: 95,
      dayNtlVlm: 200e6,
      coin: 'ETH',
      rankingQuality: { priority: 2, status: 'provisional' },
    };
    expect(compareScannerOpportunities(highQuality, lowerPriority)).toBeLessThan(0);
  });

  it('stabilizes reads in the ±10 bps VWAP deadband and avoids micro-tick flip-flopping', () => {
    // 1. Hovering directly on Monthly AVWAP (dist = +0.04% < +0.10%)
    const straddling = classifyOpportunity({
      coin: 'BTC',
      currentPx: 78290,
      change24h: 0.81,
      dayNtlVlm: 1e9,
      oi: 3e9,
      activeIndicators: {
        avwapMonth: 78262, // dist = +0.0357% (within deadband)
      },
      now,
    });
    expect(straddling.activeIndicators.isStraddlingVwap).toBe(true);
    expect(straddling.activeIndicators.isTestingAvwapMonthSupport).toBe(false);
    expect(straddling.activeIndicators.isTestingAvwapMonthResist).toBe(false);
    expect(straddling.archetype).toBe(ARCHETYPES.WATCH);
    expect(straddling.triggerTag).toContain('straddle');

    // 2. Clear break above deadband (dist = +0.30% >= +0.10%)
    const confirmedSupport = classifyOpportunity({
      coin: 'BTC',
      currentPx: 78500, // dist = +0.304%
      change24h: 0.81,
      dayNtlVlm: 1e9,
      oi: 3e9,
      activeIndicators: {
        avwapMonth: 78262,
      },
      now,
    });
    expect(confirmedSupport.activeIndicators.isTestingAvwapMonthSupport).toBe(true);
    expect(confirmedSupport.archetype).toBe(ARCHETYPES.VWAP_SUPPORT);

    // 3. Clear break below deadband (dist = -0.30% <= -0.10%)
    const confirmedResist = classifyOpportunity({
      coin: 'BTC',
      currentPx: 78025, // dist = -0.303%
      change24h: 0.20,
      dayNtlVlm: 1e9,
      oi: 3e9,
      activeIndicators: {
        avwapMonth: 78262,
      },
      now,
    });
    expect(confirmedResist.activeIndicators.isTestingAvwapMonthResist).toBe(true);
    expect(confirmedResist.archetype).toBe(ARCHETYPES.VWAP_RESIST);
  });

  it('enforces Tier 1 Macro Bull Stack gating against counter-trend VWAP shorting', () => {
    const bullStackShortAttempt = classifyOpportunity({
      coin: 'SOL',
      currentPx: 99.5, // 0.5% below 7d VWAP on a dip
      change24h: 2.5,
      dayNtlVlm: 50e6,
      oi: 80e6,
      activeIndicators: {
        vwap7d: 100.0,
        vwap30d: 95.0,
        vwap90d: 90.0, // Bull stack: 7d > 30d > 90d
      },
      now,
    });
    // In a macro bull stack, minor drift below 7d VWAP is not a short candidate
    expect(bullStackShortAttempt.activeIndicators.isMacroBullStack).toBe(true);
    expect(bullStackShortAttempt.activeIndicators.isTesting7dResist).toBe(false);
    expect(bullStackShortAttempt.archetype).not.toBe(ARCHETYPES.VWAP_RESIST);
  });

  it('prevents micro-tick flip-flopping across clustered AVWAPs (BTC $78,130 vs $78,290 scenario)', () => {
    const indicators = {
      avwapQuarter: 81926,
      avwapMonth: 77973,
      avwapWeek: 78262,
      vwap30d: 81678,
      vwap7d: 79164,
      vwap90d: 78212,
    };

    // State A: Price at $78,130 (hovering just under 90D VWAP $78,212 and Weekly AVWAP $78,262)
    const stateA = classifyOpportunity({
      coin: 'BTC',
      currentPx: 78130,
      change24h: 0.63,
      dayNtlVlm: 1e9,
      oi: 3.1e9,
      activeIndicators: indicators,
      now,
    });

    // State B: Price at $78,290 (hovering just +$28 above Weekly AVWAP $78,262)
    const stateB = classifyOpportunity({
      coin: 'BTC',
      currentPx: 78290,
      change24h: 0.81,
      dayNtlVlm: 1e9,
      oi: 3.1e9,
      activeIndicators: indicators,
      now,
    });

    // Both states are within deadband of Weekly AVWAP ($78,262) or 90D VWAP ($78,212)
    expect(stateB.activeIndicators.isStraddlingVwap).toBe(true);
    // State B must NOT flip to VWAP_SUPPORT on a 3-bps wiggle
    expect(stateB.archetype).toBe(ARCHETYPES.WATCH);
    expect(stateB.triggerTag).toContain('straddle');
  });

  it('prevents NEAR VAL fade from flipping to VWAP SUPPORT on sub-cent price moves ($4.2959 vs $4.2919)', () => {
    const indicators = {
      vwap90d: 4.1923,
      vwap7d: 4.3965,
      vwap30d: 4.9280,
      avwapWeek: 4.2980,
      avwapMonth: 4.3311,
      monthlyVp: {
        pocPrice: 4.9145,
        vahPrice: 5.2005,
        valPrice: 4.2974,
      },
    };

    // State 1: NEAR at $4.2959 (testing monthly VAL $4.2974)
    const state1 = classifyOpportunity({
      coin: 'NEAR',
      currentPx: 4.2959,
      markPx: 4.2959,
      change24h: -3.31,
      dayNtlVlm: 66e6,
      oi: 217e6,
      activeIndicators: indicators,
      monthlyVp: indicators.monthlyVp,
      now,
    });

    // State 2: NEAR at $4.2919 (micro tick down 0.09%)
    const state2 = classifyOpportunity({
      coin: 'NEAR',
      currentPx: 4.2919,
      markPx: 4.2919,
      change24h: -3.40,
      dayNtlVlm: 66e6,
      oi: 217e6,
      activeIndicators: indicators,
      monthlyVp: indicators.monthlyVp,
      now,
    });

    // Both must remain VP RANGE FADE at VAL!
    expect(state1.archetype).toBe(ARCHETYPES.VP_RANGE_FADE);
    expect(state1.setupDirection).toBe('long');
    expect(state2.archetype).toBe(ARCHETYPES.VP_RANGE_FADE);
    expect(state2.setupDirection).toBe('long');

    // 90D VWAP is 2.4% below; it must NOT claim to be testing 90D support
    expect(state1.activeIndicators.isTesting90dSupport).toBe(false);
    expect(state2.activeIndicators.isTesting90dSupport).toBe(false);
  });

  it('prevents WTI ($100.84) from falsely claiming 30D support when trapped below 7D VWAP and Monthly AVWAP', () => {
    const opp = classifyOpportunity({
      coin: 'WTI',
      currentPx: 100.84,
      markPx: 100.84,
      change24h: -1.82,
      dayNtlVlm: 108e6,
      oi: 184e6,
      activeIndicators: {
        vwap30d: 97.003,      // +3.95% below price
        vwap7d: 102.00,       // -1.14% above price
        vwap90d: 90.913,
        avwapMonth: 102.54,   // -1.66% above price
        avwapQuarter: 96.508,
      },
      now,
    });

    // 30D VWAP is +3.95% away AND price is trapped below 7D VWAP and Monthly AVWAP
    expect(opp.activeIndicators.isTesting30dSupport).toBe(false);
    expect(opp.archetype).not.toBe(ARCHETYPES.VWAP_SUPPORT);
    expect(opp.triggerTag).not.toContain('30D support');
  });

  it('strictly orders compareScannerOpportunities by priority and intensity scores', () => {
    const cardA = { coin: 'DRAM', score: 70, dayNtlVlm: 50e6, rankingQuality: { priority: 4 } };
    const cardB = { coin: 'MU', score: 69.5, dayNtlVlm: 40e6, rankingQuality: { priority: 4 } };
    const cardC = { coin: 'NVDA', score: 95, dayNtlVlm: 100e6, rankingQuality: { priority: 3 } };

    // Priority 4 comes before Priority 3, even if Priority 3 has higher score
    const list = [cardB, cardC, cardA].sort(compareScannerOpportunities);
    expect(list[0].coin).toBe('DRAM');
    expect(list[1].coin).toBe('MU');
    expect(list[2].coin).toBe('NVDA');

    // Score ordering verified
    expect(list.every((card, i, cards) => i === 0 || cards[i - 1].rankingQuality.priority > card.rankingQuality.priority
      || (cards[i - 1].rankingQuality.priority === card.rankingQuality.priority && cards[i - 1].score >= card.score))).toBe(true);
  });

  describe('Descriptive VWAP Commentary & Identification', () => {
    it('describes rolling vs. anchored VWAPs with exact timeframes and anchor points', () => {
      const indicators = {
        avwapHigh: 110,
        avwapLow: 85,
        avwapYear: 90,
        avwapQuarter: 94,
        avwapMonth: 97,
        avwapWeek: 99,
        vwap90d: 92,
        vwap30d: 96,
        vwap7d: 98,
        highBars: 42,
        lowBars: 18,
        ath: 125,
        atl: 80,
      };

      const highDesc = describeVwapLevel(110, indicators, 'BTC');
      expect(highDesc.type).toBe('anchored');
      expect(highDesc.timeframe).toBe('macro cycle');
      expect(highDesc.description).toContain('Anchor High AVWAP');
      expect(highDesc.description).toContain('cycle peak at $125 (42 bars ago)');

      const lowDesc = describeVwapLevel(85, indicators, 'BTC');
      expect(lowDesc.type).toBe('anchored');
      expect(lowDesc.timeframe).toBe('macro cycle');
      expect(lowDesc.description).toContain('Anchor Low AVWAP');
      expect(lowDesc.description).toContain('cycle trough at $80 (18 bars ago)');

      const yearDesc = describeVwapLevel(90, indicators, 'BTC');
      expect(yearDesc.type).toBe('anchored');
      expect(yearDesc.timeframe).toBe('yearly (YTD)');
      expect(yearDesc.anchor).toBe('Jan 1 00:00 UTC annual open');

      const qtrDesc = describeVwapLevel(94, indicators, 'BTC');
      expect(qtrDesc.type).toBe('anchored');
      expect(qtrDesc.timeframe).toBe('quarterly (QTD)');
      expect(qtrDesc.anchor).toBe('current quarter open 00:00 UTC');

      const moDesc = describeVwapLevel(97, indicators, 'BTC');
      expect(moDesc.type).toBe('anchored');
      expect(moDesc.timeframe).toBe('monthly (MTD)');
      expect(moDesc.anchor).toBe('1st of month 00:00 UTC open');

      const wkDesc = describeVwapLevel(99, indicators, 'BTC');
      expect(wkDesc.type).toBe('anchored');
      expect(wkDesc.timeframe).toBe('weekly (WTD)');
      expect(wkDesc.anchor).toBe('Monday 00:00 UTC open');

      const r90Desc = describeVwapLevel(92, indicators, 'BTC');
      expect(r90Desc.type).toBe('rolling');
      expect(r90Desc.timeframe).toBe('90-day');
      expect(r90Desc.description).toBe('90D rolling VWAP (90-day rolling window)');

      const r30Desc = describeVwapLevel(96, indicators, 'BTC');
      expect(r30Desc.type).toBe('rolling');
      expect(r30Desc.timeframe).toBe('30-day');
      expect(r30Desc.description).toBe('30D rolling VWAP (30-day rolling window)');

      const r7Desc = describeVwapLevel(98, indicators, 'BTC');
      expect(r7Desc.type).toBe('rolling');
      expect(r7Desc.timeframe).toBe('7-day');
      expect(r7Desc.description).toBe('7D rolling VWAP (7-day rolling window)');
    });

    it('provides descriptive commentary when straddling a structural VWAP level', () => {
      const opp = classifyOpportunity({
        coin: 'ETH',
        currentPx: 3001,
        dayNtlVlm: 20e6,
        oi: 50e6,
        activeIndicators: {
          avwapMonth: 3000, // dist = +0.033% within ±10bps deadband
        },
        now,
      });

      expect(opp.archetype).toBe(ARCHETYPES.WATCH);
      expect(opp.triggerTag).toContain('Level straddle (±10bps)');
      expect(opp.tacticalGuidance).toContain('Monthly Open Anchored VWAP (MTD)');
      expect(opp.tacticalGuidance).toContain('$3000');
      expect(opp.tacticalGuidance).toContain('+0.03%');
      expect(opp.tacticalGuidance).toContain('Contested level without directional clearance');
    });

    it('provides descriptive commentary for multi-horizon VWAP resistance and support', () => {
      const resistOpp = classifyOpportunity({
        coin: 'SOL',
        currentPx: 148.5,
        change24h: 3.5,
        dayNtlVlm: 100e6,
        oi: 50e6,
        activeIndicators: {
          vwap30d: 150.0, // price is testing 30D VWAP resistance (-1.0%)
          vwap7d: 145.0,
        },
        now,
      });
      expect(resistOpp.archetype).toBe(ARCHETYPES.VWAP_RESIST);
      expect(resistOpp.tacticalGuidance).toContain('Testing major 30D VWAP resistance ($150)');
      expect(resistOpp.tacticalGuidance).toContain('30-day rolling monthly benchmark');

      const supportOpp = classifyOpportunity({
        coin: 'AVAX',
        currentPx: 25.2,
        change24h: 0.8,
        dayNtlVlm: 40e6,
        oi: 20e6,
        activeIndicators: {
          vwap90d: 25.0, // price is holding 90D VWAP support (+0.8%)
          vwap30d: 28.0,
          vwap7d: 27.0,
        },
        now,
      });
      expect(supportOpp.archetype).toBe(ARCHETYPES.VWAP_SUPPORT);
      expect(supportOpp.tacticalGuidance).toContain('Holding major 90D Quarterly VWAP support ($25)');
      expect(supportOpp.tacticalGuidance).toContain('90-day rolling multi-month structural demand floor');
    });

    it('provides descriptive commentary for Climax Top VWAP retest targets', () => {
      const climaxOpp = classifyOpportunity({
        coin: 'LINK',
        currentPx: 20.0,
        change24h: 22.0,
        dayNtlVlm: 80e6,
        oi: 40e6,
        activeIndicators: {
          vwap7d: 17.5,
          vwap30d: 15.0,
        },
        ath: 20.2,
        atl: 10.0,
        now,
      });
      expect(climaxOpp.archetype).toBe(ARCHETYPES.CLIMAX_TOP);
      expect(climaxOpp.tacticalGuidance).toContain('Dangerous to chase long');
      expect(climaxOpp.tacticalGuidance).toContain('retest of 7D rolling VWAP ($17.5)');
    });
  });

  describe('Sample Maturity Hierarchy: Young Monthly AVWAP Invariants', () => {
    it('prevents immature Monthly AVWAP (< 5 days) from triggering false deadband straddles', () => {
      // Month started 2 days ago
      const monthAnchorMs = now - 2 * 86_400_000;
      const opp = classifyOpportunity({
        coin: 'ETH',
        currentPx: 3000.5, // 0.016% (1.6 bps) from avwapMonth (within 10 bps deadband)
        change24h: 0.5,
        dayNtlVlm: 80e6,
        oi: 60e6,
        activeIndicators: {
          avwapMonth: 3000.0,
          monthAnchorMs,
          vwap30d: 2900.0, // distTo30d = +3.4% (well outside deadband)
          vwap7d: 2950.0,
        },
        now,
      });
      // Immature avwapMonth must NOT force the asset into WATCH straddle
      expect(opp.archetype).not.toBe(ARCHETYPES.WATCH);
      expect(opp.triggerTag).not.toContain('Level straddle');
    });

    it('prioritizes mature 30D rolling VWAP over immature Monthly AVWAP in support/resist hierarchy', () => {
      // Month started 2 days ago
      const monthAnchorMs = now - 2 * 86_400_000;
      const opp = classifyOpportunity({
        coin: 'SOL',
        currentPx: 151.0,
        change24h: 0.5,
        dayNtlVlm: 80e6,
        oi: 60e6,
        activeIndicators: {
          vwap30d: 150.0, // Testing 30D VWAP support (+0.67%)
          avwapMonth: 150.2, // Testing immature monthly AVWAP (+0.53%)
          monthAnchorMs,
        },
        now,
      });
      expect(opp.archetype).toBe(ARCHETYPES.VWAP_SUPPORT);
      // 30D VWAP strictly takes precedence over immature monthly AVWAP
      expect(opp.supportResistanceLevel).toBe(150.0);
      expect(opp.triggerTag).toContain('Raw 30D support');
    });

    it('permits mature Monthly AVWAP (>= 5 days) to attain full structural monthly rank', () => {
      // Month started 10 days ago
      const monthAnchorMs = now - 10 * 86_400_000;
      const opp = classifyOpportunity({
        coin: 'SOL',
        currentPx: 151.0,
        change24h: 0.5,
        dayNtlVlm: 80e6,
        oi: 60e6,
        activeIndicators: {
          vwap30d: 150.0,
          avwapMonth: 150.2, // Testing mature monthly AVWAP
          monthAnchorMs,
        },
        now,
      });
      expect(opp.archetype).toBe(ARCHETYPES.VWAP_SUPPORT);
      expect(opp.supportResistanceLevel).toBe(150.2);
      expect(opp.triggerTag).toBe('AVWAP Mo support');
    });
  });

  describe('Resistance and Support Proximity Ranking & Rejection Proximity Gates', () => {
    it('selects closer overhead resistance (90D VWAP) over distant resistance (AVWAP High) when both qualify', () => {
      // BTC scenario from live audit: currentPx = 77,866
      // 90D VWAP = 78,438 (-0.73% overhead)
      // Anchor High AVWAP = 79,372 (-1.90% overhead)
      // 30D VWAP = 81,375, 7D VWAP = 78,562 (7D < 30D macro bear structure)
      const opp = classifyOpportunity({
        coin: 'BTC',
        currentPx: 77866,
        change24h: 1.4,
        dayNtlVlm: 2.13e9,
        oi: 3.25e9,
        activeIndicators: {
          vwap90d: 78438,
          avwapHigh: 79372,
          avwapHighBars: 2359,
          avwapLow: 87431,
          vwap7d: 78562,
          vwap30d: 81375,
          avwapMonth: 77470,
          avwapWeek: 77383,
          avwapYear: 73427,
        },
        now,
      });

      expect(opp.archetype).toBe(ARCHETYPES.VWAP_RESIST);
      // Closer 90D VWAP takes priority over further Anchor High
      expect(opp.supportResistanceLevel).toBe(78438);
      expect(opp.triggerTag).toBe('Raw 90D resist');
      expect(opp.tacticalGuidance).toContain('90D Quarterly VWAP resistance ($78438)');
    });

    it('does not confirm VWAP_RESIST rejection into EARLY_CONFIRM if candle high never came close to resistance', () => {
      // Resistance is at 78,438.
      // Current price 77,866. Candle high reached 78,000 (0.56% below resistance, high < 78438 * 0.995 = 78045.8).
      const stage = classifySignalStage({
        coin: 'BTC',
        archetype: ARCHETYPES.VWAP_RESIST,
        setupDirection: 'short',
        setupEvidence: { kind: 'candle-levels' },
        currentPx: 77866,
        activeVwapResistLevel: 78438,
        activeCandle: { open: 77900, close: 77700, high: 78000, low: 77600 },
      });

      // Must NOT be EARLY_CONFIRM because the candle never tested resistance within 50 bps
      expect(stage.isConfirmed).toBe(false);
      expect(stage.stage).toBe(SIGNAL_STAGES.MID_DCA);
      expect(stage.reason).toContain('rejection unconfirmed');
    });

    it('confirms VWAP_RESIST rejection into EARLY_CONFIRM when candle high touches resistance and prints rejection', () => {
      // Resistance is at 78,438.
      // Candle high reaches 78,450 (tested resistance), closes at 77,866 (bearish reaction).
      const stage = classifySignalStage({
        coin: 'BTC',
        archetype: ARCHETYPES.VWAP_RESIST,
        setupDirection: 'short',
        setupEvidence: { kind: 'candle-levels' },
        currentPx: 77866,
        activeVwapResistLevel: 78438,
        activeCandle: { open: 78350, close: 77866, high: 78450, low: 77800 },
      });

      expect(stage.isConfirmed).toBe(true);
      expect(stage.stage).toBe(SIGNAL_STAGES.EARLY_CONFIRM);
      expect(stage.reason).toContain('bearish reaction candle printed off');
      // Invalidation bounded between 1% and 5% above resistance
      expect(stage.invalidationPrice).toBeGreaterThan(78438);
      expect(stage.invalidationPrice).toBeLessThanOrEqual(78438 * 1.05);
      expect(stage.invalidationPrice).toBeGreaterThanOrEqual(78438 * 1.01);
    });

    it('bounds macro cycle anchor lookback to rolling 365 days (2,190 bars) to avoid ancient inverted anchors', () => {
      // Generate 2,500 4H bars.
      // Bar 100 has an ancient extreme low of 10.0 (over 400 days ago, outside 2,190 lookback).
      // Bar 2,200 has an anchor high of 100.0.
      // Bar 2,300 has a recent low of 50.0 within the 365-day window.
      const bars = [];
      const barMs = 4 * 3600 * 1000;
      for (let i = 0; i < 2500; i++) {
        const t = now - (2500 - i) * barMs;
        let p = 70.0;
        if (i === 100) p = 10.0; // Ancient low outside 2,190 bars
        if (i === 2200) p = 100.0; // Cycle peak
        if (i === 2300) p = 50.0; // Rolling 365-day low
        bars.push({ t, o: p, h: p * 1.01, l: p * 0.99, c: p, v: 1000 });
      }

      const avwaps = computeAnchoredVwaps(bars, now);
      // The low anchor must be the rolling 365-day low (49.5), NOT the ancient low (9.9) from 2,400 bars ago
      expect(avwaps.lowPrice).toBe(49.5);
      expect(avwaps.lowPrice).toBeGreaterThan(10);
      expect(avwaps.highPrice).toBe(101.0);
      expect(avwaps.lowBars).toBeLessThanOrEqual(2190);
      expect(avwaps.highBars).toBeLessThanOrEqual(2190);
      expect(avwaps.avwapHigh).toBeGreaterThan(0);
      expect(avwaps.avwapLow).toBeGreaterThan(0);
    });

    it('bounds computeAnchoredVwaps even with incremental memo to rolling 365 days', () => {
      const bars = [];
      const barMs = 4 * 3600 * 1000;
      for (let i = 0; i < 2500; i++) {
        const t = now - (2500 - i) * barMs;
        let p = 70.0;
        if (i === 100) p = 10.0; // Ancient low outside 2,190 bars
        if (i === 2200) p = 100.0; // Cycle peak
        if (i === 2300) p = 50.0; // Rolling 365-day low
        bars.push({ t, o: p, h: p * 1.01, l: p * 0.99, c: p, v: 1000 });
      }

      const memo = {};
      const avwapsMemo = computeAnchoredVwaps(bars, now, memo);
      expect(avwapsMemo.lowPrice).toBe(49.5);
      expect(avwapsMemo.lowPrice).toBeGreaterThan(10);
      expect(avwapsMemo.highPrice).toBe(101.0);
      expect(avwapsMemo.lowBars).toBeLessThanOrEqual(2190);
    });

    it('prioritizes higher-tier overhead resistance over lower-tier immature monthly support when trapped below 7D and 30D VWAP', () => {
      // BTC screenshot scenario:
      // Price = 77,756
      // Overhead: 90D VWAP = 78,438 (+0.87% overhead, tier 3)
      // Overhead: 7D VWAP = 78,562 (+1.03% overhead, tier 6)
      // Overhead: 30D VWAP = 81,375 (+4.45% overhead)
      // Underlying: Immature Monthly AVWAP (2.5 days old) = 77,478 (0.36% below, tier 5)
      // Month anchor 2.5 days ago (< 5 days)
      const monthAnchorMs = now - 2.5 * 86_400_000;
      const opp = classifyOpportunity({
        coin: 'BTC',
        currentPx: 77756,
        change24h: 0.8,
        dayNtlVlm: 2.13e9,
        oi: 3.25e9,
        activeIndicators: {
          vwap90d: 78438,
          vwap7d: 78562,
          vwap30d: 81375,
          avwapHigh: 79372,
          avwapMonth: 77478,
          monthAnchorMs,
        },
        now,
      });

      // Must NOT be VWAP_SUPPORT (LONG) based on a 2.5-day-old Monthly AVWAP when trapped below 7D and 30D!
      // In a bear structure below 7D and 30D VWAP, higher-tier overhead resistance (90D VWAP) takes precedence!
      expect(opp.archetype).toBe(ARCHETYPES.VWAP_RESIST);
      expect(opp.supportResistanceLevel).toBe(78438);
      expect(opp.triggerTag).toBe('Raw 90D resist');
    });
  });
});
