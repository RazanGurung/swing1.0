/** @vitest-environment jsdom */
import { beforeEach, it, expect, vi } from 'vitest';
beforeEach(() => { vi.resetModules(); document.body.innerHTML='<div id="equityDisplay"></div><div id="spotDisplay"></div>'; });
const response = (value) => ({ok:true,status:200,text:async()=>JSON.stringify(value)});
const state = (value, oid) => ({state:{spotUSDC:String(value),marginSummary:{accountValue:String(value)},riskSummary:{accountValue:String(value),availableMargin:String(value)}},orders:[{oid,coin:'BTC',sz:'1',limitPx:'100',side:'B'}],orderRevision:1});
it('rejects an A response after disconnect even if transport ignores abort', async()=>{
 let finish;global.fetch=vi.fn(()=>new Promise(resolve=>{finish=resolve}));
 const {AppState}=await import('../../state/store.js');const {fetchAccount}=await import('../account-service.js');const {advanceAccountSession}=await import('../../state/account-session.js');
 AppState.account.walletAddress='0xA';const pending=fetchAccount(true);advanceAccountSession();AppState.account.walletAddress='';AppState.account.state=null;AppState.account.openOrders=[];
 expect(global.fetch.mock.calls[0][1].signal.aborted).toBe(true);
 finish(response(state(1000,101)));await pending;
 expect(AppState.account.state).toBeNull();expect(AppState.account.openOrders).toEqual([]);expect(AppState.account.spotBalance).toBe(0);
});
it('late A cleanup cannot clear B pending or reuse A balances', async()=>{
 const finishes=[];global.fetch=vi.fn(()=>new Promise(resolve=>finishes.push(resolve)));
 const {AppState}=await import('../../state/store.js');const {fetchAccount}=await import('../account-service.js');const {advanceAccountSession}=await import('../../state/account-session.js');
 AppState.account.walletAddress='0xA';const a=fetchAccount(true);advanceAccountSession();AppState.account.walletAddress='0xB';const b=fetchAccount(true);
 finishes[0](response(state(1000,101)));await a;
 const duplicateB=fetchAccount(true);expect(global.fetch).toHaveBeenCalledTimes(2);
 finishes[1](response(state(2000,202)));await b;await duplicateB;
 expect(AppState.account.state.riskSummary.accountValue).toBe('2000');expect(AppState.account.openOrders.map(o=>o.oid)).toEqual([202]);
});
it('rejects fills from an earlier epoch when the same account reconnects', async()=>{
 let finish;global.fetch=vi.fn(()=>new Promise(resolve=>{finish=resolve}));const {AppState}=await import('../../state/store.js');const {fetchRecentFills}=await import('../fills-service.js');const {advanceAccountSession}=await import('../../state/account-session.js');
 AppState.account.walletAddress='0xA';AppState.account.fills=[];AppState.account.exchangeLeverageByCoin={BTC:10};AppState.account.defaultLeverageAppliedByCoin={BTC:10};const pending=fetchRecentFills();advanceAccountSession();finish(response([{oid:101,coin:'BTC',time:1,sz:'1',px:'100'}]));await pending;
 expect(AppState.account.fills).toEqual([]);expect(AppState.account.exchangeLeverageByCoin).toEqual({});expect(AppState.account.defaultLeverageAppliedByCoin).toEqual({});
});
it('rejects old-account leverage before applying UI or defaults',async()=>{
 let finish;global.fetch=vi.fn(()=>new Promise(resolve=>{finish=resolve}));const {AppState}=await import('../../state/store.js');const {fetchExchangeLeverage}=await import('../account-service.js');const {advanceAccountSession}=await import('../../state/account-session.js');AppState.account.walletAddress='0xA';const pending=fetchExchangeLeverage('BTC',{applyUi:false});advanceAccountSession();AppState.account.walletAddress='0xB';finish(response({leverage:{value:10}}));await pending;expect(AppState.account.exchangeLeverageByCoin).toEqual({});
});
