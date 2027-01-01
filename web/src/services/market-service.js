import { refreshExchangeInfo, fetchMeta, fetchVWAP, fetchFunding } from './market-reference-runtime.js';
/**
 * Market service façade — wires pollers / reference data / CVD alerts and
 * re-exports chart + RVWAP services. Chart candle implementation lives in
 * chart-candle-service.js; RVWAP in rvwap-source-service.js.
 */

import { createMarketChromeChannel } from './market-chrome-channel.js';
import { AppState } from '../state/store.js';
import { hlPost, apiGet, apiPost } from './api.js';
import { createMarket24hPollingService } from './market-24h-polling.js';
import { createTopMoversService } from './top-movers-service.js';
import { createMispricingService } from './mispricing-service.js';
import { createPreloadHintService } from './preload-hint-service.js';
import { renderMispricing } from '../render/mispricing.js';
import { scheduleScannerRender } from '../render/scanner.js';
import { createCvdAlertMonitor, isCvdAlertsMuted, mergeClosedCvdReadings } from './cvd-alert-monitor.js';
import { getWatchlist, subscribeWatchlist } from './watchlist-store.js';
import { showToast } from '../ui/toast.js';
import { playAlertBeep } from '../ui/alert-sound.js';
import { fetchChartCandles as requestChartCandles } from './chart-data.js';
import { meetsScannerLiquidityFloor, isScannerSnapshotFresh } from './scanner-service.js';
import {
  ensureRvwapSource,
  hydrateRvwapSource,
  scheduleActiveRvwapHydration,
  setWatchlistRvwapHydration,
  stopWatchlistRvwapHydration,
  cancelRvwapHydrationWork,
  cancelRvwapSourceRetries,
  syncScannerHydration,
  getScannerHydrationStatus,
  RVWAP_SOURCE_INTERVAL,
  RVWAP_SOURCE_LOOKBACK_MS,
  SCANNER_SOURCE_LOOKBACK_MS,
} from './rvwap-source-service.js';
import {
  fetchCandles,
  ensureActiveCvdRefresh,
  prefetchAdjacentTimeframes,
  fetchHistoricalCandles,
  fetchL2Snapshot,
} from './chart-candle-service.js';
import {
  applyCoin24hChange,
  applyMarketMovers,
} from '../ui/market-ui.js';

const marketChromeChannel = createMarketChromeChannel({
  applySnapshot: async (kind, value) => {
    if (kind === 'movers') applyMarketMovers(value.gainers || [], value.losers || []);
    if (kind === 'changes') {
      for (const [coin, entry] of Object.entries(value || {})) await applyCoin24hChange(coin, entry);
      scheduleScannerRender();
    }
    if (kind === 'mispricing') {
      AppState.market.stockMispricing = Array.isArray(value) ? value : [];
      renderMispricing();
    }
  },
});

let marketChromeLeader = null;

export function setMarketChromeLeadership(isLeader) {
  marketChromeLeader = !!isLeader;
  marketChromeChannel.setLeader(isLeader);
  if (isLeader || !marketChromeChannel.supported) {
    startTopMoversPolling(); start24hPolling(); startMispricingPolling();
  } else {
    stopTopMoversPolling(); stop24hPolling(); stopMispricingPolling();
  }
}

// Startup/resume events may precede election. Followers replay public state;
// only the elected leader refreshes the shared endpoints.
export async function refreshMarketChrome() {
  if (marketChromeChannel.supported && marketChromeLeader !== true) {
    marketChromeChannel.requestSnapshots();
    return;
  }
  await Promise.allSettled([fetchTopMovers(), fetch24hChanges(), fetchMispricing()]);
}

const market24hPollingService = createMarket24hPollingService({
  apiGet,
  hlPost,
  fetchChartCandles: requestChartCandles,
  applyCoin24hChange,
  scheduleRender: scheduleScannerRender,
  onSnapshot: data => marketChromeChannel.publish('changes', data),
});

const {
  fetch24hChanges,
  start24hPolling,
  stop24hPolling,
} = market24hPollingService;

const topMoversService = createTopMoversService({
  apiGet,
  applyMovers: (gainers, losers) => { applyMarketMovers(gainers, losers); marketChromeChannel.publish('movers', { gainers, losers }); },
});

const {
  fetchTopMovers,
  startTopMoversPolling,
  stopTopMoversPolling,
} = topMoversService;

const mispricingService = createMispricingService({
  apiGet,
  applyMispricing: (entries) => {
    AppState.market.stockMispricing = entries;
    renderMispricing();
    marketChromeChannel.publish('mispricing', entries);
  },
});

const {
  fetchMispricing,
  startMispricingPolling,
  stopMispricingPolling,
} = mispricingService;

const preloadHintService = createPreloadHintService({
  apiPost,
  getWatchlist,
  subscribeWatchlist,
  onAcceptedWatchlist: setWatchlistRvwapHydration,
  onStop: stopWatchlistRvwapHydration,
});

const {
  startPreloadHints,
  stopPreloadHints,
} = preloadHintService;

function getCvdAlertCoins() {
  const movers = [
    ...(Array.isArray(AppState.market.topGainers) ? AppState.market.topGainers : []),
    ...(Array.isArray(AppState.market.topLosers) ? AppState.market.topLosers : []),
  ].map((entry) => entry?.coin).filter(Boolean);
  // Watch the user's watchlisted pairs too, not just the top movers. The
  // monitor de-dupes its coin list, so overlap with movers is harmless.
  return [...movers, ...getWatchlist()];
}

function getMonitoredCoins() {
  const scannerUniverse = Object.entries(AppState.market.assetSnapshots || {})
    .filter(([, snapshot]) => meetsScannerLiquidityFloor(snapshot) && isScannerSnapshotFresh(snapshot))
    .map(([coin]) => coin);
  return [...getCvdAlertCoins(), ...scannerUniverse];
}

function isCvdAlertCoin(coin) {
  const normalized = String(coin || '').toUpperCase();
  return normalized.length > 0
    && getCvdAlertCoins().some((candidate) => String(candidate).toUpperCase() === normalized);
}

function announceCvdAlert({ coin, direction }) {
  // +0.98 is a bullish extreme, -0.98 a bearish extreme.
  const message = direction === 'up'
    ? `⚡ ${coin} bullish extreme`
    : `⚡ ${coin} bearish extreme`;
  // Persist until the user clicks it — a CVD extreme is easy to miss if the
  // toast auto-dismisses while they're away from the screen.
  showToast(message, false, { persist: true });
  playAlertBeep();
}

const cvdAlertMonitor = createCvdAlertMonitor({
  getMoverCoins: getMonitoredCoins,
  fetchReadings: (coins) => apiPost('/api/cvd-scan', { coins }),
  onAlert: announceCvdAlert,
  onReadings: (readings) => {
    if (!AppState.market.cvdReadings) {
      AppState.market.cvdReadings = new Map();
    }
    if (mergeClosedCvdReadings(AppState.market.cvdReadings, readings) > 0) {
      scheduleScannerRender();
    }
  },
  shouldAlert: isCvdAlertCoin,
  isMuted: isCvdAlertsMuted,
  // Runs independent of the market radar. The backend owns candle hydration,
  // closed-1h-bar selection and oscillator computation; this monitor owns only
  // crossing state and delivery.
  getIsConnected: () => true,
});

const { start: startCvdAlertMonitor, stop: stopCvdAlertMonitor } = cvdAlertMonitor;


export {
  fetchMeta,
  refreshExchangeInfo,
  fetchCandles,
  ensureActiveCvdRefresh,
  prefetchAdjacentTimeframes,
  fetchHistoricalCandles,
  ensureRvwapSource,
  hydrateRvwapSource,
  scheduleActiveRvwapHydration,
  setWatchlistRvwapHydration,
  stopWatchlistRvwapHydration,
  cancelRvwapHydrationWork,
  cancelRvwapSourceRetries,
  syncScannerHydration,
  getScannerHydrationStatus,
  RVWAP_SOURCE_INTERVAL,
  RVWAP_SOURCE_LOOKBACK_MS,
  SCANNER_SOURCE_LOOKBACK_MS,
  fetchVWAP,
  fetchFunding,
  fetch24hChanges,
  fetchL2Snapshot,
  start24hPolling,
  stop24hPolling,
  fetchTopMovers,
  startTopMoversPolling,
  stopTopMoversPolling,
  fetchMispricing,
  startMispricingPolling,
  stopMispricingPolling,
  startPreloadHints,
  stopPreloadHints,
  startCvdAlertMonitor,
  stopCvdAlertMonitor,
};
