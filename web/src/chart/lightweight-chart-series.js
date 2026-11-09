/**
 * Lightweight Charts series sync controller.
 *
 * Follows the canonical real-time update pattern from the official
 * lightweight-charts documentation:
 *
 *   1. series.setData(initialData)  — set all historical data at once
 *   2. series.update(newBar)        — for each new tick:
 *        - Same time as last bar → replaces the last bar (update HLC)
 *        - New time              → appends a new bar
 *
 * This implementation:
 *   - syncSeries()  — full setData() for initial load or reload
 *   - updateSeries() — single series.update() for live candle ticks
 */

import { preserveChartViewport } from './chart-viewport.js';
import { DEFAULT_TIMEFRAME } from './chart-history-requirements.js';

function normalizeTime(time) {
  const numeric = Number(time || 0);
  if (!Number.isFinite(numeric) || numeric <= 0) return 0;
  if (numeric >= 100000000000) {
    return Math.floor(numeric / 1000);
  }
  return Math.floor(numeric);
}

function getDataSignature(candles = [], timeframe = DEFAULT_TIMEFRAME, coin = '') {
  const first = candles[0];
  const last = candles[candles.length - 1];
  const parts = [
    timeframe,
    candles.length,
    first?.t || '',
    last?.t || '',
    last?.o || '',
    last?.h || '',
    last?.l || '',
    last?.c || '',
    last?.v || '',
  ];
  return coin ? [coin, ...parts].join(':') : parts.join(':');
}

function buildCandlestickData(candles = []) {
  return candles
    .map((candle) => ({
      time: normalizeTime(candle.t),
      open: Number.parseFloat(candle.o),
      high: Number.parseFloat(candle.h),
      low: Number.parseFloat(candle.l),
      close: Number.parseFloat(candle.c),
    }))
    .filter((candle) => candle.time > 0 && Number.isFinite(candle.open) && Number.isFinite(candle.high) && Number.isFinite(candle.low) && Number.isFinite(candle.close));
}

function buildCandlestickBar(candle) {
  if (!candle) return null;
  const bar = {
    time: normalizeTime(candle.t),
    open: Number.parseFloat(candle.o),
    high: Number.parseFloat(candle.h),
    low: Number.parseFloat(candle.l),
    close: Number.parseFloat(candle.c),
  };
  if (!(bar.time > 0 && Number.isFinite(bar.open) && Number.isFinite(bar.high) && Number.isFinite(bar.low) && Number.isFinite(bar.close))) {
    return null;
  }
  return bar;
}

function getSeriesMeta(candles = [], timeframe = DEFAULT_TIMEFRAME, coin = '') {
  const first = candles[0];
  const last = candles[candles.length - 1];
  return {
    coin,
    timeframe,
    length: candles.length,
    firstTime: normalizeTime(first?.t),
    lastTime: normalizeTime(last?.t),
    lastOpen: last ? Number.parseFloat(last.o) : NaN,
    lastHigh: last ? Number.parseFloat(last.h) : NaN,
    lastLow: last ? Number.parseFloat(last.l) : NaN,
    lastClose: last ? Number.parseFloat(last.c) : NaN,
  };
}

function createSeriesSyncController({
  getCandleSeries,
  getLastSeriesMeta,
  setLastSeriesMeta,
  getLastDataSignature,
  setLastDataSignature,
  applyThemeIfNeeded,
  getTimeScale = () => null,
  clearCrosshair = () => {},
  withSuppressedVisibleRangeEvents = (fn) => fn(),
  hasPendingVisibleLogicalRange = () => false,
}) {
  let setDataCount = 0;
  let updateCount = 0;
  let authoritativeUpdateCount = 0;
  let projectedUpdateCount = 0;
  let reconciliationSetDataCount = 0;
  let headEvictionSetDataCount = 0;
  let rejectedUpdateCount = 0;
  const rejectedUpdateReasons = {};
  function rejectUpdate(reason) {
    rejectedUpdateCount += 1;
    rejectedUpdateReasons[reason] = (rejectedUpdateReasons[reason] || 0) + 1;
    return false;
  }
  let latestSeriesTime = 0;
  let nativeRows = [];
  const replaceData = (series, data, preserve = true) => {
    const previousRows = nativeRows;
    const apply = () => {
      try { series.setData(data); }
      catch { try { clearCrosshair(); } catch {} series.setData(data); }
      nativeRows = data;
    };
    return preserve
      ? preserveChartViewport(getTimeScale(), apply, { rows: previousRows, getRows: () => nativeRows, suppress: withSuppressedVisibleRangeEvents })
      : apply();
  };
  /**
   * Apply a single candle update to the series via series.update().
   * This is the canonical lightweight-charts real-time update pattern.
   *
   * Returns true if the update was applied, false if it was skipped
   * (e.g. time gap detected, invalid candle, or time ordering violation).
   */
  function updateSeries({
    candle,
    candles = [],
    timeframe = DEFAULT_TIMEFRAME,
    coin = '',
    updateKind = 'authoritative',
    preserveCanonicalMeta = false,
  } = {}) {
    const candleSeries = getCandleSeries();
    if (!candleSeries) {
      return rejectUpdate('missingSeries');
    }

    const candleBar = buildCandlestickBar(candle);
    if (!candleBar) {
      return rejectUpdate('invalidInput');
    }

    // AppState can switch coin/TF before the rAF recreate/setData lands.
    // update() would append a foreign bar onto the still-mounted series.
    const lastMeta = getLastSeriesMeta();
    if (!lastMeta || lastMeta.coin !== coin || lastMeta.timeframe !== timeframe || lastMeta.length === 0) {
      return rejectUpdate('ownerTransition');
    }

    // Verify time ordering before update
    const orderingTime = Math.max(latestSeriesTime, Number(lastMeta?.lastTime || 0));
    // A mid tick can open the next display-only bucket just before the
    // exchange sends its final revision for the preceding canonical bucket.
    // That narrow case is reconciled from the ordered canonical array below;
    // all other out-of-order traffic remains rejected.
    const historicalCanonicalReconciliation = updateKind === 'authoritative'
      && candleBar.time < orderingTime
      && candleBar.time === Number(lastMeta?.lastTime || 0)
      && latestSeriesTime > candleBar.time;
    if (candleBar.time < orderingTime && !historicalCanonicalReconciliation) {
      // Incoming candle is older than the last known candle — skip to prevent corruption
      return rejectUpdate('ordering');
    }

    applyThemeIfNeeded();

    const nextMeta = getSeriesMeta(candles, timeframe, coin);
    // Projection may already own this native timestamp. Prefix eviction is a
    // canonical transition, independent of whether the native call appends.
    const canonicalAppending = !preserveCanonicalMeta && nextMeta.lastTime > lastMeta.lastTime;
    const droppedCount = canonicalAppending
      ? Math.max(0, lastMeta.length + 1 - nextMeta.length)
      : 0;
    const headEvicted = canonicalAppending
      && droppedCount > 0
      && nextMeta.length > 0
      && nextMeta.firstTime > 0
      && nextMeta.firstTime > lastMeta.firstTime;

    const applyCanonicalSetData = () => {
      const canonicalData = buildCandlestickData(candles);
      if (canonicalData.length === 0 || canonicalData[canonicalData.length - 1].time !== candleBar.time) {
        return false;
      }
      replaceData(candleSeries, canonicalData, !hasPendingVisibleLogicalRange());
      return true;
    };

    // Wrap the library data call in try/catch to prevent render loop crash.
    // Lightweight Charts rejects historical update(..., true) calls whenever
    // conflation is enabled because conflated data must be processed in order.
    // Rebuild from the ordered canonical array instead; the caller immediately
    // reapplies the display-only current-bucket projection afterward.
    // If update() races a hover during coin/TF churn and throws "Value is null",
    // catch the error, clear the crosshair, and fall back to setData so the
    // native series recovers without clearing cursor labels on normal ticks.
    try {
      if (historicalCanonicalReconciliation || headEvicted) {
        if (!applyCanonicalSetData()) {
          return rejectUpdate('fallbackFailure');
        }
        setDataCount += 1;
        if (historicalCanonicalReconciliation) {
          reconciliationSetDataCount += 1;
          authoritativeUpdateCount += 1;
        } else {
          headEvictionSetDataCount += 1;
          if (updateKind === 'projection') projectedUpdateCount += 1;
          else authoritativeUpdateCount += 1;
        }
      } else {
        candleSeries.update(candleBar);
        if (nativeRows.at(-1)?.time === candleBar.time) nativeRows[nativeRows.length - 1] = candleBar;
        else nativeRows.push(candleBar);
        updateCount += 1;
        if (updateKind === 'projection') projectedUpdateCount += 1;
        else authoritativeUpdateCount += 1;
      }
      latestSeriesTime = Math.max(latestSeriesTime, candleBar.time);
    } catch (err) {
      try { clearCrosshair(); } catch {}
      let recovered = false;
      try { recovered = applyCanonicalSetData(); } catch {}
      if (!recovered) {
        console.warn('[chart] series.update() failed:', err);
        return rejectUpdate('fallbackFailure');
      }
      setDataCount += 1;
      if (updateKind === 'projection') projectedUpdateCount += 1;
      else authoritativeUpdateCount += 1;
      latestSeriesTime = Math.max(latestSeriesTime, candleBar.time);
    }

    if (!preserveCanonicalMeta) {
      setLastSeriesMeta(getSeriesMeta(candles, timeframe, coin));
      setLastDataSignature(getDataSignature(candles, timeframe, coin));
    }
    return true;
  }

  /**
   * Full series sync — used for initial load, reload, or when a time gap
   * is detected. Calls series.setData() with the full candle array.
   *
   * This is the canonical lightweight-charts pattern for setting historical data.
   */
  function syncSeries({ candles = [], timeframe = DEFAULT_TIMEFRAME, coin = '', force = false } = {}) {
    const candleSeries = getCandleSeries();
    if (!candleSeries) return false;
    const nextCandles = Array.isArray(candles) ? candles : [];

    if (nextCandles.length === 0) {
      const emptySignature = getDataSignature([], timeframe, coin);
      if (!force && emptySignature === getLastDataSignature()) return true;
      try { clearCrosshair(); } catch {}
      replaceData(candleSeries, [], false);
      setDataCount += 1;
      setLastDataSignature(emptySignature);
      const emptyMeta = getSeriesMeta([], timeframe, coin);
      setLastSeriesMeta(emptyMeta);
      latestSeriesTime = 0;
      return true;
    }

    const signature = getDataSignature(nextCandles, timeframe, coin);
    if (!force && signature === getLastDataSignature()) return true;

    applyThemeIfNeeded();
    const previous = getLastSeriesMeta();
    const sameOwner = !previous || previous.coin === coin && previous.timeframe === timeframe;
    replaceData(candleSeries, buildCandlestickData(nextCandles), sameOwner && !hasPendingVisibleLogicalRange());
    setDataCount += 1;

    setLastDataSignature(signature);
    const nextMeta = getSeriesMeta(nextCandles, timeframe, coin);
    setLastSeriesMeta(nextMeta);
    latestSeriesTime = nextMeta.lastTime;
    return true;
  }

  function resetLiveCursor() {
    latestSeriesTime = 0;
  }

  return {
    updateSeries,
    syncSeries,
    resetLiveCursor,
    getDebugState: () => ({
      setDataCount,
      updateCount,
      authoritativeUpdateCount,
      projectedUpdateCount,
      reconciliationSetDataCount,
      headEvictionSetDataCount,
      rejectedUpdateCount,
      rejectedUpdateReasons: { ...rejectedUpdateReasons },
    }),
  };
}

export {
  createSeriesSyncController,
};
