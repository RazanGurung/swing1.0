import { AppState } from '../state/store.js';
import { apiGet, apiPost } from './api.js';
import { applyDomProfile, getDomProfile, setDomProfileError } from '../state/dom-profile.js';
import { clearDomTradeActivity } from '../state/dom-ladder-state.js';
import { scheduleDomLadderRender } from '../render/dom-ladder.js';

const pending = new Map();
let refreshTimer = null;
let resetPending = false;
let resetPolicy = null;
let policyPending = false;
let policyError = '';

function syncResetControl(error = policyError) {
  const control = document.getElementById('domProfileResetMode');
  if (!control) return;
  if (resetPolicy) control.value = resetPolicy.mode;
  control.disabled = policyPending || !resetPolicy;
  control.setAttribute('aria-label', error
    ? `Reset schedule unavailable: ${error}`
    : 'Profile and whale marker reset schedule for all markets in UTC');
  const summary = document.getElementById('domResetScheduleSummary');
  if (summary) {
    summary.textContent = error ? 'Unavailable' : policyPending ? 'Saving…' : !resetPolicy ? 'Loading…' : {
      manual: 'Auto-reset off',
      daily: 'Daily · UTC',
      weekly: 'Weekly · UTC',
    }[resetPolicy.mode];
  }
}

function applyResetPolicy(policy) {
  if (!policy || !['manual', 'daily', 'weekly'].includes(policy.mode) || policy.timezone !== 'UTC'
    || !Number.isSafeInteger(policy.revision) || policy.revision < 1
    || !Number.isSafeInteger(policy.effectiveAt) || policy.effectiveAt <= 0) return false;
  if (resetPolicy && policy.revision < resetPolicy.revision) return false;
  resetPolicy = { ...policy };
  policyError = '';
  syncResetControl();
  return true;
}

export async function refreshDomResetPolicy() {
  try {
    applyResetPolicy(await apiGet('/api/dom-profile/reset-policy'));
  } catch (error) { policyError = error.message; syncResetControl(); }
}

export async function setDomResetMode(mode) {
  if (policyPending || !resetPolicy || !['manual', 'daily', 'weekly'].includes(mode)) {
    syncResetControl();
    return false;
  }
  policyPending = true;
  syncResetControl();
  let applied = false;
  try {
    applied = applyResetPolicy(await apiPost('/api/dom-profile/reset-policy', { mode, revision: resetPolicy.revision }));
  } catch (error) {
    await refreshDomResetPolicy();
    policyError = error.message;
  } finally {
    policyPending = false;
    syncResetControl();
  }
  return applied;
}

export function receiveDomProfile(coin, message) {
  applyResetPolicy(message?.resetPolicy);
  const applied = applyDomProfile(AppState.market, coin, message);
  if (!applied && coin === AppState.trading.currentCoin && message) refreshDomProfile(coin);
  if (coin === AppState.trading.currentCoin) scheduleDomLadderRender();
  return applied;
}

export async function refreshDomProfile(coin = AppState.trading.currentCoin) {
  if (!coin || !document.getElementById('domProfileStatus')) return;
  if (pending.has(coin)) return pending.get(coin);
  const work = (async () => {
    try {
      const profile = getDomProfile(AppState.market, coin);
      const query = new URLSearchParams({ coin });
      if (profile && !profile.needsSnapshot) { query.set('profileId', profile.meta.profileId); query.set('revision', profile.meta.revision); }
      const snapshot = await apiGet(`/api/dom-profile?${query}`);
      applyResetPolicy(snapshot?.resetPolicy);
      applyDomProfile(AppState.market, coin, snapshot);
    } catch (error) { setDomProfileError(AppState.market, coin, error.message); }
    finally {
      pending.delete(coin);
      if (coin === AppState.trading.currentCoin) scheduleDomLadderRender();
      armDomProfileRefresh();
    }
  })();
  pending.set(coin, work);
  return work;
}

export function armDomProfileRefresh() {
  if (refreshTimer || !document.getElementById('domProfileStatus')) return;
  refreshTimer = setTimeout(() => {
    refreshTimer = null;
    if (!document.hidden && AppState.connection.marketState === 'connected') refreshDomProfile();
    else armDomProfileRefresh();
  }, 5000);
  refreshTimer?.unref?.();
}

export async function resetDomProfile() {
  const coin = AppState.trading.currentCoin;
  const profile = getDomProfile(AppState.market, coin);
  if (!profile || resetPending) return;
  if (!window.confirm(`Archive ${coin}'s current profile and start a new session? Saved history is retained.`)) return;
  resetPending = true;
  const button = document.getElementById('domProfileReset');
  if (button) { button.disabled = true; button.dataset.busy = '1'; }
  try {
    const snapshot = await apiPost('/api/dom-profile/reset', { coin, profileId: profile.meta.profileId });
    applyResetPolicy(snapshot?.resetPolicy);
    clearDomTradeActivity(AppState.market, coin);
    applyDomProfile(AppState.market, coin, snapshot);
  } catch (error) {
    setDomProfileError(AppState.market, coin, error.message);
    await refreshDomProfile(coin);
  } finally {
    resetPending = false;
    if (button) { button.disabled = false; delete button.dataset.busy; }
    scheduleDomLadderRender();
  }
}
