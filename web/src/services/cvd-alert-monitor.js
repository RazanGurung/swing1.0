/**
 * CVD alert monitor - watches the top-movers coins and fires an alert when a
 * coin's backend-computed CVD distance crosses up through +0.98 or down through
 * -0.98. The browser receives only compact confirmed readings and owns alert
 * hysteresis; candle hydration, oscillator math, and closed-bar selection stay
 * on the server.
 *
 * Crossings are edge-triggered with a hysteresis band: a coin fires at most once
 * per excursion and only re-arms after the value pulls back inside ±0.5, so a
 * coin parked near the line doesn't chatter. The factory takes injected deps so
 * the crossing logic is unit-testable without DOM/network.
 *
 * The backend contract supplies only the latest closed 1h bar, so a coin can be
 * evaluated for alerts at most once per confirmed bar. The scanner cache can
 * separately accept versioned historical corrections without replaying alerts.
 */

export const CROSS_THRESHOLD = 0.98;
export const REARM_THRESHOLD = 0.5;
export const DEFAULT_INTERVAL_MS = 60000;
export const DEFAULT_SCAN_BATCH_SIZE = 40;
const UNFINALIZED_RETRY_DELAYS_MS = [2000, 4000, 8000, 15000];

export function mergeClosedCvdReadings(cache, readings = []) {
  if (!cache || typeof cache.get !== 'function' || typeof cache.set !== 'function') return 0;
  let updates = 0;
  for (const reading of Array.isArray(readings) ? readings : []) {
    const coin = String(reading?.coin || '').trim();
    const barTime = Number(reading?.barTime);
    if (reading?.value === null || reading?.value === undefined || reading?.value === '') continue;
    const value = Number(reading?.value);
    if (!coin || !Number.isFinite(barTime) || barTime <= 0 || !Number.isFinite(value) || Math.abs(value) > 1) continue;
    // A newer closed bar can arrive before its REST range is verified. Keep
    // the last confirmed bar available until the replacement is finalized.
    if (reading.finalized === false) continue;
    const incomingTime = Number(reading.computedAtMs);
    const resultIsVersioned = /^[a-f0-9]{64}$/.test(reading.resultId || '')
      && Number.isSafeInteger(incomingTime) && incomingTime > 0;
    if ((reading.resultId != null || reading.computedAtMs != null) && !resultIsVersioned) continue;
    const current = cache.get(coin);
    if (Number(current?.barTime) > barTime) continue;
    if (Number(current?.barTime) === barTime && current?.finalized !== false) {
      const currentRevision = Number(current.sourceRevision);
      const incomingRevision = Number(reading.sourceRevision);
      const hasCurrentRevision = current.sourceRevision != null && Number.isSafeInteger(currentRevision) && currentRevision >= 0;
      const hasIncomingRevision = reading.sourceRevision != null && Number.isSafeInteger(incomingRevision) && incomingRevision >= 0;
      if (hasIncomingRevision && hasCurrentRevision && incomingRevision < currentRevision) continue;
      const currentTime = Number(current.computedAtMs) || 0;
      if (currentTime > 0 && !resultIsVersioned) continue;
      if (resultIsVersioned && currentTime > 0 && incomingTime <= currentTime) continue;
      const correctedResult = resultIsVersioned && reading.resultId !== current.resultId;
      if (!correctedResult && (!hasIncomingRevision || (hasCurrentRevision && incomingRevision <= currentRevision))) {
        // Advance the observation watermark even when the result is unchanged,
        // so an older delayed response cannot later replace it.
        if (resultIsVersioned && incomingTime > currentTime) {
          cache.set(coin, { ...current, computedAtMs: incomingTime });
        }
        // A suffix proof can complete without changing the source revision.
        // Fill a missing weekly companion while keeping the oscillator fixed.
        if (!current?.weeklyCvd && reading.weeklyCvd) {
          cache.set(coin, { ...cache.get(coin), weeklyCvd: reading.weeklyCvd });
          updates++;
        }
        continue;
      }
      // Accept a newer source revision or a later, distinct derived result.
    }
    cache.set(coin, { value, barTime, receivedAtMs: Date.now(),
      finalized: reading.finalized, verifiedThroughMs: reading.verifiedThroughMs,
      sourceRevision: reading.sourceRevision, deltaMethod: reading.deltaMethod,
      enrichmentCoverage: reading.enrichmentCoverage,
      ...(resultIsVersioned ? { resultId: reading.resultId, computedAtMs: incomingTime } : {}),
      weeklyCvd: reading.weeklyCvd ?? null });
    updates++;
  }
  return updates;
}

const MUTE_STORAGE_KEY = 'pez:cvd-alerts-muted';

// localStorage-backed mute flag (default = unmuted), matching the pez:* key
// convention used elsewhere (e.g. watchlist-store.js).
export function isCvdAlertsMuted() {
  try {
    return globalThis.localStorage?.getItem(MUTE_STORAGE_KEY) === '1';
  } catch {
    return false;
  }
}

export function setCvdAlertsMuted(muted) {
  try {
    if (muted) globalThis.localStorage?.setItem(MUTE_STORAGE_KEY, '1');
    else globalThis.localStorage?.removeItem(MUTE_STORAGE_KEY);
  } catch {
    // localStorage unavailable — mute is a best-effort preference.
  }
}

function uniqueCoins(coins) {
  const out = [];
  const seen = new Set();
  for (const coin of Array.isArray(coins) ? coins : []) {
    if (coin && !seen.has(coin)) {
      seen.add(coin);
      out.push(coin);
    }
  }
  return out;
}

export function createCvdAlertMonitor({
  getMoverCoins = () => [],
  fetchReadings = async () => ({ readings: [] }),
  onAlert = () => {},
  onReadings = null,
  shouldAlert = () => true,
  isMuted = isCvdAlertsMuted,
  getIsConnected = () => false,
  setIntervalFn = (cb, ms) => globalThis.setInterval(cb, ms),
  clearIntervalFn = (id) => globalThis.clearInterval(id),
  intervalMs = DEFAULT_INTERVAL_MS,
  scanBatchSize = DEFAULT_SCAN_BATCH_SIZE,
} = {}) {
  // coin -> { armedHigh, armedLow, lastBarTime }. armed flags start undefined
  // until the first finite reading establishes a baseline.
  const state = new Map();
  let intervalId = null;
  let retryTimerId = null;
  let retryAttempt = 0;
  let checkPromise = null;
  let epoch = 0;
  let checkEpoch = -1;
  const batchSize = Math.max(1, Math.floor(Number(scanBatchSize) || DEFAULT_SCAN_BATCH_SIZE));

  function clearRetryTimer() {
    if (retryTimerId !== null) {
      globalThis.clearTimeout(retryTimerId);
      retryTimerId = null;
    }
  }

  function scheduleUnfinalizedRetry() {
    if (!intervalId || retryTimerId !== null || retryAttempt >= UNFINALIZED_RETRY_DELAYS_MS.length) return;
    const delayMs = UNFINALIZED_RETRY_DELAYS_MS[retryAttempt];
    retryAttempt += 1;
    const scheduledEpoch = epoch;
    retryTimerId = globalThis.setTimeout(() => {
      retryTimerId = null;
      if (scheduledEpoch !== epoch || !intervalId) return;
      checkMovers().catch(() => {});
    }, delayMs);
  }

  function applyReading(coin, barTime, value, muted, allowAlert) {
    if (!coin || !(barTime > 0) || !Number.isFinite(barTime)
      || !Number.isFinite(value) || Math.abs(value) > 1) return;
    let st = state.get(coin);
    if (st && st.lastBarTime >= barTime) return;

    if (!st) {
      st = { armedHigh: undefined, armedLow: undefined, lastBarTime: barTime };
      state.set(coin, st);
    } else {
      st.lastBarTime = barTime;
    }

    if (st.armedHigh === undefined) {
      st.armedHigh = value < CROSS_THRESHOLD;
      st.armedLow = value > -CROSS_THRESHOLD;
      return;
    }

    if (st.armedHigh && value >= CROSS_THRESHOLD) {
      st.armedHigh = false;
      if (!muted && allowAlert) onAlert({ coin, direction: 'up', value });
    } else if (!st.armedHigh && value < REARM_THRESHOLD) {
      st.armedHigh = true;
    }

    if (st.armedLow && value <= -CROSS_THRESHOLD) {
      st.armedLow = false;
      if (!muted && allowAlert) onAlert({ coin, direction: 'down', value });
    } else if (!st.armedLow && value > -REARM_THRESHOLD) {
      st.armedLow = true;
    }
  }

  async function runCheck(requestEpoch) {
    const isCurrent = () => requestEpoch === epoch;
    if (!getIsConnected()) return;
    const coins = uniqueCoins(getMoverCoins());

    // Prune state for coins that have dropped off the mover list so a later
    // re-appearance re-establishes its baseline instead of replaying a stale
    // crossing.
    for (const coin of [...state.keys()]) {
      if (!coins.includes(coin)) state.delete(coin);
    }
    if (coins.length === 0) return;

    // Crossing state advances even while muted (so unmuting doesn't replay an
    // old excursion); only the onAlert callback is suppressed.
    const muted = isMuted();

    const monitored = new Set(coins);
    let hasPendingReadings = false;
    // The backend intentionally caps each compact scan request at 40 coins.
    // Process larger mover + watchlist sets sequentially so every coin remains
    // covered without turning one timer tick into a burst of upstream work.
    for (let offset = 0; offset < coins.length; offset += batchSize) {
      if (!isCurrent()) return;
      const batchCoins = coins.slice(offset, offset + batchSize);
      const payload = await fetchReadings(batchCoins);
      if (!isCurrent()) return;
      const readings = Array.isArray(payload) ? payload : payload?.readings;
      const validReadings = Array.isArray(readings) ? readings : [];
      if (typeof onReadings === 'function' && validReadings.length > 0) {
        try {
          onReadings(validReadings);
        } catch (_err) {
          // Best effort notification
        }
      }
      const finalizedInBatch = new Set();
      for (const reading of validReadings) {
        if (!monitored.has(reading?.coin)) continue;
        if (reading?.value === null || reading?.value === undefined || reading?.value === '') continue;
        if (reading.finalized !== false) {
          finalizedInBatch.add(reading.coin);
        }
        applyReading(reading.coin, Number(reading.barTime), reading.finalized === false ? NaN : Number(reading.value), muted, shouldAlert(reading.coin));
      }
      if (finalizedInBatch.size < batchCoins.length) {
        hasPendingReadings = true;
      }
    }
    if (!isCurrent()) return;
    if (hasPendingReadings) {
      scheduleUnfinalizedRetry();
    } else {
      retryAttempt = 0;
      clearRetryTimer();
    }
  }

  function checkMovers() {
    // A scan can legitimately run across a minute boundary when several
    // batches need store healing. Reuse the active pass instead of stacking a
    // second full-universe scan on the same backend lane.
    if (checkPromise && checkEpoch === epoch) return checkPromise;
    checkEpoch = epoch;
    const work = runCheck(epoch).finally(() => {
      if (checkPromise === work) checkPromise = null;
    });
    checkPromise = work;
    return work;
  }

  function start() {
    if (intervalId) return;
    // Self-gates on getIsConnected, so it's safe to start before the market is
    // connected — the interval just no-ops until it is.
    checkMovers().catch(() => {});
    intervalId = setIntervalFn(() => {
      checkMovers().catch(() => {});
    }, intervalMs);
  }

  function stop() {
    epoch += 1;
    retryAttempt = 0;
    clearRetryTimer();
    if (intervalId) {
      clearIntervalFn(intervalId);
      intervalId = null;
    }
  }

  return { checkMovers, start, stop };
}

export default { createCvdAlertMonitor, isCvdAlertsMuted, setCvdAlertsMuted, CROSS_THRESHOLD, REARM_THRESHOLD };
