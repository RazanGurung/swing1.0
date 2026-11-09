/**
 * Trading Service - Order placement, scale orders, smart signals, wall detection
 */

import { apiPost } from './api.js';
import { notifySuccess } from './action-feedback.js';
import { applyBulkCancelSuccess, buildCancelsFromOrders, bulkCancelOrders } from './order-cancel.js';
import { applyClosePositionSuccess, markPendingPositionClose } from './position-close.js';
import { requireKey } from './wallet-service.js';
import { evaluateOrderRisk } from './risk-engine.js';
import { AppState, suppressPositionCoin, clearCoinSuppressions, getOrderPending, setOrderPending, getOrderDebounceUntil, setOrderDebounceUntil, ORDER_DEBOUNCE_MS } from '../state/store.js';
import {
  getAccountState as getCanonicalAccountState,
  getOpenOrders as getCanonicalOpenOrders,
  markRecentOrderPlacement,
  registerLockedOpenOrder,
} from '../state/account-state.js';
import { getWalletAddress } from '../state/account-selectors.js';
import { getAllMids, getPriceAgeMs } from '../state/market-selectors.js';
import { getCurrentCoin, getCurrentOrderType, getCurrentPrice, getCurrentSide } from '../state/trading-selectors.js';
import { showToast } from '../ui/toast.js';
import { asyncPrompt, confirmAction } from '../ui/async-prompt.js';
import { fmtPrice } from '../utils/format.js';
import {
  submitOrderWithRetry,
  extractAcceptedOrderLocks,
  parseOrderConfirmation,
  formatApiError,
  getPartialFillShortfall,
  formatPartialFillShortfallMessage,
  getClosePositionResidual,
  formatClosePositionResidualMessage,
  isTransientLimitFailure,
} from './trading-service-order-api.js';
import { getTicketSource } from './trading-service-helpers.js';
import { roundPriceToTick } from './trading-service-helpers.js';
import { isBuilderPerpCoin } from '../utils/helpers.js';
import { isTradingAllowed } from '../state/connection-health.js';
import { placeTwapOrder } from './trading-service-twap.js';
import { clearScalePreview, hasScalePreview, placeScaleOrder as placeScaleOrderImpl, resetScalePreview, scalePreviewOrders } from './trading-service-scale.js';
import { setLimitPreviewAutoTrack } from '../state/trading-runtime.js';
import { getManagedExchangePrivateKey } from './exchange-auth.js';
import { syncLocalTradingVisualState } from './trading-visual-sync.js';
import { captureAccountSession, isCurrentAccountSession } from '../state/account-session.js';

const getAccountState = () => getCanonicalAccountState();
const getOpenOrders = () => getCanonicalOpenOrders();

const MARKET_PRICE_STALE_MS = 15000;

export function positionTriggerSizing(sizeCoin, triggerPx) {
  const exactSize = Number(sizeCoin);
  const price = Number(triggerPx);
  return {
    sz: exactSize * price,
    szCoin: exactSize,
  };
}

function getCoinPriceAgeMs(coin) {
  return getPriceAgeMs(coin);
}

function resolveOrderTicketInput(input = {}) {
  return {
    sizeUsd: Number.isFinite(Number(input.sizeUsd)) ? Number(input.sizeUsd) : 0,
    rawLimitPrice: Number.isFinite(Number(input.rawLimitPrice)) ? Number(input.rawLimitPrice) : 0,
    tpPct: input.tpPct === null
      ? null
      : (Number.isFinite(Number(input.tpPct)) ? Number(input.tpPct) : null),
    slPct: input.slPct === null
      ? null
      : (Number.isFinite(Number(input.slPct)) ? Number(input.slPct) : null),
    selectedPlaybook: typeof input.selectedPlaybook === 'string' && input.selectedPlaybook
      ? input.selectedPlaybook
      : 'Manual',
    reduceOnly: !!input.reduceOnly,
    submitButtonEl: input.submitButtonEl ?? null,
    syncSizeUsd: typeof input.syncSizeUsd === 'function' ? input.syncSizeUsd : null,
  };
}

async function submitClosePositionRequest({ coin, fraction, positionSzi }) {
  return apiPost('/api/close-position', {
    privateKey: getManagedExchangePrivateKey(),
    address: getWalletAddress(),
    coin,
    fraction,
    positionSize: Math.abs(positionSzi),
    positionSzi,
    mainnet: true,
  });
}

export async function placeScaleOrder() {
  return placeScaleOrderImpl({
    orderDebounceUntilRef: {
      get value() {
        return getOrderDebounceUntil();
      },
      set value(next) {
        setOrderDebounceUntil(next);
      },
    },
    orderDebounceMs: ORDER_DEBOUNCE_MS,
  });
}

/**
 * Place a single order
 */
export async function placeOrder(orderTicketInput = {}, {
  onAccepted = null,
  onSizeAdjusted = null,
} = {}) {
  if (getCurrentOrderType() === 'scale') {
    return placeScaleOrder();
  }

  // Safety check - clear scale preview if not in scale mode
  if (getCurrentOrderType() !== 'scale' && hasScalePreview()) {
    clearScalePreview();
    resetScalePreview();
  }

  // Debounce
  const now = Date.now();
  if (now < getOrderDebounceUntil()) {
    showToast('Please wait...', false);
    return;
  }
  
  if (getOrderPending()) {
    showToast('Order pending...', false);
    return;
  }
  
  setOrderDebounceUntil(now + ORDER_DEBOUNCE_MS);
  setOrderPending(true);

  if (!requireKey()) {
    setOrderPending(false);
    return;
  }

  const {
    sizeUsd,
    rawLimitPrice,
    tpPct,
    slPct,
    selectedPlaybook,
    submitButtonEl,
    syncSizeUsd,
    reduceOnly: requestedReduceOnly,
  } = resolveOrderTicketInput(orderTicketInput);
  
  if (!sizeUsd || sizeUsd <= 0) {
    showToast('Error: Enter order size', true);
    setOrderPending(false);
    return;
  }

  const currentCoin = getCurrentCoin();
  const currentSide = getCurrentSide();
  const currentOrderType = getCurrentOrderType();
  const isBuilder = isBuilderPerpCoin(currentCoin);
  const priceAgeMs = getCoinPriceAgeMs(currentCoin);

  if (!isTradingAllowed() || (['market', 'twap'].includes(currentOrderType) && priceAgeMs > MARKET_PRICE_STALE_MS)) {
    showToast(`Price feed stale for ${currentCoin}. Wait for a live update before trading.`, true);
    setOrderPending(false);
    return;
  }

  if (isBuilder && !getCurrentPrice() && !getAllMids()[currentCoin]) {
    showToast('Waiting for price feed...', true);
    setOrderPending(false);
    return;
  }

  if (isBuilder && currentOrderType === 'market' && !getCurrentPrice()) {
    showToast('Using cached price...', false);
  }

  // Get and validate price
  let limitPx = null;
  if (!['market', 'twap'].includes(currentOrderType)) {
    if (!Number.isFinite(rawLimitPrice) || rawLimitPrice <= 0) {
      showToast('Error: Enter a valid positive limit price', true);
      setOrderPending(false);
      return;
    }
    if (rawLimitPrice > 0) {
      limitPx = roundPriceToTick(rawLimitPrice, currentCoin);
      if (limitPx <= 0 || !isFinite(limitPx)) {
        showToast('Error: Invalid price after rounding', true);
        setOrderPending(false);
        return;
      }
    }
  }

  const px = limitPx || getCurrentPrice();
  const orderSource = getTicketSource({
    coin: currentCoin,
    side: currentSide,
    orderType: currentOrderType,
    playbook: selectedPlaybook,
    sizeUsd,
    limitPx: limitPx || 0,
    tpPct,
    slPct,
  });
  const currentPlaybook = orderSource === 'signal' ? selectedPlaybook : 'Manual';
  
  if (!Number.isFinite(px) || px <= 0) {
    showToast('Error: No price available', true);
    setOrderPending(false);
    return;
  }

  let effectiveSizeUsd = sizeUsd;
  let reduceOnly = false;
  {
    const riskDecision = evaluateOrderRisk({
      coin: currentCoin,
      side: currentSide,
      sizeUsd,
      playbook: currentPlaybook,
      source: orderSource,
      price: px,
      reduceOnly: requestedReduceOnly,
    });

    if (!riskDecision.allowed) {
      showToast(riskDecision.message, true);
      setOrderPending(false);
      return;
    }

    if (riskDecision.cappedSizeUsd > 0 && riskDecision.cappedSizeUsd < sizeUsd) {
      effectiveSizeUsd = riskDecision.cappedSizeUsd;
      syncSizeUsd?.(effectiveSizeUsd, { onChange: onSizeAdjusted });
      showToast(riskDecision.message, false);
    }
    reduceOnly = !!riskDecision.reduceOnly;
  }

  if (currentOrderType === 'twap') {
    try {
      await placeTwapOrder(effectiveSizeUsd, { reduceOnly });
    } finally {
      setOrderPending(false);
    }
    return;
  }
  
  if (tpPct && (tpPct <= 0 || tpPct > 1000 || (currentSide === 'sell' && tpPct >= 100))) {
    showToast('Error: TP must be 0-1000%', true);
    setOrderPending(false);
    return;
  }
  
  if (slPct && (slPct <= 0 || slPct > 100 || (currentSide === 'buy' && slPct >= 100))) {
    showToast('Error: SL must be 0-100%', true);
    setOrderPending(false);
    return;
  }

  const sz = effectiveSizeUsd;

  const btn = submitButtonEl || null;
  const origText = btn?.textContent || 'Place Order';
  if (btn) {
    btn.disabled = true;
    btn.textContent = 'Sending...';
  }
  const t0 = performance.now();
  const requestWalletAddress = getWalletAddress();
  const requestSession = captureAccountSession();

  try {
    const orderData = {
      privateKey: getManagedExchangePrivateKey(),
      coin: currentCoin,
      orderType: currentOrderType,
      isBuy: currentSide === 'buy',
      sz: sz,
      szCoin: limitPx > 0 ? sz / limitPx : 0,
      limitPx: limitPx || 0,
      reduceOnly,
      mainnet: true,
      tpPct: tpPct || 0,
      slPct: slPct || 0,
    };

      const { response, confirmation } = await submitOrderWithRetry(orderData, {
        allowRetry: currentOrderType === 'limit',
      });
      const ms = Math.round(performance.now() - t0);

    if (!isCurrentAccountSession(requestSession) || getWalletAddress() !== requestWalletAddress) {
      showToast(confirmation.accepted
        ? 'Order accepted for the previous account. Select that account to reconcile.'
        : 'Order response belongs to the previous account. Select that account to reconcile.', !confirmation.accepted);
    } else if (confirmation.accepted) {
      markRecentOrderPlacement();
      clearCoinSuppressions(currentCoin);
      if (currentOrderType === 'limit') {
        const [lockedOrder] = extractAcceptedOrderLocks(response, [orderData]);
        if (lockedOrder) {
          registerLockedOpenOrder(lockedOrder);
          syncLocalTradingVisualState();
        }
      }
      const filled = confirmation.accepted ? confirmation.filled : null;
      if (filled) {
        const szVal = filled.totalSz || '?';
        const pxVal = filled.avgPx || '?';
        notifySuccess(`✓ ${currentSide.toUpperCase()} ${currentCoin} ${szVal} @ $${pxVal} — ${ms}ms`, { refreshAccount: true });
        // A limit order's unfilled remainder rests on the book; a market
        // order's is cancelled (IoC), so only market shortfalls need a flag.
        const shortfall = currentOrderType === 'market' ? getPartialFillShortfall(filled, sz) : null;
        if (shortfall) {
          showToast(formatPartialFillShortfallMessage(shortfall), true);
        }
      } else {
        notifySuccess(`✓ Order placed — ${ms}ms`, { refreshAccount: true });
      }
      if (!filled && (tpPct || slPct)) {
        showToast('Protection queued on backend and will attach after fill.', false);
      }
      const sameTicket = getCurrentCoin() === currentCoin && getCurrentSide() === currentSide && getCurrentOrderType() === currentOrderType;
      if (sameTicket) setLimitPreviewAutoTrack(true);
      if (sameTicket && AppState.trading) {
        AppState.trading.lastDeployedPlan = null;
      }
      if (sameTicket) onAccepted?.({
        coin: currentCoin,
        side: currentSide,
        orderType: currentOrderType,
        response,
        confirmation,
      });
    } else {
      const errMsg = confirmation.error || 'Order failed';
      showToast('Order failed: ' + errMsg, true);
    }
  } catch(e) {
    console.error('[OrderSubmit] failed', {
      coin: currentCoin,
      side: currentSide,
      orderType: currentOrderType,
      playbook: currentPlaybook,
      error: e,
      status: e?.status,
      url: e?.url,
      body: e?.body,
    });
    showToast(formatApiError('Order submit failed', e), true);
  } finally {
    setOrderPending(false);
  }

  if (btn) {
    btn.disabled = false;
    btn.textContent = origText;
  }
}

/**
 * Cancel order by OID
 */
export async function cancelOid(coin, oid) {
  if (!requireKey()) return;
  if (!oid) {
    showToast('Error: Order ID required', true);
    return;
  }
  
  const session = captureAccountSession();
  try {
    const d = await apiPost('/api/cancel-order', { privateKey: getManagedExchangePrivateKey(), coin, oid, mainnet: true });
    if (!isCurrentAccountSession(session)) {
      showToast(`Cancel response for ${coin} belongs to the previous account. Select that account to reconcile.`, false);
      return;
    }
    if (d.status === 'ok') {
      applyBulkCancelSuccess([{ coin, oid }]);
      showToast(`✓ ${coin} order cancelled`, false);
    } else {
      showToast('Cancel failed: ' + (d.error || 'Unknown error'), true);
    }
  } catch(e) {
    console.error('[cancelOid] failed', JSON.stringify({
      coin, oid,
      status: e?.status,
      rawMessage: e?.rawMessage,
      body: e?.body,
      message: e?.message,
    }));
    showToast('Error: Cancel failed', true);
  }
}

/**
 * Cancel all orders
 */
export async function cancelAllOrders(btnEl = null) {
  if (!requireKey()) return;
  if (!confirmAction('Cancel all open orders?')) return;

  const btn = btnEl || document.activeElement;
  if (btn) {
    btn.disabled = true;
    btn.textContent = 'Canceling...';
  }

  const openOrders = getOpenOrders();
  if (!openOrders || !openOrders.length) {
    showToast('No open orders to cancel', false);
    if (btn) {
      btn.disabled = false;
      btn.textContent = 'CANCEL';
    }
    return;
  }

  const cancels = buildCancelsFromOrders(openOrders);
  const session = captureAccountSession();

  try {
    const d = await bulkCancelOrders({
      privateKey: getManagedExchangePrivateKey(),
      cancels,
      mainnet: true,
    });
    if (!isCurrentAccountSession(session)) {
      showToast('Cancel response belongs to the previous account. Select that account to reconcile.', false);
      return;
    }
    
    if (d.status === 'ok') {
      notifySuccess(`✓ ${d.cancelled || cancels.length} orders cancelled`, { refreshAccount: true });
    } else if (d.status === 'partial') {
      showToast(`Partial cancel: ${d.cancelled}/${cancels.length} cancelled — ${d.error || 'some orders were not cancelled'}`, true);
    } else {
      showToast('Cancel failed: ' + (d.error || 'Unknown'), true);
    }
  } catch(e) {
    showToast('Error: ' + e.message, true);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = 'CANCEL';
    }
  }
}

/**
 * Close position
 */
export async function closePosition(coin, fraction = 1.0, evtOrPositionSize, maybePositionSize = 0) {
  if (!requireKey()) return;
  const session = captureAccountSession();

  let btn = null;
  let positionSize = 0;
  if (typeof evtOrPositionSize === 'number') {
    positionSize = evtOrPositionSize;
    btn = maybePositionSize?.target || (maybePositionSize?.tagName ? maybePositionSize : null);
  } else {
    btn = evtOrPositionSize?.target || (evtOrPositionSize?.tagName ? evtOrPositionSize : null);
    positionSize = typeof maybePositionSize === 'number' ? maybePositionSize : 0;
  }
  const origText = btn?.textContent || (fraction === 1.0 ? 'Close' : (fraction*100) + '%');
  if (btn) {
    btn.disabled = true;
    btn.textContent = fraction === 1.0 ? 'Closing...' : (fraction*100) + '%...';
  }

  // positionSize passed directly from button render (sz in coin units)
  // Fall back to accountState lookup if not provided
  if (!positionSize) {
    const accountState = getAccountState();
    const positions = accountState?.assetPositions || [];
    const pos = positions.find(p => p.position.coin === coin);
    positionSize = pos ? parseFloat(pos.position.szi) : 0;
  }

  try {
    if (fraction === 1.0) {
      suppressPositionCoin(coin);
      markPendingPositionClose(coin);
    }

    const d = await submitClosePositionRequest({
      coin,
      fraction,
      positionSzi: positionSize,
    });
    if (!isCurrentAccountSession(session)) {
      showToast(`Close response for ${coin} belongs to the previous account. Select that account to reconcile.`, false);
      return;
    }
    if (d.status === 'ok') {
      const residual = getClosePositionResidual(d);
      if (fraction === 1.0 && !residual) {
        applyClosePositionSuccess({ coin, fraction });
      }
      if (btn && (fraction !== 1.0 || residual)) {
        btn.disabled = false;
        btn.textContent = origText;
      }
      if (residual) {
        clearCoinSuppressions(coin);
        delete AppState.account.pendingHip3CloseUntilByCoin?.[coin];
        showToast(formatClosePositionResidualMessage(coin, residual), true);
        notifySuccess('', { refreshAccount: true, refreshChart: true });
      } else {
        notifySuccess(`✓ ${coin} ${fraction * 100}% closed`, { refreshAccount: true, refreshChart: true });
      }
    } else {
      clearCoinSuppressions(coin);
      delete AppState.account.pendingHip3CloseUntilByCoin?.[coin];
      showToast('Close failed: ' + (d.error || 'Unknown error'), true);
      notifySuccess('', { refreshAccount: true, refreshChart: true });
      if (btn) {
        btn.disabled = false;
        btn.textContent = origText;
      }
    }
  } catch(e) {
    if (!isCurrentAccountSession(session)) return;
    clearCoinSuppressions(coin);
    delete AppState.account.pendingHip3CloseUntilByCoin?.[coin];
    showToast('Error: ' + e.message, true);
    notifySuccess('', { refreshAccount: true, refreshChart: true });
    if (btn) {
      btn.disabled = false;
      btn.textContent = origText;
    }
  }
}

export async function closeAllPositions(btnEl = null) {
  if (!requireKey()) return;
  if (!confirmAction('Close all open positions at market?')) return;

  const accountState = getAccountState();
  const session = captureAccountSession();
  const positions = (accountState?.assetPositions || [])
    .filter((wrapper) => Math.abs(parseFloat(wrapper?.position?.szi)) > 0);

  if (!positions.length) {
    showToast('Error: No open positions', true);
    return;
  }

  const btn = btnEl || document.activeElement;
  const origText = btn?.textContent || 'CLOSE';
  if (btn) {
    btn.disabled = true;
    btn.textContent = 'Closing...';
  }

  try {
    const results = await Promise.all(positions.map(async (wrapper) => {
      const coin = wrapper?.position?.coin;
      const positionSzi = parseFloat(wrapper?.position?.szi);
      if (!coin || !(Math.abs(positionSzi) > 0)) return { success: false, coin: coin || '' };

      suppressPositionCoin(coin);
      markPendingPositionClose(coin);

      try {
        const response = await submitClosePositionRequest({
          coin,
          fraction: 1.0,
          positionSzi,
        });
        if (!isCurrentAccountSession(session)) return { success: false, coin };
        if (response?.status === 'ok') {
          const residual = getClosePositionResidual(response);
          if (residual) {
            clearCoinSuppressions(coin);
            delete AppState.account.pendingHip3CloseUntilByCoin?.[coin];
          } else {
            applyClosePositionSuccess({ coin, fraction: 1.0 });
          }
          return { success: true, coin, partial: Boolean(residual), residual };
        }
        clearCoinSuppressions(coin);
        delete AppState.account.pendingHip3CloseUntilByCoin?.[coin];
        return { success: false, coin };
      } catch {
        if (isCurrentAccountSession(session)) {
          clearCoinSuppressions(coin);
          delete AppState.account.pendingHip3CloseUntilByCoin?.[coin];
        }
        return { success: false, coin };
      }
    }));
    if (!isCurrentAccountSession(session)) {
      showToast('Close responses belong to the previous account. Select that account to reconcile.', false);
      return;
    }

    const closed = results.filter((result) => result.success).length;
    const failedCoins = results
      .filter((result) => !result.success && result.coin)
      .map((result) => result.coin);
    const partialCoins = results
      .filter((result) => result.success && result.partial && result.coin)
      .map((result) => result.coin);

    if (failedCoins.length > 0) {
      showToast(`Closed ${closed}/${positions.length}, failed: ${failedCoins.join(', ')}`, true);
      notifySuccess('', { refreshAccount: true, refreshChart: true });
      return;
    }

    if (partialCoins.length > 0) {
      showToast(
        `Closed ${closed} positions; partial IoC residual on ${partialCoins.join(', ')}`,
        true,
      );
      notifySuccess('', { refreshAccount: true, refreshChart: true });
      return;
    }

    notifySuccess(`✓ Closed ${closed} positions`, { refreshAccount: true, refreshChart: true });
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = origText;
    }
  }
}

/**
 * Set take profit
 */
export async function setTP(coin, isBuy, sz, entry) {
  if (!requireKey()) return;
  const session = captureAccountSession();

  // The prompt must name its target: these buttons carry per-row position
  // args, and a stale/mistaken row otherwise fires protection at the wrong
  // coin with no visible clue (observed live: TP meant for BTC landed on
  // xyz:CL using the oil entry price).
  const tpPct = await asyncPrompt(`Take Profit % for ${coin} (entry $${fmtPrice(entry, coin)}):`, '2');
  if (!isCurrentAccountSession(session)) {
    showToast('Account changed while entering protection. Select the position again.', true);
    return;
  }
  const pct = parseFloat(tpPct);
  if (!tpPct || isNaN(pct) || pct <= 0) return;
  if (!isBuy && pct >= 100) {
    showToast('Take profit % for a short position must be less than 100%', true);
    return;
  }

  const chartCoin = AppState.trading.currentCoin;
  if (chartCoin && chartCoin !== coin) {
    const proceed = confirmAction(`Chart is on ${chartCoin} but this TP targets ${coin}. Place TP on ${coin}?`);
    if (!proceed) return;
  }

  const rawPx = isBuy ? entry * (1 + pct / 100) : entry * (1 - pct / 100);
  if (rawPx <= 0) {
    showToast('Invalid TP price', true);
    return;
  }
  const tpPx = roundPriceToTick(rawPx, coin);
  const triggerSizing = positionTriggerSizing(sz, tpPx);

  try {
    const d = await apiPost('/api/trigger-order', {
      privateKey: getManagedExchangePrivateKey(),
      coin: coin,
      isBuy: !isBuy,
      ...triggerSizing,
      triggerPx: tpPx,
      isMarket: true,
      tpsl: 'tp',
      mainnet: true
    });
    if (!isCurrentAccountSession(session)) {
      showToast(`TP response for ${coin} belongs to the previous account. Select that account to reconcile.`, false);
      return;
    }
    if (d.status === 'ok') {
      const [lockedOrder] = extractAcceptedOrderLocks(d, [{
        coin,
        isBuy: !isBuy,
        sz,
        triggerPx: tpPx,
        reduceOnly: true,
        tpsl: 'tp',
      }]);
      if (lockedOrder) {
        registerLockedOpenOrder(lockedOrder);
        syncLocalTradingVisualState();
      }
      notifySuccess(`✓ ${coin} TP trigger set at $${fmtPrice(tpPx, coin)}`, { refreshAccount: true, refreshChart: true });
    } else {
      showToast('TP failed: ' + (d.error || 'Unknown error'), true);
    }
  } catch(e) {
    showToast('Error: ' + e.message, true);
  }
}

/**
 * Set stop loss
 */
export async function setSL(coin, isBuy, sz, entry) {
  if (!requireKey()) return;
  const session = captureAccountSession();

  // See setTP: the prompt names its target and cross-coin placements require
  // explicit confirmation.
  const slPct = await asyncPrompt(`Stop Loss % for ${coin} (entry $${fmtPrice(entry, coin)}):`, '1');
  if (!isCurrentAccountSession(session)) {
    showToast('Account changed while entering protection. Select the position again.', true);
    return;
  }
  const pct = parseFloat(slPct);
  if (!slPct || isNaN(pct) || pct <= 0) return;
  if (isBuy && pct >= 100) {
    showToast('Stop loss % for a long position must be less than 100%', true);
    return;
  }

  const chartCoin = AppState.trading.currentCoin;
  if (chartCoin && chartCoin !== coin) {
    const proceed = confirmAction(`Chart is on ${chartCoin} but this SL targets ${coin}. Place SL on ${coin}?`);
    if (!proceed) return;
  }

  const rawPx = isBuy ? entry * (1 - pct / 100) : entry * (1 + pct / 100);
  if (rawPx <= 0) {
    showToast('Invalid SL price', true);
    return;
  }
  const slPx = roundPriceToTick(rawPx, coin);
  const triggerSizing = positionTriggerSizing(sz, slPx);

  try {
    const d = await apiPost('/api/trigger-order', {
      privateKey: getManagedExchangePrivateKey(),
      coin: coin,
      isBuy: !isBuy,
      ...triggerSizing,
      triggerPx: slPx,
      isMarket: true,
      tpsl: 'sl',
      mainnet: true
    });
    if (!isCurrentAccountSession(session)) {
      showToast(`SL response for ${coin} belongs to the previous account. Select that account to reconcile.`, false);
      return;
    }
    if (d.status === 'ok') {
      const [lockedOrder] = extractAcceptedOrderLocks(d, [{
        coin,
        isBuy: !isBuy,
        sz,
        triggerPx: slPx,
        reduceOnly: true,
        tpsl: 'sl',
      }]);
      if (lockedOrder) {
        registerLockedOpenOrder(lockedOrder);
        syncLocalTradingVisualState();
      }
      notifySuccess(`✓ ${coin} SL set at $${fmtPrice(slPx, coin)}`, { refreshAccount: true, refreshChart: true });
    } else {
      showToast('SL failed: ' + (d.error || 'Unknown error'), true);
    }
  } catch(e) {
    showToast('Error: ' + e.message, true);
  }
}

export {
  scalePreviewOrders,
  parseOrderConfirmation,
  formatApiError,
  isTransientLimitFailure,
};
