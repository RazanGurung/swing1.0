import { getCurrentCoin, getCurrentOrderType } from '../state/trading-selectors.js';
import { getTwapStatesSnapshot } from '../state/account-state.js';

function parseTwapTuple(tuple) {
  if (!Array.isArray(tuple) || tuple.length < 2) return null;
  const twapId = Number(tuple[0]);
  const state = tuple[1] || {};
  if (!Number.isFinite(twapId) || !state || typeof state !== 'object') return null;
  return { twapId, state };
}

export function findTwapById(twapId) {
  const nextId = Number(twapId);
  if (!Number.isFinite(nextId) || nextId <= 0) return null;
  for (const tuple of getTwapStatesSnapshot()) {
    const parsed = parseTwapTuple(tuple);
    if (!parsed) continue;
    if (parsed.twapId === nextId) return parsed;
  }
  return null;
}

export function findActiveTwapForCoin(coin = getCurrentCoin()) {
  for (const tuple of getTwapStatesSnapshot()) {
    const parsed = parseTwapTuple(tuple);
    if (!parsed) continue;
    if (parsed.state.coin === coin) return parsed;
  }
  return null;
}

export function renderTwapStatus() {
  const panel = document.getElementById('twapStatusPanel');
  const statusEl = document.getElementById('twapStatusText');
  const cancelBtn = document.getElementById('cancelTwapBtn');
  if (!panel || !statusEl || !cancelBtn) return;

  panel.style.display = getCurrentOrderType() === 'twap' ? '' : 'none';

  const active = findActiveTwapForCoin();
  if (!active) {
    statusEl.textContent = 'No active TWAP for this coin';
    cancelBtn.style.display = 'none';
    cancelBtn.disabled = true;
    cancelBtn.removeAttribute('data-arg');
    return;
  }

  const { twapId, state } = active;
  if (state.pending) {
    statusEl.textContent = `#${twapId} ${String(state.side || '').toUpperCase()} ${state.coin} | TWAP accepted, waiting for live state...`;
    cancelBtn.style.display = '';
    cancelBtn.disabled = false;
    cancelBtn.dataset.arg = String(twapId);
    return;
  }

  const side = state.side || (state.isBuy ? 'buy' : 'sell');
  const executedSz = Number(state.executedSz || 0);
  const totalSz = Number(state.sz || 0);
  const executedNtl = Number(state.executedNtl || 0);
  const pct = totalSz > 0 ? (executedSz / totalSz) * 100 : 0;
  const started = Number(state.timestamp || 0);
  const startedLabel = started > 0 ? new Date(started).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '—';

  statusEl.textContent = `#${twapId} ${String(side).toUpperCase()} ${state.coin} | ${executedSz.toFixed(4)}/${totalSz.toFixed(4)} filled (${pct.toFixed(1)}%) | $${executedNtl.toFixed(2)} executed | ${state.minutes || 0}m | ${state.randomize ? 'random' : 'fixed'} | start ${startedLabel}`;
  cancelBtn.style.display = '';
  cancelBtn.disabled = false;
  cancelBtn.dataset.arg = String(twapId);
}

