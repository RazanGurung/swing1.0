import { AppState, setExchangeLeverage } from '../state/store.js';
import { findAssetCtx, getAssetSnapshot, setActiveAssetCtx, setMarketPrice, setMarketVwapData } from '../state/market-state.js';
import { getCurrentPrice } from '../state/trading-selectors.js';
import { fmtVol } from '../utils/format.js';
import { updateSizeSliderMax } from './account-ui.js';
import { syncLeverageControls } from './market-display.js';
import { syncPriceConsumers } from './topbar.js';
const $ = id => document.getElementById(id);

/**
 * Apply a resolved price to state and notify UI consumers.
 */
function applyResolvedPrice(coin, price) {
  if (!coin || !Number.isFinite(price) || price <= 0) return;
  setMarketPrice(coin, price);
  syncPriceConsumers(coin, price, { refreshTopBar: coin === AppState.trading.currentCoin });
}

function applyExchangeLeverage(coin, leverage) {
  if (!Number.isFinite(leverage) || leverage <= 0) return;
  setExchangeLeverage(coin, leverage);
  syncLeverageControls(leverage);
  updateSizeSliderMax();
}

function updateFundingDisplay(coin, funding = null, ctx = null) {
  const cell = $('fundingVal');
  if (!cell || coin !== AppState.trading.currentCoin) return;
  const snapshotFunding = getAssetSnapshot(coin)?.funding;
  let ratePct = null;
  let source = 'Current predicted hourly funding used by the scanner';
  // Use the scanner's current snapshot before settled funding history.
  if (snapshotFunding != null && Number.isFinite(Number(snapshotFunding))) {
    ratePct = Number(snapshotFunding);
  } else if (ctx?.funding != null && Number.isFinite(Number(ctx.funding))) {
    ratePct = Number(ctx.funding) * 100;
  } else if (Array.isArray(funding) && funding.length > 0) {
    const lastRate = funding[funding.length - 1]?.fundingRate;
    if (lastRate != null && Number.isFinite(Number(lastRate))) {
      ratePct = Number(lastRate) * 100;
      source = 'Last settled hourly funding; current predicted funding is unavailable';
    }
  } else if (funding != null && !Array.isArray(funding) && Number.isFinite(Number(funding))) {
    ratePct = Number(funding);
    source = 'Last settled hourly funding; current predicted funding is unavailable';
  }
  cell.textContent = ratePct === null ? '—' : ratePct.toFixed(4) + '% / hour';
  cell.title = ratePct === null ? 'Funding unavailable' : source;
  cell.style.color = 'var(--text2)';
}

/**
 * Update the exchange metadata display (volume, OI, funding, leverage).
 */
function updateExchangeHtml(coin, meta, funding, activeAssetData) {
  const currentCoin = AppState.trading.currentCoin;
  if (coin !== currentCoin) return;

  let resolvedPrice = getCurrentPrice();
  const ctx = findAssetCtx(meta, coin);
  if (ctx) setActiveAssetCtx(coin, ctx);

  const metaMarkPx = parseFloat(ctx?.markPx || 0);
  const activeMarkPx = parseFloat(activeAssetData?.markPx || 0);
  resolvedPrice = resolvedPrice || metaMarkPx || activeMarkPx;

  if (resolvedPrice > 0) {
    applyResolvedPrice(coin, resolvedPrice);
  }

  if ($('oiVal') && ctx) {
    const oiPrice = resolvedPrice || metaMarkPx || activeMarkPx;
    const openInterest = parseFloat(ctx.openInterest || 0);
    if (oiPrice > 0 && openInterest > 0) {
      $('oiVal').textContent = fmtVol(openInterest * oiPrice);
    } else if (openInterest > 0) {
      $('oiVal').textContent = fmtVol(openInterest);
    }
  }

  updateFundingDisplay(coin, funding, ctx);

  const leverage = parseInt(activeAssetData?.leverage, 10);
  if (Number.isFinite(leverage) && leverage > 0) {
    applyExchangeLeverage(coin, leverage);
  }
}

/**
 * Apply VWAP results to state.
 */
function applyVwapResult(result) {
  if (!result) return;
  setMarketVwapData(result);
}


export { applyResolvedPrice, applyExchangeLeverage, updateFundingDisplay, updateExchangeHtml, applyVwapResult };
