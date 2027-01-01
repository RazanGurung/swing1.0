/** @vitest-environment jsdom */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
vi.mock('../api.js',()=>({apiGet:vi.fn(),apiPost:vi.fn()}));
vi.mock('../../render/dom-ladder.js',()=>({scheduleDomLadderRender:vi.fn()}));
let service,AppState,api;
const full=(extra={})=>({coin:'BTC',network:'mainnet',profileId:'old',generation:1,revision:1,full:true,levels:[{price:'100',buyVol:2,sellVol:0,count:1,lastTime:100}],buyVol:2,sellVol:0,count:1,levelCount:1,status:'LIVE',gaps:[],...extra});
beforeEach(async()=>{
 vi.resetModules();vi.useFakeTimers();vi.clearAllMocks();
 document.body.innerHTML='<button id="domProfileStatus"></button><button id="domProfileReset"></button>';
 ({AppState}=await import('../../state/store.js'));AppState.trading.currentCoin='BTC';AppState.connection.marketState='connected';
 api=await import('../api.js');service=await import('../dom-profile-service.js');
});
afterEach(()=>{vi.clearAllTimers();vi.useRealTimers();});
it('coalesces snapshot recovery and fetches metadata only after authoritative hydration',async()=>{
 let resolve;api.apiGet.mockImplementation(()=>new Promise(done=>{resolve=done}));
 const first=service.refreshDomProfile('BTC');const second=service.refreshDomProfile('BTC');expect(api.apiGet).toHaveBeenCalledTimes(1);
 resolve(full());await Promise.all([first,second]);expect(AppState.market.domProfileCache.get('BTC').meta.count).toBe(1);
 api.apiGet.mockResolvedValue({...full(),full:false,baseRevision:1,levels:[]});await service.refreshDomProfile('BTC');
 expect(api.apiGet.mock.calls[1][0]).toContain('profileId=old');expect(api.apiGet.mock.calls[1][0]).toContain('revision=1');
});
it('a late pre-reset snapshot cannot recreate archived volume or restore cleared whale state',async()=>{
 service.receiveDomProfile('BTC',full());const whales=new Map([['100',{maxPrintNotional:1e6}]]);AppState.market.domTradeCache=new Map([['BTC',whales]]);
 let resolve;api.apiGet.mockImplementation(()=>new Promise(done=>{resolve=done}));const inFlight=service.refreshDomProfile('BTC');
 vi.spyOn(window,'confirm').mockReturnValue(true);api.apiPost.mockResolvedValue(full({profileId:'new',generation:2,revision:1,levels:[],buyVol:0,count:0,levelCount:0}));
 await service.resetDomProfile();resolve(full({revision:100}));await inFlight;
 expect(api.apiPost).toHaveBeenCalledWith('/api/dom-profile/reset',{coin:'BTC',profileId:'old'});
 expect(AppState.market.domProfileCache.get('BTC').meta.profileId).toBe('new');expect(AppState.market.domProfileCache.get('BTC').meta.count).toBe(0);
 expect(AppState.market.domTradeCache.get('BTC')).toBeUndefined();expect(whales.size).toBe(0);
});
it('a failed snapshot keeps existing history and exposes its unavailable status',async()=>{
 service.receiveDomProfile('BTC',full());api.apiGet.mockRejectedValue(new Error('storage unavailable'));await service.refreshDomProfile('BTC');
 expect(AppState.market.domProfileCache.get('BTC').meta.count).toBe(1);expect(AppState.market.domProfileErrors.get('BTC')).toBe('storage unavailable');
});

const policy = (mode = 'weekly', revision = 1) => ({ mode, revision, timezone: 'UTC', effectiveAt: 1700000000000 });
it('keeps the collapsed schedule summary in sync with confirmed policy, saving and errors', async () => {
 document.body.insertAdjacentHTML('beforeend','<span id="domResetScheduleSummary">Loading…</span><select id="domProfileResetMode"><option value="manual">Manual</option><option value="daily">Daily</option><option value="weekly">Weekly</option></select>');
 const summary = document.getElementById('domResetScheduleSummary');
 api.apiGet.mockResolvedValue(policy());await service.refreshDomResetPolicy();
 expect(summary.textContent).toBe('Weekly · UTC');
 let done;api.apiPost.mockImplementation(()=>new Promise(resolve=>{done=resolve}));
 const write=service.setDomResetMode('daily');expect(summary.textContent).toBe('Saving…');
 done(policy('daily',2));await write;expect(summary.textContent).toBe('Daily · UTC');
 service.receiveDomProfile('BTC',full({resetPolicy:policy('manual',3)}));expect(summary.textContent).toBe('Auto-reset off');
 api.apiGet.mockRejectedValue(new Error('offline'));await service.refreshDomResetPolicy();expect(summary.textContent).toBe('Unavailable');
 api.apiGet.mockResolvedValue(policy('weekly',4));await service.refreshDomResetPolicy();expect(summary.textContent).toBe('Weekly · UTC');
});
it('loads the universal weekly UTC option and persists changes without resetting the active profile', async () => {
 document.body.insertAdjacentHTML('beforeend','<select id="domProfileResetMode" disabled><option value="manual">MANUAL</option><option value="daily">DAILY</option><option value="weekly">WEEKLY</option></select>');
 api.apiGet.mockResolvedValue(policy());
 await service.refreshDomResetPolicy();
 const control = document.getElementById('domProfileResetMode');
 expect(control.disabled).toBe(false);expect(control.value).toBe('weekly');
 service.receiveDomProfile('BTC',full());
 api.apiPost.mockResolvedValue(policy('daily',2));
 expect(await service.setDomResetMode('daily')).toBe(true);
 expect(api.apiPost).toHaveBeenCalledWith('/api/dom-profile/reset-policy',{mode:'daily',revision:1});
 expect(control.value).toBe('daily');expect(AppState.market.domProfileCache.get('BTC').meta.profileId).toBe('old');
});
it('keeps a newer global option when a stale snapshot arrives and blocks overlapping writes', async () => {
 document.body.insertAdjacentHTML('beforeend','<select id="domProfileResetMode"><option value="manual">MANUAL</option><option value="daily">DAILY</option><option value="weekly">WEEKLY</option></select>');
 service.receiveDomProfile('BTC',full({resetPolicy:policy('weekly',3)}));
 let done;api.apiPost.mockImplementation(()=>new Promise(resolve=>{done=resolve}));
 const write=service.setDomResetMode('manual');
 expect(document.getElementById('domProfileResetMode').disabled).toBe(true);
 expect(await service.setDomResetMode('daily')).toBe(false);expect(api.apiPost).toHaveBeenCalledTimes(1);
 done(policy('manual',4));await write;
 service.receiveDomProfile('BTC',full({resetPolicy:policy('daily',2)}));
 expect(document.getElementById('domProfileResetMode').value).toBe('manual');
});
it('a failed global update recovers the server selection without clearing volume or whales', async () => {
 document.body.insertAdjacentHTML('beforeend','<select id="domProfileResetMode"><option value="manual">MANUAL</option><option value="daily">DAILY</option><option value="weekly">WEEKLY</option></select>');
 service.receiveDomProfile('BTC',full({resetPolicy:policy()}));
 const whales=new Map([['100',{maxPrintNotional:1e6}]]);AppState.market.domTradeCache=new Map([['BTC',whales]]);
 api.apiPost.mockRejectedValue(new Error('schedule changed in another tab'));api.apiGet.mockResolvedValue(policy('daily',2));
 expect(await service.setDomResetMode('manual')).toBe(false);
 const control=document.getElementById('domProfileResetMode');expect(control.value).toBe('daily');expect(control.disabled).toBe(false);
 expect(control.getAttribute('aria-label')).toContain('unavailable');expect(whales.size).toBe(1);
 expect(AppState.market.domProfileCache.get('BTC').meta.count).toBe(1);
});
