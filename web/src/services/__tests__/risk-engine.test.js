/** @vitest-environment jsdom */

import { beforeEach, describe, expect, it, vi } from 'vitest';

describe('risk engine', () => {
  beforeEach(async () => {
    vi.resetModules();
    const coinMetaModule = await import('../../state/coin-meta.js');
    window.getMaxLeverage = vi.spyOn(coinMetaModule, 'getMaxLeverage').mockImplementation((coin) => coin === 'BTC' ? 50 : 25);
    window.localStorage.clear();
    const { AppState } = await import('../../state/store.js');
    AppState.account.state = {
      riskSummary: {
        accountValue: '10000',
        availableMargin: '6000',
        withdrawable: '6000',
      },
      assetPositions: [],
    };
    window.accountState = AppState.account.state;
    document.body.innerHTML = '';
  });

  it('caps entries at remaining leveraged buying power for the ticker', async () => {
    const { evaluateOrderRisk } = await import('../risk-engine.js');

    const result = evaluateOrderRisk({
      coin: 'BTC',
      side: 'buy',
      sizeUsd: 400000,
      playbook: 'Pullback',
    });

    expect(result.allowed).toBe(true);
    expect(result.cappedSizeUsd).toBe(300000);
  });

  it('does not double-subtract current exposure from leveraged buying power', async () => {
    const { AppState } = await import('../../state/store.js');
    AppState.account.state.assetPositions = [{
      position: {
        coin: 'ETH',
        szi: '1',
        positionValue: '50000',
      },
    }];
    window.accountState = AppState.account.state;
    const { evaluateOrderRisk } = await import('../risk-engine.js');

    const result = evaluateOrderRisk({
      coin: 'BTC',
      side: 'buy',
      sizeUsd: 300000,
      playbook: 'Pullback',
    });

    expect(result.allowed).toBe(true);
    expect(result.cappedSizeUsd).toBe(300000);
  });

  it('blocks new entries when utilization is locked', async () => {
    const { AppState } = await import('../../state/store.js');
    AppState.account.state.riskSummary.availableMargin = '500';
    AppState.account.state.riskSummary.withdrawable = '500';
    window.accountState = AppState.account.state;

    const { evaluateOrderRisk } = await import('../risk-engine.js');

    const result = evaluateOrderRisk({
      coin: 'BTC',
      side: 'buy',
      sizeUsd: 250,
      playbook: 'Pullback',
    });

    expect(result.allowed).toBe(false);
    expect(result.mode).toBe('locked');
  });

  it('includes configured sizing context in caution messages', async () => {
    const { AppState } = await import('../../state/store.js');
    AppState.account.state.riskSummary.availableMargin = '2000';
    AppState.account.state.riskSummary.withdrawable = '2000';
    window.accountState = AppState.account.state;

    const { evaluateOrderRisk } = await import('../risk-engine.js');

    const result = evaluateOrderRisk({
      coin: 'BTC',
      side: 'buy',
      sizeUsd: 1000,
      playbook: 'Breakout',
    });

    expect(result.allowed).toBe(true);
    expect(result.message).toContain('%');
  });

  it('does not exempt an oversized reversal from the utilization lock', async () => {
    const { AppState } = await import('../../state/store.js');
    AppState.account.state.riskSummary.availableMargin = '500';
    AppState.account.state.assetPositions = [{ position: { coin: 'BTC', szi: '0.01', positionValue: '650' } }];
    const { evaluateOrderRisk } = await import('../risk-engine.js');
    expect(evaluateOrderRisk({ coin: 'BTC', side: 'sell', sizeUsd: 100000, price: 65000 }).allowed).toBe(false);
    expect(evaluateOrderRisk({ coin: 'BTC', side: 'sell', sizeUsd: 600, price: 65000 }))
      .toMatchObject({ allowed: true, mode: 'reduce', reduceOnly: true, cappedSizeUsd: 600 });
  });

  it('uses the execution price to bound a reduction rather than the mark notional', async () => {
    const { AppState } = await import('../../state/store.js');
    AppState.account.state.riskSummary.availableMargin = '500';
    AppState.account.state.assetPositions = [{ position: { coin: 'BTC', szi: '1', positionValue: '65000' } }];
    const { evaluateOrderRisk } = await import('../risk-engine.js');
    expect(evaluateOrderRisk({ coin: 'BTC', side: 'sell', sizeUsd: 60000, price: 50000 }).allowed).toBe(false);
  });

  it('caps only the new exposure in a reversal and floors fractional buying power', async () => {
    const { AppState } = await import('../../state/store.js');
    AppState.account.state.riskSummary.availableMargin = '6000.001';
    AppState.account.state.assetPositions = [{ position: { coin: 'BTC', szi: '-0.01', positionValue: '650' } }];
    const { evaluateOrderRisk } = await import('../risk-engine.js');
    const result = evaluateOrderRisk({ coin: 'BTC', side: 'buy', sizeUsd: 400000, price: 65000 });
    expect(result.cappedSizeUsd).toBe(300650.05);
    expect(result.reduceOnly).not.toBe(true);
  });

  it('applies caution rules before granting a buying-power cap', async () => {
    const { AppState } = await import('../../state/store.js');
    AppState.account.state.riskSummary.availableMargin = '2000';
    const { evaluateOrderRisk } = await import('../risk-engine.js');
    expect(evaluateOrderRisk({ coin: 'BTC', side: 'buy', sizeUsd: 500000, playbook: 'Fade' }).allowed).toBe(false);
  });

  it('allows existing-position work at the position-count cap but blocks another ticker', async () => {
    const { AppState } = await import('../../state/store.js');
    AppState.account.state.assetPositions = ['BTC', 'ETH', 'SOL', 'HYPE', 'NEAR'].map(coin =>
      ({ position: { coin, szi: '1', positionValue: '100' } }));
    const { evaluateOrderRisk } = await import('../risk-engine.js');
    expect(evaluateOrderRisk({ coin: 'BTC', side: 'buy', sizeUsd: 100 }).allowed).toBe(true);
    expect(evaluateOrderRisk({ coin: 'DOGE', side: 'buy', sizeUsd: 100 }).allowed).toBe(false);
  });

  it('rejects invalid size and unmatched reduce-only intent', async () => {
    const { evaluateOrderRisk } = await import('../risk-engine.js');
    for (const sizeUsd of [NaN, Infinity, -1, 0]) {
      expect(evaluateOrderRisk({ coin: 'BTC', side: 'buy', sizeUsd }).allowed).toBe(false);
    }
    expect(evaluateOrderRisk({ coin: 'BTC', side: 'buy', sizeUsd: 100, reduceOnly: true }).allowed).toBe(false);
  });
  it('blocks entries on explicitly stale risk data but allows bounded reductions', async () => {
    const { AppState } = await import('../../state/store.js');
    AppState.account.state.riskSummaryFresh = false;
    AppState.account.state.assetPositions = [{ position: {coin: 'BTC', szi: '0.01', positionValue: '650'} }];
    const { evaluateOrderRisk } = await import('../risk-engine.js');
    expect(evaluateOrderRisk({coin: 'BTC', side: 'buy', sizeUsd: 100, price: 65000}).allowed).toBe(false);
    expect(evaluateOrderRisk({coin: 'BTC', side: 'sell', sizeUsd: 100, price: 65000})).toMatchObject({allowed: true, reduceOnly: true});
  });

});
