/** @vitest-environment jsdom */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
vi.mock('../../chart/chart-render.js', () => ({ scheduleChartRender: vi.fn(), bufferLiveChartCandle: vi.fn() }));
vi.mock('../../services/market-service.js', () => ({ fetchCandles: vi.fn(), ensureActiveCvdRefresh: vi.fn() }));
vi.mock('../../render/trades.js', () => ({ renderLiquidations: vi.fn(), renderOrderFlow: vi.fn(), renderTrades: vi.fn() }));
let resetSubscriptions;
beforeEach(async () => {
 vi.resetModules(); vi.useFakeTimers(); vi.setSystemTime(new Date('2026-10-05T23:00:00Z'));
 vi.spyOn(console,'warn').mockImplementation(()=>{});
 globalThis.fetch=vi.fn(); document.body.innerHTML='';
 const {AppState}=await import('../../state/store.js');
 AppState.connection.marketState='connected'; AppState.trading.currentCoin='BTC';AppState.trading.currentTimeframe='2h';
 const actions=await import('../market-ws.js');resetSubscriptions=actions.resetMarketSubscriptions;
 actions.beginMarketStreamEpoch();
});
afterEach(()=>{resetSubscriptions?.();vi.clearAllTimers();vi.useRealTimers();vi.restoreAllMocks();});
const response=()=>({ok:true,status:200,json:async()=>({acceptedTradeCoins:['BTC']})});
it('retries exhausted subscription POSTs without requiring a socket close or focus event',async()=>{
 const {subscribeMarket}=await import('../market-ws.js');
 const {AppState}=await import('../../state/store.js');
 fetch.mockRejectedValueOnce(new Error('offline')).mockRejectedValueOnce(new Error('offline')).mockRejectedValueOnce(new Error('offline')).mockResolvedValue(response());
 const initial=subscribeMarket('BTC','2h',['BTC']);
 await vi.advanceTimersByTimeAsync(1000);expect(await initial).toBe(false);
 await vi.advanceTimersByTimeAsync(1000);
 expect(fetch).toHaveBeenCalledTimes(4);expect(AppState.connection.acceptedTradeCoins).toEqual(['BTC']);
 const bodies=fetch.mock.calls.map(([,opts])=>JSON.parse(opts.body));
 expect(bodies[3].sessionId).toBe(bodies[0].sessionId);expect(bodies[3].generation).toBeGreaterThan(bodies[0].generation);
 await vi.advanceTimersByTimeAsync(60000);expect(fetch).toHaveBeenCalledTimes(4);
});
it('cancels subscription retry on socket replacement and creates a new intent session',async()=>{
 const {subscribeMarket,beginMarketStreamEpoch}=await import('../market-ws.js');
 const {AppState}=await import('../../state/store.js');
 fetch.mockRejectedValue(new Error('offline'));
 const first=subscribeMarket('BTC','2h',['BTC']);await vi.advanceTimersByTimeAsync(1000);await first;
 const oldSession=AppState.connection.marketSessionId;beginMarketStreamEpoch();
 expect(AppState.connection.marketSessionId).not.toBe(oldSession);
 await vi.advanceTimersByTimeAsync(60000);expect(fetch).toHaveBeenCalledTimes(3);
});
it('cancels old retry when a newer selection succeeds',async()=>{
 const {subscribeMarket}=await import('../market-ws.js');
 fetch.mockRejectedValueOnce(new Error('offline')).mockRejectedValueOnce(new Error('offline')).mockRejectedValueOnce(new Error('offline')).mockResolvedValue(response());
 const first=subscribeMarket('BTC','2h',['BTC']);await vi.advanceTimersByTimeAsync(1000);await first;
 await subscribeMarket('BTC','4h',['BTC']);await vi.advanceTimersByTimeAsync(60000);
 expect(fetch).toHaveBeenCalledTimes(4);expect(JSON.parse(fetch.mock.calls[3][1].body).interval).toBe('4h');
});
