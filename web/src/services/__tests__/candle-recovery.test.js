/** @vitest-environment jsdom */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
const requests = vi.hoisted(() => ({ fetch: vi.fn() }));
vi.mock('../chart-data.js', () => ({ fetchChartCandles: requests.fetch }));
vi.mock('../../chart/chart-render.js', () => ({ initChart: vi.fn(), updateChart: vi.fn() }));
vi.mock('../rvwap-source-service.js', () => ({ hasEnabledRvwap: () => false, scheduleActiveRvwapHydration: vi.fn() }));
vi.mock('../../ui/topbar.js', () => ({ syncPriceConsumers: vi.fn() }));
const row = (t,c,n) => ({t,o:'100',h:'120',l:'90',c:String(c),v:String(n),n});
beforeEach(() => { vi.resetModules(); requests.fetch.mockReset(); });
afterEach(() => { vi.clearAllTimers(); });
it('does not overwrite a live quote or its freshness with late history', async () => {
 const {AppState,setCandleCacheEntry}=await import('../../state/store.js');
 const {setMarketCandles,setMarketPrice}=await import('../../state/market-state.js');
 const {fetchCandles}=await import('../chart-candle-service.js');
 AppState.trading.currentCoin='BTC';AppState.trading.currentTimeframe='1m';
 AppState.market.allMids={};AppState.market.lastPriceUpdateAt={};
 const t=Math.floor(Date.now()/60000)*60;
 const history=[row(t-8*86400,100,1),row(t,101,5)];
 setCandleCacheEntry('BTC:1m',history);setMarketCandles(history);
 let resolve;requests.fetch.mockImplementation(()=>new Promise(r=>{resolve=r;}));
 const work=fetchCandles({coin:'BTC',timeframe:'1m',forceAuthoritative:true});
 setMarketPrice('BTC',119);const liveAt=AppState.market.lastPriceUpdateAt.BTC;
 resolve(history);await work;
 expect(AppState.trading.currentPrice).toBe(119);
 expect(AppState.market.allMids.BTC).toBe('119');
 expect(AppState.market.lastPriceUpdateAt.BTC).toBe(liveAt);
});
it('seeds an empty price from history without claiming a fresh market quote', async () => {
 const {AppState,setCandleCacheEntry}=await import('../../state/store.js');
 const {setMarketCandles}=await import('../../state/market-state.js');
 const {fetchCandles}=await import('../chart-candle-service.js');
 AppState.trading.currentCoin='BTC';AppState.trading.currentTimeframe='1m';
 AppState.market.allMids={};AppState.market.lastPriceUpdateAt={};
 const t=Math.floor(Date.now()/60000)*60;
 const history=[row(t-8*86400,100,1),row(t,101,5)];
 setCandleCacheEntry('BTC:1m',history);setMarketCandles(history);
 requests.fetch.mockResolvedValue(history);
 await fetchCandles({coin:'BTC',timeframe:'1m',forceAuthoritative:true});
 expect(AppState.trading.currentPrice).toBe(101);
 expect(AppState.market.lastPriceUpdateAt.BTC).toBeUndefined();
});
it('merges a delayed REST book underneath a newer BBO', async () => {
 const {AppState}=await import('../../state/store.js');
 const api=await import('../api.js');
 const {mergeLiveBook}=await import('../../state/market-book.js');
 const {fetchL2Snapshot}=await import('../chart-candle-service.js');
 AppState.trading.currentCoin='BTC';AppState.market.bookFeedCache=new Map();AppState.market.bookCache=new Map();
 const now=Date.now();
 mergeLiveBook(AppState.market,'BTC',{bids:[{px:110,sz:1}],asks:[{px:112,sz:1}]},{kind:'bbo',time:now,now});
 vi.spyOn(api,'apiPost').mockResolvedValue({time:now-1000,levels:[[{px:'99',sz:'1'}],[{px:'101',sz:'1'}]]});
 await fetchL2Snapshot('BTC');
 expect(AppState.market.book.bids[0].px).toBe(110);
 expect(AppState.market.book.asks[0].px).toBe(112);
});
it('preserves a live bucket received while authoritative history is pending', async () => {
 const {AppState,candleCache,setCandleCacheEntry} = await import('../../state/store.js');
 const {setMarketCandles} = await import('../../state/market-state.js');
 const {mergeCandle} = await import('../../state/market-candles.js');
 const {fetchCandles} = await import('../chart-candle-service.js');
 AppState.trading.currentCoin='BTC'; AppState.trading.currentTimeframe='1m';
 const t=Math.floor(Date.now()/60000)*60;
 const original=[row(t-8*86400,100,1),row(t-60,101,5)];
 setCandleCacheEntry('BTC:1m',original); setMarketCandles(original);
 let resolve; requests.fetch.mockImplementation(() => new Promise(r => {resolve=r;}));
 const pending=fetchCandles({coin:'BTC',timeframe:'1m',forceAuthoritative:true});
 for(let i=0;i<10 && !resolve;i++) await Promise.resolve();
 expect(resolve).toBeTypeOf('function');
 const live=mergeCandle({existing:original,incoming:row(t,115,20)});
 setCandleCacheEntry('BTC:1m',live); setMarketCandles(live);
 resolve([row(t-60,102,6)]);
 await pending;
 expect(AppState.market.candles.at(-1).t).toBe(t);
 expect(candleCache.get('BTC:1m').some(c=>c.t===t)).toBe(true);
});
it('preserves newer live same-bucket counters and CVD during history loading', async () => {
 const {AppState,candleCache,setCandleCacheEntry} = await import('../../state/store.js');
 const {setMarketCandles} = await import('../../state/market-state.js');
 const {fetchCandles} = await import('../chart-candle-service.js');
 AppState.trading.currentCoin='BTC';AppState.trading.currentTimeframe='1m';
 const t=Math.floor(Date.now()/60000)*60;
 const original=[row(t-8*86400,100,1),{...row(t,101,5),cvdDelta:2}];
 setCandleCacheEntry('BTC:1m',original);setMarketCandles(original);
 let resolve;requests.fetch.mockImplementation(()=>new Promise(r=>{resolve=r;}));
 const pending=fetchCandles({coin:'BTC',timeframe:'1m',forceAuthoritative:true});
 for(let i=0;i<10&&!resolve;i++)await Promise.resolve();
 const live=[original[0],{...row(t,115,20),cvdDelta:14}];
 setCandleCacheEntry('BTC:1m',live);setMarketCandles(live);
 resolve([{...row(t,102,6),cvdDelta:3}]);await pending;
 expect(AppState.market.candles.at(-1)).toEqual(expect.objectContaining({c:'115',n:20,cvdDelta:14}));
});
it('accepts a snapshot with more trades than the live tick received during the request', async () => {
 const {AppState,setCandleCacheEntry} = await import('../../state/store.js');
 const {setMarketCandles} = await import('../../state/market-state.js');
 const {fetchCandles} = await import('../chart-candle-service.js');
 AppState.trading.currentCoin='BTC';AppState.trading.currentTimeframe='1m';
 const t=Math.floor(Date.now()/60000)*60;
 const original=[row(t-8*86400,100,1),row(t,101,5)];
 setCandleCacheEntry('BTC:1m',original);setMarketCandles(original);
 let resolve;requests.fetch.mockImplementation(()=>new Promise(r=>{resolve=r;}));
 const pending=fetchCandles({coin:'BTC',timeframe:'1m',forceAuthoritative:true});
 for(let i=0;i<10&&!resolve;i++)await Promise.resolve();
 const live=[original[0],row(t,115,20)];setCandleCacheEntry('BTC:1m',live);setMarketCandles(live);
 resolve([row(t,116,22)]);await pending;
 expect(AppState.market.candles.at(-1)).toEqual(expect.objectContaining({c:'116',n:22}));
});
it('keeps live updates when delayed background scrollback extends the active chart', async () => {
 const {AppState,candleCache,setCandleCacheEntry} = await import('../../state/store.js');
 const {setMarketCandles} = await import('../../state/market-state.js');
 const {fetchCandles} = await import('../chart-candle-service.js');
 AppState.trading.currentCoin='BTC';AppState.trading.currentTimeframe='1m';
 const t=Math.floor(Date.now()/60000)*60;
 let resolveHistory;requests.fetch.mockResolvedValueOnce([row(t-60,101,5)]).mockImplementationOnce(()=>new Promise(r=>{resolveHistory=r;}));
 await fetchCandles({coin:'BTC',timeframe:'1m',forceAuthoritative:true});
 for(let i=0;i<10&&!resolveHistory;i++)await Promise.resolve();
 expect(resolveHistory).toBeTypeOf('function');
 const live=[row(t-60,101,5),row(t,115,20)];setCandleCacheEntry('BTC:1m',live);setMarketCandles(live);
 resolveHistory([row(t-8*86400,100,1)]);
 for(let i=0;i<20;i++)await Promise.resolve();
 expect(AppState.market.candles.at(-1).t).toBe(t);
 expect(candleCache.get('BTC:1m')[0].t).toBe(t-8*86400);
});

it('bypasses fresh cache check on 1w when current week bucket is missing', async () => {
 const { AppState, setCandleCacheEntry } = await import('../../state/store.js');
 const { fetchCandles } = await import('../chart-candle-service.js');
 AppState.trading.currentCoin = 'BTC';
 AppState.trading.currentTimeframe = '1w';
 const now = Date.now();
 const lastWeek = now - 10 * 86400 * 1000;
 const resident = [row(Math.floor(lastWeek / 1000), 80000, 100)];
 setCandleCacheEntry('BTC:1w', resident);

 let fetched = false;
 requests.fetch.mockImplementation(() => {
   fetched = true;
   return Promise.resolve(resident);
 });

 await fetchCandles({ coin: 'BTC', timeframe: '1w' });

 expect(fetched).toBe(true);
});

it('forwards forceAuthoritative to fetchChartCandles', async () => {
 const { AppState, setCandleCacheEntry } = await import('../../state/store.js');
 const { fetchCandles } = await import('../chart-candle-service.js');
 AppState.trading.currentCoin = 'BTC';
 AppState.trading.currentTimeframe = '1m';
 const now = Date.now();
 const resident = [row(Math.floor(now / 1000), 80000, 100)];
 setCandleCacheEntry('BTC:1m', resident);

 let fetchedOpts = null;
 requests.fetch.mockImplementation((opts) => {
   fetchedOpts = opts;
   return Promise.resolve(resident);
 });

 await fetchCandles({ coin: 'BTC', timeframe: '1m', forceAuthoritative: true });

 expect(fetchedOpts?.forceAuthoritative).toBe(true);
 expect(fetchedOpts?.authoritative).toBe(true);
});
