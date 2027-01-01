/** @vitest-environment jsdom */

import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../../services/api.js', async (importOriginal) => ({
  ...await importOriginal(),
  apiGet: vi.fn(),
}));

async function loadMetadata(metadata) {
  const { apiGet } = await import('../../services/api.js');
  apiGet.mockResolvedValue(metadata);
  const meta = await import('../coin-meta.js');
  await meta.loadCoinMeta();
  return meta;
}

beforeEach(() => {
  vi.resetModules();
  vi.clearAllMocks();
  document.body.innerHTML = '';
});

describe('metadata-backed perp price precision', () => {
  it('derives decimal ticks from size precision when meta has no tickSize', async () => {
    const meta = await loadMetadata({ szDecimals: { NEAR: 1, HYPE: 2, BTC: 5, ETH: 4 } });
    expect(meta.getTickSize('NEAR')).toBe(0.00001);
    expect(meta.getTickSize('HYPE')).toBe(0.0001);
    expect(meta.getTickSize('BTC')).toBe(0.1);
    expect(meta.getTickSize('ETH')).toBe(0.01);
  });

  it('preserves zero size decimals and the six-decimal perp price allowance', async () => {
    const meta = await loadMetadata({ szDecimals: { SMALL: 0 } });
    const { getHyperliquidPriceDecimals } = await import('../../utils/format.js');
    expect(meta.getCoinDecimals('SMALL')).toBe(0);
    expect(meta.getTickSize('SMALL')).toBe(0.000001);
    expect(getHyperliquidPriceDecimals(0.001234, 'SMALL')).toBe(6);
  });

  it('retains explicit tick metadata and defaults for unknown assets', async () => {
    const meta = await loadMetadata({ szDecimals: { 'xyz:TEST': 2 }, tickSizes: { 'xyz:TEST': 0.01 } });
    expect(meta.getTickSize('xyz:TEST')).toBe(0.01);
    expect(meta.getTickSize('UNKNOWN')).toBe(0.001);
  });

  it('shows four decimal places in a NEAR ladder and picks the displayed price exactly', async () => {
    await import('../../ui/tabs.js');
    await loadMetadata({ szDecimals: { NEAR: 1 } });
    const { AppState } = await import('../store.js');
    const { renderDomLadder, noteDomBookCoin, domLadderPick, resetDomScaleState } = await import('../../render/dom-ladder.js');
    resetDomScaleState();
    document.body.innerHTML = '<div id="domLadderList"></div><input id="priceInput">';
    AppState.trading.currentCoin = 'NEAR';
    AppState.trading.currentOrderType = 'limit';
    AppState.market.book = {
      bids: [{ px: 2.1234, sz: 10 }, { px: 2.1233, sz: 20 }],
      asks: [{ px: 2.1236, sz: 15 }, { px: 2.1237, sz: 25 }],
    };
    AppState.market.allMids = {};
    noteDomBookCoin('NEAR');
    renderDomLadder();
    const rows = Array.from(document.querySelectorAll('#domLadderList .book-row'));
    expect(rows[12].querySelector('.dom-price').textContent).toBe('2.1235');
    expect(rows[0].querySelector('.dom-price').textContent).toBe('2.1295');
    domLadderPick(rows[12].dataset.arg);
    expect(document.getElementById('priceInput').value).toBe('2.1235');
  });

  it('keeps neighboring four-decimal NEAR prints in separate activity buckets', async () => {
    await loadMetadata({ szDecimals: { NEAR: 1 } });
    const { normalizeTradeBatch } = await import('../market-trades.js');
    const { ingestDomTrades, getDomTradeActivity } = await import('../dom-ladder-state.js');
    const market = {};
    const now = Date.now();
    ingestDomTrades(market, 'NEAR', normalizeTradeBatch(market, 'NEAR', [
      { px: '2.1231', sz: '10', side: 'B', time: now, tid: 1 },
      { px: '2.1232', sz: '20', side: 'A', time: now, tid: 2 },
    ], now));
    const prices = Array.from(getDomTradeActivity(market, 'NEAR').values()).map((entry) => entry.px);
    expect(prices).toEqual([2.1231, 2.1232]);
  });

  it('keeps every visible row valid when the ladder straddles a price decade', async () => {
    await loadMetadata({ szDecimals: { NEAR: 1 } });
    const { AppState } = await import('../store.js');
    const { renderDomLadder, noteDomBookCoin, resetDomScaleState } = await import('../../render/dom-ladder.js');
    const { roundPriceToTick } = await import('../../services/trading-service-helpers.js');
    resetDomScaleState();
    document.body.innerHTML = '<div id="domLadderList"></div>';
    AppState.trading.currentCoin = 'NEAR';
    AppState.market.allMids = {};
    AppState.market.book = { bids: [{ px: 9.9998, sz: 10 }], asks: [{ px: 10, sz: 15 }] };
    noteDomBookCoin('NEAR');
    renderDomLadder();
    const prices = Array.from(document.querySelectorAll('#domLadderList .book-row')).map(row => Number(row.dataset.arg));
    expect(prices.some(price => price > 10)).toBe(true);
    for (const price of prices) expect(roundPriceToTick(price, 'NEAR')).toBe(price);
  });

  it.each([0, 1, 2, 3, 4, 5, 6])('keeps displayed rows valid across magnitudes with szDecimals=%i', async (szDecimals) => {
    await loadMetadata({ szDecimals: { TEST: szDecimals } });
    const { AppState } = await import('../store.js');
    const { renderDomLadder, noteDomBookCoin, resetDomScaleState } = await import('../../render/dom-ladder.js');
    const { roundPriceToTick } = await import('../../services/trading-service-helpers.js');
    document.body.innerHTML = '<div id="domLadderList"></div>';
    AppState.trading.currentCoin = 'TEST';
    AppState.market.allMids = {};
    noteDomBookCoin('TEST');
    for (const mid of [0.001234, 0.012345, 0.12345, 1.2345, 9.9999, 10.0005, 99.999,
      100.005, 999.99, 1000.05, 9999.9, 10000.5, 99999.5, 100001, 123456]) {
      resetDomScaleState();
      AppState.market.book = { bids: [{ px: mid, sz: 10 }], asks: [{ px: mid, sz: 10 }] };
      renderDomLadder();
      const rows = Array.from(document.querySelectorAll('#domLadderList .book-row'));
      for (const row of rows) {
        const price = Number(row.dataset.arg);
        if (!(price > 0)) continue;
        expect(Number(row.querySelector('.dom-price').textContent)).toBe(price);
        expect(roundPriceToTick(price, 'TEST'), `mid=${mid}, row=${price}`).toBe(price);
        if (!Number.isInteger(price)) {
          const text = String(price);
          expect(text.split('.')[1]?.length || 0).toBeLessThanOrEqual(6 - szDecimals);
          expect(text.replace('.', '').replace(/^0+/, '').replace(/0+$/, '').length).toBeLessThanOrEqual(5);
        }
      }
    }
  });
});
