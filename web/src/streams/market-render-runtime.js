import { AppState } from '../state/store.js';
import { isLimitPreviewAutoTrackEnabled } from '../state/trading-runtime.js';
import { scheduleChartRender } from '../chart/chart-render.js';
import { renderOrderFlow } from '../render/trades.js';
import { renderDomLadder } from '../render/dom-ladder.js';
import { syncLimitAutoTrackState } from '../ui/ticket-actions.js';
import { scheduleFrame } from '../utils/frame.js';

let watchlistMetricsRenderPending = false;
let renderContext = 0;
let hudFlowPending = false;
let hudLadderPending = false;
let hudScheduled = false;
let hudFlowCoin = '';

function cancelPendingRenders() {
  renderContext++;
  watchlistMetricsRenderPending = false;
  hudFlowPending = false;
  hudLadderPending = false;
  hudScheduled = false;
}

function scheduleHudParts(coin, { flow = false, ladder = false } = {}) {
  if (flow) {
    if (coin !== AppState.trading.currentCoin) return;
    hudFlowPending = true;
    hudFlowCoin = coin;
  }
  if (ladder) hudLadderPending = true;
  if (hudScheduled) return;
  const ctx = renderContext;
  hudScheduled = true;
  scheduleFrame(() => {
    // Generation check first: a cancelled frame must not consume flags a
    // newer schedule already queued after cancelPendingRenders.
    if (ctx !== renderContext) return;
    hudScheduled = false;
    const wantFlow = hudFlowPending;
    const wantLadder = hudLadderPending;
    const flowCoin = hudFlowCoin;
    hudFlowPending = false;
    hudLadderPending = false;
    if (wantLadder) renderDomLadder();
    if (wantFlow && flowCoin === AppState.trading.currentCoin) renderOrderFlow();
  });
}

function scheduleActiveTradePanelsRender(coin) {
  scheduleHudParts(coin, { flow: true, ladder: true });
}

function scheduleLiveDomLadderRender() {
  scheduleHudParts(AppState.trading.currentCoin, { flow: true, ladder: true });
}

// Coalesce live price/flow patches onto the open watchlist dropdown. Mids and
// trade flow arrive many times per second; one rAF keeps the trigger columns
// fresh without rewriting the whole panel (and stealing search focus).
function scheduleWatchlistMetricsRender() {
  if (watchlistMetricsRenderPending) return;
  const dropdown = typeof document !== 'undefined' ? document.getElementById('coinDropdown') : null;
  if (!dropdown || dropdown.dataset.open !== 'true' || dropdown.dataset.category !== 'watchlist') {
    return;
  }
  const ctx = renderContext;
  watchlistMetricsRenderPending = true;
  scheduleFrame(async () => {
    if (ctx !== renderContext) return;
    watchlistMetricsRenderPending = false;
    try {
      const { refreshOpenWatchlistMetrics } = await import('../ui/controls.js');
      refreshOpenWatchlistMetrics();
    } catch {
      // Controls chunk may not be ready during early boot; next tick retries.
    }
  });
}

function refreshLimitPreviewTracking() {
  if (!isLimitPreviewAutoTrackEnabled()) return;
  if (AppState.trading.currentTimeframe !== '1m') return;
  if (AppState.trading.currentOrderType !== 'limit') return;
  if (syncLimitAutoTrackState({ requestChartRefresh: false, syncUi: true })) {
    scheduleChartRender();
  }
}

export {
  cancelPendingRenders,
  refreshLimitPreviewTracking,
  scheduleActiveTradePanelsRender,
  scheduleLiveDomLadderRender,
  scheduleWatchlistMetricsRender,
};
