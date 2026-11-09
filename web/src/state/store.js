/**
 * State store - canonical state object and shared mutable runtime caches
 */

import {
  beginChartSession,
  completeChartSession,
  failChartSession,
  getChartSession,
  setChartSessionNotice,
  setIsLoadingChart,
} from './chart-session.js';

import { AppState, RVWAP_LOOKBACKS, RVWAP_BAND_LOOKBACKS, SESSION_VWAP_PERIODS, INDICATOR_STARTUP_DEFAULTS } from './app-state.js';

const ConnectionState = {
  DISCONNECTED: 'disconnected',
  CONNECTING: 'connecting',
  CONNECTED: 'connected',
  RECONNECTING: 'reconnecting',
  POLLING: 'polling'
};

// Trading connection status lives only on AppState.connection.tradingState
// (read via getConnectionState / written via setConnectionState).

let orderDebounceUntil = 0;
const ORDER_DEBOUNCE_MS = 250;
let orderPending = false;

const candleCache = new Map();
// REST evidence belongs to the series, never to a mutable/replaced row array.
const candleProofCache = new Map();
const MAX_CANDLE_CACHE_ENTRIES = 50;
const rvwapSourceCache = new Map();
const rvwapSourceMetaCache = new Map();
// Hold the full scanner (80), watchlist (50), and active coin together.
// A smaller cache makes the hydration queues continually evict each other.
const MAX_RVWAP_SOURCE_CACHE_ENTRIES = 131;

function evictCandleCache() {
  if (candleCache.size <= MAX_CANDLE_CACHE_ENTRIES) return;
  const toDelete = candleCache.size - MAX_CANDLE_CACHE_ENTRIES;
  const activeCoin = String(AppState.trading.currentCoin || '');
  const protectedKeys = new Set([
    `${activeCoin}:${AppState.trading.currentTimeframe || ''}`,
  ]);
  let count = 0;
  for (const key of candleCache.keys()) {
    if (count >= toDelete) break;
    if (protectedKeys.has(key)) continue;
    candleCache.delete(key);
    candleProofCache.delete(key);
    count++;
  }
}

// Delete-then-set moves the key to the end of the Map's insertion order, so
// evictCandleCache's front-first loop drops least-recently-written entries,
// excluding the active display series.
// The live candle merge re-writes the active chart's series on every tick,
// which keeps it at the back of the line — a background radar/alert sweep
// filling the cache can no longer evict the chart the user is looking at.
function setCandleCacheEntry(key, value, proof) {
  candleCache.delete(key);
  candleCache.set(key, value);
  if (proof !== undefined) candleProofCache.set(key, proof);
  evictCandleCache();
}

function setRvwapSourceCacheEntry(coin, value, meta) {
  const key = String(coin || '').trim();
  if (!key) return;
  rvwapSourceCache.delete(key);
  rvwapSourceCache.set(key, value);
  if (meta !== undefined) {
    rvwapSourceMetaCache.delete(key);
    rvwapSourceMetaCache.set(key, meta);
  }
  if (rvwapSourceCache.size <= MAX_RVWAP_SOURCE_CACHE_ENTRIES) return;
  const activeCoin = String(AppState.trading.currentCoin || '');
  for (const cachedCoin of rvwapSourceCache.keys()) {
    if (rvwapSourceCache.size <= MAX_RVWAP_SOURCE_CACHE_ENTRIES) break;
    if (cachedCoin === activeCoin) continue;
    rvwapSourceCache.delete(cachedCoin);
    rvwapSourceMetaCache.delete(cachedCoin);
  }
}

let coin24hChanges = {};

const chartLevelCache = new Map();
const chartLevelHashes = new Map();

const suppressedOrderOids = new Map();
const suppressedPositionCoins = new Map();
let suppressionSession = '';

function getConnectionState() {
  return AppState.connection.tradingState || ConnectionState.DISCONNECTED;
}

function setCurrentCoin(coin) {
  AppState.trading.currentCoin = coin;
}

function setCurrentPrice(price) {
  AppState.trading.currentPrice = price;
}

function setCurrentSide(side) {
  AppState.trading.currentSide = side;
}

function setCurrentTimeframe(tf) {
  AppState.trading.currentTimeframe = tf;
}

function setCurrentOrderType(type) {
  AppState.trading.currentOrderType = type;
}

function setExchangeLeverage(coin, leverage) {
  if (!coin) return;
  if (!AppState.account.exchangeLeverageByCoin) {
    AppState.account.exchangeLeverageByCoin = {};
  }
  AppState.account.exchangeLeverageByCoin[coin] = leverage;
}

function setDefaultLeverageApplied(coin, leverage) {
  if (!coin) return;
  if (!AppState.account.defaultLeverageAppliedByCoin) {
    AppState.account.defaultLeverageAppliedByCoin = {};
  }
  AppState.account.defaultLeverageAppliedByCoin[coin] = leverage;
}

function setLastDeployedPlan(plan) {
  AppState.trading.lastDeployedPlan = plan || null;
}

function setHideValues(val) {
  AppState.ui.hideValues = val;
}

function setChartTouchMode(mode) {
  const nextMode = mode === 'buy' || mode === 'sell' ? mode : 'inspect';
  AppState.ui.chartTouchMode = nextMode;
}

function setManualAnchoredVwapVisible(val) {
  AppState.ui.manualAnchoredVwapVisible = val === true || val === 'true';
}

function setManualAnchoredVwapPlacementActive(val) {
  AppState.ui.manualAnchoredVwapPlacementActive = val === true || val === 'true';
}

function setActiveCopilotSignal(sig) {
  AppState.market.activeCopilotSignal = sig || null;
  AppState.market.activeJevSignal = sig || null;
  if (sig && sig.coin) {
    if (!(AppState.market.copilotSignalsByCoin instanceof Map)) {
      AppState.market.copilotSignalsByCoin = new Map();
    }
    if (!(AppState.market.jevSignalsByCoin instanceof Map)) {
      AppState.market.jevSignalsByCoin = new Map();
    }
    AppState.market.copilotSignalsByCoin.set(String(sig.coin).toUpperCase(), sig);
    AppState.market.jevSignalsByCoin.set(String(sig.coin).toUpperCase(), sig);
  }
}

function setActiveJevSignal(sig) {
  setActiveCopilotSignal(sig);
}

function getActiveCopilotSignal() {
  return AppState.market.activeCopilotSignal || AppState.market.activeJevSignal;
}

function getActiveJevSignal() {
  return getActiveCopilotSignal();
}

function setCoinIndicatorCacheEntry(coin, indicators) {
  const key = String(coin || '').trim().toUpperCase();
  if (!key || !indicators) return;
  if (!(AppState.market.coinIndicatorCache instanceof Map)) {
    AppState.market.coinIndicatorCache = new Map();
  }
  AppState.market.coinIndicatorCache.set(key, indicators);
}

function getCoinIndicatorCacheEntry(coin) {
  const key = String(coin || '').trim().toUpperCase();
  if (!key || !(AppState.market.coinIndicatorCache instanceof Map)) return null;
  return AppState.market.coinIndicatorCache.get(key) || null;
}

function setSessionVwapVisible(period, val) {
  if (!SESSION_VWAP_PERIODS.includes(period)) return;
  AppState.ui.sessionVwap = {
    ...AppState.ui.sessionVwap,
    [period]: val === true || val === 'true',
  };
}

function setNySessionBreakoutVisible(value) {
  AppState.ui.nySessionBreakoutVisible = value === true || value === 'true';
}

function setRvwapLookbackVisible(lookback, visible) {
  if (!RVWAP_LOOKBACKS.includes(lookback)) return;
  const current = Array.isArray(AppState.ui.rvwapLookbacks)
    ? AppState.ui.rvwapLookbacks.filter((value) => RVWAP_LOOKBACKS.includes(value))
    : [];
  const enabled = visible === true || visible === 'true';
  const next = enabled
    ? [...new Set([...current, lookback])]
    : current.filter((value) => value !== lookback);
  AppState.ui.rvwapLookbacks = RVWAP_LOOKBACKS.filter((value) => next.includes(value));
}

function setRvwapBandsVisible(lookback, visible) {
  if (!RVWAP_BAND_LOOKBACKS.includes(lookback)) return;
  const current = Array.isArray(AppState.ui.rvwapBandLookbacks)
    ? AppState.ui.rvwapBandLookbacks.filter((value) => RVWAP_BAND_LOOKBACKS.includes(value))
    : [];
  const enabled = visible === true || visible === 'true';
  const next = enabled
    ? [...new Set([...current, lookback])]
    : current.filter((value) => value !== lookback);
  AppState.ui.rvwapBandLookbacks = RVWAP_BAND_LOOKBACKS.filter((value) => next.includes(value));
}

function setCvdOscillatorLookback(val) {
  if (val === '3D' || val === '10D' || val === '20D' || val === '30D' || val === '90D') {
    AppState.ui.cvdOscillatorLookback = val;
  }
}

function setPriceProjectionVisible(val) {
  AppState.ui.priceProjectionVisible = val === true || val === 'true';
}

function setWeekPathProjectionVisible(val) {
  AppState.ui.weekPathProjectionVisible = val === true || val === 'true';
}

function setWeekPathEnvelopeVisible(val) {
  AppState.ui.weekPathEnvelopeVisible = val === true || val === 'true';
}

function setMonthlyVolumeProfileVisible(val) {
  AppState.ui.monthlyVolumeProfileVisible = val === true || val === 'true';
}

function setVolumeProfilePeriod(val) {
  AppState.ui.volumeProfilePeriod = ['monthly', 'quarterly'].includes(val) ? val : 'visible';
}

function setVolumeProfileLvnVisible(val) {
  AppState.ui.volumeProfileLvnVisible = val === true || val === 'true';
}

function setLiquidationClustersVisible(val) {
  AppState.ui.liquidationClustersVisible = val === true || val === 'true';
}

function setLiquidationHeatmapVisible(val) {
  AppState.ui.liquidationHeatmapVisible = val === true || val === 'true';
}

function setWhaleMarkersVisible(val) {
  AppState.ui.whaleMarkersVisible = val === true || val === 'true';
}

function setJevSignalsVisible(val) {
  AppState.ui.jevSignalsVisible = val === true || val === 'true';
}

function setWhaleMarkerMinNotional(val) {
  const n = Number(val);
  AppState.ui.whaleMarkerMinNotional = Number.isFinite(n) && n > 0 ? n : 100000;
}

function setIndicatorsPanelVisible(val) {
  AppState.ui.indicatorsPanelVisible = val === true || val === 'true';
}

function setCandleOverlayMode(mode) {
  const valid = ['off', 'heikin-ashi', 'renko', 'both'].includes(mode) ? mode : 'off';
  AppState.ui.candleOverlay.mode = valid;
}

function setCandleOverlayBaseCandles(val) {
  const valid = ['dimmed', 'hidden', 'normal'].includes(val) ? val : 'dimmed';
  AppState.ui.candleOverlay.baseCandles = valid;
}

function setCandleOverlayContrast(val) {
  const n = Number(val);
  const clamped = Number.isFinite(n) ? Math.max(0.05, Math.min(1.0, n)) : 0.5;
  AppState.ui.candleOverlay.contrast = clamped;
}

function setCandleOverlayHeikinAshiOptions(opts = {}) {
  const next = { ...opts };
  if (next.opacity !== undefined) {
    const n = Number(next.opacity);
    next.opacity = Number.isFinite(n) ? Math.max(0.05, Math.min(1.0, n)) : 0.5;
  }
  if (next.dimmed !== undefined) {
    next.dimmed = next.dimmed === true || next.dimmed === 'true';
  }
  AppState.ui.candleOverlay.heikinAshi = {
    ...AppState.ui.candleOverlay.heikinAshi,
    ...next,
  };
}

function setCandleOverlayRenkoOptions(opts = {}) {
  const next = { ...opts };
  if (next.opacity !== undefined) {
    const n = Number(next.opacity);
    next.opacity = Number.isFinite(n) ? Math.max(0.05, Math.min(1.0, n)) : 0.5;
  }
  if (next.dimmed !== undefined) {
    next.dimmed = next.dimmed === true || next.dimmed === 'true';
  }
  AppState.ui.candleOverlay.renko = {
    ...AppState.ui.candleOverlay.renko,
    ...next,
  };
}

function setCandleOverlayPanelVisible(val) {
  AppState.ui.candleOverlayPanelVisible = val === true || val === 'true';
}

function setActiveDrawingTool(tool) {
  AppState.ui.activeDrawingTool = tool || null;
}

function setDrawingPanelVisible(val) {
  AppState.ui.drawingPanelVisible = val === true || val === 'true';
}

function setConnectionState(state) {
  AppState.connection.tradingState = state || ConnectionState.DISCONNECTED;
}

function getOrderPending() {
  return orderPending;
}

function setOrderPending(val) {
  orderPending = val;
}

function getOrderDebounceUntil() {
  return orderDebounceUntil;
}

function setOrderDebounceUntil(ts) {
  orderDebounceUntil = ts;
}

function cleanupExpiredSuppressions() {
  // Optimistic hides belong to one wallet epoch. A close on account A must
  // never hide the same coin's position after switching to account B or back.
  const session = `${String(AppState.account.walletAddress || '').toLowerCase()}:${AppState.account.sessionEpoch || 0}`;
  if (session !== suppressionSession) {
    suppressedOrderOids.clear();
    suppressedPositionCoins.clear();
    suppressionSession = session;
  }
  const now = Date.now();
  for (const [oid, until] of suppressedOrderOids.entries()) {
    if (until <= now) suppressedOrderOids.delete(oid);
  }
  for (const [coin, until] of suppressedPositionCoins.entries()) {
    if (until <= now) suppressedPositionCoins.delete(coin);
  }
}

function suppressOrderOid(oid, ttlMs = 15000) {
  if (!oid) return;
  cleanupExpiredSuppressions();
  suppressedOrderOids.set(Number(oid), Date.now() + ttlMs);
}

function suppressPositionCoin(coin, ttlMs = 15000) {
  if (!coin) return;
  cleanupExpiredSuppressions();
  suppressedPositionCoins.set(coin, Date.now() + ttlMs);
}

function clearCoinSuppressions(coin) {
  if (!coin) return;
  cleanupExpiredSuppressions();
  suppressedPositionCoins.delete(coin);
}

function isOrderSuppressed(order) {
  cleanupExpiredSuppressions();
  const oid = Number(order?.oid || 0);
  return oid > 0 && suppressedOrderOids.has(oid);
}

function isPositionSuppressed(positionWrapper) {
  cleanupExpiredSuppressions();
  const coin = positionWrapper?.position?.coin;
  return typeof coin === 'string' && suppressedPositionCoins.has(coin);
}

function filterSuppressedOrders(orders) {
  return Array.isArray(orders) ? orders.filter((order) => !isOrderSuppressed(order)) : [];
}

function filterSuppressedPositions(assetPositions) {
  return Array.isArray(assetPositions) ? assetPositions.filter((position) => !isPositionSuppressed(position)) : [];
}

export {
  AppState,
  RVWAP_LOOKBACKS,
  RVWAP_BAND_LOOKBACKS,
  INDICATOR_STARTUP_DEFAULTS,
  ConnectionState,
  getConnectionState,
  setCurrentCoin,
  setCurrentPrice,
  setCurrentSide,
  setCurrentTimeframe,
  setCurrentOrderType,
  setExchangeLeverage,
  setDefaultLeverageApplied,
  setLastDeployedPlan,
  setHideValues,
  setChartTouchMode,
  setActiveCopilotSignal,
  getActiveCopilotSignal,
  setActiveJevSignal,
  getActiveJevSignal,
  getChartSession,
  beginChartSession,
  completeChartSession,
  failChartSession,
  setChartSessionNotice,
  setIsLoadingChart,
  setManualAnchoredVwapVisible,
  setManualAnchoredVwapPlacementActive,
  SESSION_VWAP_PERIODS,
  setSessionVwapVisible,
  setNySessionBreakoutVisible,
  setRvwapLookbackVisible,
  setRvwapBandsVisible,
  setPriceProjectionVisible,
  setWeekPathProjectionVisible,
  setWeekPathEnvelopeVisible,
  setCvdOscillatorLookback,
  setMonthlyVolumeProfileVisible,
  setVolumeProfilePeriod,
  setVolumeProfileLvnVisible,
  setLiquidationClustersVisible,
  setLiquidationHeatmapVisible,
  setWhaleMarkersVisible,
  setWhaleMarkerMinNotional,
  setJevSignalsVisible,
  setIndicatorsPanelVisible,
  setCandleOverlayMode,
  setCandleOverlayBaseCandles,
  setCandleOverlayContrast,
  setCandleOverlayHeikinAshiOptions,
  setCandleOverlayRenkoOptions,
  setCandleOverlayPanelVisible,
  setActiveDrawingTool,
  setDrawingPanelVisible,
  setConnectionState,
  getOrderPending,
  setOrderPending,
  getOrderDebounceUntil,
  setOrderDebounceUntil,
  candleCache,
  candleProofCache,
  MAX_CANDLE_CACHE_ENTRIES,
  rvwapSourceCache,
  rvwapSourceMetaCache,
  MAX_RVWAP_SOURCE_CACHE_ENTRIES,
  setRvwapSourceCacheEntry,
  coin24hChanges,
  chartLevelCache,
  chartLevelHashes,
  ORDER_DEBOUNCE_MS,
  suppressOrderOid,
  suppressPositionCoin,
  clearCoinSuppressions,
  filterSuppressedOrders,
  filterSuppressedPositions,
  evictCandleCache,
  setCandleCacheEntry,
  setCoinIndicatorCacheEntry,
  getCoinIndicatorCacheEntry,
};
