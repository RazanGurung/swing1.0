/**
 * UI state - low-level UI toggles and tab state helpers
 */

import { AppState, setHideValues } from '../state/store.js';
import { setDesiredMarketSubscription } from '../state/market-subscription-state.js';
import { updateTabCounts } from './account-tab-counts.js';
import { renderFills } from './fills.js';
import { renderFundingTable } from './funding.js';
import { renderOpenOrders, renderOpenOrdersIncremental } from './orders.js';
import { renderPositions, renderPositionsIncremental } from './positions.js';
import { renderTrades } from './trades.js';
import { renderSignalRadar } from '../ui/signal-radar.js';
import { updateBalanceDisplay } from '../ui/account-ui.js';
import { fetchNewsConfig, startNewsPolling, stopNewsPolling } from '../services/news-service.js';
import { subscribeMarket } from '../streams/market-ws.js';
import { syncLayoutDensity, setMobileView } from '../ui/layout-density.js';
import { toggleMoversCollapsed } from '../ui/layout-prefs.js';

function toggleHide() {
  setHideValues(!AppState.ui.hideValues);
  
  const $ = id => document.getElementById(id);
  const btn = $('hideValuesBtn');
  if (btn) {
    const hidden = AppState.ui.hideValues;
    btn.textContent = hidden ? 'Show $' : 'Hide $';
    btn.setAttribute('aria-pressed', hidden ? 'true' : 'false');
    btn.title = hidden ? 'Show account dollar values' : 'Hide account dollar values';
  }
  
  renderPositions();
  renderOpenOrders();
  updateBalanceDisplay();
}

function setMarketRadarState(visible) {
  AppState.ui.marketRadarVisible = visible === true;
  AppState.ui.marketRadarConnected = visible === true;
}

function toggleMarketRadar() {
  const nextVisible = AppState.ui.marketRadarVisible !== true;
  setMarketRadarState(nextVisible);
  setDesiredMarketSubscription();
  subscribeMarket().catch?.(() => {});
  renderSignalRadar();

  const layoutEl = document.getElementById('mainLayout');
  if (layoutEl) {
    syncMainGridLayout(layoutEl);
  }

  if (nextVisible) {
    fetchNewsConfig().catch((error) => {
      console.warn('News config fetch failed:', error);
    }).finally(() => {
      startNewsPolling();
      renderSignalRadar();
    });
  } else {
    stopNewsPolling();
  }

  // Lightweight Charts owns its container ResizeObserver. Avoid scheduling a
  // second full chart/overlay render for this grid-column change; the normal
  // live render lane refreshes overlays without blocking the toggle frame.
}

function syncMainGridLayout(layoutEl = document.getElementById('mainLayout')) {
  if (!layoutEl) return;
  if (layoutEl.classList.contains('is-mobile') || layoutEl.dataset.mobileView) return;

  const isTradingHidden = layoutEl.classList.contains('trading-hidden');
  const isScannerHidden = layoutEl.classList.contains('scanner-hidden');

  const cols = [];
  if (!isScannerHidden) cols.push('var(--col-scanner)');
  cols.push('minmax(var(--chart-min, 320px), 1fr)');
  cols.push('var(--col-book)');
  if (!isTradingHidden) cols.push('var(--col-order)');

  layoutEl.style.gridTemplateColumns = cols.join(' ');
}

function setTradingPanelState(visible) {
  AppState.ui.tradingPanelVisible = visible === true;
  window.tradingPanelVisible = AppState.ui.tradingPanelVisible;

  const layoutEl = document.getElementById('mainLayout');
  if (layoutEl) {
    layoutEl.classList.toggle('trading-hidden', !AppState.ui.tradingPanelVisible);
    syncMainGridLayout(layoutEl);
  }

  const btn = document.getElementById('tradingToggleBtn');
  if (btn) {
    const on = AppState.ui.tradingPanelVisible;
    btn.classList.toggle('connected', on);
    btn.classList.toggle('disconnected', !on);
    btn.textContent = 'Trade';
    btn.setAttribute('aria-pressed', on ? 'true' : 'false');
    btn.title = on ? 'Hide order entry & positions' : 'Show order entry & positions';
  }

}

function toggleTradingPanel() {
  const nextVisible = AppState.ui.tradingPanelVisible !== true;
  setTradingPanelState(nextVisible);
}

function setScannerPanelState(visible) {
  AppState.ui.scannerPanelVisible = visible === true;
  window.scannerPanelVisible = AppState.ui.scannerPanelVisible;

  const layoutEl = document.getElementById('mainLayout');
  if (layoutEl) {
    layoutEl.classList.toggle('scanner-hidden', !AppState.ui.scannerPanelVisible);
    syncMainGridLayout(layoutEl);
  }

  const btn = document.getElementById('scanToggleBtn');
  if (btn) {
    const on = AppState.ui.scannerPanelVisible;
    btn.classList.toggle('connected', on);
    btn.classList.toggle('disconnected', !on);
    btn.textContent = 'Scan';
    btn.setAttribute('aria-pressed', on ? 'true' : 'false');
    btn.title = on ? 'Hide market scanner' : 'Show market scanner';
  }

  if (AppState.ui.scannerPanelVisible) {
    import('./scanner.js').then((m) => m.renderScanner?.()).catch?.(() => {});
  } else {
    import('./scanner-detail.js').then((m) => m.hideScannerDetail?.()).catch?.(() => {});
  }
}

function toggleScannerPanel() {
  const nextVisible = AppState.ui.scannerPanelVisible !== true;
  setScannerPanelState(nextVisible);
}

function switchTab(tabName) {
  document.querySelectorAll('.bottom-tab').forEach((tab) => {
    tab.classList.toggle('active', tab.dataset.tab === tabName);
  });
  
  if (tabName === 'positions') {
    renderPositionsIncremental();
  } else if (tabName === 'orders') {
    renderOpenOrdersIncremental();
  } else if (tabName === 'trades') {
    renderTrades();
  } else if (tabName === 'fills') {
    renderFills();
  } else if (tabName === 'funding') {
    renderFundingTable();
  }
  
}


export {
  toggleHide,
  toggleMarketRadar,
  toggleTradingPanel,
  toggleScannerPanel,
  setScannerPanelState,
  switchTab,
  updateTabCounts,
  setMobileView,
  syncLayoutDensity,
  toggleMoversCollapsed,
};
