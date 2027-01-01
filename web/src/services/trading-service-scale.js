import { apiPost } from './api.js';
import { requireKey } from './wallet-service.js';
import { showToast } from '../ui/toast.js';
import { updateSummary } from '../ui/ticket-actions.js';
import { scheduleChartRender } from '../chart/chart-render.js';
import { setChartPreviewLevels } from '../chart/chart-preview-state.js';
import { clearAllPreview, clearScalePreviewOrders, getScalePreviewOrders, hasScalePreviewOrders, setScalePreviewOrders } from '../state/preview-state.js';
import { getWalletAddress } from '../state/account-selectors.js';
import { getCurrentCoin, getCurrentSide, getCurrentOrderType } from '../state/trading-selectors.js';
import { markRecentOrderPlacement, registerLockedOpenOrders } from '../state/account-state.js';
import { submitBulkOrdersWithConfirmation, extractAcceptedOrderLocks } from './trading-service-order-api.js';
import { isClearlyStaleHip3ScaleRange, wouldReducePosition } from './trading-service-helpers.js';
import { isHip3Coin } from '../utils/helpers.js';
import { getManagedExchangePrivateKey } from './exchange-auth.js';
import { isTradingAllowed } from '../state/connection-health.js';
import { syncLocalTradingVisualState } from './trading-visual-sync.js';
import { getTicketFieldElements, readScaleForm, resetScaleForm, resetTicketRiskFields } from '../ui/ticket-fields.js';
import { evaluateOrderRisk } from './risk-engine.js';
import { captureAccountSession, isCurrentAccountSession } from '../state/account-session.js';

let scalePreviewGeneration = 0;

function setPlaceButtonMode(mode, side = 'buy') {
  const placeBtn = getTicketFieldElements().submitButton;
  if (!placeBtn) return null;

  if (mode === 'scale-send') {
    const currentAction = placeBtn.getAttribute('data-action');
    if (currentAction) {
      placeBtn.setAttribute('data-prev-action', currentAction);
      placeBtn.removeAttribute('data-action');
    }
    placeBtn.textContent = 'SEND SCALE';
    placeBtn.style.background = side === 'buy' ? 'var(--green2)' : 'var(--red2)';
    placeBtn.style.color = '#000';
    return placeBtn;
  }

  if (mode === 'default') {
    placeBtn.onclick = null;
  }

  const previousAction = placeBtn.getAttribute('data-prev-action');
  if (previousAction) {
    placeBtn.setAttribute('data-action', previousAction);
    placeBtn.removeAttribute('data-prev-action');
  } else if (!placeBtn.getAttribute('data-action')) {
    placeBtn.setAttribute('data-action', 'placeOrder');
  }

  placeBtn.textContent = 'Place Order';
  placeBtn.style.background = '';
  placeBtn.style.color = '';
  return placeBtn;
}

export function hasScalePreview() {
  return hasScalePreviewOrders();
}

export function resetScalePreview() {
  scalePreviewGeneration += 1;
  clearScalePreviewOrders();
}

export function showScalePreview(orders) {
  const nextOrders = Array.isArray(orders) ? orders : [];
  setScalePreviewOrders(nextOrders);
  setChartPreviewLevels(nextOrders.map((o) => ({
    price: o.limitPx,
    color: getPaletteColor(o.isBuy ? 'bullish' : 'bearish'),
    lineWidth: 1,
    lineDash: [2, 2],
    priority: 4,
    isBuy: o.isBuy,
    label: `${o.isBuy ? 'BUY' : 'SELL'} ${o.sz}`,
  })));
  scheduleChartRender();
}

export function clearScalePreview() {
  scalePreviewGeneration += 1;
  clearAllPreview();
  setPlaceButtonMode('default');
  scheduleChartRender();
}

export async function placeScaleOrder({ orderDebounceUntilRef = { value: 0 }, orderDebounceMs = 400 } = {}) {
  if (!requireKey('Connect wallet first')) return;

  const { total, numOrders, high, low } = readScaleForm();

  if (![total, high, low].every(value => Number.isFinite(value) && value > 0) || !Number.isInteger(numOrders)) {
    showToast('Error: Fill scale fields', true);
    return;
  }
  if (numOrders < 1 || numOrders > 20) {
    showToast('Error: Orders must be 1-20', true);
    return;
  }
  if (high <= low) {
    showToast('Error: High must be greater than Low', true);
    return;
  }

  const currentCoin = getCurrentCoin();
  const currentSide = getCurrentSide();
  const requestOrderType = getCurrentOrderType();
  const requestWalletAddress = getWalletAddress();
  const session = captureAccountSession();
  if (isHip3Coin(currentCoin) && isClearlyStaleHip3ScaleRange(currentCoin, low, high)) {
    showToast(`Error: Scale range looks stale for ${currentCoin}. Reset high/low for the current market.`, true);
    return;
  }
  const reducesPosition = wouldReducePosition(currentCoin, currentSide);

  const generation = ++scalePreviewGeneration;
  let orders;
  try {
    const preview = await apiPost('/api/scale-preview', {
      coin: currentCoin,
      isBuy: currentSide === 'buy',
      totalUsd: total,
      numOrders,
      lowPx: low,
      highPx: high,
      reduceOnly: reducesPosition,
      mainnet: true,
    });
    orders = Array.isArray(preview?.orders) ? preview.orders : [];
  } catch (e) {
    showToast(`Error: ${e?.rawMessage || e?.message || 'Failed to build scale preview'}`, true);
    return;
  }

  if (!orders.length) {
    showToast('Error: No scale preview orders generated', true);
    return;
  }

  if (generation !== scalePreviewGeneration || !isCurrentAccountSession(session) || getWalletAddress() !== requestWalletAddress || getCurrentOrderType() !== requestOrderType || getCurrentCoin() !== currentCoin || getCurrentSide() !== currentSide) {
    showToast('Market changed while building scale preview. Rebuild the preview.', true);
    return;
  }
  showScalePreview(orders);
  showToast(`Preview: ${numOrders} orders. Click Place Order to send.`, false);

  const placeBtn = setPlaceButtonMode('scale-send', currentSide);
  if (!placeBtn) return;

  let sending = false;
  placeBtn.onclick = async function sendScale() {
    if (sending) return;
    const now = Date.now();
    if (now < orderDebounceUntilRef.value) {
      showToast('Please wait...', false);
      return;
    }
    orderDebounceUntilRef.value = now + orderDebounceMs;

    const scalePreviewOrders = getScalePreviewOrders();
    if (!Array.isArray(scalePreviewOrders) || !scalePreviewOrders.length) {
      showToast('Error: No preview', true);
      return;
    }
    if (!isTradingAllowed()) {
      showToast('Price feed stale. Wait for a live update before trading.', true);
      return;
    }
    if (!isCurrentAccountSession(session) || getWalletAddress() !== requestWalletAddress || getCurrentOrderType() !== requestOrderType || getCurrentCoin() !== currentCoin || getCurrentSide() !== currentSide ||
        scalePreviewOrders.some(order => order.coin !== currentCoin || order.isBuy !== (currentSide === 'buy') ||
          !Number.isFinite(order.sz) || order.sz <= 0 || !Number.isFinite(order.limitPx) || order.limitPx <= 0)) {
      showToast('Error: Market or scale preview changed. Rebuild the preview.', true);
      clearScalePreview();
      return;
    }
    const totalUsd = scalePreviewOrders.reduce((sum, order) => sum + order.sz, 0);
    const totalCoin = scalePreviewOrders.reduce((sum, order) => sum + order.sz / order.limitPx, 0);
    const risk = evaluateOrderRisk({
      coin: currentCoin, side: currentSide, sizeUsd: totalUsd, price: totalUsd / totalCoin,
      reduceOnly: scalePreviewOrders.every(order => order.reduceOnly),
      playbook: 'Manual',
    });
    if (!risk.allowed || risk.cappedSizeUsd < totalUsd) {
      showToast(risk.allowed ? 'Risk changed. Reduce the scale size and rebuild the preview.' : risk.message, true);
      return;
    }

    sending = true;
    placeBtn.disabled = true;
    placeBtn.textContent = 'Sending...';

    try {
      placeBtn.textContent = `Sending ${scalePreviewOrders.length}...`;
      const previewOrdersToSend = Array.isArray(scalePreviewOrders) ? scalePreviewOrders.slice() : [];
      const { response, confirmation } = await submitBulkOrdersWithConfirmation({
        privateKey: getManagedExchangePrivateKey(),
        orders: previewOrdersToSend.map((order) => ({
          coin: order.coin,
          orderType: 'limit',
          isBuy: order.isBuy,
          sz: order.sz,
          limitPx: order.limitPx,
          reduceOnly: order.reduceOnly || !!risk.reduceOnly,
        })),
        mainnet: true,
      });

      if (!isCurrentAccountSession(session) || getWalletAddress() !== requestWalletAddress) {
        showToast('Scale response belongs to the previous account. Select that account to reconcile.', false);
        return;
      }
      const successCount = confirmation.acceptedCount || 0;
      const errorMsg = confirmation.error || '';
      if (successCount > 0) {
        markRecentOrderPlacement();
        registerLockedOpenOrders(extractAcceptedOrderLocks(response, previewOrdersToSend));
        syncLocalTradingVisualState();
        showToast(`✓ ${successCount} orders placed`, false);
        if (generation === scalePreviewGeneration && getCurrentCoin() === currentCoin && getCurrentSide() === currentSide && getCurrentOrderType() === requestOrderType) {
          resetTicketRiskFields();
          updateSummary();
          resetScaleForm();
        }
        if (errorMsg) {
          showToast(`Stopped after ${successCount}/${previewOrdersToSend.length}: ${errorMsg}`, true);
        }
      } else {
        showToast(`Failed: ${errorMsg || 'Order was not confirmed by exchange'}`, true);
      }
    } catch (e) {
      showToast(`Error: ${e.message}`, true);
    } finally {
      sending = false;
      placeBtn.disabled = false;
      if (generation === scalePreviewGeneration) {
        clearScalePreview();
        setPlaceButtonMode('default');
      }
    }
  };
}

export { getScalePreviewOrders as scalePreviewOrders };
import { getPaletteColor } from './color-palette.js';
