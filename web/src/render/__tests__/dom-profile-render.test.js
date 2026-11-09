/** @vitest-environment jsdom */
import { beforeEach, afterEach, expect, it, vi } from 'vitest';
import { AppState } from '../../state/store.js';
import { applyDomProfile } from '../../state/dom-profile.js';
import { renderDomLadder, noteDomBookCoin, resetDomScaleState } from '../dom-ladder.js';
const snapshot = (levels, extra={}) => ({ coin:'ETH',network:'mainnet',profileId:'id1',generation:1,revision:1,full:true,
 levels,buyVol:levels.reduce((v,l)=>v+l.buyVol,0),sellVol:levels.reduce((v,l)=>v+l.sellVol,0),count:levels.reduce((v,l)=>v+l.count,0),levelCount:levels.length,status:'LIVE',gaps:[],startedAt:100,coveredThrough:Date.now(),...extra });
const level=(price,buyVol,sellVol=0)=>({price:String(price),buyVol,sellVol,count:1,lastTime:Date.now()-1000});
beforeEach(()=>{
 vi.useFakeTimers(); resetDomScaleState();
 document.body.innerHTML='<div class="book-panel"><div id="domVolumeLabel"></div><span id="domProfileStatus" class="dom-profile-info" role="img"></span><button id="domProfileReset"></button><select id="domVolumeMode"><option value="session">SESSION</option></select><div id="domLadderList"></div></div>';
 AppState.market.domProfileCache=new Map();AppState.market.domProfileErrors=new Map();AppState.market.domTradeCache=new Map();
 AppState.trading.currentCoin='ETH';AppState.connection.marketState='connected';AppState.market.book={bids:[{px:3000,sz:1},{px:2999.5,sz:1}],asks:[{px:3001,sz:1},{px:3001.5,sz:1}]};noteDomBookCoin('ETH');
});
afterEach(()=>{ vi.clearAllTimers();vi.useRealTimers(); });
it('uses off-screen profile peak for visible bar widths without hover details',()=>{
 applyDomProfile(AppState.market,'ETH',snapshot([level(3000,2,3),level(4000,100)]));renderDomLadder();
 const row=[...document.querySelectorAll('.book-row')].find(row=>Number(row.dataset.arg)===3000);
 expect(row.querySelector('.dom-vol > i').style.width).toBe('5%');expect(row.querySelector('.dom-vol > i').style.opacity).toBe('0.65');
 expect(row.hasAttribute('title')).toBe(false);
 expect(document.getElementById('domProfileStatus').hasAttribute('title')).toBe(false);expect(document.getElementById('domVolumeLabel').textContent).toBe('PROFILE');
});
it('does not substitute temporary whale cache volume when authoritative profile is unavailable',()=>{
 AppState.market.domTradeCache.set('ETH',new Map([['3000',{px:3000,buyVol:100,sellVol:0,lastTime:Date.now(),maxPrintNotional:1000000,maxPrintSide:'buy',whaleBuyNotional:1000000,whaleSellNotional:0}]]));renderDomLadder();
 const row=[...document.querySelectorAll('.book-row')].find(row=>Number(row.dataset.arg)===3000);
 expect(row.querySelector('.dom-vol > i').style.width).toBe('0%');expect(row.querySelector('.whale-mark') || row.innerHTML).toBeTruthy();
 expect(document.getElementById('domProfileStatus').dataset.status).toBe('WAITING');
});
it('keeps the compact coverage status without expanded inspection',()=>{
 applyDomProfile(AppState.market,'ETH',snapshot([level(3000,2)],{status:'GAPS',gaps:[{from:100,to:200,reason:'Collection interrupted'}]}));renderDomLadder();
 const status=document.getElementById('domProfileStatus');status.click();
 expect(status.dataset.status).toBe('GAPS');expect(status.getAttribute('aria-label')).toBe('Profile gaps');
 expect(status.hasAttribute('title')).toBe(false);expect(document.getElementById('domInspect')).toBeNull();
});
