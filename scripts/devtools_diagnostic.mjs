#!/usr/bin/env node
// Supplemental diagnostics: ordinary feed timings first, invasive profiling later.
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';
import { openSync, writeSync, closeSync } from 'node:fs';
import { resolve, join } from 'node:path';
import routePolicy from '../internal/middleware/api-route-policy.json' with { type: 'json' };
import { ensureCdpEndpoint, resolveCdpUrl } from './lib/cdp-browser.mjs';
import { CdpSession } from './lib/cdp-session.mjs';
import { isIsolatedSmokeApp } from './lib/recovery-smoke.mjs';

const app = new URL(process.env.PEZ_URL || 'http://127.0.0.1:5002');
assert.ok(isIsolatedSmokeApp(app), 'Use an isolated loopback runtime, never port 5001');
assert.ok(process.env.PEZ_EXPECT_BROWSER_VERSION, 'Set the version from setup-chrome.mjs to verify current Chrome');
const duration = Number(process.env.PEZ_DIAGNOSTIC_MS || 600000);
assert.ok(Number.isFinite(duration) && duration >= 60000 && duration <= 86400000, 'Diagnostic duration: 60000..86400000 ms');
const out = resolve(process.env.PEZ_DIAGNOSTIC_REPORT_DIR || 'performance-results/devtools-diagnostic');
await mkdir(out, { recursive: true });
const report = { status: 'running', startedAt: new Date().toISOString(), app: app.origin,
  durationMs: duration, checks: [], errors: [], httpErrors: [], samples: [], phases: [], feeds: {},
  diagnosticOverhead: 'Baseline excludes tracing, CPU profiles, forced GC and heap snapshots. CDP and observers still add overhead.',
  limits: ['Bounded observation does not establish overnight stability or prove absence of memory leaks.',
    'Unauthenticated runtime: private funded-account feeds and order execution are not live-tested.',
    'Heap growth includes cache hydration; compare snapshots and history counts before diagnosing a leak.'] };
const sessions = [];
let lifecycle, phase = 'baseline';
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const save = () => writeFile(join(out, 'devtools.json'), JSON.stringify(report, null, 2) + '\n');
const check = (name, passed, detail) => report.checks.push({ name, passed: Boolean(passed), detail });
const bounded = (array, value) => { if (array.length < 1000) array.push(value); };
const metrics = async () => {
  const response = await fetch(new URL('/metrics', app), { signal: AbortSignal.timeout(10000) });
  assert.equal(response.status, 200);
  return (await response.text()).split('\n').filter(line => /^(pez_(market_upstream_subscriptions|market_subscription_shed_total|upstream_rate_limited_total|downstream_stream_queue_drops_total)|go_goroutines|process_resident_memory_bytes)\b/.test(line));
};
const probeSource = `(() => {
  const p = window.__pezDiagnostic = { longTasks: [], events: [], layoutShifts: [], frames: [], hiddenFrames: 0, truncated: {}, sockets: new Set() };
  const NativeSocket = window.WebSocket;
  window.WebSocket = class extends NativeSocket { constructor(...args) { super(...args); p.sockets.add(this); this.addEventListener('close',()=>p.sockets.delete(this),{once:true}); } };
  const add = (key, value) => { if (p[key].length < 120000) p[key].push(value); else p.truncated[key] = true; };
  for (const [type, key] of [['longtask','longTasks'],['event','events'],['layout-shift','layoutShifts']]) {
    if (!PerformanceObserver.supportedEntryTypes.includes(type)) continue;
    new PerformanceObserver(list => list.getEntries().forEach(e => add(key, { duration:e.duration,
      startTime:e.startTime, interactionId:e.interactionId, value:e.value, hadRecentInput:e.hadRecentInput })))
      .observe({type,buffered:true,...(type==='event'?{durationThreshold:16}:{})});
  }
  let last;
  document.addEventListener('visibilitychange', () => { last = undefined; });
  const tick = t => { if(document.hidden) { p.hiddenFrames++; last=undefined; }
    else { if(last!=null) add('frames',t-last); last=t; } requestAnimationFrame(tick); };
  requestAnimationFrame(tick);
})();`;

async function page() {
  const response = await fetch(`${lifecycle.url}/json/new?about:blank`, { method: 'PUT', signal: AbortSignal.timeout(10000) });
  assert.equal(response.status, 200);
  const target = await response.json();
  const session = await CdpSession.connect(target.webSocketDebuggerUrl); sessions.push(session);
  session.on('Runtime.exceptionThrown', p => bounded(report.errors, { phase, exception: p.exceptionDetails }));
  session.on('Runtime.consoleAPICalled', p => {
    const text = p.args.map(a => a.value ?? a.description ?? '').join(' ');
    if (['error', 'assert'].includes(p.type) || text.includes('[chart] series.update() failed')) bounded(report.errors, { phase, console: text });
  });
  session.on('Network.responseReceived', p => { if(p.response.status >= 400) bounded(report.httpErrors, { phase, status: p.response.status, url: p.response.url }); });
  const feedKey = id => `${target.id}:${id}`;
  session.on('Network.webSocketCreated', p => { report.feeds[feedKey(p.requestId)] = { url: p.url, frames: 0, channels: {}, firstAt: null, lastAt: null, maxGapMs: 0, closed: false }; });
  session.on('Network.webSocketClosed', p => { if(report.feeds[feedKey(p.requestId)]) report.feeds[feedKey(p.requestId)].closed = true; });
  session.on('Network.webSocketFrameReceived', p => {
    const feed = report.feeds[feedKey(p.requestId)]; if(!feed || p.response.opcode !== 1) return;
    const now = p.timestamp * 1000; feed.frames++;
    if(feed.lastAt != null) feed.maxGapMs = Math.max(feed.maxGapMs, now - feed.lastAt);
    feed.firstAt ??= now; feed.lastAt = now;
    try { const body = JSON.parse(p.response.payloadData); const key = body.channel || body.type || 'other'; feed.channels[key] = (feed.channels[key] || 0) + 1; } catch { /* binary/other feed */ }
  });
  session.on('Fetch.requestPaused', p => {
    const path = new URL(p.request.url).pathname;
    const blocked = routePolicy.some(r => r.auditIntercept && r.method === p.request.method && r.route === path);
    const result = blocked ? session.call('Fetch.failRequest', { requestId:p.requestId,errorReason:'BlockedByClient' })
      : session.call('Fetch.continueRequest', { requestId:p.requestId });
    if(blocked) bounded(report.errors, { phase, unexpectedMutation: path });
    result.catch(error => bounded(report.errors,{phase,interception:String(error)}));
  });
  await Promise.all(['Page.enable','Runtime.enable','Network.enable','Performance.enable'].map(m => session.call(m)));
  // Only mutation routes are intercepted; ordinary API reads incur no interception.
  await session.call('Fetch.enable', { patterns: routePolicy.filter(r=>r.auditIntercept).map(r=>({urlPattern:app.origin+r.route})) });
  await session.call('Page.addScriptToEvaluateOnNewDocument', { source: probeSource });
  await session.call('Emulation.setDeviceMetricsOverride', { width:1600,height:1000,deviceScaleFactor:1,mobile:false });
  await session.call('Page.navigate', { url:app.href });
  await until('chart readiness', async () => session.evaluate('window.getChartDebugState?.().exchangeCandleCount > 0'), 120000);
  return session;
}
async function until(label, test, timeout = 60000) {
  const end=Date.now()+timeout;
  while(Date.now()<end) { if(await test()) return; await sleep(500); }
  throw Error(`${label} timed out`);
}
async function sample(session) {
  const state = await session.evaluate(`(() => { const d=window.getChartDebugState?.(); return {
    visible:!document.hidden, roots:document.querySelectorAll('#chartWrap .tv-lightweight-charts').length,
    chart:d&&{selection:d.selection,exchangeCandleCount:d.exchangeCandleCount,
      canonicalInvalidCount:d.canonicalInvalidCount,canonicalDuplicateCount:d.canonicalDuplicateCount,
      canonicalOutOfOrderCount:d.canonicalOutOfOrderCount}, workers:window.getIndicatorWorkerStats?.()}; })()`);
  const [dom, perf, server] = await Promise.all([session.call('Memory.getDOMCounters'),session.call('Performance.getMetrics'),metrics()]);
  const entry={at:new Date().toISOString(),phase,state,dom,performance:Object.fromEntries(perf.metrics.map(m=>[m.name,m.value])),server};
  report.samples.push(entry);
  assert.equal(state.roots,1,'Exactly one chart root');
  for(const key of ['canonicalInvalidCount','canonicalDuplicateCount','canonicalOutOfOrderCount']) assert.equal(state.chart?.[key],0,key);
  const capacity=server.find(line=>line.startsWith('pez_market_upstream_subscriptions '));
  assert.ok(capacity && Number(capacity.split(' ')[1])<=900,'Measured upstream subscription capacity <= 900');
  await save(); return entry;
}
async function click(session, selector) {
  const point=await session.evaluate(`(() => {const e=document.querySelector(${JSON.stringify(selector)});if(!e)return null;const r=e.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()`);
  assert.ok(point,'Control exists');
  for(const type of ['mousePressed','mouseReleased']) await session.call('Input.dispatchMouseEvent',{type,...point,button:'left',clickCount:1});
}
async function network(session, offline, slow = false) {
  await session.call('Network.emulateNetworkConditionsByRule',{offline,matchedNetworkConditions:slow?[{urlPattern:'',latency:150,downloadThroughput:200000,uploadThroughput:100000}]:[]});
  await session.call('Network.overrideNetworkState',{offline,latency:slow?150:0,downloadThroughput:slow?200000:-1,uploadThroughput:slow?100000:-1});
}
async function heap(session, name) {
  const file=openSync(join(out,`${name}.heapsnapshot`),'w');
  const unsubscribe=session.on('HeapProfiler.addHeapSnapshotChunk',p=>writeSync(file,p.chunk));
  try { await session.call('HeapProfiler.takeHeapSnapshot'); } finally {unsubscribe();closeSync(file);}
}
async function trace(session) {
  await session.call('Tracing.start',{categories:'devtools.timeline,v8,blink.user_timing,loading,disabled-by-default-devtools.timeline',transferMode:'ReturnAsStream'});
  try { for(const tab of ['orders','trades','fills','positions']) {await click(session,`.bottom-tab[data-tab="${tab}"]`);await sleep(1000);} await sleep(10000); }
  finally {
    const done=session.event('Tracing.tracingComplete');
    done.catch(()=>{}); // Preserve the original command error if the transport fails.
    await session.call('Tracing.end'); const {stream}=await done;
    assert.ok(stream,'Trace stream returned'); const file=openSync(join(out,'timeline.json'),'w');
    try { let chunk; do {chunk=await session.call('IO.read',{handle:stream,size:1048576});writeSync(file,chunk.base64Encoded?Buffer.from(chunk.data,'base64'):chunk.data);} while(!chunk.eof); }
    finally {closeSync(file);await session.call('IO.close',{handle:stream});}
  }
}
try {
  lifecycle=await ensureCdpEndpoint(resolveCdpUrl()); report.browser=lifecycle.version;
  const primary=await page();
  const baselineEnd=Date.now()+duration;
  while(Date.now()<baselineEnd) {
    await sample(primary);
    console.log(`Diagnostic baseline: ${report.samples.length} samples, ${Object.values(report.feeds).reduce((n,f)=>n+f.frames,0)} WebSocket frames`);
    await sleep(Math.min(10000,Math.max(0,baselineEnd-Date.now())));
  }
  report.baseline=await primary.evaluate('(({sockets,...metrics})=>metrics)(window.__pezDiagnostic)');
  const quantiles = values => {
    const sorted = values.filter(Number.isFinite).sort((a,b)=>a-b);
    const q = p => sorted[Math.max(0,Math.ceil(sorted.length*p)-1)] ?? null;
    return { count:sorted.length,p50Ms:q(0.5),p95Ms:q(0.95),maxMs:q(1) };
  };
  report.speedMeasurements = { animationFrameGaps:quantiles(report.baseline.frames),
    longTasks:quantiles(report.baseline.longTasks.map(e=>e.duration)),
    observedInteractionDurations:quantiles(report.baseline.events.filter(e=>e.interactionId).map(e=>e.duration)),
    qualification:'Event Timing samples are observations, not a complete INP or field-performance assessment.' };
  check('live market frames observed',Object.values(report.feeds).some(f=>/\/api\/market-stream/.test(f.url)&&['l2Book','bbo','trades','candle','allMids'].some(c=>f.channels[c]>0)),report.feeds);
  check('baseline has no runtime or HTTP errors',!report.errors.length&&!report.httpErrors.length);
  phase='multi-tab'; const second=await page(); await sample(second);
  await primary.call('Page.bringToFront'); await sleep(15000); await sample(primary);
  await second.call('Page.close'); second.close();
  phase='slow-cpu-network'; await primary.call('Emulation.setCPUThrottlingRate',{rate:4}); await network(primary,false,true);
  try {await primary.evaluate('window.switchCoin("ETH")');await sleep(15000);await sample(primary);}
  finally {await primary.call('Emulation.setCPUThrottlingRate',{rate:1});await network(primary,false);}
  phase='offline'; await network(primary,true);
  const oldSocketIds = new Set(Object.keys(report.feeds));
  await primary.evaluate('[...window.__pezDiagnostic.sockets].filter(s=>new URL(s.url).pathname==="/api/market-stream"&&s.readyState===1).forEach(s=>s.close(1000,"diagnostic-offline"))');
  await sleep(5000);
  await network(primary,false); phase='recovered';
  await until('replacement market socket receives live data',async()=>Object.entries(report.feeds).some(([id,f])=>!oldSocketIds.has(id)&&/\/api\/market-stream/.test(f.url)&&['l2Book','bbo','trades','candle'].some(c=>f.channels[c]>0)));
  await sample(primary); check('frames resume after controlled network outage',true);
  phase='profiling'; await primary.call('HeapProfiler.collectGarbage'); await heap(primary,'before-interactions');
  await trace(primary);
  await primary.call('Profiler.enable');await primary.call('Profiler.start');
  try {for(let i=0;i<3;i++)for(const tab of ['orders','trades','fills','positions']){await click(primary,`.bottom-tab[data-tab="${tab}"]`);await sleep(300);}}
  finally {const {profile}=await primary.call('Profiler.stop');await writeFile(join(out,'interactions.cpuprofile'),JSON.stringify(profile));await primary.call('Profiler.disable');}
  await primary.call('HeapProfiler.collectGarbage'); await heap(primary,'after-interactions');
  report.final=await sample(primary);
  report.accessibility=await primary.call('Accessibility.getFullAXTree');
  await writeFile(join(out,'accessibility.json'),JSON.stringify(report.accessibility,null,2));delete report.accessibility;
  const screenshot=await primary.call('Page.captureScreenshot',{format:'png'});await writeFile(join(out,'dashboard.png'),Buffer.from(screenshot.data,'base64'));
  check('no unexpected runtime errors',report.errors.length===0,report.errors);
  check('no unexpected HTTP failures outside injected outage',report.httpErrors.filter(e=>e.phase!=='offline').length===0,report.httpErrors);
  check('all requested diagnostic artifacts captured',true);
} catch(error) {bounded(report.errors,{phase,fatal:String(error.stack||error)});}
finally {
  for(const session of sessions.reverse()) {await session.call('Page.close').catch(()=>{});session.close();}
  await lifecycle?.cleanup();report.finishedAt=new Date().toISOString();
  report.status=report.errors.length===0&&report.checks.length>0&&report.checks.every(c=>c.passed)?'passed':'failed';
  await save();console.log(JSON.stringify({status:report.status,checks:report.checks,errors:report.errors,report:join(out,'devtools.json')},null,2));
  if(report.status!=='passed')process.exitCode=1;
}
