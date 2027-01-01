/** @vitest-environment jsdom */

import { beforeEach, describe, expect, it, vi } from 'vitest';

const apiPost = vi.fn();
const notifySuccess = vi.fn();
const showToast = vi.fn();
const setLastTwapId = vi.fn();
const upsertPendingTwapState = vi.fn();
const removeTwapState = vi.fn();
const getLastTwapId = vi.fn(() => null);
let twapStatesSnapshot = [];
let walletAddress = '0xabc';
let currentCoin = 'BTC';
let currentSide = 'buy';
let currentOrderType = 'twap';

vi.mock('../api.js', () => ({
  apiPost,
}));

vi.mock('../wallet-service.js', () => ({
  requireKey: vi.fn(() => true),
}));

vi.mock('../action-feedback.js', () => ({
  notifySuccess,
}));

vi.mock('../../state/account-selectors.js', () => ({
  getWalletAddress: () => walletAddress,
}));

vi.mock('../../state/trading-selectors.js', () => ({
  getCurrentCoin: () => currentCoin,
  getCurrentOrderType: () => currentOrderType,
  getCurrentSide: () => currentSide,
}));

vi.mock('../../state/account-state.js', () => ({
  getTwapStatesSnapshot: () => twapStatesSnapshot,
  getLastTwapId,
  removeTwapState,
  setLastTwapId,
  upsertPendingTwapState,
}));

vi.mock('../../ui/toast.js', () => ({
  showToast,
}));

vi.mock('../exchange-auth.js', () => ({
  getManagedExchangePrivateKey: vi.fn(() => '__AUTO__'),
}));

describe('trading service twap', () => {
  beforeEach(() => {
    vi.resetModules();
    vi.clearAllMocks();
    twapStatesSnapshot = [];
    walletAddress = '0xabc';
    currentCoin = 'BTC';
    currentSide = 'buy';
    currentOrderType = 'twap';
    document.body.innerHTML = '';
  });

  it('uses safe defaults when TWAP controls are absent instead of throwing', async () => {
    apiPost.mockResolvedValue({
      status: 'ok',
      response: { data: { status: { running: { twapId: 77 } } } },
    });

    const { placeTwapOrder } = await import('../trading-service-twap.js');
    await expect(placeTwapOrder(250)).resolves.toBe(true);

    expect(apiPost).toHaveBeenCalledWith('/api/twap-order', expect.objectContaining({
      coin: 'BTC',
      isBuy: true,
      sz: 250,
      minutes: 10,
      randomize: false,
    }));
  });

  it('captures coin and side at submit time before async response resolves', async () => {
    document.body.innerHTML = `
      <select id="twapMinutes"><option value="15" selected>15</option></select>
      <select id="twapRandomize"><option value="true" selected>true</option></select>
      <input id="reduceOnlyCheck" type="checkbox" checked />
      <button id="placeBtn">Place Order</button>
    `;

    let resolveRequest;
    apiPost.mockImplementation(() => new Promise((resolve) => {
      resolveRequest = resolve;
    }));

    const { placeTwapOrder } = await import('../trading-service-twap.js');
    const request = placeTwapOrder(500);

    currentCoin = 'ETH';
    currentSide = 'sell';
    resolveRequest({
      status: 'ok',
      response: { data: { status: { running: { twapId: 88 } } } },
    });
    await request;

    expect(apiPost).toHaveBeenCalledWith('/api/twap-order', expect.objectContaining({
      coin: 'BTC',
      isBuy: true,
      minutes: 15,
      randomize: true,
    }));
    expect(upsertPendingTwapState).toHaveBeenCalledWith(88, expect.objectContaining({
      coin: 'BTC',
      side: 'buy',
      pending: true,
    }));
  });

  it('uses stored TWAP state coin when cancelling by explicit id', async () => {
    document.body.innerHTML = '<button id="cancelTwapBtn">Cancel TWAP</button>';
    currentCoin = 'ETH';
    twapStatesSnapshot = [[123, { coin: 'BTC', side: 'buy' }]];
    apiPost.mockResolvedValue({
      status: 'ok',
      response: { data: { status: 'success' } },
    });

    const { cancelActiveTwap } = await import('../trading-service-twap.js');
    await cancelActiveTwap(123);

    expect(apiPost).toHaveBeenCalledWith('/api/twap-cancel', expect.objectContaining({
      coin: 'BTC',
      twapId: 123,
      mainnet: true,
    }));
    expect(removeTwapState).toHaveBeenCalledWith(123);
  });

  it('retains TWAP ownership without explicit cancellation confirmation', async () => {
    twapStatesSnapshot = [[123, { coin: 'BTC' }]];
    apiPost.mockResolvedValue({ status: 'ok', response: { data: { status: {} } } });
    const { cancelActiveTwap } = await import('../trading-service-twap.js');
    await cancelActiveTwap(123);
    expect(removeTwapState).not.toHaveBeenCalled();
  });

  it('reads the actual backend envelope for placement and cancellation', async () => {
    const { placeTwapOrder, cancelActiveTwap } = await import('../trading-service-twap.js');
    apiPost.mockResolvedValue({ status: 'ok', response: { status: 'ok', response: { type: 'twapOrder', data: { status: { running: { twapId: 123 } } } } } });
    expect(await placeTwapOrder(250)).toBe(true);
    expect(setLastTwapId).toHaveBeenCalledWith(123);
    twapStatesSnapshot = [[123, { coin: 'BTC' }]];
    apiPost.mockResolvedValue({ status: 'ok', response: { status: 'ok', response: { type: 'twapCancel', data: { status: 'success' } } } });
    await cancelActiveTwap(123);
    expect(removeTwapState).toHaveBeenCalledWith(123);
  });

  it('does not install a pending TWAP into a replacement account', async () => {
    let resolveRequest;
    apiPost.mockImplementation(() => new Promise(resolve => { resolveRequest = resolve; }));
    const { placeTwapOrder } = await import('../trading-service-twap.js');
    const pending = placeTwapOrder(250);
    walletAddress = '0xdef';
    resolveRequest({status:'ok', response:{data:{status:{running:{twapId:123}}}}});
    expect(await pending).toBe(true);
    expect(upsertPendingTwapState).not.toHaveBeenCalled();
    expect(setLastTwapId).not.toHaveBeenCalled();
  });

  it('requires an exchange TWAP id instead of accepting an empty ok envelope', async () => {
    apiPost.mockResolvedValue({ status: 'ok', response: { data: { status: {} } } });
    const { placeTwapOrder } = await import('../trading-service-twap.js');
    expect(await placeTwapOrder(250)).toBe(false);
    expect(notifySuccess).not.toHaveBeenCalled();
  });

  it('rejects unsupported durations and nonfinite sizes without dispatch', async () => {
    document.body.innerHTML = '<input id="twapMinutes" value="1" />';
    const { placeTwapOrder } = await import('../trading-service-twap.js');
    expect(await placeTwapOrder(250)).toBe(false);
    document.getElementById('twapMinutes').value = '10';
    expect(await placeTwapOrder(Infinity)).toBe(false);
    expect(apiPost).not.toHaveBeenCalled();
  });
});
