/** @vitest-environment jsdom */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AppState } from '../../state/store.js';
import { normalizeWhalePositionGrowth } from '../../services/whale-position-growth.js';
import { createWhaleWalletSample, renderWhaleWalletFeed } from '../whale-wallets.js';
import { showScannerDetail, refreshScannerDetail, hideScannerDetail } from '../scanner-detail.js';

const now = Date.now();
const address = '0x1111111111111111111111111111111111111111';
const sample = {
  exposureWallets: 1, longExposureUsd: 300_000, shortExposureUsd: 0, exposureStatus: 'ready', comparisonWallets: 1,
  longReducingWallets: 0, shortReducingWallets: 0, openedWallets: 0, closedWallets: 0, flippedWallets: 0,
  longAddingWallets: 1, shortAddingWallets: 0,
  longLargestShare: 1, shortLargestShare: 0, longNetExLargestUsd: 0, shortNetExLargestUsd: 0, minSpanMs: 60_000, maxSpanMs: 60_000,
  wallets: [{ wallet: address, status: 'verified', beforeSize: 1, afterSize: 3, exposureEligible: true, comparisonEligible: true, fromMs: now-60_000, toMs: now }],
};

afterEach(() => { hideScannerDetail(); vi.useRealTimers(); AppState.market.whalePositionCache = new Map(); });
describe('wallet sample inspection', () => {
  it('shows current holdings, participation, concentration and every copyable address', () => {
    const section = createWhaleWalletSample(sample, 'BTC');
    expect(section.textContent).toContain('Long $300.00K');
    expect(section.textContent).toContain('Long 1/0');
    expect(section.textContent).toContain('Long 100%');
    expect(section.textContent).toContain('1.0m–1.0m');
    expect(section.querySelector('input').value).toBe(address);
    expect(section.querySelector('input').readOnly).toBe(true);
    expect(section.textContent).toContain('1 → 3 BTC');
    expect(section.textContent).toContain('UTC');
  });

  it('keeps the expanded list, address focus and selection through live refresh', () => {
    document.body.innerHTML = '<div class="scanner-card" tabindex="0"></div>';
    const root = document.querySelector('.scanner-card');
    root._scannerOpp = { coin: 'BTC', score: 60, setupEvidence: {}, whaleData: { positionGrowth: {
      sample, isEligible: false, status: 'warming', sampledWallets: 1, verifiedWallets: 0 } } };
    showScannerDetail(root);
    document.querySelector('.whale-wallet-details').open = true;
    const input = document.querySelector('.whale-wallet-address');
    input.focus(); input.setSelectionRange(0, 42);
    refreshScannerDetail(root);
    expect(document.querySelector('.whale-wallet-details').open).toBe(true);
    expect(document.activeElement.value).toBe(address);
    expect(document.activeElement.selectionEnd).toBe(42);
    document.activeElement.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    expect(document.getElementById('scannerDetailCard').hidden).toBe(true);
  });

  it('keeps wallet inspection open after expanding, leaving and refreshing, with explicit dismissal', () => {
    vi.useFakeTimers();
    document.body.innerHTML = '<div class="scanner-card" tabindex="0"></div><button id="outside">Outside</button>';
    const root = document.querySelector('.scanner-card');
    root._scannerOpp = { coin: 'BTC', score: 60, setupEvidence: {}, whaleData: { positionGrowth: {
      sample, isEligible: false, status: 'warming', sampledWallets: 1, verifiedWallets: 0 } } };
    showScannerDetail(root);
    const detail = document.getElementById('scannerDetailCard');
    const summary = detail.querySelector('summary');
    summary.focus();
    summary.click();
    expect(detail.querySelector('details').open).toBe(true);
    detail.scrollTop = 180;
    document.getElementById('outside').focus();
    vi.advanceTimersByTime(5000);
    refreshScannerDetail(root);
    expect(detail.hidden).toBe(false);
    expect(detail.querySelector('details').open).toBe(true);
    expect(detail.scrollTop).toBe(180);
    detail.querySelector('.scanner-detail-close').click();
    expect(detail.hidden).toBe(true);
    showScannerDetail(root);
    document.getElementById('outside').click();
    expect(detail.hidden).toBe(true);
    showScannerDetail(root);
    expect(detail.hidden).toBe(false);
  });

  it('preserves keyboard focus on the wallet disclosure through a live refresh', () => {
    document.body.innerHTML = '<div class="scanner-card" tabindex="0"></div>';
    const root = document.querySelector('.scanner-card');
    root._scannerOpp = { coin: 'BTC', score: 60, setupEvidence: {}, whaleData: { positionGrowth: {
      sample, isEligible: false, status: 'warming', sampledWallets: 1, verifiedWallets: 0 } } };
    showScannerDetail(root);
    document.querySelector('.whale-wallet-details > summary').focus();
    refreshScannerDetail(root);
    expect(document.activeElement).toBe(document.querySelector('.whale-wallet-details > summary'));
    document.activeElement.click();
    expect(document.querySelector('.whale-wallet-details').open).toBe(true);
  });

  it('lists unverified wallets without fabricated size readings', () => {
    const section = createWhaleWalletSample({ ...sample, exposureWallets: 0, comparisonWallets: 0,
      wallets: [{ wallet: address, status: 'unavailable', exposureEligible: false, comparisonEligible: false }] }, 'BTC', {});
    expect(section.textContent).toContain('UNAVAILABLE');
    expect(section.textContent).not.toContain('1 → 3');
    expect(section.textContent).not.toContain('Largest addition share');
  });
});

describe('observed wallet feed', () => {
  it('renders one historical transition across repeated paints and hides old-epoch evidence', () => {
    document.body.innerHTML = '<div id="whaleWalletFeed"></div>';
    const event = { id: `BTC:${address}:${now-60_000}:${now}`, wallet: address, coin: 'BTC', kind: 'add-long',
      beforeSize: 1, afterSize: 3, fromMs: now-60_000, toMs: now, price: 100_000, quoteMs: now };
    const raw = { version: 2, source: 'hyperliquid-clearinghouse', coin: 'BTC', revision: 1, asOfMs: now, status: 'ready', sampledWallets: 1,
      verifiedWallets: 1, oldestObservationMs: now-60_000, verifiedThroughMs: now,
      longAddedUsd: 200_000, shortAddedUsd: 0, longReducedUsd: 0, shortReducedUsd: 0,
      longNetUsd: 200_000, shortNetUsd: 0, longAddingWallets: 1, shortAddingWallets: 0,
      sample: { ...sample, version: 1, price: 100_000, quoteMs: now, events: [event] } };
    expect(normalizeWhalePositionGrowth(raw, now, 'BTC').sample).not.toBeNull();
    Object.assign(AppState.connection, { marketState: 'connected', marketEpoch: 3, acceptedTradeCoins: ['BTC'] });
    AppState.market.whalePositionCache = new Map([['BTC', { raw, revision: 1, marketEpoch: 3 }]]);
    renderWhaleWalletFeed(now); renderWhaleWalletFeed(now);
    expect(document.querySelectorAll('[data-event-id]')).toHaveLength(1);
    expect(document.getElementById('whaleWalletFeed').textContent).toContain('ADD LONG');
    expect(document.getElementById('whaleWalletFeed').textContent).toContain('+$200.00K');
    AppState.connection.marketEpoch = 4;
    renderWhaleWalletFeed(now);
    expect(document.querySelectorAll('[data-event-id]')).toHaveLength(0);
  });
});
