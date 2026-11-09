/**
 * Chart render model — builds the render model for each frame.
 *
 * The lightweight-charts series is driven by the canonical pattern:
 *   - series.setData() for initial load / reload
 *   - series.update() for live candle ticks (single source of truth)
 *
 * Canonical history contains exchange candles. A display-only forming candle
 * follows quotes while retaining the exchange open once it is available.
 */

import { DEFAULT_TIMEFRAME } from './chart-history-requirements.js';
import { AppState } from '../state/store.js';

export function getChartRuntime({
  appState,
  scalePreviewLevels,
}) {
  return {
    currentCoin: appState.trading.currentCoin,
    currentTimeframe: appState.trading.currentTimeframe || DEFAULT_TIMEFRAME,
    currentPrice: appState.trading.currentPrice,
    candles: appState.market.candles || [],
    scalePreviewLevels,
  };
}

export function buildLightweightRenderModel({
  ctx,
  width,
  height,
  runtime,
  candles,
  overlayState,
  levels,
  needsFitContent,
  fitSucceeded = true,
  syncOrderLines,
  syncPositionLines,
  syncPreviewLines,
  syncJevSignalLines,
  syncOrderLabels,
  syncPositionLabels,
  syncLivePriceLine,
}) {
  // The candle series is synced by the caller (buildRenderModel in
  // chart-render.js) before invoking this function. We do not call
  // syncLightweightChart here — duplicating that call would re-evaluate the
  // visible-range, fit-content, and theme paths twice per frame, even though
  // the signature dedup makes the second setData() a no-op.

  // Only clear the fit request after a successful overview. A failed fit
  // (e.g. chart width still 0) must retry on the next frame so startup never
  // sticks on the default zoomed-in barSpacing viewport.
  const nextNeedsFitContent = needsFitContent
    ? !(runtime.candles.length > 0 && fitSucceeded !== false)
    : needsFitContent;

  // Keep native lightweight lines in sync even while the chart is in a loading
  // state so pair/timeframe switches do not leave the previous coin's lines
  // visible underneath the loading overlay.
  syncOrderLines(levels.orders);
  syncPositionLines(levels.positions, levels.liquidations);
  syncPreviewLines(runtime.scalePreviewLevels);
  if (typeof syncJevSignalLines === 'function') {
    const shouldShowJev = AppState.ui.jevSignalsVisible === true;
    const activeSig = shouldShowJev ? (levels.jevSignal || AppState.market?.activeJevSignal) : null;
    const isMatchingCoin = activeSig && activeSig.coin === runtime.currentCoin;
    syncJevSignalLines(isMatchingCoin ? activeSig : null);
  }
  syncOrderLabels(levels.orders, runtime.currentCoin);
  syncPositionLabels(levels.positions, runtime.currentCoin);

  if (overlayState.shouldShowOverlay) {
    syncLivePriceLine(0, 0);
    return {
      model: {
        ctx,
        W: width,
        H: height,
        loading: true,
        overlayText: overlayState.overlayText,
      },
      nextNeedsFitContent,
      nextForceVisibleRangeSync: false,
    };
  }

  syncLivePriceLine(runtime.currentPrice, Number(candles[candles.length - 1]?.o || runtime.currentPrice || 0));

  return {
    model: {
      ctx,
      W: width,
      H: height,
      loading: false,
    },
    nextNeedsFitContent,
    nextForceVisibleRangeSync: false,
  };
}
