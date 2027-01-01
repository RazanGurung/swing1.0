import { findActiveTwapForCoin, findTwapById, renderTwapStatus } from '../ui/twap-status.js';
export { findActiveTwapForCoin, renderTwapStatus } from '../ui/twap-status.js';
import { apiPost } from './api.js';
import { requireKey } from './wallet-service.js';
import { notifySuccess } from './action-feedback.js';
import { getWalletAddress } from '../state/account-selectors.js';
import { getCurrentCoin, getCurrentSide } from '../state/trading-selectors.js';
import { getLastTwapId, removeTwapState, setLastTwapId, upsertPendingTwapState } from '../state/account-state.js';
import { showToast } from '../ui/toast.js';
import { getManagedExchangePrivateKey } from './exchange-auth.js';
import { captureAccountSession, isCurrentAccountSession } from '../state/account-session.js';

function setButtonState(button, { disabled, text }) {
  if (!button) return;
  button.disabled = disabled;
  button.textContent = text;
}

export async function placeTwapOrder(sizeUsd, options = {}) {
  const session = captureAccountSession();
  const $ = id => document.getElementById(id);
  const requestCoin = getCurrentCoin();
  const requestSide = getCurrentSide();
  const requestIsBuy = requestSide === 'buy';
  const walletAddress = getWalletAddress();
  const minutes = Number($('twapMinutes')?.value || 10);
  const randomize = $('twapRandomize')?.value === 'true';
  const reduceOnly = options.reduceOnly ?? !!$('reduceOnlyCheck')?.checked;
  if (!Number.isFinite(sizeUsd) || sizeUsd <= 0 || !Number.isInteger(minutes) || minutes < 5 || minutes > 1440) {
    showToast('Error: Enter a positive TWAP size and a duration of 5–1440 minutes.', true);
    return false;
  }

  const btn = $('placeBtn');
  const origText = btn?.textContent || 'Place Order';
  setButtonState(btn, { disabled: true, text: 'Placing TWAP...' });
  const t0 = performance.now();

  try {
    const d = await apiPost('/api/twap-order', {
      privateKey: getManagedExchangePrivateKey(),
      coin: requestCoin,
      isBuy: requestIsBuy,
      sz: sizeUsd,
      limitPx: 0,
      minutes,
      randomize,
      reduceOnly,
      mainnet: true,
    });

    const ms = Math.round(performance.now() - t0);
    const twapResponse = d?.response?.response || d?.response || null;
    const twapStatus = twapResponse?.data?.status;
    const twapError = twapStatus?.error || d?.error || null;
    const twapId = twapStatus?.running?.twapId || null;

    if (d.status === 'ok' && !twapError && Number.isSafeInteger(twapId) && twapId > 0) {
      if (!isCurrentAccountSession(session) || getWalletAddress() !== walletAddress) {
        showToast(`TWAP ${twapId} accepted for the previous account. Select that account to reconcile.`, false);
        return true;
      }
      if (twapId) setLastTwapId(twapId);
      if (twapResponse?.data?.status?.running) {
        upsertPendingTwapState(twapId, {
          coin: requestCoin,
          side: requestSide,
          pending: true,
          minutes,
          reduceOnly: !!reduceOnly,
          randomize,
          timestamp: Date.now(),
          user: walletAddress,
        });
      }
      renderTwapStatus();
      notifySuccess(twapId ? `✓ TWAP order ${twapId} placed — ${ms}ms` : `✓ TWAP order placed — ${ms}ms`, { refreshAccount: true });
      return true;
    } else {
      showToast(`TWAP failed: ${twapError || 'Unknown error'}`, true);
      return false;
    }
  } catch (e) {
    showToast(`Error: ${e.message}`, true);
    return false;
  } finally {
    setButtonState(btn, { disabled: false, text: origText });
  }
}

export async function cancelActiveTwap(twapId) {
  if (!requireKey()) return;

  const explicitTwapId = Number(twapId);
  const active = explicitTwapId > 0
    ? (findTwapById(explicitTwapId) || { twapId: explicitTwapId, state: { coin: getCurrentCoin() } })
    : findActiveTwapForCoin();
  if (!active?.twapId) {
    showToast('No active TWAP for this coin', true);
    return;
  }

  const walletAddress = getWalletAddress();
  const session = captureAccountSession();
  const btn = document.getElementById('cancelTwapBtn');
  const origText = btn?.textContent || 'Cancel TWAP';
  setButtonState(btn, { disabled: true, text: 'Cancelling...' });

  try {
    const d = await apiPost('/api/twap-cancel', {
      privateKey: getManagedExchangePrivateKey(),
      coin: active.state?.coin || getCurrentCoin(),
      twapId: active.twapId,
      mainnet: true,
    });

    const status = (d?.response?.response || d?.response)?.data?.status;
    const err = d?.error || (typeof status === 'object' ? status?.error : null);
    if (d?.status === 'ok' && status === 'success' && !err) {
      if (!isCurrentAccountSession(session) || getWalletAddress() !== walletAddress) {
        showToast(`TWAP ${active.twapId} cancelled for the previous account.`, false);
        return;
      }
      removeTwapState(active.twapId);
      if (getLastTwapId() === active.twapId) setLastTwapId(null);
      renderTwapStatus();
      showToast(`✓ TWAP ${active.twapId} cancelled`, false);
    } else {
      showToast(`TWAP cancel failed: ${err || 'Unknown error'}`, true);
    }
  } catch (e) {
    showToast(`Error: ${e.message}`, true);
  } finally {
    setButtonState(btn, { disabled: false, text: origText });
  }
}
