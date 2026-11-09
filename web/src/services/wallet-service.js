/**
 * Wallet service - wallet connect/disconnect and private key handling
 */

import { setLegacy } from '../state/legacy-globals.js';
import { AppState } from '../state/store.js';
import { advanceAccountSession, captureAccountSession, isCurrentAccountSession } from '../state/account-session.js';
import { getApiKey as getStoredApiKey, getWalletAddress } from '../state/account-selectors.js';
import { clearRecentFills, setLastTwapId, setTwapStatePayload } from '../state/account-state.js';
import { resetOrderState } from '../state/account-state-orders.js';
import { clearAllPreview } from '../state/preview-state.js';
import { getMaxLeverage } from '../state/coin-meta.js';
import { truncAddr } from '../utils/helpers.js';
import { apiGet, apiPost } from './api.js';
import { fetchRecentFills } from './fills-service.js';
import { connectAccountStream, disconnectAccountStream, disablePollingFallback, getAccountStreamSocket } from '../streams/account-stream.js';
import { fetchAccount, ensureMaxLeverageDefault, fetchExchangeLeverage } from './account-service.js';
import { refreshExchangeInfo } from './market-reference-runtime.js';
import { scheduleRender } from '../render/scheduler.js';
import { renderPositions } from '../render/positions.js';
import { renderOpenOrders } from '../render/orders.js';
import { showToast } from '../ui/toast.js';
import { setWalletButtonLabel, showConnectedWallet, showDisconnectedWallet } from '../ui/wallet-connection-ui.js';
import { setUserEditedPrice } from '../state/trading-runtime.js';
import { getConnectModalOpener } from '../state/app-host.js';
import { setLastKnownAccountMetrics } from '../ui/account-ui.js';

let walletBtnClickedOnce = false;
let connectionAttempt = 0;
// Serialize backend identity changes; a late connect must not undo disconnect.
let identityChanges = Promise.resolve();
function changeBackendIdentity(path, body, current = () => true) {
  const operation = identityChanges.catch(() => {}).then(() => current() ? apiPost(path, body) : null);
  identityChanges = operation;
  return operation;
}

function resetAccountData() {
  setLegacy('accountState', null);
  setLegacy('openOrders', []);
  resetOrderState();
  clearRecentFills();
  setTwapStatePayload({});
  setLastTwapId(null);
  setLastKnownAccountMetrics(0, 0);
  AppState.account.lastOrderRevision = 0;
  AppState.account.lastAccountFetch = 0;
}
const ACCOUNT_ADDRESS_STORAGE_KEY = 'pez_account_address';

function normalizeAccountAddress(addr) {
  const value = (addr || '').trim();
  return /^0x[a-fA-F0-9]{40}$/.test(value) ? value.toLowerCase() : '';
}

function requireKey(msg = 'Load your private key first') {
  if (!getStoredApiKey()) {
    showToast('Error: ' + msg, true);
    return false;
  }
  return true;
}

function getApiKey() {
  const privateKey = getStoredApiKey();
  return privateKey === '__AUTO__' ? '__AUTO__' : privateKey;
}

async function restoreBackendSession() {
  const session = captureAccountSession();
  const privateKey = getApiKey();
  const accountAddress = normalizeAccountAddress(getWalletAddress());
  if (!privateKey || !accountAddress) return false;

  try {
    const result = await changeBackendIdentity('/api/set-key', { privateKey, accountAddress }, () => isCurrentAccountSession(session));
    if (result && isCurrentAccountSession(session)) AppState.account.signingSessionId = result.signingSessionId || '';
    return Boolean(result) && isCurrentAccountSession(session);
  } catch (e) {
    console.warn('restoreBackendSession failed:', e);
    return false;
  }
}

function kickOffPostConnectSync(currentCoin) {
  const session = captureAccountSession();
  if (!getAccountStreamSocket()) {
    connectAccountStream();
  }

  fetchAccount(true)
    .catch((e) => {
      console.warn('post-connect fetchAccount failed:', e);
    })
    .finally(() => {
      if (!isCurrentAccountSession(session)) return;
      Promise.resolve(ensureMaxLeverageDefault(currentCoin)).catch((e) => {
        console.warn('post-connect leverage sync failed:', e);
      });
      fetchRecentFills().catch(() => {});
    });

  Promise.resolve(refreshExchangeInfo(currentCoin, { includeActiveAssetData: false })).catch(() => {
    if (!isCurrentAccountSession(session)) return;
    Promise.resolve(fetchExchangeLeverage(currentCoin, { applyUi: false })).catch(() => {});
  });

  scheduleRender();
}

async function deriveAndSaveAddress(pk, accountAddress = '') {
  const attempt = ++connectionAttempt;
  try {
    const normalizedAccountAddress = normalizeAccountAddress(accountAddress);

    const d = await apiPost('/api/key-address', { privateKey: pk });
    if (attempt !== connectionAttempt) return false;
    if (d.address) {
      const tradingAddress = normalizedAccountAddress || d.address;
      const backendSession = await changeBackendIdentity('/api/set-key', { privateKey: pk, accountAddress: tradingAddress }, () => attempt === connectionAttempt);
      if (attempt !== connectionAttempt) return false;
      // The backend owns the signing key from this point forward. Keep only a
      // non-secret session marker in browser state; all trading requests use
      // the managed-key sentinel and the raw key is no longer globally
      // reachable after this function returns.
      disconnectAccountStream();
      advanceAccountSession();
      AppState.account.signingSessionId = backendSession?.signingSessionId || '';
      resetAccountData();
      setLegacy('privateKey', '__AUTO__');
      setLegacy('signerAddress', d.address);
      setLegacy('walletAddress', tradingAddress);
      try {
        if (normalizedAccountAddress) localStorage.setItem(ACCOUNT_ADDRESS_STORAGE_KEY, normalizedAccountAddress);
        else localStorage.removeItem(ACCOUNT_ADDRESS_STORAGE_KEY);
      } catch {}

      const maxLev = getMaxLeverage(AppState.trading.currentCoin);
      showConnectedWallet({
        walletLabel: truncAddr(tradingAddress),
        leverage: maxLev,
      });

      showToast('Connected — ' + truncAddr(tradingAddress), false);

      kickOffPostConnectSync(AppState.trading.currentCoin);

      return true;
    }
    return false;
  } catch(e) {
    console.error('Connect error:', e);
    return false;
  }
}

function clearKey() {
  connectionAttempt++;
  advanceAccountSession();
  disconnectAccountStream();
  disablePollingFallback();
  changeBackendIdentity('/api/clear-key', {}).catch(() => {});
  setLegacy('privateKey', '');
  setLegacy('signerAddress', '');
  setLegacy('walletAddress', '');
  try { localStorage.removeItem(ACCOUNT_ADDRESS_STORAGE_KEY); } catch {}
  showDisconnectedWallet();
  resetAccountData();
  clearAllPreview();
  setUserEditedPrice(false);

  scheduleRender();
  renderPositions();
  renderOpenOrders();
}

function handleWalletBtnClick() {
  const addr = AppState.account.walletAddress;
  const openConnectModal = getConnectModalOpener();

  if (addr) {
    if (!walletBtnClickedOnce) {
      clearKey();
      showDisconnectedWallet({ hideLeverage: true });
      setWalletButtonLabel('DISCONNECTED');
      walletBtnClickedOnce = true;
      setTimeout(() => {
        walletBtnClickedOnce = false;
        setWalletButtonLabel('—');
      }, 3000);
    } else {
      openConnectModal?.();
      walletBtnClickedOnce = false;
    }
  } else {
    openConnectModal?.();
  }
}

async function autoLogin() {
  const attempt = ++connectionAttempt;
  try {
    const d = await apiGet('/api/has-saved-key');
    if (attempt !== connectionAttempt) return false;
    if (d.hasSavedKey || d.hasKey) {
      const addrD = await apiPost('/api/key-address', { privateKey: '__AUTO__' });
      if (attempt !== connectionAttempt) return false;
      if (addrD.address) {
        let storedAccountAddress = '';
        try { storedAccountAddress = normalizeAccountAddress(localStorage.getItem(ACCOUNT_ADDRESS_STORAGE_KEY) || ''); } catch {}
        const tradingAddress = storedAccountAddress || addrD.address;

        const backendSession = await changeBackendIdentity('/api/set-key', { privateKey: '__AUTO__', accountAddress: tradingAddress }, () => attempt === connectionAttempt);
        if (attempt !== connectionAttempt) return false;

        disconnectAccountStream();
        advanceAccountSession();
        AppState.account.signingSessionId = backendSession?.signingSessionId || '';
        resetAccountData();
        setLegacy('privateKey', '__AUTO__');
        setLegacy('signerAddress', addrD.address);
        setLegacy('walletAddress', tradingAddress);

        const maxLev = getMaxLeverage(AppState.trading.currentCoin);
        showConnectedWallet({
          walletLabel: truncAddr(tradingAddress) + ' (Auto)',
          leverage: maxLev,
        });

        showToast('Auto-connected: ' + truncAddr(tradingAddress), false);

        kickOffPostConnectSync(AppState.trading.currentCoin);

        return true;
      }
    }
  } catch (e) {
    console.error('Auto-login error:', e);
  }
  return false;
}

export {
  requireKey,
  getApiKey,
  restoreBackendSession,
  deriveAndSaveAddress,
  clearKey,
  handleWalletBtnClick,
  autoLogin,
  truncAddr,
  normalizeAccountAddress
};
