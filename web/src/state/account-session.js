import { AppState } from './app-state.js';
const activeReads = new Set();

export function createAccountReadController() {
  const controller = new AbortController();
  activeReads.add(controller);
  return controller;
}
export function releaseAccountReadController(controller) { activeReads.delete(controller); }

export function captureAccountSession() {
  return { address: String(AppState.account.walletAddress || '').toLowerCase(),
    epoch: AppState.account.sessionEpoch || 0, network: 'mainnet' };
}

export function isCurrentAccountSession(session) {
  const current = captureAccountSession();
  return session.address === current.address && session.epoch === current.epoch && session.network === current.network;
}

export function advanceAccountSession() {
  AppState.account.signingSessionId = '';
  for (const controller of activeReads) controller.abort();
  activeReads.clear();
  AppState.account.sessionEpoch = (AppState.account.sessionEpoch || 0) + 1;
  AppState.account.exchangeLeverageByCoin = {};
  AppState.account.defaultLeverageAppliedByCoin = {};
  AppState.account.spotBalance = 0;
  AppState.account.pendingHip3CloseUntilByCoin = {};
  return captureAccountSession();
}
