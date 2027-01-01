/**
 * Market data handlers — state updates and renders for market channel messages.
 * Receives data from the backend-owned downstream stream.
 */

import {
  AppState,
  candleCache,
  candleProofCache,
  rvwapSourceCache,
  setCandleCacheEntry,
  setRvwapSourceCacheEntry,
} from '../state/store.js';
import { completeChartSession, getChartSession } from '../state/chart-session.js';
import { DEFAULT_TIMEFRAME } from '../chart/chart-history-requirements.js';
import { getWatchlist } from '../services/watchlist-store.js';
import { receiveDomProfile, refreshDomProfile, armDomProfileRefresh } from '../services/dom-profile-service.js';
import { setDomProfileError } from '../state/dom-profile.js';
import { getDesiredMarketSubscription, setDesiredMarketSubscription } from '../state/market-subscription-state.js';
import {
  applyFlowSnapshot,
  applyWhalePositionSnapshot,
  ensureCoinTradeBuckets,
  ingestMarketLiquidations,
  ingestTrades,
  isFlowSnapshotEligible,
  normalizeTradeBatch,
  syncActiveTradeStateSnapshot,
} from '../state/market-trades.js';
import { scheduleLiquidationsRender } from '../render/trades.js';
import { scheduleMispricingRender } from '../render/mispricing.js';
import { scheduleScannerRender } from '../render/scanner.js';
import { renderWhaleWalletFeed } from '../render/whale-wallets.js';
import { noteDomBookCoin } from '../render/dom-ladder.js';
import { ingestDomTrades } from '../state/dom-ladder-state.js';
import { ingestDomPressureTrades, observeDomBook } from '../state/dom-pressure.js';
import { ingestWhaleResponses, sampleWhaleResponses } from '../state/whale-response.js';
import { incrementBookVersion } from '../state/runtime-mirrors.js';
import { currentBucketOpenSeconds, isValidExchangeCandle, mergeCandle, nextBucketOpenSeconds } from '../state/market-candles.js';
import { candleRepairOutcome } from '../state/chart-candle-proof.js';
import { buildNormalizedBook, setMarketBookSnapshot, setMarketCandles } from '../state/market-state.js';
import { mergeLiveBook } from '../state/market-book.js';
import { createMarketSubscriptionController } from './market-subscription.js';
import { bufferLiveChartCandle, scheduleChartRender } from '../chart/chart-render.js';
import { bufferLiveRvwapSource } from '../chart/lightweight-chart.js';
import { updateSummary } from '../ui/ticket-actions.js';
import { resolveApiUrl } from '../services/api.js';
import { sleep } from '../services/api.js';
import { getStreamClientId } from './client-id.js';
import { postMarketSubscription } from './market-subscribe-client.js';
import {
  cancelPendingRenders,
  refreshLimitPreviewTracking,
  scheduleActiveTradePanelsRender,
  scheduleLiveDomLadderRender,
  scheduleWatchlistMetricsRender,
} from './market-render-runtime.js';
import {
  applyCurrentPrice,
  maybeInvalidateStaleLivePriceLine,
  updatePriceFromL2,
} from './market-price-runtime.js';
import { scheduleLegacyBotTradeUpdate } from '../services/runtime-compat.js';
import { recordApiResult, recordStreamEvent } from '../services/transport-metrics.js';
import { updateChartTitle } from '../ui/market-display.js';
import { getActiveCandleRequestToken } from '../state/trading-runtime.js';
import { noteMarketTick, setMarketUpstreamConnected } from '../state/connection-health.js';

const LIVE_PRICE_LINE_MAX_AGE_MS = 30000;
const MARKET_SUBSCRIBE_RETRY_DELAYS_MS = [250, 750];
const ACTIVE_CANDLE_REPAIR_DELAYS_MS = [1000, 2000, 5000, 10000];
// Bound once after the first dynamic import so live candles do not allocate a
// fresh Promise on every tick just to re-enter the CVD self-heal helper.
let ensureActiveCvdRefreshBound = null;
let ensureActiveCvdRefreshLoading = null;

function queueActiveCvdRefresh(coin, timeframe, candles) {
  if (typeof ensureActiveCvdRefreshBound === 'function') {
    ensureActiveCvdRefreshBound(coin, timeframe, candles);
    return;
  }
  if (!ensureActiveCvdRefreshLoading) {
    ensureActiveCvdRefreshLoading = Promise.resolve(import('../services/market-service.js'))
      .then((mod) => {
        ensureActiveCvdRefreshBound = mod.ensureActiveCvdRefresh || null;
        return ensureActiveCvdRefreshBound;
      })
      .catch(() => {
        ensureActiveCvdRefreshBound = null;
        return null;
      })
      .finally(() => {
        ensureActiveCvdRefreshLoading = null;
      });
  }
  ensureActiveCvdRefreshLoading.then((fn) => {
    if (typeof fn === 'function') fn(coin, timeframe, candles);
  });
}

const TIMEFRAME_SECONDS = {
  '1m': 60,
  '3m': 3 * 60,
  '5m': 5 * 60,
  '15m': 15 * 60,
  '30m': 30 * 60,
  '1h': 60 * 60,
  '2h': 2 * 60 * 60,
  '4h': 4 * 60 * 60,
  '8h': 8 * 60 * 60,
  '12h': 12 * 60 * 60,
  '1d': 24 * 60 * 60,
  '1w': 7 * 24 * 60 * 60,
  '1M': 30 * 24 * 60 * 60,
};

// bookVersion is owned solely by runtime-mirrors (single source of truth).
let marketSubscriptionGeneration = 0;
let subscribeAbort = null;
let subscriptionRetryTimer = null;
let subscriptionRetryAttempts = 0;
const SUBSCRIPTION_RETRY_DELAYS_MS = [1000, 2000, 5000, 10000];
const activeCandleRepairs = new Map();
const marketSubscriptionController = createMarketSubscriptionController();

function abortInFlightSubscribe() {
  try { subscribeAbort?.abort?.(); } catch {}
  subscribeAbort = null;
}

function normalizeCandleTime(time) {
  const numeric = Number(time || 0);
  if (!Number.isFinite(numeric) || numeric <= 0) return 0;
  if (numeric >= 100000000000) {
    return Math.floor(numeric / 1000);
  }
  return Math.floor(numeric);
}

function getExpectedIntervalSeconds(timeframe = DEFAULT_TIMEFRAME) {
  return TIMEFRAME_SECONDS[timeframe] || TIMEFRAME_SECONDS[DEFAULT_TIMEFRAME] || TIMEFRAME_SECONDS['4h'];
}

function shouldRecoverActiveCandleGap({ candle, timeframe, existingCandles } = {}) {
  if (!candle || !Array.isArray(existingCandles) || existingCandles.length === 0) return false;
  const incomingTime = normalizeCandleTime(candle.t);
  const previousTime = normalizeCandleTime(existingCandles[existingCandles.length - 1]?.t);
  if (!(incomingTime > 0) || !(previousTime > 0) || incomingTime <= previousTime) return false;
  // Jitter changes arrival time, never the exchange's bucket-open timestamp.
  // REST coverage distinguishes a missing traded bar from a sparse period.
  const expectedOpen = nextBucketOpenSeconds(previousTime, timeframe);
  return expectedOpen > 0 && incomingTime > expectedOpen;
}

// Resume/reconnect path: the gap check in handleCandle only runs when the next
// WS candle arrives, which on slow timeframes can be minutes away. This probes
// the cached tail directly so a reconnect backfills the chart immediately.
function recoverActiveCandlesIfStale(now = Date.now(), { forceAuthoritative = false } = {}) {
  const coin = AppState.trading.currentCoin;
  const timeframe = AppState.trading.currentTimeframe;
  if (!coin || !timeframe) return false;
  const candles = Array.isArray(AppState.market.candles) ? AppState.market.candles : [];
  if (candles.length === 0) return false;
  const lastTime = normalizeCandleTime(candles[candles.length - 1]?.t);
  if (!(lastTime > 0)) return false;
  const expectedInterval = getExpectedIntervalSeconds(timeframe);
  const gapThreshold = expectedInterval <= 60 ? 2.5 : 1.5;
  if (!forceAuthoritative && (now / 1000 - lastTime) <= expectedInterval * gapThreshold) return false;
  recordStreamEvent('candleResumeBackfills');
  requestActiveCandleRecovery(coin, timeframe, lastTime);
  return true;
}

// A newly-opened downstream socket has just rebuilt its subscription state.
// Do not wait 1.5 timeframes to repair an active 2h/4h/8h chart: if its last
// candle predates the current bucket, fetch immediately. A current in-progress
// bucket is still fresh even though it may have received no tick yet.
function recoverActiveCandlesAfterReconnect(now = Date.now()) {
  const coin = AppState.trading.currentCoin;
  const timeframe = AppState.trading.currentTimeframe;
  if (!coin || !timeframe) return false;
  const candles = Array.isArray(AppState.market.candles) ? AppState.market.candles : [];
  const lastTime = normalizeCandleTime(candles[candles.length - 1]?.t);
  const currentBucket = currentBucketOpenSeconds(timeframe, now);
  if (!(currentBucket > 0)) return false;
  if (lastTime >= currentBucket) return false;
  recordStreamEvent('candleReconnectBackfills');
  requestActiveCandleRecovery(coin, timeframe, lastTime);
  return true;
}

function clearActiveCandleRepair(cacheKey, state) {
  if (state?.timer) clearTimeout(state.timer);
  if (activeCandleRepairs.get(cacheKey) === state) activeCandleRepairs.delete(cacheKey);
  if (AppState.market.candleIntegrity.activeRepair?.key === cacheKey) {
    AppState.market.candleIntegrity.activeRepair = null;
  }
}

function scheduleActiveCandleRepair(cacheKey, state) {
  if (activeCandleRepairs.get(cacheKey) !== state || state.timer || state.inFlight) return;
  const delayIndex = Math.min(state.attempts, ACTIVE_CANDLE_REPAIR_DELAYS_MS.length - 1);
  const baseDelay = ACTIVE_CANDLE_REPAIR_DELAYS_MS[delayIndex];
  const delay = Math.max(250, Math.round(baseDelay * (0.9 + Math.random() * 0.2)));
  state.timer = setTimeout(() => {
    state.timer = null;
    runActiveCandleRepair(cacheKey, state);
  }, delay);
  if (typeof state.timer?.unref === 'function') state.timer.unref();
}

async function runActiveCandleRepair(cacheKey, state) {
  if (activeCandleRepairs.get(cacheKey) !== state || state.inFlight) return;
  if (AppState.trading.currentCoin !== state.coin || AppState.trading.currentTimeframe !== state.timeframe) {
    clearActiveCandleRepair(cacheKey, state);
    return;
  }
  state.inFlight = true;
  state.attempts += 1;
  const generationAtStart = state.generation;
  AppState.market.candleIntegrity.repairAttempts += 1;
  AppState.market.candleIntegrity.activeRepair = {
    key: cacheKey,
    fromTime: state.repairFromTime,
    attempts: state.attempts,
    startedAt: state.startedAt,
  };
  let repaired = null;
  try {
    const { fetchCandles } = await import('../services/chart-candle-service.js');
    repaired = await fetchCandles?.({
      coin: state.coin,
      timeframe: state.timeframe,
      requestToken: getActiveCandleRequestToken(),
      forceAuthoritative: true,
      repairFromTime: state.repairFromTime,
    });
  } catch (error) {
    console.warn('[market] active candle recovery failed:', error);
  } finally {
    state.inFlight = false;
  }

  if (activeCandleRepairs.get(cacheKey) !== state) return;
  if (AppState.trading.currentCoin !== state.coin || AppState.trading.currentTimeframe !== state.timeframe) {
    clearActiveCandleRepair(cacheKey, state);
    return;
  }
  const outcome = Array.isArray(repaired)
    ? candleRepairOutcome(candleProofCache.get(cacheKey), state.repairFromTime * 1000, state.startedAt)
    : 'pending';
  if (generationAtStart === state.generation && outcome !== 'pending') {
    AppState.market.candleIntegrity.lastRepairOutcome = { key: cacheKey, status: outcome, fromTime: state.repairFromTime };
    if (outcome === 'verified') AppState.market.candleIntegrity.repairSuccesses += 1;
    else AppState.market.candleIntegrity.unavailableRepairs += 1;
    clearActiveCandleRepair(cacheKey, state);
    return;
  }
  // A second jump may land while the first snapshot is in flight. Retry that
  // newer generation immediately; ordinary failures use bounded backoff.
  if (generationAtStart !== state.generation) {
    runActiveCandleRepair(cacheKey, state);
  } else {
    scheduleActiveCandleRepair(cacheKey, state);
  }
}

function requestActiveCandleRecovery(coin, timeframe, repairFromTime = 0) {
  repairFromTime ||= currentBucketOpenSeconds(timeframe);
  const cacheKey = `${coin}:${timeframe}`;
  let state = activeCandleRepairs.get(cacheKey);
  if (state) {
    state.repairFromTime = state.repairFromTime > 0
      ? Math.min(state.repairFromTime, repairFromTime || state.repairFromTime)
      : repairFromTime;
    state.generation += 1;
    state.startedAt = Date.now();
    return;
  }
  state = {
    coin,
    timeframe,
    repairFromTime,
    attempts: 0,
    generation: 1,
    inFlight: false,
    timer: null,
    startedAt: Date.now(),
  };
  activeCandleRepairs.set(cacheKey, state);
  AppState.market.candleIntegrity.detectedGaps += 1;
  runActiveCandleRepair(cacheKey, state);
}

function syncActiveTradeState(coin = AppState.trading.currentCoin, { requireCurrentEpoch = false } = {}) {
  ensureCoinTradeBuckets(AppState.market, coin);
  const useCachedFlow = !requireCurrentEpoch || isFlowSnapshotEligible(AppState.market, coin, {
    acceptedTradeCoins: AppState.connection.acceptedTradeCoins,
    marketEpoch: AppState.connection.marketEpoch,
    marketState: AppState.connection.marketState,
  });
  syncActiveTradeStateSnapshot(AppState.market, coin, { useCachedFlow });
}


function extractTradeCoin(message, data) {
  if (Array.isArray(data) && data.length > 0) {
    const first = data[0];
    if (first?.coin) return first.coin;
    if (first?.s) return first.s;
  }
  if (message?.coin) return message.coin;
  if (message?.data?.coin) return message.data.coin;
  if (message?.subscription?.coin) return message.subscription.coin;
  return '';
}

function applyBookSnapshot(book) {
  setMarketBookSnapshot(book);
}

function handleBook(data, kind = null) {
  if (!data || !data.levels) return;
  const messageCoin = data.coin || '';
  const incoming = buildNormalizedBook(data.levels, { limit: 50 });
  if (!incoming) return;
  const feedKind = kind || (data.time && data.levels[0].length <= 5 && data.levels[1].length <= 5 ? 'fast' : 'deep');
  const nextBook = mergeLiveBook(AppState.market, messageCoin || AppState.trading.currentCoin, incoming, {
    kind: feedKind, time: data.time || Date.now(),
  });
  if (!nextBook) return;
  observeDomBook(AppState.market, messageCoin || AppState.trading.currentCoin, nextBook, AppState.connection.marketEpoch);

  // Cache for every subscribed coin (active or background) so switching back
  // to a coin restores its book instantly instead of showing "Waiting for
  // book..." until the next live tick (mirrors ingestTrades).

  if (messageCoin && messageCoin !== AppState.trading.currentCoin) return;

  const coinSnapshot = AppState.trading.currentCoin;

  incrementBookVersion();
  applyBookSnapshot(nextBook);

  // Queue the live ladder before price consumers and preview/chart work.
  // The frame reads current state, so bursts paint the newest merged book.
  noteDomBookCoin(coinSnapshot);
  scheduleLiveDomLadderRender();

  const bestBid = AppState.market.book.bids[0]?.px || 0;
  const bestAsk = AppState.market.book.asks[0]?.px || 0;
  if (coinSnapshot === AppState.trading.currentCoin && bestBid > 0 && bestAsk > 0) {
    const mid = (bestBid + bestAsk) / 2;
    // Watchdog: book is ticking (preview lines are re-syncing) so the live line
    // should be moving too. If the entry is stale, drop it first so applyCurrentPrice
    // below recreates it on the current series instead of applying to an orphan.
    maybeInvalidateStaleLivePriceLine(LIVE_PRICE_LINE_MAX_AGE_MS);
    applyCurrentPrice(coinSnapshot, mid);
  }

  updatePriceFromL2();
  
  if (coinSnapshot !== AppState.trading.currentCoin) return;
  refreshLimitPreviewTracking();

}

function handleBbo(data) {
  if (!data?.bbo?.[0] || !data?.bbo?.[1]) return;
  handleBook({ coin: data.coin, time: data.time, levels: [[data.bbo[0]], [data.bbo[1]]] }, 'bbo');
}

function handleWhalePositions(data) {
  if (AppState.connection.marketState !== 'connected' || !AppState.connection.acceptedTradeCoins?.includes(data?.coin)) return;
  if (applyWhalePositionSnapshot(AppState.market, data.coin, data, { marketEpoch: AppState.connection.marketEpoch })) {
    scheduleScannerRender();
    renderWhaleWalletFeed();
  }
}

function handleTrades(data, messageCoin = '', annotations = {}) {
  try {
    if (!data || !Array.isArray(data)) return;
    const tradeCoin = messageCoin || extractTradeCoin(null, data) || AppState.trading.currentCoin;
    if (!tradeCoin) return;
 if (annotations.profile) receiveDomProfile(tradeCoin, annotations.profile);
    // Apply protocol metadata before normalization so this batch's dot/major
    // classification uses the same backend thresholds that produced _flow.
    const appliedFlow = applyFlowSnapshot(AppState.market, tradeCoin, annotations.flow, {
      marketEpoch: AppState.connection.marketEpoch,
    });
    // One parse + one dedupe for the whole batch; every cache consumes the
    // normalized entries (a resent batch normalizes to []).
    const normalized = normalizeTradeBatch(AppState.market, tradeCoin, data);
    ingestTrades(AppState.market, tradeCoin, normalized);
    ingestDomTrades(AppState.market, tradeCoin, normalized);
    ingestDomPressureTrades(AppState.market, tradeCoin, normalized, AppState.connection.marketEpoch);
    ingestWhaleResponses(AppState.market, tradeCoin, normalized);
    // Backend flow is cached per coin (every streamed coin feeds the scanner).

    if (tradeCoin === AppState.trading.currentCoin) {
      // A just-applied `_flow` is current-socket state. A missing or rejected
      // annotation must not copy an ineligible leftover cache onto the HUD.
      if (appliedFlow) {
        syncActiveTradeStateSnapshot(AppState.market, tradeCoin, { useCachedFlow: true });
      } else {
        syncActiveTradeState(tradeCoin, { requireCurrentEpoch: true });
      }

      const lastTrade = normalized[normalized.length - 1];
      if (lastTrade && Number.isFinite(lastTrade.px)) {
        const book = AppState.market.book;
        const bestBid = book?.bids?.[0]?.px || 0;
        const bestAsk = book?.asks?.[0]?.px || 0;
        if (bestBid > 0 && bestAsk > 0 && (lastTrade.px > bestAsk || lastTrade.px < bestBid)) {
          applyCurrentPrice(tradeCoin, lastTrade.px);
        }
      }
    }

    scheduleLegacyBotTradeUpdate(normalized);

    scheduleActiveTradePanelsRender(tradeCoin);
    // Watchlist Flow column tracks per-coin buy share from the same stream.
    scheduleWatchlistMetricsRender();
    // Market News is news-stream/poll owned (news-service). Do not re-render
    // the news panel from trade ticks — it only burns main-thread for ages.
  } catch(e) {
    console.error('Handle trades error:', e);
  }
}

// handleMarketLiquidations ingests the backend market-wide liquidation feed
// (channel `liquidations`, global across coins). The backend streams Bybit
// (+ QuickNode when configured) and broadcasts the normalized result here —
// buffer it and repaint the LIQS panel.
function handleMarketLiquidations(data) {
  try {
    if (!Array.isArray(data) || !data.length) return;
    ingestMarketLiquidations(AppState.market, data);
    scheduleLiquidationsRender();
    scheduleScannerRender();
    if (AppState.ui.liquidationClustersVisible === true) {
      const activeCoin = String(AppState.trading.currentCoin || '').toUpperCase();
      const hasActiveCoin = data.some((d) => String(d?.coin || '').toUpperCase() === activeCoin);
      if (hasActiveCoin) {
        scheduleChartRender();
      }
    }
  } catch (e) {
    console.error('Handle market liquidations error:', e);
  }
}

function handleCandle(data) {
  if (!data) return;

  const c = Array.isArray(data) ? data[0] : (data.candle || data);
  if (!c) return;

  const messageCoin = c.s || data.coin;
  const messageInterval = c.i || data.interval;
  if (messageCoin && messageCoin !== AppState.trading.currentCoin) return;

  if (!isValidExchangeCandle(c)) {
    AppState.market.candleIntegrity.validationFailures += 1;
    const existing = Array.isArray(AppState.market.candles) ? AppState.market.candles : [];
    requestActiveCandleRecovery(
      AppState.trading.currentCoin,
      messageInterval || AppState.trading.currentTimeframe,
      normalizeCandleTime(existing[existing.length - 1]?.t),
    );
    return;
  }

  let cachedCandles = null;
  let mergedCachedCandles = null;
  let rvwapCandles = null;
  let mergedRvwapCandles = null;
  if (messageInterval) {
    const cacheKey = `${AppState.trading.currentCoin}:${messageInterval}`;
    const cached = candleCache.get(cacheKey);
    if (Array.isArray(cached)) {
      cachedCandles = cached;
      const merged = mergeCandle({ existing: cached, incoming: c });
      mergedCachedCandles = merged;
      setCandleCacheEntry(cacheKey, merged);
    }
    const rvwapStatus = AppState.market.rvwapSource || {};
    if (
      messageInterval === '4h'
      && rvwapStatus.coin === AppState.trading.currentCoin
      && (rvwapStatus.status === 'loading' || rvwapStatus.status === 'ready')
    ) {
      rvwapCandles = rvwapSourceCache.get(AppState.trading.currentCoin) || [];
      const sourceMerged = rvwapCandles === cachedCandles
        ? mergedCachedCandles : mergeCandle({ existing: rvwapCandles, incoming: c });
      mergedRvwapCandles = sourceMerged;
      if (rvwapStatus.status === 'ready' && sourceMerged !== rvwapCandles) {
        const nextStatus = {
          ...rvwapStatus,
          tailUpdatedAt: Date.now(),
          count: sourceMerged.length,
          firstTime: normalizeCandleTime(sourceMerged[0]?.t) * 1000,
          lastTime: normalizeCandleTime(sourceMerged[sourceMerged.length - 1]?.t) * 1000,
        };
        setRvwapSourceCacheEntry(AppState.trading.currentCoin, sourceMerged, nextStatus);
        AppState.market.rvwapSource = nextStatus;
        bufferLiveRvwapSource({ coin: AppState.trading.currentCoin, candles: sourceMerged });
      } else if (rvwapStatus.status !== 'ready' && sourceMerged !== rvwapCandles) {
        // Stage the tick while the deep snapshot is in flight. commitRvwapSource
        // merges these rows after REST resolves so a late snapshot cannot roll
        // the current 4h bucket backward or discard a newly opened bucket.
        setRvwapSourceCacheEntry(AppState.trading.currentCoin, sourceMerged);
      }
    }
  }

  if (messageInterval && messageInterval !== AppState.trading.currentTimeframe) return;

  const existingCandles = Array.isArray(AppState.market.candles) ? AppState.market.candles : [];
  const session = getChartSession();
  if (existingCandles.length === 0 && session.status === 'loading'
    && session.coin === AppState.trading.currentCoin
    && session.timeframe === AppState.trading.currentTimeframe) {
    // Subscription can beat the initial REST snapshot. Stage ticks in the
    // cache (merged at REST commit), keeping first paint owned by full history.
    // Quotes and the ticket remain live while the chart is loading.
    const cacheKey = `${AppState.trading.currentCoin}:${AppState.trading.currentTimeframe}`;
    if (mergedCachedCandles) {
      if (mergedCachedCandles === cachedCandles) return;
    } else {
      const cached = candleCache.get(cacheKey);
      const staged = mergeCandle({ existing: cached, incoming: c });
      if (staged === cached) return;
      setCandleCacheEntry(cacheKey, staged);
    }
    const lastClose = parseFloat(c.c);
    if (lastClose) applyCurrentPrice(AppState.trading.currentCoin, lastClose);
    refreshLimitPreviewTracking();
    return;
  }
  if (shouldRecoverActiveCandleGap({
    candle: c,
    timeframe: AppState.trading.currentTimeframe,
    existingCandles,
  })) {
    requestActiveCandleRecovery(
      AppState.trading.currentCoin,
      AppState.trading.currentTimeframe,
      normalizeCandleTime(existingCandles[existingCandles.length - 1]?.t),
    );
  }

  // REST adoption often shares one array between the chart and caches. Reuse
  // that exact merge; independently enriched histories still merge separately.
  const nextCandles = existingCandles === cachedCandles ? mergedCachedCandles
    : existingCandles === rvwapCandles ? mergedRvwapCandles
      : mergeCandle({ existing: existingCandles, incoming: c });
  // The merge's identity return rejects older buckets/lower trade counts.
  // Such ticks cannot repaint the chart or manufacture a fresh old quote.
  if (nextCandles === existingCandles) return;
  setMarketCandles(nextCandles);
  // Re-evaluate completed fallback rows on every bucket transition. The
  // service import stays dynamic (and bound once) to avoid a market-service ↔
  // market-ws module cycle; subsequent candles reuse the bound helper.
  queueActiveCvdRefresh(
    AppState.trading.currentCoin,
    AppState.trading.currentTimeframe,
    nextCandles,
  );
  if (nextCandles.length > 0) {
    completeChartSession({
      coin: AppState.trading.currentCoin,
      timeframe: AppState.trading.currentTimeframe,
    });
  }

  // Drive the chart with the canonical merged exchange payload. Mid/mark is a
  // separate live price line and never mutates Hyperliquid OHLC.
  const mergedCandle = nextCandles.length > 0 ? nextCandles[nextCandles.length - 1] : c;
  bufferLiveChartCandle({
    candle: mergedCandle,
    candles: nextCandles,
    timeframe: AppState.trading.currentTimeframe,
  });
  // Re-apply the same price to both the native live line and the display-only
  // forming candle after the authoritative update has reconciled the series.
  const lastClose = parseFloat(c.c);
  if (lastClose) {
    applyCurrentPrice(AppState.trading.currentCoin, lastClose);
  }

  refreshLimitPreviewTracking();
  // Candle ticks do not change Market News content; skip radar schedule.
}

function handleMids(data) {
  if (!data || !data.mids) return;

  const snapshot = data.snapshot === true;
  if (!snapshot) {
    noteMarketTick();
    setMarketUpstreamConnected(true);
  }
  Object.assign(AppState.market.allMids, data.mids);
  if (!AppState.market.lastPriceUpdateAt) AppState.market.lastPriceUpdateAt = {};
  const now = Date.now();
  if (!snapshot) {
    Object.keys(data.mids).forEach((coin) => {
      const mid = parseFloat(data.mids[coin]);
      if (Number.isFinite(mid) && mid > 0) {
        AppState.market.lastPriceUpdateAt[coin] = now;
      }
    });
  }
  sampleWhaleResponses(AppState.market, AppState.market.allMids, AppState.market.lastPriceUpdateAt, now);
  if (AppState.market.stockMispricing?.length) {
    scheduleMispricingRender();
  }
  if (AppState.ui.scannerPanelVisible) {
    scheduleScannerRender();
  }
  // Keep open-watchlist price cells live with the mid stream.
  scheduleWatchlistMetricsRender();

  const currentCoin = AppState.trading.currentCoin;
  if (data.mids[currentCoin]) {
    const price = parseFloat(data.mids[currentCoin]);
    applyCurrentPrice(currentCoin, price);
    refreshLimitPreviewTracking();
    scheduleLiveDomLadderRender();
  } else {
    // If current coin doesn't have a mid price, use L2 book (matches backup)
    updatePriceFromL2({
      onSummaryUpdate: updateSummary,
      onRefreshLimitPreviewTracking: refreshLimitPreviewTracking,
    });
  }

  updateChartTitle(currentCoin);
  // Mids are high-frequency. Market News only needs news/poll/coin-switch
  // updates — not a re-collect of the tape on every mid batch.
}

function resetMarketSubscriptions() {
  if (subscriptionRetryTimer) clearTimeout(subscriptionRetryTimer);
  subscriptionRetryTimer = null;
  subscriptionRetryAttempts = 0;
  abortInFlightSubscribe();
  marketSubscriptionGeneration++;
  marketSubscriptionController.reset();
}

// Starts a new downstream market-socket epoch. Per-coin cache values are kept
// for efficient rehydration, but none can be displayed as proven current until
// this epoch accepts and snapshots the coin.
function beginMarketStreamEpoch() {
  AppState.market.domPressureCache?.clear();
  AppState.connection.marketEpoch = Math.max(0, Number(AppState.connection.marketEpoch) || 0) + 1;
  AppState.connection.marketSessionId = globalThis.crypto?.randomUUID?.()
    || `market-${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
  AppState.connection.acceptedTradeCoins = [];
  AppState.connection.droppedTradeCoins = [];
  resetMarketSubscriptions();
  cancelPendingRenders();
  const activeCoin = AppState.trading.currentCoin;
  if (activeCoin) {
    syncActiveTradeState(activeCoin, { requireCurrentEpoch: true });
    scheduleActiveTradePanelsRender(activeCoin);
  }
  return AppState.connection.marketEpoch;
}

async function subscribeMarket(coin, interval, tradeCoins) {
  // When coin is omitted, reuse stored intent (reconnect / background refresh).
  // When coin is provided without tradeCoins, rebuild the warm set from
  // active+watchlist+recent — never treat a missing list as "active only".
  // (Defaulting tradeCoins to [] was a footgun that collapsed background books.)
  // Non-string first args (e.g. an overrides object) must not stringify to
  // "[object Object]" and replace the active coin.
  const desiredSubscription = typeof coin !== 'string'
    ? getDesiredMarketSubscription()
    : setDesiredMarketSubscription(
      tradeCoins === undefined
        ? { coin, interval }
        : { coin, interval, tradeCoins },
    );
  const clientId = getStreamClientId();
  const normalizedTradeCoins = Array.from(desiredSubscription.tradeCoins || []).filter(Boolean);
  const normalizedIndicatorIntervals = Array.from(desiredSubscription.indicatorIntervals || []).filter(Boolean);
  const activeCoin = desiredSubscription.coin || '';
  const activeInterval = desiredSubscription.interval || '';
 const profileCoins = [...new Set([activeCoin, ...getWatchlist()])].filter(value => normalizedTradeCoins.includes(value)).slice(0, 50);

  if (!activeCoin || !activeInterval) return false;

  const subscriptionKey = marketSubscriptionController.buildSubscriptionKey({
    clientId,
    coin: activeCoin,
    interval: activeInterval,
    tradeCoins: normalizedTradeCoins,
    indicatorIntervals: normalizedIndicatorIntervals,
 profileCoins,
  });

  if (!marketSubscriptionController.shouldSubscribe(subscriptionKey)) return;
  if (subscriptionRetryTimer) clearTimeout(subscriptionRetryTimer);
  subscriptionRetryTimer = null;
  abortInFlightSubscribe();
  marketSubscriptionController.begin(subscriptionKey);
  const requestGeneration = ++marketSubscriptionGeneration;
  const requestEpoch = Math.max(0, Number(AppState.connection.marketEpoch) || 0);
  const controller = typeof AbortController === 'function' ? new AbortController() : null;
  subscribeAbort = controller;

  try {
    const result = await postMarketSubscription({
      payload: {
        clientId,
        ...(AppState.connection.marketSessionId ? {
          sessionId: AppState.connection.marketSessionId,
          generation: requestGeneration,
        } : {}),
        coin: activeCoin,
        interval: activeInterval,
        tradeCoins: normalizedTradeCoins,
        indicatorIntervals: normalizedIndicatorIntervals,
 profileCoins,
      },
      retryDelaysMs: MARKET_SUBSCRIBE_RETRY_DELAYS_MS,
      resolveApiUrl,
      recordApiResult,
      sleep,
      signal: controller?.signal,
    });
    if (requestGeneration !== marketSubscriptionGeneration
      || requestEpoch !== Math.max(0, Number(AppState.connection.marketEpoch) || 0)) {
      return false;
    }
    const accepted = Array.isArray(result?.acceptedTradeCoins)
      ? result.acceptedTradeCoins.filter(Boolean)
      : normalizedTradeCoins;
    const dropped = Array.isArray(result?.droppedTradeCoins)
      ? result.droppedTradeCoins.filter(Boolean)
      : [];
    AppState.connection.acceptedTradeCoins = accepted;
    AppState.connection.droppedTradeCoins = dropped;
 if (result?.profile) receiveDomProfile(activeCoin, result.profile);
 if (result?.profileError) setDomProfileError(AppState.market, activeCoin, result.profileError);
 if (!result?.profileError) refreshDomProfile(activeCoin);
 armDomProfileRefresh();
    Object.entries(result?.flowSnapshots || {}).forEach(([snapshotCoin, flow]) => {
      if (snapshotCoin && flow) applyFlowSnapshot(AppState.market, snapshotCoin, flow, {
        marketEpoch: requestEpoch,
      });
    });
    if (activeCoin === AppState.trading.currentCoin) {
      syncActiveTradeState(activeCoin, { requireCurrentEpoch: true });
      scheduleActiveTradePanelsRender(activeCoin);
    }
    marketSubscriptionController.commit(subscriptionKey);
    subscriptionRetryAttempts = 0;
    if (subscribeAbort === controller) subscribeAbort = null;
    return result;
  } catch (e) {
    if (subscribeAbort === controller) subscribeAbort = null;
    if (requestGeneration !== marketSubscriptionGeneration || e?.name === 'AbortError') return false;
    marketSubscriptionController.fail(subscriptionKey);
    console.warn('[market] subscribeMarket error:', e);
    // Heartbeats and global mids can keep a socket alive even when its POST
    // exhausted the short retry ladder. Retry current intent independently.
    if (AppState.connection.marketState === 'connected' && !subscriptionRetryTimer) {
      const delay = SUBSCRIPTION_RETRY_DELAYS_MS[Math.min(subscriptionRetryAttempts++, SUBSCRIPTION_RETRY_DELAYS_MS.length - 1)];
      subscriptionRetryTimer = setTimeout(() => {
        subscriptionRetryTimer = null;
        if (requestGeneration !== marketSubscriptionGeneration
          || requestEpoch !== Number(AppState.connection.marketEpoch || 0)
          || AppState.connection.marketState !== 'connected') return;
        subscribeMarket();
      }, delay);
      subscriptionRetryTimer?.unref?.();
    }
    return false;
  }
}

export {
  cancelPendingRenders,
  syncActiveTradeState,
  handleBook,
  handleBbo,
  handleTrades,
  handleWhalePositions,
  handleMarketLiquidations,
  handleCandle,
  handleMids,
  updatePriceFromL2,
  subscribeMarket,
  resetMarketSubscriptions,
  beginMarketStreamEpoch,
  recoverActiveCandlesIfStale,
  recoverActiveCandlesAfterReconnect,
};
