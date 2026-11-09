import { AppState } from '../state/app-state.js';

const MANAGED_EXCHANGE_PRIVATE_KEY = '__AUTO__';

function getManagedExchangePrivateKey() {
  return MANAGED_EXCHANGE_PRIVATE_KEY;
}

export {
  MANAGED_EXCHANGE_PRIVATE_KEY,
  getManagedExchangePrivateKey,
};

export function captureSigningSession() {
  return { id: AppState.account.signingSessionId || '', account: AppState.account.walletAddress || '' };
}
