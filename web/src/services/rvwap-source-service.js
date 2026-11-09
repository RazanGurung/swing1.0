/**
 * Dedicated 4h RVWAP source hydration (history + live tail).
 * Chart candle path stays in market-service / chart-candle-service.
 */

import {
  AppState,
  rvwapSourceCache,
  rvwapSourceMetaCache,
  setRvwapSourceCacheEntry,
} from '../state/store.js';
import { getCurrentCoin } from '../state/trading-selectors.js';
import { mergeCandleSeries, normalizeCandleSeries } from '../state/market-candles.js';
import { fetchChartCandles as requestChartCandles } from './chart-data.js';
import { fetchWithDedup, isAbortError, isCanceledRequestError } from './api.js';
import { getDex, isBuilderPerpCoin } from '../utils/helpers.js';

import { sourceEligibility, SOURCE_MAX_AGE_MS, FOUR_HOURS_MS } from './scanner-source-policy.js';

const DAY_MS = 24 * 60 * 60 * 1000;

function candleTimeMs(candle) {
  const t = Number(candle?.t ?? candle?.T ?? candle?.time ?? 0);
  if (!Number.isFinite(t) || t <= 0) return 0;
  return t < 100_000_000_000 ? t * 1000 : t;
}

function mergeAuthoritativeCandles(cachedCandles, authoritativeCandles) {
  return mergeCandleSeries(cachedCandles, authoritativeCandles);
}

const RVWAP_SOURCE_INTERVAL = '4h';
const RVWAP_SOURCE_LOOKBACK_MS = 600 * DAY_MS;
const SCANNER_SOURCE_LOOKBACK_MS = 190 * DAY_MS;
const RVWAP_SOURCE_RETRY_DELAYS_MS = [1000, 2000, 5000, 10000];
const rvwapSourceRetryTimers = new Map();
const rvwapSourceRetryAttempts = new Map();
let activeRvwapSourceRequest = { coin: '', generation: 0 };
let rvwapSourceGeneration = 0;
const RVWAP_WATCHLIST_HYDRATION_LIMIT = 50;
const RVWAP_SCANNER_HYDRATION_LIMIT = 150;
const RVWAP_HYDRATION_MAX_CONCURRENCY = 4;
const RVWAP_SCANNER_RETRY_DELAYS_MS = [1500, 3000, 6000, 15000, 30000];
const RVWAP_SOURCE_REVALIDATE_MS = SOURCE_MAX_AGE_MS;
let scannerMaintenanceTimer = null;
let scannerMaintenanceListening = false;
let watchlistRvwapHydrationEnabled = false;
let acceptedWatchlistHydrationCoins = [];
let scannerHydrationCoins = new Set();
let rvwapHydrationQueue = [];
const queuedRvwapHydrationCoins = new Set();
const activeRvwapHydrations = new Map();
const rvwapHydrationIdleCancels = new Set();
const scannerHydrationRetryTimers = new Map();
const scannerHydrationRetryAttempts = new Map();
function hasEnabledRvwap() {
  return (
    (Array.isArray(AppState.ui?.rvwapLookbacks) && AppState.ui.rvwapLookbacks.length > 0) ||
    AppState.ui?.whaleMarkersVisible === true
  );
}

function rvwapSourceStatus(coin, candles, {
  status = 'ready',
  requestedAt = 0,
  loadedAt = Date.now(),
  complete = status === 'ready',
  verifiedAt = 0,
  stale = false,
  refreshing = false,
  error = '',
} = {}) {
  const rows = Array.isArray(candles) ? candles : [];
  return {
    coin,
    interval: RVWAP_SOURCE_INTERVAL,
    status,
    requestedAt,
    loadedAt,
    count: rows.length,
    firstTime: rows.length > 0 ? candleTimeMs(rows[0]) : 0,
    lastTime: rows.length > 0 ? candleTimeMs(rows[rows.length - 1]) : 0,
    complete,
    verifiedAt,
    stale,
    refreshing,
    error,
  };
}

function matchesCompletedRvwapSource(candles, meta) {
  if (!meta?.complete || !Array.isArray(candles) || candles.length === 0) return false;
  const firstTime = candleTimeMs(candles[0]);
  const lastTime = candleTimeMs(candles[candles.length - 1]);
  return (
    candles.length >= Number(meta.count || 0)
    && firstTime > 0
    && firstTime <= Number(meta.firstTime || 0)
    && lastTime >= Number(meta.lastTime || 0)
  );
}

function scannerSourceFresh(candles, meta) {
  return matchesCompletedRvwapSource(candles, meta) && sourceEligibility(meta).eligible;
}

function requestScannerRender() {
  import('../render/scanner.js').then((m) => m.scheduleScannerRender?.()).catch(() => {});
}

function scannerMaintenance() {
  scannerMaintenanceTimer = null;
  // Expiry and recovery must run even when no market message triggers a paint.
  syncScannerHydration([...scannerHydrationCoins]);
  requestScannerRender();
}

function refreshOffset(coin) {
  let hash = 0;
  for (const char of coin) hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
  return hash % 30_000;
}

function ensureScannerMaintenance() {
  if (!scannerHydrationCoins.size) {
    if (scannerMaintenanceTimer) clearTimeout(scannerMaintenanceTimer);
    scannerMaintenanceTimer = null;
    return;
  }
  if (!scannerMaintenanceTimer) {
    const now = Date.now();
    let due = now + 30_000;
    for (const coin of scannerHydrationCoins) {
      const meta = rvwapSourceMetaCache.get(coin);
      const state = sourceEligibility(meta, now);
      if (state.eligible) due = Math.min(due, state.verifiedAt + state.maxAgeMs,
        (Math.floor(now / FOUR_HOURS_MS) + 1) * FOUR_HOURS_MS);
    }
    scannerMaintenanceTimer = setTimeout(scannerMaintenance, Math.max(50, due - now));
    scannerMaintenanceTimer?.unref?.();
  }
  if (!scannerMaintenanceListening && typeof window !== 'undefined') {
    window.addEventListener('pageshow', resumeScannerMaintenance);
    window.addEventListener('online', resumeScannerMaintenance);
    document.addEventListener('visibilitychange', resumeScannerMaintenance);
    scannerMaintenanceListening = true;
  }
}

function resumeScannerMaintenance() {
  if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
  if (scannerMaintenanceTimer) clearTimeout(scannerMaintenanceTimer);
  scannerMaintenanceTimer = null;
  scannerMaintenance();
}

function recordSourceAttempt(coin, reason, error = '') {
  const old = rvwapSourceMetaCache.get(coin) || {};
  rvwapSourceMetaCache.set(coin, { ...old, coin, lastAttemptAt: Date.now(), lastAttemptReason: reason,
    error: String(error), verificationState: sourceEligibility(old).eligible ? 'verified' : reason });
  // Failed, never-loaded candidates must not grow the separate metadata map.
  while (rvwapSourceMetaCache.size > 131) {
    const removable = [...rvwapSourceMetaCache.keys()].find(key => !rvwapSourceCache.has(key) && key !== getCurrentCoin());
    if (!removable) break;
    rvwapSourceMetaCache.delete(removable);
  }
}

function isCurrentRvwapRequest(coin, generation) {
  return (
    activeRvwapSourceRequest.coin === coin
    && activeRvwapSourceRequest.generation === generation
    && getCurrentCoin() === coin
  );
}

function clearRvwapSourceRetry(coin, { resetAttempts = true } = {}) {
  const timer = rvwapSourceRetryTimers.get(coin);
  if (timer) clearTimeout(timer);
  rvwapSourceRetryTimers.delete(coin);
  if (resetAttempts) rvwapSourceRetryAttempts.delete(coin);
}

function clearInactiveRvwapSourceRetries(activeCoin = '') {
  for (const coin of rvwapSourceRetryTimers.keys()) {
    if (coin !== activeCoin) clearRvwapSourceRetry(coin);
  }
}

function clearScannerHydrationRetry(coin, { resetAttempts = true } = {}) {
  const timer = scannerHydrationRetryTimers.get(coin);
  if (timer) clearTimeout(timer);
  scannerHydrationRetryTimers.delete(coin);
  if (resetAttempts) scannerHydrationRetryAttempts.delete(coin);
}

function scheduleScannerHydrationRetry(coin) {
  if (!scannerHydrationCoins.has(coin) || scannerHydrationRetryTimers.has(coin)) return;
  const attempt = scannerHydrationRetryAttempts.get(coin) || 0;
  const delay = RVWAP_SCANNER_RETRY_DELAYS_MS[attempt] ?? 60 * 1000;
  scannerHydrationRetryAttempts.set(coin, Math.min(attempt + 1, RVWAP_SCANNER_RETRY_DELAYS_MS.length));
  const timer = setTimeout(() => {
    scannerHydrationRetryTimers.delete(coin);
    if (hydrationCoinDesired(coin)) queueRvwapHydration(coin, { force: true });
  }, delay);
  if (typeof timer?.unref === 'function') timer.unref();
  scannerHydrationRetryTimers.set(coin, timer);
}

function cancelRvwapSourceRetries() {
  for (const coin of [...rvwapSourceRetryTimers.keys()]) clearRvwapSourceRetry(coin);
  activeRvwapSourceRequest = { coin: '', generation: ++rvwapSourceGeneration };
}

function scheduleRvwapSourceRender(coin) {
  if (coin !== getCurrentCoin() || !hasEnabledRvwap()) return;
  Promise.resolve(import('../chart/chart-render.js'))
    .then(({ scheduleChartRender }) => scheduleChartRender?.())
    .catch(() => {});
}

function scheduleRvwapSourceRetry(coin) {
  if (coin !== getCurrentCoin() || !hasEnabledRvwap() || rvwapSourceRetryTimers.has(coin)) return;
  const attempt = rvwapSourceRetryAttempts.get(coin) || 0;
  if (attempt >= RVWAP_SOURCE_RETRY_DELAYS_MS.length) return;
  rvwapSourceRetryAttempts.set(coin, attempt + 1);
  const timer = setTimeout(() => {
    rvwapSourceRetryTimers.delete(coin);
    if (coin !== getCurrentCoin() || !hasEnabledRvwap()) {
      clearRvwapSourceRetry(coin);
      return;
    }
    hydrateRvwapSource({ coin, updateActive: true }).then((result) => {
      if (!result) scheduleRvwapSourceRetry(coin);
    }).catch(() => scheduleRvwapSourceRetry(coin));
  }, RVWAP_SOURCE_RETRY_DELAYS_MS[attempt]);
  if (typeof timer?.unref === 'function') timer.unref();
  rvwapSourceRetryTimers.set(coin, timer);
}

function commitRvwapSource(targetCoin, data, {
  requestedAt = Date.now(),
  updateActive = true,
  requestBaseline = [],
  lookbackMs = RVWAP_SOURCE_LOOKBACK_MS,
} = {}) {
  const normalized = normalizeCandleSeries(data);
  if (!normalized.length) return null;
  const sourceStartTime = requestedAt - lookbackMs;
  // Live 4h messages can land while the history response is in flight. The
  // staged cache wins timestamp conflicts so the completed source never moves
  // backwards to an older revision from the REST snapshot.
  const baseline = new Map(requestBaseline.map((candle) => [candleTimeMs(candle), candle]));
  const concurrentRows = (rvwapSourceCache.get(targetCoin) || [])
    .filter((candle) => candleTimeMs(candle) >= sourceStartTime
      && baseline.get(candleTimeMs(candle)) !== candle);
  const merged = mergeAuthoritativeCandles(normalized, concurrentRows);
  const previousMeta = rvwapSourceMetaCache.get(targetCoin);
  const proof = data.candleProvenance || {};
  const unchanged = JSON.stringify(normalized) === JSON.stringify(normalizeCandleSeries(requestBaseline));
  const verifiedAt = Number(data.verifiedThroughMs) || (unchanged ? Number(previousMeta?.verifiedAt) || 0 : 0);
  const readyStatus = rvwapSourceStatus(targetCoin, merged, {
    status: 'ready',
    requestedAt,
    loadedAt: Date.now(),
    complete: true,
    verifiedAt,
    stale: false,
    refreshing: false,
  });
  const retainedProof = {};
  for (const key of ['verifiedThroughMs', 'verifiedFromMs', 'fetchedAtMs', 'coverageStartMs', 'gapFromMs', 'revision', 'serverTimeMs', 'maxAgeMs', 'liveMaxAgeMs']) {
    if (previousMeta?.[key] !== undefined) retainedProof[key] = previousMeta[key];
  }
  Object.assign(readyStatus, unchanged && !Number(data.verifiedThroughMs) ? retainedProof : proof, {
    verifiedAt, tailUpdatedAt: Number(proof.verifiedThroughMs) || verifiedAt,
    verificationState: sourceEligibility({ ...proof, verifiedAt }).eligible ? 'verified' : 'verification pending',
    lastAttemptAt: Date.now(), lastAttemptReason: 'received',
  });
  setRvwapSourceCacheEntry(targetCoin, merged, readyStatus);
  if (scannerHydrationCoins.has(targetCoin) && sourceEligibility(readyStatus).eligible) clearScannerHydrationRetry(targetCoin);
  if (updateActive && targetCoin === getCurrentCoin()) {
    AppState.market.rvwapSource = readyStatus;
    clearRvwapSourceRetry(targetCoin);
    scheduleRvwapSourceRender(targetCoin);
  }
  if (scannerHydrationCoins.has(targetCoin)) {
    import('../render/scanner.js').then((m) => m.scheduleScannerRender?.()).catch?.(() => {});
  }
  return merged;
}

async function hydrateRvwapSource({ coin = getCurrentCoin(), signal, updateActive = false, lookbackMs = 0 } = {}) {
  const targetCoin = String(coin || '').trim();
  if (!targetCoin) return null;
  const requestedAt = Date.now();
  const cached = rvwapSourceCache.get(targetCoin);
  const cachedMeta = rvwapSourceMetaCache.get(targetCoin);
  const effectiveLookbackMs = lookbackMs > 0
    ? lookbackMs
    : (updateActive && targetCoin === getCurrentCoin() ? RVWAP_SOURCE_LOOKBACK_MS : SCANNER_SOURCE_LOOKBACK_MS);
  if (updateActive && targetCoin === getCurrentCoin() && matchesCompletedRvwapSource(cached, cachedMeta)) {
    AppState.market.rvwapSource = rvwapSourceStatus(targetCoin, cached, {
      ...cachedMeta,
      status: 'ready',
      stale: true,
      refreshing: true,
    });
    scheduleRvwapSourceRender(targetCoin);
  }
  try {
    const data = await fetchWithDedup(`rvwap-source:hydrate:${targetCoin}`, () => requestChartCandles({
      coin: targetCoin,
      interval: RVWAP_SOURCE_INTERVAL,
      startTime: requestedAt - effectiveLookbackMs,
      endTime: requestedAt,
      dex: isBuilderPerpCoin(targetCoin) ? getDex(targetCoin) : '',
      urgency: 'hydrate',
      background: true,
      signal,
    }));
    // A 202 hydrate response is parsed as {status:'warming'}; only an array is
    // a completed store hit. The scheduler owns the bounded retry cadence.
    if (!Array.isArray(data) || data.length === 0) { recordSourceAttempt(targetCoin, data?.status === 'warming' ? (data.reason || 'warming') : 'unavailable'); return null; }
    const verified = Number(data.verifiedThroughMs);
    const receivedAt = Date.now();
    if (!(verified > 0) || verified > receivedAt || receivedAt - verified >= RVWAP_SOURCE_REVALIDATE_MS
      || verified < Math.floor(receivedAt / FOUR_HOURS_MS) * FOUR_HOURS_MS) {
      recordSourceAttempt(targetCoin, !verified ? 'missing verification' : 'verification expired or boundary pending'); return null;
    }
    if (signal?.aborted) return null;
    return commitRvwapSource(targetCoin, data, { requestedAt, updateActive, requestBaseline: cached, lookbackMs: effectiveLookbackMs });
  } catch (error) {
    recordSourceAttempt(targetCoin, 'transport failure', error?.message);
    if (isCanceledRequestError(error, signal) || isAbortError(error, signal)) return null;
    return null;
  }
}

function hydrationCoinDesired(coin) {
  if (coin === getCurrentCoin()) return true;
  return (
    (watchlistRvwapHydrationEnabled && acceptedWatchlistHydrationCoins.includes(coin)) ||
    scannerHydrationCoins.has(coin)
  );
}

function startRvwapHydrationTask(task) {
  const controller = new AbortController();
  const active = { ...task, controller };
  activeRvwapHydrations.set(task.coin, active);
  void hydrateRvwapSource({
    coin: task.coin,
    signal: controller.signal,
    updateActive: task.coin === getCurrentCoin(),
  }).then((hydrated) => {
    if (!hydrated && task.coin === getCurrentCoin() && hasEnabledRvwap()) {
      scheduleRvwapSourceRetry(task.coin);
    }
    if (!hydrated && scannerHydrationCoins.has(task.coin)) {
      scheduleScannerHydrationRetry(task.coin);
    }
  }).finally(() => {
    activeRvwapHydrations.delete(task.coin);
    startRvwapHydrationWorker();
  });
}

function startRvwapHydrationWorker() {
  while (rvwapHydrationQueue.length > 0 && activeRvwapHydrations.size < RVWAP_HYDRATION_MAX_CONCURRENCY) {
    const task = rvwapHydrationQueue.shift();
    queuedRvwapHydrationCoins.delete(task.coin);
    if (!hydrationCoinDesired(task.coin)) continue;
    const cached = rvwapSourceCache.get(task.coin);
    const meta = rvwapSourceMetaCache.get(task.coin);
    if (!task.force && matchesCompletedRvwapSource(cached, meta)) {
      if (task.coin === getCurrentCoin()) adoptCachedRvwapSource(task.coin);
      continue;
    }
    startRvwapHydrationTask(task);
  }
}

function queueRvwapHydration(coin, { priority = false, force = false } = {}) {
  const targetCoin = String(coin || '').trim();
  if (!targetCoin) return;
  const existing = rvwapHydrationQueue.find((task) => task.coin === targetCoin);
  if (existing) {
    existing.force ||= force;
    if (priority) {
      rvwapHydrationQueue = [existing, ...rvwapHydrationQueue.filter((task) => task !== existing)];
    }
    return;
  }
  if (activeRvwapHydrations.has(targetCoin)) return;
  const task = { coin: targetCoin, priority, force };
  if (priority) rvwapHydrationQueue.unshift(task);
  else rvwapHydrationQueue.push(task);
  queuedRvwapHydrationCoins.add(targetCoin);
  if (priority && activeRvwapHydrations.size >= RVWAP_HYDRATION_MAX_CONCURRENCY) {
    const interrupted = [...activeRvwapHydrations.values()].find((active) => !active.priority);
    if (interrupted) {
      interrupted.controller.abort();
      if (hydrationCoinDesired(interrupted.coin) && !queuedRvwapHydrationCoins.has(interrupted.coin)) {
        rvwapHydrationQueue.push({ coin: interrupted.coin, priority: false, force: interrupted.force });
        queuedRvwapHydrationCoins.add(interrupted.coin);
      }
    }
  }
  startRvwapHydrationWorker();
}

function adoptCachedRvwapSource(coin) {
  if (!hasEnabledRvwap() || coin !== getCurrentCoin()) return false;
  const cached = rvwapSourceCache.get(coin);
  const meta = rvwapSourceMetaCache.get(coin);
  if (!matchesCompletedRvwapSource(cached, meta)) return false;
  const current = AppState.market.rvwapSource || {};
  if (current.coin === coin && current.status === 'ready' && current.complete === true) {
    return true;
  }
  AppState.market.rvwapSource = rvwapSourceStatus(coin, cached, meta);
  clearRvwapSourceRetry(coin);
  scheduleRvwapSourceRender(coin);
  return true;
}

function scheduleActiveRvwapHydration(coin = getCurrentCoin(), { force = false } = {}) {
  if (!hasEnabledRvwap()) return;
  const targetCoin = String(coin || '').trim();
  if (!targetCoin || targetCoin !== getCurrentCoin()) return;

  const adopted = adoptCachedRvwapSource(targetCoin);
  const meta = rvwapSourceMetaCache.get(targetCoin);
  const needsRevalidation = !scannerSourceFresh(rvwapSourceCache.get(targetCoin), meta);
  if (adopted && !force && !needsRevalidation) return;

  if (adopted) {
    queueRvwapHydration(targetCoin, { priority: true, force: true });
    return;
  }

  const current = AppState.market.rvwapSource || {};
  if (current.coin === targetCoin && (current.status === 'loading' || current.refreshing === true)) {
    return;
  }
  if (current.coin !== targetCoin) {
    AppState.market.rvwapSource = rvwapSourceStatus(targetCoin, [], {
      status: 'loading', requestedAt: Date.now(), loadedAt: 0, complete: false, verifiedAt: 0,
    });
    scheduleRvwapSourceRender(targetCoin);
  }
  void ensureRvwapSource({ coin: targetCoin, force });
}

function setWatchlistRvwapHydration(coins = []) {
  watchlistRvwapHydrationEnabled = true;
  acceptedWatchlistHydrationCoins = [...new Set(coins.map((coin) => String(coin || '').trim()).filter(Boolean))]
    .slice(0, RVWAP_WATCHLIST_HYDRATION_LIMIT);
  rvwapHydrationQueue = rvwapHydrationQueue.filter((task) => {
    const keep = hydrationCoinDesired(task.coin);
    if (!keep) queuedRvwapHydrationCoins.delete(task.coin);
    return keep;
  });
  queueRvwapHydration(getCurrentCoin(), { priority: true });
  for (const coin of acceptedWatchlistHydrationCoins) queueRvwapHydration(coin);
}

function stopWatchlistRvwapHydration() {
  watchlistRvwapHydrationEnabled = false;
  acceptedWatchlistHydrationCoins = [];
  rvwapHydrationQueue = rvwapHydrationQueue.filter((task) => hydrationCoinDesired(task.coin));
  queuedRvwapHydrationCoins.clear();
  for (const task of rvwapHydrationQueue) queuedRvwapHydrationCoins.add(task.coin);
  for (const active of activeRvwapHydrations.values()) {
    if (!hydrationCoinDesired(active.coin)) active.controller.abort();
  }
}

function syncScannerHydration(coins = []) {
  const list = [...new Set(coins.map((coin) => String(coin || '').trim()).filter(Boolean))]
    .slice(0, RVWAP_SCANNER_HYDRATION_LIMIT);
  scannerHydrationCoins = new Set(list);
  for (const coin of scannerHydrationRetryTimers.keys()) {
    if (!scannerHydrationCoins.has(coin)) clearScannerHydrationRetry(coin);
  }
  for (const coin of scannerHydrationRetryAttempts.keys()) {
    if (!scannerHydrationCoins.has(coin)) scannerHydrationRetryAttempts.delete(coin);
  }
  rvwapHydrationQueue = rvwapHydrationQueue.filter(task => hydrationCoinDesired(task.coin));
  queuedRvwapHydrationCoins.clear();
  for (const task of rvwapHydrationQueue) queuedRvwapHydrationCoins.add(task.coin);
  for (const task of activeRvwapHydrations.values()) if (!hydrationCoinDesired(task.coin)) task.controller.abort();
  ensureScannerMaintenance();
  for (const coin of list) {
    const cached = rvwapSourceCache.get(coin);
    const meta = rvwapSourceMetaCache.get(coin);
    if (scannerSourceFresh(cached, meta)) {
      clearScannerHydrationRetry(coin);
      // Refresh before the eligibility deadline; it does not extend old proof.
      const lead = 30_000 + refreshOffset(coin);
      if (Date.now() - Number(meta.verifiedAt) >= RVWAP_SOURCE_REVALIDATE_MS - lead
        && Date.now() - Number(meta.lastAttemptAt || 0) >= 30_000) queueRvwapHydration(coin, { force: true });
    } else if (!scannerHydrationRetryTimers.has(coin) && !queuedRvwapHydrationCoins.has(coin) && !activeRvwapHydrations.has(coin)) {
      queueRvwapHydration(coin, { force: true });
    }
  }
}

function getScannerHydrationStatus() {
  let ready = 0;
  for (const coin of scannerHydrationCoins) {
    if (scannerSourceFresh(rvwapSourceCache.get(coin), rvwapSourceMetaCache.get(coin))) ready += 1;
  }
  const total = scannerHydrationCoins.size;
  return { ready, total, pending: Math.max(0, total - ready) };
}

// Full lifecycle/test teardown. Primary-tab ownership changes use the narrower
// stopWatchlistRvwapHydration above so another tab does not cancel this tab's
// active-coin preparation.
function cancelRvwapHydrationWork() {
  for (const cancel of [...rvwapHydrationIdleCancels]) cancel();
  rvwapHydrationQueue = [];
  queuedRvwapHydrationCoins.clear();
  watchlistRvwapHydrationEnabled = false;
  acceptedWatchlistHydrationCoins = [];
  scannerHydrationCoins.clear();
  if (scannerMaintenanceTimer) clearTimeout(scannerMaintenanceTimer);
  scannerMaintenanceTimer = null;
  if (scannerMaintenanceListening) {
    window.removeEventListener('pageshow', resumeScannerMaintenance);
    window.removeEventListener('online', resumeScannerMaintenance);
    document.removeEventListener('visibilitychange', resumeScannerMaintenance);
    scannerMaintenanceListening = false;
  }
  for (const coin of [...scannerHydrationRetryTimers.keys()]) clearScannerHydrationRetry(coin);
  scannerHydrationRetryAttempts.clear();
  for (const active of activeRvwapHydrations.values()) active.controller.abort();
}

async function ensureRvwapSource({ coin = getCurrentCoin(), force = false } = {}) {
  const targetCoin = String(coin || '').trim();
  if (!targetCoin) return null;
  const cached = rvwapSourceCache.get(targetCoin);
  const cachedMeta = rvwapSourceMetaCache.get(targetCoin);
  const hasCompletedCache = matchesCompletedRvwapSource(cached, cachedMeta);
  const isActiveTarget = targetCoin === getCurrentCoin();
  const generation = isActiveTarget ? ++rvwapSourceGeneration : 0;
  if (isActiveTarget) {
    activeRvwapSourceRequest = { coin: targetCoin, generation };
    clearInactiveRvwapSourceRetries(targetCoin);
  }
  if (!force && hasCompletedCache) {
    if (isCurrentRvwapRequest(targetCoin, generation)) {
      AppState.market.rvwapSource = rvwapSourceStatus(targetCoin, cached, cachedMeta);
      clearRvwapSourceRetry(targetCoin);
      scheduleRvwapSourceRender(targetCoin);
    }
    scheduleActiveRvwapHydration(targetCoin);
    return cached;
  }

  const now = Date.now();
  if (isCurrentRvwapRequest(targetCoin, generation) && !hasCompletedCache) {
    AppState.market.rvwapSource = rvwapSourceStatus(targetCoin, [], {
      status: 'loading', requestedAt: now, loadedAt: 0, complete: false, verifiedAt: 0,
    });
  }
  try {
    // User-triggered RVWAP work owns the visible lane and a distinct dedup key;
    // it can never inherit a speculative watchlist request's queue wait.
    const data = await fetchWithDedup(`rvwap-source:interactive:${targetCoin}`, () => requestChartCandles({
      coin: targetCoin,
      interval: RVWAP_SOURCE_INTERVAL,
      startTime: now - RVWAP_SOURCE_LOOKBACK_MS,
      endTime: now,
      dex: isBuilderPerpCoin(targetCoin) ? getDex(targetCoin) : '',
      urgency: 'visible',
      background: false,
    }));
    if (!Array.isArray(data) || data.length === 0) throw new Error('RVWAP source unavailable');
    const merged = commitRvwapSource(targetCoin, data, { requestedAt: now, updateActive: false, requestBaseline: cached });
    if (isCurrentRvwapRequest(targetCoin, generation)) {
      AppState.market.rvwapSource = rvwapSourceMetaCache.get(targetCoin);
      clearRvwapSourceRetry(targetCoin);
      scheduleRvwapSourceRender(targetCoin);
    }
    return merged;
  } catch (error) {
    if (isCurrentRvwapRequest(targetCoin, generation)) {
      const errorMessage = String(error?.message || error);
      AppState.market.rvwapSource = hasCompletedCache
        ? rvwapSourceStatus(targetCoin, cached, {
          ...cachedMeta, status: 'ready', stale: true, refreshing: true, error: errorMessage,
        })
        : rvwapSourceStatus(targetCoin, [], {
          status: 'error', requestedAt: now, loadedAt: 0, complete: false, verifiedAt: 0, error: errorMessage,
        });
      scheduleRvwapSourceRetry(targetCoin);
    }
    return null;
  }
}


export {
  RVWAP_SOURCE_INTERVAL,
  RVWAP_SOURCE_LOOKBACK_MS,
  SCANNER_SOURCE_LOOKBACK_MS,
  RVWAP_SCANNER_HYDRATION_LIMIT,
  hasEnabledRvwap,
  ensureRvwapSource,
  hydrateRvwapSource,
  scheduleActiveRvwapHydration,
  setWatchlistRvwapHydration,
  stopWatchlistRvwapHydration,
  cancelRvwapHydrationWork,
  cancelRvwapSourceRetries,
  syncScannerHydration,
  getScannerHydrationStatus,
  resumeScannerMaintenance,
};
