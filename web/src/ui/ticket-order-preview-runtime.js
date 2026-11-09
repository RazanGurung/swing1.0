import { getAccountState } from '../state/account-state.js';
import { getExchangeLeverage } from '../state/account-selectors.js';
import { getMaxLeverage } from '../state/coin-meta.js';
import { getEffectiveCurrentCoin, getEffectiveCurrentSide, getEffectiveWalletAddress } from '../state/effective-trading.js';
import { getAccountMetrics } from '../services/account-metrics.js';
import { apiPost } from '../services/api.js';
import { captureAccountSession, isCurrentAccountSession, createAccountReadController, releaseAccountReadController } from '../state/account-session.js';
import { applyOrderPreview, buildOrderPreviewRequest, hideOrderPreview } from './ticket-order-preview.js';
import { readOrderTicketInput } from './ticket-submit-state.js';

const $ = (id) => document.getElementById(id);

let orderPreviewTimer = null;
let previewGeneration = 0;
let previewController = null;

function invalidatePreviewRequest() {
  previewGeneration += 1;
  previewController?.abort();
  previewController = null;
}

export function getActiveLeverage(coin) {
  return getExchangeLeverage(coin) || getMaxLeverage(coin) || 20;
}

export function showPreview(p) {
  applyOrderPreview(p, {
    previewMargin: $('previewMargin'),
    previewLiq: $('previewLiq'),
    previewDist: $('previewDist'),
    previewMarginRow: $('previewMarginRow'),
    previewLiqRow: $('previewLiqRow'),
    previewDistRow: $('previewDistRow'),
  }, {
    coin: getEffectiveCurrentCoin(),
  });
}

export function hidePreviewRows() {
  hideOrderPreview({
    previewMarginRow: $('previewMarginRow'),
    previewLiqRow: $('previewLiqRow'),
    previewDistRow: $('previewDistRow'),
  });
}

function resolveOrderPreviewInput(input = {}) {
  const fallback = readOrderTicketInput();
  return {
    sizeUsd: Number.isFinite(Number(input.sizeUsd)) ? Number(input.sizeUsd) : fallback.sizeUsd,
    rawLimitPrice: Number.isFinite(Number(input.rawLimitPrice)) ? Number(input.rawLimitPrice) : fallback.rawLimitPrice,
  };
}

export async function fetchOrderPreview(orderTicketInput = {}) {
  invalidatePreviewRequest();
  const generation = previewGeneration;
  const session = captureAccountSession();
  const { sizeUsd, rawLimitPrice } = resolveOrderPreviewInput(orderTicketInput);
  const currentCoin = getEffectiveCurrentCoin();
  const currentSide = getEffectiveCurrentSide();
  const walletAddress = getEffectiveWalletAddress();
  const leverage = getActiveLeverage(currentCoin);
  if (!currentCoin || sizeUsd <= 0 || !walletAddress) {
    hidePreviewRows();
    return;
  }

  const { accountValue, available } = getAccountMetrics(getAccountState());
  const controller = createAccountReadController();
  previewController = controller;
  const isCurrent = () => generation === previewGeneration && !controller.signal.aborted
    && isCurrentAccountSession(session) && walletAddress === getEffectiveWalletAddress()
    && currentCoin === getEffectiveCurrentCoin() && currentSide === getEffectiveCurrentSide()
    && leverage === getActiveLeverage(currentCoin);

  try {
    const d = await apiPost('/api/order-preview', buildOrderPreviewRequest({
      walletAddress,
      currentCoin,
      currentSide,
      size: sizeUsd,
      leverage,
      limitPx: rawLimitPrice || 0,
      accountValue,
      available,
    }), { signal: controller.signal });
    if (!isCurrent()) return;
    if (d?.liquidationPx !== undefined || d?.initialMargin !== undefined) {
      showPreview(d);
    } else {
      hidePreviewRows();
    }
  } catch (e) {
    if (isCurrent()) hidePreviewRows();
  } finally {
    releaseAccountReadController(controller);
    if (previewController === controller) previewController = null;
  }
}

export function debouncedOrderPreview(orderTicketInputOrFactory = null) {
  invalidatePreviewRequest();
  if (orderPreviewTimer) clearTimeout(orderPreviewTimer);
  orderPreviewTimer = setTimeout(() => {
    const nextInput = typeof orderTicketInputOrFactory === 'function'
      ? orderTicketInputOrFactory()
      : orderTicketInputOrFactory;
    fetchOrderPreview(nextInput || {});
  }, 200);
}
