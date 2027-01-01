import { applyResolvedPrice, applyExchangeLeverage, updateFundingDisplay, updateExchangeHtml, applyVwapResult } from './market-reference-ui.js';
/**
 * Market UI - market data adapters for display, chart sync, and UI updates.
 * Canonical market-state writes are delegated to state helpers rather than
 * being owned directly in this module.
 */

import { AppState } from '../state/store.js';
import { completeChartSession } from '../state/chart-session.js';
import {
  isActiveMarketSelection,
  setAssetSnapshot,
  setMarketBookSnapshot,
  setMarketCandles,
} from '../state/market-state.js';
import { updateCoinTabChange, renderMoverRows } from './controls.js';
import { isHideListed, subscribeHideList } from '../services/hide-list-store.js';

const $ = id => document.getElementById(id);

/**
 * Apply candle data to state and render the chart.
 */
async function applyCandles(candles, coin, timeframe) {
  if (!Array.isArray(candles) || !candles.length) return;
  const isActiveSelection = isActiveMarketSelection(coin, timeframe);
  if (!isActiveSelection) return;
  // The persistent Lightweight Chart recreates its main series when this key
  // changes. Recreating the compatibility canvas here duplicated the complete
  // setData/indicator pass during cached pair switches and produced 60–90ms
  // main-thread stalls.
  // A snapshot may repair an interior candle without changing the displayed
  // range. Mark it explicitly so every candle-derived overlay rebuilds rather
  // than trusting its head/tail fast-path.
  setMarketCandles(candles, { snapshot: true });
  if (isActiveSelection) {
    completeChartSession({ coin, timeframe });
  }

  if (isActiveSelection) {
    const { initChart, updateChart } = await import('../chart/chart-render.js');
    const hasChartCanvas = typeof document !== 'undefined' && !!document.getElementById('chartCanvas');
    if (!hasChartCanvas) {
      initChart();
    } else {
      updateChart();
    }
  }
}

/**
 * Apply L2 book snapshot to state and schedule render.
 */
function applyBookSnapshot(book) {
  if (!book) return;
  setMarketBookSnapshot(book);
}

/**
 * Apply 24h change (and optional vol/OI/funding snapshot) for a coin and update
 * tab / open-watchlist display.
 */
function applyCoin24hChange(coin, changeOrSnapshot) {
  setAssetSnapshot(coin, changeOrSnapshot);
  updateFundingDisplay(coin);
  updateCoinTabChange(coin);
}

function sameCoinMembership(left = [], right = []) {
  if (left.length !== right.length) return false;
  const rightSet = new Set(right);
  for (let i = 0; i < left.length; i += 1) {
    if (!rightSet.has(left[i])) return false;
  }
  return true;
}

let lastRawGainers = [];
let lastRawLosers = [];

function reapplyMarketMovers() {
  applyMarketMovers(lastRawGainers, lastRawLosers);
}

subscribeHideList(reapplyMarketMovers);

/**
 * Apply ranked top gainers/losers to the topbar rows.
 * Ranking/order can change every poll; only membership changes should re-warm
 * trade/book subscriptions (same set, new order is a pure UI re-render).
 * Hidden tickers are excluded from populating the top movers.
 */
function applyMarketMovers(gainers = [], losers = []) {
  lastRawGainers = gainers;
  lastRawLosers = losers;
  const visibleGainers = gainers.filter((entry) => !isHideListed(entry?.coin));
  const visibleLosers = losers.filter((entry) => !isHideListed(entry?.coin));
  AppState.market.topGainers = visibleGainers;
  AppState.market.topLosers = visibleLosers;
  const nextTracked = Array.from(new Set(
    [...visibleGainers, ...visibleLosers].map((entry) => String(entry?.coin || '').trim()).filter(Boolean)
  ));
  const membershipChanged = !sameCoinMembership(AppState.trading.trackedCoins || [], nextTracked);
  AppState.trading.trackedCoins = nextTracked;
  renderMoverRows(visibleGainers, visibleLosers);
  if (membershipChanged) {
    document.dispatchEvent(new CustomEvent('pez:tracked-coins-changed'));
  }
}

export {
  applyResolvedPrice,
  applyExchangeLeverage,
  updateExchangeHtml,
  applyCandles,
  applyVwapResult,
  applyBookSnapshot,
  applyCoin24hChange,
  applyMarketMovers,
  reapplyMarketMovers,
};
