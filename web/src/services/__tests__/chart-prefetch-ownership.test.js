/** @vitest-environment jsdom */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const response = (rows = []) => ({
  ok: true, status: 200, headers: { get: () => null },
  text: async () => JSON.stringify(rows),
});

describe('adjacent chart prefetch ownership', () => {
  let idle, store, runtime, service;

  beforeEach(async () => {
    vi.resetModules();
    idle = [];
    vi.stubGlobal('requestIdleCallback', (callback) => { idle.push(callback); });
    vi.stubGlobal('fetch', vi.fn(async () => response()));
    store = await import('../../state/store.js');
    runtime = await import('../../state/trading-runtime.js');
    service = await import('../chart-candle-service.js');
    store.AppState.ui.rvwapLookbacks = [];
    store.AppState.ui.rvwapBandLookbacks = [];
    store.AppState.ui.whaleMarkersVisible = false;
    store.AppState.trading.currentCoin = 'BTC';
    store.AppState.trading.currentTimeframe = '4h';
    runtime.setActiveCandleRequestToken('initial');
  });

  afterEach(() => vi.unstubAllGlobals());

  async function select(coin, timeframe, token) {
    store.AppState.trading.currentCoin = coin;
    store.AppState.trading.currentTimeframe = timeframe;
    runtime.setActiveCandleRequestToken(token);
    const now = Date.now();
    const historyDays = timeframe === '1M' ? 3200 : timeframe === '1w' ? 800 : 200;
    const rows = [now - historyDays * 86400000, now].map(t => ({
      t, o: '100', h: '101', l: '99', c: '100', v: '10', cvdDelta: 0,
    }));
    store.setCandleCacheEntry(`${coin}:${timeframe}`, rows);
    store.AppState.market.candles = rows;
    await service.fetchCandles({ coin, timeframe, requestToken: token });
  }

  it('drops idle work from a superseded timeframe even after returning to it', async () => {
    service.prefetchAdjacentTimeframes();
    const oldIdle = idle.splice(0);
    await select('BTC', '1h', 'away');
    await select('BTC', '4h', 'back');
    oldIdle.forEach(callback => callback());
    await Promise.resolve();
    expect(fetch).not.toHaveBeenCalled();
  });

  it('cancels queued old-coin requests and still prefetches on a new visit', async () => {
    const finish = [];
    fetch.mockImplementation(() => new Promise(resolve => finish.push(resolve)));
    const blockers = ['HOLD1', 'HOLD2', 'HOLD3'].map(coin =>
      service.fetchCandles({ coin, timeframe: '1m', background: true }));
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(3));
    service.prefetchAdjacentTimeframes();
    idle.splice(0).forEach(callback => callback());
    await Promise.resolve();
    await select('ETH', '4h', 'away');
    finish.forEach(resolve => resolve(response()));
    await Promise.all(blockers);
    expect(fetch).toHaveBeenCalledTimes(3);

    fetch.mockResolvedValue(response());
    await select('BTC', '4h', 'back');
    service.prefetchAdjacentTimeframes();
    idle.splice(0).forEach(callback => callback());
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(5));
    expect(fetch.mock.calls.slice(3).map(([, options]) => {
      const body = JSON.parse(options.body);
      return [body.coin, body.interval, options.signal.aborted];
    })).toEqual([['BTC', '2h', false], ['BTC', '8h', false]]);
  });

  it('discards a late background response that wins the abort race', async () => {
    let finish;
    fetch.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
    const controller = new AbortController();
    const pending = service.fetchCandles({
      coin: 'BTC', timeframe: '2h', background: true, signal: controller.signal,
    });
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    controller.abort();
    finish(response([{ t: Date.now(), o: '100', h: '101', l: '99', c: '100', v: '10' }]));
    await expect(pending).resolves.toBeNull();
    expect(store.candleCache.has('BTC:2h')).toBe(false);
  });

  it('does not schedule speculative work for an inactive selection', () => {
    service.prefetchAdjacentTimeframes({ coin: 'ETH', timeframe: '4h' });
    service.prefetchAdjacentTimeframes({ coin: 'BTC', timeframe: '1h' });
    expect(idle).toHaveLength(0);
  });

  it.each([
    ['1d', ['8h', '1w']],
    ['1w', ['1d', '1M']],
    ['1M', ['1w']],
  ])('warms the actual visible neighbours of %s', async (timeframe, expected) => {
    await select('BTC', timeframe, `select:${timeframe}`);
    service.prefetchAdjacentTimeframes();
    idle.splice(0).forEach(callback => callback());
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(expected.length));
    expect(fetch.mock.calls.map(([, options]) => JSON.parse(options.body).interval)).toEqual(expected);
  });
});
