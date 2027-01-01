/** @vitest-environment jsdom */

import { beforeEach, describe, expect, it } from 'vitest';

describe('updateExchangeHtml funding chrome', () => {
  beforeEach(async () => {
    document.body.innerHTML = '<span id="fundingVal">—</span><span id="oiVal"></span>';
    const { AppState } = await import('../../state/store.js');
    AppState.trading.currentCoin = 'BTC';
    AppState.market.assetSnapshots = { BTC: { funding: 0.0125 } };
  });

  it('paints funding from the 24h-changes snapshot when history is absent', async () => {
    const { updateExchangeHtml } = await import('../market-ui.js');
    updateExchangeHtml('BTC', null, null, null);
    expect(document.getElementById('fundingVal').textContent).toBe('0.0125% / hour');
  });

  it('keeps current negative funding consistent with the scanner when settled history is positive', async () => {
    const { AppState } = await import('../../state/store.js');
    const { updateExchangeHtml } = await import('../market-ui.js');
    AppState.market.assetSnapshots.BTC.funding = -0.01748935;
    updateExchangeHtml('BTC', null, [{ fundingRate: '0.00017' }], null);
    const cell = document.getElementById('fundingVal');
    expect(cell.textContent).toBe('-0.0175% / hour');
    expect(cell.title).toContain('Current predicted');
  });

  it('refreshes the displayed rate on each active asset snapshot update, including zero', async () => {
    const { applyCoin24hChange } = await import('../market-ui.js');
    await applyCoin24hChange('BTC', { change: '5', funding: -0.01748935 });
    expect(document.getElementById('fundingVal').textContent).toBe('-0.0175% / hour');
    await applyCoin24hChange('BTC', { change: '5', funding: 0 });
    expect(document.getElementById('fundingVal').textContent).toBe('0.0000% / hour');
    await applyCoin24hChange('ETH', { change: '5', funding: 0.02 });
    expect(document.getElementById('fundingVal').textContent).toBe('0.0000% / hour');
  });

  it('identifies settled history as a fallback and does not fabricate zero for missing funding', async () => {
    const { AppState } = await import('../../state/store.js');
    const { updateExchangeHtml } = await import('../market-ui.js');
    AppState.market.assetSnapshots = {};
    updateExchangeHtml('BTC', null, [{ fundingRate: '0.00017' }], null);
    expect(document.getElementById('fundingVal').textContent).toBe('0.0170% / hour');
    expect(document.getElementById('fundingVal').title).toContain('Last settled');
    updateExchangeHtml('BTC', null, null, null);
    expect(document.getElementById('fundingVal').textContent).toBe('—');
  });
});
