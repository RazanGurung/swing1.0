/**
 * Top bar - market/account display updates
 */

import { AppState } from '../state/store.js';
import { getPriceFeed } from '../state/strategy-host.js';
import { updateSummary } from './ticket-actions.js';
import { fmtPrice } from '../utils/format.js';
import { renderTopPrice, updateDocumentTitle } from './market-display.js';
import { getTicketFieldElements } from './ticket-fields.js';
import { scheduleFrame } from '../utils/frame.js';

let lastTopBarPriceKey = '';
let topBarFlushPending = false;
let topBarGeneration = 0;

function buildPriceKey(coin, price) {
  if (!(price > 0)) return `${coin || ''}:—`;
  return `${coin || ''}:${fmtPrice(price, coin) || String(price)}`;
}

function flushTopBar() {
  const currentCoin = AppState.trading.currentCoin;
  const currentPrice = AppState.trading.currentPrice;
  const priceKey = buildPriceKey(currentCoin, currentPrice);
  const priceChanged = priceKey !== lastTopBarPriceKey;
  lastTopBarPriceKey = priceKey;

  if (priceChanged) {
    renderTopPrice(currentPrice, currentCoin, fmtPrice);
    updateDocumentTitle(currentCoin, currentPrice, fmtPrice);

    const { priceInput } = getTicketFieldElements();
    if (priceInput) {
      priceInput.placeholder = currentPrice ? fmtPrice(currentPrice, currentCoin) : '—';
    }
    // Ticket margin/size text depends on mark; recompute only when the
    // displayed price actually moved.
    updateSummary();
  }
}

function updateTopBar({ force = false } = {}) {
  if (force) {
    topBarGeneration += 1;
    topBarFlushPending = false;
    lastTopBarPriceKey = '';
    flushTopBar();
    return;
  }

  // requestAnimationFrame does not run while the document is hidden, so a
  // queued paint would freeze the live price in the browser tab. Write the
  // title on the tick itself. On-screen DOM still waits for the next frame.
  if (typeof document !== 'undefined' && document.hidden) {
    updateDocumentTitle(
      AppState.trading.currentCoin,
      AppState.trading.currentPrice,
      fmtPrice,
    );
  }

  // Display the latest tick on the next paint; never hold a changed price
  // behind a fixed timer. State and strategy consumers still update immediately.
  if (topBarFlushPending) return;
  topBarFlushPending = true;
  const generation = topBarGeneration;
  scheduleFrame(() => {
    if (generation !== topBarGeneration) return;
    topBarFlushPending = false;
    flushTopBar();
  });
}

function syncPriceConsumers(coin, price, { refreshTopBar = false, forceTopBar = false } = {}) {
  if (refreshTopBar) updateTopBar({ force: forceTopBar === true });
  if (!coin || !Number.isFinite(price) || price <= 0) return;
  const priceFeed = getPriceFeed();
  if (typeof priceFeed?.update === 'function') {
    priceFeed.update(coin, price);
  }
}

export {
  updateTopBar,
  syncPriceConsumers,
};
