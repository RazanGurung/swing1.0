#!/usr/bin/env node
// Runs on an isolated release instance. No credentials or trading actions.
import assert from 'node:assert/strict';
import { waitForHealthyBackend } from './lib/backend-health.mjs';
import { randomUUID } from 'node:crypto';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { dirname } from 'node:path';
import { ensureCdpEndpoint, resolveCdpUrl } from './lib/cdp-browser.mjs';
import { CdpSession } from './lib/cdp-session.mjs';
import { recoverySmokeStatus, isIsolatedSmokeApp, isBlockedMutation, candleRegressed } from './lib/recovery-smoke.mjs';

const app = new URL(process.env.PEZ_URL || 'http://127.0.0.1:5002');
if (!isIsolatedSmokeApp(app)) {
  throw new Error('Recovery smoke requires an isolated loopback instance on an explicit port other than 5001.');
}
const reportPath = process.env.PEZ_RECOVERY_SMOKE_REPORT || 'performance-results/recovery-smoke.json';
const report = { status: 'running', app: app.origin, startedAt: new Date().toISOString(), gates: [], errors: [],
  scope: 'Rebuilt release, real market data, deliberate browser fault injection; no funded trading.' };
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
async function gate(name, fn) {
  try { const detail = await fn(); report.gates.push({ name, status: 'passed', detail }); console.log(`PASS ${name}`); }
  catch (error) { report.gates.push({ name, status: 'failed', error: String(error.stack || error) }); console.error(`FAIL ${name}: ${error.message}`); }
}
async function until(label, fn, timeout = 60000) {
  const deadline = Date.now() + timeout;
  let last;
  while (Date.now() < deadline) {
    last = await fn();
    if (last) return last;
    await sleep(200);
  }
  throw new Error(`${label} timed out (${JSON.stringify(last)})`);
}
async function request(path, opts = {}) {
  return fetch(new URL(path, app), { ...opts, signal: AbortSignal.timeout(15000) });
}
async function upstreamCount() {
  const response = await request('/metrics'); assert.equal(response.status, 200);
  const match = (await response.text()).match(/^pez_market_upstream_subscriptions\s+(\d+)/m);
  assert.ok(match, 'subscription metric missing'); return Number(match[1]);
}
const nativeSockets = [];
async function marketSocket(clientId, sessionId) {
  const url = new URL(`/api/market-stream?clientId=${encodeURIComponent(clientId)}&sessionId=${encodeURIComponent(sessionId)}`, app);
  url.protocol = app.protocol === 'https:' ? 'wss:' : 'ws:';
  const socket = new WebSocket(url); nativeSockets.push(socket);
  socket.addEventListener('error', () => {});
  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => { socket.close(); reject(new Error('Market socket open timeout')); }, 15000);
    socket.addEventListener('open', () => { clearTimeout(timer); resolve(); }, { once: true });
    socket.addEventListener('error', () => { clearTimeout(timer); reject(new Error('Market socket open failed')); }, { once: true });
  });
  return socket;
}
async function postIntent(clientId, sessionId, generation, coin, interval = '2h') {
  return request('/api/market-subscribe', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ clientId, sessionId, generation, coin, interval, tradeCoins: [coin] }) });
}
async function protocolGate() {
  const baseline = await upstreamCount(); assert.ok(baseline <= 900);
  const clientId = `recovery-${randomUUID()}`;
  const first = randomUUID(), second = randomUUID();
  const a = await marketSocket(clientId, first);
  try {
    await until('registered first socket', async () => (await postIntent(clientId, first, 2, 'BTC')).status === 200, 15000);
    assert.equal((await postIntent(clientId, first, 1, 'ETH')).status, 409, 'older generation must be rejected');
    assert.equal((await postIntent(clientId, first, 2, 'ETH')).status, 409, 'same generation cannot change intent');
    assert.equal((await postIntent(clientId, first, 2, 'BTC')).status, 200, 'same intent retry is idempotent');
    const b = await marketSocket(clientId, second);
    try {
      await until('registered replacement socket', async () => (await postIntent(clientId, second, 1, 'BTC', '3m')).status === 200, 15000);
      assert.equal((await postIntent(clientId, first, 99, 'ETH')).status, 409, 'previous socket cannot overwrite replacement intent');
      assert.ok((await upstreamCount()) <= 900, 'upstream capacity exceeded');
    } finally { b.close(1000, 'recovery-smoke-complete'); }
    await until('closed socket fenced', async () => (await postIntent(clientId, second, 2, 'ETH')).status === 409, 15000);
    await until('subscription refs released', async () => (await upstreamCount()) <= baseline, 15000);
    return { baseline, final: await upstreamCount(), staleStatus: 409 };
  } finally { a.close(1000, 'recovery-smoke-complete'); }
}

let cdpLifecycle = { cleanup: async () => {} }, cdp = null, cdpSession = null, targetId = '';
let mutationPolicies = [];
const call = (method, params = {}) => cdpSession.call(method, params);
const evaluate = expression => cdpSession.evaluate(expression);
async function browserSetup() {
  const cdpUrl = resolveCdpUrl() || 'http://127.0.0.1:9223';
  cdpLifecycle = await ensureCdpEndpoint(cdpUrl);
  const response = await fetch(`${cdpUrl}/json/new?about:blank`, { method: 'PUT', signal: AbortSignal.timeout(10000) });
  assert.equal(response.status, 200); const target = await response.json(); targetId = target.id;
  cdpSession = await CdpSession.connect(target.webSocketDebuggerUrl);
  cdp = cdpSession.socket;
  cdpSession.on('Runtime.exceptionThrown', params => {
    report.errors.push({ type: 'runtime', detail: params.exceptionDetails });
  });
  cdpSession.on('Runtime.consoleAPICalled', params => {
    if (params.type === 'error') {
      report.errors.push({ type: 'console', detail: params.args.map(arg => arg.value || arg.description).join(' ') });
    }
  });
  cdpSession.on('Network.responseReceived', params => {
    if (params.response.status >= 400) {
      report.errors.push({ type: 'http', status: params.response.status, url: params.response.url });
    }
  });
  cdpSession.on('Fetch.requestPaused', params => {
    const req = params.request;
    const blocked = isBlockedMutation(req, mutationPolicies);
    if (blocked) report.errors.push({ type: 'mutation-blocked', url: req.url });
    call(blocked ? 'Fetch.failRequest' : 'Fetch.continueRequest', {
      requestId: params.requestId, ...(blocked ? { errorReason: 'BlockedByClient' } : {}),
    }).catch(error => report.errors.push({ type: 'guard', detail: error.message }));
  });
  await Promise.all([call('Page.enable'), call('Runtime.enable'), call('Network.enable')]);
  await call('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });
  await call('Target.activateTarget', { targetId });
  await call('Page.bringToFront');
  const policy = JSON.parse(await readFile(new URL('../internal/middleware/api-route-policy.json', import.meta.url), 'utf8'));
  mutationPolicies = policy.filter(route => route.auditIntercept);
  await call('Fetch.enable', { patterns: mutationPolicies.map(route => ({ urlPattern: `${app.origin}${route.route}*`, requestStage: 'Request' })) });
  await call('Page.addScriptToEvaluateOnNewDocument', { source: `
    (() => {
      const probe = window.__recoverySmoke = { faultsRemaining: 3, faultsUsed: 0, attempts: [], successful: [], sockets: [], bookFrames: [], historyRequests: 0, live: null, held: null, regressions: [] };
      const nativeFetch = window.fetch.bind(window);
      const NativeSocket = window.WebSocket;
      window.WebSocket = class extends NativeSocket {
        constructor(...args) {
          super(...args);
          if (String(args[0]).includes('/api/market-stream')) {
            const socketIndex = probe.sockets.length;
            probe.sockets.push(this);
            this.addEventListener('message', event => {
              try {
                const msg = JSON.parse(event.data);
                if (msg.channel === 'l2Book' || msg.channel === 'bbo') {
                  probe.bookFrames.push({ socketIndex, coin: msg.data?.coin, receivedAt: Date.now() });
                  if (probe.bookFrames.length > 32) probe.bookFrames.shift();
                }
                if (msg.channel === 'candle') {
                  const c = Array.isArray(msg.data) ? msg.data[0] : msg.data;
                  if (c?.s === 'BTC' && c?.i === '1m') probe.live = { ...c, receivedAt: Date.now() };
                }
              } catch {}
            });
          }
        }
      };
      window.fetch = async (input, options = {}) => {
        const path = new URL(typeof input === 'string' || input instanceof URL ? input : input.url, location.href).pathname;
        let body; try { body = JSON.parse(options.body || '{}'); } catch { body = {}; }
        if (path === '/api/market-subscribe') {
          probe.attempts.push(body);
          if (probe.faultsRemaining > 0) {
            probe.faultsRemaining--; probe.faultsUsed++;
            return new Response(JSON.stringify({ error: 'deliberate recovery smoke fault' }), { status: 503, headers: { 'Content-Type': 'application/json' } });
          }
        }
        if (path === '/api/chart-candles') probe.historyRequests++;
        const response = await nativeFetch(input, options);
        if (path === '/api/market-subscribe' && response.ok) probe.successful.push(body);
        if (path === '/api/chart-candles' && probe.delayHistory && body.coin === 'BTC' && body.interval === '1m' && body.urgency === 'visible' && response.status === 200) {
          const text = await response.text();
          const rows = JSON.parse(text);
          if (Array.isArray(rows) && rows.length) {
            probe.delayHistory = false; probe.held = { rows, heldAt: Date.now() };
            await new Promise(resolve => { probe.release = resolve; });
            if (options.signal?.aborted) throw new DOMException('Superseded smoke request', 'AbortError');
            return new Response(text, { status: response.status, headers: response.headers });
          }
          return new Response(text, { status: response.status, headers: response.headers });
        }
        return response;
      };
      window.addEventListener('unhandledrejection', event => { probe.unhandled = String(event.reason?.stack || event.reason); });
    })();` });
  const navigation = await call('Page.navigate', { url: app.origin });
  assert.ok(!navigation.errorText, navigation.errorText);
}
async function browserGates() {
  await browserSetup();
  await gate('failed subscription recovers without a click or reload', async () => {
    await until('subscription retry succeeded', () => evaluate(`window.__recoverySmoke?.successful.length > 0`));
    const detail = await evaluate(`({ faultsUsed: window.__recoverySmoke.faultsUsed, attempts: window.__recoverySmoke.attempts.length, sockets: window.__recoverySmoke.sockets.length })`);
    assert.equal(detail.faultsUsed, 3); assert.ok(detail.attempts >= 4);
    await until('initial chart ready', () => evaluate(`window.getChartDebugState?.().hasChart && window.getChartDebugState?.().exchangeCandleCount > 0 && window.getChartDebugState?.().selection.chartSession.status !== 'loading'`));
    return detail;
  });
  await gate('rapid selection changes settle on the intended live chart', async () => {
    await evaluate(`(async () => { window.switchCoin('ETH'); await new Promise(r => setTimeout(r, 80)); window.switchCoin('BTC'); window.setTimeframe('1m'); })()`);
    await until('BTC 1m chart and subscription', () => evaluate(`(() => { const d=window.getChartDebugState?.(); const p=window.__recoverySmoke; const s=p.successful.at(-1); return d?.selection.coin==='BTC' && d?.selection.timeframe==='1m' && d?.lastSeriesMeta?.coin==='BTC' && d?.exchangeCandleCount>0 && d?.selection.chartSession.status!=='loading' && s?.coin==='BTC' && s?.interval==='1m'; })()`));
    const detail = await evaluate(`window.getChartDebugState()`);
    assert.equal(detail.canonicalDuplicateCount, 0); assert.equal(detail.canonicalOutOfOrderCount, 0);
    return { coin: detail.selection.coin, timeframe: detail.selection.timeframe, candles: detail.exchangeCandleCount };
  });
  await gate('upstream status recovery repairs candles without replacing the browser socket', async () => {
    const before = await evaluate(`({ requests:window.__recoverySmoke.historyRequests, sockets:window.__recoverySmoke.sockets.length })`);
    await evaluate(`(() => { const p=window.__recoverySmoke; p.delayHistory=true; const s=p.sockets.at(-1); for(const connected of [false,true]) s.dispatchEvent(new MessageEvent('message',{data:JSON.stringify({type:'upstream',connected})})); })()`);
    await until('authoritative repair held', () => evaluate(`!!window.__recoverySmoke.held`));
    const after = await evaluate(`({ requests:window.__recoverySmoke.historyRequests, sockets:window.__recoverySmoke.sockets.length })`);
    assert.ok(after.requests > before.requests); assert.equal(after.sockets, before.sockets);
    return { before, after, trigger: 'controlled upstream status injection; actual exchange socket unchanged' };
  });
  await gate('delayed live history cannot roll back a newer exchange candle', async () => {
    await until('newer real live candle received', () => evaluate(`(() => { const p=window.__recoverySmoke; const live=p.live; const tail=p.held?.rows.at(-1); return live && tail && live.receivedAt>p.held.heldAt && (Number(live.t)>Number(tail.t) || Number(live.n)>Number(tail.n) || Number(live.v)>Number(tail.v)); })()`));
    const detail = await evaluate(`(async () => {
      const p=window.__recoverySmoke; const baseline={...window.getChartDebugState().lastExchangeCandle};
      const regressed=${candleRegressed.toString()};
      const sample=()=>{const c=window.getChartDebugState().lastExchangeCandle; if(regressed(baseline,c)) p.regressions.push({baseline,current:c});};
      const timer=setInterval(sample,10); p.release();
      await new Promise(r=>setTimeout(r,1000)); clearInterval(timer); sample();
      return {baseline,last:window.getChartDebugState().lastExchangeCandle,regressions:p.regressions};
    })()`);
    assert.ok(Number(detail.baseline.n) > 0, 'baseline must be a real counted exchange candle');
    assert.deepEqual(detail.regressions, []); return detail;
  });
  await gate('downstream reconnect restores selection and live order book', async () => {
    await call('Target.activateTarget', { targetId });
    await call('Page.bringToFront');
    const before = await evaluate(`window.__recoverySmoke.sockets.length`);
    await evaluate(`window.__recoverySmoke.sockets.at(-1).close(1000,'recovery-live-smoke')`);
    await until('replacement socket and subscription', () => evaluate(`window.__recoverySmoke.sockets.length>${before} && window.__recoverySmoke.successful.at(-1)?.sessionId===new URL(window.__recoverySmoke.sockets.at(-1).url).searchParams.get('sessionId')`));
    await until('live order book on replacement socket', async () => {
      report.bookReconnect = await evaluate(`({ visible:!document.hidden,
        rows:document.querySelectorAll('#domLadderList .book-row').length,
        replacementFrames:window.__recoverySmoke.bookFrames.filter(frame=>frame.socketIndex===window.__recoverySmoke.sockets.length-1 && frame.coin==='BTC').length })`);
      return report.bookReconnect.visible && report.bookReconnect.rows>=25 && report.bookReconnect.replacementFrames>0;
    });
    const detail = await evaluate(`window.getChartDebugState()`);
    assert.equal(detail.selection.coin, 'BTC'); assert.equal(detail.selection.timeframe, '1m');
    return { sockets: await evaluate(`window.__recoverySmoke.sockets.length`), candles: detail.exchangeCandleCount,
      book: report.bookReconnect };
  });
  await gate('no unexpected runtime, HTTP, or trading-mutation errors', async () => {
    const unhandled = await evaluate(`window.__recoverySmoke.unhandled || ''`); assert.equal(unhandled, '');
    assert.deepEqual(report.errors, []); return { expectedInjected503s: 3, unexpectedErrors: 0 };
  });
}

try {
  await gate('ready rebuilt backend', async () => {
    assert.equal((await request('/readyz')).status, 200);
    const result = await waitForHealthyBackend(async () => {
      const response = await request('/health');
      return { status: response.status, value: await response.json() };
    });
    return result.value;
  });
  if (report.gates[0].status === 'passed') {
    await gate('ordered intent, socket replacement, teardown, and capacity', protocolGate);
    await browserGates();
  }
} catch (error) { report.gates.push({ name: 'browser setup', status: 'failed', error: String(error.stack || error) }); }
finally {
  for (const socket of nativeSockets) try { socket.close(); } catch {}
  if (cdp?.readyState === WebSocket.OPEN) {
    try { await evaluate(`window.__recoverySmoke?.release?.()`); } catch {}
    if (targetId) try { await call('Target.closeTarget', { targetId }); } catch {}
  }
  cdpSession?.close(); await cdpLifecycle.cleanup();
  report.status = recoverySmokeStatus(report.gates, report.errors);
  report.finishedAt = new Date().toISOString();
  await mkdir(dirname(reportPath), { recursive: true }); await writeFile(reportPath, JSON.stringify(report, null, 2) + '\n');
  console.log(`Recovery smoke ${report.status}: ${reportPath}`);
  if (report.status !== 'passed') process.exitCode = 1;
}
