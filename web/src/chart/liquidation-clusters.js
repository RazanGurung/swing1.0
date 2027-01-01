/**
 * On-Chart Market Liquidity & Liquidation Clusters Indicator
 *
 * Visualizes high-conviction market liquidity pools and forced liquidation clusters
 * directly on the price chart:
 *   - Long Liquidity / Sell Stops (support below market): Red / Coral marker
 *   - Short Liquidity / Buy Stops (resistance above market): Cyan / Teal marker
 *
 * Dual-Engine Architecture:
 *   1. Market Structure & Leverage Estimations (Deterministic & Cold-Start Safe):
 *      - Identifies unmitigated swing highs/lows and equal tops/bottoms (resting stop pools)
 *      - Computes estimated leverage liquidation bands (50x, 25x, 10x) from high-volume
 *        accumulation nodes
 *      - Tracks mitigation / sweeps: levels already traded through by price are filtered
 *   2. Real-Time Execution Confirmation:
 *      - Buffers and integrates incoming exchange liquidation prints (Bybit + Hyperliquid)
 *      - Merges confirmed executions with high conviction weighting and visual accents
 *
 * Rendering uses a lightweight-charts series primitive attached to the candle series
 * in bitmap coordinate space:
 *   - Zero autoscale distortion (autoscaleInfo returns null)
 *   - Screen boundary clamping and vertical label collision avoidance
 *   - Dynamic palette integration (liqShort / liqLong)
 */

import { normalizeTimestamp } from '../utils/candle-time.js';
import { colorWithAlpha, getPaletteColor } from '../services/color-palette.js';
import { selectClosedCandles } from '../state/market-candles.js';

export const DEFAULT_CLUSTER_OPTIONS = Object.freeze({
  clusterThresholdPct: 0.003, // 0.3% price grouping tolerance (adaptive fallback)
  maxClusters: 10,            // Up to 5 resistance (short liq) & 5 support (long liq)
  minNotional: 5000,          // Minimum USD notional floor
  swingRadius: 4,             // Pivot detection radius (bars on each side)
  lookbackBars: 120,          // Fallback bars window when time horizon has sparse bars
  lookbackHorizonSec: 21 * 86400, // 21 days fixed lookback horizon across all timeframes
  includeEstimated: true,     // Estimate leverage liquidations from volume structure
  includeConfirmed: true,     // Merge real-time confirmed exchange liquidations
  includeSwept: true,         // Retain swept zones with clearTime to extend cloud until crossed
  leverageTiers: Object.freeze([50, 25, 10]), // Standard crypto perp leverage tiers
  showHeatmap: true,          // Render cumulative liquidation heatmap to the right of current bar
});

export const LEVERAGE_DISTANCES = Object.freeze({
  50: 0.018, // ~1.8% distance for 50x
  25: 0.038, // ~3.8% distance for 25x
  10: 0.095, // ~9.5% distance for 10x
});

export const LEVERAGE_SHARE = Object.freeze({
  50: 0.15, // 15% high leverage near price
  25: 0.30, // 30% intermediate leverage
  10: 0.55, // 55% macro structural leverage
});

export const TURNOVER_TO_OI_RATIO = 0.05; // 5% of candle turnover represents resting open interest
export const POSITION_HALF_LIFE_SEC = 72 * 3600; // 72 hours half-life position decay

export function positionTimeDecay(candleTime, referenceTime) {
  const cTime = Number(candleTime || 0);
  const rTime = Number(referenceTime || 0);
  if (!(cTime > 0) || !(rTime > 0) || rTime <= cTime) return 1.0;
  const ageSec = rTime - cTime;
  return Math.max(0.05, Math.min(1.0, Math.exp((-0.69315 * ageSec) / POSITION_HALF_LIFE_SEC)));
}

/**
 * Resamples any candle series with resolution <= 2h into canonical 2-hour OHLCV buckets.
 * Guarantees that 1m, 3m, 5m, 15m, 30m, 1h, and 2h all feed the exact same candle bars into
 * the cluster calculation engine.
 */
export function resampleCandlesTo2h(candles = []) {
  const rows = Array.isArray(candles) ? candles : [];
  if (rows.length === 0) return [];
  const barSec = inferBarSecondsFromCandles(rows);
  if (barSec >= 7200) return rows;

  const buckets = new Map();
  for (const b of rows) {
    if (!b) continue;
    const tSec = normalizeTimestamp(b.t);
    if (!(tSec > 0)) continue;
    const o = Number(b.o);
    const h = Number(b.h);
    const l = Number(b.l);
    const c = Number(b.c);
    const v = Number(b.v) || 0;
    if (!Number.isFinite(o) || !Number.isFinite(h) || !Number.isFinite(l) || !Number.isFinite(c)) continue;

    const bucketOpen = Math.floor(tSec / 7200) * 7200;
    let bObj = buckets.get(bucketOpen);
    if (!bObj) {
      bObj = {
        t: bucketOpen * 1000,
        T: (bucketOpen + 7200) * 1000 - 1,
        i: '2h',
        o,
        h,
        l,
        c,
        v,
        firstT: tSec,
        lastT: tSec,
      };
      buckets.set(bucketOpen, bObj);
    } else {
      if (tSec < bObj.firstT) {
        bObj.o = o;
        bObj.firstT = tSec;
      }
      if (tSec >= bObj.lastT) {
        bObj.c = c;
        bObj.lastT = tSec;
      }
      bObj.h = Math.max(bObj.h, h);
      bObj.l = Math.min(bObj.l, l);
      bObj.v += v;
    }
  }
  return Array.from(buckets.values()).sort((a, b) => a.t - b.t);
}

export function selectBalancedLadder(clusterList = [], maxCount = 5, curPx = 0, isShort = true) {
  const list = Array.isArray(clusterList) ? clusterList : [];
  if (list.length <= maxCount) {
    return [...list].sort((a, b) => {
      if (a.cleared !== b.cleared) return a.cleared ? 1 : -1;
      return b.notional - a.notional;
    });
  }

  const active = list.filter((c) => !c.cleared);
  const cleared = list.filter((c) => c.cleared);

  // Sort active clusters by distance from current price
  active.sort((a, b) => (isShort ? (a.price - b.price) : (b.price - a.price)));

  const selected = [];
  const selectedIds = new Set();

  // 1. Prioritize top confirmed execution or structural swing pool
  const poolOrConf = active.find((c) => c.confirmed || c.isPool);
  if (poolOrConf) {
    selected.push(poolOrConf);
    selectedIds.add(poolOrConf.id);
  }

  // 2. Select nearest 50x (immediate trigger / cascade risk)
  const nearest50 = active.find((c) => c.leverageTier === 50 && !selectedIds.has(c.id));
  if (nearest50) {
    selected.push(nearest50);
    selectedIds.add(nearest50.id);
  }

  // 3. Select nearest 25x (mid leverage)
  const nearest25 = active.find((c) => c.leverageTier === 25 && !selectedIds.has(c.id));
  if (nearest25) {
    selected.push(nearest25);
    selectedIds.add(nearest25.id);
  }

  // 4. Fill remaining active slots by highest notional
  const remainingActive = active
    .filter((c) => !selectedIds.has(c.id))
    .sort((a, b) => b.notional - a.notional);

  for (const c of remainingActive) {
    if (selected.length >= maxCount) break;
    selected.push(c);
    selectedIds.add(c.id);
  }

  // 5. If slots remain and includeSwept is true, pick most recent cleared clusters
  if (selected.length < maxCount) {
    cleared.sort((a, b) => (b.clearTime || 0) - (a.clearTime || 0));
    for (const c of cleared) {
      if (selected.length >= maxCount) break;
      selected.push(c);
      selectedIds.add(c.id);
    }
  }

  return selected.sort((a, b) => {
    if (a.cleared !== b.cleared) return a.cleared ? 1 : -1;
    return b.notional - a.notional;
  });
}

export function getLiquidationColors() {
  return {
    short: getPaletteColor('liqShort') || '#22cce6',
    long: getPaletteColor('liqLong') || '#ff5050',
    confirmed: getPaletteColor('accent'),
  };
}

export { normalizeTimestamp };

export function formatNotionalCompact(val) {
  const n = Number(val || 0);
  if (!Number.isFinite(n) || n <= 0) return '$0';
  if (n >= 1_000_000_000) {
    const b = n / 1_000_000_000;
    return `$${b >= 100 ? Math.round(b) : b.toFixed(1)}B`;
  }
  if (n >= 1_000_000) {
    const m = n / 1_000_000;
    return `$${m >= 100 ? Math.round(m) : m.toFixed(1)}M`;
  }
  if (n >= 1_000) return `$${Math.round(n / 1_000)}k`;
  return `$${Math.round(n)}`;
}

/**
 * Map a unix timestamp onto the lightweight-charts time scale,
 * accurately handling bars inside the series, before the first bar, and past the last bar.
 */
export function logicalIndexForUnix(timeScale, time, lastBarTime, barSeconds, firstBarTime = 0) {
  const t = Number(time);
  if (!timeScale || !(t > 0) || typeof timeScale.timeToIndex !== 'function') return null;
  const last = Number(lastBarTime);
  const iv = Number(barSeconds) || 7200;
  if (last > 0 && t > last && iv > 0) {
    const lastIdx = timeScale.timeToIndex(last, true);
    if (lastIdx == null || !Number.isFinite(Number(lastIdx))) return null;
    return Number(lastIdx) + (t - last) / iv;
  }
  const first = Number(firstBarTime);
  if (first > 0 && t < first && iv > 0) {
    const firstIdx = timeScale.timeToIndex(first, true);
    if (firstIdx == null || !Number.isFinite(Number(firstIdx))) return null;
    return Number(firstIdx) - (first - t) / iv;
  }
  const idx = timeScale.timeToIndex(t, true);
  return idx == null || !Number.isFinite(Number(idx)) ? null : Number(idx);
}

export function inferBarSecondsFromCandles(candles, timeframe) {
  const rows = Array.isArray(candles) ? candles : [];
  if (rows.length >= 2) {
    const last = normalizeTimestamp(rows[rows.length - 1]?.t);
    const prev = normalizeTimestamp(rows[rows.length - 2]?.t);
    if (last > prev) return last - prev;
  }
  const tfSecondsMap = {
    '1m': 60,
    '3m': 180,
    '5m': 300,
    '15m': 900,
    '30m': 1800,
    '1h': 3600,
    '2h': 7200,
    '4h': 14400,
    '8h': 28800,
    '12h': 43200,
    '1d': 86400,
    '1D': 86400,
    '1w': 604800,
    '1W': 604800,
    '1M': 2592000,
  };
  return tfSecondsMap[timeframe] || 7200;
}

export function clustersSignature(coin, timeframeOrCandles, candlesOrLiqs, liquidations) {
  let cList = [];
  let lList = [];

  if (typeof timeframeOrCandles === 'string') {
    cList = Array.isArray(candlesOrLiqs) ? candlesOrLiqs : [];
    lList = Array.isArray(liquidations) ? liquidations : [];
  } else {
    cList = Array.isArray(timeframeOrCandles) ? timeframeOrCandles : [];
    lList = Array.isArray(candlesOrLiqs) ? candlesOrLiqs : [];
  }

  const cLen = cList.length;
  const lastC = cLen > 0 ? cList[cLen - 1] : null;
  const lLen = lList.length;
  const lastL = lLen > 0 ? lList[lLen - 1] : null;
  return `${coin}:${cLen}:${lastC?.t || 0}:${lastC?.h || 0}:${lastC?.l || 0}:${lastC?.c || 0}:${lLen}:${lastL?.time || 0}`;
}

/**
 * Pure clustering function for market liquidity & liquidation clusters.
 *
 * @param {Array} liquidations - List of exchange liquidation events
 * @param {string} coin - Filter for active coin
 * @param {Object} options - Configuration options (candles, timeframe, currentPrice, etc.)
 * @returns {Array} List of cluster objects:
 *   [{ id, price, side: 'long'|'short', notional, count, confirmed, isPool, leverageTier, latestTime }]
 */
export function computeLiquidationClusters(liquidations = [], coin = '', options = {}) {
  const opts = { ...DEFAULT_CLUSTER_OPTIONS, ...(options || {}) };
  const targetCoin = String(coin || '').toUpperCase();

  const candidates = [];

  // --- 1. Confirmed Live Liquidation Events (Bybit / Hyperliquid Feed) ---
  if (opts.includeConfirmed !== false && Array.isArray(liquidations) && liquidations.length > 0) {
    for (const liq of liquidations) {
      if (!liq) continue;
      const c = String(liq.coin || '').toUpperCase();
      if (targetCoin && c !== targetCoin) continue;

      if (liq.priceComparable === false) continue;
      const px = Number(liq.px);
      if (!Number.isFinite(px) || px <= 0) continue;

      const sz = Number(liq.sz) || 0;
      const rawVal = Number(liq.value);
      const notional = (Number.isFinite(rawVal) && rawVal > 0) ? rawVal : (px * sz);

      const sideRaw = String(liq.side || '').toUpperCase();
      // In perpetuals:
      // 'B' / 'BUY' = forced buy-to-close = short liquidation
      // 'A' / 'SELL' / 'S' = forced sell-to-close = long liquidation
      const isShort = sideRaw === 'B' || sideRaw === 'BUY';

      candidates.push({
        price: px,
        notional: Math.max(opts.minNotional, notional),
        side: isShort ? 'short' : 'long',
        count: 1,
        confirmed: true,
        isPool: false,
        leverageTier: null,
        time: normalizeTimestamp(liq.time),
        clearTime: null,
        cleared: false,
        source: 'execution',
      });
    }
  }

  // --- 2. Market Structure & Estimated Leverage Liquidation Pools ---
  const rawCandles = Array.isArray(opts.candles) ? opts.candles : [];
  let workingCandles = rawCandles;
  let workingTf = opts.timeframe || '';
  if (Array.isArray(opts.canonicalCandles) && opts.canonicalCandles.length > 0) {
    workingCandles = opts.canonicalCandles;
    workingTf = '2h';
  } else if (opts.resample !== false && rawCandles.length >= 40) {
    const barSec = inferBarSecondsFromCandles(rawCandles, opts.timeframe || '');
    if (barSec > 0 && barSec < 7200) {
      workingCandles = resampleCandlesTo2h(rawCandles);
      workingTf = '2h';
    }
  }

  let closedCandles = [];
  if (workingCandles.length > 0) {
    closedCandles = selectClosedCandles(workingCandles, workingTf || opts.timeframe || '', opts.nowMs);
    if (closedCandles.length === 0) {
      closedCandles = workingCandles.length > 1 ? workingCandles.slice(0, -1) : workingCandles;
    }
  }

  let curPx = Number(opts.currentPrice || 0);
  if (!(curPx > 0) && rawCandles.length > 0) {
    curPx = Number(rawCandles[rawCandles.length - 1]?.c || 0);
  }
  if (!(curPx > 0) && closedCandles.length > 0) {
    curPx = Number(closedCandles[closedCandles.length - 1]?.c || 0);
  }

  let curTime = normalizeTimestamp(opts.referenceTime);
  if (!(curTime > 0) && workingCandles.length > 0) {
    curTime = normalizeTimestamp(workingCandles[workingCandles.length - 1]?.t);
  } else if (!(curTime > 0) && rawCandles.length > 0) {
    curTime = normalizeTimestamp(rawCandles[rawCandles.length - 1]?.t);
  } else if (!(curTime > 0) && closedCandles.length > 0) {
    curTime = normalizeTimestamp(closedCandles[closedCandles.length - 1]?.t);
  }

  let thresholdPct = opts.clusterThresholdPct;

  if (closedCandles.length >= 5) {
    const horizonSec = Number(opts.lookbackHorizonSec) || (21 * 86400); // 21 days fixed horizon
    let windowBars = closedCandles;
    if (curTime > 0 && horizonSec > 0 && closedCandles.length > 20) {
      const cutoff = curTime - horizonSec;
      const horizonBars = closedCandles.filter((b) => normalizeTimestamp(b.t) >= cutoff);
      if (horizonBars.length >= 10) {
        windowBars = horizonBars;
      } else {
        const lookback = Math.min(closedCandles.length, Math.max(20, Number(opts.lookbackBars) || 120));
        windowBars = closedCandles.slice(-lookback);
      }
    } else {
      const lookback = Math.min(closedCandles.length, Math.max(20, Number(opts.lookbackBars) || 120));
      windowBars = closedCandles.slice(-lookback);
    }
    const sweepCheckBars = rawCandles.length > 0 ? rawCandles : closedCandles;

    const barSec = inferBarSecondsFromCandles(windowBars, workingTf || opts.timeframe || '');
    const durationRatio = barSec > 7200 ? (barSec / 7200) : 1.0;

    // Volatility (ATR) and Volume statistics
    let atrSum = 0;
    const atrPeriod = Math.min(20, windowBars.length - 1);
    for (let i = windowBars.length - atrPeriod; i < windowBars.length; i++) {
      const b = windowBars[i];
      const prevC = Number(windowBars[i - 1]?.c || b.o);
      const tr = Math.max(
        Number(b.h) - Number(b.l),
        Math.abs(Number(b.h) - prevC),
        Math.abs(Number(b.l) - prevC),
      );
      atrSum += tr;
    }
    const atr = atrPeriod > 0 ? (atrSum / atrPeriod) : (curPx * 0.01);
    const volPct = curPx > 0 ? (atr / curPx) : 0.01;
    const adaptiveThreshold = Math.max(0.0015, Math.min(0.008, volPct * 0.35));

    if (!Number.isFinite(options.clusterThresholdPct)) {
      thresholdPct = adaptiveThreshold;
    }

    let totalVolNotional = 0;
    for (const b of windowBars) {
      const v = Number(b.v) || 0;
      const c = Number(b.c) || curPx;
      totalVolNotional += v * c;
    }
    const avgBarNotional = windowBars.length > 0 ? (totalVolNotional / windowBars.length) : 50000;

    // A. Structural Swing Highs & Lows (Resting Stop Liquidity Pools)
    const r = Math.max(2, Math.min(8, Number(opts.swingRadius) || 4));
    for (let i = r; i < windowBars.length - r; i++) {
      const bar = windowBars[i];
      const barH = Number(bar.h);
      const barL = Number(bar.l);
      const barV = Number(bar.v) || 0;
      const barTime = normalizeTimestamp(bar.t);
      const barNotional = (barV * (Number(bar.c) || curPx)) || avgBarNotional;

      // 1. Swing High: Buy-Side Liquidity (BSL) / Short Stops
      let isSwingHigh = true;
      for (let j = i - r; j <= i + r; j++) {
        if (j !== i && Number(windowBars[j].h) >= barH) {
          isSwingHigh = false;
          break;
        }
      }

      if (isSwingHigh && barH > curPx * 0.999) {
        // Mitigation check: did subsequent price trade through barH?
        const barEndTime = barTime + barSec;
        let clearTime = null;
        for (let k = 0; k < sweepCheckBars.length; k++) {
          const sk = sweepCheckBars[k];
          if (!sk) continue;
          const skT = normalizeTimestamp(sk.t);
          if (skT < barEndTime) continue;
          if (Number(sk.h) >= barH) {
            clearTime = skT;
            break;
          }
        }
        if (!clearTime && curPx >= barH) {
          clearTime = curTime || barTime;
        }
        if (!clearTime || opts.includeSwept === true) {
          const poolBase = (avgBarNotional / durationRatio) * TURNOVER_TO_OI_RATIO * 1.5;
          const poolNotional = Math.max(opts.minNotional, poolBase * Math.min(3, Math.max(0.8, (barNotional / durationRatio) / ((avgBarNotional / durationRatio) || 1))));
          candidates.push({
            price: barH,
            notional: poolNotional,
            side: 'short',
            count: 1,
            confirmed: false,
            isPool: true,
            leverageTier: null,
            time: barTime,
            clearTime,
            cleared: Boolean(clearTime),
            source: 'swing_high',
          });
        }
      }

      // 2. Swing Low: Sell-Side Liquidity (SSL) / Long Stops
      let isSwingLow = true;
      for (let j = i - r; j <= i + r; j++) {
        if (j !== i && Number(windowBars[j].l) <= barL) {
          isSwingLow = false;
          break;
        }
      }

      if (isSwingLow && barL < curPx * 1.001) {
        // Mitigation check: did subsequent price trade down through barL?
        const barEndTime = barTime + barSec;
        let clearTime = null;
        for (let k = 0; k < sweepCheckBars.length; k++) {
          const sk = sweepCheckBars[k];
          if (!sk) continue;
          const skT = normalizeTimestamp(sk.t);
          if (skT < barEndTime) continue;
          if (Number(sk.l) <= barL) {
            clearTime = skT;
            break;
          }
        }
        if (!clearTime && curPx <= barL) {
          clearTime = curTime || barTime;
        }
        if (!clearTime || opts.includeSwept === true) {
          const poolBase = (avgBarNotional / durationRatio) * TURNOVER_TO_OI_RATIO * 1.5;
          const poolNotional = Math.max(opts.minNotional, poolBase * Math.min(3, Math.max(0.8, (barNotional / durationRatio) / ((avgBarNotional / durationRatio) || 1))));
          candidates.push({
            price: barL,
            notional: poolNotional,
            side: 'long',
            count: 1,
            confirmed: false,
            isPool: true,
            leverageTier: null,
            time: barTime,
            clearTime,
            cleared: Boolean(clearTime),
            source: 'swing_low',
          });
        }
      }
    }

    // B. Estimated Leverage Liquidation Bands (50x, 25x, 10x)
    if (opts.includeEstimated !== false) {
      const tiers = Array.isArray(opts.leverageTiers) ? opts.leverageTiers : DEFAULT_CLUSTER_OPTIONS.leverageTiers;
      const volThreshold = (avgBarNotional / durationRatio) * 1.1;

      for (let i = 0; i < windowBars.length; i++) {
        const bar = windowBars[i];
        const barTime = normalizeTimestamp(bar.t);
        const barEndTime = barTime + barSec;
        const barNotional = ((Number(bar.v) || 0) * (Number(bar.c) || curPx)) / durationRatio;
        if (barNotional < volThreshold) continue;

        const entryPx = Number(bar.c) || curPx;
        if (!(entryPx > 0)) continue;

        const decay = positionTimeDecay(barTime, curTime);
        const baseOI = barNotional * TURNOVER_TO_OI_RATIO * decay;

        for (const tier of tiers) {
          const distPct = LEVERAGE_DISTANCES[tier] || (0.9 / tier);
          const share = LEVERAGE_SHARE[tier] ?? (0.9 / tier);
          const tierNotional = Math.max(opts.minNotional, baseOI * share);

          // Long positions opened at volume node: liquidation sits BELOW entry
          const longLiqPx = entryPx * (1 - distPct);
          if (longLiqPx < curPx) {
            let clearTime = null;
            for (let k = 0; k < sweepCheckBars.length; k++) {
              const sk = sweepCheckBars[k];
              if (!sk) continue;
              const skT = normalizeTimestamp(sk.t);
              if (skT < barEndTime) continue;
              if (Number(sk.l) <= longLiqPx) {
                clearTime = skT;
                break;
              }
            }
            if (!clearTime && curPx <= longLiqPx) {
              clearTime = curTime || barTime;
            }
            if (!clearTime || opts.includeSwept === true) {
              candidates.push({
                price: longLiqPx,
                notional: tierNotional,
                side: 'long',
                count: 1,
                confirmed: false,
                isPool: false,
                leverageTier: tier,
                time: barTime,
                clearTime,
                cleared: Boolean(clearTime),
                source: 'leverage_tier',
              });
            }
          }

          // Short positions opened at volume node: liquidation sits ABOVE entry
          const shortLiqPx = entryPx * (1 + distPct);
          if (shortLiqPx > curPx) {
            let clearTime = null;
            for (let k = 0; k < sweepCheckBars.length; k++) {
              const sk = sweepCheckBars[k];
              if (!sk) continue;
              const skT = normalizeTimestamp(sk.t);
              if (skT < barEndTime) continue;
              if (Number(sk.h) >= shortLiqPx) {
                clearTime = skT;
                break;
              }
            }
            if (!clearTime && curPx >= shortLiqPx) {
              clearTime = curTime || barTime;
            }
            if (!clearTime || opts.includeSwept === true) {
              candidates.push({
                price: shortLiqPx,
                notional: tierNotional,
                side: 'short',
                count: 1,
                confirmed: false,
                isPool: false,
                leverageTier: tier,
                time: barTime,
                clearTime,
                cleared: Boolean(clearTime),
                source: 'leverage_tier',
              });
            }
          }
        }
      }
    }
  }

  if (candidates.length === 0) return [];

  // --- 3. Spatial Aggregation & Density Clustering ---
  // Prioritize uncrossed (active) liquidity first, then confirmed executions, then latest events
  candidates.sort((a, b) => {
    if (a.cleared !== b.cleared) return a.cleared ? 1 : -1;
    if (a.confirmed !== b.confirmed) return a.confirmed ? -1 : 1;
    return b.time - a.time;
  });

  const clusters = [];
  const groupingTolerance = Number(thresholdPct) || DEFAULT_CLUSTER_OPTIONS.clusterThresholdPct;

  for (const candidate of candidates) {
    let matchedCluster = null;
    for (const cluster of clusters) {
      if (cluster.side === candidate.side && Boolean(cluster.cleared) === Boolean(candidate.cleared)) {
        const diffPct = Math.abs(cluster.price - candidate.price) / cluster.price;
        if (diffPct <= groupingTolerance) {
          matchedCluster = cluster;
          break;
        }
      }
    }

    if (matchedCluster) {
      const isEstimated = !candidate.confirmed && !candidate.isPool;
      const marginalRate = isEstimated
        ? (matchedCluster.notional > 50_000_000 ? 0.35 : 0.70)
        : 1.0;
      const incNotional = candidate.notional * marginalRate;
      const totalNotional = matchedCluster.notional + incNotional;
      matchedCluster.price = totalNotional > 0
        ? (matchedCluster.price * matchedCluster.notional + candidate.price * incNotional) / totalNotional
        : (matchedCluster.price + candidate.price) / 2;
      matchedCluster.minPrice = Math.min(matchedCluster.minPrice, candidate.price);
      matchedCluster.maxPrice = Math.max(matchedCluster.maxPrice, candidate.price);
      matchedCluster.notional = totalNotional;
      matchedCluster.count += candidate.count;
      matchedCluster.startTime = Math.min(
        matchedCluster.startTime || candidate.time || 0,
        candidate.time || matchedCluster.startTime || 0,
      );
      matchedCluster.latestTime = Math.max(matchedCluster.latestTime || 0, candidate.time || 0);

      if (matchedCluster.cleared && candidate.clearTime) {
        matchedCluster.clearTime = Math.max(matchedCluster.clearTime || 0, candidate.clearTime || 0);
      }

      if (candidate.confirmed) matchedCluster.confirmed = true;
      if (candidate.isPool) matchedCluster.isPool = true;
      if (candidate.leverageTier) {
        matchedCluster.leverageTier = Math.max(matchedCluster.leverageTier || 0, candidate.leverageTier);
      }
    } else {
      clusters.push({
        id: `liq-${candidate.side}-${candidate.cleared ? 'cleared-' : ''}${candidate.price.toFixed(2)}-${clusters.length}`,
        price: candidate.price,
        minPrice: candidate.price,
        maxPrice: candidate.price,
        startTime: candidate.time || 0,
        clearTime: candidate.clearTime || null,
        cleared: Boolean(candidate.cleared),
        side: candidate.side,
        notional: candidate.notional,
        count: candidate.count,
        confirmed: Boolean(candidate.confirmed),
        isPool: Boolean(candidate.isPool),
        leverageTier: candidate.leverageTier || null,
        latestTime: candidate.time || 0,
      });
    }
  }

  // Calculate 2D price area boundaries for each cluster cloud
  for (const cluster of clusters) {
    const halfBand = cluster.price * (groupingTolerance * 0.75);
    cluster.priceLow = Math.min(cluster.minPrice, cluster.price - halfBand);
    cluster.priceHigh = Math.max(cluster.maxPrice, cluster.price + halfBand);
  }

  // --- 4. Balanced Top-N Partitioning (Resistance above & Support below) ---
  const maxLimit = Math.max(2, Number(opts.maxClusters) || DEFAULT_CLUSTER_OPTIONS.maxClusters);

  if (curPx > 0 && closedCandles.length > 0) {
    const half = Math.floor(maxLimit / 2);
    const shortMax = Math.ceil(maxLimit / 2);

    const shortsPool = clusters.filter((c) => c.side === 'short' && (!c.cleared ? c.price >= curPx * 0.9995 : true));
    const longsPool = clusters.filter((c) => c.side === 'long' && (!c.cleared ? c.price <= curPx * 1.0005 : true));

    const shorts = selectBalancedLadder(shortsPool, shortMax, curPx, true);
    const longs = selectBalancedLadder(longsPool, half, curPx, false);

    return [...shorts, ...longs].sort((a, b) => {
      if (a.cleared !== b.cleared) return a.cleared ? 1 : -1;
      return b.notional - a.notional;
    });
  }

  // Fallback for raw liquidations without candle context
  return clusters.sort((a, b) => {
    if (a.cleared !== b.cleared) return a.cleared ? 1 : -1;
    return b.notional - a.notional;
  }).slice(0, maxLimit);
}

/**
 * Creates the lightweight-charts series primitive overlay for On-Chart Liquidation Clusters.
 */
export function createLiquidationClustersOverlay({ getChart, getCandleSeries, options = {} } = {}) {
  let attachedChart = null;
  let attachedSeries = null;
  let requestUpdate = null;
  let lastSignature = '';

  const state = {
    visible: false,
    showHeatmap: options.showHeatmap !== false,
    clusters: [],
    coin: '',
    timeframe: '',
    candles: [],
    liquidations: [],
    colors: getLiquidationColors(),
    lastBarTime: 0,
    firstBarTime: 0,
    barSeconds: 7200,
    ...options,
  };

  function updateCandleGeometry(candles, timeframe) {
    const rows = Array.isArray(candles) ? candles : [];
    if (rows.length > 0) {
      state.lastBarTime = normalizeTimestamp(rows[rows.length - 1]?.t);
      state.firstBarTime = normalizeTimestamp(rows[0]?.t);
      state.barSeconds = inferBarSecondsFromCandles(rows, timeframe || state.timeframe);
    }
  }

  function timeToLogical(ts, time) {
    return logicalIndexForUnix(
      ts,
      time,
      state.lastBarTime,
      state.barSeconds,
      state.firstBarTime,
    );
  }

  function draw(target) {
    if (!state.visible || state.clusters.length === 0) return;

    // Dynamically resolve active candle series & chart
    const series = (typeof getCandleSeries === 'function' ? getCandleSeries() : null) || attachedSeries;
    const chart = (typeof getChart === 'function' ? getChart() : null) || attachedChart;
    if (!series || !chart) return;

    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hpr, verticalPixelRatio: vpr }) => {
      const hasCanvasBounds = Boolean(ctx?.canvas?.width && ctx?.canvas?.height);
      const canvasW = hasCanvasBounds ? Number(ctx.canvas.width) : 1000 * (hpr || 1);
      const canvasH = hasCanvasBounds ? Number(ctx.canvas.height) : 600 * (vpr || 1);
      if (canvasW <= 0 || canvasH <= 0) return;

      const canvasHCss = canvasH / (vpr || 1);
      const ts = chart.timeScale?.();

      // Map clusters to coordinates and filter off-screen items
      const drawable = [];
      for (const cluster of state.clusters) {
        const yCss = series.priceToCoordinate(cluster.price);
        if (yCss == null || !Number.isFinite(yCss)) continue;
        if (hasCanvasBounds && (yCss < -60 || yCss > canvasHCss + 60)) continue;

        // 2D Price area coordinates (higher price has smaller y coordinate on chart)
        const yTopCss = series.priceToCoordinate(cluster.priceHigh || (cluster.price * 1.002));
        const yBotCss = series.priceToCoordinate(cluster.priceLow || (cluster.price * 0.998));

        let yUpper = yCss - 8;
        let yLower = yCss + 8;
        if (yTopCss != null && yBotCss != null && Number.isFinite(yTopCss) && Number.isFinite(yBotCss)) {
          yUpper = Math.min(yTopCss, yBotCss);
          yLower = Math.max(yTopCss, yBotCss);
        }

        // Time area coordinates: resolve inception time to pixel coordinate
        let xStartPx = 0;
        if (ts && cluster.startTime > 0) {
          const iStart = timeToLogical(ts, cluster.startTime);
          if (iStart != null && Number.isFinite(Number(iStart))) {
            const xOrigin = ts.logicalToCoordinate(iStart);
            if (xOrigin != null && Number.isFinite(xOrigin)) {
              xStartPx = xOrigin * hpr;
            }
          }
        }

        // Clear time coordinate (where subsequent price crossed and swept the liquidity)
        let xClearPx = canvasW;
        if (ts && cluster.clearTime > 0) {
          const iClear = timeToLogical(ts, cluster.clearTime);
          if (iClear != null && Number.isFinite(Number(iClear))) {
            const xClearCoord = ts.logicalToCoordinate(iClear);
            if (xClearCoord != null && Number.isFinite(xClearCoord)) {
              xClearPx = xClearCoord * hpr;
            }
          }
        }

        // Off-screen culling
        if (cluster.clearTime > 0 && xClearPx < -20 * hpr) continue;
        if (xStartPx > canvasW + 20 * hpr) continue;

        drawable.push({
          ...cluster,
          yCss,
          yPx: yCss * vpr,
          yUpperPx: yUpper * vpr,
          yLowerPx: yLower * vpr,
          xStartPx,
          xClearPx,
        });
      }

      if (drawable.length === 0) return;

      // Vertical label anti-collision pass: ensure badges have at least 24 CSS px separation
      drawable.sort((a, b) => a.yCss - b.yCss);
      const minSpacing = 24 * vpr;
      for (let i = 1; i < drawable.length; i++) {
        const prev = drawable[i - 1];
        const curr = drawable[i];
        if (curr.yPx - prev.yPx < minSpacing) {
          curr.yPx = prev.yPx + minSpacing;
        }
      }

      // Ensure badges do not draw off the top or bottom of canvas
      for (const item of drawable) {
        if (item.yPx < 14 * vpr) item.yPx = 14 * vpr;
        if (item.yPx > canvasH - 14 * vpr) item.yPx = canvasH - 14 * vpr;
      }

      const fontTop = `bold ${Math.max(8, Math.round(8 * vpr))}px 'JetBrains Mono', -apple-system, monospace`;
      const fontBot = `bold ${Math.max(8.5, Math.round(8.5 * vpr))}px 'JetBrains Mono', -apple-system, monospace`;
      const padX = 5 * hpr;
      const badgeH = 24 * vpr;

      let lastBarPx = null;
      if (ts && state.lastBarTime > 0) {
        const lastBarLogical = timeToLogical(ts, state.lastBarTime);
        if (lastBarLogical != null && Number.isFinite(Number(lastBarLogical))) {
          const coord = ts.logicalToCoordinate(lastBarLogical);
          if (coord != null && Number.isFinite(coord)) {
            lastBarPx = coord * hpr;
          }
        }
      }

      const showHeatmap = state.showHeatmap !== false;
      const nominalHeatmapW = Math.max(90 * hpr, Math.min(180 * hpr, 140 * hpr));
      let heatmapX0 = canvasW - nominalHeatmapW - 10 * hpr;
      if (lastBarPx != null && lastBarPx > 0 && lastBarPx < canvasW - 40 * hpr) {
        heatmapX0 = Math.max(lastBarPx + 20 * hpr, canvasW - nominalHeatmapW - 10 * hpr);
      }
      const heatmapW = Math.max(50 * hpr, canvasW - heatmapX0 - 8 * hpr);

      for (const item of drawable) {
        const isShortLiq = item.side === 'short';
        const baseColor = isShortLiq ? state.colors.short : state.colors.long;

        let tierText = '';
        if (item.leverageTier) {
          tierText = `${item.leverageTier}x`;
        } else if (item.isPool) {
          tierText = 'Pool';
        } else {
          tierText = 'Liq';
        }

        const topLabel = `${item.confirmed ? '• ' : ''}${tierText}`;
        const botLabel = formatNotionalCompact(item.notional);

        ctx.save();
        ctx.font = fontTop;
        const topWidth = ctx.measureText(topLabel).width;
        ctx.font = fontBot;
        const botWidth = ctx.measureText(botLabel).width;
        const textWidth = Math.max(topWidth, botWidth);
        const badgeW = textWidth + padX * 2;

        // 2D Cloud Geometry (Time & Price Area)
        const cloudX0 = Math.max(0, item.xStartPx);
        const cloudX1 = item.clearTime > 0
          ? Math.min(canvasW, Math.max(cloudX0 + 8 * hpr, item.xClearPx))
          : (showHeatmap ? Math.min(canvasW, heatmapX0) : canvasW);
        const cloudW = Math.max(8 * hpr, cloudX1 - cloudX0);

        const cloudH = Math.max(14 * vpr, item.yLowerPx - item.yUpperPx);
        const cloudY = (item.yUpperPx + item.yLowerPx) / 2 - (cloudH / 2);

        // Badge positioning: anchored at origin in time and price
        let badgeX = Math.max(6 * hpr, item.xStartPx + 4 * hpr);
        if (item.clearTime > 0 && badgeX + badgeW > cloudX1) {
          badgeX = Math.max(6 * hpr, cloudX1 - badgeW - 2 * hpr);
        }
        if (badgeX + badgeW > canvasW - 4 * hpr) {
          badgeX = Math.max(6 * hpr, canvasW - badgeW - 4 * hpr);
        }
        const badgeY = item.yPx - (badgeH / 2);

        // --- 1. Canvas Cloud (2D Time & Price Area Fill) ---
        // Soft gradient fill: fades to transparent at top and bottom price bounds,
        // glowing with high intensity along the core price band.
        const coreAlpha = item.cleared
          ? 0.12
          : (item.confirmed ? 0.28 : Math.min(0.24, 0.12 + Math.min(0.12, (item.notional / 50_000_000) * 0.12)));

        if (typeof ctx.createLinearGradient === 'function') {
          const cloudGrad = ctx.createLinearGradient(0, cloudY, 0, cloudY + cloudH);
          const midAlpha = coreAlpha * 0.55;
          cloudGrad.addColorStop(0, colorWithAlpha(baseColor, 0.00));
          cloudGrad.addColorStop(0.20, colorWithAlpha(baseColor, midAlpha));
          cloudGrad.addColorStop(0.50, colorWithAlpha(baseColor, coreAlpha));
          cloudGrad.addColorStop(0.80, colorWithAlpha(baseColor, midAlpha));
          cloudGrad.addColorStop(1, colorWithAlpha(baseColor, 0.00));
          ctx.fillStyle = cloudGrad;
        } else {
          ctx.fillStyle = colorWithAlpha(baseColor, coreAlpha);
        }

        const cloudRadius = Math.min(6 * vpr, cloudH / 2);
        if (typeof ctx.roundRect === 'function' && typeof ctx.fill === 'function' && cloudX0 > 2 * hpr) {
          ctx.beginPath();
          const radii = item.cleared
            ? [cloudRadius, cloudRadius, cloudRadius, cloudRadius]
            : [cloudRadius, 0, 0, cloudRadius];
          ctx.roundRect(cloudX0, cloudY, cloudW, cloudH, radii);
          ctx.fill();
        } else {
          ctx.fillRect(cloudX0, cloudY, cloudW, cloudH);
        }

        // --- 2. Origin Time Inception Boundary ---
        if (item.xStartPx > 4 * hpr && item.xStartPx < canvasW - 10 * hpr) {
          ctx.strokeStyle = colorWithAlpha(baseColor, item.confirmed ? 0.60 : 0.35);
          ctx.lineWidth = Math.max(1, 1.5 * vpr);
          ctx.beginPath();
          ctx.moveTo(item.xStartPx, cloudY + 2 * vpr);
          ctx.lineTo(item.xStartPx, cloudY + cloudH - 2 * vpr);
          ctx.stroke();
        }

        // --- 3. Badge with Solid Contrast Underlay at Inception Origin ---
        ctx.globalAlpha = item.cleared ? 0.75 : 0.95;

        // Dark background layer
        ctx.fillStyle = '#0c1017';
        if (typeof ctx.roundRect === 'function' && typeof ctx.fill === 'function') {
          ctx.beginPath();
          ctx.roundRect(badgeX, badgeY, badgeW, badgeH, 3 * vpr);
          ctx.fill();
        } else {
          ctx.fillRect(badgeX, badgeY, badgeW, badgeH);
        }

        // Tinted accent fill layer
        ctx.fillStyle = colorWithAlpha(baseColor, item.cleared ? 0.12 : (item.confirmed ? 0.30 : 0.20));
        if (typeof ctx.roundRect === 'function' && typeof ctx.fill === 'function') {
          ctx.beginPath();
          ctx.roundRect(badgeX, badgeY, badgeW, badgeH, 3 * vpr);
          ctx.fill();
        } else {
          ctx.fillRect(badgeX, badgeY, badgeW, badgeH);
        }

        // Badge border
        ctx.strokeStyle = colorWithAlpha(baseColor, item.cleared ? 0.40 : (item.confirmed ? 0.90 : 0.65));
        ctx.lineWidth = Math.max(1, 1 * vpr);
        if (typeof ctx.roundRect === 'function' && typeof ctx.stroke === 'function') {
          ctx.beginPath();
          ctx.roundRect(badgeX, badgeY, badgeW, badgeH, 3 * vpr);
          ctx.stroke();
        } else {
          ctx.strokeRect(badgeX, badgeY, badgeW, badgeH);
        }

        // Badge text: stacked leverage tier on top, notional value below
        const centerX = badgeX + (badgeW / 2);
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';

        // Top line: leverage tier
        ctx.font = fontTop;
        ctx.fillStyle = item.confirmed
          ? (state.colors.confirmed || '#ffffff')
          : getPaletteColor(item.cleared ? 'mutedText' : 'text');
        ctx.fillText(topLabel, centerX, badgeY + 7 * vpr);

        // Bottom line: notional value
        ctx.font = fontBot;
        ctx.fillStyle = item.confirmed
          ? (state.colors.confirmed || '#ffffff')
          : baseColor;
        ctx.fillText(botLabel, centerX, badgeY + 17 * vpr);

        ctx.restore();
      }

      // --- 4. Cumulative Heatmap Profile & Liquidity Balance ---
      if (showHeatmap && drawable.length > 0) {
        const activeItems = drawable.filter((item) => !item.cleared);
        if (activeItems.length > 0) {
          const activeShorts = activeItems
            .filter((item) => item.side === 'short')
            .sort((a, b) => a.price - b.price); // Ascending from current price upwards
          const activeLongs = activeItems
            .filter((item) => item.side === 'long')
            .sort((a, b) => b.price - a.price); // Descending from current price downwards

          let cumShort = 0;
          for (const item of activeShorts) {
            cumShort += item.notional;
            item.cumNotional = cumShort;
          }
          let cumLong = 0;
          for (const item of activeLongs) {
            cumLong += item.notional;
            item.cumNotional = cumLong;
          }

          const maxCum = Math.max(cumShort, cumLong, 1);
          const maxBarW = Math.max(20 * hpr, heatmapW - 52 * hpr);

          // Render cumulative bars for each active cluster
          for (const item of [...activeShorts, ...activeLongs]) {
            const isShort = item.side === 'short';
            const baseColor = isShort ? state.colors.short : state.colors.long;
            const cumRatio = Math.min(1.0, item.cumNotional / maxCum);
            const barW = Math.max(12 * hpr, cumRatio * maxBarW);
            const barH = Math.max(9 * vpr, Math.min(14 * vpr, 12 * vpr));
            const barY = item.yPx - (barH / 2);

            ctx.save();

            // Thermal gradient bar
            if (typeof ctx.createLinearGradient === 'function') {
              const grad = ctx.createLinearGradient(heatmapX0, 0, heatmapX0 + barW, 0);
              grad.addColorStop(0, colorWithAlpha(baseColor, 0.12));
              grad.addColorStop(0.65, colorWithAlpha(baseColor, 0.28 + cumRatio * 0.25));
              grad.addColorStop(1, colorWithAlpha(baseColor, 0.65 + cumRatio * 0.25));
              ctx.fillStyle = grad;
            } else {
              ctx.fillStyle = colorWithAlpha(baseColor, 0.35);
            }

            const barRadius = Math.min(3 * vpr, barH / 2);
            if (typeof ctx.roundRect === 'function' && typeof ctx.fill === 'function') {
              ctx.beginPath();
              ctx.roundRect(heatmapX0, barY, barW, barH, [0, barRadius, barRadius, 0]);
              ctx.fill();
            } else {
              ctx.fillRect(heatmapX0, barY, barW, barH);
            }

            // Glowing tip accent line
            ctx.fillStyle = colorWithAlpha(baseColor, 0.90);
            ctx.fillRect(heatmapX0 + barW - 1.5 * hpr, barY, 1.5 * hpr, barH);

            // Cumulative label at end of bar
            const labelX = heatmapX0 + barW + 4 * hpr;
            const cumLabel = `Σ${formatNotionalCompact(item.cumNotional)}`;
            ctx.font = `bold ${Math.max(8, Math.round(8.5 * vpr))}px 'JetBrains Mono', -apple-system, monospace`;
            ctx.fillStyle = colorWithAlpha(baseColor, 0.95);
            ctx.textBaseline = 'middle';
            ctx.fillText(cumLabel, labelX, item.yPx);

            ctx.restore();
          }
        }
      }
    });
  }

  const paneView = {
    zOrder: () => 'bottom',
    renderer: () => ({ draw }),
  };

  const primitive = {
    attached(params) {
      requestUpdate = params?.requestUpdate || null;
    },
    detached() {
      requestUpdate = null;
    },
    autoscaleInfo() {
      return null;
    },
    updateAllViews() {},
    paneViews: () => [paneView],
  };

  const canonicalClustersByCoin = new Map();
  const canonicalCandlesByCoin = new Map();

  function redraw() {
    if (typeof requestUpdate === 'function') {
      try { requestUpdate(); } catch {}
    }
  }

  function detach({ clearData = false } = {}) {
    if (attachedSeries && typeof attachedSeries.detachPrimitive === 'function') {
      try { attachedSeries.detachPrimitive(primitive); } catch {}
    }
    attachedChart = null;
    attachedSeries = null;
    requestUpdate = null;
    lastSignature = '';
    if (clearData) {
      state.clusters = [];
      state.candles = [];
      state.liquidations = [];
      state.lastBarTime = 0;
      state.firstBarTime = 0;
      canonicalClustersByCoin.clear();
      canonicalCandlesByCoin.clear();
    }
  }

  function attachIfNeeded() {
    const chart = typeof getChart === 'function' ? getChart() : null;
    const series = typeof getCandleSeries === 'function' ? getCandleSeries() : null;
    if (!chart || !series || !state.visible) return false;
    if (attachedChart === chart && attachedSeries === series) return true;

    if (attachedSeries && typeof attachedSeries.detachPrimitive === 'function') {
      try { attachedSeries.detachPrimitive(primitive); } catch {}
    }
    attachedChart = chart;
    attachedSeries = series;
    try {
      series.attachPrimitive(primitive);
      return true;
    } catch {
      attachedChart = null;
      attachedSeries = null;
      return false;
    }
  }

  function recalculate() {
    if (!state.visible) {
      detach();
      return;
    }

    const canonicalSource = canonicalCandlesByCoin.get(state.coin) || state.candles;
    const sig = clustersSignature(state.coin, canonicalSource, state.liquidations);
    if (sig !== lastSignature) {
      lastSignature = sig;
      const isCanonical = canonicalCandlesByCoin.has(state.coin);
      const computed = computeLiquidationClusters(state.liquidations, state.coin, {
        ...options,
        candles: canonicalSource,
        timeframe: isCanonical ? '2h' : state.timeframe,
      });

      if (Array.isArray(computed) && computed.length > 0) {
        state.clusters = computed;
        canonicalClustersByCoin.set(state.coin, computed);
      } else if (canonicalClustersByCoin.has(state.coin)) {
        state.clusters = canonicalClustersByCoin.get(state.coin);
      } else {
        state.clusters = [];
      }
    } else if (canonicalClustersByCoin.has(state.coin)) {
      state.clusters = canonicalClustersByCoin.get(state.coin);
    }

    attachIfNeeded();
    redraw();
  }

  function setOptions(opts = {}) {
    if (opts.visible !== undefined) {
      state.visible = Boolean(opts.visible);
      if (!state.visible) {
        detach();
        return;
      }
    }
    if (opts.showHeatmap !== undefined) {
      state.showHeatmap = Boolean(opts.showHeatmap);
    }
    recalculate();
  }

  function setHeatmapVisible(val) {
    state.showHeatmap = Boolean(val);
    redraw();
  }

  function setCandles(candles = [], coin = '', timeframe = '', liquidations = null, extraOpts = {}) {
    const coinUpper = String(coin || '').toUpperCase();
    if (coinUpper && coinUpper !== state.coin) {
      state.coin = coinUpper;
      state.clusters = canonicalClustersByCoin.get(coinUpper) || [];
      lastSignature = '';
    }
    if (timeframe) state.timeframe = timeframe;
    if (Array.isArray(candles) && candles.length > 0) {
      state.candles = candles;
      updateCandleGeometry(candles, state.timeframe);
    }
    if (Array.isArray(liquidations)) {
      state.liquidations = liquidations;
    }

    const canonicalCandles = extraOpts?.canonicalCandles
      || (state.timeframe === '2h' ? state.candles : null)
      || canonicalCandlesByCoin.get(state.coin);

    if (Array.isArray(canonicalCandles) && canonicalCandles.length > 0) {
      canonicalCandlesByCoin.set(state.coin, canonicalCandles);
    }

    recalculate();
  }

  function updateLast(candles = [], timeframe = '') {
    if (timeframe) state.timeframe = timeframe;
    if (Array.isArray(candles) && candles.length > 0) {
      state.candles = candles;
      updateCandleGeometry(candles, state.timeframe);
      if (state.timeframe === '2h') {
        canonicalCandlesByCoin.set(state.coin, candles);
      }
    }
    recalculate();
  }

  function updateLiquidations(liquidations = [], coin = '', candles = null, timeframe = '', extraOpts = {}) {
    const coinUpper = String(coin || '').toUpperCase();
    if (coinUpper && coinUpper !== state.coin) {
      state.coin = coinUpper;
      state.clusters = canonicalClustersByCoin.get(coinUpper) || [];
      lastSignature = '';
    }
    if (timeframe) state.timeframe = timeframe;
    if (Array.isArray(candles) && candles.length > 0) {
      state.candles = candles;
      updateCandleGeometry(candles, state.timeframe);
    }
    state.liquidations = Array.isArray(liquidations) ? liquidations : [];

    const canonicalCandles = extraOpts?.canonicalCandles
      || (state.timeframe === '2h' ? state.candles : null)
      || canonicalCandlesByCoin.get(state.coin);

    if (Array.isArray(canonicalCandles) && canonicalCandles.length > 0) {
      canonicalCandlesByCoin.set(state.coin, canonicalCandles);
    }

    recalculate();
  }

  function applyTheme() {
    state.colors = getLiquidationColors();
    redraw();
  }

  function getDebugState() {
    return {
      attached: Boolean(attachedChart && attachedSeries),
      visible: state.visible,
      showHeatmap: state.showHeatmap !== false,
      clusterCount: state.clusters.length,
      clusters: state.clusters.slice(0, 10).map((c) => ({
        price: c.price,
        side: c.side,
        notional: c.notional,
        cleared: c.cleared,
        clearTime: c.clearTime,
      })),
      coin: state.coin,
      timeframe: state.timeframe,
      hasCandles: state.candles.length > 0,
      lastBarTime: state.lastBarTime,
    };
  }

  return {
    setOptions,
    setHeatmapVisible,
    setCandles,
    updateLast,
    updateLiquidations,
    applyTheme,
    attachIfNeeded,
    detach,
    getClusters: () => [...state.clusters],
    getDebugState,
  };
}
