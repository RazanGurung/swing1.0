import { createMarketReferenceDataService } from './market-reference-data.js';
import { hlPost, fetchWithDedup, apiPost } from './api.js';
import { getWalletAddress } from '../state/account-selectors.js';
import { getCurrentCoin } from '../state/trading-selectors.js';
import { findAssetCtx } from '../state/market-state.js';
import { getDex } from '../utils/helpers.js';
import { fetchChartCandles as requestChartCandles } from './chart-data.js';
import { updateExchangeHtml, applyVwapResult } from '../ui/market-reference-ui.js';

const marketReferenceDataService = createMarketReferenceDataService({
  getCurrentCoin,
  getWalletAddress,
  getDex,
  findAssetCtx,
  hlPost,
  fetchWithDedup,
  apiPost,
  fetchChartCandles: requestChartCandles,
  updateExchangeHtml,
  applyVwapResult,
});

const {
  refreshExchangeInfo,
  fetchMeta,
  fetchVWAP,
  fetchFunding,
} = marketReferenceDataService;

export { refreshExchangeInfo, fetchMeta, fetchVWAP, fetchFunding };
