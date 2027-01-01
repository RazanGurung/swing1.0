/** @vitest-environment jsdom */

import { describe, it, expect, beforeEach, vi } from 'vitest';
import { renderScanner, scheduleScannerRender, setScannerView, getIntensityGradientColor } from '../scanner.js';
import { hideScannerDetail } from '../scanner-detail.js';
import * as scannerService from '../../services/scanner-service.js';
import * as rvwapSourceService from '../../services/rvwap-source-service.js';
import { AppState } from '../../state/store.js';

describe('scanner rendering', () => {
  it('coalesces high-frequency ticks into one evaluation per second', async () => {
    vi.useFakeTimers();
    document.body.innerHTML = '<div id="scannerList"></div>';
    AppState.ui.scannerPanelVisible = true;
    const spy = vi.spyOn(scannerService, 'evaluateMarketUniverse').mockReturnValue([]);
    try {
      renderScanner();
      spy.mockClear();
      for (let i = 0; i < 100; i++) scheduleScannerRender();
      await vi.advanceTimersByTimeAsync(500);
      expect(spy).not.toHaveBeenCalled();
      await vi.advanceTimersByTimeAsync(550);
      expect(spy).toHaveBeenCalledTimes(1);
    } finally {
      spy.mockRestore();
      vi.useRealTimers();
    }
  });

  beforeEach(() => {
    hideScannerDetail();
    document.body.innerHTML = `
      <div id="mainLayout" class="main">
        <div class="panel scanner-panel" data-panel="scanner">
          <div class="scanner-sub-tabs">
            <button id="scannerTabOpps" class="active">OPPS</button>
            <button id="scannerTabFeeds">FEEDS</button>
            <button id="scannerTabNews">NEWS</button>
          </div>
          <div id="scannerNewsPanel" style="display:none;"><div id="signalNewsFeed"></div></div>
          <div id="scannerTableHeader"></div>
          <div id="scannerList"></div>
          <div id="scannerFeedsList" style="display:none;">
            <div id="liquidationsList"></div>
            <div id="mispricingList"></div>
          </div>
        </div>
      </div>
    `;

    AppState.market.assetSnapshots = {
      BTC: { change: '8.5', dayNtlVlm: 100_000_000, oi: 60_000_000, funding: 0.002, markPx: 84000 },
      ETH: { change: '-6.2', dayNtlVlm: 50_000_000, oi: 60_000_000, funding: -0.015, markPx: 3100 },
    };
    AppState.market.allMids = { BTC: '84020', ETH: '3098' };
    AppState.market.liquidationCache = new Map();
    AppState.ui.scannerPanelVisible = true;
    AppState.trading.currentCoin = 'BTC';
  });

  it('renders ranked opportunities into DOM nodes with data attributes', () => {
    renderScanner();

    const list = document.getElementById('scannerList');
    expect(list).not.toBeNull();
    const rows = list.querySelectorAll('.scanner-card');
    expect(rows.length).toBe(2);

    const firstCard = rows[0];
    expect(firstCard.getAttribute('data-action')).toBe('switchCoin');
    expect(firstCard.getAttribute('data-arg')).toBe('BTC');
    expect(firstCard.classList.contains('active-coin')).toBe(true);
    expect(firstCard.querySelector('.scanner-card-badge')?.textContent).toMatch(/^\d+$/);
    expect(firstCard.querySelector('.scanner-card-status')?.textContent).toBe('PROV');
    expect(firstCard.querySelector('.scanner-card-meter-fill')?.style.width).toBe(`${Number(firstCard.querySelector('.scanner-card-badge')?.textContent) * 10}%`);
    expect(firstCard.querySelector('.scanner-card-evidence')?.textContent).toContain('core inputs');
    expect(firstCard._scannerDetailText).toContain('Input coverage:');
    expect(firstCard._scannerDetailText).not.toContain('Current Predicted Funding:');

  });

  it('keeps expired high-liquidity snapshots out of background hydration capacity', () => {
    const now = Date.now();
    AppState.market.assetSnapshots = Object.fromEntries(Array.from({ length: 90 }, (_, i) =>
      [`OLD${i}`, { markPx: 100, oi: 1e9, dayNtlVlm: 1e9, updatedAt: now - 6 * 60_000 }]));
    AppState.market.assetSnapshots.FRESH = { markPx: 100, change: 8.5, oi: 60e6, dayNtlVlm: 100e6, updatedAt: now };
    const spy = vi.spyOn(rvwapSourceService, 'syncScannerHydration').mockImplementation(() => {});
    try {
      renderScanner();
      expect(spy).toHaveBeenCalledWith(['FRESH']);
      expect([...document.querySelectorAll('.scanner-card')].map(card => card.dataset.arg)).toEqual(['FRESH']);
    } finally { spy.mockRestore(); }
  });

  it('excludes a selected low-OI ticker even when its daily volume is high', () => {
    AppState.market.assetSnapshots.LOW_OI = {
      change: '25.0', dayNtlVlm: 250_000_000, oi: 11_000_000, markPx: 1,
    };
    AppState.trading.currentCoin = 'LOW_OI';

    renderScanner();

    expect([...document.querySelectorAll('#scannerList .scanner-card')]
      .map((card) => card.getAttribute('data-arg'))).toEqual(expect.not.arrayContaining(['LOW_OI']));
  });

  it('ranks all opportunities strictly by opportunity score descending', () => {
    renderScanner();

    const list = document.getElementById('scannerList');
    const rows = list.querySelectorAll('.scanner-card');
    expect(rows.length).toBe(2);

    const firstScoreText = rows[0].querySelector('.scanner-card-badge')?.textContent || '';
    const secondScoreText = rows[1].querySelector('.scanner-card-badge')?.textContent || '';
    const firstScore = parseInt(firstScoreText, 10);
    const secondScore = parseInt(secondScoreText, 10);
    expect(firstScore).toBeGreaterThanOrEqual(secondScore);
  });

  it('keeps volume and open interest in the detailed diagnostic information', () => {
    renderScanner();

    const list = document.getElementById('scannerList');
    const card = list.querySelector('.scanner-card');
    expect(card?._scannerDetailText).toContain('24h Vol:');
    expect(card?._scannerDetailText).toContain('OI:');
    expect(card?.textContent).not.toContain(' oi');
  });

  it('opens the play and scoring table on click and closes it on a second click', () => {
    renderScanner();
    const card = document.querySelector('.scanner-card');
    card.click();

    const detail = document.getElementById('scannerDetailCard');
    expect(detail?.hidden).toBe(false);
    expect(detail?.textContent).toContain('POTENTIAL PLAY');
    expect(detail?.textContent).toContain('SCORING FACTORS');
    expect(detail?.querySelectorAll('.scanner-detail-factor-row').length).toBeGreaterThan(0);
    expect(detail?.querySelectorAll('.scanner-detail-factor-row').length).toBeLessThanOrEqual(11);
    expect(detail?.querySelectorAll('.scanner-detail-subgroup').length).toBeGreaterThan(0);
    expect(detail?.textContent).toContain('PROVISIONAL');
    expect(detail?.querySelector('.scanner-detail-status')?.textContent).toBe('PROV');
    expect(card.hasAttribute('title')).toBe(false);
    expect(card.getAttribute('aria-expanded')).toBe('true');

    card.click();
    renderScanner();
    expect(detail.hidden).toBe(true);
    expect(card.hasAttribute('title')).toBe(false);
    expect(card.getAttribute('aria-expanded')).toBe('false');
  });

  it('shows named VWAP and profile horizons under their scored factors', () => {
    const monthlyVp = { pocPrice: 100, vahPrice: 105, valPrice: 95 };
    const quarterlyVp = { pocPrice: 101, vahPrice: 110, valPrice: 90 };
    const opp = scannerService.classifyOpportunity({ coin: 'BTC', currentPx: 104, markPx: 104,
      change24h: 1, dayNtlVlm: 200e6, oi: 100e6, now: Date.now(),
      activeIndicators: { avwapQuarter: 98, avwapMonth: 101, vwap30d: 100,
        monthlyVp, quarterlyVp } });
    const spy = vi.spyOn(scannerService, 'evaluateMarketUniverse').mockReturnValue([opp]);
    try {
      renderScanner();
      document.querySelector('.scanner-card').click();
      const detail = document.getElementById('scannerDetailCard');
      const vwap = detail.querySelector('[data-factor="vwapScore"]');
      const profile = detail.querySelector('[data-factor="vpScore"]');
      expect(vwap?.textContent).toContain('Quarterly AVWAP');
      expect(vwap?.textContent).toContain('Monthly AVWAP');
      expect(vwap?.textContent).toContain('30D rolling VWAP');
      expect(vwap?.textContent).toContain('(above)');
      expect(profile?.textContent).toContain('Monthly profile · scored');
      expect(profile?.textContent).toContain('Quarterly profile · context');
    } finally { spy.mockRestore(); }
  });

  it('shows descriptive commentary for VWAP levels, rolling vs anchored, and above/below status', () => {
    const opp = scannerService.classifyOpportunity({
      coin: 'ETH',
      currentPx: 3100,
      markPx: 3100,
      change24h: 2.5,
      dayNtlVlm: 50e6,
      oi: 40e6,
      activeIndicators: {
        avwapMonth: 3000,
        avwapWeek: 3050,
        vwap30d: 2950,
        vwap7d: 3080,
        vwap90d: 2800,
        avwapHigh: 3500,
        avwapLow: 2500,
        highBars: 50,
        lowBars: 20,
      },
      ath: 3600,
      atl: 2400,
      now: Date.now(),
    });
    const spy = vi.spyOn(scannerService, 'evaluateMarketUniverse').mockReturnValue([opp]);
    try {
      renderScanner();
      const card = document.querySelector('.scanner-card');
      expect(card._scannerDetailText).toContain('30D Raw Rolling VWAP: $2950 (30-day rolling window | Price +5.08% above 30D VWAP)');
      expect(card._scannerDetailText).toContain('Monthly Open AVWAP (MTD): $3000 (Anchored 1st of month 00:00 UTC open | Price +3.33% above MTD AVWAP)');
      expect(card._scannerDetailText).toContain('Weekly Open AVWAP (WTD): $3050 (Anchored Monday 00:00 UTC open | Price +1.64% above WTD AVWAP)');
      expect(card._scannerDetailText).toContain('Anchor High VWAP: $3500 (Anchored to cycle peak $3600 | Price -11.43% below Anchor High AVWAP)');
      expect(card._scannerDetailText).toContain('Anchor Low VWAP: $2500 (Anchored to cycle trough $2400 | Price +24.00% above Anchor Low AVWAP)');

      card.click();
      const detail = document.getElementById('scannerDetailCard');
      const vwap = detail.querySelector('[data-factor="vwapScore"]');
      expect(vwap?.textContent).toContain('Monthly AVWAP');
      expect(vwap?.textContent).toContain('(above)');
    } finally {
      spy.mockRestore();
    }
  });

  it('shows Weekly CVD and divergence details in the clicked detail popover', () => {
    const weeklyCvd = {
      currCvd: -2500000,
      prevCvd: 5000000,
      prevClose: 90000,
      currPrice: 95000,
      priceChangeWowPct: 5.56,
      isBearDiv: true,
      isBullDiv: false,
      trend: 'neutral',
    };
    const opp = scannerService.classifyOpportunity({
      coin: 'BTC',
      currentPx: 95000,
      markPx: 95000,
      change24h: 3,
      dayNtlVlm: 500e6,
      oi: 300e6,
      weeklyCvd,
      now: Date.now(),
    });
    const spy = vi.spyOn(scannerService, 'evaluateMarketUniverse').mockReturnValue([opp]);
    try {
      renderScanner();
      document.querySelector('.scanner-card').click();
      const detail = document.getElementById('scannerDetailCard');
      const cvdSection = detail.querySelector('[data-factor="cvdScore"]');
      expect(cvdSection).not.toBeNull();
      expect(cvdSection?.textContent).toContain('Weekly CVD');
      expect(cvdSection?.textContent).toContain('WoW price move');
      expect(cvdSection?.textContent).toContain('Weekly bear divergence candidate');
    } finally {
      spy.mockRestore();
    }
  });

  it('keeps every scored factor and its source detail in the expanded card', () => {
    const base = scannerService.classifyOpportunity({ coin: 'BTC', currentPx: 104,
      change24h: 5, dayNtlVlm: 200e6, oi: 100e6, now: Date.now() });
    const opp = {
      ...base, funding: 0.01, mispricingDeviation: 1.5,
      extScore: 60, liqScore: 59, volScore: 58, fundScore: 57, vwapScore: 56,
      vpScore: 55, poolScore: 54, cvdScore: 53, whaleScore: 52, newsScore: 51, mispricingScore: 50,
      liqData: { val3m: 100_000, val15m: 200_000, dominantSide: 'longs' },
      activeIndicators: { avwapQuarter: 100, distToAvwapQuarterPct: 4,
        monthlyVp: { pocPrice: 100, vahPrice: 105, valPrice: 95 } },
      poolData: { overheadNotional: 500_000 }, cvdData: { cvdValue: 0.6 },
      whaleData: { totalWhale: 2e6, whaleBuy: 1.5e6, whaleSell: 0.5e6,
        flowSide: 'buyers', whaleImbalance: 0.3 },
      newsData: { count: 2, dominantSentiment: 'bullish', latestTitle: 'BTC market catalyst',
        appliedAdjustment: 2 },
    };
    const spy = vi.spyOn(scannerService, 'evaluateMarketUniverse').mockReturnValue([opp]);
    try {
      renderScanner();
      document.querySelector('.scanner-card').click();
      const detail = document.getElementById('scannerDetailCard');
      const groups = [...detail.querySelectorAll('.scanner-detail-factor-group')];
      expect(groups).toHaveLength(11);
      expect(groups.every(group => group.querySelector('.scanner-detail-subgroup'))).toBe(true);
      expect(detail.querySelector('[data-factor="whaleScore"]').textContent).toContain('Large buys / sells');
      expect(detail.querySelector('[data-factor="newsScore"]').textContent).toContain('+2 intensity');
    } finally { spy.mockRestore(); }
  });

  it('separates general taker flow from large trades and shows the Jev score adjustment', () => {
    const now = Date.now();
    const base = { coin: 'BTC', currentPx: 84000, change24h: 4.5,
      dayNtlVlm: 120e6, oi: 80e6, now,
      flowEntry: { buyVol: 4e6, sellVol: 1e6 } };
    const withoutJev = scannerService.classifyOpportunity(base);
    const opp = scannerService.classifyOpportunity({ ...base,
      activeJevSignal: { coin: 'BTC', action: 'BUY', conviction: 0.85 } });
    const spy = vi.spyOn(scannerService, 'evaluateMarketUniverse').mockReturnValue([opp]);
    try {
      renderScanner();
      document.querySelector('.scanner-card').click();
      const detail = document.getElementById('scannerDetailCard');
      const live = detail.querySelector('.scanner-detail-live');
      expect(live?.textContent).toContain('All taker flow · context');
      expect(live?.textContent).toContain('Buy $4.00M · Sell $1.00M · buyers');
      expect(live?.textContent).toContain(`Copilot · score adjustmentBUY · 85% conviction · +${opp.jevAdjustment} intensity`);
      expect(opp.jevAdjustment).toBe(opp.score - withoutJev.score);
      expect(detail.querySelector('[data-factor="whaleScore"]')).toBeNull();
    } finally { spy.mockRestore(); }
  });

  it('ignores hover and focus, and stays open after mouseleave until explicitly closed', () => {
    renderScanner();
    const card = document.querySelector('.scanner-card');
    card.dispatchEvent(new MouseEvent('mouseenter'));
    card.focus();
    expect(document.getElementById('scannerDetailCard')?.hidden ?? true).toBe(true);
    expect(card.hasAttribute('title')).toBe(false);
    card.click();
    const detail = document.getElementById('scannerDetailCard');
    vi.useFakeTimers();
    try {
      card.dispatchEvent(new MouseEvent('mouseleave'));
      card.blur();
      detail.dispatchEvent(new MouseEvent('mouseenter'));
      detail.dispatchEvent(new MouseEvent('mouseleave'));
      vi.advanceTimersByTime(5000);
      expect(detail.hidden).toBe(false);
      detail.querySelector('.scanner-detail-close').click();
      expect(detail.hidden).toBe(true);
      expect(document.activeElement).toBe(card);
      expect(card.getAttribute('aria-expanded')).toBe('false');
    } finally { vi.useRealTimers(); }
  });

  it('opens another clicked row and closes on an outside click', () => {
    renderScanner();
    const [first, second] = document.querySelectorAll('.scanner-card');
    first.click();
    const detail = document.getElementById('scannerDetailCard');
    second.click();
    expect(detail.hidden).toBe(false);
    expect(detail.querySelector('.scanner-detail-title').textContent).toContain(second._scannerOpp.displayCoin);
    expect(first.getAttribute('aria-expanded')).toBe('false');
    expect(second.getAttribute('aria-expanded')).toBe('true');
    detail.querySelector('.scanner-detail-title').click();
    expect(detail.hidden).toBe(false);
    document.querySelector('.scanner-sub-tabs').click();
    expect(detail.hidden).toBe(true);
    expect(second.getAttribute('aria-expanded')).toBe('false');
  });

  it('supports Enter, Space and Escape without opening on focus', () => {
    renderScanner();
    const card = document.querySelector('.scanner-card');
    card.focus();
    card.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    const detail = document.getElementById('scannerDetailCard');
    expect(detail.hidden).toBe(false);
    card.dispatchEvent(new KeyboardEvent('keydown', { key: ' ', bubbles: true }));
    expect(detail.hidden).toBe(true);
    card.click();
    detail.querySelector('.scanner-detail-close').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    expect(detail.hidden).toBe(true);
    expect(document.activeElement).toBe(card);
  });

  it('keeps an inspected ticker and its window position stable when live rankings change', () => {
    const spy = vi.spyOn(scannerService, 'evaluateMarketUniverse');
    try {
      renderScanner();
      const [first, second] = AppState.market.scannerOpportunities;
      const card = document.querySelector('.scanner-card');
      card.click();
      const detail = document.getElementById('scannerDetailCard');
      const position = [detail.style.left, detail.style.top];
      card.getBoundingClientRect = () => ({ left: 900, right: 1100, top: 500 });
      spy.mockReturnValue([second, { ...first, score: 74 }]);
      renderScanner();
      expect(document.querySelectorAll('.scanner-card')[1]).toBe(card);
      expect(detail.hidden).toBe(false);
      expect(detail.querySelector('.scanner-detail-title').textContent).toContain(first.displayCoin);
      expect(detail.querySelector('.scanner-detail-score-value').textContent).toBe('7');
      expect(detail.querySelector('.scanner-detail-score-denom').textContent).toBe('/10');
      expect([detail.style.left, detail.style.top]).toEqual(position);
      document.querySelector('.scanner-card').dispatchEvent(new MouseEvent('mouseenter'));
      document.getElementById('scannerList').dispatchEvent(new Event('scroll'));
      window.dispatchEvent(new Event('blur'));
      expect(detail.hidden).toBe(false);
      expect(detail.querySelector('.scanner-detail-title').textContent).toContain(first.displayCoin);
      // Removing the inspected ticker clears its detail, even if its DOM row is reused.
      spy.mockReturnValue([{ ...second, coin: 'SOL', displayCoin: 'SOL' }]);
      renderScanner();
      expect(detail.hidden).toBe(true);
    } finally { spy.mockRestore(); }
  });

  it('refreshes the open detail when a pooled scanner row changes', () => {
    const now = Date.now();
    const first = scannerService.classifyOpportunity({ coin: 'BTC', currentPx: 100,
      change24h: 0.5, dayNtlVlm: 200e6, oi: 100e6, now,
      liquidations: [{ px: 99, value: 200_000, side: 'Sell', time: now - 120_000 }] });
    const second = { ...first, score: 74, triggerTag: 'Updated signal',
      setupEvidence: { ...first.setupEvidence, hasConflict: true, conflicts: ['opposing whale flow'] } };
    const spy = vi.spyOn(scannerService, 'evaluateMarketUniverse').mockReturnValue([first]);
    try {
      renderScanner();
      const card = document.querySelector('.scanner-card');
      card.click();
      spy.mockReturnValue([second]);
      renderScanner();
      const detail = document.getElementById('scannerDetailCard');
      expect(document.querySelector('.scanner-card')).toBe(card);
      expect(detail.textContent).toContain('Updated signal');
      expect(detail.textContent).toContain('MIXED · opposing whale flow');
      expect(detail.querySelector('.scanner-detail-score-value').textContent).toBe('7');
      expect(detail.querySelector('.scanner-detail-score-denom').textContent).toBe('/10');
      expect(card.hasAttribute('title')).toBe(false);
      setScannerView('feeds');
      expect(detail.hidden).toBe(true);
    } finally { spy.mockRestore(); }
  });

  it.each([
    ['long', 83580, 'Sell', 'SWEEP LONG'],
    ['short', 84100, 'Buy', 'SWEEP SHORT'],
  ])('renders a %s sweep with directional evidence in its play and diagnostic text', (direction, price, side, label) => {
    const now = Date.now();
    const opp = scannerService.classifyOpportunity({
      coin: 'BTC', currentPx: 83838, change24h: 0.5, dayNtlVlm: 2.31e9, oi: 2.89e9, now,
      liquidations: [{ px: price, value: 198_920, side, time: now - 120_000 }],
    });
    const spy = vi.spyOn(scannerService, 'evaluateMarketUniverse').mockReturnValue([opp]);
    try {
      renderScanner();
      const card = document.querySelector('.scanner-card');
      expect(card.querySelector('.scanner-card-direction').textContent).toBe(direction.toUpperCase());
      expect(card.querySelector('.scanner-card-archetype').textContent).toContain(label);
      expect(card.querySelector('.scanner-card-trigger').textContent).toContain('$198.92K liq');
      expect(card._scannerDetailText).toContain(`Bias: ${direction.toUpperCase()} · candidate`);
      expect(card._scannerDetailText).toContain('executed liquidation');
      expect(card._scannerDetailText).toContain('2m ago');
      expect(card._scannerDetailText).toContain('invalidates the rejection');
      expect(card._scannerDetailText).toContain('Score measures opportunity intensity');
      expect(card._scannerDetailText).not.toContain('$0.00');
    } finally {
      spy.mockRestore();
    }
  });

  it.each([
    [-0.01748935, 5.09, [], 'SQZ RISK L', 'SHORT SQUEEZE RISK (funding)'],
    [0.03, -3.5, [], 'SQZ RISK S', 'LONG SQUEEZE RISK (funding)'],
    [0.017, 5.09, ['Buy'], 'SHORT SQZ', 'SHORT SQUEEZE'],
    [0.017, -3.5, ['Sell'], 'LONG SQZ', 'LONG SQUEEZE'],
  ])('renders squeeze evidence honestly for funding %s', (funding, change24h, sides, badge, archetype) => {
    const now = Date.now();
    const opp = scannerService.classifyOpportunity({ coin: 'xyz:SMSN', currentPx: 203.26, markPx: 203.26,
      dayNtlVlm: 103e6, oi: 55.96e6, funding, change24h, now,
      liquidations: sides.map(side => ({ side, value: 600_000, time: now - 60_000 })) });
    const spy = vi.spyOn(scannerService, 'evaluateMarketUniverse').mockReturnValue([opp]);
    try {
      renderScanner();
      const card = document.querySelector('.scanner-card');
      expect(card.querySelector('.scanner-card-archetype').textContent).toContain(badge);
      expect(card._scannerDetailText).toContain(`Archetype: ${archetype}`);
      expect(card._scannerDetailText).toContain(`Current Predicted Funding: ${funding >= 0 ? '+' : ''}${funding.toFixed(4)}% / hour`);
      expect(card.querySelector('.scanner-card-trigger').textContent).toContain(sides.length ? 'liquidated' : 'Squeeze risk');
      card.click();
      const detail = document.getElementById('scannerDetailCard');
      expect(detail.querySelector('.scanner-detail-summary').textContent).toContain(
        sides.length ? 'after' : 'a qualifying liquidation burst has not confirmed it');
      card.dispatchEvent(new MouseEvent('mouseleave'));
    } finally {
      spy.mockRestore();
    }
  });

  it('shows mixed evidence and removes warning statuses when a pooled row recovers', () => {
    const now = Date.now();
    const base = { coin: 'BTC', currentPx: 83838, change24h: 0.5, dayNtlVlm: 2.31e9, oi: 2.89e9, now,
      liquidations: [{ px: 83580, value: 198_920, side: 'Sell', time: now - 120_000 }],
      whaleFlowEntry: { buyVol: 0, sellVol: 3.2e6 },
      activeJevSignal: { coin: 'BTC', action: 'SELL', conviction: 0.92 } };
    const mixed = scannerService.classifyOpportunity(base);
    expect(mixed.setupEvidence.conflicts).toEqual(['opposing whale flow', 'opposing Copilot pressure']);
    const recovered = scannerService.classifyOpportunity({ coin: 'BTC', currentPx: 100, markPx: 100,
      cvdValue: 0, ath: 120, atl: 50, candleContextReady: true,
      activeIndicators: { vwap7d: 99, vwap30d: 98, vwap90d: 97 },
      monthlyVp: { pocPrice: 100, vahPrice: 110, valPrice: 90 }, now });
    const spy = vi.spyOn(scannerService, 'evaluateMarketUniverse').mockReturnValue([mixed]);
    try {
      renderScanner();
      const card = document.querySelector('.scanner-card');
      expect(card.querySelector('.scanner-card-evidence').textContent).toContain('MIXED');
      expect(card.querySelector('.scanner-card-status').textContent).toBe('WATCH');
      expect(card.querySelector('.scanner-card-badge').textContent).toMatch(/^\d+$/);
      expect(card._scannerDetailText).toContain('Intensity grade:');
      expect(card._scannerDetailText).toContain('opposing whale flow; opposing Copilot pressure');
      spy.mockReturnValue([recovered]);
      renderScanner();
      expect(document.querySelector('.scanner-card')).toBe(card);
      expect(card.querySelector('.scanner-card-status').textContent).not.toContain('PROV');
      expect(card.querySelector('.scanner-card-badge').classList.contains('provisional')).toBe(false);
      expect(card.querySelector('.scanner-card-evidence').hidden).toBe(true);
    } finally { spy.mockRestore(); }
  });

  it('shows opposing news and weekly trend as WATCH on a provisional long', () => {
    const now = Date.now();
    const opp = scannerService.classifyOpportunity({
      coin: 'NEAR', change24h: -6.19, currentPx: 4.8894, markPx: 4.8894,
      dayNtlVlm: 372e6, oi: 336e6, funding: 0.0013, now,
      cvdValue: 0.572,
      weeklyCvd: { currCvd: -30.62e6, prevCvd: -29.56e6,
        priceChangeWowPct: -8.76, trend: 'bearish', isBullDiv: false, isBearDiv: false },
      activeJevSignal: { coin: 'NEAR', action: 'BUY', conviction: 0.95 },
      newsItems: [
        { title: 'NEAR protocol exploit reported', sentiment: 'bearish', publishedAt: now - 60_000 },
        { title: 'NEAR token drops after hack', sentiment: 'bearish', publishedAt: now - 120_000 },
      ],
    });
    const spy = vi.spyOn(scannerService, 'evaluateMarketUniverse').mockReturnValue([opp]);
    try {
      renderScanner();
      const card = document.querySelector('.scanner-card');
      expect(card.querySelector('.scanner-card-status').textContent).toBe('WATCH');
      expect(card.querySelector('.scanner-card-evidence').textContent).toContain('PROV');
      expect(card.querySelector('.scanner-card-evidence').textContent).toContain('MIXED · opposing weekly CVD trend; opposing news sentiment');
      card.click();
      const detail = document.getElementById('scannerDetailCard');
      expect(detail.querySelector('.scanner-detail-status').textContent).toBe('WATCH');
      expect(detail.textContent).toContain('MIXED · opposing weekly CVD trend; opposing news sentiment');
      expect(detail.textContent).toContain('Weekly trend');
      expect(detail.textContent).toContain('Bearish aligned');
      expect(detail.textContent).toContain('90D osc. vs 24h price');
      expect(detail.textContent).toContain('Bullish reversal candidate');
      expect(detail.querySelector('[data-factor="cvdScore"]')?.textContent).toContain('Mixed for long setup');
      expect(detail.querySelector('[data-factor="fundScore"]')).toBeNull();
      expect(detail.textContent).toContain('Watch for buyer follow-through after an OHLCV oscillator reversal candidate.');
      expect(detail.textContent).toContain('its sign is price/CVD distance, not volume-delta direction.');
      expect(detail.textContent).toContain('it does not measure signed taker flow.');
    } finally { spy.mockRestore(); }
  });

  it('labels a positive oscillator against flat ETH price as follow-through', () => {
    const opp = scannerService.classifyOpportunity({ coin: 'ETH', change24h: 0.03,
      currentPx: 2689.6, markPx: 2689.6, dayNtlVlm: 1e9, oi: 3.2e9,
      cvdValue: 0.442, activeIndicators: { vwap7d: 2689.1 }, now: Date.now() });
    const spy = vi.spyOn(scannerService, 'evaluateMarketUniverse').mockReturnValue([opp]);
    try {
      renderScanner();
      const card = document.querySelector('.scanner-card');
      expect(card.querySelector('.scanner-card-archetype').textContent).toBe('CVD LONG');
      expect(card._scannerDetailText).toContain('Archetype: CVD LONG');
      expect(card._scannerDetailText).toContain('Bullish follow-through candidate versus 24h price');
      expect(card.querySelector('.scanner-card-status').textContent).toBe('WATCH');
      card.click();
      const detail = document.getElementById('scannerDetailCard');
      expect(detail.querySelector('.scanner-detail-status').textContent).toBe('WATCH');
      const watchSpans = Array.from(detail.querySelectorAll('.scanner-detail-flags span')).filter(el => el.textContent === 'WATCH');
      expect(watchSpans).toHaveLength(1);
      expect(detail.textContent).toContain('Bullish follow-through candidate');
      expect(detail.textContent).toContain('Watch for upside follow-through after a positive OHLCV oscillator reading.');
    } finally { spy.mockRestore(); }
  });

  it('shows the sampled taker-flow window and its opposition without promoting it to a scored conflict', () => {
    const now = Date.now();
    const opp = scannerService.classifyOpportunity({ coin: 'BTC', currentPx: 84466, markPx: 84466,
      change24h: -0.21, dayNtlVlm: 3.5e9, oi: 3.1e9, cvdValue: 0.401,
      activeIndicators: { vwap7d: 84223 },
      flowEntry: { buyVol: 194700, sellVol: 459700, sampleCount: 500,
        sampleCapacity: 500, oldestTimeMs: now - 25_000, newestTimeMs: now }, now });
    expect(opp.archetype).toBe(scannerService.ARCHETYPES.CVD_LONG);
    expect(opp.setupEvidence.conflicts).not.toContain('opposing taker flow');
    const spy = vi.spyOn(scannerService, 'evaluateMarketUniverse').mockReturnValue([opp]);
    try {
      renderScanner();
      document.querySelector('.scanner-card').click();
      const detail = document.getElementById('scannerDetailCard');
      expect(detail.querySelector('.scanner-detail-live-value').textContent)
        .toContain('sellers · 500 trades / 25s · opposes LONG');
    } finally { spy.mockRestore(); }
  });

  it('shows oscillator distance without inventing signed-flow opposition on a level test', () => {
    const base = { coin: 'xyz:SILVER', currentPx: 60.916, change24h: -1.01,
      dayNtlVlm: 110e6, oi: 157.87e6, monthlyVp: { pocPrice: 61.229, vahPrice: 65.897, valPrice: 60.249 },
      activeJevSignal: { coin: 'xyz:SILVER', action: 'BUY', conviction: 0.65 }, now: Date.now() };
    const mixed = scannerService.classifyOpportunity({ ...base, cvdValue: -0.499 });
    const spy = vi.spyOn(scannerService, 'evaluateMarketUniverse').mockReturnValue([mixed]);
    try {
      renderScanner();
      const card = document.querySelector('.scanner-card');
      expect(card.querySelector('.scanner-card-evidence').textContent).not.toContain('MIXED');
      expect(card._scannerDetailText).toContain('Testing Value Area Low support');
      expect(card._scannerDetailText).toContain('remain unconfirmed');
      expect(card._scannerDetailText).toContain('90D CVD Oscillator: -0.499');
      expect(card._scannerDetailText).not.toContain('Opposing CVD oscillator');
      spy.mockReturnValue([scannerService.classifyOpportunity({ ...base, cvdValue: 0.65 })]);
      renderScanner();
      expect(document.querySelector('.scanner-card')).toBe(card);
      expect(card.querySelector('.scanner-card-evidence').textContent).not.toContain('MIXED');
      expect(card._scannerDetailText).toContain('Bullish reversal candidate versus 24h price');
      expect(card._scannerDetailText).not.toContain('Bullish Absorption');
      expect(card._scannerDetailText).not.toContain('Opposing CVD oscillator');
    } finally { spy.mockRestore(); }
  });

  it('renders heavily contested value-area fades as watch rows and large sells without institutional claims', () => {
    const base = { coin: 'xyz:CL', currentPx: 90.264, change24h: -2.81,
      dayNtlVlm: 301e6, oi: 140e6, cvdValue: -0.505,
      whaleFlowEntry: { buyVol: 0, sellVol: 395e3 },
      monthlyVp: { pocPrice: 91.013, vahPrice: 97.535, valPrice: 89.565 },
      activeJevSignal: { coin: 'xyz:CL', action: 'SELL', conviction: 0.92 }, now: Date.now() };
    const contested = scannerService.classifyOpportunity(base);
    const whale = scannerService.classifyOpportunity({ coin: 'HYPE', currentPx: 86.057, change24h: -3.06,
      dayNtlVlm: 488e6, oi: 1.8e9, whaleFlowEntry: { buyVol: 0, sellVol: 1.5e6 }, now: Date.now() });
    const spy = vi.spyOn(scannerService, 'evaluateMarketUniverse').mockReturnValue([contested]);
    try {
      renderScanner();
      let card = document.querySelector('.scanner-card');
      expect(card.querySelector('.scanner-card-archetype').textContent).toContain('VP WATCH');
      expect(card.querySelector('.scanner-card-status').textContent).toBe('WATCH');
      expect(card._scannerDetailText).toContain('Bias: LONG · contested (watch)');
      spy.mockReturnValue([whale]);
      renderScanner();
      card = document.querySelector('.scanner-card');
      expect(card.querySelector('.scanner-card-archetype').textContent).toContain('WHALE SELL');
      expect(card._scannerDetailText).toContain('Archetype: LARGE-TRADE SELL PRESSURE');
      expect(card._scannerDetailText).not.toContain('Institutional whale distribution');
    } finally { spy.mockRestore(); }
  });

  it('filters out illiquid, low-OI pairs from scanner rendering', () => {
    AppState.market.assetSnapshots = {
      BTC: { change: '8.5', dayNtlVlm: 100_000_000, oi: 60_000_000, funding: 0.002, markPx: 84000 },
      // SAGA has less than $50M OI.
      SAGA: { change: '-26.8', dayNtlVlm: 2_000_000, oi: 1_600_000, funding: 0.001, markPx: 0.0336 },
    };

    renderScanner();

    const list = document.getElementById('scannerList');
    const rows = list.querySelectorAll('.scanner-card');
    expect(rows.length).toBe(1);
    expect(rows[0].querySelector('.scanner-card-coin')?.textContent).toBe('BTC');
  });

  it('renders an empty state when no items qualify', () => {
    AppState.market.assetSnapshots = {};
    renderScanner();

    const list = document.getElementById('scannerList');
    expect(list.innerHTML).toContain('No tickers meet opportunity threshold');
  });

  it('renders CLIMAX TOP with bearish intensity badge and tactical advisory tooltip', () => {
    // Overextended pump setup (AERO style: +28%)
    AppState.market.assetSnapshots = {
      AERO: { change: '28.0', dayNtlVlm: 25_000_000, oi: 60_000_000, funding: 0.015, markPx: 0.892 },
    };
    AppState.market.allMids = { AERO: '0.892' };
    AppState.trading.currentCoin = 'AERO';

    renderScanner();

    const list = document.getElementById('scannerList');
    const card = list.querySelector('.scanner-card');
    expect(card).not.toBeNull();

    const badge = card.querySelector('.scanner-card-badge');
    expect(card.querySelector('.scanner-card-archetype').textContent).toContain('CLIMAX TOP');
    expect(badge.style.color).toBe('rgb(255, 80, 80)');
    expect(card.querySelector('.scanner-card-meter-fill').style.backgroundColor).toBe('rgb(255, 80, 80)');
    expect(card._scannerDetailText).toContain('Input coverage:');

    // Hover tooltip contains tactical guidance
    expect(card._scannerDetailText).toContain('Tactical: Extreme upside extension');
    expect(card._scannerDetailText).toContain('Dangerous to chase long');
  });

  it('renders BOTTOM REV with bullish intensity badge and macro extremes context in tooltip (SUI setup)', () => {
    // SUI bouncing +14.94% from all-time lows
    AppState.market.assetSnapshots = {
      SUI: {
        change: '14.94',
        dayNtlVlm: 85_000_000,
        oi: 60_000_000,
        funding: 0.005,
        markPx: 1.1674,
        ath: 5.48,
        atl: 0.82,
      },
    };
    AppState.market.allMids = { SUI: '1.1674' };
    AppState.trading.currentCoin = 'SUI';

    renderScanner();

    const list = document.getElementById('scannerList');
    const card = list.querySelector('.scanner-card');
    expect(card).not.toBeNull();

    const badge = card.querySelector('.scanner-card-badge');
    expect(card.querySelector('.scanner-card-archetype').textContent).toContain('BOTTOM REV');
    expect(badge.style.color).toBe('rgb(34, 204, 230)');
    expect(card.querySelector('.scanner-card-meter-fill').style.backgroundColor).toBe('rgb(34, 204, 230)');
    expect(card._scannerDetailText).toContain('Input coverage:');

    // Trigger pill shows distance from ATH
    const trigger = card.querySelector('.scanner-card-trigger');
    expect(trigger.textContent).toContain('-79% ATH');

    // Hover tooltip contains macro context line and tactical guidance
    expect(card._scannerDetailText).toContain('Available-history Range: High: $5.48 (-78.7%) | Low: $0.82 (+42.4%) | Range: 7.5%');
    expect(card._scannerDetailText).toContain('Tactical: Upside rebound in the lower available-history range');
  });

  it('switches between OPPS, FEEDS and NEWS sub-tabs via setScannerView', () => {
    setScannerView('feeds');

    const oppsBtn = document.getElementById('scannerTabOpps');
    const feedsBtn = document.getElementById('scannerTabFeeds');
    const oppsList = document.getElementById('scannerList');
    const feedsList = document.getElementById('scannerFeedsList');

    expect(oppsBtn?.classList.contains('active')).toBe(false);
    expect(feedsBtn?.classList.contains('active')).toBe(true);
    expect(oppsList?.style.display).toBe('none');
    expect(document.getElementById('scannerTableHeader')?.style.display).toBe('none');
    expect(feedsList?.style.display).toBe('');
    expect(feedsBtn.getAttribute('aria-selected')).toBe('true');
    expect(oppsBtn.tabIndex).toBe(-1);

    setScannerView('opps');
    expect(oppsBtn?.classList.contains('active')).toBe(true);
    expect(feedsBtn?.classList.contains('active')).toBe(false);
    expect(oppsList?.style.display).toBe('');
    expect(document.getElementById('scannerTableHeader')?.style.display).toBe('');
    expect(feedsList?.style.display).toBe('none');
    oppsBtn.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
    expect(document.activeElement).toBe(feedsBtn);
    expect(feedsBtn.getAttribute('aria-selected')).toBe('true');
    feedsBtn.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
    const newsBtn = document.getElementById('scannerTabNews');
    expect(document.activeElement).toBe(newsBtn);
    expect(newsBtn.getAttribute('aria-selected')).toBe('true');
    expect(document.getElementById('scannerNewsPanel').style.display).toBe('');
    expect(feedsList.style.display).toBe('none');
    expect(oppsList.style.display).toBe('none');
    newsBtn.dispatchEvent(new KeyboardEvent('keydown', { key: 'Home', bubbles: true }));
    expect(document.activeElement).toBe(oppsBtn);
    expect(oppsBtn.getAttribute('aria-selected')).toBe('true');
  });

  it('renders Copilot directional confluence badge and tooltip telemetry', () => {
    AppState.market.activeJevSignal = {
      timestamp: Date.now(),
      coin: 'BTC',
      action: 'BUY',
      conviction: 0.88,
    };

    renderScanner();

    const list = document.getElementById('scannerList');
    const card = list?.querySelector('.scanner-card');
    expect(card).not.toBeNull();

    const trigger = card?.querySelector('.scanner-card-trigger');
    expect(trigger?.textContent).toContain('⚡ Copilot Buy (88%)');
    expect(card?._scannerDetailText).toContain('Copilot: BUY (88% conviction)');
  });

  describe('uniform intensity color gradient', () => {
    it('returns uniform bullish color gradient across score tiers without purples', () => {
      // Grade A/A+ (>=80): full palette bullish
      expect(getIntensityGradientColor({ direction: 'long', score: 95 })).toBe('#22cce6');
      expect(getIntensityGradientColor({ direction: 'long', score: 80 })).toBe('#22cce6');

      // Grade B (60-79): strong bullish blend
      const bColor = getIntensityGradientColor({ direction: 'long', score: 70 });
      expect(bColor).toBe('#4acbe0');

      // Grade C (45-59): moderate bullish blend
      const cColor = getIntensityGradientColor({ direction: 'long', score: 50 });
      expect(cColor).toBe('#57b0c2');

      // Grade D (<45): subtle bullish hint on muted text
      const dColor = getIntensityGradientColor({ direction: 'long', score: 30 });
      expect(dColor).toBe('#4e7f8e');
    });

    it('returns uniform bearish color gradient across score tiers without purples', () => {
      // Grade A/A+ (>=80): full palette bearish
      expect(getIntensityGradientColor({ direction: 'short', score: 95 })).toBe('#ff5050');
      expect(getIntensityGradientColor({ direction: 'short', score: 80 })).toBe('#ff5050');

      // Grade B (60-79): strong bearish blend
      const bColor = getIntensityGradientColor({ direction: 'short', score: 70 });
      expect(bColor).toBe('#f06e70');

      // Grade C (45-59): moderate bearish blend
      const cColor = getIntensityGradientColor({ direction: 'short', score: 50 });
      expect(cColor).toBe('#c67277');

      // Grade D (<45): subtle bearish hint on muted text
      const dColor = getIntensityGradientColor({ direction: 'short', score: 30 });
      expect(dColor).toBe('#856068');
    });

    it('returns uniform grayscale gradient for neutral setups', () => {
      expect(getIntensityGradientColor({ direction: 'neutral', score: 85 })).toBe('#c1c7cf');
      expect(getIntensityGradientColor({ direction: 'neutral', score: 60 })).toBe('#8c949e');
      expect(getIntensityGradientColor({ direction: 'neutral', score: 30 })).toBe('#5c6570');
    });

    it('returns warning amber for contested setups regardless of score', () => {
      expect(getIntensityGradientColor({ direction: 'long', score: 95, isContested: true })).toBe('#e5a50a');
      expect(getIntensityGradientColor({ direction: 'short', score: 90, isContested: true })).toBe('#e5a50a');
    });

    it('applies intensity gradient color to scanner detail modal score value', () => {
      const opp = {
        coin: 'SOL',
        displayCoin: 'SOL',
        score: 84,
        setupDirection: 'long',
        change24h: 3.5,
        currentPx: 145.2,
        archetype: 'BREAKOUT LONG',
        rankingQuality: { status: 'eligible' },
        activeIndicators: {},
      };
      const spy = vi.spyOn(scannerService, 'evaluateMarketUniverse').mockReturnValue([opp]);
      try {
        renderScanner();
        const card = document.querySelector('.scanner-card');
        card.click();
        const detail = document.getElementById('scannerDetailCard');
        const scoreValue = detail.querySelector('.scanner-detail-score-value');
        expect(scoreValue.textContent).toBe('8');
        expect(detail.querySelector('.scanner-detail-score-denom').textContent).toBe('/10');
        expect(scoreValue.style.color).toBe('rgb(34, 204, 230)');
      } finally {
        spy.mockRestore();
      }
    });
  });
});
