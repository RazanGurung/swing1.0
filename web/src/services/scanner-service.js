/**
 * Scanner Service - Multi-factor market opportunity scoring and ranking engine.
 *
 * Evaluates all Hyperliquid and HIP-3 assets against 6 core quantitative factors:
 *   1. Overextension: Price displacement from 24h baseline / mean.
 *   2. Liquidation: Rolling 3m/15m/60m liquidation cascade volume, burst density, and directional asymmetry.
 *   3. Volume: 24h turnover velocity relative to open interest and cohort median.
 *   4. Funding Stress: Extreme hourly funding rates signaling crowded / squeeze positioning.
 *   5. VWAP Band Distance: Deviation and standard deviation band ratio relative to volume-weighted fair value.
 *   6. Dominant Catalyst Confluence: Combines peak factor intensity with weighted composite.
 *
 * Reuses market snapshots and streams, with bounded background 4h history hydration.
 */

import { coinToTabId } from '../utils/helpers.js';
import { fmtPrice, fmtVol } from '../utils/format.js';
import { rvwapSourceCache, rvwapSourceMetaCache, candleCache } from '../state/store.js';

import { normalizeWhalePositionGrowth } from './whale-position-growth.js';
import { sourceEligibility, validCandle, SCANNER_REVISION } from './scanner-source-policy.js';
import newsPolicy from './scanner-news-policy.json' with { type: 'json' };

const volumeProfileScannerCache = new Map();
const candleSignatureCache = new Map();
let candleSignatureRevision = 0;

export const LETTER_GRADES = Object.freeze({
  A_PLUS: 'A+', // Very high opportunity intensity (>= 90)
  A: 'A',       // High opportunity intensity (78 - 89)
  B: 'B',       // Tactical Opportunity (60 - 77): Standard trend / mean reversion
  C: 'C',       // Watchlist / Speculative (45 - 59): Early developing pattern
  D: 'D',       // Neutral / Developing (< 45)
});

export function computeLetterGrade(score) {
  const s = Number(score) || 0;
  if (s >= 90) return LETTER_GRADES.A_PLUS;
  if (s >= 78) return LETTER_GRADES.A;
  if (s >= 60) return LETTER_GRADES.B;
  if (s >= 45) return LETTER_GRADES.C;
  return LETTER_GRADES.D;
}

export const ARCHETYPES = Object.freeze({
  BOTTOM_REV: 'BOTTOM REV', // Bullish reversal bounce off macro/all-time lows
  RECOVERY_RALLY: 'RECOVERY RALLY', // Low macro range, but already extended above its recent base
  TOP_PULLBACK: 'TOP PULLBACK', // Sharp fall from upper range without a verified level break
  TOP_BREAKDOWN: 'TOP BREAKDOWN', // Sharp fall from upper range below available reference levels
  CLIMAX_TOP: 'CLIMAX TOP',
  CLIMAX_BOTTOM: 'CLIMAX BOTTOM',
  CLIMAX_LONG: 'CLIMAX TOP', // Backward compatibility alias
  CLIMAX_SHORT: 'CLIMAX BOTTOM', // Backward compatibility alias
  VWAP_RESIST: 'VWAP RESIST',
  VWAP_SUPPORT: 'VWAP SUPPORT',
  BREAKOUT_LONG: 'BREAKOUT LONG',
  BREAKDOWN_SHORT: 'BREAKDOWN SHORT',
  MOMENTUM_LONG: 'MOMENTUM LONG',
  MOMENTUM_SHORT: 'MOMENTUM SHORT',
  LIQ_FLUSH: 'LIQ FLUSH',
  SHORT_SQUEEZE: 'SHORT SQUEEZE',
  LONG_SQUEEZE: 'LONG SQUEEZE',
  VOL_SPIKE: 'VOL SPIKE',
  EXTENDED: 'EXTENDED',
  MISPRICING_ARB: 'MISPRICING ARB',
  ABSORPTION_LONG: 'ABSORPTION LONG', // Bullish limit order flow absorption
  ABSORPTION_SHORT: 'ABSORPTION SHORT', // Bearish limit order flow absorption / distribution
  CVD_LONG: 'CVD LONG', // OHLCV oscillator or weekly CVD candidate, without absorption evidence
  CVD_SHORT: 'CVD SHORT',
  LIQ_MAGNET: 'LIQ MAGNET', // Magnet sweep into dense liquidation pool
  LIQUIDITY_MAGNET: 'LIQ MAGNET', // Semantic alias
  LIQ_SWEEP_REV: 'LIQ SWEEP REV', // Resting liquidation pool swept with sharp rejection
  VP_VAH_BREAK: 'VP VAH BREAK', // Volume Profile VAH expansion breakout
  VP_VAL_BREAK: 'VP VAL BREAK', // Volume Profile VAL distribution breakdown
  VP_RANGE_FADE: 'VP RANGE FADE', // Testing VAH or VAL edge with absorption/fade
  VOL_SQUEEZE: 'VOL SQUEEZE', // Extreme volatility / band compression before breakout
  HIGH_TURNOVER: 'HIGH TURNOVER', // High turnover with a small net daily move; contraction unproven
  WHALE_ACCUMULATION: 'WHALE ACCUMULATION', // Large public-trade buy dominance
  WHALE_DISTRIBUTION: 'WHALE DISTRIBUTION', // Large public-trade sell dominance
  WATCH: 'WATCH',
});

export const SIGNAL_STAGES = Object.freeze({
  EARLY_DCA: 'EARLY_DCA',         // Acute statistical dislocation / knife-catching; scale-in tranche 1
  MID_DCA: 'MID_DCA',             // Decelerating extension / testing level on pullback; scale-in tranche 2
  LATE_DCA: 'LATE_DCA',           // Base formation / absorption in progress; scale-in tranche 3
  EARLY_CONFIRM: 'EARLY_CONFIRM', // First structural pivot defended (sweep, absorption, reversal candle)
  MID_CONFIRM: 'MID_CONFIRM',     // Standard confirmed breakout/breakdown with volume expansion
  LATE_CONFIRM: 'LATE_CONFIRM',   // Mature trend continuation with multi-horizon stack confluence
  NEUTRAL_WATCH: 'NEUTRAL_WATCH', // Neutral developing structure, compression, or contested/conflicting evidence
  // Backward-compatibility aliases
  CONFIRMED: 'MID_CONFIRM',
});

const THREE_MIN_MS = 3 * 60 * 1000;
const FIFTEEN_MIN_MS = 15 * 60 * 1000;
const SIXTY_MIN_MS = 60 * 60 * 1000;
const FOUR_HOURS_MS = 4 * SIXTY_MIN_MS;
const MAX_CVD_AGE_AFTER_CLOSE_MS = 3 * SIXTY_MIN_MS;
const MAX_MISPRICING_AGE_MS = 60_000;
export const FUNDING_STRESS_DISPLAY_MIN_SCORE = 30;
export const VWAP_DEADBAND_PCT = 0.10; // Schmitt-trigger deadband (±10 bps) prevents tick-level flip-flop across levels
const CLOSED_MISPRICING_STATES = new Set(['overnight', 'weekend', 'holiday', 'intermission', 'maintenance']);

function finiteNumber(value, fallback = 0) {
  const number = Number(value);
  return Number.isFinite(number) ? number : fallback;
}

function eventTimeMs(value, now) {
  // Preserve millisecond clocks used by deterministic simulations.
  return now < 100_000_000_000 ? finiteNumber(value) : normalizeMarkerTime(value);
}

function freshEntry(entry, now, maxAge, timeValue = entry?.newestTimeMs ?? entry?.timestamp ?? entry?.time) {
  const time = eventTimeMs(timeValue, now);
  return time > 0 && now - time >= -60_000 && now - time <= maxAge ? entry : null;
}

function freshCopilotSignal(signal, now) {
  if (!signal) return null;
  const time = eventTimeMs(signal.timestamp ?? signal.time, now);
  if (!(time > 0 && now - time >= -60_000)) return null;
  const age = now - time;
  if (age <= 180_000) return signal;
  if (age <= 600_000) {
    // Smooth half-life decay between 3m and 10m to prevent discrete 12-point step-function score jumps on background tabs
    const decayFactor = Math.exp(-(age - 180_000) / 120_000);
    const rawConv = finiteNumber(signal.conviction, 0);
    return {
      ...signal,
      conviction: Math.max(0, rawConv * decayFactor),
      isDecayingCache: true,
    };
  }
  return null;
}

function normalizeMarkerTime(value) {
  if (typeof value === 'string' && !/^\d+(?:\.\d+)?$/.test(value.trim())) {
    const parsed = Date.parse(value);
    return Number.isFinite(parsed) ? parsed : 0;
  }
  const time = Number(value);
  if (!Number.isFinite(time) || time <= 0) return 0;
  return time < 100_000_000_000 ? time * 1000 : time;
}

export function getFreshCvdValue(entry, now) {
  if (typeof entry === 'number') return Number.isFinite(entry) && Math.abs(entry) <= 1 ? entry : null;
  if (!entry || entry.finalized === false || entry.value === null || entry.value === undefined) return null;
  const value = Number(entry.value);
  const barTime = normalizeMarkerTime(entry.barTime);
  const currentTime = Number(now);
  const nowMs = currentTime > 0 && currentTime < 100_000_000_000 ? currentTime * 1000 : currentTime;
  if (!Number.isFinite(value) || Math.abs(value) > 1 || !barTime || !Number.isFinite(nowMs)) return null;
  const closedAt = barTime + SIXTY_MIN_MS;
  const ageAfterClose = nowMs - closedAt;
  if (ageAfterClose < -60_000 || ageAfterClose > MAX_CVD_AGE_AFTER_CLOSE_MS) return null;
  return value;
}

function resolveScoreDataReadiness({ cvdData, vwap7d, vwap30d, vwap90d, vpData, ath, atl, candleContextReady = null }) {
  const missingInputs = [];
  if (cvdData?.cvdValue === null || cvdData?.cvdValue === undefined) missingInputs.push('fresh CVD');
  if (![vwap7d, vwap30d, vwap90d].every((value) => Number.isFinite(Number(value)) && Number(value) > 0)) {
    missingInputs.push('7D/30D/90D VWAP');
  }
  if (![vpData?.poc, vpData?.vah, vpData?.val].every((value) => Number.isFinite(Number(value)) && Number(value) > 0)) {
    missingInputs.push('volume profile');
  }
  if (!(Number.isFinite(Number(ath)) && Number(ath) > 0 && Number.isFinite(Number(atl)) && Number(atl) > 0 && Number(ath) >= Number(atl))) {
    missingInputs.push('ATH/ATL range');
  }
  if (candleContextReady === false) missingInputs.push('recent closed 4h candle');

  return {
    status: missingInputs.length ? 'provisional' : 'ready',
    isProvisional: missingInputs.length > 0,
    availableInputs: (candleContextReady === null ? 4 : 5) - missingInputs.length,
    requiredInputs: candleContextReady === null ? 4 : 5,
    missingInputs,
  };
}

function resolveLatestWhaleMarker(trades, now) {
  let latestTradeMarker = null;
  let latestTradeTime = 0;
  if (Array.isArray(trades)) {
    for (const trade of trades) {
      const price = Number(trade?.px ?? trade?.price) || 0;
      if (!Number.isFinite(price) || price <= 0) continue;
      const timeValue = trade?.time ?? trade?.timestamp ?? trade?.T;
      const time = eventTimeMs(timeValue, now);
      const notional = finiteNumber(trade?.value ?? trade?.notional);
      if (notional < 100_000 || !freshEntry(trade, now, SIXTY_MIN_MS, timeValue)) continue;
      if (!latestTradeMarker || time > latestTradeTime) {
        const side = String(trade?.side || '').toLowerCase();
        const recognizedSide = ['a', 's', 'sell', 'b', 'buy'].includes(side);
        if (!recognizedSide && typeof trade?.isBuy !== 'boolean') continue;
        latestTradeMarker = {
          price,
          isBuy: recognizedSide ? side === 'b' || side === 'buy' : trade.isBuy,
          time: timeValue,
          value: notional,
          notional,
        };
        latestTradeTime = time;
      }
    }
  }

  return latestTradeMarker;
}

/**
 * Computes the overextension sub-score [0, 100].
 * Normalized via hyperbolic tangent: |change24h| of 10% yields ~76, 15% yields ~90.
 */
export function computeExtScore(change24h) {
  const absChange = Math.abs(Number(change24h) || 0);
  if (absChange <= 0) return 0;
  return Math.min(100, Math.round(100 * Math.tanh(absChange / 10)));
}

/**
 * Computes the liquidation sub-score [0, 100], burst density, and directional asymmetry.
 * Case-insensitive parsing supports Bybit ('Sell'/'Buy'), QuickNode ('A'/'B'), and lower-case feeds.
 */
export function computeLiqScore(liquidations = [], dayNtlVlm = 0, now = Date.now()) {
  const rows = Array.isArray(liquidations) ? liquidations : [];
  if (rows.length === 0) {
    return { score: 0, val3m: 0, val15m: 0, totalVal: 0, dominantSide: 'none', longVal: 0, shortVal: 0, maxSingleVal: 0 };
  }

  let val3m = 0;
  let val15m = 0;
  let totalVal = 0;
  let longVal = 0;
  let shortVal = 0;
  let maxSingleVal = 0;

  for (const item of rows) {
    if (!item) continue;
    const t = eventTimeMs(item.time, now);
    const val = Number(item.value) || (Number(item.sz) * Number(item.px)) || 0;
    if (!Number.isFinite(val) || val <= 0 || t <= 0) continue;

    const age = now - t;
    if (age >= -60000 && age <= SIXTY_MIN_MS) {
      totalVal += val;
      if (val > maxSingleVal) maxSingleVal = val;

      const s = String(item.side || '').toUpperCase();
      // 'SELL', 'S', 'A' = forced sell = liquidated long position
      // 'BUY', 'B' = forced buy = liquidated short position
      const isLongLiq = s === 'SELL' || s === 'S' || s === 'A';
      const isShortLiq = s === 'BUY' || s === 'B';

      if (isLongLiq) {
        longVal += val;
      } else if (isShortLiq) {
        shortVal += val;
      }

      if (age <= FIFTEEN_MIN_MS) {
        val15m += val;
      }
      if (age <= THREE_MIN_MS) {
        val3m += val;
      }
    }
  }

  if (totalVal <= 0) {
    return { score: 0, val3m: 0, val15m: 0, totalVal: 0, dominantSide: 'none', longVal: 0, shortVal: 0, maxSingleVal: 0 };
  }

  // Baseline 15-minute expected volume for this coin
  const expectedVol15m = Math.max(10000, (Number(dayNtlVlm) || 0) / 96);
  const liqRatio = (val15m > 0 ? val15m : totalVal * 0.25) / expectedVol15m;
  const absNotionalBonus = Math.min(40, (totalVal / 500000) * 20);

  // Ultra-fresh sub-3m burst multiplier (active cascade happening right now)
  const burstBonus = val3m > 0 ? Math.min(25, (val3m / 200000) * 20) : 0;
  // Single massive whale liquidation bonus
  const whaleBonus = maxSingleVal >= 100000 ? Math.min(20, (maxSingleVal / 500000) * 20) : 0;

  const baseScore = Math.min(100, 100 * Math.tanh(liqRatio / 1.5)) * 0.65 + absNotionalBonus * 0.55;
  const score = Math.min(100, Math.round(baseScore + burstBonus + whaleBonus));

  const dominantSide = longVal > shortVal * 1.2
    ? 'longs'
    : (shortVal > longVal * 1.2 ? 'shorts' : 'balanced');

  return {
    score,
    val3m,
    val15m,
    totalVal,
    dominantSide,
    longVal,
    shortVal,
    maxSingleVal,
  };
}

/**
 * Computes volume turnover velocity sub-score [0, 100].
 * Ratio of 24h volume to open interest (turnover).
 * Guards against zero/missing OI falsely inflating turnover.
 */
export function computeVolScore(dayNtlVlm = 0, oi = 0) {
  const vol = Number(dayNtlVlm) || 0;
  const restingOi = Number(oi) || 0;
  if (vol <= 0) return 0;

  const hasValidOi = restingOi >= 500_000;
  const turnover = hasValidOi ? (vol / restingOi) : 0;
  const absVolBonus = Math.min(45, (vol / 50_000_000) * 35);
  const turnoverScore = hasValidOi ? Math.min(100, 100 * Math.tanh(turnover / 4.0)) : 0;

  return Math.min(100, Math.round((hasValidOi ? turnoverScore * 0.7 : 0) + absVolBonus * (hasValidOi ? 0.75 : 1.4)));
}

/**
 * Computes funding stress sub-score [0, 100].
 * Hourly funding of ±0.03% (~262% annualized) yields ~76, ±0.05% yields ~90.
 */
export function computeFundScore(funding = 0) {
  const absFund = Math.abs(Number(funding) || 0);
  if (absFund <= 0) return 0;
  return Math.min(100, Math.round(100 * Math.tanh(absFund / 0.03)));
}

/**
 * Computes VWAP and band distance metrics [0, 100].
 * Supports explicit VWAP/bands (from vwapData or indicator) and
 * heuristic 24h price baseline from (P_open + 2*P_current)/3.
 */
export function computeVwapMetrics({
  currentPx = 0,
  markPx = 0,
  change24h = 0,
  vwap = null,
  vwapBands = null,
} = {}) {
  const px = Number(currentPx) || Number(markPx) || 0;
  if (px <= 0) {
    return { score: 0, vwap: 0, distPct: 0, bandRatio: 0, isBreach: false, isOverbought: false, isOversold: false };
  }

  // 1. Resolve VWAP benchmark (explicit or estimated 24h baseline)
  const hasExplicitVwap = Number.isFinite(Number(vwap)) && Number(vwap) > 0;
  let resolvedVwap = Number(vwap);
  if (!hasExplicitVwap) {
    const chg = Number(change24h) || 0;
    const denom = 1 + chg / 100;
    // change24h describes px after the universe reprices it to the latest mid.
    // Pair it with that same price, never an older snapshot mark.
    const openPx = denom > 1e-6 ? px / denom : px;
    // Typical intraday price weighting (open + 2*current)/3
    resolvedVwap = (openPx + 2 * px) / 3;
  }

  if (!Number.isFinite(resolvedVwap) || resolvedVwap <= 0) {
    return { score: 0, vwap: px, distPct: 0, bandRatio: 0, isBreach: false, isOverbought: false, isOversold: false };
  }

  const distPct = ((px - resolvedVwap) / resolvedVwap) * 100;

  // 2. Resolve Band Width (explicit standard deviation or estimated volatility)
  let bandRatio = 0;
  const upperOuter = Number(vwapBands?.upperOuter);
  const lowerOuter = Number(vwapBands?.lowerOuter);

  if (Number.isFinite(upperOuter) && Number.isFinite(lowerOuter) && upperOuter > resolvedVwap && lowerOuter < resolvedVwap) {
    // Explicit bands available
    if (px >= resolvedVwap) {
      bandRatio = (px - resolvedVwap) / (upperOuter - resolvedVwap);
    } else {
      bandRatio = (resolvedVwap - px) / (resolvedVwap - lowerOuter);
    }
  } else {
    // Monotonic, symmetric estimated outer band width without self-canceling 24h change
    const chg = Math.abs(Number(change24h) || 0);
    const effectiveDistPct = hasExplicitVwap ? Math.abs(distPct) : chg / 3;
    const estBandWidthPct = Math.max(2.0, 1.5 + 0.15 * chg);
    bandRatio = effectiveDistPct / estBandWidthPct;
  }

  const isBreach = bandRatio >= 1.0;
  // Normalized sub-score [0, 100]: bandRatio of 1.0 (at outer band) yields ~68, 1.5 yields ~85
  const score = Math.min(100, Math.round(100 * Math.tanh(bandRatio / 1.2)));

  const isOverbought = distPct > 0 && (distPct >= 1.0 || bandRatio >= 0.5);
  const isOversold = distPct < 0 && (distPct <= -1.0 || bandRatio >= 0.5);

  return {
    score,
    vwap: resolvedVwap,
    distPct,
    bandRatio,
    isBreach,
    isOverbought,
    isOversold,
  };
}

/**
 * Computes CVD distance intensity [0, 100] and reversal hypotheses.
 * cvdValue: normalized oscillator value in [-1.0, 1.0] from backend (/api/cvd-scan) or chart state.
 */
export function computeCvdScore(cvdValue = null, change24h = 0, weeklyCvd = null, now = Date.now()) {
  const hasOscillator = cvdValue !== null && cvdValue !== undefined && cvdValue !== '';
  let v = null;
  if (hasOscillator) {
    const parsed = Number(cvdValue);
    if (Number.isFinite(parsed) && Math.abs(parsed) <= 1) {
      v = parsed;
    }
  }

  const isWeeklyBull = weeklyCvd?.isBullDiv === true;
  const isWeeklyBear = weeklyCvd?.isBearDiv === true;

  if (v === null && !weeklyCvd) {
    return {
      score: 0,
      cvdValue: null,
      isBullishDiv: false,
      isBearishDiv: false,
      isExtreme: false,
      isExtremeFloor: false,
      isExtremeCeiling: false,
      isLateWeek: false,
      isConfluenceCounterLong: false,
      isConfluenceCounterShort: false,
      weeklyCvd: null,
      isWeeklyBullDiv: false,
      isWeeklyBearDiv: false,
      weeklyTrend: 'neutral',
    };
  }

  const absVal = v !== null ? Math.abs(v) : 0;
  const isExtreme = absVal >= 0.80;
  const isExtremeFloor = v !== null && v <= -0.80;
  const isExtremeCeiling = v !== null && v >= 0.80;

  const nowMs = Number(now) || 0;
  const elapsedFraction = Number.isFinite(Number(weeklyCvd?.elapsedFraction))
    ? Number(weeklyCvd.elapsedFraction)
    : (weeklyCvd?.weekStartMs && nowMs > weeklyCvd.weekStartMs
      ? Math.min(1.0, (nowMs - weeklyCvd.weekStartMs) / (7 * 24 * 3600 * 1000))
      : 0);
  const isLateWeek = Boolean(weeklyCvd?.isLateWeek ?? (elapsedFraction >= 0.55));
  const isConfluenceCounterLong = Boolean(isWeeklyBull && isLateWeek && isExtremeFloor);
  const isConfluenceCounterShort = Boolean(isWeeklyBear && isLateWeek && isExtremeCeiling);

  // Distance hypothesis: price flat/down while price-minus-scaled-CVD is positive.
  // OR direct extreme lower floor exhaustion (severe discount relative to volume delta)
  // OR weekly CVD bullish divergence (price lower WoW while weekly CVD positive/accumulating)
  const isBullishDiv = (change24h <= 1.0 && v !== null && v >= 0.35) || isExtremeFloor || isWeeklyBull;
  // Distance hypothesis: price up while price-minus-scaled-CVD is negative.
  // OR direct extreme upper ceiling exhaustion (severe premium relative to volume delta)
  // OR weekly CVD bearish divergence (price higher WoW while weekly CVD negative/deteriorating)
  const isBearishDiv = (change24h >= 2.0 && v !== null && v <= -0.35) || isExtremeCeiling || isWeeklyBear;

  let baseScore = v !== null ? Math.min(100, Math.round(100 * Math.tanh(absVal / 0.65))) : 0;
  if (isConfluenceCounterLong || isConfluenceCounterShort) {
    baseScore = Math.max(baseScore, 95);
  } else if (isExtreme) {
    baseScore = Math.max(baseScore, Math.min(98, Math.round(85 + 13 * ((absVal - 0.80) / 0.20))));
  } else if (isWeeklyBull || isWeeklyBear || isBullishDiv || isBearishDiv) {
    baseScore = Math.max(baseScore, 75);
  }

  return {
    score: baseScore,
    cvdValue: v,
    isBullishDiv,
    isBearishDiv,
    isExtreme,
    isExtremeFloor,
    isExtremeCeiling,
    isLateWeek,
    isConfluenceCounterLong,
    isConfluenceCounterShort,
    weeklyCvd: weeklyCvd || null,
    isWeeklyBullDiv: isWeeklyBull,
    isWeeklyBearDiv: isWeeklyBear,
    weeklyTrend: weeklyCvd?.trend || 'neutral',
  };
}

/**
 * Computes whale trade flow sub-score [0, 100] and accumulation/distribution state.
 * Evaluates rolling public-trade whale volume and on-chart graded prints.
 */
export function computeWhaleFlowScore({
  coin = '',
  now = Date.now(),
  flowEntry = null,
  whaleFlowEntry = null,
  activeWhaleMarker = null,
} = {}) {
  const rawMarker = activeWhaleMarker;
  const marker = rawMarker && Number.isFinite(Number(rawMarker.price)) && Number(rawMarker.price) > 0
    && (finiteNumber(rawMarker.notional ?? rawMarker.value) >= 100_000 || [1, 2, 3].includes(Number(rawMarker.grade)))
    && typeof rawMarker.isBuy === 'boolean' ? rawMarker : null;
  const whaleBuy = Math.max(0, finiteNumber(whaleFlowEntry?.buyVol ?? flowEntry?.whaleBuyVol));
  const whaleSell = Math.max(0, finiteNumber(whaleFlowEntry?.sellVol ?? flowEntry?.whaleSellVol));
  const totalWhale = whaleBuy + whaleSell;

  let score = 0;
  let dominantSide = 'balanced';
  let flowSide = 'balanced';
  let whaleImbalance = 0;

  if (totalWhale > 0) {
    whaleImbalance = (whaleBuy - whaleSell) / totalWhale;
    if (whaleBuy > whaleSell * 1.25) flowSide = 'buyers';
    else if (whaleSell > whaleBuy * 1.25) flowSide = 'sellers';
    dominantSide = flowSide;

    // Volume magnitude score
    const volMag = Math.min(50, Math.round((totalWhale / 2_000_000) * 40));
    const imbScore = Math.round(50 * Math.abs(whaleImbalance));
    score = Math.min(100, volMag + imbScore);
  }
  const generalBuy = Math.max(0, finiteNumber(flowEntry?.buyVol));
  const generalSell = Math.max(0, finiteNumber(flowEntry?.sellVol));
  const generalFlow = { buyVol: generalBuy, sellVol: generalSell,
    sampleCount: Math.max(0, finiteNumber(flowEntry?.sampleCount)),
    sampleCapacity: Math.max(0, finiteNumber(flowEntry?.sampleCapacity)),
    oldestTimeMs: Math.max(0, finiteNumber(flowEntry?.oldestTimeMs)),
    newestTimeMs: Math.max(0, finiteNumber(flowEntry?.newestTimeMs)),
    side: generalBuy > generalSell * 1.25 ? 'buyers' : generalSell > generalBuy * 1.25 ? 'sellers' : 'balanced' };

  const flowScore = score;
  let markerScore = 0;
  let evidenceSource = flowSide === 'balanced' ? 'none' : 'whale-flow';
  let directionalNotional = flowSide === 'buyers' ? whaleBuy : flowSide === 'sellers' ? whaleSell : 0;
  // A print can supply its own direction and score, never borrow the opposing
  // flow's intensity. Directional aggregate flow takes precedence over prints.
  if (marker && marker.price > 0) {
    const notional = Number(marker.notional ?? marker.value) || 0;
    const grade = Number(marker.grade || (notional >= 1_000_000 ? 3 : notional >= 250_000 ? 2 : 1));
    const gradeScore = grade === 3 ? 85 : (grade === 2 ? 70 : 55);
    markerScore = gradeScore;
    const markerSide = marker.isBuy ? 'buyers' : 'sellers';
    if (flowSide === 'balanced') {
      score = gradeScore;
      dominantSide = markerSide;
      evidenceSource = 'print';
      directionalNotional = notional;
    } else if (flowSide === markerSide && gradeScore > score) {
      score = gradeScore;
      evidenceSource = 'print';
      directionalNotional = notional;
    }

  }

  return {
    score,
    flowScore,
    ...(whaleFlowEntry?.positionGrowth ? { positionGrowth: normalizeWhalePositionGrowth(whaleFlowEntry.positionGrowth, now, coin) } : {}),
    generalFlow,
    markerScore,
    evidenceSource,
    directionalNotional,
    totalWhale,
    whaleBuy,
    whaleSell,
    dominantSide,
    flowSide,
    markerSide: marker ? (marker.isBuy ? 'buyers' : 'sellers') : 'none',
    hasConflict: Boolean(marker && flowSide !== 'balanced' && flowSide !== (marker.isBuy ? 'buyers' : 'sellers')),
    whaleImbalance,
    hasWhaleMarker: Boolean(marker),
  };
}

/**
 * Computes breaking market news & sentiment catalyst sub-score [0, 100].
 * Robustly parses epoch millisecond, numeric second, and ISO 8601 string dates.
 */
const marketNewsPattern = new RegExp(newsPolicy.marketPattern, 'i');
const retailNewsPattern = new RegExp(newsPolicy.retailPattern, 'i');
const fundamentalNewsPattern = new RegExp(newsPolicy.fundamentalPattern, 'i');

function relevantNewsTitle(title, coin) {
  if (!marketNewsPattern.test(title)) return false;
  if (retailNewsPattern.test(title) && !fundamentalNewsPattern.test(title)) return false;
  if (!coin) return true;
  const ticker = String(coin).replace(/^xyz:/i, '').toUpperCase();
  const aliases = newsPolicy.aliases[ticker] || [];
  const text = ` ${title.toLowerCase().replace(/[^a-z0-9]+/g, ' ')} `;
  return aliases.some(alias => text.includes(` ${alias.toLowerCase().replace(/[^a-z0-9]+/g, ' ')} `))
    || (ticker.length >= 2 && new RegExp(`\\b${ticker.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`).test(title));
}

function newsTimeMs(item, now) {
  const raw = item?.publishedAt || item?.time || item?.ingestedAt || 0;
  const number = Number(raw);
  if (Number.isFinite(number) && number > 0) return now > 100_000_000_000 && number < 100_000_000_000 ? number * 1000 : number;
  const parsed = Date.parse(String(raw));
  return Number.isFinite(parsed) ? parsed : 0;
}

export function computeNewsScore(newsItems = [], now = Date.now(), coin = '') {
  const items = Array.isArray(newsItems) ? [...newsItems].sort((a, b) => newsTimeMs(b, now) - newsTimeMs(a, now)) : [];
  if (items.length === 0) {
    return { score: 0, count: 0, latestTitle: '', dominantSentiment: 'neutral', sentimentConfidence: 0, excludedCount: 0, duplicateCount: 0 };
  }

  let countRecent = 0;
  let posCount = 0;
  let negCount = 0;
  let latestTitle = '';
  let latestTime = 0;
  let excludedCount = 0;
  let duplicateCount = 0;
  const seenTitles = new Set();

  const SIX_HOURS_MS = 6 * 60 * 60 * 1000;
  const TWO_HOURS_MS = 2 * 60 * 60 * 1000;

  for (const item of items) {
    if (!item) continue;
    const t = newsTimeMs(item, now);
    const age = now - t;
    if (t > 0 && age >= -60000 && age <= SIX_HOURS_MS) {
      const title = String(item.title || item.headline || '');
      if (!relevantNewsTitle(title, coin)) { excludedCount++; continue; }
      const key = title.toLowerCase().replace(/\s(?:-|\|)\s[^|]+$/, '').replace(/[^a-z0-9]+/g, ' ').trim();
      if (seenTitles.has(key)) { duplicateCount++; continue; }
      seenTitles.add(key);
      countRecent++;
      if (t > latestTime) {
        latestTime = t;
        latestTitle = String(item.title || item.headline || '');
      }
      const rawSentiment = item.sentiment;
      const numericSentiment = rawSentiment !== null && rawSentiment !== undefined && rawSentiment !== ''
        ? Number(rawSentiment)
        : NaN;
      if (Number.isFinite(numericSentiment)) {
        if (numericSentiment > 0.05) posCount++;
        else if (numericSentiment < -0.05) negCount++;
      } else {
        const sent = String(rawSentiment || '').toLowerCase();
        if (sent.includes('bull') || sent.includes('pos')) posCount++;
        else if (sent.includes('bear') || sent.includes('neg')) negCount++;
      }
    }
  }

  if (countRecent === 0) {
    return { score: 0, count: 0, latestTitle: '', dominantSentiment: 'neutral', sentimentConfidence: 0, excludedCount, duplicateCount };
  }

  const ageLatest = now - latestTime;
  const isFresh = ageLatest <= TWO_HOURS_MS;
  const baseScore = Math.min(80, countRecent * 25 + (isFresh ? 30 : 10));

  const dominantSentiment = posCount > negCount ? 'bullish' : (negCount > posCount ? 'bearish' : 'neutral');
  const sentimentConfidence = posCount + negCount > 0
    ? Math.abs(posCount - negCount) / (posCount + negCount)
    : 0;
  return {
    score: Math.min(100, baseScore),
    count: countRecent,
    latestTitle,
    dominantSentiment,
    sentimentConfidence,
    excludedCount,
    duplicateCount,
  };
}

/** Compare one day of closed 4h bars with four preceding days. */
export function computeCompressionMetrics(candles = [], now = Date.now()) {
  const unavailable = { status: 'unavailable', isCompressed: false, atrRatio: null, rangeRatio: null, sampleBars: 0 };
  const source = Array.isArray(candles) ? candles : [];
  if (source.length < 31) return unavailable;
  const isClosed = row => {
    const time = eventTimeMs(row?.t ?? row?.time, now);
    return time > 0 && time + FOUR_HOURS_MS <= now;
  };
  const tailSlice = source.length > 64 ? source.slice(-32).filter(isClosed) : null;
  const rows = (tailSlice && tailSlice.length >= 31 ? tailSlice : source.filter(isClosed)).slice(-31);
  if (rows.length < 31 || rows.some(row => !validCandle(row) || Number(row.v ?? row.volume) <= 0)) return unavailable;
  const times = rows.map(row => eventTimeMs(row.t ?? row.time, now));
  if (times.at(-1) !== Math.floor(now / FOUR_HOURS_MS) * FOUR_HOURS_MS - FOUR_HOURS_MS
    || times.some((time, i) => i > 0 && time - times[i - 1] !== FOUR_HOURS_MS)) return unavailable;
  const values = rows.map(row => ({ h: Number(row.h ?? row.high), l: Number(row.l ?? row.low), c: Number(row.c ?? row.close) }));
  const ranges = values.slice(1).map((row, i) => Math.max(row.h - row.l, Math.abs(row.h - values[i].c), Math.abs(row.l - values[i].c)) / values[i].c);
  const mean = values => values.reduce((sum, value) => sum + value, 0) / values.length;
  const width = block => (Math.max(...block.map(row => row.h)) - Math.min(...block.map(row => row.l))) / mean(block.map(row => row.c));
  const baselineAtr = mean(ranges.slice(0, 24));
  const recentAtr = mean(ranges.slice(-6));
  const baselineWidth = mean([0, 6, 12, 18].map(i => width(values.slice(i + 1, i + 7))));
  const recentWidth = width(values.slice(-6));
  if (baselineAtr <= 0 || baselineWidth <= 0) return unavailable;
  const atrRatio = recentAtr / baselineAtr;
  const rangeRatio = recentWidth / baselineWidth;
  return { status: 'measured', isCompressed: atrRatio <= 0.65 && rangeRatio <= 0.70
      && Math.max(...ranges.slice(-6)) <= baselineAtr * 1.25,
    atrRatio, rangeRatio, sampleBars: 30 };
}

/**
 * Computes Volume-Weighted Average Price (VWAP) and volume-weighted standard deviation (sigma)
 * from an array of candles over the specified lookback.
 */
export function computeVwapAndSigmaFromCandles(candles = [], lookbackBars = 180, memo = null) {
  const rows = Array.isArray(candles) ? candles : [];
  if (rows.length < 5) return null;
  const slice = rows.length <= lookbackBars ? rows : rows.slice(-lookbackBars);
  let sumPv = 0;
  let sumP2v = 0;
  let sumV = 0;
  for (let i = 0; i < slice.length; i++) {
    const c = slice[i];
    const h = Number(c?.h ?? c?.high);
    const l = Number(c?.l ?? c?.low);
    const cl = Number(c?.c ?? c?.close);
    const v = Number(c?.v ?? c?.volume) || 0;
    if ([h, l, cl, v].every(Number.isFinite) && h >= l && l > 0 && cl >= l && cl <= h && v > 0) {
      const typ = (h + l + cl) / 3;
      sumPv += typ * v;
      sumP2v += typ * typ * v;
      sumV += v;
    }
  }
  if (sumV <= 0) return null;
  const vwap = sumPv / sumV;
  const variance = Math.max(0, (sumP2v / sumV) - (vwap * vwap));
  const sigma = Math.sqrt(variance);
  const sigmaPct = vwap > 0 ? (sigma / vwap) * 100 : 0;
  return {
    vwap,
    sigma,
    sigmaPct,
    upperInner: vwap + sigma,
    lowerInner: vwap - sigma,
    upperOuter: vwap + 2.0 * sigma,
    lowerOuter: vwap - 2.0 * sigma,
  };
}

/**
 * Computes VWAP from an array of candles over the specified lookback.
 */
export function computeVwapFromCandles(candles = [], lookbackBars = 180, memo = null) {
  const rows = Array.isArray(candles) ? candles : [];
  if (rows.length < 5) return null;
  const slice = rows.length <= lookbackBars ? rows : rows.slice(-lookbackBars);
  if (memo) {
    const key = windowPrefixKey(slice, lookbackBars);
    if (memo.key !== key) {
      memo.key = key; memo.pv = 0; memo.v = 0;
      for (let i = 0; i < slice.length - 1; i++) {
        const row = parseVolumeRow(slice[i]);
        if (row) { memo.pv += row.typical * row.v; memo.v += row.v; }
      }
    }
    const tail = parseVolumeRow(slice.at(-1));
    const pv = memo.pv + (tail ? tail.typical * tail.v : 0), v = memo.v + (tail?.v || 0);
    return v > 0 ? pv / v : null;
  }
  let sumPv = 0;
  let sumV = 0;
  for (let i = 0; i < slice.length; i++) {
    const c = slice[i];
    const h = Number(c?.h ?? c?.high);
    const l = Number(c?.l ?? c?.low);
    const cl = Number(c?.c ?? c?.close);
    const v = Number(c?.v ?? c?.volume) || 0;
    if ([h, l, cl, v].every(Number.isFinite) && h >= l && l > 0 && cl >= l && cl <= h && v > 0) {
      sumPv += ((h + l + cl) / 3) * v;
      sumV += v;
    }
  }
  return sumV > 0 ? sumPv / sumV : null;
}

/**
 * Computes multi-horizon Anchored Volume-Weighted Average Prices (AVWAPs) from an array of candles:
 *   - Yearly Open (YTD AVWAP): Resets at Jan 1 00:00:00 UTC of current year
 *   - Quarterly Open (QTD AVWAP): Resets at start of current UTC quarter (Jan 1, Apr 1, Jul 1, Oct 1)
 *   - Monthly Open (MTD AVWAP): Resets at 1st of current UTC month 00:00:00
 *   - Weekly Open (WTD AVWAP): Resets on Monday 00:00:00 UTC (ISO week)
 *   - Significant High AVWAP (Anchor High): Anchored at the macro/cycle peak candle
 *   - Significant Low AVWAP (Anchor Low): Anchored at the macro/cycle trough candle
 *
 * For each anchor, calculates the volume-weighted typical price ((H+L+C)/3) from the anchor bar forward.
 * Fully defensive against empty/sparse histories, newly listed coins, zero volume, and out-of-order bars.
 *
 * @param {Array} candles - Array of candle objects { t|time, h|high, l|low, c|close, v|volume }
 * @param {number} now - Timestamp in milliseconds (default: Date.now())
 * @returns {Object|null} Anchored VWAPs map or null if insufficient valid history
 */
export function computeAnchoredVwaps(candles = [], now = Date.now(), memo = null) {
  const rawRows = Array.isArray(candles) ? candles : [];
  if (rawRows.length < 5) return null;
  if (memo) return computeAnchoredTail(rawRows, now, memo);

  const validRows = [];
  for (let i = 0; i < rawRows.length; i++) {
    const c = rawRows[i];
    const t = candleTimeMs(c);
    const h = Number(c?.h ?? c?.high);
    const l = Number(c?.l ?? c?.low);
    const cl = Number(c?.c ?? c?.close);
    const v = Number(c?.v ?? c?.volume) || 0;
    if (t > 0 && [h, l, cl, v].every(Number.isFinite) && h >= l && l > 0 && cl >= l && cl <= h && v > 0) {
      validRows.push({ t, h, l, c: cl, v, typical: (h + l + cl) / 3 });
    }
  }

  if (validRows.length < 5) return null;

  let isSorted = true;
  for (let i = 1; i < validRows.length; i++) {
    if (validRows[i].t < validRows[i - 1].t) {
      isSorted = false;
      break;
    }
  }
  if (!isSorted) {
    validRows.sort((a, b) => a.t - b.t);
  }

  const d = new Date(now);
  const year = d.getUTCFullYear();
  const month = d.getUTCMonth(); // 0..11
  const date = d.getUTCDate();
  const dayOfWeek = d.getUTCDay(); // 0 = Sun, 1 = Mon, ..., 6 = Sat
  const daysSinceMon = (dayOfWeek + 6) % 7;

  const yearAnchorMs = Date.UTC(year, 0, 1, 0, 0, 0, 0);
  const quarterMonth = Math.floor(month / 3) * 3;
  const quarterAnchorMs = Date.UTC(year, quarterMonth, 1, 0, 0, 0, 0);
  const monthAnchorMs = Date.UTC(year, month, 1, 0, 0, 0, 0);
  const weekAnchorMs = Date.UTC(year, month, date - daysSinceMon, 0, 0, 0, 0);

  function vwapFromIndex(startIndex) {
    if (startIndex < 0 || startIndex >= validRows.length) return null;
    let sumPv = 0;
    let sumV = 0;
    for (let i = startIndex; i < validRows.length; i++) {
      const row = validRows[i];
      sumPv += row.typical * row.v;
      sumV += row.v;
    }
    return sumV > 0 ? sumPv / sumV : null;
  }

  function findAnchorIndex(anchorMs) {
    if (validRows[0].t >= anchorMs) return 0;
    for (let i = 0; i < validRows.length; i++) {
      if (validRows[i].t >= anchorMs) return i;
    }
    // No candle belongs to this calendar period yet. A prior-period bar
    // cannot represent the new week's/month's/quarter's anchored VWAP.
    return -1;
  }

  const cycleLookback = 2190; // 365 days of 4H bars (6 bars/day * 365)
  const cycleStartIdx = Math.max(0, validRows.length - cycleLookback);
  let peakIdx = cycleStartIdx;
  let maxHigh = -Infinity;
  let troughIdx = cycleStartIdx;
  let minLow = Infinity;

  for (let i = cycleStartIdx; i < validRows.length; i++) {
    const row = validRows[i];
    if (row.h > maxHigh) {
      maxHigh = row.h;
      peakIdx = i;
    }
    if (row.l < minLow) {
      minLow = row.l;
      troughIdx = i;
    }
  }

  const idxYear = findAnchorIndex(yearAnchorMs);
  const idxQuarter = findAnchorIndex(quarterAnchorMs);
  const idxMonth = findAnchorIndex(monthAnchorMs);
  const idxWeek = findAnchorIndex(weekAnchorMs);

  let ytdPeakIdx = -1;
  let ytdMaxHigh = -Infinity;
  let ytdTroughIdx = -1;
  let ytdMinLow = Infinity;

  if (idxYear >= 0) {
    for (let i = idxYear; i < validRows.length; i++) {
      const row = validRows[i];
      if (row.h > ytdMaxHigh) {
        ytdMaxHigh = row.h;
        ytdPeakIdx = i;
      }
      if (row.l < ytdMinLow) {
        ytdMinLow = row.l;
        ytdTroughIdx = i;
      }
    }
  }

  let avwapYear = vwapFromIndex(idxYear);
  let avwapQuarter = vwapFromIndex(idxQuarter);
  let avwapMonth = vwapFromIndex(idxMonth);
  let avwapWeek = vwapFromIndex(idxWeek);
  let avwapHigh = vwapFromIndex(peakIdx);
  let avwapLow = vwapFromIndex(troughIdx);

  // Guard against inverted cycle anchors (e.g. an ancient listing trough before a major cycle top).
  // Align the counterpart extreme to the active post-inflection regime so avwapHigh >= avwapLow.
  if (avwapLow !== null && avwapHigh !== null && avwapLow > avwapHigh) {
    if (troughIdx < peakIdx) {
      let postPeakTroughIdx = peakIdx;
      let minPostPeak = Infinity;
      for (let i = peakIdx; i < validRows.length; i++) {
        if (validRows[i].l < minPostPeak) {
          minPostPeak = validRows[i].l;
          postPeakTroughIdx = i;
        }
      }
      const adjustedLowVwap = vwapFromIndex(postPeakTroughIdx);
      if (adjustedLowVwap !== null && adjustedLowVwap <= avwapHigh) {
        troughIdx = postPeakTroughIdx;
        minLow = minPostPeak;
        avwapLow = adjustedLowVwap;
      }
    } else {
      let postTroughPeakIdx = troughIdx;
      let maxPostTrough = -Infinity;
      for (let i = troughIdx; i < validRows.length; i++) {
        if (validRows[i].h > maxPostTrough) {
          maxPostTrough = validRows[i].h;
          postTroughPeakIdx = i;
        }
      }
      const adjustedHighVwap = vwapFromIndex(postTroughPeakIdx);
      if (adjustedHighVwap !== null && adjustedHighVwap >= avwapLow) {
        peakIdx = postTroughPeakIdx;
        maxHigh = maxPostTrough;
        avwapHigh = adjustedHighVwap;
      }
    }
  }

  let avwapYtdHigh = ytdPeakIdx >= 0 ? vwapFromIndex(ytdPeakIdx) : avwapHigh;
  let avwapYtdLow = ytdTroughIdx >= 0 ? vwapFromIndex(ytdTroughIdx) : avwapLow;

  if (avwapYtdLow !== null && avwapYtdHigh !== null && avwapYtdLow > avwapYtdHigh && idxYear >= 0) {
    if (ytdTroughIdx < ytdPeakIdx) {
      let postPeakTroughIdx = ytdPeakIdx;
      let minPostPeak = Infinity;
      for (let i = ytdPeakIdx; i < validRows.length; i++) {
        if (validRows[i].l < minPostPeak) {
          minPostPeak = validRows[i].l;
          postPeakTroughIdx = i;
        }
      }
      const adjustedLowVwap = vwapFromIndex(postPeakTroughIdx);
      if (adjustedLowVwap !== null && adjustedLowVwap <= avwapYtdHigh) {
        ytdTroughIdx = postPeakTroughIdx;
        ytdMinLow = minPostPeak;
        avwapYtdLow = adjustedLowVwap;
      }
    } else {
      let postTroughPeakIdx = ytdTroughIdx;
      let maxPostTrough = -Infinity;
      for (let i = ytdTroughIdx; i < validRows.length; i++) {
        if (validRows[i].h > maxPostTrough) {
          maxPostTrough = validRows[i].h;
          postTroughPeakIdx = i;
        }
      }
      const adjustedHighVwap = vwapFromIndex(postTroughPeakIdx);
      if (adjustedHighVwap !== null && adjustedHighVwap >= avwapYtdLow) {
        ytdPeakIdx = postTroughPeakIdx;
        ytdMaxHigh = maxPostTrough;
        avwapYtdHigh = adjustedHighVwap;
      }
    }
  }

  return {
    avwapYear,
    avwapQuarter,
    avwapMonth,
    avwapWeek,
    avwapHigh,
    avwapLow,
    avwapYtdHigh,
    avwapYtdLow,
    yearAnchorMs,
    quarterAnchorMs,
    monthAnchorMs,
    weekAnchorMs,
    highAnchorMs: validRows[peakIdx].t,
    highPrice: validRows[peakIdx].h,
    highBars: validRows.length - peakIdx,
    lowAnchorMs: validRows[troughIdx].t,
    lowPrice: validRows[troughIdx].l,
    lowBars: validRows.length - troughIdx,
    ytdHighAnchorMs: ytdPeakIdx >= 0 ? validRows[ytdPeakIdx].t : validRows[peakIdx].t,
    ytdHighPrice: ytdPeakIdx >= 0 ? validRows[ytdPeakIdx].h : validRows[peakIdx].h,
    ytdHighBars: ytdPeakIdx >= 0 ? validRows.length - ytdPeakIdx : validRows.length - peakIdx,
    ytdLowAnchorMs: ytdTroughIdx >= 0 ? validRows[ytdTroughIdx].t : validRows[troughIdx].t,
    ytdLowPrice: ytdTroughIdx >= 0 ? validRows[ytdTroughIdx].l : validRows[troughIdx].l,
    ytdLowBars: ytdTroughIdx >= 0 ? validRows.length - ytdTroughIdx : validRows.length - troughIdx,
  };
}

/**
 * Computes weekly cumulative volume delta for the previous closed week
 * and current forming/closed week, detecting potential bull/bear divergences and trend reads.
 *
 * @param {Array} candles - Array of OHLCV candles
 * @param {number} now - Timestamp in milliseconds (default: Date.now())
 * @param {number|null} currentPx - Latest market price (fallback to last close)
 * @returns {Object|null} Weekly CVD analysis or null if insufficient history
 */
export function computeWeeklyCvd(candles = [], now = Date.now(), currentPx = null, memo = null) {
  const rows = Array.isArray(candles) ? candles : [];
  if (rows.length < 5) return null;
  if (memo) return computeWeeklyTail(rows, now, currentPx, memo);

  const validRows = [];
  for (let i = 0; i < rows.length; i++) {
    const c = rows[i];
    const t = candleTimeMs(c);
    const o = Number(c?.o ?? c?.open);
    const cl = Number(c?.c ?? c?.close);
    const v = Number(c?.v ?? c?.volume) || 0;
    if (t > 0 && Number.isFinite(cl) && cl > 0) {
      const rawDelta = c?.cvdDelta != null ? Number(c.cvdDelta) : NaN;
      const delta = Number.isFinite(rawDelta)
        ? rawDelta
        : (Number.isFinite(o) ? (cl > o ? v : (cl < o ? -v : 0)) : 0);
      validRows.push({ t, o, c: cl, v, delta });
    }
  }

  if (validRows.length < 5) return null;
  if (validRows.some((bar, i) => i > 0 && bar.t < validRows[i - 1].t)) {
    validRows.sort((a, b) => a.t - b.t);
  }

  const d = new Date(now);
  const year = d.getUTCFullYear();
  const month = d.getUTCMonth();
  const date = d.getUTCDate();
  const dayOfWeek = d.getUTCDay(); // 0 = Sun, 1 = Mon, ..., 6 = Sat
  const daysSinceMon = (dayOfWeek + 6) % 7;

  const currWeekStartMs = Date.UTC(year, month, date - daysSinceMon, 0, 0, 0, 0);
  const prevWeekStartMs = currWeekStartMs - 7 * 24 * 60 * 60 * 1000;
  const nowMs = Number(now);

  let prevCvd = 0;
  let currCvd = 0;
  let prevClose = null;
  let currPriceFromCandles = null;
  let prevBars = 0;
  let currBars = 0;
  let firstPrevMs = 0;
  let lastPrevMs = 0;

  for (const bar of validRows) {
    if (bar.t >= prevWeekStartMs && bar.t < currWeekStartMs) {
      if (prevBars === 0) firstPrevMs = bar.t;
      lastPrevMs = bar.t;
      prevCvd += bar.delta;
      prevClose = bar.c;
      prevBars++;
    } else if (bar.t >= currWeekStartMs && bar.t <= nowMs + 60_000) {
      currCvd += bar.delta;
      currPriceFromCandles = bar.c;
      currBars++;
    }
  }

  if (prevBars < 3 || firstPrevMs > prevWeekStartMs + 24 * SIXTY_MIN_MS
    || lastPrevMs < currWeekStartMs - 24 * SIXTY_MIN_MS
    || !Number.isFinite(prevClose) || prevClose <= 0) {
    return null;
  }

  if (currBars === 0) return null;
  return repriceWeeklyCvd({ currCvd, prevCvd, prevClose, currPrice: currPriceFromCandles,
    weekStartMs: currWeekStartMs }, currentPx, now);
}

// Volume delta changes with candle revisions; price can change on every tick.
// Keep the expensive candle aggregation cached and refresh the price comparison.
export function repriceWeeklyCvd(reading, currentPx, now = Date.now()) {
  const currCvd = Number(reading?.currCvd ?? reading?.currentCvd);
  const prevCvd = Number(reading?.prevCvd ?? reading?.previousCvd);
  const prevClose = Number(reading?.prevClose ?? reading?.previousClose);
  const price = Number(currentPx) > 0 ? Number(currentPx) : Number(reading?.currPrice ?? reading?.currentPrice);
  if (![currCvd, prevCvd, prevClose, price].every(Number.isFinite) || prevClose <= 0 || price <= 0) return null;
  const date = new Date(now);
  const weekStart = Date.UTC(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate() - (date.getUTCDay() + 6) % 7);
  if (Number.isFinite(Number(reading?.weekStartMs)) && reading?.weekStartMs != null
    && Number(reading.weekStartMs) !== weekStart) return null;
  const elapsedFraction = Math.min(1, Math.max(3_600_000, now - weekStart) / (7 * 24 * 3_600_000));
  const projectedCvd = currCvd / elapsedFraction;
  const priceChangeWowPct = (price / prevClose - 1) * 100;
  const isHigherPrice = priceChangeWowPct >= 0.2;
  const isLowerPrice = priceChangeWowPct <= -0.2;
  const isBearDiv = isHigherPrice && (
    (prevCvd > 0 && (currCvd < 0 || (projectedCvd < prevCvd * 0.5 && elapsedFraction >= 0.25))) ||
    (prevCvd <= 0 && (currCvd <= prevCvd || (projectedCvd <= prevCvd && elapsedFraction >= 0.25)))
  );
  const isBullDiv = isLowerPrice && (
    (prevCvd < 0 && (currCvd > 0 || (projectedCvd > prevCvd * 0.5 && elapsedFraction >= 0.25))) ||
    (prevCvd >= 0 && (currCvd >= prevCvd || (projectedCvd >= prevCvd && elapsedFraction >= 0.25)))
  );
  const bullishPace = (prevCvd >= 0 && (currCvd >= prevCvd || (elapsedFraction >= 0.15 && projectedCvd >= prevCvd)))
    || (prevCvd < 0 && (currCvd >= Math.abs(prevCvd) * 0.25 || (elapsedFraction >= 0.15 && projectedCvd >= Math.abs(prevCvd) * 0.5)));
  const bearishPace = (prevCvd <= 0 && (currCvd <= prevCvd || (elapsedFraction >= 0.15 && projectedCvd <= prevCvd)))
    || (prevCvd > 0 && (currCvd <= -Math.abs(prevCvd) * 0.25 || (elapsedFraction >= 0.15 && projectedCvd <= -Math.abs(prevCvd) * 0.5)));
  const trend = isHigherPrice && currCvd > 0 && bullishPace ? 'bullish'
    : isLowerPrice && currCvd < 0 && bearishPace ? 'bearish' : 'neutral';
  return {
    weekStartMs: Number.isFinite(Number(reading?.weekStartMs)) && reading?.weekStartMs != null
      ? Number(reading.weekStartMs)
      : weekStart,
    currCvd,
    prevCvd,
    currentCvd: currCvd,
    previousCvd: prevCvd,
    prevClose,
    previousClose: prevClose,
    currPrice: price,
    currentPrice: price,
    priceChangeWowPct,
    cvdDiff: currCvd - prevCvd,
    isBullDiv,
    isBearDiv,
    trend,
    divergence: isBearDiv ? 'bearish' : isBullDiv ? 'bullish' : 'none',
    elapsedFraction,
    isLateWeek: elapsedFraction >= 0.55,
  };
}

// These optional memos are owned by candleSeriesSignature. Every consumed
// prefix field is compared before reuse; an interior correction or changed
// row count discards the memo. Keep forward sums, never subtract an old tail:
function parseAnchoredRow(row) {
  const t = candleTimeMs(row), h = Number(row?.h ?? row?.high), l = Number(row?.l ?? row?.low);
  const c = Number(row?.c ?? row?.close), v = Number(row?.v ?? row?.volume) || 0;
  return t > 0 && Number.isFinite(h) && Number.isFinite(l) && Number.isFinite(c) && Number.isFinite(v)
    && h >= l && l > 0 && c >= l && c <= h && v > 0
    ? { t, h, l, c, v, pv: ((h + l + c) / 3) * v } : null;
}

function scannerCalendarAnchors(now) {
  const d = new Date(now), year = d.getUTCFullYear(), month = d.getUTCMonth();
  return [Date.UTC(year, 0, 1), Date.UTC(year, Math.floor(month / 3) * 3, 1),
    Date.UTC(year, month, 1), Date.UTC(year, month, d.getUTCDate() - (d.getUTCDay() + 6) % 7)];
}

function computeAnchoredTail(rows, now, memo) {
  const anchors = scannerCalendarAnchors(now), key = anchors.join(':');
  if (anchors.some(value => !Number.isFinite(value))) return computeAnchoredVwaps(rows, now);
  const cycleStartIdx = Math.max(0, rows.length - 2190);
  if (memo.key !== key || memo.cycleStartIdx !== cycleStartIdx) {
    memo.key = key;
    memo.cycleStartIdx = cycleStartIdx;
    const base = { count: 0, lastTime: 0, high: -Infinity, low: Infinity,
      highIndex: 0, lowIndex: 0, highTime: 0, lowTime: 0,
      ytdHigh: -Infinity, ytdLow: Infinity, ytdHighIndex: -1, ytdLowIndex: -1, ytdHighTime: 0, ytdLowTime: 0,
      pv: [0, 0, 0, 0, 0, 0, 0, 0], v: [0, 0, 0, 0, 0, 0, 0, 0], ordered: true };
    for (let index = 0; index < rows.length - 1; index++) {
      const row = parseAnchoredRow(rows[index]);
      if (!row) continue;
      if (row.t < base.lastTime) base.ordered = false;
      base.lastTime = row.t;
      if (index >= cycleStartIdx) {
        if (row.h > base.high) {
          base.high = row.h; base.highIndex = base.count; base.highTime = row.t;
          base.pv[4] = 0; base.v[4] = 0;
        }
        if (row.l < base.low) {
          base.low = row.l; base.lowIndex = base.count; base.lowTime = row.t;
          base.pv[5] = 0; base.v[5] = 0;
        }
      }
      if (row.t >= anchors[0]) {
        if (row.h > base.ytdHigh) {
          base.ytdHigh = row.h; base.ytdHighIndex = base.count; base.ytdHighTime = row.t;
          base.pv[6] = 0; base.v[6] = 0;
        }
        if (row.l < base.ytdLow) {
          base.ytdLow = row.l; base.ytdLowIndex = base.count; base.ytdLowTime = row.t;
          base.pv[7] = 0; base.v[7] = 0;
        }
      }
      for (let a = 0; a < 8; a++) {
        if (a < 4 && row.t < anchors[a]) continue;
        if (a >= 6 && row.t < anchors[0]) continue;
        base.pv[a] += row.pv; base.v[a] += row.v;
      }
      base.count++;
    }
    memo.base = base;
  }
  const base = memo.base, tail = parseAnchoredRow(rows.at(-1));
  if (!base.ordered || (tail && tail.t < base.lastTime)) return computeAnchoredVwaps(rows, now);
  const count = base.count + Number(Boolean(tail));
  if (count < 5) return null;
  const highIsTail = tail && tail.h > base.high, lowIsTail = tail && tail.l < base.low;
  const isAfterYear = tail && tail.t >= anchors[0];
  const ytdHighIsTail = isAfterYear && tail.h > base.ytdHigh;
  const ytdLowIsTail = isAfterYear && tail.l < base.ytdLow;
  const vwaps = base.pv.map((pv, index) => {
    let v = base.v[index];
    if (index === 4 && highIsTail || index === 5 && lowIsTail) { pv = 0; v = 0; }
    if (index === 6 && ytdHighIsTail || index === 7 && ytdLowIsTail) { pv = 0; v = 0; }
    if (tail) {
      if (index === 4 || index === 5) { pv += tail.pv; v += tail.v; }
      else if (index < 4 && tail.t >= anchors[index]) { pv += tail.pv; v += tail.v; }
      else if (index >= 6 && isAfterYear) { pv += tail.pv; v += tail.v; }
    }
    return v > 0 ? pv / v : null;
  });
  if ((vwaps[5] !== null && vwaps[4] !== null && vwaps[5] > vwaps[4])
    || (vwaps[7] !== null && vwaps[6] !== null && vwaps[7] > vwaps[6])) {
    return computeAnchoredVwaps(rows, now);
  }
  const hasYtdHigh = ytdHighIsTail || base.ytdHighIndex >= 0;
  const hasYtdLow = ytdLowIsTail || base.ytdLowIndex >= 0;
  return {
    avwapYear: vwaps[0], avwapQuarter: vwaps[1], avwapMonth: vwaps[2], avwapWeek: vwaps[3],
    avwapHigh: vwaps[4], avwapLow: vwaps[5],
    avwapYtdHigh: hasYtdHigh ? vwaps[6] : vwaps[4],
    avwapYtdLow: hasYtdLow ? vwaps[7] : vwaps[5],
    yearAnchorMs: anchors[0], quarterAnchorMs: anchors[1],
    monthAnchorMs: anchors[2], weekAnchorMs: anchors[3],
    highAnchorMs: highIsTail ? tail.t : base.highTime, highPrice: highIsTail ? tail.h : base.high,
    highBars: highIsTail ? 1 : count - base.highIndex,
    lowAnchorMs: lowIsTail ? tail.t : base.lowTime, lowPrice: lowIsTail ? tail.l : base.low,
    lowBars: lowIsTail ? 1 : count - base.lowIndex,
    ytdHighAnchorMs: hasYtdHigh ? (ytdHighIsTail ? tail.t : base.ytdHighTime) : (highIsTail ? tail.t : base.highTime),
    ytdHighPrice: hasYtdHigh ? (ytdHighIsTail ? tail.h : base.ytdHigh) : (highIsTail ? tail.h : base.high),
    ytdHighBars: hasYtdHigh ? (ytdHighIsTail ? 1 : count - base.ytdHighIndex) : (highIsTail ? 1 : count - base.highIndex),
    ytdLowAnchorMs: hasYtdLow ? (ytdLowIsTail ? tail.t : base.ytdLowTime) : (lowIsTail ? tail.t : base.lowTime),
    ytdLowPrice: hasYtdLow ? (ytdLowIsTail ? tail.l : base.ytdLow) : (lowIsTail ? tail.l : base.low),
    ytdLowBars: hasYtdLow ? (ytdLowIsTail ? 1 : count - base.ytdLowIndex) : (lowIsTail ? 1 : count - base.lowIndex),
  };
}

// Helper: parses a raw closed 4H candle row for weekly CVD calculation.
function parseWeeklyRow(row) {
  const t = candleTimeMs(row), c = Number(row?.c ?? row?.close);
  if (!(t > 0 && Number.isFinite(c) && c > 0)) return null;
  const o = Number(row?.o ?? row?.open), v = Number(row?.v ?? row?.volume) || 0;
  const delta = row?.cvdDelta != null ? Number(row.cvdDelta) : NaN;
  return { t, c, delta: Number.isFinite(delta) ? delta
    : Number.isFinite(o) ? (c > o ? v : c < o ? -v : 0) : 0 };
}

function addWeeklyRow(state, row, weekStart, limit) {
  if (!row) return;
  state.count++;
  if (row.t >= weekStart - 7 * 24 * SIXTY_MIN_MS && row.t < weekStart) {
    if (state.prevBars === 0) state.firstPrevMs = row.t;
    state.lastPrevMs = row.t; state.prevCvd += row.delta; state.prevClose = row.c; state.prevBars++;
  } else if (row.t >= weekStart && row.t <= limit) {
    state.currCvd += row.delta; state.currPrice = row.c; state.currBars++;
  }
}

function computeWeeklyTail(rows, now, currentPx, memo) {
  const weekStart = scannerCalendarAnchors(now)[3], limit = Number(now) + 60_000;
  if (memo.weekStart !== weekStart) {
    memo.weekStart = weekStart;
    const base = { count: 0, prevCvd: 0, currCvd: 0, prevClose: null, currPrice: null,
      prevBars: 0, currBars: 0, firstPrevMs: 0, lastPrevMs: 0, lastTime: 0, ordered: true };
    for (let index = 0; index < rows.length - 1; index++) {
      const row = parseWeeklyRow(rows[index]);
      if (!row) continue;
      if (row.t < base.lastTime) base.ordered = false;
      base.lastTime = row.t;
      addWeeklyRow(base, row, weekStart, Infinity);
    }
    memo.base = base;
  }
  const base = memo.base, tail = parseWeeklyRow(rows.at(-1));
  if (!base.ordered || base.lastTime > limit || (tail && tail.t < base.lastTime)) return computeWeeklyCvd(rows, now, currentPx);
  const state = { ...base };
  addWeeklyRow(state, tail, weekStart, limit);
  if (state.count < 5 || state.prevBars < 3 || state.firstPrevMs > weekStart - 6 * 24 * SIXTY_MIN_MS
    || state.lastPrevMs < weekStart - 24 * SIXTY_MIN_MS || !(state.prevClose > 0) || state.currBars === 0) return null;
  return repriceWeeklyCvd({ currCvd: state.currCvd, prevCvd: state.prevCvd, prevClose: state.prevClose,
    currPrice: state.currPrice, weekStartMs: weekStart }, currentPx, now);
}

/**
 * Computes a pure discrete volume profile from an array of candles.
 * Returns { pocPrice, vahPrice, valPrice, lo, hi, barCount, totalVol } or null.
 */
export function computeVolumeProfileFromCandles(candles = [], lookbackBars = 180, bins = 70, valueAreaPct = 0.70, memo = null) {
  const rows = Array.isArray(candles) ? candles : [];
  if (rows.length < 5) return null;
  bins = Math.max(1, Math.floor(Number(bins) || 70));
  const parsedValueAreaPct = Number(valueAreaPct);
  valueAreaPct = Number.isFinite(parsedValueAreaPct)
    ? Math.max(0, Math.min(1, parsedValueAreaPct))
    : 0.70;
  const slice = rows.length <= lookbackBars ? rows : rows.slice(-lookbackBars);
  if (memo) return computeProfileTail(slice, bins, valueAreaPct, lookbackBars, memo);
  let lo = Infinity;
  let hi = -Infinity;
  for (let i = 0; i < slice.length; i++) {
    const c = slice[i];
    const h = Number(c?.h ?? c?.high);
    const l = Number(c?.l ?? c?.low);
    const cl = Number(c?.c ?? c?.close);
    const v = Number(c?.v ?? c?.volume);
    if (Number.isFinite(h) && Number.isFinite(l) && Number.isFinite(cl) && Number.isFinite(v)
      && v > 0 && h >= l && l > 0 && cl >= l && cl <= h) {
      if (l < lo) lo = l;
      if (h > hi) hi = h;
    }
  }
  if (!Number.isFinite(lo) || !Number.isFinite(hi) || hi <= lo) return null;

  const binH = (hi - lo) / bins;
  const vols = new Array(bins).fill(0);
  let totalVol = 0;

  for (let i = 0; i < slice.length; i++) {
    const c = slice[i];
    const v = Number(c?.v ?? c?.volume) || 0;
    const h = Number(c?.h ?? c?.high);
    const l = Number(c?.l ?? c?.low);
    const cl = Number(c?.c ?? c?.close);
    if (!Number.isFinite(v) || !Number.isFinite(h) || !Number.isFinite(l) || !Number.isFinite(cl)
      || v <= 0 || l <= 0 || h < l || cl < l || cl > h) continue;
    const typical = (h + l + cl) / 3;
    for (const [price, weight] of [[l, 0.25], [typical, 0.5], [h, 0.25]]) {
      const b = Math.max(0, Math.min(bins - 1, Math.floor((price - lo) / binH)));
      vols[b] += v * weight;
    }
    totalVol += v;
  }

  if (totalVol <= 0) return null;

  return volumeProfileResult(vols, totalVol, lo, hi, bins, valueAreaPct, slice.length);
}

function volumeProfileResult(vols, totalVol, lo, hi, bins, valueAreaPct, count) {
  const binH = (hi - lo) / bins;
  let maxVol = 0;
  let pocIdx = 0;
  for (let b = 0; b < bins; b++) {
    if (vols[b] > maxVol) {
      maxVol = vols[b];
      pocIdx = b;
    }
  }

  const targetVaVol = totalVol * valueAreaPct;
  let vaVol = vols[pocIdx];
  let vaUpper = pocIdx;
  let vaLower = pocIdx;

  while (vaVol < targetVaVol && (vaUpper < bins - 1 || vaLower > 0)) {
    const nextUp = vaUpper + 1 < bins ? vols[vaUpper + 1] : -1;
    const nextDown = vaLower - 1 >= 0 ? vols[vaLower - 1] : -1;
    if (nextUp >= nextDown) {
      vaUpper += 1;
      vaVol += nextUp;
    } else {
      vaLower -= 1;
      vaVol += nextDown;
    }
  }

  const pocPrice = lo + (pocIdx + 0.5) * binH;
  const vahPrice = lo + (vaUpper + 1) * binH;
  const valPrice = lo + vaLower * binH;

  return {
    pocPrice,
    vahPrice,
    valPrice,
    lo,
    hi,
    barCount: count,
    period: count,
    totalVol,
  };
}

function parseVolumeRow(row) {
  const h = Number(row?.h ?? row?.high), l = Number(row?.l ?? row?.low);
  const c = Number(row?.c ?? row?.close), v = Number(row?.v ?? row?.volume) || 0;
  return Number.isFinite(h) && Number.isFinite(l) && Number.isFinite(c) && Number.isFinite(v)
    && h >= l && l > 0 && c >= l && c <= h && v > 0
    ? { h, l, c, v, typical: (h + l + c) / 3 } : null;
}

function windowPrefixKey(rows, horizon) {
  return `${horizon}:${rows.length}:${candleTimeMs(rows[0])}:${candleTimeMs(rows[rows.length - 2])}`;
}

function addProfileVolume(vols, row, lo, binH, bins) {
  const low = Math.max(0, Math.min(bins - 1, Math.floor((row.l - lo) / binH)));
  const typical = Math.max(0, Math.min(bins - 1, Math.floor((row.typical - lo) / binH)));
  const high = Math.max(0, Math.min(bins - 1, Math.floor((row.h - lo) / binH)));
  vols[low] += row.v * 0.25;
  vols[typical] += row.v * 0.5;
  vols[high] += row.v * 0.25;
}

function computeProfileTail(rows, bins, valueAreaPct, horizon, memo) {
  const key = windowPrefixKey(rows, horizon);
  if (memo.key !== key) {
    memo.key = key; memo.prefixLo = Infinity; memo.prefixHi = -Infinity; memo.vols = null;
    for (let index = 0; index < rows.length - 1; index++) {
      const row = parseVolumeRow(rows[index]);
      if (row) { memo.prefixLo = Math.min(memo.prefixLo, row.l); memo.prefixHi = Math.max(memo.prefixHi, row.h); }
    }
  }
  const tail = parseVolumeRow(rows.at(-1));
  const lo = Math.min(memo.prefixLo, tail?.l ?? Infinity), hi = Math.max(memo.prefixHi, tail?.h ?? -Infinity);
  if (!Number.isFinite(lo) || !Number.isFinite(hi) || hi <= lo) return null;
  const binH = (hi - lo) / bins;
  if (!memo.vols || memo.lo !== lo || memo.hi !== hi || memo.bins !== bins) {
    memo.lo = lo; memo.hi = hi; memo.bins = bins;
    memo.vols = new Array(bins).fill(0); memo.totalVol = 0;
    for (let index = 0; index < rows.length - 1; index++) {
      const row = parseVolumeRow(rows[index]);
      if (row) { addProfileVolume(memo.vols, row, lo, binH, bins); memo.totalVol += row.v; }
    }
  }
  const vols = memo.vols.slice();
  if (tail) addProfileVolume(vols, tail, lo, binH, bins);
  const totalVol = memo.totalVol + (tail?.v || 0);
  return totalVol > 0 ? volumeProfileResult(vols, totalVol, lo, hi, bins, valueAreaPct, rows.length) : null;
}

/**
 * Computes Volume Profile (Monthly 30D / Quarterly 90D) interaction sub-score [0, 100].
 */
export function computeVpScore({
  currentPx = 0,
  change24h = 0,
  monthlyVp = null,
  quarterlyVp = null,
} = {}) {
  const px = Number(currentPx) || 0;
  const chg = Number(change24h) || 0;
  const mVp = monthlyVp || null;
  const qVp = quarterlyVp || null;

  const mPoc = Number(mVp?.pocPrice ?? mVp?.poc ?? 0);
  const mVah = Number(mVp?.vahPrice ?? mVp?.vah ?? 0);
  const mVal = Number(mVp?.valPrice ?? mVp?.val ?? 0);
  const hasMonthly = mPoc > 0 && mVah >= mPoc && mVal > 0 && mPoc >= mVal;

  const qPoc = Number(qVp?.pocPrice ?? qVp?.poc ?? 0);
  const qVah = Number(qVp?.vahPrice ?? qVp?.vah ?? 0);
  const qVal = Number(qVp?.valPrice ?? qVp?.val ?? 0);
  const hasQuarterly = qPoc > 0 && qVah >= qPoc && qVal > 0 && qPoc >= qVal;

  const poc = hasMonthly ? mPoc : qPoc;
  const vah = hasMonthly ? mVah : qVah;
  const val = hasMonthly ? mVal : qVal;

  if (![px, poc, vah, val].every(Number.isFinite) || px <= 0 || val <= 0 || poc < val || vah < poc) {
    return {
      score: 0,
      poc: 0,
      vah: 0,
      val: 0,
      distToPocPct: 0,
      distToVahPct: 0,
      distToValPct: 0,
      isVahBreak: false,
      isValBreak: false,
      isTestingVah: false,
      isTestingVal: false,
      isPocExtended: false,
      isPocReclaim: false,
    };
  }

  const distToPocPct = ((px - poc) / poc) * 100;
  const distToVahPct = vah > 0 ? ((px - vah) / vah) * 100 : 0;
  const distToValPct = val > 0 ? ((px - val) / val) * 100 : 0;
  const distToQuarterlyVahPct = hasQuarterly && qVah > 0 ? ((px - qVah) / qVah) * 100 : 0;
  const distToQuarterlyValPct = hasQuarterly && qVal > 0 ? ((px - qVal) / qVal) * 100 : 0;

  // Macro multi-horizon value boundaries:
  // If quarterly profile is available, the true outer value ceiling is max(monthly, quarterly)
  // and the true outer value floor is min(monthly, quarterly).
  const macroVah = hasQuarterly && qVah > 0 ? Math.max(vah, qVah) : vah;
  const macroVal = hasQuarterly && qVal > 0 ? Math.min(val, qVal) : val;
  const distToMacroVahPct = macroVah > 0 ? ((px - macroVah) / macroVah) * 100 : distToVahPct;
  const distToMacroValPct = macroVal > 0 ? ((px - macroVal) / macroVal) * 100 : distToValPct;

  // Interaction flags:
  // 1. VAH Breakout: price cleanly clearing Value Area High with positive momentum (fresh value expansion)
  // Must clear the outer macro Value Area High (between +0.2% and +8.0% above macro VAH), not trapped under quarterly VAH
  const isVahBreak = macroVah > 0 && px >= macroVah * 1.002 && px <= macroVah * 1.08 && chg > 1.0;
  // 2. VAL Breakdown: price cleanly slicing below Value Area Low with negative momentum (fresh value dump)
  // Must slice below the outer macro Value Area Low (between -0.2% and -8.0% below macro VAL), not caught in quarterly support
  const isValBreak = macroVal > 0 && px <= macroVal * 0.998 && px >= macroVal * 0.92 && chg < -1.0;
  // 3. Testing VAH resistance from below or at the boundary with rejection potential
  const isTestingMonthlyVah = vah > 0 && distToVahPct >= -2.5 && distToVahPct <= 0.6 && chg > 0.5;
  const isTestingQuarterlyVah = hasQuarterly && qVah > 0 && distToQuarterlyVahPct >= -2.5 && distToQuarterlyVahPct <= 1.2 && chg > 0.5;
  const isTestingVah = isTestingMonthlyVah || isTestingQuarterlyVah;
  // 4. Testing VAL support from above or at the boundary with bounce potential
  const isTestingMonthlyVal = val > 0 && distToValPct >= -0.6 && distToValPct <= 2.5 && chg < -0.5;
  const isTestingQuarterlyVal = hasQuarterly && qVal > 0 && distToQuarterlyValPct >= -1.2 && distToQuarterlyValPct <= 2.5 && chg < -0.5;
  const isTestingVal = isTestingMonthlyVal || isTestingQuarterlyVal;
  // 5. POC overextension: price stretched far from institutional consensus node
  const isPocExtended = Math.abs(distToPocPct) >= 8.0;
  // 6. POC reclaim: price crossing or consolidating directly at POC
  const isPocReclaim = Math.abs(distToPocPct) <= 1.2 && Math.abs(chg) >= 2.0;

  // Active level reference for reporting: if quarterly VAH is higher and price is interacting with it, report macro reference
  const effectiveVah = (hasQuarterly && qVah > vah && (px >= qVah * 0.975 || isVahBreak)) ? qVah : vah;
  const effectiveVal = (hasQuarterly && qVal < val && (px <= qVal * 1.025 || isValBreak)) ? qVal : val;
  const effectiveDistToVahPct = effectiveVah > 0 ? ((px - effectiveVah) / effectiveVah) * 100 : distToVahPct;
  const effectiveDistToValPct = effectiveVal > 0 ? ((px - effectiveVal) / effectiveVal) * 100 : distToValPct;

  let baseScore = Math.min(70, Math.round(100 * Math.tanh(Math.abs(distToPocPct) / 12.0)));
  if (isVahBreak || isValBreak) {
    baseScore = Math.max(baseScore, 85);
  } else if (isTestingVah || isTestingVal) {
    baseScore = Math.max(baseScore, 75);
  } else if (isPocExtended) {
    baseScore = Math.max(baseScore, 70);
  } else if (isPocReclaim) {
    baseScore = Math.max(baseScore, 65);
  }

  return {
    score: Math.min(100, Math.max(0, baseScore)),
    poc,
    vah: effectiveVah,
    val: effectiveVal,
    distToPocPct,
    distToVahPct: effectiveDistToVahPct,
    distToValPct: effectiveDistToValPct,
    isVahBreak,
    isValBreak,
    isTestingVah,
    isTestingVal,
    isPocExtended,
    isPocReclaim,
  };
}

/**
 * Computes Liquidity Cluster / Resting Pool Magnet sub-score [0, 100].
 */
export function computeLiquidityPoolScore({
  currentPx = 0,
  change24h = 0,
  clusters = [],
  liquidations = [],
  cvdValue = 0,
  now = Date.now(),
} = {}) {
  const px = Number(currentPx) || 0;
  const chg = Number(change24h) || 0;
  const rows = Array.isArray(clusters) ? clusters : [];

  if (px <= 0 || (rows.length === 0 && (!Array.isArray(liquidations) || liquidations.length === 0))) {
    return {
      score: 0,
      magnetSide: 'none',
      poolNotional: 0,
      overheadNotional: 0,
      downsideNotional: 0,
      nearestDistPct: 0,
      isMagnetPull: false,
      isCascadeRisk: false,
      isSweepReversal: false,
      sweepSide: 'none',
      sweepNotional: 0,
      sweepPrice: null,
      sweepTime: null,
      sweepAgeMs: null,
      sweepRejectionPct: null,
      sweepSource: null,
      sweepHasConflict: false,
    };
  }

  let overheadNotional = 0;
  let downsideNotional = 0;
  let nearestOverheadPct = Infinity;
  let nearestDownsidePct = -Infinity;
  let isSweepReversal = false;
  let sweep = null;
  const sweepSides = new Set();
  const recordSweep = (side, price, notional, time, source) => {
    isSweepReversal = true;
    sweepSides.add(side);
    // Report one actual event, choosing the newest qualifying rejection.
    // Its executed/cleared value is separate from the remaining resting pool.
    if (!sweep || time > sweep.time || (time === sweep.time && notional > sweep.notional)) {
      sweep = { side, price, notional, time, source };
    }
  };
  const timeMs = (time) => now > 100_000_000_000 && time > 0 && time < 100_000_000_000
    ? time * 1000 : time;

  if (rows.length > 0) {
    for (let i = 0; i < rows.length; i++) {
      const c = rows[i];
      if (!c) continue;
      const cPx = Number(c.price) || 0;
      const notional = Number(c.notional) || 0;
      if (!Number.isFinite(cPx) || cPx <= 0 || !Number.isFinite(notional) || notional <= 0) continue;

      const distPct = ((cPx - px) / px) * 100;
      const absDist = Math.abs(distPct);

      // Check recent sweep reversal: cluster cleared within last 20m and price reversed back across
      if (c.cleared) {
        const clearTime = timeMs(Number(c.clearTime) || 0);
        const side = String(c.side || '').toLowerCase();
        const rejectedAbove = px <= cPx * 0.998 && chg < 1 && side === 'short';
        const rejectedBelow = px >= cPx * 1.002 && chg > -1 && side === 'long';
        if (clearTime > 0 && now >= clearTime && (now - clearTime <= 20 * 60 * 1000)
          && absDist <= 2.5 && (rejectedAbove || rejectedBelow)) {
          recordSweep(rejectedAbove ? 'shorts' : 'longs', cPx, notional, clearTime, 'cleared-cluster');
        }
        continue;
      }

      // Overhead short stop pool (Buy Stops) within +0.2% to +4.5%
      if (distPct >= 0.2 && distPct <= 4.5) {
        overheadNotional += notional;
        nearestOverheadPct = Math.min(nearestOverheadPct, distPct);
      }
      // Downside long stop pool (Sell Stops) within -4.5% to -0.2%
      else if (distPct <= -0.2 && distPct >= -4.5) {
        downsideNotional += notional;
        nearestDownsidePct = Math.max(nearestDownsidePct, distPct);
      }
    }
  }
  // Resting estimates do not suppress independently observed liquidations.
  if (Array.isArray(liquidations) && liquidations.length > 0) {
    for (let i = 0; i < liquidations.length; i++) {
      const item = liquidations[i];
      if (!item) continue;
      const cPx = Number(item.px || item.price) || 0;
      const notional = Number(item.value) || (Number(item.sz) * Number(item.px)) || 0;
      if (!Number.isFinite(cPx) || cPx <= 0 || !Number.isFinite(notional) || notional <= 0) continue;

      const t = Number(item.time) || 0;
      const tMs = timeMs(t);
      const age = now - tMs;
      if (age < -60000 || age > SIXTY_MIN_MS) continue;

      const distPct = ((cPx - px) / px) * 100;
      const absDist = Math.abs(distPct);

      const s = String(item.side || '').toUpperCase();
      const isLongLiq = s === 'SELL' || s === 'S' || s === 'A';
      const isShortLiq = s === 'BUY' || s === 'B';

      // Sweep reversal: large liquidation occurred within last 20m and price rejected back across
      const venue = String(item.venue || '').toLowerCase();
      const priceKind = String(item.priceKind || '').toLowerCase();
      const nativeExecution = (!venue || venue === 'hyperliquid') && (!priceKind || priceKind === 'execution');
      if (nativeExecution && item.priceComparable !== false && tMs > 0 && age >= 0 && age <= 20 * 60 * 1000
        && absDist <= 2.5 && notional >= 100_000) {
        if (isShortLiq && px <= cPx * 0.998 && chg < 1.0) {
          recordSweep('shorts', cPx, notional, tMs, 'executed-liquidation');
        } else if (isLongLiq && px >= cPx * 1.002 && chg > -1.0) {
          recordSweep('longs', cPx, notional, tMs, 'executed-liquidation');
        }
      }

      // Executed liquidations support rejection evidence, but are no longer
      // resting positions and cannot supply a future stop-pool magnet.
    }
  }

  const isMagnetPull = overheadNotional >= 250_000 && chg > 0.5;
  const isCascadeRisk = downsideNotional >= 250_000 && chg < -0.5;
  const dominantNotional = Math.max(overheadNotional, downsideNotional);
  const poolNotional = isMagnetPull ? overheadNotional : isCascadeRisk ? downsideNotional : dominantNotional;

  let magnetSide = 'none';
  if (isMagnetPull) {
    magnetSide = 'shorts_overhead';
  } else if (isCascadeRisk) {
    magnetSide = 'longs_below';
  } else if (overheadNotional > downsideNotional * 1.3) {
    magnetSide = 'shorts_overhead';
  } else if (downsideNotional > overheadNotional * 1.3) {
    magnetSide = 'longs_below';
  } else if (dominantNotional > 0) {
    magnetSide = 'balanced';
  }

  const selectedOverhead = isMagnetPull || (!isCascadeRisk && overheadNotional >= downsideNotional);
  const nearestDistPct = selectedOverhead ? nearestOverheadPct : nearestDownsidePct;
  let notionalScore = Math.min(65, (poolNotional / 1_000_000) * 45);
  if (Math.abs(nearestDistPct) <= 2.0) {
    notionalScore += 15;
  }

  if (isSweepReversal) {
    notionalScore = Math.max(notionalScore, 85);
  } else if (isMagnetPull || isCascadeRisk) {
    notionalScore = Math.max(notionalScore, 75);
  }

  return {
    score: Math.min(100, Math.round(notionalScore)),
    magnetSide,
    poolNotional,
    overheadNotional,
    downsideNotional,
    nearestDistPct: Number.isFinite(nearestDistPct) ? nearestDistPct : 0,
    isMagnetPull,
    isCascadeRisk,
    isSweepReversal,
    sweepSide: sweep?.side || 'none',
    sweepNotional: sweep?.notional || 0,
    sweepPrice: sweep?.price ?? null,
    sweepTime: sweep?.time ?? null,
    sweepAgeMs: sweep ? now - sweep.time : null,
    sweepRejectionPct: sweep ? ((px - sweep.price) / sweep.price) * 100 : null,
    sweepSource: sweep?.source || null,
    sweepHasConflict: sweepSides.size > 1,
  };
}

/**
 * Dynamic scaling weights engine:
 * 1. Factor intensity scaling: factors in high volatility/anomaly territory scale their weight up non-linearly.
 * 2. Regime-specific weight boosting: tests of macro VWAP resistance, VP boundaries, or stop pools boost weights.
 * 3. Multi-factor activity multiplier; correlated factors need not be independent or directionally aligned.
 */
export function computeScaledScore({
  extScore = 0,
  liqScore = 0,
  volScore = 0,
  fundScore = 0,
  vwapScore = 0,
  cvdScore = 0,
  whaleScore = 0,
  newsScore = 0,
  mispricingScore = 0,
  vpScore = 0,
  poolScore = 0,
  isTestingResist = false,
  highCarryFriction = false,
  isAbsorption = false,
  isVpBreakout = false,
  isPoolMagnet = false,
  isCvdExtreme = false,
} = {}) {
  const clamp = (v) => Math.max(0, Math.min(100, Number(v) || 0));
  const cExt = clamp(extScore);
  const cLiq = clamp(liqScore);
  const cVol = clamp(volScore);
  const cFund = clamp(fundScore);
  const cVwap = clamp(vwapScore);
  const cCvd = clamp(cvdScore);
  const cWhale = clamp(whaleScore);
  const cNews = clamp(newsScore);
  const cMis = clamp(mispricingScore);
  const cVp = clamp(vpScore);
  const cPool = clamp(poolScore);

  // Base factor weights
  let wVwap = 0.24;
  let wExt = 0.20;
  let wVol = 0.20;
  let wFund = 0.16;
  let wLiq = 0.15;
  let wCvd = cCvd > 0 ? 0.22 : 0;
  let wWhale = cWhale > 0 ? 0.12 : 0;
  let wNews = cNews > 0 ? 0.03 : 0;
  let wMis = cMis > 0 ? 0.18 : 0;
  let wVp = cVp > 0 ? 0.18 : 0;
  let wPool = cPool > 0 ? 0.12 : 0;

  // 1. Dynamic intensity scaling: structural factors scale with signal intensity;
  // real-time flow scaling is bounded so high-frequency flow cannot overpower macro structure.
  wExt *= 1 + Math.pow(cExt / 100, 1.5);
  wLiq *= 1 + 0.6 * Math.pow(cLiq / 100, 1.5);
  wVol *= 1 + Math.pow(cVol / 100, 1.5);
  wFund *= 1 + Math.pow(cFund / 100, 1.5);
  wVwap *= 1 + Math.pow(cVwap / 100, 1.5);
  if (wCvd > 0) wCvd *= 1 + Math.pow(cCvd / 100, 1.5);
  if (wWhale > 0) wWhale *= 1 + (cWhale >= 65 ? 0.9 : 0.6) * Math.pow(cWhale / 100, 1.5);
  if (wNews > 0) wNews *= 1 + Math.pow(cNews / 100, 1.5);
  if (wMis > 0) wMis *= 1 + Math.pow(cMis / 100, 1.5);
  if (wVp > 0) wVp *= 1 + Math.pow(cVp / 100, 1.5);
  if (wPool > 0) wPool *= 1 + 0.6 * Math.pow(cPool / 100, 1.5);

  // 2. Regime-specific weight boosting
  if (isTestingResist) {
    wVwap *= 1.8; // Macro VWAP resistance test commands high focus
    if (highCarryFriction) {
      wFund *= 1.6; // High carry into resistance increases squeeze/dump risk
    }
  }
  if (isAbsorption || isCvdExtreme) {
    if (wCvd > 0) wCvd *= 1.8;
    if (isAbsorption && wWhale > 0) wWhale *= 1.35;
  }
  if (isVpBreakout && wVp > 0) {
    wVp *= 1.8; // Volume Profile value area breakout commands elevated weight
  }
  if (isPoolMagnet && wPool > 0) {
    wPool *= 1.25; // Dense liquidation stop pool magnet commands bounded elevated focus
  }

  const totalWeight = wExt + wLiq + wVol + wFund + wVwap + wCvd + wWhale + wNews + wMis + wVp + wPool;
  const weighted = (
    wExt * cExt +
    wLiq * cLiq +
    wVol * cVol +
    wFund * cFund +
    wVwap * cVwap +
    wCvd * cCvd +
    wWhale * cWhale +
    wNews * cNews +
    wMis * cMis +
    wVp * cVp +
    wPool * cPool
  ) / totalWeight;

  // 3. Multi-Factor Confluence Multiplier
  // De-correlate price-only factors (ext, vwap, vp) when no non-price stream is elevated.
  const priceActive = [cExt, cVwap, cVp].filter(s => s >= 45).length;
  const nonPriceActive = [cLiq, cVol, cFund, cCvd, cWhale, cMis, cPool].filter(s => s >= 45).length;
  const activeFactors = nonPriceActive + (nonPriceActive > 0 ? priceActive : Math.min(2, priceActive));

  let confluenceMult = 1.0;
  if (activeFactors >= 5) {
    confluenceMult = 1.25;
  } else if (activeFactors === 4) {
    confluenceMult = 1.18;
  } else if (activeFactors === 3) {
    confluenceMult = 1.10;
  } else if (activeFactors === 2) {
    confluenceMult = 1.05;
  }

  // 4. Hierarchical Peak Factor
  // Higher timeframe structural & macro context factors form the base peak anchor.
  // Real-time trade flow (whale flow, stop pools) provides bounded catalyst lift.
  const structuralPeak = Math.max(cExt, cLiq, cVol, cFund, cVwap, cCvd, cMis, cVp);
  const flowPeak = Math.max(cWhale, cPool);
  const maxFactor = flowPeak <= structuralPeak
    ? structuralPeak
    : Math.round(structuralPeak + Math.min(26, (flowPeak - structuralPeak) * 0.55));

  const composite = (0.50 * maxFactor + 0.50 * weighted) * confluenceMult;
  return Math.min(100, Math.round(composite));
}

/**
 * Resolves a descriptive name, horizon, and anchor/rolling classification for a given VWAP benchmark price.
 * Clarifies whether the level is rolling (and what window) or anchored (and where anchored).
 */
export function describeVwapLevel(levelPrice, indicators = {}, coin = '') {
  const priceNum = Number(levelPrice);
  if (!Number.isFinite(priceNum) || priceNum <= 0) {
    return {
      name: 'structural VWAP',
      shortName: 'structural VWAP',
      type: 'structural',
      timeframe: 'structural',
      anchor: 'volume-weighted fair value',
      description: 'structural VWAP',
    };
  }
  const eps = 0.0005;
  const match = (val) => Number.isFinite(Number(val)) && Number(val) > 0 && Math.abs(Number(val) - priceNum) / priceNum < eps;

  if (match(indicators.avwapHigh) || match(indicators.avwaps?.avwapHigh) || match(indicators.avwapYtdHigh)) {
    const bars = indicators.highBars ?? indicators.avwaps?.highBars;
    const peakPx = indicators.avwaps?.highPrice ?? indicators.ath;
    const peakStr = peakPx > 0 ? ` at $${fmtPrice(peakPx, coin)}` : '';
    const barStr = Number.isFinite(bars) ? ` (${bars} bars ago)` : '';
    return {
      name: 'Anchor High AVWAP',
      shortName: 'Anchor High AVWAP',
      type: 'anchored',
      timeframe: 'macro cycle',
      anchor: `cycle peak${peakStr}${barStr}`,
      description: `Anchor High AVWAP (anchored to cycle peak${peakStr}${barStr})`,
    };
  }
  if (match(indicators.avwapLow) || match(indicators.avwaps?.avwapLow) || match(indicators.avwapYtdLow)) {
    const bars = indicators.lowBars ?? indicators.avwaps?.lowBars;
    const troughPx = indicators.avwaps?.lowPrice ?? indicators.atl;
    const troughStr = troughPx > 0 ? ` at $${fmtPrice(troughPx, coin)}` : '';
    const barStr = Number.isFinite(bars) ? ` (${bars} bars ago)` : '';
    return {
      name: 'Anchor Low AVWAP',
      shortName: 'Anchor Low AVWAP',
      type: 'anchored',
      timeframe: 'macro cycle',
      anchor: `cycle trough${troughStr}${barStr}`,
      description: `Anchor Low AVWAP (anchored to cycle trough${troughStr}${barStr})`,
    };
  }
  if (match(indicators.avwapYear) || match(indicators.avwaps?.avwapYear)) {
    return {
      name: 'Yearly Open Anchored VWAP (YTD)',
      shortName: 'Yearly Open AVWAP',
      type: 'anchored',
      timeframe: 'yearly (YTD)',
      anchor: 'Jan 1 00:00 UTC annual open',
      description: 'Yearly Open Anchored VWAP (YTD, anchored Jan 1 00:00 UTC open)',
    };
  }
  if (match(indicators.avwapQuarter) || match(indicators.avwaps?.avwapQuarter)) {
    return {
      name: 'Quarterly Open Anchored VWAP (QTD)',
      shortName: 'Quarterly Open AVWAP',
      type: 'anchored',
      timeframe: 'quarterly (QTD)',
      anchor: 'current quarter open 00:00 UTC',
      description: 'Quarterly Open Anchored VWAP (QTD, anchored quarter open 00:00 UTC)',
    };
  }
  if (match(indicators.avwapMonth) || match(indicators.avwaps?.avwapMonth)) {
    return {
      name: 'Monthly Open Anchored VWAP (MTD)',
      shortName: 'Monthly Open AVWAP',
      type: 'anchored',
      timeframe: 'monthly (MTD)',
      anchor: '1st of month 00:00 UTC open',
      description: 'Monthly Open Anchored VWAP (MTD, anchored 1st of month 00:00 UTC open)',
    };
  }
  if (match(indicators.avwapWeek) || match(indicators.avwaps?.avwapWeek)) {
    return {
      name: 'Weekly Open Anchored VWAP (WTD)',
      shortName: 'Weekly Open AVWAP',
      type: 'anchored',
      timeframe: 'weekly (WTD)',
      anchor: 'Monday 00:00 UTC open',
      description: 'Weekly Open Anchored VWAP (WTD, anchored Monday 00:00 UTC open)',
    };
  }
  if (match(indicators.vwap90d)) {
    return {
      name: '90D rolling VWAP',
      shortName: '90D rolling VWAP',
      type: 'rolling',
      timeframe: '90-day',
      anchor: '90-day rolling window',
      description: '90D rolling VWAP (90-day rolling window)',
    };
  }
  if (match(indicators.vwap30d)) {
    return {
      name: '30D rolling VWAP',
      shortName: '30D rolling VWAP',
      type: 'rolling',
      timeframe: '30-day',
      anchor: '30-day rolling window',
      description: '30D rolling VWAP (30-day rolling window)',
    };
  }
  if (match(indicators.vwap7d)) {
    return {
      name: '7D rolling VWAP',
      shortName: '7D rolling VWAP',
      type: 'rolling',
      timeframe: '7-day',
      anchor: '7-day rolling window',
      description: '7D rolling VWAP (7-day rolling window)',
    };
  }
  if (match(indicators.sessionVwapDaily)) {
    return {
      name: 'Daily Session VWAP',
      shortName: 'Daily Session VWAP',
      type: 'anchored',
      timeframe: 'daily session',
      anchor: '00:00 UTC session open',
      description: 'Daily Session VWAP (anchored 00:00 UTC daily session open)',
    };
  }
  return {
    name: 'structural VWAP',
    shortName: 'structural VWAP',
    type: 'structural',
    timeframe: 'multi-day',
    anchor: 'volume-weighted benchmark',
    description: 'structural VWAP',
  };
}

/**
 * Classifies signal stage between Early DCA (extreme move without confirmation)
 * and Confirmed (signal has verified support/resistance & confirmed directional trade).
 */
export function classifySignalStage({
  coin = '',
  archetype,
  setupDirection,
  setupEvidence,
  currentPx = 0,
  change24h = 0,
  extScore = 0,
  volScore = 0,
  fundScore = 0,
  vwapMetrics = {},
  vpData = {},
  cvdData = {},
  poolData = {},
  whaleData = {},
  activeIndicators = {},
  isUpsideClimax = false,
  isDownsideClimax = false,
  isBottomReversal = false,
  isExtendedRecovery = false,
  isTopBreakdown = false,
  isTopPullback = false,
  isBreakingOut30d = false,
  isBreakingDown30d = false,
  isHealthyMomentum = false,
  isHealthyMomentumShort = false,
  isVpVahBreak = false,
  isVpValBreak = false,
  isLiqSweepReversal = false,
  isWhaleAbsorption = false,
  isWhaleAbsorptionShort = false,
  hasShortSqueezeExecution = false,
  hasLongSqueezeExecution = false,
  isTesting30dResist = false,
  isTesting90dResist = false,
  isTesting7dSupport = false,
  isTesting90dSupport = false,
  isTestingAvwapHigh = false,
  isReclaimingAvwapHigh = false,
  isTestingAvwapLow = false,
  isLosingAvwapLow = false,
  hasAvwapResist = false,
  resolvedAth = null,
  resolvedAtl = null,
  vwap30d = null,
  vwap7d = null,
  avwapHigh = null,
  avwapLow = null,
  activeCandle = null,
  isAvwapBullStack = false,
  isAvwapBearStack = false,
  isMacroBullStack = false,
  isMacroBearStack = false,
  activeVwapSupportLevel = null,
  activeVwapResistLevel = null,
}) {
  const hasConflict = setupEvidence?.hasConflict === true
    || setupEvidence?.confirmation === 'contested'
    || setupEvidence?.presentation === 'watch';

  if (setupDirection === 'neutral' || archetype === ARCHETYPES.WATCH || hasConflict) {
    let reason = 'Market structure is developing or evidence is contested; directional confirmation is pending.';
    if (hasConflict) {
      reason = `Contested/conflicting evidence: ${(setupEvidence?.conflicts || []).join('; ') || 'opposing orderflow/signals'}.`;
    } else if (archetype === ARCHETYPES.VOL_SQUEEZE) {
      reason = 'Volatility compression squeeze; direction and breakout confirmation pending.';
    } else if (archetype === ARCHETYPES.HIGH_TURNOVER) {
      reason = 'Elevated volume turnover without net directional breakout; direction pending.';
    }
    const watchLevel = (archetype === ARCHETYPES.VWAP_RESIST ? activeVwapResistLevel : (archetype === ARCHETYPES.VWAP_SUPPORT ? activeVwapSupportLevel : null)) || null;
    return {
      stage: SIGNAL_STAGES.NEUTRAL_WATCH,
      stageLabel: 'WATCH',
      reason,
      invalidationPrice: null,
      supportResistanceLevel: watchLevel,
      tacticalPlay: 'Stand aside or monitor for a confirmed directional break / structural defense.',
      isConfirmed: false,
      isEarlyDca: false,
      executionProfile: {
        stage: SIGNAL_STAGES.NEUTRAL_WATCH,
        type: 'watch',
        invalidationPrice: null,
        supportResistanceLevel: watchLevel,
        guidance: reason,
      },
    };
  }

  // Multi-horizon stack helpers
  const isMultiHorizonLong = (activeIndicators?.isAvwapBullStack === true || isAvwapBullStack === true)
    || (activeIndicators?.isMacroBullStack === true || isMacroBullStack === true)
    || isReclaimingAvwapHigh === true;
  const isMultiHorizonShort = (activeIndicators?.isAvwapBearStack === true || isAvwapBearStack === true)
    || (activeIndicators?.isMacroBearStack === true || isMacroBearStack === true)
    || isLosingAvwapLow === true;

  // 1. CONFIRMED DIRECTIONAL PIPELINE (Early Confirm -> Mid Confirm -> Late Confirm)
  let isBaseConfirmed = false;
  let confirmLevel = 'mid'; // 'early', 'mid', or 'late'
  let confirmedReason = '';
  let invalidationPrice = null;
  let supportResistanceLevel = null;

  const hasCvdHeadwind = Boolean(setupEvidence?.hasCvdHeadwind);
  if (!hasCvdHeadwind) {
    if (archetype === ARCHETYPES.BREAKOUT_LONG) {
    isBaseConfirmed = true;
    const sigma30d = Number(activeIndicators?.sigma30d) || null;
    supportResistanceLevel = isReclaimingAvwapHigh ? avwapHigh : vwap30d;
    const sigmaBuffer = sigma30d ? 0.60 * sigma30d : (supportResistanceLevel ? supportResistanceLevel * 0.01 : currentPx * 0.01);
    invalidationPrice = supportResistanceLevel ? Math.min(supportResistanceLevel - sigmaBuffer, currentPx * 0.97) : currentPx * 0.97;
    if (isMultiHorizonLong) {
      confirmLevel = 'late';
      const levelName = isReclaimingAvwapHigh ? 'Anchor High AVWAP' : '30D rolling VWAP';
      confirmedReason = `Confirmed macro breakout with multi-horizon stack alignment above ${levelName} ($${fmtPrice(supportResistanceLevel, coin)}).`;
    } else {
      confirmLevel = 'mid';
      confirmedReason = isReclaimingAvwapHigh
        ? `Confirmed reclaim of Anchor High VWAP ($${fmtPrice(avwapHigh, coin)}) with sustained bullish expansion.`
        : `Confirmed breakout above 30D rolling VWAP ($${fmtPrice(vwap30d, coin)}) with volume confirmation.`;
    }
  } else if (archetype === ARCHETYPES.BREAKDOWN_SHORT) {
    isBaseConfirmed = true;
    const sigma30d = Number(activeIndicators?.sigma30d) || null;
    supportResistanceLevel = isLosingAvwapLow ? avwapLow : vwap30d;
    const sigmaBuffer = sigma30d ? 0.60 * sigma30d : (supportResistanceLevel ? supportResistanceLevel * 0.01 : currentPx * 0.01);
    invalidationPrice = supportResistanceLevel ? Math.max(supportResistanceLevel + sigmaBuffer, currentPx * 1.03) : currentPx * 1.03;
    if (isMultiHorizonShort) {
      confirmLevel = 'late';
      const levelName = isLosingAvwapLow ? 'Anchor Low AVWAP' : '30D rolling VWAP';
      confirmedReason = `Confirmed macro breakdown with multi-horizon stack alignment below ${levelName} ($${fmtPrice(supportResistanceLevel, coin)}).`;
    } else {
      confirmLevel = 'mid';
      confirmedReason = isLosingAvwapLow
        ? `Confirmed breakdown below Anchor Low VWAP ($${fmtPrice(avwapLow, coin)}) with downward expansion.`
        : `Confirmed breakdown below 30D rolling VWAP ($${fmtPrice(vwap30d, coin)}) with volume confirmation.`;
    }
  } else if (archetype === ARCHETYPES.TOP_BREAKDOWN) {
    isBaseConfirmed = true;
    confirmLevel = 'mid';
    const sigma30d = Number(activeIndicators?.sigma30d) || null;
    supportResistanceLevel = vpData?.poc > 0 ? vpData.poc : (vwap30d > 0 ? vwap30d : null);
    const sigmaBuffer = sigma30d ? 0.60 * sigma30d : (supportResistanceLevel ? supportResistanceLevel * 0.01 : currentPx * 0.01);
    invalidationPrice = supportResistanceLevel ? Math.max(supportResistanceLevel + sigmaBuffer, currentPx * 1.03) : currentPx * 1.03;
    const v30Str = vwap30d > 0 ? ` ($${fmtPrice(vwap30d, coin)})` : '';
    const pocStr = vpData?.poc > 0 ? ` ($${fmtPrice(vpData.poc, coin)})` : '';
    confirmedReason = `Confirmed structural breakdown below 30D rolling VWAP${v30Str} and Value Area POC${pocStr} from macro cycle highs.`;
  } else if (archetype === ARCHETYPES.VP_VAH_BREAK) {
    isBaseConfirmed = true;
    confirmLevel = isMultiHorizonLong ? 'late' : 'mid';
    const sigma30d = Number(activeIndicators?.sigma30d) || null;
    supportResistanceLevel = vpData?.vah || null;
    const sigmaBuffer = sigma30d ? 0.60 * sigma30d : (supportResistanceLevel ? supportResistanceLevel * 0.01 : currentPx * 0.01);
    invalidationPrice = supportResistanceLevel ? Math.min(supportResistanceLevel - sigmaBuffer, currentPx * 0.97) : currentPx * 0.97;
    confirmedReason = `Confirmed auction expansion above Value Area High ($${fmtPrice(vpData?.vah, coin)}).`;
  } else if (archetype === ARCHETYPES.VP_VAL_BREAK) {
    isBaseConfirmed = true;
    confirmLevel = isMultiHorizonShort ? 'late' : 'mid';
    const sigma30d = Number(activeIndicators?.sigma30d) || null;
    supportResistanceLevel = vpData?.val || null;
    const sigmaBuffer = sigma30d ? 0.60 * sigma30d : (supportResistanceLevel ? supportResistanceLevel * 0.01 : currentPx * 0.01);
    invalidationPrice = supportResistanceLevel ? Math.max(supportResistanceLevel + sigmaBuffer, currentPx * 1.03) : currentPx * 1.03;
    confirmedReason = `Confirmed auction failure and breakdown below Value Area Low ($${fmtPrice(vpData?.val, coin)}).`;
  } else if (archetype === ARCHETYPES.MOMENTUM_LONG) {
    isBaseConfirmed = true;
    confirmLevel = Math.abs(change24h) >= 4.0 || isMultiHorizonLong ? 'late' : 'mid';
    supportResistanceLevel = vwap7d > 0 ? vwap7d : null;
    invalidationPrice = supportResistanceLevel ? Math.min(currentPx * 0.985, supportResistanceLevel * 0.985) : currentPx * 0.96;
    confirmedReason = `Confirmed upward trend momentum (+${change24h.toFixed(1)}% 24h) with strong volume turnover.`;
  } else if (archetype === ARCHETYPES.MOMENTUM_SHORT) {
    isBaseConfirmed = true;
    confirmLevel = Math.abs(change24h) >= 4.0 || isMultiHorizonShort ? 'late' : 'mid';
    supportResistanceLevel = vwap7d > 0 ? vwap7d : null;
    invalidationPrice = supportResistanceLevel ? Math.max(currentPx * 1.015, supportResistanceLevel * 1.015) : currentPx * 1.04;
    confirmedReason = `Confirmed downward trend momentum (${change24h.toFixed(1)}% 24h) with strong volume turnover.`;
  } else if (archetype === ARCHETYPES.ABSORPTION_LONG) {
    isBaseConfirmed = true;
    confirmLevel = 'early';
    supportResistanceLevel = Number(activeIndicators?.lastWhaleMarker?.price) || null;
    invalidationPrice = supportResistanceLevel ? Math.min(currentPx * 0.985, supportResistanceLevel * 0.985) : currentPx * 0.97;
    confirmedReason = `Confirmed sell-print absorption: buyer taker flow pushed price above qualifying large print ($${fmtPrice(supportResistanceLevel, coin)}).`;
  } else if (archetype === ARCHETYPES.ABSORPTION_SHORT) {
    isBaseConfirmed = true;
    confirmLevel = 'early';
    supportResistanceLevel = Number(activeIndicators?.lastWhaleMarker?.price) || null;
    invalidationPrice = supportResistanceLevel ? Math.max(currentPx * 1.015, supportResistanceLevel * 1.015) : currentPx * 1.03;
    confirmedReason = `Confirmed buy-print absorption: seller taker flow pushed price below qualifying large print ($${fmtPrice(supportResistanceLevel, coin)}).`;
  } else if (archetype === ARCHETYPES.LIQ_SWEEP_REV && poolData?.isSweepReversal) {
    isBaseConfirmed = true;
    confirmLevel = 'early';
    supportResistanceLevel = poolData.sweepPrice || null;
    invalidationPrice = setupDirection === 'long'
      ? (supportResistanceLevel ? Math.min(currentPx * 0.985, supportResistanceLevel * 0.99) : currentPx * 0.98)
      : (supportResistanceLevel ? Math.max(currentPx * 1.015, supportResistanceLevel * 1.01) : currentPx * 1.02);
    confirmedReason = `Confirmed liquidity sweep reversal: resting stops swept at $${fmtPrice(poolData.sweepPrice, coin)} with immediate directional rejection.`;
  } else if ([ARCHETYPES.SHORT_SQUEEZE, ARCHETYPES.LONG_SQUEEZE].includes(archetype) && (hasShortSqueezeExecution || hasLongSqueezeExecution)) {
    isBaseConfirmed = true;
    confirmLevel = 'mid';
    supportResistanceLevel = currentPx > 0 ? (setupDirection === 'long' ? currentPx * 0.97 : currentPx * 1.03) : null;
    invalidationPrice = supportResistanceLevel;
    confirmedReason = `Confirmed ${setupDirection === 'long' ? 'short' : 'long'} squeeze: recent executed liquidation burst verified forced covering.`;
  } else if (archetype === ARCHETYPES.BOTTOM_REV && (volScore >= 45 || isWhaleAbsorption || (vwap30d && currentPx > vwap30d))) {
    isBaseConfirmed = true;
    confirmLevel = 'early';
    const cLow = Number(activeCandle?.low ?? activeCandle?.l) || 0;
    supportResistanceLevel = (cLow > 0 && cLow < currentPx) ? cLow : (resolvedAtl || currentPx * 0.95);
    invalidationPrice = Math.max(currentPx * 0.93, Math.min(currentPx * 0.98, supportResistanceLevel * 0.985));
    confirmedReason = `Confirmed bottom reversal: strong volume expansion off macro lows with base defense.`;
  } else if (archetype === ARCHETYPES.RECOVERY_RALLY && (volScore >= 45 || isWhaleAbsorption || (vwap30d && currentPx > vwap30d))) {
    isBaseConfirmed = true;
    confirmLevel = 'mid';
    supportResistanceLevel = vpData?.vah || vwap30d || null;
    invalidationPrice = supportResistanceLevel ? Math.max(currentPx * 0.93, Math.min(currentPx * 0.98, supportResistanceLevel * 0.97)) : currentPx * 0.94;
    confirmedReason = `Confirmed recovery rally: sustained expansion above recent value with active volume support.`;
  } else if (archetype === ARCHETYPES.CLIMAX_TOP && activeCandle && (activeCandle.close < activeCandle.open || activeCandle.c < activeCandle.o)) {
    isBaseConfirmed = true;
    confirmLevel = 'early';
    const cHigh = Number(activeCandle.high ?? activeCandle.h) || 0;
    supportResistanceLevel = Math.max(cHigh || 0, currentPx);
    invalidationPrice = cHigh > 0
      ? Math.max(currentPx * 1.015, Math.min(currentPx * 1.08, cHigh * 1.005))
      : currentPx * 1.02;
    confirmedReason = 'Confirmed exhaustion top: bearish rejection candle printed off highs.';
  } else if (archetype === ARCHETYPES.CLIMAX_BOTTOM && activeCandle && (activeCandle.close > activeCandle.open || activeCandle.c > activeCandle.o)) {
    isBaseConfirmed = true;
    confirmLevel = 'early';
    const cLow = Number(activeCandle.low ?? activeCandle.l) || 0;
    supportResistanceLevel = Math.min(cLow > 0 ? cLow : currentPx, currentPx);
    invalidationPrice = cLow > 0
      ? Math.min(currentPx * 0.985, Math.max(currentPx * 0.92, cLow * 0.995))
      : currentPx * 0.98;
    confirmedReason = 'Confirmed capitulation bottom: bullish reversal candle printed off lows.';
  } else if (archetype === ARCHETYPES.VWAP_SUPPORT && activeCandle && (activeCandle.close > activeCandle.open || activeCandle.c > activeCandle.o) && setupDirection === 'long') {
    const ref = activeVwapSupportLevel || vwap30d || vwap7d || currentPx;
    const cLow = Number(activeCandle.low ?? activeCandle.l) || 0;
    // Reaction candle must have actually reached the support level (within 50 bps or pierced)
    const hasTestedSupport = cLow > 0 ? (cLow <= ref * 1.005) : (currentPx <= ref * 1.005);
    if (hasTestedSupport) {
      isBaseConfirmed = true;
      confirmLevel = 'early';
      const sigma30d = Number(activeIndicators?.sigma30d) || null;
      supportResistanceLevel = ref;
      const sigmaBuffer = sigma30d ? 0.60 * sigma30d : ref * 0.015;
      const rawInv = Math.min(ref - sigmaBuffer, cLow ? cLow * 0.995 : currentPx * 0.97);
      invalidationPrice = Math.min(currentPx * 0.99, Math.max(currentPx * 0.95, rawInv));
      const vwapInfo = describeVwapLevel(supportResistanceLevel, {
        ...activeIndicators,
        vwap30d,
        vwap7d,
        avwapHigh,
        avwapLow,
      }, coin);
      confirmedReason = `Confirmed VWAP support bounce: bullish reaction candle printed off ${vwapInfo.description} ($${fmtPrice(supportResistanceLevel, coin)}).`;
    }
  } else if (archetype === ARCHETYPES.VWAP_RESIST && activeCandle && (activeCandle.close < activeCandle.open || activeCandle.c < activeCandle.o) && setupDirection === 'short') {
    const ref = activeVwapResistLevel || vwap30d || vwap7d || currentPx;
    const cHigh = Number(activeCandle.high ?? activeCandle.h) || 0;
    // Reaction candle must have actually reached the resistance level (within 50 bps or pierced)
    const hasTestedResist = cHigh > 0 ? (cHigh >= ref * 0.995) : (currentPx >= ref * 0.995);
    if (hasTestedResist) {
      isBaseConfirmed = true;
      confirmLevel = 'early';
      const sigma30d = Number(activeIndicators?.sigma30d) || null;
      supportResistanceLevel = ref;
      const sigmaBuffer = sigma30d ? 0.60 * sigma30d : ref * 0.015;
      const rawInv = Math.max(ref + sigmaBuffer, cHigh ? cHigh * 1.005 : currentPx * 1.03);
      invalidationPrice = Math.max(currentPx * 1.01, Math.min(currentPx * 1.05, rawInv));
      const vwapInfo = describeVwapLevel(supportResistanceLevel, {
        ...activeIndicators,
        vwap30d,
        vwap7d,
        avwapHigh,
        avwapLow,
      }, coin);
      confirmedReason = `Confirmed VWAP resistance rejection: bearish reaction candle printed off ${vwapInfo.description} ($${fmtPrice(supportResistanceLevel, coin)}).`;
    }
  }
}

  if (isBaseConfirmed) {
    const stage = confirmLevel === 'late'
      ? SIGNAL_STAGES.LATE_CONFIRM
      : confirmLevel === 'early'
      ? SIGNAL_STAGES.EARLY_CONFIRM
      : SIGNAL_STAGES.MID_CONFIRM;
    const stageLabel = confirmLevel === 'late'
      ? 'LATE CONFIRM'
      : confirmLevel === 'early'
      ? 'EARLY CONFIRM'
      : 'MID CONFIRM';
    const trailingRef = invalidationPrice ? `$${fmtPrice(invalidationPrice, coin)}` : (vwap7d ? `$${fmtPrice(vwap7d, coin)}` : 'moving average');
    const tacticalPlay = confirmLevel === 'late'
      ? `Late Confirm: Mature trend expansion with multi-horizon stack alignment. Ride continuation with trailing stop along 7D rolling VWAP (${trailingRef}).`
      : confirmLevel === 'early'
      ? `Early Confirm: Initial reversal pivot / level defense verified by orderflow. Enter with tight stop anchored behind pivot (${invalidationPrice ? '$' + fmtPrice(invalidationPrice, coin) : 'pivot level'}).`
      : `Mid Confirm: Structural breakout/breakdown confirmed with volume expansion. Enter with technical stop anchored behind broken level (${invalidationPrice ? '$' + fmtPrice(invalidationPrice, coin) : 'broken level'}).`;

    return {
      stage,
      stageLabel,
      reason: confirmedReason,
      invalidationPrice,
      supportResistanceLevel,
      tacticalPlay,
      isConfirmed: true,
      isEarlyDca: false,
      executionProfile: {
        stage,
        type: 'confirmed_directional',
        invalidationPrice,
        supportResistanceLevel,
        guidance: `Confirmed directional trade. Place stop-loss around ${invalidationPrice ? '$' + fmtPrice(invalidationPrice, coin) : 'invalidation level'}.`,
      },
    };
  }

  // 2. DCA SCALE-IN PIPELINE (Early DCA -> Mid DCA -> Late DCA)
  let dcaLevel = 'early'; // 'early', 'mid', or 'late'
  let earlyReason = '';
  let dcaBoundaryPrice = null;

  const isFloor = cvdData?.isExtremeFloor || (cvdData?.cvdValue !== null && cvdData?.cvdValue <= -0.80);
  const isCeil = cvdData?.isExtremeCeiling || (cvdData?.cvdValue !== null && cvdData?.cvdValue >= 0.80);

  if (archetype === ARCHETYPES.CLIMAX_BOTTOM) {
    dcaLevel = 'early';
    earlyReason = `Capitulation flush (${change24h.toFixed(1)}% 24h); knife is moving without verified support base. Scale-in Tranche 1.`;
    const nearAtl = (resolvedAtl && resolvedAtl >= currentPx * 0.85) ? resolvedAtl : null;
    dcaBoundaryPrice = Math.max(currentPx * 0.88, nearAtl ? Math.min(currentPx * 0.94, nearAtl * 0.95) : currentPx * 0.90);
  } else if (archetype === ARCHETYPES.CLIMAX_TOP) {
    dcaLevel = 'early';
    earlyReason = `Parabolic blow-off pump (+${change24h.toFixed(1)}% 24h); upside exhaustion anticipation without confirmed bearish reversal bar. Short ladder Tranche 1.`;
    const nearAth = (resolvedAth && resolvedAth <= currentPx * 1.15) ? resolvedAth : null;
    dcaBoundaryPrice = Math.min(currentPx * 1.12, nearAth ? Math.max(currentPx * 1.06, nearAth * 1.05) : currentPx * 1.10);
  } else if (archetype === ARCHETYPES.LIQ_FLUSH) {
    dcaLevel = 'early';
    earlyReason = `Liquidation waterfall cascade (${change24h.toFixed(1)}% 24h); orderbook under stress; rebound unconfirmed. Scale-in Tranche 1.`;
    dcaBoundaryPrice = currentPx * 0.92;
  } else if (archetype === ARCHETYPES.EXTENDED && (Math.abs(change24h) >= 15.0 || extScore >= 80)) {
    dcaLevel = 'early';
    earlyReason = `Acute multi-sigma baseline displacement (${change24h >= 0 ? '+' : ''}${change24h.toFixed(1)}%); mean-reversion anticipation. Scale-in Tranche 1.`;
    dcaBoundaryPrice = change24h > 0 ? currentPx * 1.08 : currentPx * 0.92;
  } else if ([ARCHETYPES.CVD_LONG, ARCHETYPES.CVD_SHORT].includes(archetype) && (isFloor || isCeil)) {
    dcaLevel = 'early';
    const extDesc = isFloor ? 'extreme CVD discount floor' : 'extreme CVD premium ceiling';
    earlyReason = `Acute statistical price/volume dislocation (${extDesc}); reversal unconfirmed. Scale-in Tranche 1.`;
    dcaBoundaryPrice = setupDirection === 'long' ? currentPx * 0.93 : currentPx * 1.07;
  } else if (archetype === ARCHETYPES.BOTTOM_REV) {
    dcaLevel = 'late';
    earlyReason = `Base formation in macro lower range (${change24h >= 0 ? '+' : ''}${change24h.toFixed(1)}% 24h); volume expansion pending. Scale-in Tranche 3.`;
    const cLow = Number(activeCandle?.low ?? activeCandle?.l) || 0;
    const nearAtl = (resolvedAtl && resolvedAtl >= currentPx * 0.85) ? resolvedAtl : null;
    supportResistanceLevel = (cLow > 0 && cLow < currentPx && cLow >= currentPx * 0.85) ? cLow : (nearAtl || null);
    const ref = supportResistanceLevel || currentPx * 0.95;
    dcaBoundaryPrice = Math.max(currentPx * 0.90, Math.min(currentPx * 0.95, ref * 0.97));
  } else if (archetype === ARCHETYPES.RECOVERY_RALLY) {
    dcaLevel = 'late';
    const v30Str = vwap30d > 0 ? ` / 30D rolling VWAP ($${fmtPrice(vwap30d, coin)})` : '';
    earlyReason = `Extended recovery rally in lower historical range (+${change24h.toFixed(1)}% 24h); pullback to recent value${v30Str} unconfirmed. Scale-in Tranche 3 near value support.`;
    supportResistanceLevel = vpData?.vah || vwap30d || null;
    dcaBoundaryPrice = supportResistanceLevel ? Math.max(currentPx * 0.88, Math.min(currentPx * 0.95, supportResistanceLevel * 0.96)) : currentPx * 0.92;
  } else if (archetype === ARCHETYPES.LIQ_MAGNET) {
    dcaLevel = 'late';
    earlyReason = `Price magnetizing toward resting stop pool; sweep anticipation near inflection. Scale-in Tranche 3.`;
    supportResistanceLevel = poolData?.nearestPoolPrice || null;
    dcaBoundaryPrice = setupDirection === 'long' ? currentPx * 0.95 : currentPx * 1.05;
  } else if ([ARCHETYPES.CVD_LONG, ARCHETYPES.CVD_SHORT].includes(archetype) && Math.abs(change24h) <= 2.5) {
    dcaLevel = 'late';
    earlyReason = `Absorption / divergence consolidating near support/resistance (${change24h >= 0 ? '+' : ''}${change24h.toFixed(1)}% 24h); base ripening. Scale-in Tranche 3.`;
    dcaBoundaryPrice = setupDirection === 'long' ? currentPx * 0.95 : currentPx * 1.05;
  } else if (archetype === ARCHETYPES.VWAP_SUPPORT) {
    dcaLevel = 'mid';
    const sigma30d = Number(activeIndicators?.sigma30d) || null;
    supportResistanceLevel = activeVwapSupportLevel || vwap7d || vwap30d || null;
    const ref = supportResistanceLevel || currentPx;
    const sigmaBuffer = sigma30d ? 0.60 * sigma30d : ref * 0.015;
    dcaBoundaryPrice = Math.min(ref - sigmaBuffer, currentPx * 0.97);
    const vwapInfo = describeVwapLevel(ref, {
      ...activeIndicators,
      vwap30d,
      vwap7d,
      avwapHigh,
      avwapLow,
    }, coin);
    earlyReason = hasCvdHeadwind
      ? `Testing ${vwapInfo.description} ($${fmtPrice(ref, coin)}) support in macro trend; weekly CVD trend is lagging. Scale-in Tranche 2 into support ($${fmtPrice(ref, coin)}); await confirmation candle.`
      : `Testing ${vwapInfo.description} ($${fmtPrice(ref, coin)}) support ${change24h <= 0 ? 'on pullback' : 'on consolidation'}; hold and bounce unconfirmed. Scale-in Tranche 2 into support.`;
  } else if (archetype === ARCHETYPES.VWAP_RESIST) {
    dcaLevel = 'mid';
    const sigma30d = Number(activeIndicators?.sigma30d) || null;
    supportResistanceLevel = activeVwapResistLevel || vwap30d || vwap7d || null;
    const ref = supportResistanceLevel || currentPx;
    const sigmaBuffer = sigma30d ? 0.60 * sigma30d : ref * 0.015;
    dcaBoundaryPrice = Math.max(ref + sigmaBuffer, currentPx * 1.03);
    const vwapInfo = describeVwapLevel(ref, {
      ...activeIndicators,
      vwap30d,
      vwap7d,
      avwapHigh,
      avwapLow,
    }, coin);
    earlyReason = hasCvdHeadwind
      ? `Testing ${vwapInfo.description} ($${fmtPrice(ref, coin)}) resistance in macro trend; weekly CVD trend is lagging. Short ladder Tranche 2 into resistance ($${fmtPrice(ref, coin)}); await confirmation candle.`
      : `Testing ${vwapInfo.description} ($${fmtPrice(ref, coin)}) resistance ${change24h >= 0 ? 'on rally' : 'from below'}; rejection unconfirmed. Short ladder Tranche 2 into resistance.`;
  } else if (archetype === ARCHETYPES.VP_RANGE_FADE) {
    dcaLevel = 'mid';
    earlyReason = `Testing Value Area edge (${vpData?.isTestingVah ? 'VAH' : 'VAL'}); mean-reversion fade unconfirmed. Scale-in Tranche 2.`;
    supportResistanceLevel = vpData?.isTestingVah ? vpData?.vah : vpData?.val;
    dcaBoundaryPrice = vpData?.isTestingVah ? (vpData?.vah ? Math.max(currentPx * 1.02, vpData.vah * 1.03) : currentPx * 1.03) : (vpData?.val ? Math.min(currentPx * 0.98, vpData.val * 0.97) : currentPx * 0.97);
  } else if (archetype === ARCHETYPES.TOP_PULLBACK) {
    dcaLevel = 'mid';
    earlyReason = `Pullback from upper range (${change24h.toFixed(1)}% 24h); structural levels unbroken. Scale-in Tranche 2.`;
    dcaBoundaryPrice = currentPx * 1.04;
  } else if ([ARCHETYPES.SHORT_SQUEEZE, ARCHETYPES.LONG_SQUEEZE].includes(archetype)) {
    dcaLevel = 'mid';
    earlyReason = `Squeeze risk from extreme predicted funding (${fundScore >= 30 ? (setupEvidence?.funding ? setupEvidence.funding.toFixed(3) + '%/h' : 'elevated') : 'high'}); liquidation burst unconfirmed. Tranche 2.`;
    dcaBoundaryPrice = setupDirection === 'long' ? currentPx * 0.95 : currentPx * 1.05;
  } else if (archetype === ARCHETYPES.EXTENDED) {
    dcaLevel = 'mid';
    earlyReason = `Moderate baseline extension (${change24h >= 0 ? '+' : ''}${change24h.toFixed(1)}%); mean-reversion anticipation. Scale-in Tranche 2.`;
    dcaBoundaryPrice = change24h > 0 ? currentPx * 1.06 : currentPx * 0.94;
  } else if ([ARCHETYPES.CVD_LONG, ARCHETYPES.CVD_SHORT].includes(archetype)) {
    dcaLevel = 'mid';
    earlyReason = `CVD divergence developing; directional reversal unconfirmed. Scale-in Tranche 2.`;
    dcaBoundaryPrice = setupDirection === 'long' ? currentPx * 0.94 : currentPx * 1.06;
  } else if ([ARCHETYPES.WHALE_ACCUMULATION, ARCHETYPES.WHALE_DISTRIBUTION].includes(archetype)) {
    dcaLevel = 'late';
    earlyReason = archetype === ARCHETYPES.WHALE_ACCUMULATION
      ? `Whale accumulation in progress (${whaleData?.evidenceSource === 'print' ? 'large buy print' : 'buy-dominant flow'}); breakout unconfirmed. Scale-in Tranche 3.`
      : `Whale distribution in progress (${whaleData?.evidenceSource === 'print' ? 'large sell print' : 'sell-dominant flow'}); breakdown unconfirmed. Short ladder Tranche 3.`;
    supportResistanceLevel = Number(activeIndicators?.lastWhaleMarker?.price) || null;
    dcaBoundaryPrice = setupDirection === 'long'
      ? (supportResistanceLevel ? Math.min(currentPx * 0.95, supportResistanceLevel * 0.96) : currentPx * 0.95)
      : (supportResistanceLevel ? Math.max(currentPx * 1.05, supportResistanceLevel * 1.04) : currentPx * 1.05);
  } else {
    dcaLevel = 'mid';
    earlyReason = `Developing tactical opportunity (${change24h >= 0 ? '+' : ''}${change24h.toFixed(1)}% 24h); structural confirmation pending. Scale-in Tranche 2.`;
    dcaBoundaryPrice = setupDirection === 'long' ? currentPx * 0.94 : currentPx * 1.06;
  }

  const stage = dcaLevel === 'late'
    ? SIGNAL_STAGES.LATE_DCA
    : dcaLevel === 'mid'
    ? SIGNAL_STAGES.MID_DCA
    : SIGNAL_STAGES.EARLY_DCA;
  const stageLabel = dcaLevel === 'late'
    ? 'LATE DCA'
    : dcaLevel === 'mid'
    ? 'MID DCA'
    : 'EARLY DCA';
  const dcaStr = dcaBoundaryPrice ? `$${fmtPrice(dcaBoundaryPrice, coin)}` : 'predefined risk budget';
  const tacticalPlay = dcaLevel === 'early'
    ? `Early DCA: Acute momentum dislocation without stabilization. Scale in with initial tranche (25-30%); prepare safety order grid capped at ${dcaStr}.`
    : dcaLevel === 'mid'
    ? `Mid DCA: Level test or decelerating extension. Deploy secondary safety order tranche (Tranche 2); boundary at ${dcaStr}.`
    : `Late DCA: Base formation / absorption in progress near inflection point. Position final scaling tranche (Tranche 3); boundary at ${dcaStr}.`;

  return {
    stage,
    stageLabel,
    reason: earlyReason,
    invalidationPrice: dcaBoundaryPrice,
    supportResistanceLevel,
    tacticalPlay,
    isConfirmed: false,
    isEarlyDca: true,
    executionProfile: {
      stage,
      type: 'dca_scale',
      invalidationPrice: dcaBoundaryPrice,
      supportResistanceLevel,
      guidance: `DCA scaling setup (${stageLabel}). Deploy safety order grid or wait for base formation. Invalidation/exhaustion threshold: ${dcaStr}.`,
    },
  };
}

/**
 * Synthesizes individual factor scores into a Composite Opportunity Score [0, 100]
 * and classifies the opportunity into a tactical trading archetype.
 */
export function classifyOpportunity({
  coin,
  change24h = 0,
  currentPx = 0,
  markPx = 0,
  dayNtlVlm = 0,
  oi = 0,
  funding = 0,
  liquidations = [],
  vwap = null,
  vwapBands = null,
  mispricingDeviation = 0,
  activeIndicators = null,
  cvdValue = null,
  flowEntry = null,
  whaleFlowEntry = null,
  newsItems = [],
  ath = null,
  atl = null,
  monthlyVp = null,
  quarterlyVp = null,
  liquidityClusters = [],
  cvdOscillatorValue = null,
  sessionVwap = null,
  activeCopilotSignal = null,
  activeJevSignal = null,
  candleContextReady = null,
  compressionCandles = [],
  weeklyCvd = null,
  activeCandle = null,
  now = Date.now(),
}) {
  const effectiveCopilotSignal = activeCopilotSignal || activeJevSignal;
  change24h = finiteNumber(change24h);
  currentPx = Math.max(0, finiteNumber(currentPx));
  markPx = Math.max(0, finiteNumber(markPx));
  dayNtlVlm = Math.max(0, finiteNumber(dayNtlVlm));
  oi = Math.max(0, finiteNumber(oi));
  funding = finiteNumber(funding);
  mispricingDeviation = finiteNumber(mispricingDeviation);
  const extScore = computeExtScore(change24h);
  const liqData = computeLiqScore(liquidations, dayNtlVlm, now);
  const volScore = computeVolScore(dayNtlVlm, oi);
  const fundScore = computeFundScore(funding);

  // Evaluate multi-horizon Volume Profile & Liquidity Clusters
  const activeMonthlyVp = monthlyVp || activeIndicators?.monthlyVp || activeIndicators?.volumeProfile || null;
  const activeQuarterlyVp = quarterlyVp || activeIndicators?.quarterlyVp || null;
  const activeClusters = (Array.isArray(liquidityClusters) && liquidityClusters.length > 0)
    ? liquidityClusters
    : (Array.isArray(activeIndicators?.liquidationClusters) ? activeIndicators.liquidationClusters : []);
  const activeCvdOsc = cvdOscillatorValue !== null && cvdOscillatorValue !== undefined
    ? Number(cvdOscillatorValue)
    : (Number.isFinite(activeIndicators?.cvdOscillatorValue) ? activeIndicators.cvdOscillatorValue : null);
  const activeSessionVwap = sessionVwap !== null && sessionVwap !== undefined
    ? Number(sessionVwap)
    : (Number.isFinite(activeIndicators?.sessionVwapDaily) ? activeIndicators.sessionVwapDaily : null);
  const activeWeeklyCvd = weeklyCvd || activeIndicators?.weeklyCvd || null;

  const effectiveVwap = (vwap !== null && Number(vwap) > 0)
    ? Number(vwap)
    : (activeSessionVwap !== null && Number(activeSessionVwap) > 0 ? Number(activeSessionVwap) : null);
  const vwapMetrics = computeVwapMetrics({ currentPx, markPx, change24h, vwap: effectiveVwap, vwapBands });

  const vpData = computeVpScore({
    currentPx,
    change24h,
    monthlyVp: activeMonthlyVp,
    quarterlyVp: activeQuarterlyVp,
  });

  // Evaluate multi-stream factors: CVD oscillator, whale trade flow, and news sentiment
  const effectiveCvdVal = (cvdValue !== null && cvdValue !== undefined)
    ? Number(cvdValue)
    : (activeCvdOsc !== null && activeCvdOsc !== undefined ? Number(activeCvdOsc) : null);
  const cvdData = computeCvdScore(effectiveCvdVal, change24h, activeWeeklyCvd, now);

  const poolData = computeLiquidityPoolScore({
    currentPx,
    change24h,
    clusters: activeClusters,
    liquidations,
    cvdValue: effectiveCvdVal,
    now,
  });

  // Evaluate multi-horizon VWAP levels and whale prints from active indicators
  const vwap30d = Number(activeIndicators?.vwap30d) || null;
  const vwap7d = Number(activeIndicators?.vwap7d) || null;
  const vwap90d = Number(activeIndicators?.vwap90d) || null;
  const vwap365d = Number(activeIndicators?.vwap365d) || null;
  const cvdDelta = Number.isFinite(activeIndicators?.cvdDelta) ? activeIndicators.cvdDelta : null;
  const lastWhaleMarker = activeIndicators?.lastWhaleMarker || null;

  // Evaluate multi-horizon Anchored VWAP levels (Year, Quarter, Month, Week, High, Low, YTD High, YTD Low)
  const avwapYear = Number(activeIndicators?.avwapYear) || null;
  const avwapQuarter = Number(activeIndicators?.avwapQuarter) || null;
  const avwapMonth = Number(activeIndicators?.avwapMonth) || null;
  const avwapWeek = Number(activeIndicators?.avwapWeek) || null;
  const avwapHigh = Number(activeIndicators?.avwapHigh) || null;
  const avwapLow = Number(activeIndicators?.avwapLow) || null;
  const avwapYtdHigh = Number(activeIndicators?.avwapYtdHigh) || Number(activeIndicators?.avwaps?.avwapYtdHigh) || avwapHigh;
  const avwapYtdLow = Number(activeIndicators?.avwapYtdLow) || Number(activeIndicators?.avwaps?.avwapYtdLow) || avwapLow;
  const highBars = Number.isFinite(activeIndicators?.highBars) ? Number(activeIndicators.highBars) : null;
  const lowBars = Number.isFinite(activeIndicators?.lowBars) ? Number(activeIndicators.lowBars) : null;

  const distToAvwapYearPct = (avwapYear && currentPx > 0) ? ((currentPx - avwapYear) / avwapYear) * 100 : null;
  const distToAvwapQuarterPct = (avwapQuarter && currentPx > 0) ? ((currentPx - avwapQuarter) / avwapQuarter) * 100 : null;
  const distToAvwapMonthPct = (avwapMonth && currentPx > 0) ? ((currentPx - avwapMonth) / avwapMonth) * 100 : null;
  const distToAvwapWeekPct = (avwapWeek && currentPx > 0) ? ((currentPx - avwapWeek) / avwapWeek) * 100 : null;
  const distToAvwapHighPct = (avwapHigh && currentPx > 0) ? ((currentPx - avwapHigh) / avwapHigh) * 100 : null;
  const distToAvwapLowPct = (avwapLow && currentPx > 0) ? ((currentPx - avwapLow) / avwapLow) * 100 : null;
  const distToAvwapYtdHighPct = (avwapYtdHigh && currentPx > 0) ? ((currentPx - avwapYtdHigh) / avwapYtdHigh) * 100 : null;
  const distToAvwapYtdLowPct = (avwapYtdLow && currentPx > 0) ? ((currentPx - avwapYtdLow) / avwapYtdLow) * 100 : null;

  const effectiveMonthAnchorMs = Number(activeIndicators?.monthAnchorMs)
    || Number(activeIndicators?.avwaps?.monthAnchorMs)
    || (now ? Date.UTC(new Date(now).getUTCFullYear(), new Date(now).getUTCMonth(), 1) : 0);
  const monthAgeDays = (now && effectiveMonthAnchorMs > 0) ? (now - effectiveMonthAnchorMs) / 86_400_000 : 0;
  const isMonthMature = monthAgeDays >= 5.0;

  const effectiveWeekAnchorMs = Number(activeIndicators?.weekAnchorMs)
    || Number(activeIndicators?.avwaps?.weekAnchorMs)
    || (now ? (() => { const d = new Date(now); const day = d.getUTCDay(); const diff = (day === 0 ? -6 : 1) - day; return Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate() + diff); })() : 0);
  const weekAgeDays = (now && effectiveWeekAnchorMs > 0) ? (now - effectiveWeekAnchorMs) / 86_400_000 : 0;
  const isWeekMature = weekAgeDays >= 2.0;

  const whaleData = computeWhaleFlowScore({
    coin,
    now,
    flowEntry,
    whaleFlowEntry,
    activeWhaleMarker: lastWhaleMarker,
  });

  const newsData = computeNewsScore(newsItems, now, coin);
  const compressionData = computeCompressionMetrics(compressionCandles, now);

  const distTo90dPct = (vwap90d && currentPx > 0)
    ? ((currentPx - vwap90d) / vwap90d) * 100
    : null;
  const distTo30dPct = (vwap30d && currentPx > 0)
    ? ((currentPx - vwap30d) / vwap30d) * 100
    : null;
  const distTo7dPct = (vwap7d && currentPx > 0)
    ? ((currentPx - vwap7d) / vwap7d) * 100
    : null;

  // Resolve macro cycle extremes and range percentile (preferring 365d rolling cycle extremes when available)
  const cycleHigh = Number(activeIndicators?.highPrice) > 0
    ? Number(activeIndicators.highPrice)
    : (Number(ath) > 0 ? Number(ath) : (Number(activeIndicators?.ath) > 0 ? Number(activeIndicators.ath) : null));
  const cycleLow = Number(activeIndicators?.lowPrice) > 0
    ? Number(activeIndicators.lowPrice)
    : (Number(atl) > 0 ? Number(atl) : (Number(activeIndicators?.atl) > 0 ? Number(activeIndicators.atl) : null));
  const resolvedAth = Number(ath) > 0 ? Number(ath) : (Number(activeIndicators?.ath) > 0 ? Number(activeIndicators.ath) : cycleHigh);
  const resolvedAtl = Number(atl) > 0 ? Number(atl) : (Number(activeIndicators?.atl) > 0 ? Number(activeIndicators.atl) : cycleLow);

  let distFromAthPct = null;
  let distFromAtlPct = null;
  let rangePercentile = null; // 0% = at cycle Low, 100% = at cycle High

  if (cycleHigh && cycleLow && cycleHigh > 0 && cycleLow > 0 && currentPx > 0) {
    distFromAthPct = ((currentPx - cycleHigh) / cycleHigh) * 100;
    distFromAtlPct = ((currentPx - cycleLow) / cycleLow) * 100;
    if (cycleHigh > cycleLow) {
      rangePercentile = Math.max(0, Math.min(100, ((currentPx - cycleLow) / (cycleHigh - cycleLow)) * 100));
    }
  }

  // Macro range classification:
  // Low Range (bottom zone): in bottom 35% of cycle range OR down > 50% from cycle high (or far below 365D VWAP)
  const isMacroLowRange = rangePercentile !== null
    ? (rangePercentile <= 35 || (distFromAthPct !== null && distFromAthPct <= -50))
    : (vwap365d && currentPx > 0 ? (currentPx < vwap365d * 0.75) : false);

  // High Range (macro peak zone): in top 30% of range (>= 70%) OR within 20% of cycle high OR highly extended above Yearly/365D VWAP
  const isMacroHighRange = !isMacroLowRange && (rangePercentile !== null
    ? (rangePercentile >= 70 || (distFromAthPct !== null && distFromAthPct >= -20) || (distToAvwapYearPct !== null && distToAvwapYearPct >= 25.0 && rangePercentile >= 60.0))
    : (vwap365d && currentPx > 0 ? (currentPx > vwap365d * 1.25) : (distToAvwapYearPct !== null && distToAvwapYearPct >= 25.0)));

  const dataReadiness = resolveScoreDataReadiness({
    cvdData,
    vwap7d,
    vwap30d,
    vwap90d,
    vpData,
    ath: resolvedAth,
    atl: resolvedAtl,
    candleContextReady,
  });

  // Institutional Whale Marker detection:
  // Check if current price is within proximity (<= 8%) of a recent whale distribution or accumulation print
  const whaleMarkerPx = Number(lastWhaleMarker?.price) || 0;
  const isWhaleSellMarker = Boolean(lastWhaleMarker && !lastWhaleMarker.isBuy && whaleMarkerPx > 0);
  const isWhaleBuyMarker = Boolean(lastWhaleMarker && lastWhaleMarker.isBuy && whaleMarkerPx > 0);

  // Holding below or rejecting from overhead whale sell print (or rolling over)
  const isHoldingBelowWhaleSell = Boolean(
    isWhaleSellMarker
    && currentPx > 0
    && (currentPx <= whaleMarkerPx * 1.005 || change24h < 0)
    && Math.abs(currentPx - whaleMarkerPx) / whaleMarkerPx <= 0.08
  );

  // Whale selling was absorbed by aggressive buyers who pushed price ABOVE the print
  const isWhaleAbsorption = Boolean(
    isWhaleSellMarker
    && currentPx > 0
    && currentPx > whaleMarkerPx * 1.005
    && change24h > 0
    && whaleData.generalFlow.side === 'buyers'
    && whaleData.flowSide !== 'sellers'
    && Math.abs(currentPx - whaleMarkerPx) / whaleMarkerPx <= 0.08
  );

  // Whale buying was absorbed by aggressive sellers who pushed price BELOW the print
  const isWhaleAbsorptionShort = Boolean(
    isWhaleBuyMarker
    && currentPx > 0
    && currentPx < whaleMarkerPx * 0.995
    && change24h < 0
    && whaleData.generalFlow.side === 'sellers'
    && whaleData.flowSide !== 'buyers'
    && Math.abs(currentPx - whaleMarkerPx) / whaleMarkerPx <= 0.08
  );

  const isWhaleDistribution = Boolean(
    (isHoldingBelowWhaleSell && !whaleData.hasConflict)
    || (whaleData.score >= 65 && whaleData.dominantSide === 'sellers' && !isMacroLowRange)
  );

  const isWhaleAccumulation = Boolean(
    (isWhaleBuyMarker && !whaleData.hasConflict && currentPx > 0
      && (currentPx >= whaleMarkerPx * 0.995 || change24h > 0)
      && Math.abs(currentPx - whaleMarkerPx) / whaleMarkerPx <= 0.08)
    || (whaleData.score >= 65 && whaleData.dominantSide === 'buyers')
  );

  // Multi-Horizon VWAP & AVWAP Macro Stacks (Tier 1 Macro Trend Alignment)
  const isMacroBullStack = Boolean(
    currentPx > 0 && vwap7d > 0 && vwap30d > 0 && vwap90d > 0
    && vwap7d > vwap30d && vwap30d > vwap90d
    && currentPx > vwap30d
  );
  const isMacroBearStack = Boolean(
    currentPx > 0 && vwap7d > 0 && vwap30d > 0 && vwap90d > 0
    && vwap7d < vwap30d && vwap30d < vwap90d
    && currentPx < vwap30d
  );
  const effectiveMonthVwap = (isMonthMature ? avwapMonth : (vwap30d || avwapMonth));
  const effectiveWeekVwap = (isWeekMature ? avwapWeek : (vwap7d || avwapWeek));
  const isAvwapBullStack = Boolean(
    currentPx > 0 && effectiveWeekVwap > 0 && effectiveMonthVwap > 0 && avwapQuarter > 0
    && effectiveWeekVwap > effectiveMonthVwap && effectiveMonthVwap > avwapQuarter
    && (!avwapYear || avwapQuarter > avwapYear)
    && currentPx > effectiveMonthVwap
  );
  const isAvwapBearStack = Boolean(
    currentPx > 0 && effectiveWeekVwap > 0 && effectiveMonthVwap > 0 && avwapQuarter > 0
    && effectiveWeekVwap < effectiveMonthVwap && effectiveMonthVwap < avwapQuarter
    && (!avwapYear || avwapQuarter < avwapYear)
    && currentPx < effectiveMonthVwap
  );

  // Volatility-Calibrated Proximity Window for HTF Levels (7D, 30D, 90D):
  // Dynamically calibrated via 0.55 * sigma30dPct, bounded between 1.2% (precision on BTC) and 2.5% (high-beta stability)
  const sigma30d = Number(activeIndicators?.sigma30d) || null;
  const sigma30dPct = Number(activeIndicators?.sigma30dPct)
    || ((sigma30d && vwap30d > 0) ? (sigma30d / vwap30d) * 100 : null);
  const vwapProximityWindowPct = sigma30dPct ? Math.max(1.2, Math.min(2.5, 0.55 * sigma30dPct)) : 2.5;
  const vwapResistProximityWindowPct = sigma30dPct ? Math.max(2.0, Math.min(4.0, 0.85 * sigma30dPct)) : 3.5;

  // Resistance testing: price below 30D VWAP within volatility-calibrated window on positive 24h expansion, with deadband hysteresis
  const isTesting30dResist = distTo30dPct !== null
    && distTo30dPct >= -vwapResistProximityWindowPct
    && distTo30dPct <= -VWAP_DEADBAND_PCT
    && change24h > -2.0
    && !isMacroBullStack
    && !isAvwapBullStack;

  // Support testing: price above 30D VWAP within volatility-calibrated window on pullback or consolidation, with deadband hysteresis
  const isTesting30dSupport = distTo30dPct !== null
    && distTo30dPct >= VWAP_DEADBAND_PCT
    && distTo30dPct <= vwapProximityWindowPct
    && change24h < 2.0
    && !isMacroBearStack
    && !isAvwapBearStack;

  // Support testing: price above 7D VWAP within volatility-calibrated window on pullback or consolidation, with deadband hysteresis
  const isTesting7dSupport = distTo7dPct !== null
    && distTo7dPct >= VWAP_DEADBAND_PCT
    && distTo7dPct <= vwapProximityWindowPct
    && change24h < 2.0
    && !isMacroBearStack
    && !isAvwapBearStack;

  // Resistance testing: price below 7D VWAP within volatility-calibrated window on bounce or positive drift, with deadband hysteresis
  const isTesting7dResist = distTo7dPct !== null
    && distTo7dPct >= -vwapProximityWindowPct
    && distTo7dPct <= -VWAP_DEADBAND_PCT
    && change24h > -2.0
    && !isMacroBullStack
    && !isAvwapBullStack;

  const isTesting90dResist = Boolean(
    vwap90d > 0 && currentPx > 0
    && ((currentPx - vwap90d) / vwap90d >= -vwapProximityWindowPct / 100)
    && ((currentPx - vwap90d) / vwap90d <= -VWAP_DEADBAND_PCT / 100)
    && change24h > -2.0
    && !isMacroBullStack
    && !isAvwapBullStack
  );
  const isTesting90dSupport = Boolean(
    vwap90d > 0 && currentPx > 0
    && ((currentPx - vwap90d) / vwap90d <= (sigma30dPct ? Math.min(0.020, vwapProximityWindowPct / 100) : 0.020))
    && ((currentPx - vwap90d) / vwap90d >= VWAP_DEADBAND_PCT / 100)
    && change24h < 2.0
    && !isMacroBearStack
    && !isAvwapBearStack
  );

  // Bottom Reversal:
  // Asset is situated in its macro low range (down 50-95% from ATH, bottom 35% of range)
  // and is experiencing aggressive upside expansion (change24h >= 8% or breaking out of bottom)
  const isBottomReversal = isMacroLowRange
    && (
      change24h >= 8.0
      || (change24h >= 3.5 && (volScore >= 40 || (rangePercentile !== null && rangePercentile <= 20.0) || (distFromAthPct !== null && distFromAthPct <= -60.0) || (distTo30dPct !== null && distTo30dPct > 10.0) || cvdData.score >= 65 || isWhaleAbsorption))
    );
  // A long rally can still sit in the bottom of a wide historical range. Do
  // not describe that as a fresh bottom bounce once it is far above the recent
  // value area or 30D VWAP. Keep this as a label distinction, not a score gate.
  const isExtendedRecovery = Boolean(isBottomReversal && (
    (vpData.vah > 0 && currentPx > vpData.vah * 1.08)
    || (distTo30dPct !== null && distTo30dPct > 15.0)
  ));

  // Parabolic Climax Top (late-stage blow-off exhaustion near cycle/macro highs):
  // Price MUST NOT be in macro low range (cannot be a bottom reversal off ATL),
  // UNLESS price is experiencing runaway momentum (>= 20%) or pushing within 20% of cycle high.
  // Triggered when:
  // 1. Confirmed in macro high range (>= 70% range or within 20% of ATH) with sharp pump (>= 5-10%)
  // 2. Or near cycle highs (rangePercentile >= 85%) with positive expansion (>= 4%)
  // 3. Or testing overhead institutional whale distribution prints (and NOT in deep low range)
  // 4. Or extreme single-day runaway pump (>= 25-28%) with extreme band breach (>= 1.35x)
  const isUpsideClimax = (!isMacroLowRange || change24h >= 20.0 || (distFromAthPct !== null && distFromAthPct >= -20.0)) && (
    (isMacroHighRange && change24h >= 5.0 && (extScore >= 45 || (rangePercentile !== null && rangePercentile >= 80.0) || (distFromAthPct !== null && distFromAthPct >= -10.0)))
    || (rangePercentile !== null && rangePercentile >= 85.0 && change24h >= 4.0)
    || (isMacroHighRange && change24h >= 10.0 && extScore >= 65)
    || (isMacroHighRange && distTo30dPct !== null && distTo30dPct > 12.0 && change24h >= 5.0)
    || (isMacroHighRange && vpData.poc > 0 && ((currentPx - vpData.poc) / vpData.poc) > 0.20 && change24h >= 5.0)
    || (isMacroHighRange && vpData.poc > 0 && ((currentPx - vpData.poc) / vpData.poc) > 0.35 && change24h >= 2.0)
    || (isWhaleDistribution && change24h >= 6.0 && (isMacroHighRange || rangePercentile === null || rangePercentile >= 40.0))
    || (vwapMetrics.isBreach && vwapMetrics.bandRatio >= 1.35 && vwapMetrics.isOverbought && change24h >= 15.0 && !isTesting30dResist)
    || (change24h >= 25.0 && extScore >= 80 && !isTesting30dResist)
    || ((isMacroHighRange || (rangePercentile !== null && rangePercentile >= 60.0)) && change24h >= 4.0 && cvdData.isExtremeCeiling)
  );

  // Parabolic Climax Bottom (panic capitulation flush):
  // Triggered when price flushes into macro low range or panic capitulation dump (<= -14%)
  // Price MUST NOT be in macro high range (cannot be a climax bottom if cracking from macro highs).
  // A moderate selloff above recent value does not establish capitulation,
  // even if the asset sits low in its wider historical range.
  const isAboveRecentValue = (vpData.vah > 0 && currentPx > vpData.vah * 1.03)
    || (distTo30dPct !== null && distTo30dPct > 10.0);
  const isDownsideClimax = !isMacroHighRange && (
    (change24h <= -14.0)
    || (!isAboveRecentValue && (
      (change24h <= -8.0 && (isMacroLowRange || rangePercentile === null || (rangePercentile !== null && rangePercentile <= 25.0)) && extScore >= 55)
      || (distTo30dPct !== null && distTo30dPct < -12.0 && change24h <= -5.0 && isMacroLowRange)
      || (isMacroLowRange && vpData.poc > 0 && ((currentPx - vpData.poc) / vpData.poc) < -0.20 && change24h <= -5.0)
      || (isMacroLowRange && vpData.poc > 0 && ((currentPx - vpData.poc) / vpData.poc) < -0.35 && change24h <= -2.0)
      || (vwapMetrics.isBreach && vwapMetrics.bandRatio >= 1.35 && vwapMetrics.isOversold && change24h <= -6.0)
      || (change24h <= -6.0 && cvdData.isExtremeFloor)
    ))
  );

  // A sharp fall from the upper historical range is a pullback until price is
  // below every available structural reference. A live snapshot still leaves
  // continuation unconfirmed; neither label asserts a closed-bar break.
  const hasTopPullback = isMacroHighRange && (change24h <= -8.0 || (change24h <= -5.0 && volScore >= 50));
  const hasTopReference = vwap30d > 0 || vpData.poc > 0;
  const isTopBreakdown = Boolean(hasTopPullback && hasTopReference
    && (vwap30d <= 0 || currentPx < vwap30d * 0.995)
    && (vpData.poc <= 0 || currentPx < vpData.poc * 0.995));
  const isTopPullback = Boolean(hasTopPullback && !isTopBreakdown);

  // Fresh Early Breakout:
  // Clean cross above 30D VWAP (+0.5% to +6.0%), with healthy expansion (+3% to +12%),
  // strong volume turnover, and NOT in an extreme overextended upside climax.
  const isBreakingOut30d = !isUpsideClimax
    && !isBottomReversal
    && distTo30dPct !== null
    && distTo30dPct > 0.5
    && distTo30dPct <= 6.0
    && change24h >= 3.0
    && change24h <= 12.0
    && volScore >= 40;

  // Fresh Early Breakdown:
  // Clean cross below 30D VWAP (-0.5% to -6.0%), with healthy downward expansion (-3% to -12%),
  // strong volume turnover, and NOT in an extreme panic downside climax or top breakdown.
  const isBreakingDown30d = !isDownsideClimax
    && !isTopBreakdown
    && distTo30dPct !== null
    && distTo30dPct < -0.5
    && distTo30dPct >= -6.0
    && change24h <= -3.0
    && change24h >= -12.0
    && volScore >= 40;

  // Healthy Trend Momentum:
  // Solid upward trend without parabolic exhaustion
  const isHealthyMomentum = !isUpsideClimax
    && !isBottomReversal
    && change24h >= 4.0
    && change24h <= 10.0
    && volScore >= 45
    && (distTo30dPct === null || distTo30dPct <= 8.0);

  // Healthy Trend Momentum (Short):
  // Solid downward trend without panic capitulation exhaustion
  const isHealthyMomentumShort = !isDownsideClimax
    && !isTopBreakdown
    && change24h <= -4.0
    && change24h >= -10.0
    && volScore >= 45
    && distTo30dPct !== null
    && distTo30dPct < 0
    && distTo30dPct >= -14.0;

  // Heavy positive carry into resistance or climax
  const highCarryFriction = (isTesting7dResist || isTesting30dResist || isUpsideClimax) && funding > 0.015;
  const isAbsorption = cvdData.isBullishDiv || cvdData.isBearishDiv || (whaleData.score >= 60);

  // Macro VWAP score elevation & Multi-Horizon VWAP Confluence
  let effectiveVwapScore = vwapMetrics.score;

  const isFreshHighAnchor = highBars !== null && highBars < 12;
  const isFreshLowAnchor = lowBars !== null && lowBars < 12;

  // Anchored VWAP Proximity & Inflection Tests (checking both 365d rolling and Current Tax Year anchors)
  const isTestingAvwapHigh = Boolean(
    currentPx > 0
    && (
      (avwapHigh > 0 && distToAvwapHighPct !== null && distToAvwapHighPct >= -2.0 && distToAvwapHighPct <= -VWAP_DEADBAND_PCT)
      || (avwapYtdHigh > 0 && distToAvwapYtdHighPct !== null && distToAvwapYtdHighPct >= -2.0 && distToAvwapYtdHighPct <= -VWAP_DEADBAND_PCT)
    )
    && change24h > 1.0
    && !isFreshHighAnchor
    && !isMacroBullStack
    && !isAvwapBullStack
  );
  const isReclaimingAvwapHigh = Boolean(
    currentPx > 0
    && (
      (avwapHigh > 0 && distToAvwapHighPct !== null && distToAvwapHighPct > 0.6 && distToAvwapHighPct <= 3.5)
      || (avwapYtdHigh > 0 && distToAvwapYtdHighPct !== null && distToAvwapYtdHighPct > 0.6 && distToAvwapYtdHighPct <= 3.5)
    )
    && change24h > 2.0
    && !isFreshHighAnchor
  );
  const isTestingAvwapLow = Boolean(
    currentPx > 0
    && (
      (avwapLow > 0 && distToAvwapLowPct !== null && distToAvwapLowPct >= VWAP_DEADBAND_PCT && distToAvwapLowPct <= 2.0)
      || (avwapYtdLow > 0 && distToAvwapYtdLowPct !== null && distToAvwapYtdLowPct >= VWAP_DEADBAND_PCT && distToAvwapYtdLowPct <= 2.0)
    )
    && change24h < 1.5
    && !isFreshLowAnchor
    && !isMacroBearStack
    && !isAvwapBearStack
  );
  const isLosingAvwapLow = Boolean(
    currentPx > 0
    && (
      (avwapLow > 0 && distToAvwapLowPct !== null && distToAvwapLowPct < -0.6 && distToAvwapLowPct >= -6.0)
      || (avwapYtdLow > 0 && distToAvwapYtdLowPct !== null && distToAvwapYtdLowPct < -0.6 && distToAvwapYtdLowPct >= -6.0)
    )
    && change24h < -1.5
    && !isFreshLowAnchor
  );
  const isTestingAvwapYearResist = Boolean(
    avwapYear > 0 && currentPx > 0
    && distToAvwapYearPct >= -2.0 && distToAvwapYearPct <= -VWAP_DEADBAND_PCT
    && change24h > 1.0
    && !isMacroBullStack
    && !isAvwapBullStack
  );
  const isTestingAvwapYearSupport = Boolean(
    avwapYear > 0 && currentPx > 0
    && distToAvwapYearPct >= VWAP_DEADBAND_PCT && distToAvwapYearPct <= 2.0
    && change24h < 2.0
    && !isMacroBearStack
    && !isAvwapBearStack
  );
  const isTestingAvwapQuarterResist = Boolean(
    avwapQuarter > 0 && currentPx > 0
    && distToAvwapQuarterPct >= -2.0 && distToAvwapQuarterPct <= -VWAP_DEADBAND_PCT
    && change24h > 1.0
    && !isMacroBullStack
    && !isAvwapBullStack
  );
  const isTestingAvwapQuarterSupport = Boolean(
    avwapQuarter > 0 && currentPx > 0
    && distToAvwapQuarterPct >= VWAP_DEADBAND_PCT && distToAvwapQuarterPct <= 2.0
    && change24h < 2.0
    && !isMacroBearStack
    && !isAvwapBearStack
  );
  const isTestingAvwapMonthResist = Boolean(
    avwapMonth > 0 && currentPx > 0
    && distToAvwapMonthPct >= -1.5 && distToAvwapMonthPct <= -VWAP_DEADBAND_PCT
    && change24h > -1.0
    && !isMacroBullStack
    && !isAvwapBullStack
  );
  const isTestingAvwapMonthSupport = Boolean(
    avwapMonth > 0 && currentPx > 0
    && distToAvwapMonthPct >= VWAP_DEADBAND_PCT && distToAvwapMonthPct <= 1.5
    && change24h < 2.0
    && !isMacroBearStack
    && !isAvwapBearStack
  );
  const isTestingAvwapWeekResist = Boolean(
    avwapWeek > 0 && currentPx > 0
    && distToAvwapWeekPct >= -1.5 && distToAvwapWeekPct <= -VWAP_DEADBAND_PCT
    && change24h > -1.0
    && !isMacroBullStack
    && !isAvwapBullStack
  );
  const isTestingAvwapWeekSupport = Boolean(
    avwapWeek > 0 && currentPx > 0
    && distToAvwapWeekPct >= VWAP_DEADBAND_PCT && distToAvwapWeekPct <= 1.5
    && change24h < 2.0
    && !isMacroBearStack
    && !isAvwapBearStack
  );

  // Deadband Level Straddle Detection: price hovering within ±0.10% of a major structural line
  const isStraddlingVwap = Boolean(
    (distTo30dPct !== null && Math.abs(distTo30dPct) < VWAP_DEADBAND_PCT)
    || (distTo7dPct !== null && Math.abs(distTo7dPct) < VWAP_DEADBAND_PCT)
    || (distTo90dPct !== null && Math.abs(distTo90dPct) < VWAP_DEADBAND_PCT)
    || (isMonthMature && distToAvwapMonthPct !== null && Math.abs(distToAvwapMonthPct) < VWAP_DEADBAND_PCT)
    || (isWeekMature && distToAvwapWeekPct !== null && Math.abs(distToAvwapWeekPct) < VWAP_DEADBAND_PCT)
    || (distToAvwapQuarterPct !== null && Math.abs(distToAvwapQuarterPct) < VWAP_DEADBAND_PCT)
    || (distToAvwapYearPct !== null && Math.abs(distToAvwapYearPct) < VWAP_DEADBAND_PCT)
  );

  const hasAvwapResist = Boolean(
    isTestingAvwapHigh || isTestingAvwapYearResist || isTestingAvwapQuarterResist
    || isTestingAvwapMonthResist || isTestingAvwapWeekResist
  );
  const hasAvwapSupport = Boolean(
    isTestingAvwapLow || isTestingAvwapYearSupport || isTestingAvwapQuarterSupport
    || isTestingAvwapMonthSupport || isTestingAvwapWeekSupport
  );

  // Proximity-Ranked Active Level Selection (Single Source of Truth)
  const resistCandidates = [];
  if (isTestingAvwapHigh) {
    const lvl = (distToAvwapHighPct !== null && Math.abs(distToAvwapHighPct) <= 2.0) ? avwapHigh : (avwapYtdHigh || avwapHigh);
    const d = distToAvwapHighPct !== null ? Math.abs(distToAvwapHighPct) : Math.abs((lvl - currentPx) / lvl) * 100;
    const barStr = highBars > 0 ? ` (${highBars} bars ago)` : '';
    resistCandidates.push({
      level: lvl,
      dist: d,
      tier: 1,
      tag: 'AVWAP High resist',
      guidance: `Tactical: Testing major Anchor High VWAP resistance ($${fmtPrice(lvl, coin)}) from the cycle peak${barStr}. Trapped overhead supply test; watch for rejection or confirmed reclaim.`,
    });
  }
  if (isTestingAvwapYearResist && avwapYear > 0) {
    resistCandidates.push({
      level: avwapYear,
      dist: Math.abs(distToAvwapYearPct),
      tier: 1,
      tag: 'AVWAP Year resist',
      guidance: `Tactical: Testing Yearly Open Anchored VWAP resistance ($${fmtPrice(avwapYear, coin)}). Major year-to-date transition level (anchored Jan 1 00:00 UTC open); watch for rejection or confirmed breakout.`,
    });
  }
  if (isTestingAvwapQuarterResist && avwapQuarter > 0) {
    resistCandidates.push({
      level: avwapQuarter,
      dist: Math.abs(distToAvwapQuarterPct),
      tier: 2,
      tag: 'AVWAP Qtr resist',
      guidance: `Tactical: Testing Quarterly Open Anchored VWAP resistance ($${fmtPrice(avwapQuarter, coin)}). QTD benchmark test (anchored quarter open 00:00 UTC); watch for rejection or confirmed breakout.`,
    });
  }
  if (isTestingAvwapMonthResist && avwapMonth > 0) {
    resistCandidates.push({
      level: avwapMonth,
      dist: Math.abs(distToAvwapMonthPct),
      tier: isMonthMature ? 3 : 5,
      tag: 'AVWAP Mo resist',
      guidance: `Tactical: Testing Monthly Open Anchored VWAP resistance ($${fmtPrice(avwapMonth, coin)}). MTD benchmark test (anchored 1st of month 00:00 UTC open); watch for rejection or confirmed breakout.`,
    });
  }
  if (isTesting90dResist && vwap90d > 0) {
    const d = distTo90dPct !== null ? Math.abs(distTo90dPct) : Math.abs((vwap90d - currentPx) / vwap90d) * 100;
    resistCandidates.push({
      level: vwap90d,
      dist: d,
      tier: 3,
      tag: 'Raw 90D resist',
      guidance: `Tactical: Testing major 90D Quarterly VWAP resistance ($${fmtPrice(vwap90d, coin)}). 90-day rolling macro transition level; watch for rejection or confirmed breakout.`,
    });
  }
  if (isTesting30dResist && vwap30d > 0) {
    resistCandidates.push({
      level: vwap30d,
      dist: Math.abs(distTo30dPct),
      tier: 4,
      tag: `Raw 30D resist (${distTo30dPct >= 0 ? '+' : ''}${distTo30dPct.toFixed(1)}%)`,
      guidance: `Tactical: Testing major 30D VWAP resistance ($${fmtPrice(vwap30d, coin)}). 30-day rolling monthly benchmark; watch for rejection or confirmed breakout before entering.`,
    });
  }
  if (isTestingAvwapWeekResist && avwapWeek > 0) {
    resistCandidates.push({
      level: avwapWeek,
      dist: Math.abs(distToAvwapWeekPct),
      tier: isWeekMature ? 5 : 7,
      tag: 'AVWAP Wk resist',
      guidance: `Tactical: Testing Weekly Open Anchored VWAP resistance ($${fmtPrice(avwapWeek, coin)}). WTD benchmark test (anchored Monday 00:00 UTC open); watch for rejection or confirmed breakout.`,
    });
  }
  if (isTesting7dResist && vwap7d > 0) {
    resistCandidates.push({
      level: vwap7d,
      dist: Math.abs(distTo7dPct),
      tier: 6,
      tag: `Raw 7D resist (${distTo7dPct !== null && distTo7dPct >= 0 ? '+' : ''}${distTo7dPct !== null ? distTo7dPct.toFixed(1) : ''}%)`,
      guidance: `Tactical: Testing 7D Weekly VWAP resistance ($${fmtPrice(vwap7d, coin)}). 7-day rolling fast tactical rejection zone; watch for stall or breakout.`,
    });
  }

  function selectActiveVwapCandidate(candidates, defaultLevel, defaultTag, defaultGuidance) {
    if (!candidates || candidates.length === 0) {
      return { level: defaultLevel, tag: defaultTag, guidance: defaultGuidance, dist: Infinity };
    }
    const sorted = [...candidates].sort((a, b) => {
      const diff = a.dist - b.dist;
      if (Math.abs(diff) <= 0.35) return a.tier - b.tier;
      return diff;
    });
    return sorted[0];
  }

  const activeResistCandidate = selectActiveVwapCandidate(
    resistCandidates,
    vwap30d || null,
    `Raw 30D resist (${distTo30dPct !== null && distTo30dPct >= 0 ? '+' : ''}${distTo30dPct !== null ? distTo30dPct.toFixed(1) : ''}%)`,
    `Tactical: Testing major 30D VWAP resistance ($${fmtPrice(vwap30d, coin)}). 30-day rolling monthly benchmark; watch for rejection or confirmed breakout before entering.`
  );
  const activeVwapResistLevel = activeResistCandidate.level;


  const isValuePocketLong = Boolean(
    (isMacroBullStack || (vwap7d > 0 && vwap30d > 0 && vwap7d > vwap30d))
    && distTo30dPct !== null && distTo30dPct >= 1.2 && distTo30dPct <= 5.5
    && distTo7dPct !== null && distTo7dPct <= -0.5
    && change24h > -3.0
  );

  const supportCandidates = [];
  if (isValuePocketLong && vwap30d > 0) {
    supportCandidates.push({
      level: vwap30d,
      dist: Math.abs(distTo30dPct),
      tier: 2,
      tag: `Value pocket 7D-30D (${distTo30dPct >= 0 ? '+' : ''}${distTo30dPct.toFixed(1)}%)`,
      guidance: `Tactical: Pullback consolidation in value pocket between 7D rolling VWAP ($${fmtPrice(vwap7d, coin)}) and 30D rolling VWAP ($${fmtPrice(vwap30d, coin)}). Scale-in Tranche 2 into multi-week support.`,
    });
  }
  if (isTestingAvwapLow && (!avwapHigh || avwapLow <= avwapHigh || currentPx >= avwapLow)) {
    const lvl = (distToAvwapLowPct !== null && Math.abs(distToAvwapLowPct) <= 2.0) ? avwapLow : (avwapYtdLow || avwapLow);
    const d = distToAvwapLowPct !== null ? Math.abs(distToAvwapLowPct) : Math.abs((currentPx - lvl) / lvl) * 100;
    const barStr = lowBars > 0 ? ` (${lowBars} bars ago)` : '';
    supportCandidates.push({
      level: lvl,
      dist: d,
      tier: 1,
      tag: 'AVWAP Low support',
      guidance: `Tactical: Holding major Anchor Low VWAP support ($${fmtPrice(lvl, coin)}) from the cycle trough${barStr}. Multi-month structural accumulation demand floor.`,
    });
  }
  if (isTestingAvwapYearSupport && avwapYear > 0) {
    supportCandidates.push({
      level: avwapYear,
      dist: Math.abs(distToAvwapYearPct),
      tier: 1,
      tag: 'AVWAP Year support',
      guidance: `Tactical: Holding Yearly Open Anchored VWAP support ($${fmtPrice(avwapYear, coin)}). Year-to-date volume-weighted price reference (anchored Jan 1 00:00 UTC open); monitor a sustained hold.`,
    });
  }
  if (isTestingAvwapQuarterSupport && avwapQuarter > 0) {
    supportCandidates.push({
      level: avwapQuarter,
      dist: Math.abs(distToAvwapQuarterPct),
      tier: 2,
      tag: 'AVWAP Qtr support',
      guidance: `Tactical: Holding Quarterly Open Anchored VWAP support ($${fmtPrice(avwapQuarter, coin)}). Quarter-to-date volume-weighted price reference (anchored quarter open 00:00 UTC); monitor a sustained hold.`,
    });
  }
  if (isTestingAvwapMonthSupport && avwapMonth > 0) {
    supportCandidates.push({
      level: avwapMonth,
      dist: Math.abs(distToAvwapMonthPct),
      tier: isMonthMature ? 3 : 5,
      tag: 'AVWAP Mo support',
      guidance: `Tactical: Testing Monthly Open Anchored VWAP support ($${fmtPrice(avwapMonth, coin)}). A support hold and upward follow-through remain unconfirmed.`,
    });
  }
  if (isTesting90dSupport && vwap90d > 0) {
    const d = distTo90dPct !== null ? Math.abs(distTo90dPct) : Math.abs((currentPx - vwap90d) / vwap90d) * 100;
    supportCandidates.push({
      level: vwap90d,
      dist: d,
      tier: 3,
      tag: 'Raw 90D support',
      guidance: `Tactical: Holding major 90D Quarterly VWAP support ($${fmtPrice(vwap90d, coin)}). 90-day rolling multi-month structural demand floor; monitor a sustained hold.`,
    });
  }
  if (isTesting30dSupport && vwap30d > 0) {
    supportCandidates.push({
      level: vwap30d,
      dist: Math.abs(distTo30dPct),
      tier: 4,
      tag: `Raw 30D support (${distTo30dPct !== null && distTo30dPct >= 0 ? '+' : ''}${distTo30dPct !== null ? distTo30dPct.toFixed(1) : ''}%)`,
      guidance: `Tactical: Holding major 30D Monthly VWAP support ($${fmtPrice(vwap30d, coin)}). 30-day rolling multi-week structural demand floor; watch for bounce confirmation.`,
    });
  }
  if (isTestingAvwapWeekSupport && avwapWeek > 0) {
    supportCandidates.push({
      level: avwapWeek,
      dist: Math.abs(distToAvwapWeekPct),
      tier: isWeekMature ? 5 : 7,
      tag: 'AVWAP Wk support',
      guidance: `Tactical: Holding Weekly Open Anchored VWAP support ($${fmtPrice(avwapWeek, coin)}). Current week volume-weighted demand floor (anchored Monday 00:00 UTC open); monitor a sustained hold.`,
    });
  }
  if (isTesting7dSupport && vwap7d > 0) {
    supportCandidates.push({
      level: vwap7d,
      dist: Math.abs(distTo7dPct),
      tier: 6,
      tag: `Raw 7D support (${distTo7dPct >= 0 ? '+' : ''}${distTo7dPct.toFixed(1)}%)`,
      guidance: `Tactical: Holding 7D VWAP support ($${fmtPrice(vwap7d, coin)}). 7-day rolling fast demand floor; watch for bounce confirmation.`,
    });
  }

  const activeSupportCandidate = selectActiveVwapCandidate(
    supportCandidates,
    vwap7d || null,
    `Raw 7D support (${distTo7dPct !== null && distTo7dPct >= 0 ? '+' : ''}${distTo7dPct !== null ? distTo7dPct.toFixed(1) : ''}%)`,
    `Tactical: Holding 7D VWAP support ($${fmtPrice(vwap7d, coin)}). 7-day rolling fast demand floor; watch for bounce confirmation.`
  );
  const activeVwapSupportLevel = activeSupportCandidate.level;

  if (isMacroBullStack && change24h > 0) {
    effectiveVwapScore = Math.min(100, effectiveVwapScore + 8);
  } else if (isMacroBearStack && change24h < 0) {
    effectiveVwapScore = Math.min(100, effectiveVwapScore + 8);
  } else if (isAvwapBullStack && change24h > 0) {
    effectiveVwapScore = Math.min(100, effectiveVwapScore + 8);
  } else if (isAvwapBearStack && change24h < 0) {
    effectiveVwapScore = Math.min(100, effectiveVwapScore + 8);
  }

  if (isTestingAvwapHigh) {
    effectiveVwapScore = Math.max(effectiveVwapScore, 85);
  } else if (isTestingAvwapYearResist) {
    effectiveVwapScore = Math.max(effectiveVwapScore, 82);
  } else if (isTestingAvwapQuarterResist) {
    effectiveVwapScore = Math.max(effectiveVwapScore, 78);
  } else if (isTesting90dResist) {
    effectiveVwapScore = Math.max(effectiveVwapScore, 80);
  } else if (isTestingAvwapMonthResist || isTestingAvwapWeekResist) {
    effectiveVwapScore = Math.max(effectiveVwapScore, (isTestingAvwapMonthResist && !isMonthMature) ? 62 : 68);
  }

  if (isTestingAvwapLow) {
    effectiveVwapScore = Math.max(effectiveVwapScore, 80);
  } else if (isTestingAvwapYearSupport) {
    effectiveVwapScore = Math.max(effectiveVwapScore, 78);
  } else if (isTestingAvwapQuarterSupport) {
    effectiveVwapScore = Math.max(effectiveVwapScore, 75);
  } else if (isTesting90dSupport) {
    effectiveVwapScore = Math.max(effectiveVwapScore, 75);
  } else if (isTestingAvwapMonthSupport || isTestingAvwapWeekSupport) {
    effectiveVwapScore = Math.max(effectiveVwapScore, (isTestingAvwapMonthSupport && !isMonthMature) ? 62 : 68);
  }

  if (isTesting30dResist || isTesting30dSupport) {
    const maxDist = isTesting30dResist ? 4.0 : 2.0;
    const proximity = Math.max(0, 1 - Math.abs(distTo30dPct) / maxDist);
    effectiveVwapScore = Math.max(effectiveVwapScore, Math.round(70 + 25 * proximity));
  } else if (distTo30dPct !== null && Math.abs(distTo30dPct) > 12.0) {
    // Extreme deviation from 30D VWAP commands high factor intensity
    effectiveVwapScore = Math.max(effectiveVwapScore, Math.min(95, Math.round(70 + Math.abs(distTo30dPct))));
  } else if (isTesting7dSupport || isTesting7dResist) {
    const proximity = 1 - Math.abs(distTo7dPct) / 2.0;
    effectiveVwapScore = Math.max(effectiveVwapScore, Math.round(65 + 20 * proximity));
  }

  // Stock mispricing bonus if applicable (for HIP-3 synthetic equities)
  const mispricingScore = Math.abs(mispricingDeviation) >= 1.0
    ? Math.min(100, Math.round(100 * Math.tanh(Math.abs(mispricingDeviation) / 2.0)))
    : 0;

  // Additional institutional setups
  const isLiqSweepReversal = Boolean(poolData.isSweepReversal);
  const isVpVahBreak = Boolean(
    vpData.isVahBreak
    && !isUpsideClimax
    && !hasAvwapResist
    && !isTesting90dResist
    && !isTesting30dResist
    && !isTesting7dResist
    && !vpData.isTestingVah
    && Math.abs(vpData.distToPocPct) <= 18.0
    && (distTo30dPct === null || distTo30dPct <= 15.0)
  );
  const isVpValBreak = Boolean(
    vpData.isValBreak
    && !isDownsideClimax
    && !isTestingAvwapLow
    && !isTesting90dSupport
    && !isTesting30dSupport
    && !isTesting7dSupport
    && !vpData.isTestingVal
    && Math.abs(vpData.distToPocPct) <= 18.0
    && (distTo30dPct === null || distTo30dPct >= -15.0)
  );
  const isVpRangeFade = Boolean((vpData.isTestingVah || vpData.isTestingVal) && (whaleData.score >= 50 || cvdData.score >= 50 || Math.abs(vpData.distToPocPct) >= 5));
  const isLiquidityMagnet = Boolean((poolData.isMagnetPull || poolData.isCascadeRisk) && !isUpsideClimax && !isDownsideClimax);

  // Scaling Weights Engine with Multi-Stream Confluence
  let compositeScore = computeScaledScore({
    extScore,
    liqScore: liqData.score,
    volScore,
    fundScore,
    vwapScore: effectiveVwapScore,
    cvdScore: cvdData.score,
    whaleScore: whaleData.score,
    newsScore: newsData.score,
    mispricingScore,
    vpScore: vpData.score,
    poolScore: poolData.score,
    isTestingResist: isTesting7dResist || isTesting30dResist || isTesting90dResist || hasAvwapResist,
    highCarryFriction,
    isAbsorption,
    isVpBreakout: isVpVahBreak || isVpValBreak,
    isPoolMagnet: poolData.isMagnetPull || poolData.isCascadeRisk || isLiqSweepReversal,
    isCvdExtreme: cvdData.isExtreme,
  });

  let letterGrade = computeLetterGrade(compositeScore);

  // A squeeze label needs recent, directional execution and matching movement.
  // Funding alone describes positioning risk, not observed forced covering.
  const canExecuteSqueeze = liqData.val15m > 0 && Math.abs(change24h) > 2.0;
  const squeezeLiqData = canExecuteSqueeze
    ? computeLiqScore((Array.isArray(liquidations) ? liquidations : []).filter((row) => {
      const time = eventTimeMs(row?.time, now);
      return time > 0 && time <= now && now - time <= FIFTEEN_MIN_MS;
    }), dayNtlVlm, now)
    : { score: 0, dominantSide: 'none', shortVal: 0, longVal: 0 };
  const hasShortSqueezeExecution = squeezeLiqData.score >= 50
    && squeezeLiqData.dominantSide === 'shorts' && change24h > 2.0;
  const hasLongSqueezeExecution = squeezeLiqData.score >= 50
    && squeezeLiqData.dominantSide === 'longs' && change24h < -2.0 && funding > 0.015;

  const isWeeklyBearTrend = String(cvdData.weeklyTrend || '').toLowerCase().includes('bearish');
  const isWeeklyBullTrend = String(cvdData.weeklyTrend || '').toLowerCase().includes('bullish');


  const canTriggerCvdLong = cvdData.isConfluenceCounterLong || (
    cvdData.isBullishDiv
    && !((isMacroBearStack || isAvwapBearStack) && isWeeklyBearTrend && !cvdData.isWeeklyBullDiv)
    && (
      isMacroLowRange
      || vwapMetrics.isOversold
      || ((isTesting7dSupport || (distTo7dPct !== null && distTo7dPct >= -0.5 && distTo7dPct <= 3.5)) && (!isMacroBullStack && !isAvwapBullStack || cvdData.isWeeklyBullDiv))
    )
  );

  const canTriggerCvdShort = cvdData.isConfluenceCounterShort || (
    cvdData.isBearishDiv
    && !((isMacroBullStack || isAvwapBullStack) && isWeeklyBullTrend && !cvdData.isWeeklyBearDiv)
    && (
      isMacroHighRange
      || vwapMetrics.isOverbought
      || ((isTesting7dResist || isTesting30dResist || (distTo7dPct !== null && distTo7dPct >= -3.5 && distTo7dPct <= 0.5)) && (!isMacroBearStack && !isAvwapBearStack || cvdData.isWeeklyBearDiv))
    )
  );

  // Determine tactical archetype
  let archetype = ARCHETYPES.WATCH;
  if (isLiqSweepReversal) {
    archetype = ARCHETYPES.LIQ_SWEEP_REV;
  } else if (hasLongSqueezeExecution || (funding > 0.015 && change24h < -2.0)) {
    archetype = ARCHETYPES.LONG_SQUEEZE;
  } else if (hasShortSqueezeExecution || (funding < -0.015 && change24h > 2.0)) {
    archetype = ARCHETYPES.SHORT_SQUEEZE;
  } else if (liqData.val15m > 0 && liqData.score >= 50 && (liqData.dominantSide === 'longs' || liqData.dominantSide === 'balanced') && change24h <= 2.0 && !isBottomReversal && !isUpsideClimax) {
    archetype = ARCHETYPES.LIQ_FLUSH;
  } else if (isBottomReversal) {
    archetype = isExtendedRecovery ? ARCHETYPES.RECOVERY_RALLY : ARCHETYPES.BOTTOM_REV;
  } else if (isUpsideClimax) {
    archetype = ARCHETYPES.CLIMAX_TOP;
  } else if (isDownsideClimax) {
    archetype = ARCHETYPES.CLIMAX_BOTTOM;
  } else if (isTopBreakdown) {
    archetype = ARCHETYPES.TOP_BREAKDOWN;
  } else if (isTopPullback) {
    archetype = ARCHETYPES.TOP_PULLBACK;
  } else if (isVpVahBreak) {
    archetype = ARCHETYPES.VP_VAH_BREAK;
  } else if (isVpValBreak) {
    archetype = ARCHETYPES.VP_VAL_BREAK;
  } else if (isBreakingOut30d || isReclaimingAvwapHigh) {
    archetype = ARCHETYPES.BREAKOUT_LONG;
  } else if (isBreakingDown30d || isLosingAvwapLow) {
    archetype = ARCHETYPES.BREAKDOWN_SHORT;
  } else if (isWhaleAbsorption) {
    archetype = ARCHETYPES.ABSORPTION_LONG;
  } else if (isWhaleAbsorptionShort) {
    archetype = ARCHETYPES.ABSORPTION_SHORT;
  } else if (canTriggerCvdLong) {
    archetype = ARCHETYPES.CVD_LONG;
  } else if (canTriggerCvdShort) {
    archetype = ARCHETYPES.CVD_SHORT;
  } else if (volScore >= 50 && extScore <= 25 && Math.abs(change24h) <= 2.5 && vwapMetrics.bandRatio <= 0.6 && compressionData.isCompressed) {
    archetype = ARCHETYPES.VOL_SQUEEZE;
  } else if (isVpRangeFade) {
    archetype = ARCHETYPES.VP_RANGE_FADE;
  } else if (!isStraddlingVwap && (isTesting7dResist || isTesting30dResist || isTesting90dResist || hasAvwapResist) && (isTesting7dSupport || isTesting30dSupport || isTesting90dSupport || hasAvwapSupport)) {
    const minResistDist = activeResistCandidate.dist;
    const minSupportDist = activeSupportCandidate.dist;

    const isBearTrend = isMacroBearStack || isAvwapBearStack || (vwap7d > 0 && vwap30d > 0 && vwap7d < vwap30d && currentPx < vwap30d);
    const isBullTrend = isMacroBullStack || isAvwapBullStack || (vwap7d > 0 && vwap30d > 0 && vwap7d > vwap30d && currentPx > vwap30d);

    if (Math.abs(minSupportDist - minResistDist) < 0.25) {
      if (isBullTrend) {
        archetype = ARCHETYPES.VWAP_SUPPORT;
      } else if (isBearTrend) {
        archetype = ARCHETYPES.VWAP_RESIST;
      } else {
        archetype = minSupportDist < minResistDist ? ARCHETYPES.VWAP_SUPPORT : ARCHETYPES.VWAP_RESIST;
      }
    } else if (isBearTrend && activeSupportCandidate.tier > activeResistCandidate.tier && (vwap7d > 0 && currentPx < vwap7d)) {
      archetype = ARCHETYPES.VWAP_RESIST;
    } else if (isBullTrend && activeResistCandidate.tier > activeSupportCandidate.tier && (vwap7d > 0 && currentPx > vwap7d)) {
      archetype = ARCHETYPES.VWAP_SUPPORT;
    } else {
      archetype = minSupportDist < minResistDist ? ARCHETYPES.VWAP_SUPPORT : ARCHETYPES.VWAP_RESIST;
    }
  } else if (!isStraddlingVwap && (isTesting7dResist || isTesting30dResist || isTesting90dResist || hasAvwapResist)) {
    if (activeResistCandidate.tier >= 5 && (isMacroBullStack || isAvwapBullStack || (vwap7d > 0 && vwap30d > 0 && vwap7d > vwap30d && currentPx > vwap7d))) {
      archetype = ARCHETYPES.WATCH;
    } else {
      archetype = ARCHETYPES.VWAP_RESIST;
    }
  } else if (!isStraddlingVwap && (isTesting7dSupport || isTesting30dSupport || isTesting90dSupport || hasAvwapSupport)) {
    if (activeSupportCandidate.tier >= 5 && (isMacroBearStack || isAvwapBearStack || (vwap7d > 0 && vwap30d > 0 && vwap7d < vwap30d && currentPx < vwap7d))) {
      archetype = ARCHETYPES.WATCH;
    } else {
      archetype = ARCHETYPES.VWAP_SUPPORT;
    }
  } else if (whaleData.score >= 65 && whaleData.dominantSide === 'buyers' && !isUpsideClimax && !isMacroBearStack && !isAvwapBearStack && !isTesting30dResist && !isTesting90dResist && !hasAvwapResist && !isMacroHighRange) {
    archetype = ARCHETYPES.WHALE_ACCUMULATION;
  } else if (whaleData.score >= 65 && whaleData.dominantSide === 'sellers' && !isDownsideClimax && !isMacroLowRange && !isMacroBullStack && !isAvwapBullStack && !isTesting30dSupport && !isTesting90dSupport && !hasAvwapSupport) {
    archetype = ARCHETYPES.WHALE_DISTRIBUTION;
  } else if (isLiquidityMagnet) {
    archetype = ARCHETYPES.LIQ_MAGNET;
  } else if (isHealthyMomentum) {
    archetype = ARCHETYPES.MOMENTUM_LONG;
  } else if (isHealthyMomentumShort) {
    archetype = ARCHETYPES.MOMENTUM_SHORT;
  } else if (volScore >= 50 && extScore <= 25 && Math.abs(change24h) <= 2.5 && vwapMetrics.bandRatio <= 0.6) {
    archetype = ARCHETYPES.HIGH_TURNOVER;
  } else if (volScore >= 65) {
    archetype = ARCHETYPES.VOL_SPIKE;
  } else if (extScore >= 50 || vwapMetrics.isBreach) {
    archetype = ARCHETYPES.EXTENDED;
  } else if (mispricingScore >= 60) {
    archetype = ARCHETYPES.MISPRICING_ARB;
  }

  const bullishNewsArchetypes = new Set([
    ARCHETYPES.BOTTOM_REV, ARCHETYPES.RECOVERY_RALLY, ARCHETYPES.CLIMAX_BOTTOM, ARCHETYPES.BREAKOUT_LONG,
    ARCHETYPES.MOMENTUM_LONG, ARCHETYPES.ABSORPTION_LONG, ARCHETYPES.CVD_LONG, ARCHETYPES.WHALE_ACCUMULATION,
    ARCHETYPES.SHORT_SQUEEZE, ARCHETYPES.VP_VAH_BREAK, ARCHETYPES.VWAP_SUPPORT,
  ]);
  const bearishNewsArchetypes = new Set([
    ARCHETYPES.CLIMAX_TOP, ARCHETYPES.TOP_BREAKDOWN, ARCHETYPES.TOP_PULLBACK, ARCHETYPES.VWAP_RESIST,
    ARCHETYPES.ABSORPTION_SHORT, ARCHETYPES.CVD_SHORT, ARCHETYPES.WHALE_DISTRIBUTION, ARCHETYPES.LONG_SQUEEZE,
    ARCHETYPES.VP_VAL_BREAK, ARCHETYPES.BREAKDOWN_SHORT, ARCHETYPES.MOMENTUM_SHORT,
  ]);
  let setupSentiment = bullishNewsArchetypes.has(archetype) ? 'bullish'
    : (bearishNewsArchetypes.has(archetype) ? 'bearish' : 'neutral');
  if (archetype === ARCHETYPES.EXTENDED) setupSentiment = change24h > 0 ? 'bearish' : 'bullish';
  if (archetype === ARCHETYPES.VP_RANGE_FADE) setupSentiment = vpData.isTestingVah ? 'bearish' : 'bullish';
  if (archetype === ARCHETYPES.LIQ_MAGNET) setupSentiment = poolData.isCascadeRisk ? 'bearish' : 'bullish';
  if (archetype === ARCHETYPES.LIQ_SWEEP_REV) setupSentiment = poolData.sweepSide === 'shorts' ? 'bearish' : poolData.sweepSide === 'longs' ? 'bullish' : 'neutral';
  const setupDirection = setupSentiment === 'bullish' ? 'long' : setupSentiment === 'bearish' ? 'short' : 'neutral';
  const evidenceKind = [ARCHETYPES.WHALE_ACCUMULATION, ARCHETYPES.WHALE_DISTRIBUTION].includes(archetype) ? whaleData.evidenceSource
    : archetype === ARCHETYPES.ABSORPTION_LONG ? 'sell-print-and-trade-flow'
    : archetype === ARCHETYPES.ABSORPTION_SHORT ? 'buy-print-and-trade-flow'
    : [ARCHETYPES.CVD_LONG, ARCHETYPES.CVD_SHORT].includes(archetype)
      ? ((archetype === ARCHETYPES.CVD_LONG && cvdData.isWeeklyBullDiv)
        || (archetype === ARCHETYPES.CVD_SHORT && cvdData.isWeeklyBearDiv) ? 'weekly-cvd-candidate' : 'cvd-oscillator-candidate')
    : archetype === ARCHETYPES.LIQ_SWEEP_REV ? poolData.sweepSource
    : archetype.startsWith('VP ') || archetype.startsWith('VWAP ') || [ARCHETYPES.BREAKOUT_LONG, ARCHETYPES.BREAKDOWN_SHORT].includes(archetype) ? 'candle-levels'
    : archetype === ARCHETYPES.VOL_SQUEEZE ? 'closed-candle-contraction'
    : [ARCHETYPES.HIGH_TURNOVER, ARCHETYPES.VOL_SPIKE].includes(archetype) ? 'volume-activity'
    : archetype.startsWith('LIQ ') || [ARCHETYPES.SHORT_SQUEEZE, ARCHETYPES.LONG_SQUEEZE].includes(archetype) ? 'liquidation-or-funding' : 'market-snapshot';
  const setupEvidence = { reasonId: archetype.toLowerCase().replaceAll(' ', '_'), kind: evidenceKind,
    direction: setupDirection, confirmation: 'candidate',
    notional: archetype === ARCHETYPES.LIQ_SWEEP_REV ? poolData.sweepNotional
      : evidenceKind === whaleData.evidenceSource ? whaleData.directionalNotional : null,
    // A print used by absorption is the hypothesized absorbed event,
    // not a separate opposing-flow observation.
    hasConflict: [ARCHETYPES.ABSORPTION_LONG, ARCHETYPES.ABSORPTION_SHORT].includes(archetype) ? false : whaleData.hasConflict };
  if (archetype === ARCHETYPES.LIQ_SWEEP_REV) {
    setupEvidence.price = poolData.sweepPrice;
    setupEvidence.time = poolData.sweepTime;
    setupEvidence.hasConflict = poolData.sweepHasConflict || whaleData.hasConflict
      || (setupDirection === 'long' && whaleData.dominantSide === 'sellers')
      || (setupDirection === 'short' && whaleData.dominantSide === 'buyers');
  }
  const isSqueeze = [ARCHETYPES.SHORT_SQUEEZE, ARCHETYPES.LONG_SQUEEZE].includes(archetype);
  const hasSqueezeExecution = archetype === ARCHETYPES.SHORT_SQUEEZE
    ? hasShortSqueezeExecution : hasLongSqueezeExecution;
  if (isSqueeze) {
    setupEvidence.kind = hasSqueezeExecution ? 'executed-liquidation' : 'funding-pressure';
    setupEvidence.hasExecutedLiquidations = hasSqueezeExecution;
    setupEvidence.notional = hasSqueezeExecution
      ? (setupDirection === 'long' ? squeezeLiqData.shortVal : squeezeLiqData.longVal) : null;
    setupEvidence.funding = funding;
  }
  if (archetype === ARCHETYPES.VP_RANGE_FADE) {
    setupEvidence.levelState = 'testing';
    setupEvidence.level = vpData.isTestingVah ? 'VAH' : 'VAL';
    setupEvidence.price = vpData.isTestingVah ? vpData.vah : vpData.val;
  } else if (archetype === ARCHETYPES.VP_VAH_BREAK || archetype === ARCHETYPES.VP_VAL_BREAK) {
    setupEvidence.levelState = archetype === ARCHETYPES.VP_VAH_BREAK ? 'above' : 'below';
    setupEvidence.level = archetype === ARCHETYPES.VP_VAH_BREAK ? 'VAH' : 'VAL';
    setupEvidence.price = archetype === ARCHETYPES.VP_VAH_BREAK ? vpData.vah : vpData.val;
  } else if (archetype === ARCHETYPES.TOP_PULLBACK || archetype === ARCHETYPES.TOP_BREAKDOWN) {
    setupEvidence.levelState = archetype === ARCHETYPES.TOP_PULLBACK ? 'pullback' : 'below-references';
  }

  const newsAligned = setupSentiment !== 'neutral' && newsData.dominantSentiment !== 'neutral';
  const newsAdjustment = newsAligned
    ? Math.round(2 * newsData.sentimentConfidence * Math.min(newsData.score / 80, 1))
      * (setupSentiment === newsData.dominantSentiment ? 1 : -1)
    : 0;
  const scoreBeforeNews = compositeScore;
  if (newsAdjustment !== 0) {
    compositeScore = Math.max(0, Math.min(100, compositeScore + newsAdjustment));
    letterGrade = computeLetterGrade(compositeScore);
  }
  newsData.directionalAdjustment = newsAdjustment;
  newsData.appliedAdjustment = compositeScore - scoreBeforeNews;

  // Primary trigger telemetry pill
  let triggerTag = '';
  const weeklyWowPct = cvdData.weeklyCvd?.priceChangeWowPct;
  const weeklyWowLabel = Number.isFinite(weeklyWowPct)
    ? ` (${weeklyWowPct >= 0 ? '+' : ''}${weeklyWowPct.toFixed(1)}% WoW)` : '';
  if (archetype === ARCHETYPES.BOTTOM_REV) {
    if (distFromAthPct !== null && distFromAthPct <= -40) {
      triggerTag = `${distFromAthPct.toFixed(0)}% ATH (${change24h >= 0 ? '+' : ''}${change24h.toFixed(1)}%)`;
    } else {
      triggerTag = `Bottom rev (${change24h >= 0 ? '+' : ''}${change24h.toFixed(1)}%)`;
    }
  } else if (archetype === ARCHETYPES.RECOVERY_RALLY) {
    triggerTag = `Recovery (+${change24h.toFixed(1)}%)`;
  } else if (archetype === ARCHETYPES.ABSORPTION_LONG && isWhaleAbsorption) {
    triggerTag = `Whale absorb (${change24h >= 0 ? '+' : ''}${change24h.toFixed(1)}%)`;
  } else if (archetype === ARCHETYPES.ABSORPTION_SHORT && isWhaleAbsorptionShort) {
    triggerTag = `Whale absorb (${change24h.toFixed(1)}%)`;
  } else if (archetype === ARCHETYPES.CLIMAX_TOP && isWhaleDistribution && change24h >= 4.0) {
    triggerTag = `Whale sell (${change24h >= 0 ? '+' : ''}${change24h.toFixed(1)}%)`;
  } else if (archetype === ARCHETYPES.CLIMAX_TOP) {
    triggerTag = `${change24h >= 0 ? '+' : ''}${change24h.toFixed(1)}% climax`;
  } else if (archetype === ARCHETYPES.CLIMAX_BOTTOM) {
    triggerTag = `${change24h.toFixed(1)}% climax`;
  } else if (archetype === ARCHETYPES.TOP_BREAKDOWN) {
    triggerTag = `Below levels (${change24h.toFixed(1)}%)`;
  } else if (archetype === ARCHETYPES.TOP_PULLBACK) {
    triggerTag = `Top pullback (${change24h.toFixed(1)}%)`;
  } else if (archetype === ARCHETYPES.LIQ_SWEEP_REV) {
    triggerTag = `${setupDirection === 'long' ? 'Long' : 'Short'} candidate · $${fmtVol(poolData.sweepNotional)} liq`;
  } else if (archetype === ARCHETYPES.VP_VAH_BREAK) {
    triggerTag = `Above VAH (+${vpData.distToVahPct.toFixed(1)}% vs VAH)`;
  } else if (archetype === ARCHETYPES.VP_VAL_BREAK) {
    triggerTag = `Below VAL (${vpData.distToValPct.toFixed(1)}% vs VAL)`;
  } else if (archetype === ARCHETYPES.VP_RANGE_FADE) {
    triggerTag = vpData.isTestingVah ? 'Testing VAH' : 'Testing VAL';
  } else if (archetype === ARCHETYPES.CVD_LONG) {
    triggerTag = cvdData.isConfluenceCounterLong
      ? `Late-week bull counter${weeklyWowLabel}`
      : cvdData.isWeeklyBullDiv
      ? `Weekly bull div${weeklyWowLabel}`
      : `CVD candidate (${change24h >= 0 ? '+' : ''}${change24h.toFixed(1)}%)`;
  } else if (archetype === ARCHETYPES.CVD_SHORT) {
    triggerTag = cvdData.isConfluenceCounterShort
      ? `Late-week bear counter${weeklyWowLabel}`
      : cvdData.isWeeklyBearDiv
      ? `Weekly bear div${weeklyWowLabel}`
      : `CVD candidate (${change24h >= 0 ? '+' : ''}${change24h.toFixed(1)}%)`;
  } else if (archetype === ARCHETYPES.WHALE_ACCUMULATION) {
    triggerTag = `Whale buy (${whaleData.directionalNotional > 0 ? '$' + fmtVol(whaleData.directionalNotional) : whaleData.evidenceSource})`;
  } else if (archetype === ARCHETYPES.WHALE_DISTRIBUTION) {
    triggerTag = `Whale sell (${whaleData.directionalNotional > 0 ? '$' + fmtVol(whaleData.directionalNotional) : whaleData.evidenceSource})`;
  } else if (archetype === ARCHETYPES.VOL_SQUEEZE) {
    triggerTag = `Compression · TR ${(compressionData.atrRatio * 100).toFixed(0)}% of baseline`;
  } else if (archetype === ARCHETYPES.HIGH_TURNOVER) {
    triggerTag = `Turnover · ${change24h >= 0 ? '+' : ''}${change24h.toFixed(1)}% net`;
  } else if (archetype === ARCHETYPES.VWAP_RESIST) {
    triggerTag = activeResistCandidate.tag;
  } else if (archetype === ARCHETYPES.BREAKOUT_LONG) {
    if (isReclaimingAvwapHigh) {
      triggerTag = 'AVWAP High reclaim';
    } else {
      triggerTag = `Raw 30D break (${distTo30dPct >= 0 ? '+' : ''}${distTo30dPct.toFixed(1)}%)`;
    }
  } else if (archetype === ARCHETYPES.VWAP_SUPPORT) {
    triggerTag = activeSupportCandidate.tag;
  } else if (archetype === ARCHETYPES.BREAKDOWN_SHORT) {
    if (isLosingAvwapLow) {
      triggerTag = 'AVWAP Low break';
    } else {
      triggerTag = `Raw 30D break (${distTo30dPct >= 0 ? '+' : ''}${distTo30dPct.toFixed(1)}%)`;
    }
  } else if (archetype === ARCHETYPES.LIQ_MAGNET) {
    triggerTag = `Liq magnet ($${fmtVol(poolData.poolNotional)})`;
  } else if (isSqueeze) {
    triggerTag = hasSqueezeExecution
      ? `${setupDirection === 'long' ? 'Shorts' : 'Longs'} liquidated · $${fmtVol(setupEvidence.notional)}`
      : `Squeeze risk · ${funding >= 0 ? '+' : ''}${funding.toFixed(4)}%/h funding`;
  } else if (mispricingScore >= 50) {
    triggerTag = `${mispricingDeviation >= 0 ? '+' : ''}${mispricingDeviation.toFixed(1)}% HL gap`;
  } else if (liqData.val15m > 0 || liqData.totalVal > 0) {
    const dispVal = liqData.val15m > 0 ? liqData.val15m : liqData.totalVal;
    triggerTag = `$${fmtVol(dispVal)} liq`;
  } else if (vwapMetrics.isBreach) {
    triggerTag = `${vwapMetrics.distPct >= 0 ? '+' : ''}${vwapMetrics.distPct.toFixed(1)}% vwap`;
  } else if (archetype === ARCHETYPES.MOMENTUM_LONG) {
    triggerTag = `Trend (+${change24h.toFixed(1)}%)`;
  } else if (archetype === ARCHETYPES.MOMENTUM_SHORT) {
    triggerTag = `Trend (${change24h.toFixed(1)}%)`;
  } else if (archetype === ARCHETYPES.LIQ_FLUSH) {
    triggerTag = `Liq flush (${change24h.toFixed(1)}%)`;
  } else if (Math.abs(change24h) >= 6) {
    triggerTag = `${change24h >= 0 ? '+' : ''}${change24h.toFixed(1)}% ext`;
  } else if (Math.abs(funding) >= 0.01) {
    triggerTag = `${funding >= 0 ? '+' : ''}${funding.toFixed(3)}% fund`;
  } else if (archetype === ARCHETYPES.VOL_SPIKE || volScore >= 60) {
    triggerTag = 'High turnover';
  }

  // Tactical risk/reward guidance for hover tooltips and trader telemetry
  let tacticalGuidance = '';
  if (archetype === ARCHETYPES.BOTTOM_REV) {
    const athContext = distFromAthPct !== null ? `${distFromAthPct.toFixed(1)}% from ATH` : 'deep discount';
    const rangeContext = rangePercentile !== null ? `, ${rangePercentile.toFixed(1)}% range` : '';
    tacticalGuidance = `Tactical: Upside rebound in the lower available-history range (${athContext}${rangeContext}). A recent-base hold and trend reversal remain unconfirmed.`;
  } else if (archetype === ARCHETYPES.RECOVERY_RALLY) {
    const v30Str = Number.isFinite(vwap30d) ? `30D rolling VWAP ($${fmtPrice(vwap30d, coin)})` : 'VWAP';
    tacticalGuidance = `Tactical: Extended recovery within the lower historical range (+${change24h.toFixed(1)}% in 24h). Price has moved well beyond recent value or ${v30Str} references; this is no longer a fresh bottom test. Continuation requires confirmation.`;
  } else if (archetype === ARCHETYPES.CLIMAX_TOP) {
    const rangeContext = rangePercentile !== null ? ` (${rangePercentile.toFixed(1)}% range)` : '';
    const retestTarget = Number.isFinite(vwap7d)
      ? `retest of 7D rolling VWAP ($${fmtPrice(vwap7d, coin)})`
      : Number.isFinite(vwap30d)
      ? `retest of 30D rolling VWAP ($${fmtPrice(vwap30d, coin)})`
      : Number.isFinite(vwapMetrics?.vwap)
      ? `retest of 24h baseline VWAP ($${fmtPrice(vwapMetrics.vwap, coin)})`
      : 'VWAP retest';
    tacticalGuidance = `Tactical: Extreme upside extension near macro highs${rangeContext} (${change24h >= 0 ? '+' : ''}${change24h.toFixed(1)}%). Dangerous to chase long; watch for exhaustion fade or ${retestTarget}.`;
  } else if (archetype === ARCHETYPES.CLIMAX_BOTTOM) {
    const rangeContext = rangePercentile !== null ? ` (${rangePercentile.toFixed(1)}% range)` : '';
    const location = rangePercentile === null ? 'with historical range unavailable'
      : isMacroLowRange ? 'into the lower historical range' : 'from the middle historical range';
    tacticalGuidance = `Tactical: Sharp selloff ${location}${rangeContext} (${change24h.toFixed(1)}%). A bounce or mean reversion remains unconfirmed.`;
  } else if (archetype === ARCHETYPES.TOP_BREAKDOWN) {
    const v30Str = Number.isFinite(vwap30d) ? ` ($${fmtPrice(vwap30d, coin)})` : '';
    const pocStr = Number.isFinite(vpData?.poc) ? ` ($${fmtPrice(vpData.poc, coin)})` : '';
    const refDetail = (v30Str || pocStr) ? ` (30D rolling VWAP${v30Str}; monthly POC${pocStr})` : '';
    tacticalGuidance = `Tactical: Sharp pullback from the upper stored range (${change24h.toFixed(1)}%) with price below all available 30D VWAP and monthly POC references${refDetail}. Sustained downside follow-through remains unconfirmed.`;
  } else if (archetype === ARCHETYPES.TOP_PULLBACK) {
    const v30Str = Number.isFinite(vwap30d) ? ` ($${fmtPrice(vwap30d, coin)})` : '';
    const pocStr = Number.isFinite(vpData?.poc) ? ` ($${fmtPrice(vpData.poc, coin)})` : '';
    const refDetail = (v30Str || pocStr) ? ` (30D rolling VWAP${v30Str}; monthly POC${pocStr})` : '';
    tacticalGuidance = `Tactical: Sharp pullback from the upper stored range (${change24h.toFixed(1)}%). ${hasTopReference ? `Price has not broken all available 30D VWAP and monthly POC references${refDetail}.` : 'Structural VWAP and profile references are unavailable.'} A level breakdown remains unconfirmed.`;
  } else if (archetype === ARCHETYPES.LIQ_SWEEP_REV) {
    const isLong = setupDirection === 'long';
    const level = `$${fmtPrice(poolData.sweepPrice, coin)}`;
    const age = poolData.sweepAgeMs < 60_000 ? '<1m' : `${Math.floor(poolData.sweepAgeMs / 60_000)}m`;
    const event = poolData.sweepSource === 'cleared-cluster' ? 'cleared cluster' : 'executed liquidation';
    const cause = poolData.sweepSource === 'cleared-cluster'
      ? `a ${isLong ? 'long' : 'short'}-side cluster cleared` : `${poolData.sweepSide} liquidated`;
    tacticalGuidance = `Tactical: ${isLong ? 'Bullish bounce' : 'Bearish rejection'} candidate after ${cause}. `
      + `Latest qualifying ${event}: $${fmtVol(poolData.sweepNotional)} at ${level}, ${age} ago. `
      + `Price is ${Math.abs(poolData.sweepRejectionPct).toFixed(2)}% ${isLong ? 'above' : 'below'} that level. `
      + `Watch for price to hold ${isLong ? 'above' : 'below'} ${level} and continue ${isLong ? 'higher' : 'lower'}; `
      + `a move back ${isLong ? 'below' : 'above'} ${level} invalidates the rejection. Evidence expires after 20m.`;
    if (poolData.sweepHasConflict) {
      tacticalGuidance += ' Mixed evidence: both long and short liquidation rejections qualify; direction follows the latest event.';
    }
    if ((isLong && whaleData.dominantSide === 'sellers') || (!isLong && whaleData.dominantSide === 'buyers')) {
      tacticalGuidance += ` Opposing whale flow: $${fmtVol(whaleData.directionalNotional)} ${whaleData.dominantSide}.`;
    }
  } else if (archetype === ARCHETYPES.VP_VAH_BREAK) {
    tacticalGuidance = `Tactical: Price is above Value Area High ($${fmtPrice(vpData.vah, coin)}). A sustained hold above VAH and bullish continuation remain unconfirmed.`;
  } else if (archetype === ARCHETYPES.VP_VAL_BREAK) {
    tacticalGuidance = `Tactical: Price is below Value Area Low ($${fmtPrice(vpData.val, coin)}). A sustained hold below VAL and bearish continuation remain unconfirmed.`;
  } else if (archetype === ARCHETYPES.VP_RANGE_FADE) {
    tacticalGuidance = vpData.isTestingVah
      ? `Tactical: Testing Value Area High resistance ($${fmtPrice(vpData.vah, coin)}). Possible mean reversion toward POC ($${fmtPrice(vpData.poc, coin)}); rejection and downward follow-through remain unconfirmed.`
      : `Tactical: Testing Value Area Low support ($${fmtPrice(vpData.val, coin)}). Possible mean reversion toward POC ($${fmtPrice(vpData.poc, coin)}); a support hold and upward follow-through remain unconfirmed.`;
  } else if (archetype === ARCHETYPES.BREAKOUT_LONG) {
    if (isReclaimingAvwapHigh) {
      const barStr = highBars > 0 ? ` (${highBars} bars ago)` : '';
      tacticalGuidance = `Tactical: Reclaiming Anchor High VWAP ($${fmtPrice(avwapHigh, coin)}) from the cycle peak${barStr}. Price reclaimed the cycle-peak anchored reference; watch for sustained continuation.`;
    } else {
      tacticalGuidance = `Tactical: Fresh breakout above 30D VWAP (${distTo30dPct >= 0 ? '+' : ''}${distTo30dPct.toFixed(1)}% above 30D rolling VWAP at $${fmtPrice(vwap30d, coin)}). Watch for sustained continuation and a defined entry/stop.`;
    }
  } else if (archetype === ARCHETYPES.BREAKDOWN_SHORT) {
    if (isLosingAvwapLow) {
      const barStr = lowBars > 0 ? ` (${lowBars} bars ago)` : '';
      tacticalGuidance = `Tactical: Breakdown below Anchor Low VWAP ($${fmtPrice(avwapLow, coin)}) from the cycle trough${barStr}. Price lost the cycle-trough anchored demand reference; watch for downside continuation.`;
    } else {
      tacticalGuidance = `Tactical: Fresh breakdown below 30D VWAP (${distTo30dPct >= 0 ? '+' : ''}${distTo30dPct.toFixed(1)}% below 30D rolling VWAP at $${fmtPrice(vwap30d, coin)}). Watch for sustained downside continuation and defined risk.`;
    }
  } else if (archetype === ARCHETYPES.MOMENTUM_LONG) {
    tacticalGuidance = `Tactical: Steady upward momentum (${change24h >= 0 ? '+' : ''}${change24h.toFixed(1)}%). Solid trend without parabolic exhaustion.`;
  } else if (archetype === ARCHETYPES.MOMENTUM_SHORT) {
    tacticalGuidance = `Tactical: Steady downward momentum (${change24h.toFixed(1)}%). Solid downtrend without panic capitulation exhaustion.`;
  } else if (archetype === ARCHETYPES.ABSORPTION_LONG) {
    tacticalGuidance = `Tactical: Possible sell-print absorption. Price is above a recent sell print with buyer-dominant trade flow; confirm sustained recovery.`;
  } else if (archetype === ARCHETYPES.ABSORPTION_SHORT) {
    tacticalGuidance = `Tactical: Possible buy-print absorption. Price is below a recent buy print with seller-dominant trade flow; confirm sustained breakdown.`;
  } else if (archetype === ARCHETYPES.CVD_LONG) {
    const pWow = cvdData.weeklyCvd?.priceChangeWowPct;
    const pStr = Number.isFinite(pWow) ? `${pWow.toFixed(1)}%` : '0.0%';
    if (cvdData.isConfluenceCounterLong) {
      const valStr = cvdData.cvdValue !== null ? cvdData.cvdValue.toFixed(2) : '-0.80+';
      tacticalGuidance = `Tactical: Late-week weekly CVD bull divergence with extreme price discount floor (${valStr}). High-conviction counter-trend long candidate; price is lower WoW (${pStr}) while structural volume delta accumulates.`;
    } else if (cvdData.isWeeklyBullDiv) {
      tacticalGuidance = `Tactical: Weekly CVD bull divergence. Price is lower WoW (${pStr}) while weekly CVD shows positive/accumulating buying volume delta; watch for reversal confirmation.`;
    } else {
      const candidate = change24h <= -0.2 ? 'reversal' : 'upside follow-through';
      tacticalGuidance = `Tactical: Positive CVD oscillator distance with flat or falling 24h price. Heuristic ${candidate} candidate; the OHLCV oscillator does not measure signed taker buying.`;
    }
  } else if (archetype === ARCHETYPES.CVD_SHORT) {
    const pWow = cvdData.weeklyCvd?.priceChangeWowPct;
    const pStr = Number.isFinite(pWow) ? `${pWow >= 0 ? '+' : ''}${pWow.toFixed(1)}%` : '0.0%';
    if (cvdData.isConfluenceCounterShort) {
      const valStr = cvdData.cvdValue !== null ? `+${cvdData.cvdValue.toFixed(2)}` : '+0.80+';
      tacticalGuidance = `Tactical: Late-week weekly CVD bear divergence with extreme price premium ceiling (${valStr}). High-conviction counter-trend short candidate; price pushed higher WoW (${pStr}) without structural volume delta support.`;
    } else if (cvdData.isWeeklyBearDiv) {
      tacticalGuidance = `Tactical: Weekly CVD bear divergence. Price is higher WoW (${pStr}) while weekly CVD is negative or deteriorating; watch for rejection and exhaustion.`;
    } else {
      tacticalGuidance = `Tactical: Negative CVD oscillator distance despite a positive 24h price move. Heuristic reversal candidate; watch for rejection. The OHLCV oscillator does not measure signed taker selling.`;
    }
  } else if (archetype === ARCHETYPES.WHALE_ACCUMULATION) {
    tacticalGuidance = whaleData.evidenceSource === 'print'
      ? 'Tactical: Recent qualifying large buy print. Broader accumulation and follow-through remain unconfirmed.'
      : 'Tactical: Large public-trade buy volume dominates the qualifying sample. Trader identity and sustained accumulation remain unconfirmed.';
  } else if (archetype === ARCHETYPES.WHALE_DISTRIBUTION) {
    tacticalGuidance = whaleData.evidenceSource === 'print'
      ? 'Tactical: Recent qualifying large sell print. Broader distribution and follow-through remain unconfirmed.'
      : 'Tactical: Large public-trade sell volume dominates the qualifying sample. Trader identity and sustained distribution remain unconfirmed.';
  } else if (archetype === ARCHETYPES.VOL_SQUEEZE) {
    tacticalGuidance = `Tactical: Closed 4h candles show contraction: recent mean true range is ${(compressionData.atrRatio * 100).toFixed(0)}% and trading-range width is ${(compressionData.rangeRatio * 100).toFixed(0)}% of the prior baseline. Elevated turnover; breakout direction remains unconfirmed.`;
  } else if (archetype === ARCHETYPES.HIGH_TURNOVER) {
    tacticalGuidance = `Tactical: Elevated volume turnover with a small net 24h move. Volatility contraction is ${compressionData.status === 'measured' ? 'not established by recent closed 4h candles' : 'unavailable without sufficient recent closed 4h candles'}; directional confirmation is pending.`;
  } else if (archetype === ARCHETYPES.VWAP_RESIST) {
    tacticalGuidance = activeResistCandidate.guidance;
  } else if (archetype === ARCHETYPES.VWAP_SUPPORT) {
    tacticalGuidance = activeSupportCandidate.guidance;
  } else if (archetype === ARCHETYPES.LIQ_MAGNET) {
    tacticalGuidance = poolData.isMagnetPull
      ? `Tactical: Dense resting short liquidation pool directly overhead ($${fmtVol(poolData.poolNotional)}). Price magnetically drawn to trigger stops; short squeeze fuel.`
      : `Tactical: Concentrated resting long liquidation pool directly below ($${fmtVol(poolData.poolNotional)}). Elevated cascade risk if support fails.`;
  } else if (isSqueeze) {
    const side = setupDirection === 'long' ? 'Short' : 'Long';
    const move = `${change24h >= 0 ? '+' : ''}${change24h.toFixed(1)}%`;
    const fund = `${funding >= 0 ? '+' : ''}${funding.toFixed(4)}%/h`;
    tacticalGuidance = hasSqueezeExecution
      ? `Tactical: ${side} squeeze candidate: $${fmtVol(setupEvidence.notional)} of ${side.toLowerCase()}s liquidated in the last 15m with a ${move} 24h move. Current predicted funding: ${fund}. Watch for continued ${setupDirection === 'long' ? 'upside' : 'downside'} pressure; confirmation is pending.`
      : `Tactical: ${side} squeeze risk from ${fund} current predicted funding and a ${move} 24h move. Funding indicates positioning pressure; no qualifying recent ${side.toLowerCase()} liquidation burst confirms a squeeze. Watch for forced ${setupDirection === 'long' ? 'buying' : 'selling'} and continued ${setupDirection === 'long' ? 'upside' : 'downside'} movement.`;
  } else if (archetype === ARCHETYPES.MISPRICING_ARB) {
    tacticalGuidance = `Tactical: Hyperliquid closed-session gap (${mispricingDeviation >= 0 ? '+' : ''}${mispricingDeviation.toFixed(2)}%) versus this instrument's Hyperliquid close at the underlying venue's closing time. This is not a measured cash-market basis or an executable arbitrage quote.`;
  } else if (archetype === ARCHETYPES.LIQ_FLUSH) {
    const dispVal = liqData.val15m > 0 ? liqData.val15m : liqData.totalVal;
    tacticalGuidance = `Tactical: Forced long liquidation cascade ($${fmtVol(dispVal)}). High orderbook stress; wait for liquidation exhaustion before considering mean-reversion.`;
  } else if (archetype === ARCHETYPES.VOL_SPIKE) {
    tacticalGuidance = `Tactical: Elevated volume turnover ($${fmtVol(dayNtlVlm)} 24h vol). A spike versus historical volume is not measured; monitor price structure and directional follow-through.`;
  } else if (archetype === ARCHETYPES.EXTENDED) {
    const vwapTarget = Number.isFinite(vwap7d)
      ? `7D rolling VWAP ($${fmtPrice(vwap7d, coin)})`
      : Number.isFinite(vwap30d)
      ? `30D rolling VWAP ($${fmtPrice(vwap30d, coin)})`
      : Number.isFinite(vwapMetrics?.vwap)
      ? `24h baseline VWAP ($${fmtPrice(vwapMetrics.vwap, coin)})`
      : 'VWAP';
    tacticalGuidance = `Tactical: Extended from 24h baseline (${change24h >= 0 ? '+' : ''}${change24h.toFixed(1)}%). Elevated risk of mean reversion toward ${vwapTarget}; avoid chasing without price consolidation.`;
  } else if (archetype === ARCHETYPES.WATCH) {
    if (isStraddlingVwap) {
      const straddleCandidates = [
        ...(isWeekMature ? [{ name: 'Weekly Open Anchored VWAP (WTD)', price: avwapWeek, dist: distToAvwapWeekPct }] : []),
        ...(isMonthMature ? [{ name: 'Monthly Open Anchored VWAP (MTD)', price: avwapMonth, dist: distToAvwapMonthPct }] : []),
        { name: 'Quarterly Open Anchored VWAP (QTD)', price: avwapQuarter, dist: distToAvwapQuarterPct },
        { name: 'Yearly Open Anchored VWAP (YTD)', price: avwapYear, dist: distToAvwapYearPct },
        { name: 'Anchor High AVWAP (cycle peak)', price: avwapHigh, dist: distToAvwapHighPct },
        { name: 'Anchor Low AVWAP (cycle trough)', price: avwapLow, dist: distToAvwapLowPct },
        { name: '7D rolling VWAP', price: vwap7d, dist: distTo7dPct },
        { name: '30D rolling VWAP', price: vwap30d, dist: distTo30dPct },
        { name: '90D rolling VWAP', price: vwap90d, dist: distTo90dPct },
      ].filter(c => Number.isFinite(c.price) && c.dist !== null && Math.abs(c.dist) < VWAP_DEADBAND_PCT);

      straddleCandidates.sort((a, b) => Math.abs(a.dist) - Math.abs(b.dist));
      const closest = straddleCandidates[0];

      triggerTag = `Level straddle (±${(VWAP_DEADBAND_PCT * 100).toFixed(0)}bps)`;
      if (closest) {
        const distStr = `${closest.dist >= 0 ? '+' : ''}${closest.dist.toFixed(2)}%`;
        tacticalGuidance = `Tactical: Straddling ${closest.name} ($${fmtPrice(closest.price, coin)}, ${distStr}) within the ±${(VWAP_DEADBAND_PCT * 100).toFixed(0)}bps deadband. Contested level without directional clearance; wait for a confirmed hold above or rejection below ${closest.name} ($${fmtPrice(closest.price, coin)}) before establishing directional bias.`;
      } else {
        tacticalGuidance = `Tactical: Straddling structural VWAP within the ±${(VWAP_DEADBAND_PCT * 100).toFixed(0)}bps deadband. Contested level without directional clearance; wait for a confirmed hold above or rejection below before establishing directional bias.`;
      }
    } else {
      tacticalGuidance = `Tactical: Neutral developing market structure. No urgent catalyst imbalance; monitor for emerging volume or momentum triggers.`;
    }
  }

  // Confluence integration with Copilot Signal
  let copilotSignal = null;
  let isToxicHalted = false;
  let hasCopilotFriction = false;
  const scoreBeforeCopilot = compositeScore;

  if (effectiveCopilotSignal && effectiveCopilotSignal.coin && String(coin).toUpperCase() === String(effectiveCopilotSignal.coin).toUpperCase()) {
    copilotSignal = effectiveCopilotSignal;
    const isToxic = Boolean(effectiveCopilotSignal.isToxicHalted || (effectiveCopilotSignal.reason && effectiveCopilotSignal.reason.includes('Toxic flow')));
    if (isToxic) {
      isToxicHalted = true;
      compositeScore = Math.max(0, compositeScore - 15);
      letterGrade = computeLetterGrade(compositeScore);
      triggerTag = '⚠️ Toxic halt';
      const haltSec = effectiveCopilotSignal.toxicHaltRemainingSeconds || 15;
      tacticalGuidance = `Tactical: Copilot toxic flow halt active (${haltSec}s cooldown). Microstructure sweep detected — adverse orderbook risk.`;
    } else {
      const act = String(effectiveCopilotSignal.action || 'HOLD').toUpperCase();
      const conv = Math.max(0, Math.min(1, finiteNumber(effectiveCopilotSignal.conviction)));
      const convPct = Math.round(conv * 100);
      const isBullishSetup = setupDirection === 'long';
      const isBearishSetup = setupDirection === 'short';

      if (act === 'BUY' && isBullishSetup) {
        const bonus = Math.round(conv * 15);
        compositeScore = Math.min(100, compositeScore + bonus);
        letterGrade = computeLetterGrade(compositeScore);
        triggerTag = `⚡ Copilot Buy (${convPct}%)`;
        tacticalGuidance = (tacticalGuidance ? tacticalGuidance + ' ' : '') + `Confluence: Copilot aligns BUY with ${convPct}% conviction.`;
      } else if (act === 'SELL' && isBearishSetup) {
        const bonus = Math.round(conv * 15);
        compositeScore = Math.min(100, compositeScore + bonus);
        letterGrade = computeLetterGrade(compositeScore);
        triggerTag = `⚡ Copilot Sell (${convPct}%)`;
        tacticalGuidance = (tacticalGuidance ? tacticalGuidance + ' ' : '') + `Confluence: Copilot aligns SELL with ${convPct}% conviction.`;
      } else if (act === 'SELL' && isBullishSetup && conv >= 0.65) {
        hasCopilotFriction = true;
        const penalty = Math.round(conv * 12);
        compositeScore = Math.max(0, compositeScore - penalty);
        letterGrade = computeLetterGrade(compositeScore);
        triggerTag = `⚠️ Sell friction (${convPct}%)`;
        tacticalGuidance = (tacticalGuidance ? tacticalGuidance + ' ' : '') + `⚠️ Orderflow Friction: Copilot detects opposing SELL pressure (${convPct}% conviction). Setup is fighting live DOM selling.`;
      } else if (act === 'BUY' && isBearishSetup && conv >= 0.65) {
        hasCopilotFriction = true;
        const penalty = Math.round(conv * 12);
        compositeScore = Math.max(0, compositeScore - penalty);
        letterGrade = computeLetterGrade(compositeScore);
        triggerTag = `⚠️ Buy friction (${convPct}%)`;
        tacticalGuidance = (tacticalGuidance ? tacticalGuidance + ' ' : '') + `⚠️ Orderflow Friction: Copilot detects opposing BUY pressure (${convPct}% conviction). Setup is fighting live DOM bids.`;
      }
    }
  }

  const copilotAdjustment = compositeScore - scoreBeforeCopilot;
  const whaleDirection = [ARCHETYPES.ABSORPTION_LONG, ARCHETYPES.ABSORPTION_SHORT].includes(archetype) ? whaleData.flowSide : whaleData.dominantSide;
  const opposingWhale = (setupDirection === 'long' && whaleDirection === 'sellers' && (whaleData.directionalNotional >= 250_000 || whaleData.score >= 60))
    || (setupDirection === 'short' && whaleDirection === 'buyers' && (whaleData.directionalNotional >= 250_000 || whaleData.score >= 60));
  const generalBuy = Math.max(0, finiteNumber(whaleData.generalFlow?.buyVol));
  const generalSell = Math.max(0, finiteNumber(whaleData.generalFlow?.sellVol));
  const generalTotal = generalBuy + generalSell;
  const opposingTakerFlow = Boolean(
    whaleData.generalFlow?.sampleCount >= 100
    && (generalTotal >= 250_000 || (generalBuy > 0 && generalSell > 0 && (generalSell / generalBuy >= 2.0 || generalBuy / generalSell >= 2.0)))
    && ((setupDirection === 'long' && generalSell > generalBuy * 1.5)
      || (setupDirection === 'short' && generalBuy > generalSell * 1.5))
  );
  const opposingWeeklyCvd = (setupDirection === 'long' && cvdData.isWeeklyBearDiv)
    || (setupDirection === 'short' && cvdData.isWeeklyBullDiv);
  const opposingWeeklyTrend = (setupDirection === 'long' && isWeeklyBearTrend)
    || (setupDirection === 'short' && isWeeklyBullTrend);
  const opposingNews = setupSentiment !== 'neutral'
    && newsData.dominantSentiment !== 'neutral'
    && setupSentiment !== newsData.dominantSentiment
    && newsData.count >= 2 && newsData.score >= 70 && newsData.sentimentConfidence >= 0.6;
  const positionGrowth = whaleData.positionGrowth;
  const opposingPositions = positionGrowth?.isEligible === true
    && ((setupDirection === 'long' && positionGrowth.direction === 'short')
      || (setupDirection === 'short' && positionGrowth.direction === 'long'));
  setupEvidence.conflicts = [
    ...(opposingWhale ? ['opposing whale flow'] : []),
    ...(opposingPositions ? ['opposing sampled whale position growth'] : []),
    ...(opposingWeeklyCvd ? [`opposing weekly CVD ${setupDirection === 'long' ? 'bear' : 'bull'} divergence`] : []),
    ...(opposingWeeklyTrend ? ['opposing weekly CVD trend'] : []),
    ...(opposingNews ? ['opposing news sentiment'] : []),
    ...(hasCopilotFriction ? ['opposing Copilot pressure'] : []),
    ...(setupEvidence.hasConflict && !opposingWhale ? ['mixed whale or sweep evidence'] : []),
  ];
  const isTier1MacroLong = setupDirection === 'long' && (isMacroBullStack || isAvwapBullStack) && !opposingPositions && !opposingNews && !hasCopilotFriction && !opposingWhale;
  const isTier1MacroShort = setupDirection === 'short' && (isMacroBearStack || isAvwapBearStack) && !opposingPositions && !opposingNews && !hasCopilotFriction && !opposingWhale;
  const isTier1MacroStack = (isTier1MacroLong || isTier1MacroShort) && compositeScore >= 55;

  const hasHardConflict = Boolean(
    opposingPositions
    || opposingWhale
    || opposingNews
    || hasCopilotFriction
    || (setupEvidence.hasConflict && !opposingWeeklyCvd && !opposingWeeklyTrend)
  );

  setupEvidence.hasConflict = hasHardConflict || (!isTier1MacroStack && (opposingWeeklyCvd || opposingWeeklyTrend));
  setupEvidence.hasCvdHeadwind = Boolean((opposingWeeklyCvd || opposingWeeklyTrend) && isTier1MacroStack);
  if (opposingPositions && positionGrowth) {
    const oppDir = positionGrowth.direction.toUpperCase();
    const netUsd = positionGrowth.direction === 'long' ? positionGrowth.longNetUsd : positionGrowth.shortNetUsd;
    tacticalGuidance += ` Opposing sampled whale positions: net ${oppDir} growth (+$${fmtVol(netUsd)}) across ${positionGrowth.verifiedWallets} sampled wallets opposes the ${setupDirection.toUpperCase()} candidate. Directional confirmation is pending.`;
  }
  if (opposingNews) {
    tacticalGuidance += ` Opposing news sentiment: ${newsData.dominantSentiment} sentiment dominates ${newsData.count} recent relevant stories against the ${setupDirection.toUpperCase()} candidate. Directional confirmation is pending.`;
  }
  if (opposingWeeklyCvd && cvdData.weeklyCvd) {
    const w = cvdData.weeklyCvd;
    tacticalGuidance += ` Opposing weekly CVD ${setupDirection === 'long' ? 'bear' : 'bull'} divergence: price moved ${w.priceChangeWowPct >= 0 ? '+' : ''}${w.priceChangeWowPct.toFixed(1)}% WoW while weekly CVD is ${w.currCvd < 0 ? 'negative' : 'diverging'} (${w.currCvd >= 0 ? '+' : ''}${fmtVol(w.currCvd)} vs prev ${w.prevCvd >= 0 ? '+' : ''}${fmtVol(w.prevCvd)}).`;
  }
  if (opposingWeeklyTrend) {
    const trendClean = String(cvdData.weeklyTrend || '').replace(/\s+aligned$/i, '').toLowerCase();
    tacticalGuidance += ` Opposing weekly CVD trend: price and volume delta are ${trendClean} aligned against the ${setupDirection.toUpperCase()} candidate. Weekly confirmation is pending.`;
  }
  if (archetype === ARCHETYPES.VP_RANGE_FADE && [opposingWhale, opposingWeeklyCvd || opposingWeeklyTrend, hasCopilotFriction].filter(Boolean).length >= 2) {
    setupEvidence.confirmation = 'contested';
    setupEvidence.presentation = 'watch';
    triggerTag += ' · watch';
    tacticalGuidance += ' Multiple observed signals oppose this value-area fade; watch for a level hold or rejection before directional confirmation.';
  }
  if ([ARCHETYPES.VP_VAH_BREAK, ARCHETYPES.VP_VAL_BREAK, ARCHETYPES.BREAKOUT_LONG, ARCHETYPES.BREAKDOWN_SHORT].includes(archetype)) {
    if (opposingTakerFlow || opposingWhale || hasCopilotFriction) {
      setupEvidence.confirmation = 'contested';
      setupEvidence.presentation = 'watch';
      if (!triggerTag.includes('watch')) {
        triggerTag += ' · watch';
      }
      tacticalGuidance += ` Opposing live orderflow: order flow is ${setupDirection === 'long' ? 'seller' : 'buyer'}-dominated at this breakout reference. Breakout continuation is unconfirmed; watch for absorption before entry.`;
    }
  }

  const candidateCandle = activeCandle || (compressionCandles?.length > 0 ? compressionCandles.at(-1) : null);
  const resolvedActiveCandle = candidateCandle ? {
    open: Number(candidateCandle.open ?? candidateCandle.o),
    close: Number(candidateCandle.close ?? candidateCandle.c),
    high: Number(candidateCandle.high ?? candidateCandle.h),
    low: Number(candidateCandle.low ?? candidateCandle.l),
  } : null;

  const signalStageInfo = classifySignalStage({
    coin,
    archetype,
    setupDirection,
    setupEvidence,
    currentPx,
    change24h,
    extScore,
    volScore,
    fundScore,
    vwapMetrics,
    vpData,
    cvdData,
    poolData,
    whaleData,
    activeIndicators: {
      ...activeIndicators,
      vwap30d,
      vwap7d,
      vwap90d,
      vwap365d,
      avwapYear,
      avwapQuarter,
      avwapMonth,
      avwapWeek,
      avwapHigh,
      avwapLow,
      avwapYtdHigh,
      avwapYtdLow,
      highBars,
      lowBars,
      ath: resolvedAth,
      atl: resolvedAtl,
    },
    activeCandle: resolvedActiveCandle,
    isUpsideClimax,
    isDownsideClimax,
    isBottomReversal,
    isExtendedRecovery,
    isTopBreakdown,
    isTopPullback,
    isBreakingOut30d,
    isBreakingDown30d,
    isHealthyMomentum,
    isHealthyMomentumShort,
    isVpVahBreak,
    isVpValBreak,
    isLiqSweepReversal,
    isWhaleAbsorption,
    isWhaleAbsorptionShort,
    hasShortSqueezeExecution,
    hasLongSqueezeExecution,
    isTesting30dResist,
    isTesting90dResist,
    isTesting7dSupport,
    isTesting90dSupport,
    isTestingAvwapHigh,
    isReclaimingAvwapHigh,
    isTestingAvwapLow,
    isLosingAvwapLow,
    hasAvwapResist,
    resolvedAth,
    resolvedAtl,
    vwap30d,
    vwap7d,
    avwapHigh,
    avwapLow,
    isAvwapBullStack,
    isAvwapBearStack,
    isMacroBullStack,
    isMacroBearStack,
    activeVwapSupportLevel,
    activeVwapResistLevel,
  });

  setupEvidence.stage = signalStageInfo.stage;
  setupEvidence.stageLabel = signalStageInfo.stageLabel;
  if (!setupEvidence.price && signalStageInfo.supportResistanceLevel > 0) {
    setupEvidence.price = signalStageInfo.supportResistanceLevel;
  }

  let targetPrice = null;
  let targetPrice2R = null;
  let targetPrice3R = null;
  let riskRewardRatio = null;

  const invPrice = signalStageInfo.invalidationPrice;
  if (currentPx > 0 && invPrice > 0 && setupDirection !== 'neutral') {
    if (setupDirection === 'long' && currentPx > invPrice) {
      const risk = currentPx - invPrice;
      targetPrice2R = currentPx + 2.0 * risk;
      targetPrice3R = currentPx + 3.0 * risk;
      targetPrice = targetPrice2R;
      riskRewardRatio = 2.0;
    } else if (setupDirection === 'short' && currentPx < invPrice) {
      const risk = invPrice - currentPx;
      targetPrice2R = Math.max(0, currentPx - 2.0 * risk);
      targetPrice3R = Math.max(0, currentPx - 3.0 * risk);
      targetPrice = targetPrice2R;
      riskRewardRatio = 2.0;
    }
  }

  return {
    signalStage: signalStageInfo.stage,
    signalStageLabel: signalStageInfo.stageLabel,
    signalStageReason: signalStageInfo.reason,
    invalidationPrice: signalStageInfo.invalidationPrice,
    supportResistanceLevel: signalStageInfo.supportResistanceLevel,
    targetPrice,
    targetPrice2R,
    targetPrice3R,
    riskRewardRatio,
    executionProfile: signalStageInfo.executionProfile,
    isConfirmed: signalStageInfo.isConfirmed,
    isEarlyDca: signalStageInfo.isEarlyDca,
    setupDirection,
    setupEvidence,
    coin,
    displayCoin: coinToTabId(coin),
    score: compositeScore,
    intensityScore: Math.max(0, Math.min(10, Math.round(compositeScore / 10))),
    intensity: Math.max(0, Math.min(10, Math.round(compositeScore / 10))),
    letterGrade,
    dataReadiness,
    archetype,
    triggerTag,
    tacticalGuidance,
    copilotSignal,
    copilotAdjustment,
    hasCopilotFriction,
    jevSignal: copilotSignal,
    jevAdjustment: copilotAdjustment,
    hasJevFriction: hasCopilotFriction,
    isToxicHalted,
    currentPx,
    change24h,
    dayNtlVlm,
    oi,
    funding,
    ath: resolvedAth,
    atl: resolvedAtl,
    distFromAthPct,
    distFromAtlPct,
    rangePercentile,
    isMacroLowRange,
    isMacroHighRange,
    extScore,
    liqScore: liqData.score,
    volScore,
    fundScore,
    vwapScore: effectiveVwapScore,
    cvdScore: cvdData.score,
    whaleScore: whaleData.score,
    newsScore: newsData.score,
    vpScore: vpData.score,
    poolScore: poolData.score,
    mispricingScore,
    vwapMetrics,
    liqData,
    cvdData,
    whaleData,
    newsData,
    vpData,
    poolData,
    compressionData,
    mispricingDeviation,
    activeIndicators: activeIndicators ? {
      vwap30d,
      vwap7d,
      vwap90d,
      vwap365d,
      distTo30dPct,
      distTo7dPct,
      distTo90dPct,
      cvdDelta,
      lastWhaleMarker,
      isWhaleDistribution,
      isWhaleAccumulation,
      isWhaleAbsorption,
      isWhaleAbsorptionShort,
      isTesting30dResist,
      isTesting7dResist,
      isBreakingOut30d,
      isBreakingDown30d,
      isTesting7dSupport,
      isTesting30dSupport,
      isTesting90dResist,
      isTesting90dSupport,
      isMacroBullStack,
      isMacroBearStack,
      avwapYear,
      avwapQuarter,
      avwapMonth,
      avwapWeek,
      avwapHigh,
      avwapLow,
      avwapYtdHigh,
      avwapYtdLow,
      distToAvwapYearPct,
      distToAvwapQuarterPct,
      distToAvwapMonthPct,
      distToAvwapWeekPct,
      distToAvwapHighPct,
      distToAvwapLowPct,
      distToAvwapYtdHighPct,
      distToAvwapYtdLowPct,
      isAvwapBullStack,
      isAvwapBearStack,
      isTestingAvwapHigh,
      isReclaimingAvwapHigh,
      isTestingAvwapLow,
      isLosingAvwapLow,
      isTestingAvwapYearResist,
      isTestingAvwapYearSupport,
      isTestingAvwapQuarterResist,
      isTestingAvwapQuarterSupport,
      isTestingAvwapMonthResist,
      isTestingAvwapMonthSupport,
      isTestingAvwapWeekResist,
      isTestingAvwapWeekSupport,
      isStraddlingVwap,
      avwaps: activeIndicators?.avwaps || null,
      isUpsideClimax,
      isDownsideClimax,
      isBottomReversal,
      isTopBreakdown,
      isHealthyMomentum,
      isHealthyMomentumShort,
      monthlyVp: activeMonthlyVp,
      quarterlyVp: activeQuarterlyVp,
      liquidationClusters: activeClusters,
      sessionVwapDaily: activeSessionVwap,
      weeklyCvd: cvdData.weeklyCvd,
      ath: resolvedAth,
      atl: resolvedAtl,
    } : null,
  };
}

export const DEFAULT_MIN_SCANNER_OI = 25_000_000;
export const DEFAULT_MIN_SCANNER_VOL = 10_000_000;

export function meetsScannerLiquidityFloor(snapshot, minOi = DEFAULT_MIN_SCANNER_OI, minDayVol = DEFAULT_MIN_SCANNER_VOL) {
  return Math.max(0, finiteNumber(snapshot?.oi)) >= minOi
    && Math.max(0, finiteNumber(snapshot?.dayNtlVlm)) >= minDayVol;
}

export function isScannerSnapshotFresh(snapshot, now = Date.now()) {
  return snapshot?.updatedAt == null || Boolean(freshEntry(snapshot, now, 5 * 60_000, snapshot.updatedAt));
}

function getCandlesForCoin(coin, upperCoin) {
  if (typeof rvwapSourceCache?.get === 'function') {
    const rvwapRows = rvwapSourceCache.get(coin) || rvwapSourceCache.get(upperCoin);
    if (Array.isArray(rvwapRows) && rvwapRows.length > 0) return rvwapRows;
  }
  if (typeof candleCache?.get === 'function') {
    const c = candleCache.get(`${upperCoin}:4h`) || candleCache.get(`${coin}:4h`);
    if (Array.isArray(c) && c.length > 0) return c;
  }
  return null;
}

function candleTimeMs(candle) {
  const raw = Number(candle?.t ?? candle?.T ?? candle?.time ?? 0);
  if (!Number.isFinite(raw) || raw <= 0) return 0;
  return raw < 100_000_000_000 ? raw * 1000 : raw;
}

function candleCloseTimeMs(candle) {
  const rawCloseTime = Number(candle?.T ?? candle?.closeTime ?? 0);
  if (rawCloseTime > 0) return rawCloseTime < 100_000_000_000 ? rawCloseTime * 1000 : rawCloseTime;
  const openTime = candleTimeMs(candle);
  return openTime ? openTime + FOUR_HOURS_MS : 0;
}

function getClosedCandles(rows, now) {
  if (!Array.isArray(rows)) return [];
  return rows.filter((candle) => {
    const closeTime = candleCloseTimeMs(candle);
    return closeTime > 0 && closeTime <= now;
  });
}

function hasRecentClosed4hCandle(rows, now) {
  if (!Array.isArray(rows) || rows.length === 0) return false;
  for (let index = rows.length - 1; index >= 0; index--) {
    const closeTime = candleCloseTimeMs(rows[index]);
    if (closeTime > now) continue;
    return closeTime > 0 && now - closeTime <= 8 * SIXTY_MIN_MS;
  }
  return false;
}

function candleWindow(rows, lookbackBars, now, meta, memo = null) {
  if (!Array.isArray(rows)) return null;
  const windowStart = Math.floor(now / FOUR_HOURS_MS) * FOUR_HOURS_MS - lookbackBars * FOUR_HOURS_MS;
  const sparseVerified = Number(meta?.coverageStartMs) > 0 && Number(meta.coverageStartMs) <= windowStart
    && Number(meta?.gapFromMs) === 0 && sourceEligibility(meta, now).eligible;
  const key = `${windowStart}:${sparseVerified}:${rows.length}:${candleTimeMs(rows.at(-1))}`;
  let window;
  let indices;
  if (memo?.key === key) {
    // Retain indices, not borrowed row objects. An equivalent REST adoption
    // can replace those objects while a retired source is still referenced.
    window = memo.indices.map(index => rows[index]);
  } else if (sparseVerified) {
    // Preserve filter(...).slice(-N) semantics even for unordered input, while
    // stopping after the needed suffix instead of scanning deep history five
    // times for the 7D/30D/90D source windows on every live-price evaluation.
    window = [];
    indices = [];
    for (let index = rows.length - 1; index >= 0 && window.length < lookbackBars; index--) {
      if (candleTimeMs(rows[index]) >= windowStart) { window.push(rows[index]); indices.push(index); }
    }
    window.reverse();
    indices.reverse();
  } else {
    window = rows.slice(-lookbackBars);
    indices = Array.from({ length: window.length }, (_, index) => rows.length - window.length + index);
  }
  if (memo && memo.key !== key) {
    memo.key = key;
    memo.indices = indices;
    memo.includesTail = window.length > 0 && window.at(-1) === rows.at(-1);
    memo.validPrefix = (memo.includesTail ? window.slice(0, -1) : window).every(validCandle);
    memo.contiguous = window.every((row, index) => index === 0
      || candleTimeMs(row) - candleTimeMs(window[index - 1]) === FOUR_HOURS_MS);
  }
  const valid = memo ? memo.validPrefix && (!memo.includesTail || validCandle(rows.at(-1)))
    : window.every(validCandle);
  if (window.length < 5 || !valid) return null;
  if (sparseVerified) return window;
  if (window.length < lookbackBars) return null;
  const start = candleTimeMs(window[0]);
  const end = candleTimeMs(window.at(-1));
  if (!start || !end || end < start || start > now - (lookbackBars - 1) * FOUR_HOURS_MS + FOUR_HOURS_MS
    || end < now - 8 * SIXTY_MIN_MS || end > now + SIXTY_MIN_MS) return null;
  if (memo) {
    if (!memo.contiguous) return null;
  } else {
    for (let i = 1; i < window.length; i++) {
      if (candleTimeMs(window[i]) - candleTimeMs(window[i - 1]) !== FOUR_HOURS_MS) return null;
    }
  }
  return window;
}

function verifiedNoRecentTrades(rows, meta, now) {
  const last = rows?.at(-1);
  const closedAt = candleCloseTimeMs(last);
  return closedAt > 0 && closedAt <= now && Number(meta?.verifiedFromMs) > 0
    && Number(meta.verifiedFromMs) <= candleTimeMs(last) && Number(meta?.gapFromMs) === 0;
}

function candleSeriesSignature(coin, rows) {
  // Compare every consumed field, including in-place interior corrections.
  // A sampled fingerprint or array-identity cache misses those corrections.
  // Keep scalar values and an opaque local revision instead of allocating and
  // serializing thousands of nested arrays on every universe evaluation.
  let cached = candleSignatureCache.get(coin);
  if (!cached) {
    cached = { values: [], signature: '', memo: {} };
    candleSignatureCache.set(coin, cached);
    if (candleSignatureCache.size > 131) {
      candleSignatureCache.delete(candleSignatureCache.keys().next().value);
    }
  }
  const values = cached.values;
  let changed = values.length !== rows.length * 8;
  let prefixChanged = changed;
  let offset = 0;
  for (const candle of rows) {
    const t = candleTimeMs(candle), end = candleCloseTimeMs(candle);
    const o = candle?.o ?? candle?.open, h = candle?.h ?? candle?.high;
    const l = candle?.l ?? candle?.low, c = candle?.c ?? candle?.close;
    const v = candle?.v ?? candle?.volume, delta = candle?.cvdDelta ?? null;
    // Non-scalar exchange fields conservatively invalidate every evaluation.
    // Normal scalar fields need no per-row arrays, strings or callbacks.
    const scalarFields = typeof o !== 'object' && typeof h !== 'object'
      && typeof l !== 'object' && typeof c !== 'object' && typeof v !== 'object'
      && (delta === null || typeof delta !== 'object');
    if (!scalarFields || values[offset] !== t || values[offset + 1] !== end
      || values[offset + 2] !== o || values[offset + 3] !== h
      || values[offset + 4] !== l || values[offset + 5] !== c
      || values[offset + 6] !== v || values[offset + 7] !== delta) {
      values[offset] = t; values[offset + 1] = end;
      values[offset + 2] = o; values[offset + 3] = h;
      values[offset + 4] = l; values[offset + 5] = c;
      values[offset + 6] = v; values[offset + 7] = delta;
      changed = true;
      if (offset < (rows.length - 1) * 8) prefixChanged = true;
    }
    offset += 8;
  }
  values.length = offset;
  if (changed) cached.signature = `candles-${++candleSignatureRevision}`;
  if (prefixChanged) cached.memo = {};
  return cached.signature;
}

/** Prioritize usable evidence; intensity is never a prediction probability. */
export function computeScannerRankingQuality(opportunity = {}) {
  const coverage = opportunity.dataReadiness;
  const evidence = opportunity.setupEvidence;
  const halted = opportunity.isToxicHalted === true;
  const complete = coverage?.status === 'ready' && coverage.isProvisional === false
    && coverage.requiredInputs === 5 && coverage.availableInputs === 5
    && Array.isArray(coverage.missingInputs) && coverage.missingInputs.length === 0;
  const directional = ['long', 'short'].includes(opportunity.setupDirection)
    && Number.isFinite(opportunity.currentPx) && opportunity.currentPx > 0;
  const conflict = evidence?.hasConflict === true
    || evidence?.confirmation === 'contested' || evidence?.presentation === 'watch'
    || (Array.isArray(evidence?.conflicts) && evidence.conflicts.length > 0);
  const riskOnly = evidence?.kind === 'funding-pressure'
    || evidence?.kind === 'cvd-oscillator-candidate'
    || opportunity.archetype === ARCHETYPES.LIQ_MAGNET;
  const usable = directional && !conflict && !riskOnly
    && opportunity.archetype !== ARCHETYPES.WATCH;

  if (halted) return { priority: 0, status: 'halted', reason: 'Toxic flow halt.' };
  const reason = conflict ? 'Conflicting directional evidence.'
    : evidence?.kind === 'funding-pressure' ? 'Funding pressure without qualifying executed liquidations.'
    : evidence?.kind === 'cvd-oscillator-candidate' ? 'Price/CVD distance hypothesis; signed volume direction is not established.'
    : opportunity.archetype === ARCHETYPES.LIQ_MAGNET ? 'Resting liquidity estimate; price movement remains unconfirmed.'
    : !directional || opportunity.archetype === ARCHETYPES.WATCH ? 'No directional candidate.'
    : !complete ? 'Core source coverage is incomplete.'
    : 'Complete core sources; no detected directional conflict. Candidate only.';
  // Source completeness precedes intensity; incomplete and watch rows remain visible.
  const signalStage = opportunity.signalStage || (usable ? (opportunity.isConfirmed ? SIGNAL_STAGES.CONFIRMED : SIGNAL_STAGES.EARLY_DCA) : SIGNAL_STAGES.NEUTRAL_WATCH);
  return { priority: complete ? (usable ? 4 : 3) : (usable ? 2 : 1),
    status: usable ? (complete ? 'candidate' : 'provisional') : 'watch', reason, signalStage };
}

const scannerSetupHistoryByCoin = new Map();
const scannerEstablishedCandidateByCoin = new Map();

export function clearScannerSetupHistory() {
  scannerSetupHistoryByCoin.clear();
  scannerEstablishedCandidateByCoin.clear();
}

export function compareScannerOpportunities(a, b) {
  const priority = (b.rankingQuality?.priority ?? computeScannerRankingQuality(b).priority)
    - (a.rankingQuality?.priority ?? computeScannerRankingQuality(a).priority);
  if (priority) return priority;

  const scoreDiff = finiteNumber(b.score) - finiteNumber(a.score);
  if (scoreDiff) return scoreDiff;

  const volume = finiteNumber(b.dayNtlVlm) - finiteNumber(a.dayNtlVlm);
  return volume || String(a.coin || '').localeCompare(String(b.coin || ''));
}


/**
 * Evaluates the full universe of assets and returns sorted opportunity rankings.
 * Enforces separate $50M OI and $10M 24h volume floors,
 * so illiquid micro-caps and low-OI tokens do not clutter opportunity rankings.
 */
export function evaluateMarketUniverse({
  assetSnapshots = {},
  allMids = {},
  lastPriceUpdateAt = null,
  liquidationCache = null,
  stockMispricing = [],
  coinIndicatorCache = null,
  cvdReadings = null,
  flowCache = null,
  whaleFlowCache = null,
  isFlowEligible = null,
  getPositionGrowth = null,
  largeTradeCache = null,
  newsByCoin = null,
  activeCopilotSignal = null,
  copilotSignalsByCoin = null,
  activeJevSignal = null,
  jevSignalsByCoin = null,
  minScore = 20,
  minOi = DEFAULT_MIN_SCANNER_OI,
  minDayVol = DEFAULT_MIN_SCANNER_VOL,
  isHideListed = null,
  onEvaluation = null,
  now = Date.now(),
} = {}) {
  const effectiveActiveCopilotSignal = activeCopilotSignal || activeJevSignal;
  const effectiveCopilotSignalsByCoin = copilotSignalsByCoin || jevSignalsByCoin;
  const results = [];
  const entries = Object.entries(assetSnapshots || {});

  // Keep only recent, closed-session references. The poller retains its last
  // response on failure, so a stale row must not keep generating signals.
  const mispricingMap = new Map();
  if (Array.isArray(stockMispricing)) {
    for (const item of stockMispricing) {
      const asOfMs = Number(item?.asOfMs);
      const sessionCloseMs = Number(item?.sessionCloseMs);
      const closePx = Number(item?.closePx);
      if (!item?.coin || !CLOSED_MISPRICING_STATES.has(item.sessionState)
        || !Number.isFinite(asOfMs) || asOfMs <= 0 || now < asOfMs || now - asOfMs > MAX_MISPRICING_AGE_MS
        || !Number.isFinite(sessionCloseMs) || sessionCloseMs <= 0 || sessionCloseMs > asOfMs
        || !Number.isFinite(closePx) || closePx <= 0) continue;
      mispricingMap.set(String(item.coin).toUpperCase(), closePx);
    }
  }

  for (const [coin, snap] of entries) {
    if (!coin || !snap) continue;
    if (typeof isHideListed === 'function' && isHideListed(coin)) continue;
    if (!isScannerSnapshotFresh(snap, now)) continue;

    const upperCoin = String(coin).toUpperCase();
    const markPx = finiteNumber(snap.markPx);
    const midRaw = Number(allMids?.[coin] ?? allMids?.[upperCoin]);
    const midUpdatedAt = lastPriceUpdateAt?.[coin] ?? lastPriceUpdateAt?.[upperCoin];
    const midFresh = !lastPriceUpdateAt || freshEntry(snap, now, 60_000, midUpdatedAt);
    const currentPx = midFresh && Number.isFinite(midRaw) && midRaw > 0 ? midRaw : markPx;
    if (!(currentPx > 0)) continue;
    const snapshotChange = finiteNumber(snap.change);
    const previousDayPx = markPx > 0 && snapshotChange > -100 ? markPx / (1 + snapshotChange / 100) : 0;
    const change24h = currentPx !== markPx && previousDayPx > 0
      ? (currentPx / previousDayPx - 1) * 100 : snapshotChange;
    const dayNtlVlm = Math.max(0, finiteNumber(snap.dayNtlVlm));
    const oi = Math.max(0, finiteNumber(snap.oi));
    const funding = finiteNumber(snap.funding);

    // Both floors are required, including for the selected chart coin.
    if (!meetsScannerLiquidityFloor(snap, minOi, minDayVol)) continue;

    const candleRows = getCandlesForCoin(coin, upperCoin);
    const candleMeta = rvwapSourceMetaCache.get(coin) || rvwapSourceMetaCache.get(upperCoin);
    const candleVerifiedAt = Number(candleMeta?.verifiedAt) || 0;
    const candleEligibility = sourceEligibility(candleMeta, now);
    const candleSourceFresh = candleEligibility.eligible;
    const closedCandleRows = getClosedCandles(candleRows, Math.min(now, candleVerifiedAt));
    const scannerCandleRows = candleSourceFresh ? closedCandleRows : [];
    const scannerCandleSignature = scannerCandleRows.length ? `${candleSeriesSignature(upperCoin, scannerCandleRows)}:${Math.floor(now / FOUR_HOURS_MS)}:${candleMeta?.coverageStartMs || 0}` : '';
    let liqs = [];
    if (liquidationCache instanceof Map) {
      liqs = liquidationCache.get(coin) || liquidationCache.get(upperCoin) || [];
    } else if (liquidationCache) {
      liqs = liquidationCache[coin] || liquidationCache[upperCoin] || [];
    }

    const cachedIndicators = (coinIndicatorCache instanceof Map)
      ? (coinIndicatorCache.get(upperCoin) || coinIndicatorCache.get(coin))
      : (coinIndicatorCache ? (coinIndicatorCache[upperCoin] || coinIndicatorCache[coin]) : null);
    const coinIndicators = cachedIndicators;
    const referenceClose = mispricingMap.get(upperCoin);
    const mispricingDev = referenceClose > 0 ? ((currentPx - referenceClose) / referenceClose) * 100 : 0;

    // Extract CVD reading if available
    let coinCvd = null;
    let coinCvdSource = null;
    if (cvdReadings instanceof Map) {
      const entry = cvdReadings.get(coin) ?? cvdReadings.get(upperCoin);
      coinCvdSource = entry ?? null;
      coinCvd = getFreshCvdValue(entry, now);
    } else if (cvdReadings) {
      const entry = cvdReadings[coin] ?? cvdReadings[upperCoin];
      coinCvdSource = entry ?? null;
      coinCvd = getFreshCvdValue(entry, now);
    }

    // Extract live flow and whale flow if available
    let coinFlow = null;
    if (flowCache instanceof Map) {
      coinFlow = flowCache.get(coin) || flowCache.get(upperCoin) || null;
    } else if (flowCache) {
      coinFlow = flowCache[coin] || flowCache[upperCoin] || null;
    }

    let coinWhaleFlow = null;
    if (whaleFlowCache instanceof Map) {
      coinWhaleFlow = whaleFlowCache.get(coin) || whaleFlowCache.get(upperCoin) || null;
    } else if (whaleFlowCache) {
      coinWhaleFlow = whaleFlowCache[coin] || whaleFlowCache[upperCoin] || null;
    }

    // Use the newest available live large-trade print, not chart-history markers.
    const trades = largeTradeCache instanceof Map
      ? (largeTradeCache.get(coin) || largeTradeCache.get(upperCoin))
      : (largeTradeCache?.[coin] || largeTradeCache?.[upperCoin]);
    const flowSubscriptionEligible = typeof isFlowEligible !== 'function' || isFlowEligible(coin);
    coinFlow = freshEntry(coinFlow, now, SIXTY_MIN_MS);
    coinWhaleFlow = freshEntry(coinWhaleFlow, now, SIXTY_MIN_MS);
    if (!flowSubscriptionEligible) {
      coinFlow = coinWhaleFlow = null;
    }
    if (typeof getPositionGrowth === 'function') {
      // Independently delivered account evidence must not revive old flow.
      const { positionGrowth: previousPositions, ...flowOnly } = coinWhaleFlow || {};
      const positions = getPositionGrowth(coin);
      coinWhaleFlow = positions ? { ...flowOnly, positionGrowth: positions } : flowOnly;
    }
    const coinWhaleMarker = resolveLatestWhaleMarker(trades, now);

    // Extract news items if available
    let coinNews = [];
    if (newsByCoin instanceof Map) {
      coinNews = newsByCoin.get(coin) || newsByCoin.get(upperCoin) || [];
    } else if (newsByCoin) {
      coinNews = newsByCoin[coin] || newsByCoin[upperCoin] || [];
    }

    // Resolve macro ATH and ATL from snapshot or candle cache
    let coinAth = Number(snap.ath) > 0 ? Number(snap.ath) : null;
    let coinAtl = Number(snap.atl) > 0 ? Number(snap.atl) : null;

    if ((!coinAth || !coinAtl) && coinIndicators?.ath && coinIndicators?.atl) {
      coinAth = coinIndicators.ath;
      coinAtl = coinIndicators.atl;
    }

    if (!coinAth || !coinAtl) {
      if (Array.isArray(candleRows) && candleRows.length > 0) {
        const sigMemo = scannerCandleRows.length > 0 && closedCandleRows.length >= candleRows.length - 1
          ? candleSignatureCache.get(upperCoin)?.memo
          : null;
        let maxH = 0;
        let minL = Infinity;
        let startIndex = 0;
        if (sigMemo) {
          const prefixCount = Math.max(0, closedCandleRows.length - 1);
          if (sigMemo.extremes?.prefixCount === prefixCount) {
            maxH = sigMemo.extremes.maxH;
            minL = sigMemo.extremes.minL;
            startIndex = prefixCount;
          } else {
            for (let i = 0; i < prefixCount; i++) {
              const r = candleRows[i];
              const h = Number(r.h ?? r.high);
              const l = Number(r.l ?? r.low);
              if (h > maxH) maxH = h;
              if (l > 0 && l < minL) minL = l;
            }
            sigMemo.extremes = { prefixCount, maxH, minL };
            startIndex = prefixCount;
          }
        }
        for (let i = startIndex; i < candleRows.length; i++) {
          const r = candleRows[i];
          const h = Number(r.h ?? r.high);
          const l = Number(r.l ?? r.low);
          if (h > maxH) maxH = h;
          if (l > 0 && l < minL) minL = l;
        }
        if (maxH > 0 && minL < Infinity && maxH >= minL) {
          if (!coinAth) coinAth = maxH;
          if (!coinAtl) coinAtl = minL;
        }
      }
    }

    // Resolve Monthly & Quarterly Volume Profile, multi-horizon VWAPs, and Liquidity Clusters
    let coinMonthlyVp = coinIndicators?.monthlyVp || coinIndicators?.volumeProfile || null;
    let coinQuarterlyVp = coinIndicators?.quarterlyVp || null;
    let coinClusters = coinIndicators?.liquidationClusters || [];
    let coinVwap7d = coinIndicators?.vwap7d ?? coinIndicators?.rvwap7d ?? null;
    let coinVwap30d = coinIndicators?.vwap30d ?? coinIndicators?.rvwap30d ?? null;
    let coinVwap90d = coinIndicators?.vwap90d ?? coinIndicators?.rvwap90d ?? null;
    let coinSigma30d = coinIndicators?.sigma30d ?? null;
    let coinSigma30dPct = coinIndicators?.sigma30dPct ?? null;
    let coinSigma7d = coinIndicators?.sigma7d ?? null;
    let coinSigma90d = coinIndicators?.sigma90d ?? null;
    let coinVwapBands = coinIndicators?.vwapBands ?? null;
    let coinAvwaps = coinIndicators?.avwaps || null;
    let coinWeeklyCvd = coinIndicators?.weeklyCvd || null;
    if (coinIndicators?.scannerCandleSignature && scannerCandleRows.length < 5) {
      coinMonthlyVp = coinQuarterlyVp = coinVwap7d = coinVwap30d = coinVwap90d = null;
      coinSigma30d = coinSigma30dPct = coinSigma7d = coinSigma90d = null;
      coinVwapBands = null;
      coinAvwaps = null;
      coinWeeklyCvd = null;
    }

    const scannerIndicatorsMatchCandleSource = Boolean(
      scannerCandleSignature && coinIndicators?.scannerCandleSignature === scannerCandleSignature
      && now >= finiteNumber(coinIndicators?.scannerIndicatorsUpdatedAt)
      && now - finiteNumber(coinIndicators?.scannerIndicatorsUpdatedAt) < 15 * 60 * 1000,
    );
    const replaceIndicatorsFromCandleSource = scannerCandleRows.length >= 5 && !scannerIndicatorsMatchCandleSource;
    if (!coinMonthlyVp || !coinQuarterlyVp || !coinVwap7d || !coinVwap30d || !coinVwap90d || !coinAvwaps || !coinWeeklyCvd
      || replaceIndicatorsFromCandleSource) {
      if (scannerCandleRows.length >= 5) {
        const cached = volumeProfileScannerCache.get(upperCoin);
        const signature = scannerCandleSignature;
        if (cached && now >= cached.time && (now - cached.time < 15 * 60 * 1000) && cached.signature === signature) {
          if (replaceIndicatorsFromCandleSource || !coinMonthlyVp) coinMonthlyVp = cached.monthly;
          if (replaceIndicatorsFromCandleSource || !coinQuarterlyVp) coinQuarterlyVp = cached.quarterly;
          if (replaceIndicatorsFromCandleSource || !coinVwap7d) coinVwap7d = cached.vwap7d;
          if (replaceIndicatorsFromCandleSource || !coinVwap30d) coinVwap30d = cached.vwap30d;
          if (replaceIndicatorsFromCandleSource || !coinVwap90d) coinVwap90d = cached.vwap90d;
          if (replaceIndicatorsFromCandleSource || !coinSigma30d) coinSigma30d = cached.sigma30d;
          if (replaceIndicatorsFromCandleSource || !coinSigma30dPct) coinSigma30dPct = cached.sigma30dPct;
          if (replaceIndicatorsFromCandleSource || !coinSigma7d) coinSigma7d = cached.sigma7d;
          if (replaceIndicatorsFromCandleSource || !coinSigma90d) coinSigma90d = cached.sigma90d;
          if (replaceIndicatorsFromCandleSource || !coinVwapBands) coinVwapBands = cached.vwapBands;
          if (replaceIndicatorsFromCandleSource || !coinAvwaps) coinAvwaps = cached.avwaps;
          if (replaceIndicatorsFromCandleSource || !coinWeeklyCvd) coinWeeklyCvd = cached.weeklyCvd;
        } else {
          const memo = candleSignatureCache.get(upperCoin)?.memo;
          const monthlyRows = candleWindow(scannerCandleRows, 180, now, candleMeta, memo ? (memo.window30d ||= {}) : null);
          const monthly = monthlyRows ? computeVolumeProfileFromCandles(monthlyRows, 180, 70, 0.70, memo ? (memo.monthly ||= {}) : null) : null;
          const quarterlyRows = candleWindow(scannerCandleRows, 540, now, candleMeta, memo ? (memo.window90d ||= {}) : null);
          const quarterly = quarterlyRows ? computeVolumeProfileFromCandles(quarterlyRows, 540, 70, 0.70, memo ? (memo.quarterly ||= {}) : null) : null;
          const vwap7dRows = candleWindow(scannerCandleRows, 42, now, candleMeta, memo ? (memo.window7d ||= {}) : null);
          const vwap7dInfo = vwap7dRows ? computeVwapAndSigmaFromCandles(vwap7dRows, 42) : null;
          const vwap7d = vwap7dInfo?.vwap ?? (vwap7dRows ? computeVwapFromCandles(vwap7dRows, 42, memo ? (memo.vwap7d ||= {}) : null) : null);
          const vwap30dInfo = monthlyRows ? computeVwapAndSigmaFromCandles(monthlyRows, 180) : null;
          const vwap30d = vwap30dInfo?.vwap ?? (monthlyRows ? computeVwapFromCandles(monthlyRows, 180, memo ? (memo.vwap30d ||= {}) : null) : null);
          const vwap90dInfo = quarterlyRows ? computeVwapAndSigmaFromCandles(quarterlyRows, 540) : null;
          const vwap90d = vwap90dInfo?.vwap ?? (quarterlyRows ? computeVwapFromCandles(quarterlyRows, 540, memo ? (memo.vwap90d ||= {}) : null) : null);
          const sigma30d = vwap30dInfo?.sigma ?? null;
          const sigma30dPct = vwap30dInfo?.sigmaPct ?? null;
          const sigma7d = vwap7dInfo?.sigma ?? null;
          const sigma90d = vwap90dInfo?.sigma ?? null;
          const vwapBands = vwap30dInfo ? {
            upperInner: vwap30dInfo.upperInner,
            lowerInner: vwap30dInfo.lowerInner,
            upperOuter: vwap30dInfo.upperOuter,
            lowerOuter: vwap30dInfo.lowerOuter,
          } : null;
          const avwaps = computeAnchoredVwaps(scannerCandleRows, now, memo ? (memo.avwaps ||= {}) : null);
          const weeklyCvd = computeWeeklyCvd(scannerCandleRows, now, currentPx, memo ? (memo.weekly ||= {}) : null);
          volumeProfileScannerCache.set(upperCoin, {
            monthly,
            quarterly,
            vwap7d,
            vwap30d,
            vwap90d,
            sigma30d,
            sigma30dPct,
            sigma7d,
            sigma90d,
            vwapBands,
            avwaps,
            weeklyCvd,
            time: now,
            count: scannerCandleRows.length,
            signature,
          });
          if (volumeProfileScannerCache.size > 131) {
            const oldestKey = volumeProfileScannerCache.keys().next().value;
            if (oldestKey) volumeProfileScannerCache.delete(oldestKey);
          }
          if (replaceIndicatorsFromCandleSource || !coinMonthlyVp) coinMonthlyVp = monthly;
          if (replaceIndicatorsFromCandleSource || !coinQuarterlyVp) coinQuarterlyVp = quarterly;
          if (replaceIndicatorsFromCandleSource || !coinVwap7d) coinVwap7d = vwap7d;
          if (replaceIndicatorsFromCandleSource || !coinVwap30d) coinVwap30d = vwap30d;
          if (replaceIndicatorsFromCandleSource || !coinVwap90d) coinVwap90d = vwap90d;
          if (replaceIndicatorsFromCandleSource || !coinSigma30d) coinSigma30d = sigma30d;
          if (replaceIndicatorsFromCandleSource || !coinSigma30dPct) coinSigma30dPct = sigma30dPct;
          if (replaceIndicatorsFromCandleSource || !coinSigma7d) coinSigma7d = sigma7d;
          if (replaceIndicatorsFromCandleSource || !coinSigma90d) coinSigma90d = sigma90d;
          if (replaceIndicatorsFromCandleSource || !coinVwapBands) coinVwapBands = vwapBands;
          if (replaceIndicatorsFromCandleSource || !coinAvwaps) coinAvwaps = avwaps;
          if (replaceIndicatorsFromCandleSource || !coinWeeklyCvd) coinWeeklyCvd = weeklyCvd;
        }
        if (coinIndicatorCache instanceof Map) {
          const existing = coinIndicatorCache.get(upperCoin) || {};
          coinIndicatorCache.set(upperCoin, {
            ...existing,
            vwap7d: coinVwap7d,
            vwap30d: coinVwap30d,
            vwap90d: coinVwap90d,
            sigma30d: coinSigma30d,
            sigma30dPct: coinSigma30dPct,
            sigma7d: coinSigma7d,
            sigma90d: coinSigma90d,
            vwapBands: coinVwapBands,
            monthlyVp: coinMonthlyVp,
            quarterlyVp: coinQuarterlyVp,
            avwaps: coinAvwaps,
            avwapYear: coinAvwaps?.avwapYear ?? null,
            avwapQuarter: coinAvwaps?.avwapQuarter ?? null,
            avwapMonth: coinAvwaps?.avwapMonth ?? null,
            avwapWeek: coinAvwaps?.avwapWeek ?? null,
            avwapHigh: coinAvwaps?.avwapHigh ?? null,
            avwapLow: coinAvwaps?.avwapLow ?? null,
            avwapYtdHigh: coinAvwaps?.avwapYtdHigh ?? null,
            avwapYtdLow: coinAvwaps?.avwapYtdLow ?? null,
            highBars: coinAvwaps?.highBars ?? null,
            lowBars: coinAvwaps?.lowBars ?? null,
            weeklyCvd: coinWeeklyCvd,
            scannerCandleSignature,
            scannerIndicatorsUpdatedAt: now,
          });
        }
      }
    }

    // No cached indicator may bypass source verification, including values
    // previously computed while a partial candle was still forming.
    if (!candleSourceFresh) {
      coinMonthlyVp = coinQuarterlyVp = coinVwap7d = coinVwap30d = coinVwap90d = null;
      coinSigma30d = coinSigma30dPct = coinSigma7d = coinSigma90d = null;
      coinVwapBands = null;
      coinAvwaps = null;
      coinWeeklyCvd = null;
    }

    // Resolve Copilot signal for this coin
    let coinCopilotSignal = null;
    if (effectiveCopilotSignalsByCoin instanceof Map) {
      coinCopilotSignal = effectiveCopilotSignalsByCoin.get(upperCoin) || effectiveCopilotSignalsByCoin.get(coin) || null;
    } else if (effectiveCopilotSignalsByCoin) {
      coinCopilotSignal = effectiveCopilotSignalsByCoin[upperCoin] || effectiveCopilotSignalsByCoin[coin] || null;
    }
    if (!coinCopilotSignal && effectiveActiveCopilotSignal && effectiveActiveCopilotSignal.coin && upperCoin === String(effectiveActiveCopilotSignal.coin).toUpperCase()) {
      coinCopilotSignal = effectiveActiveCopilotSignal;
    }
    coinCopilotSignal = freshCopilotSignal(coinCopilotSignal, now);
    if (coinCopilotSignal?.isToxicHalted || String(coinCopilotSignal?.reason || '').includes('Toxic flow')) {
      const age = now - eventTimeMs(coinCopilotSignal.timestamp ?? coinCopilotSignal.time, now);
      if (age >= Math.max(0, finiteNumber(coinCopilotSignal.toxicHaltRemainingSeconds, 15)) * 1000) coinCopilotSignal = null;
    }

    // The confirmed 1h backend series has finer volume-delta resolution than
    // the local 4h estimate. Use the latter only until a current reading arrives.
    const effectiveWeeklyCvd = repriceWeeklyCvd(coinCvd !== null ? coinCvdSource?.weeklyCvd : null, currentPx, now)
      || repriceWeeklyCvd(coinWeeklyCvd, currentPx, now);
    let finalIndicators = coinIndicators ? { ...coinIndicators } : null;
    if (!finalIndicators && (coinVwap30d || coinVwap7d || coinVwap90d || coinMonthlyVp || coinQuarterlyVp || coinWhaleMarker || coinAvwaps || effectiveWeeklyCvd)) {
      finalIndicators = {
        vwap7d: coinVwap7d,
        vwap30d: coinVwap30d,
        vwap90d: coinVwap90d,
        sigma30d: coinSigma30d,
        sigma30dPct: coinSigma30dPct,
        sigma7d: coinSigma7d,
        sigma90d: coinSigma90d,
        vwapBands: coinVwapBands,
        monthlyVp: coinMonthlyVp,
        quarterlyVp: coinQuarterlyVp,
        lastWhaleMarker: coinWhaleMarker,
        avwaps: coinAvwaps,
        avwapYear: coinAvwaps?.avwapYear ?? null,
        avwapQuarter: coinAvwaps?.avwapQuarter ?? null,
        avwapMonth: coinAvwaps?.avwapMonth ?? null,
        avwapWeek: coinAvwaps?.avwapWeek ?? null,
        avwapHigh: coinAvwaps?.avwapHigh ?? null,
        avwapLow: coinAvwaps?.avwapLow ?? null,
        avwapYtdHigh: coinAvwaps?.avwapYtdHigh ?? null,
        avwapYtdLow: coinAvwaps?.avwapYtdLow ?? null,
        highBars: coinAvwaps?.highBars ?? null,
        lowBars: coinAvwaps?.lowBars ?? null,
        weeklyCvd: effectiveWeeklyCvd,
      };
    } else if (finalIndicators) {
      finalIndicators.vwap7d = coinVwap7d;
      finalIndicators.vwap30d = coinVwap30d;
      finalIndicators.vwap90d = coinVwap90d;
      finalIndicators.sigma30d = coinSigma30d;
      finalIndicators.sigma30dPct = coinSigma30dPct;
      finalIndicators.sigma7d = coinSigma7d;
      finalIndicators.sigma90d = coinSigma90d;
      finalIndicators.vwapBands = coinVwapBands;
      finalIndicators.monthlyVp = coinMonthlyVp;
      finalIndicators.quarterlyVp = coinQuarterlyVp;
      finalIndicators.lastWhaleMarker = coinWhaleMarker;
      finalIndicators.avwaps = coinAvwaps;
      finalIndicators.avwapYear = coinAvwaps?.avwapYear ?? null;
      finalIndicators.avwapQuarter = coinAvwaps?.avwapQuarter ?? null;
      finalIndicators.avwapMonth = coinAvwaps?.avwapMonth ?? null;
      finalIndicators.avwapWeek = coinAvwaps?.avwapWeek ?? null;
      finalIndicators.avwapHigh = coinAvwaps?.avwapHigh ?? null;
      finalIndicators.avwapLow = coinAvwaps?.avwapLow ?? null;
      finalIndicators.avwapYtdHigh = coinAvwaps?.avwapYtdHigh ?? null;
      finalIndicators.avwapYtdLow = coinAvwaps?.avwapYtdLow ?? null;
      finalIndicators.highBars = coinAvwaps?.highBars ?? null;
      finalIndicators.lowBars = coinAvwaps?.lowBars ?? null;
      finalIndicators.weeklyCvd = effectiveWeeklyCvd;
    }
    if (finalIndicators && scannerCandleSignature) {
      finalIndicators.scannerCandleSignature = scannerCandleSignature;
      finalIndicators.scannerIndicatorsUpdatedAt = coinIndicators?.scannerCandleSignature === scannerCandleSignature
        ? coinIndicators?.scannerIndicatorsUpdatedAt ?? null
        : now;
    }
    if (finalIndicators) {
      // The timestamped scan owns CVD; an old chart value must not revive it.
      finalIndicators.cvdOscillatorValue = null;
      finalIndicators.sessionVwapDaily = null;
      finalIndicators.vwap365d = null;
      finalIndicators.cvdDelta = null;
      finalIndicators.volumeProfile = coinMonthlyVp;
    }

    const classifyInput = {
      coin,
      change24h,
      currentPx,
      markPx,
      dayNtlVlm,
      oi,
      funding,
      liquidations: liqs,
      mispricingDeviation: mispricingDev,
      activeIndicators: finalIndicators,
      vwapBands: coinVwapBands,
      cvdValue: coinCvd,
      weeklyCvd: effectiveWeeklyCvd,
      flowEntry: coinFlow,
      whaleFlowEntry: coinWhaleFlow,
      newsItems: coinNews,
      ath: coinAth,
      atl: coinAtl,
      monthlyVp: coinMonthlyVp,
      quarterlyVp: coinQuarterlyVp,
      liquidityClusters: coinClusters,
      activeCopilotSignal: coinCopilotSignal,
      activeJevSignal: coinCopilotSignal,
      candleContextReady: candleSourceFresh && (hasRecentClosed4hCandle(closedCandleRows, now) || verifiedNoRecentTrades(closedCandleRows, candleMeta, now)),
      compressionCandles: candleSourceFresh ? closedCandleRows.slice(-31) : [],
      now,
    };
    const opp = classifyOpportunity(classifyInput);

    // Setup Hysteresis & Schmitt-Trigger Protection for 1-Day to 1-Month Swings:
    // When an asset has established an active directional swing candidate (e.g. VP_RANGE_FADE, BREAKOUT_LONG, VWAP_SUPPORT),
    // prevent micro-price jiggles, momentary deadband straddles (±10 bps), or fleeting retail orderflow from flapping into and out of WATCH.
    const prevSetup = scannerSetupHistoryByCoin.get(upperCoin);
    const establishedCandidate = scannerEstablishedCandidateByCoin.get(upperCoin);

    const isOppCandidate = ['long', 'short'].includes(opp.setupDirection)
      && opp.archetype && opp.archetype !== ARCHETYPES.WATCH
      && opp.score >= 45
      && !opp.isToxicHalted;

    const isUrgentRegimeShift = [
      ARCHETYPES.VP_VAH_BREAK,
      ARCHETYPES.VP_VAL_BREAK,
      ARCHETYPES.BREAKOUT_LONG,
      ARCHETYPES.BREAKDOWN_SHORT,
      ARCHETYPES.CLIMAX_TOP,
      ARCHETYPES.CLIMAX_BOTTOM,
      ARCHETYPES.LIQ_FLUSH,
      ARCHETYPES.TOP_BREAKDOWN,
      ARCHETYPES.LIQ_SWEEP_REV,
      ARCHETYPES.SHORT_SQUEEZE,
      ARCHETYPES.LONG_SQUEEZE,
    ].includes(opp.archetype);

    let heldCandidate = null;

    if (opp.isToxicHalted) {
      scannerEstablishedCandidateByCoin.delete(upperCoin);
    } else if (establishedCandidate && now >= establishedCandidate.lastConfirmedAt && (now - establishedCandidate.lastConfirmedAt < 45_000)) {
      const priceDeltaPct = establishedCandidate.currentPx > 0
        ? Math.abs((currentPx - establishedCandidate.currentPx) / establishedCandidate.currentPx) * 100
        : 0;
      const isWithinZone = priceDeltaPct < 3.5;

      // Invalidation 1: Decisive stop-out / breach of reference level by > 0.50%
      const isLongBreached = establishedCandidate.setupDirection === 'long' && (
        (establishedCandidate.invalidationPrice > 0 && currentPx < establishedCandidate.invalidationPrice * 0.995)
        || (establishedCandidate.supportResistanceLevel > 0 && currentPx < establishedCandidate.supportResistanceLevel * 0.995)
      );
      const isShortBreached = establishedCandidate.setupDirection === 'short' && (
        (establishedCandidate.invalidationPrice > 0 && currentPx > establishedCandidate.invalidationPrice * 1.005)
        || (establishedCandidate.supportResistanceLevel > 0 && currentPx > establishedCandidate.supportResistanceLevel * 1.005)
      );
      const isDecisivelyBreached = isLongBreached || isShortBreached;

      // Invalidation 2: Qualified, non-contested opposing direction candidate or urgent regime shift
      const isOppContested = Boolean(
        opp.hasCopilotFriction
        || (Array.isArray(opp.setupEvidence?.conflicts) && opp.setupEvidence.conflicts.length > 0)
        || opp.signalStage === SIGNAL_STAGES.NEUTRAL_WATCH
        || opp.archetype === ARCHETYPES.WATCH
      );
      const isOpposingDirection = isOppCandidate
        && !isOppContested
        && ['long', 'short'].includes(opp.setupDirection)
        && opp.setupDirection !== establishedCandidate.setupDirection;
      const isTerminatingRegimeShift = isOpposingDirection || (isUrgentRegimeShift && (
        [ARCHETYPES.CLIMAX_TOP, ARCHETYPES.CLIMAX_BOTTOM, ARCHETYPES.LIQ_FLUSH, ARCHETYPES.TOP_BREAKDOWN].includes(opp.archetype)
      ));

      if (isDecisivelyBreached || isOpposingDirection || isTerminatingRegimeShift || !isWithinZone) {
        // Established candidate is genuinely invalidated or terminated
        scannerEstablishedCandidateByCoin.delete(upperCoin);
      } else if (opp.archetype === establishedCandidate.archetype && opp.setupDirection === establishedCandidate.setupDirection) {
        // Same established setup continues to qualify naturally; update state and refresh confirmation
        scannerEstablishedCandidateByCoin.set(upperCoin, {
          ...opp,
          currentPx,
          establishedAt: establishedCandidate.establishedAt,
          lastConfirmedAt: now,
        });
      } else if (isOppCandidate && opp.setupDirection === establishedCandidate.setupDirection) {
        // Opp is a different candidate archetype in the same direction
        const challengerIsDecisive = !isOppContested && (opp.score - establishedCandidate.score) >= 8;
        if (challengerIsDecisive) {
          // Adopt the decisively stronger challenger setup
          scannerEstablishedCandidateByCoin.set(upperCoin, {
            ...opp,
            currentPx,
            establishedAt: establishedCandidate.establishedAt,
            lastConfirmedAt: now,
          });
        } else {
          // Hold established archetype against weaker challenger; refresh confirmation
          heldCandidate = establishedCandidate;
          establishedCandidate.lastConfirmedAt = now;
        }
      } else {
        // Raw opp dropped into WATCH / neutral / straddle noise:
        // HOLD THE ESTABLISHED CANDIDATE through the noise!
        heldCandidate = establishedCandidate;
      }
    }

    if (heldCandidate) {
      opp.archetype = heldCandidate.archetype;
      opp.setupDirection = heldCandidate.setupDirection;
      if (!opp.hasCopilotFriction && !opp.isToxicHalted) {
        opp.triggerTag = heldCandidate.triggerTag;
        opp.tacticalGuidance = heldCandidate.tacticalGuidance;
      }
      if (heldCandidate.signalStage) opp.signalStage = heldCandidate.signalStage;
      if (heldCandidate.signalStageLabel) opp.signalStageLabel = heldCandidate.signalStageLabel;
      if (heldCandidate.signalStageReason) opp.signalStageReason = heldCandidate.signalStageReason;
      if (heldCandidate.invalidationPrice != null) opp.invalidationPrice = heldCandidate.invalidationPrice;
      if (heldCandidate.supportResistanceLevel != null) opp.supportResistanceLevel = heldCandidate.supportResistanceLevel;
      if (heldCandidate.targetPrice != null) opp.targetPrice = heldCandidate.targetPrice;
      if (heldCandidate.targetPrice2R != null) opp.targetPrice2R = heldCandidate.targetPrice2R;
      if (heldCandidate.targetPrice3R != null) opp.targetPrice3R = heldCandidate.targetPrice3R;
      if (heldCandidate.riskRewardRatio != null) opp.riskRewardRatio = heldCandidate.riskRewardRatio;
      if (heldCandidate.executionProfile) opp.executionProfile = { ...heldCandidate.executionProfile };
      if (heldCandidate.tacticalPlay) opp.tacticalPlay = heldCandidate.tacticalPlay;
      opp.setupEvidence = {
        ...opp.setupEvidence,
        ...heldCandidate.setupEvidence,
        presentation: 'candidate',
        confirmation: heldCandidate.setupEvidence?.confirmation || 'candidate',
      };
      if (opp.score < heldCandidate.score - 10 && !opp.hasCopilotFriction) {
        opp.score = Math.round(0.6 * heldCandidate.score + 0.4 * opp.score);
        opp.intensityScore = Math.max(0, Math.min(10, Math.round(opp.score / 10)));
        opp.intensity = opp.intensityScore;
        opp.letterGrade = computeLetterGrade(opp.score);
      }
    } else if (isOppCandidate && !opp.isToxicHalted) {
      // Fresh established candidate
      scannerEstablishedCandidateByCoin.set(upperCoin, {
        archetype: opp.archetype,
        setupDirection: opp.setupDirection,
        score: opp.score,
        currentPx,
        supportResistanceLevel: opp.supportResistanceLevel,
        invalidationPrice: opp.invalidationPrice,
        targetPrice: opp.targetPrice,
        targetPrice2R: opp.targetPrice2R,
        targetPrice3R: opp.targetPrice3R,
        riskRewardRatio: opp.riskRewardRatio,
        signalStage: opp.signalStage,
        signalStageLabel: opp.signalStageLabel,
        signalStageReason: opp.signalStageReason,
        triggerTag: opp.triggerTag,
        tacticalGuidance: opp.tacticalGuidance,
        setupEvidence: { ...opp.setupEvidence },
        executionProfile: opp.executionProfile ? { ...opp.executionProfile } : null,
        tacticalPlay: opp.tacticalPlay,
        establishedAt: now,
        lastConfirmedAt: now,
      });
    }

    // Adaptive Score Temporal Smoothing (EMA):
    // Fast reaction on sudden high-conviction catalysts (|diff| >= 12 or urgent regime shift); smooth damping in quiet chop.
    if (prevSetup && Number.isFinite(prevSetup.smoothedScore) && now > prevSetup.evaluatedAt && now - prevSetup.evaluatedAt < 60_000) {
      const scoreDiff = Math.abs(opp.score - prevSetup.smoothedScore);
      const alpha = (isUrgentRegimeShift || scoreDiff >= 12) ? 0.75 : 0.25;
      opp.score = Math.round(alpha * opp.score + (1 - alpha) * prevSetup.smoothedScore);
      opp.intensityScore = Math.max(0, Math.min(10, Math.round(opp.score / 10)));
      opp.intensity = opp.intensityScore;
      opp.letterGrade = computeLetterGrade(opp.score);
    }

    scannerSetupHistoryByCoin.set(upperCoin, {
      archetype: opp.archetype,
      setupDirection: opp.setupDirection,
      currentPx,
      score: opp.score,
      smoothedScore: opp.score,
      triggerTag: opp.triggerTag,
      tacticalGuidance: opp.tacticalGuidance,
      setupEvidence: opp.setupEvidence,
      signalStage: opp.signalStage,
      signalStageLabel: opp.signalStageLabel,
      signalStageReason: opp.signalStageReason,
      invalidationPrice: opp.invalidationPrice,
      supportResistanceLevel: opp.supportResistanceLevel,
      targetPrice: opp.targetPrice,
      targetPrice2R: opp.targetPrice2R,
      targetPrice3R: opp.targetPrice3R,
      riskRewardRatio: opp.riskRewardRatio,
      executionProfile: opp.executionProfile,
      tacticalPlay: opp.tacticalPlay,
      evaluatedAt: now,
    });

    opp.rankingQuality = computeScannerRankingQuality(opp);

    if (typeof onEvaluation === 'function') {
      try {
        onEvaluation({
          coin,
          capturedAtMs: now,
          input: classifyInput,
          output: opp,
          sourceContext: {
            scannerRevision: SCANNER_REVISION,
            candleInterval: '4h',
            candleEligibility,
            candleSourceMeta: { verifiedAt: candleVerifiedAt },
            indicatorQuality: { liveEstimate: false },
            candleSourceFresh,
          },
        });
      } catch {}
    }

    if (opp.score >= minScore) {
      results.push(opp);
    }
  }

  // Complete coherent candidates first, then complete watch rows, provisional
  // candidates/watch rows, and halted rows. Intensity breaks ties within groups.
  results.sort(compareScannerOpportunities);
  return results;
}
