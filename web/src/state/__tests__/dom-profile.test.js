import { describe, expect, it } from 'vitest';
import { applyDomProfile, getDomProfile, groupDomProfile, domProfileStatus } from '../dom-profile.js';
import { normalizeTradeBatch, pruneMarketCoinCaches } from '../market-trades.js';
import { ingestDomTrades, getDomTradeActivity } from '../dom-ladder-state.js';
import { ingestWhaleResponses } from '../whale-response.js';
const level = (price, buyVol, sellVol = 0, count = 1) => ({ price: String(price), buyVol, sellVol, count, lastTime: 100 });
function full(levels, extra = {}) {
  return { coin: 'BTC', network: 'mainnet', profileId: 'profile-1', generation: 1, revision: 1, full: true,
    buyVol: levels.reduce((v,l) => v + l.buyVol, 0), sellVol: levels.reduce((v,l) => v + l.sellVol, 0),
    count: levels.reduce((v,l) => v + l.count, 0), levelCount: levels.length, levels, status: 'LIVE', gaps: [], ...extra };
}
describe('durable DOM profile', () => {
 it('conserves volume at every grouping and includes off-screen maximum and deterministic POC', () => {
  const market = {}; applyDomProfile(market, 'BTC', full([level(100,2,3),level(101,1),level(1000,10),level(2000,10)]));
  for (const spacing of [1,2,5,10,100]) {
   const group = groupDomProfile(market, 'BTC', spacing);
   expect([...group.buckets.values()].reduce((v,l)=>v+l.buyVol+l.sellVol,0)).toBe(26);
   expect(group.maximum).toBe(10); expect(group.poc).toBe(Math.round(1000/spacing));
  }
 });
 it('applies absolute updates incrementally and preserves grouping across pan and metadata refresh', () => {
  const market={};const initial=full([level(100,2),level(1000,10)]);applyDomProfile(market,'BTC',initial,100);
  const group=groupDomProfile(market,'BTC',1);
  expect(applyDomProfile(market,'BTC',{...initial,full:false,revision:2,baseRevision:1,buyVol:15,count:3,levels:[level(100,5,0,2)]},200)).toBe(true);
  expect(groupDomProfile(market,'BTC',1)).toBe(group);expect(group.maximum).toBe(10);expect(group.buckets.get(100).buyVol).toBe(5);
  expect(applyDomProfile(market,'BTC',{...getDomProfile(market,'BTC').meta,baseRevision:2,levels:[],checkpointAt:200},300)).toBe(true);
  expect(groupDomProfile(market,'BTC',1)).toBe(group);expect(getDomProfile(market,'BTC').meta.checkpointAt).toBe(200);
 });
 it('requires full recovery after a missing revision and never accepts partial data as complete', () => {
  const market={}; const initial=full([level(100,2)]);applyDomProfile(market,'BTC',initial);
  expect(applyDomProfile(market,'BTC',{...initial,full:false,revision:3,baseRevision:2})).toBe(false);
  expect(getDomProfile(market,'BTC').levels.get('100').buyVol).toBe(2);expect(domProfileStatus(market,'BTC')).toBe('SYNCING');
  expect(applyDomProfile(market,'BTC',full([level(100,4,0,3)],{revision:3}))).toBe(true);
  expect(getDomProfile(market,'BTC').needsSnapshot).toBe(false);
 });
 it('rejects late generations/snapshots and clears whale markers after profile reset', () => {
  const whaleMap=new Map([['100',{maxPrintNotional:1e6}]]);const market={domTradeCache:new Map([['BTC',whaleMap]])};
  const old=full([level(100,2)]);applyDomProfile(market,'BTC',old);
  applyDomProfile(market,'BTC',full([],{profileId:'profile-2',generation:2,revision:1}));
  expect(applyDomProfile(market,'BTC',{...old,revision:100})).toBe(false);
  expect(applyDomProfile(market,'BTC',{...old,full:false,revision:101,baseRevision:100})).toBe(false);
  expect(getDomProfile(market,'BTC').meta.count).toBe(0);expect(market.domTradeCache.get('BTC')).toBeUndefined();expect(whaleMap.size).toBe(0);
 });
 it('clears markers even when an old profile body was evicted, then rejects delayed previous-period prints', () => {
  const boundary = 1700000000100;
  const market={};
  applyDomProfile(market,'BTC',full([level(100,2)],{startedAt:boundary-1000}));
  market.domTradeCache=new Map([['BTC',new Map([['100',{maxPrintNotional:1e6}]])]]);
  market.domProfileCache.delete('BTC');
  expect(applyDomProfile(market,'BTC',full([],{profileId:'next-week',generation:2,startedAt:boundary}))).toBe(true);
  expect(market.domTradeCache.get('BTC')).toBeUndefined();
  const rows=[{time:boundary-1,px:100,sz:10000,isBuy:true,isWhale:true,notional:1e6,tradeId:'old'},
    {time:boundary,px:101,sz:20000,isBuy:true,isWhale:true,notional:2e6,tradeId:'new'}];
  ingestDomTrades(market,'BTC',rows);ingestWhaleResponses(market,'BTC',rows);
  const activity=[...getDomTradeActivity(market,'BTC').values()];
  expect(activity).toHaveLength(1);expect(activity[0].px).toBe(101);expect(activity[0].whaleBuyNotional).toBe(2e6);
  expect(market.whaleEventCache.get('BTC').map(x=>x.tradeId)).toEqual(['new']);
  expect(applyDomProfile(market,'BTC',full([level(100,2)],{revision:100,startedAt:boundary-1000}))).toBe(false);
  expect(getDomProfile(market,'BTC').meta.profileId).toBe('next-week');
 });
 it('retains more than 2000 prices across warm-set pruning', () => {
  const market={};applyDomProfile(market,'BTC',full(Array.from({length:2100},(_,i)=>level(100+i,1))));
  pruneMarketCoinCaches(market,[]);expect(getDomProfile(market,'BTC').levels.size).toBe(2100);
 });
 it('rejects malformed snapshots and inconsistent deltas without mutating totals', () => {
  const market={};const initial=full([level(100,2)]);applyDomProfile(market,'BTC',initial);
  expect(applyDomProfile(market,'BTC',full([level(100,NaN)]))).toBe(false);
  expect(applyDomProfile(market,'BTC',{...initial,full:false,revision:2,baseRevision:1,levels:[level(100,1)]})).toBe(false);
  expect(getDomProfile(market,'BTC').meta.buyVol).toBe(2);
 });
 it('bounds disposable browser profile cache without touching persisted ownership', () => {
  const market={};for(let i=0;i<20;i++)applyDomProfile(market,`C${i}`,{...full([level(100,1)]),coin:`C${i}`});
  expect(market.domProfileCache.size).toBe(8);
 });
 it('reports stale connection, paused and gap coverage explicitly', () => {
  const market={};applyDomProfile(market,'BTC',full([level(100,2)],{status:'GAPS'}),100);
  expect(domProfileStatus(market,'BTC',200,true)).toBe('GAPS');expect(domProfileStatus(market,'BTC',20101,true)).toBe('OFFLINE');
  expect(domProfileStatus(market,'BTC',200,false)).toBe('OFFLINE');
 });
 it('uses time, coin and tid for public identity', () => {
  const market={};const first={tid:7,time:1,px:'100',sz:'1',side:'B'};
  expect(normalizeTradeBatch(market,'BTC',[first,first,{...first,time:2}])).toHaveLength(2);
  expect(normalizeTradeBatch(market,'ETH',[first])).toHaveLength(1);
 });
});
