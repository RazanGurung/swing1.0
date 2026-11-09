import { getRecentFills, setRecentFills, mergeRecentFillEntries } from '../state/account-state.js';
import { getWalletAddress } from '../state/account-selectors.js';
import { captureAccountSession, isCurrentAccountSession, createAccountReadController, releaseAccountReadController } from '../state/account-session.js';
import { renderFills } from '../render/fills.js';
import { apiPost, isTransientApiError, sleep } from './api.js';

const FILLS_RETRY_DELAYS_MS = [250, 700];

let fillsFetchPending = null;
let fillsFetchSession = null;
let fillsFetchAbort = null;

function isDeadlineError(error) {
  const status = Number(error?.status || 0);
  const message = String(error?.rawMessage || error?.message || '');
  return status === 504 || /deadline exceeded|context deadline|timed? ?out/i.test(message);
}

export async function fetchRecentFills() {
  const session = captureAccountSession();
  if (!fillsFetchSession || !isCurrentAccountSession(fillsFetchSession)) {
    fillsFetchAbort?.abort();
    fillsFetchPending = null;
    fillsFetchSession = session;
  }
  const address = getWalletAddress();
  if (!address) return [];
  if (fillsFetchPending) return fillsFetchPending;
  fillsFetchSession = session;
  const controller = createAccountReadController();
  const fillsAtStart = new Set(getRecentFills());
  fillsFetchAbort = controller;

  fillsFetchPending = (async () => {
    try {
      let response = null;
      let lastError = null;
      for (let attempt = 0; attempt <= FILLS_RETRY_DELAYS_MS.length; attempt++) {
        if (!isCurrentAccountSession(session)) return [];
        try {
          response = await apiPost('/api/fills', { address, mainnet: true }, { signal: controller.signal });
          lastError = null;
          break;
        } catch (error) {
          lastError = error;
          if (
            attempt >= FILLS_RETRY_DELAYS_MS.length
            || isDeadlineError(error)
            || !isTransientApiError(error)
          ) {
            throw error;
          }
          await sleep(FILLS_RETRY_DELAYS_MS[attempt]);
        }
      }
      if (lastError) throw lastError;
      const fills = Array.isArray(response) ? response : (response?.fills || []);
      if (!isCurrentAccountSession(session)) return [];
      // A REST snapshot may predate fills delivered while its read was pending.
      // Preserve just those new stream objects, then dedupe and order by time.
      const liveDuringRead = getRecentFills().filter(fill => !fillsAtStart.has(fill));
      setRecentFills(mergeRecentFillEntries(fills, liveDuringRead));
      if (document.querySelector('.bottom-tab.active')?.dataset.tab === 'fills') {
        renderFills();
      }
      return getRecentFills();
    } catch (e) {
      if (!isCurrentAccountSession(session)) return [];
      const message = String(e?.message || '');
      if (!isDeadlineError(e) && !/invalid JSON response/i.test(message)) {
        console.error('fetchRecentFills error:', e);
      }
      return getRecentFills();
    } finally {
      releaseAccountReadController(controller);
      if (fillsFetchSession === session) fillsFetchPending = null;
    }
  })();

  return fillsFetchPending;
}
