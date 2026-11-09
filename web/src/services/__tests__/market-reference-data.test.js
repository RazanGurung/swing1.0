import { describe, expect, it, vi } from 'vitest';

import { createMarketReferenceDataService } from '../market-reference-data.js';

describe('market reference data service', () => {
  it('paints completed funding while leverage remains pending without duplicate completion paints', async () => {
    let finish;
    const meta = [{ universe: [{ name: 'BTC' }] }, [{}]];
    const funding = [{ fundingRate: '0.0001' }];
    const updateExchangeHtml = vi.fn();
    const service = createMarketReferenceDataService({
      getCurrentCoin: () => 'BTC', getWalletAddress: () => '0xaccount', getDex: () => '',
      hlPost: async body => body.type === 'fundingHistory' ? funding : meta,
      fetchWithDedup: (_key, factory) => factory(), updateExchangeHtml,
      apiPost: () => new Promise(resolve => { finish = resolve; }),
    });
    const work = service.refreshExchangeInfo('BTC');
    await vi.waitFor(() => expect(updateExchangeHtml).toHaveBeenCalledWith('BTC', meta, funding, null));
    finish({ leverage: 10 });
    await work;
    expect(updateExchangeHtml).toHaveBeenCalledTimes(3);
    expect(updateExchangeHtml).toHaveBeenLastCalledWith('BTC', meta, funding, { leverage: 10 });
  });

  it('does one public paint when current funding is available and no account read is needed', async () => {
    const meta = [{ universe: [{ name: 'BTC' }] }, [{ funding: '0' }]];
    const updateExchangeHtml = vi.fn();
    const service = createMarketReferenceDataService({ getCurrentCoin: () => 'BTC', getDex: () => '',
      findAssetCtx: () => meta[1][0], hlPost: async () => meta,
      fetchWithDedup: (_key, factory) => factory(), updateExchangeHtml });
    await service.refreshExchangeInfo('BTC', { includeActiveAssetData: false });
    expect(updateExchangeHtml).toHaveBeenCalledTimes(1);
  });

  it('does not return another account\'s leverage when funding finishes after an account switch', async () => {
    let address = '0xold', finish;
    const updateExchangeHtml = vi.fn();
    const service = createMarketReferenceDataService({ getCurrentCoin: () => 'BTC', getDex: () => '',
      getWalletAddress: () => address, apiPost: async () => ({ leverage: 10 }),
      hlPost: body => body.type === 'fundingHistory' ? new Promise(resolve => { finish = resolve; })
        : Promise.resolve([{ universe: [{ name: 'BTC' }] }, [{}]]),
      fetchWithDedup: (_key, factory) => factory(), updateExchangeHtml });
    const work = service.refreshExchangeInfo('BTC');
    await vi.waitFor(() => expect(updateExchangeHtml).toHaveBeenLastCalledWith('BTC', expect.any(Array), null, { leverage: 10 }));
    address = '0xnew'; finish([{ fundingRate: '0.0001' }]);
    expect((await work).activeAssetData).toBeNull();
    expect(updateExchangeHtml).toHaveBeenLastCalledWith('BTC', expect.any(Array), [{ fundingRate: '0.0001' }], null);
  });
  it('paints public metadata before a slow leverage read and fences its later account result', async () => {
    let address = '0xold', finish;
    const meta = [{ universe: [{ name: 'BTC' }] }, [{ funding: '0.0001', markPx: '100', openInterest: '20' }]];
    const updateExchangeHtml = vi.fn();
    const service = createMarketReferenceDataService({
      getCurrentCoin: () => 'BTC', getWalletAddress: () => address, getDex: () => '',
      findAssetCtx: () => meta[1][0], hlPost: async () => meta,
      fetchWithDedup: (_key, factory) => factory(), updateExchangeHtml,
      apiPost: () => new Promise(resolve => { finish = resolve; }),
    });
    const work = service.refreshExchangeInfo('BTC');
    await vi.waitFor(() => expect(updateExchangeHtml).toHaveBeenCalledWith('BTC', meta, null, null));
    address = '0xnew';
    finish({ leverage: 50 });
    const result = await work;
    expect(result.activeAssetData).toBeNull();
    expect(updateExchangeHtml.mock.calls.every(call => call[3] === null)).toBe(true);
  });

  it('starts funding fallback while account leverage is still pending', async () => {
    let finish;
    const updateExchangeHtml = vi.fn();
    const hlPost = vi.fn(body => Promise.resolve(body.type === 'fundingHistory'
      ? [{ fundingRate: '0.0001' }] : [{ universe: [{ name: 'BTC' }] }, [{}]]));
    const service = createMarketReferenceDataService({
      getCurrentCoin: () => 'BTC', getWalletAddress: () => '0xold', getDex: () => '',
      hlPost, fetchWithDedup: (_key, factory) => factory(), updateExchangeHtml,
      apiPost: () => new Promise(resolve => { finish = resolve; }),
    });
    const work = service.refreshExchangeInfo('BTC');
    await vi.waitFor(() => expect(hlPost).toHaveBeenCalledWith(expect.objectContaining({ type: 'fundingHistory' })));
    finish({ leverage: 10 });
    expect((await work).funding).toEqual([{ fundingRate: '0.0001' }]);
    expect(updateExchangeHtml).toHaveBeenLastCalledWith('BTC', expect.any(Array), [{ fundingRate: '0.0001' }], { leverage: 10 });
  });
  it('drops old account leverage while retaining public metadata', async () => {
    let address = '0xold', finish;
    const updateExchangeHtml = vi.fn();
    const meta = [{ universe: [{name:'BTC'}] }, [{funding:'0.0001'}]];
    const svc = createMarketReferenceDataService({
      getCurrentCoin: () => 'BTC', getWalletAddress: () => address, getDex: () => '',
      findAssetCtx: () => meta[1][0], hlPost: async () => meta,
      fetchWithDedup: (_key, factory) => factory(), updateExchangeHtml,
      apiPost: () => new Promise(resolve => {finish = resolve;}),
    });
    const work = svc.refreshExchangeInfo('BTC');
    address = '0xnew';
    finish({leverage: 50});
    await work;
    expect(updateExchangeHtml).toHaveBeenLastCalledWith('BTC',meta,null,null);
  });

  it('does not attach a legacy VWAP response to a different current coin', async () => {
    let coin = 'BTC', finish;
    const applyVwapResult = vi.fn();
    const svc = createMarketReferenceDataService({
      getCurrentCoin: () => coin, getDex: () => '', applyVwapResult,
      hlPost: () => new Promise(resolve => {finish = resolve;}),
      fetchWithDedup: (_key, factory) => factory(),
    });
    const work = svc.fetchVWAP('BTC');
    coin = 'ETH';
    finish([{t:Date.now(),h:'101',l:'99',c:'100',v:'1'}]);
    expect(await work).toEqual(expect.objectContaining({vwap:100}));
    expect(applyVwapResult).not.toHaveBeenCalled();
  });
  it.each(['0', '0.0001', '-0.0002'])('uses current metadata funding %s without fetching settled history', async funding => {
    const meta = [{ universe: [{ name: 'BTC' }] }, [{ funding }]];
    const hlPost = vi.fn().mockResolvedValue(meta);
    const updateExchangeHtml = vi.fn();
    const service = createMarketReferenceDataService({
      getCurrentCoin: () => 'BTC', getDex: () => '',
      findAssetCtx: (value, coin) => coin === 'BTC' ? value[1][0] : null,
      hlPost, fetchWithDedup: (_key, factory) => factory(), updateExchangeHtml,
    });
    const result = await service.refreshExchangeInfo('BTC', { includeActiveAssetData: false });
    expect(hlPost).toHaveBeenCalledTimes(1);
    expect(hlPost.mock.calls[0][0].type).toBe('metaAndAssetCtxs');
    expect(result.meta).toBe(meta);
    expect(result.funding).toBeNull();
    expect(updateExchangeHtml).toHaveBeenLastCalledWith('BTC', meta, null, null);
  });

  it('reuses exchange info results inside the dedup window', async () => {
    let now = Date.parse('2026-04-18T14:00:05.000Z');
    const updateExchangeHtml = vi.fn();
    const fetchWithDedup = vi.fn((_key, factory) => factory());
    const hlPost = vi.fn()
      .mockResolvedValueOnce([{ universe: [{ name: 'BTC' }] }])
      .mockResolvedValueOnce([{ fundingRate: '0.0001' }]);

    const service = createMarketReferenceDataService({
      getCurrentCoin: () => 'BTC',
      getWalletAddress: () => '',
      getDex: () => '',
      hlPost,
      fetchWithDedup,
      apiPost: vi.fn(),
      updateExchangeHtml,
      getNow: () => now,
    });

    await service.refreshExchangeInfo('BTC', { includeActiveAssetData: false });
    now = Date.parse('2026-04-18T14:00:10.000Z');
    await service.refreshExchangeInfo('BTC', { includeActiveAssetData: false });

    expect(hlPost).toHaveBeenCalledTimes(2);
    // Progressive paint: meta-first + funding-complete on the first call, then
    // one cache-hit paint on the second call inside the dedup window.
    expect(updateExchangeHtml).toHaveBeenCalledTimes(3);
  });

  it('paints mark/OI chrome before a slow fundingHistory response settles', async () => {
    let resolveFunding;
    const fundingDeferred = new Promise((resolve) => { resolveFunding = resolve; });
    const updateExchangeHtml = vi.fn();
    const fetchWithDedup = vi.fn((_key, factory) => factory());
    const hlPost = vi.fn((body) => {
      if (body?.type === 'fundingHistory') return fundingDeferred;
      return Promise.resolve([{ universe: [{ name: 'BTC' }], markPx: '100' }]);
    });

    const service = createMarketReferenceDataService({
      getCurrentCoin: () => 'BTC',
      getWalletAddress: () => '',
      getDex: () => '',
      hlPost,
      fetchWithDedup,
      apiPost: vi.fn(),
      updateExchangeHtml,
      getNow: () => Date.parse('2026-04-18T14:00:05.000Z'),
    });

    const pending = service.refreshExchangeInfo('BTC', { includeActiveAssetData: false });
    await vi.waitFor(() => {
      expect(updateExchangeHtml).toHaveBeenCalled();
    });
    // First paint must not wait for funding.
    expect(updateExchangeHtml.mock.calls[0][2]).toBeNull();

    resolveFunding([{ fundingRate: '0.0001' }]);
    await pending;

    expect(updateExchangeHtml).toHaveBeenCalledTimes(2);
    expect(updateExchangeHtml.mock.calls[1][2]).toEqual([{ fundingRate: '0.0001' }]);
  });

  it('reuses cached vwap results inside the cache ttl', async () => {
    let now = Date.parse('2026-04-18T14:00:05.000Z');
    const applyVwapResult = vi.fn();
    const hlPost = vi.fn().mockResolvedValue([
      { t: now - 60_000, h: '101', l: '99', c: '100', v: '10' },
      { t: now, h: '102', l: '100', c: '101', v: '12' },
    ]);

    const service = createMarketReferenceDataService({
      getCurrentCoin: () => 'BTC',
      getWalletAddress: () => '',
      getDex: () => '',
      hlPost,
      fetchWithDedup: vi.fn((_key, factory) => factory()),
      apiPost: vi.fn(),
      applyVwapResult,
      getNow: () => now,
    });

    const first = await service.fetchVWAP('BTC', '15m');
    now += 10_000;
    const second = await service.fetchVWAP('BTC', '15m');

    expect(first).toEqual(second);
    expect(hlPost).toHaveBeenCalledTimes(1);
    expect(applyVwapResult).toHaveBeenCalledTimes(2);
  });

  it('builds aggregate funding-rate snapshots from the latest funding entries', async () => {
    const now = Date.parse('2026-04-18T14:00:05.000Z');
    const hlPost = vi.fn().mockImplementation(({ coin }) => Promise.resolve([
      { fundingRate: coin === 'BTC' ? '0.0002' : '0.0001' },
    ]));

    const service = createMarketReferenceDataService({
      getCurrentCoin: () => 'BTC',
      getWalletAddress: () => '',
      getDex: () => '',
      hlPost,
      fetchWithDedup: vi.fn((_key, factory) => factory()),
      apiPost: vi.fn(),
      getNow: () => now,
    });

    const fundingRates = await service.fetchFunding();

    expect(fundingRates).toEqual(expect.objectContaining({
      BTC: 0.02,
      ETH: 0.01,
    }));
    expect(Object.keys(fundingRates)).toHaveLength(8);
  });
});
