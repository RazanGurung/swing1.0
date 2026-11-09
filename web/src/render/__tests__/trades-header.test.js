/** @vitest-environment jsdom */
import { beforeEach, describe, expect, it } from 'vitest';
import { AppState } from '../../state/store.js';
import { renderOrderFlow } from '../trades.js';
import { observeDomBook, ingestDomPressureTrades } from '../../state/dom-pressure.js';
import { mergeLiveBook } from '../../state/market-book.js';

const book = { bids: [{ px: 100, sz: 3 }, { px: 99.95, sz: 3 }], asks: [{ px: 100.02, sz: 1 }, { px: 100.07, sz: 1 }] };
function cover(now) {
  for (let t = now - 31000; t <= now; t += 1000) observeDomBook(AppState.market, 'BTC', book, 1, t);
  mergeLiveBook(AppState.market, 'BTC', book, { kind: 'fast', time: now, now });
}
const el = id => document.getElementById(id);

beforeEach(() => {
  document.body.innerHTML = '<div class="book-panel"><span id="domFlowBar" class="dom-pressure-meter"></span><span id="domFlowStatus"></span><span id="domWhaleFlowBar" class="dom-pressure-meter"></span><span id="domWhaleStatus"></span></div>';
  document.body.classList.remove('classic-theme');
  AppState.trading.currentCoin = 'BTC';
  Object.assign(AppState.connection, { marketEpoch: 1, marketState: 'connected', marketUpstreamConnected: true, marketLastTickAt: Date.now(), acceptedTradeCoins: ['BTC'] });
  AppState.market.domPressureCache = new Map();
  AppState.market.bookFeedCache = new Map();
  AppState.market.flowMetaCache = new Map();
});

describe('visual DOM pressure header', () => {
  it('renders relative bars without hover details and leaves scanner samples untouched', () => {
    const now = Date.now();
    cover(now);
    const scannerFlow = AppState.market.orderFlow = { buyVol: 1, sellVol: 999, sampleCount: 500 };
    ingestDomPressureTrades(AppState.market, 'BTC', Array.from({ length: 8 }, (_, i) => ({ time: now - 1000, px: 100, sz: 1000, side: i < 6 ? 'B' : 'A' })), 1, now);
    renderOrderFlow();
    expect(el('domFlowStatus').textContent).toBe('');
    expect(el('domWhaleStatus').textContent).toBe('');
    expect(el('domFlowBar').style.background).toContain('75.0%');
    expect(el('domWhaleFlowBar').style.background).toContain('75.0%');
    expect(el('domBookBar')).toBeNull();
    expect(el('domBookStatus')).toBeNull();
    expect(el('domFlowBar').hasAttribute('title')).toBe(false);
    expect(el('domWhaleFlowBar').getAttribute('aria-label')).toContain('75% buy');
    expect(document.body.textContent).not.toContain('$600');
    expect(AppState.market.orderFlow).toBe(scannerFlow);
    expect(el('domInspect')).toBeNull();
  });

  it('distinguishes balanced activity from an empty whale sample', () => {
    const now = Date.now();
    cover(now);
    ingestDomPressureTrades(AppState.market, 'BTC', Array.from({ length: 6 }, (_, i) => ({ time: now, px: 100, sz: 1, side: i % 2 ? 'A' : 'B' })), 1, now);
    renderOrderFlow();
    expect(el('domFlowStatus').textContent).toBe('');
    expect(el('domWhaleStatus').textContent).toBe('NO SAMPLE');
    expect(el('domWhaleFlowBar').style.background).toBe('var(--bg3)');
    expect(el('domResponse')).toBeNull();
  });

  it('renders one qualifying whale immediately at full meter opacity and excludes subthreshold prints', () => {
    const now = Date.now();
    cover(now);
    ingestDomPressureTrades(AppState.market, 'BTC', [
      { time: now, px: 100, sz: 1000, side: 'B' },
      { time: now, px: 100, sz: 999.99, side: 'A' },
    ], 1, now);
    renderOrderFlow();
    expect(el('domWhaleFlowBar').style.background).toContain('100.0%');
    expect(el('domWhaleFlowBar').style.opacity).toBe('1');
    expect(el('domWhaleStatus').textContent).toBe('THIN SAMPLE');
    ingestDomPressureTrades(AppState.market, 'BTC', [{ time: now, px: 100, sz: 3000, side: 'A' }], 1, now);
    renderOrderFlow();
    expect(el('domWhaleFlowBar').style.background).toContain('25.0%');
    expect(el('domWhaleFlowBar').style.opacity).toBe('1');
    expect(document.body.textContent).not.toMatch(/BUY|SELL|LEAN|PRESSURE|BALANCED/);
  });

  it('mutes incomplete and thin samples, and reports offline on disconnect', () => {
    const now = Date.now();
    observeDomBook(AppState.market, 'BTC', book, 1, now);
    ingestDomPressureTrades(AppState.market, 'BTC', [{ time: now, px: 100, sz: 1, side: 'B' }], 1, now);
    renderOrderFlow();
    expect(el('domFlowStatus').textContent).toBe('WARMING');
    cover(now);
    renderOrderFlow();
    // Existing startup coverage must not be backdated by arriving older quotes.
    expect(el('domFlowStatus').textContent).toBe('WARMING');
    AppState.market.domPressureCache.clear();
    cover(now);
    ingestDomPressureTrades(AppState.market, 'BTC', [{ time: now, px: 100, sz: 1, side: 'B' }], 1, now);
    renderOrderFlow();
    expect(el('domFlowStatus').textContent).toBe('THIN SAMPLE');
    AppState.connection.marketUpstreamConnected = false;
    renderOrderFlow();
    expect(el('domFlowStatus').textContent).toBe('OFFLINE');
    expect(el('domResponse')).toBeNull();
  });
});
