/** @vitest-environment jsdom */

import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../deploy-plan.js', () => ({
  deployTradePlan: vi.fn(),
}));

describe('fill actions', () => {
  beforeEach(async () => {
    vi.resetModules();
    vi.clearAllMocks();
    const { AppState } = await import('../../state/store.js');
    AppState.trading.currentCoin = 'SOL';
    AppState.trading.currentPrice = 150;
    AppState.market.allMids = { SOL: '150' };
  });

  it('builds replay deployment in the original side', async () => {
    const { deployTradePlan } = await import('../deploy-plan.js');
    const { deployFillAction } = await import('../fill-actions.js');

    const payload = encodeURIComponent(JSON.stringify({
      coin: 'SOL',
      side: 'B',
      px: 150,
      sz: 2,
    }));

    deployFillAction(payload, 'replay');

    expect(deployTradePlan).toHaveBeenCalledWith(expect.objectContaining({
      coin: 'SOL',
      side: 'buy',
      playbook: 'Pullback',
    }));
  });

  it('builds hedge deployment in the opposite side', async () => {
    const { deployTradePlan } = await import('../deploy-plan.js');
    const { deployFillAction } = await import('../fill-actions.js');

    const payload = encodeURIComponent(JSON.stringify({
      coin: 'SOL',
      side: 'S',
      px: 150,
      sz: 2,
    }));

    deployFillAction(payload, 'hedge');

    expect(deployTradePlan).toHaveBeenCalledWith(expect.objectContaining({
      coin: 'SOL',
      side: 'buy',
      playbook: 'Hedge',
    }));
  });
});

describe('native fill sides and invalid fills', () => {
  beforeEach(() => vi.clearAllMocks());
  it('replays asks as sells and hedges them as buys', async () => {
    const { deployTradePlan } = await import('../deploy-plan.js');
    const { deployFillAction } = await import('../fill-actions.js');
    const payload = encodeURIComponent(JSON.stringify({ coin: 'SOL', side: 'A', px: 150, sz: 2 }));
    deployFillAction(payload, 'replay');
    expect(deployTradePlan).toHaveBeenLastCalledWith(expect.objectContaining({ side: 'sell' }));
    deployFillAction(payload, 'hedge');
    expect(deployTradePlan).toHaveBeenLastCalledWith(expect.objectContaining({ side: 'buy' }));
  });
  it('does not guess side, quantity or another selected market price', async () => {
    const { deployTradePlan } = await import('../deploy-plan.js');
    const { deployFillAction } = await import('../fill-actions.js');
    for (const fill of [null, {coin:'BTC', side:'unknown', px:60000, sz:1}, {coin:'BTC',side:'A',sz:1}, {coin:'BTC',side:'A',px:60000,closedPnl:1000}]) {
      deployFillAction(encodeURIComponent(JSON.stringify(fill)));
    }
    expect(deployTradePlan).not.toHaveBeenCalled();
  });
});
