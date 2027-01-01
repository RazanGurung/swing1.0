/** @vitest-environment jsdom */
import { describe, it, expect, afterEach } from 'vitest';
import { showScannerDetail, hideScannerDetail } from '../scanner-detail.js';

const growth = { status: 'partial', isEligible: true, direction: 'long', sampledWallets: 3,
  verifiedWallets: 2, longAddedUsd: 200000, shortAddedUsd: 0, longReducedUsd: 0,
  changes: [{ wallet: '0x1111111111111111111111111111111111111111', beforeSize: 1, afterSize: 3, fromMs: 1791471000000, toMs: 1791471060000 }],
  shortReducedUsd: 300000, longNetUsd: 200000, shortNetUsd: -300000, longAddingWallets: 1, shortAddingWallets: 0, ageMs: 2000 };

function open(positionGrowth) {
  document.body.innerHTML = '<div id="scannerList"><div class="scanner-card"></div></div>';
  const root = document.querySelector('.scanner-card');
  root._scannerOpp = { coin: 'BTC', displayCoin: 'BTC', currentPx: 100, score: 60,
    archetype: 'WHALE ACCUMULATION', setupDirection: 'long', setupEvidence: { conflicts: [] },
    whaleData: { positionGrowth } };
  showScannerDetail(root);
  return document.getElementById('scannerDetailCard');
}

afterEach(() => hideScannerDetail());
describe('wallet position evidence in scanner detail', () => {
  it('renders additions, reductions, coverage and age even with no flow-score row', () => {
    const card = open(growth);
    const live = card.querySelector('.scanner-detail-live');
    expect(live.textContent).toContain('Sampled wallet positions');
    expect(live.textContent).toContain('LONG +$200.00K (1)');
    expect(live.textContent).toContain('2/3 sampled wallets');
    expect(live.textContent).toContain('2s old');
    expect(live.textContent).toContain('Short −$300.00K');
    expect(live.textContent).toContain('Net sampled size change');
    expect(live.textContent).toContain('Long +$200.00K · Short −$300.00K');
    expect(live.textContent).toContain('1 → 3 BTC');
    expect(live.querySelector('[title]').title).toContain('hedges on other venues');
  });

  it('shows warming and stale status without claiming position growth', () => {
    for (const status of ['warming', 'stale', 'unavailable']) {
      hideScannerDetail();
      const card = open({ ...growth, status, isEligible: false, verifiedWallets: 0 });
      expect(card.textContent).toContain(status.toUpperCase());
      expect(card.textContent).not.toContain('LONG +$');
    }
  });

  it('keeps a measured absence of additions distinct from unknown data', () => {
    const card = open({ ...growth, longAddedUsd: 0, longAddingWallets: 0, shortReducedUsd: 0, longNetUsd: 0, shortNetUsd: 0, direction: 'none' });
    expect(card.textContent).toContain('No ≥$50K wallet additions observed');
    expect(card.textContent).not.toContain('WARMING');
  });

  it('shows gross additions alongside net contraction without claiming net growth', () => {
    const card = open({ ...growth, longReducedUsd: 1e6, longNetUsd: -800000, direction: 'none' });
    expect(card.textContent).toContain('LONG +$200.00K (1)');
    expect(card.textContent).toContain('Long −$800.00K');
    expect(card.textContent).toContain('No qualifying net side growth');
    expect(card.textContent).not.toContain('No ≥$50K wallet additions observed');
  });
});
