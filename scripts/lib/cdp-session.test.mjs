import test from 'node:test';
import assert from 'node:assert/strict';
import { CdpSession } from './cdp-session.mjs';
import { validateBrowserVersion, browserCandidates } from './cdp-browser.mjs';
import { stableDownload } from '../setup-chrome.mjs';

class Socket extends EventTarget {
  readyState = 1;
  sent = [];
  send(text) { this.sent.push(JSON.parse(text)); }
  message(value) { this.dispatchEvent(new MessageEvent('message', { data:JSON.stringify(value) })); }
  close() { this.readyState = 3; this.dispatchEvent(new Event('close')); }
}
test('disconnect rejects every pending command promptly and fences new commands',async()=>{
  const socket=new Socket();const session=new CdpSession(socket);
  const a=session.call('Tracing.end'), b=session.call('Runtime.evaluate');
  const completion=session.event('Tracing.tracingComplete');
  socket.close();
  await assert.rejects(a,/disconnected/);await assert.rejects(b,/disconnected/);
  await assert.rejects(completion,/disconnected/);
  await assert.rejects(session.call('Page.navigate'),/disconnected/);
  assert.equal(session.pending.size,0);
});
test('timeout ignores late responses and does not poison subsequent requests',async()=>{
  const socket=new Socket();const session=new CdpSession(socket,15);
  await assert.rejects(session.call('Page.navigate'),/timed out/);
  socket.message({id:1,result:{late:true}});
  const next=session.call('Runtime.evaluate');socket.message({id:2,result:{result:{value:42}}});
  assert.equal((await next).result.value,42);session.close();
});
test('trace completion arriving before command acknowledgement is captured',async()=>{
  const socket=new Socket();const session=new CdpSession(socket);
  const event=session.event('Tracing.tracingComplete');const end=session.call('Tracing.end');
  socket.message({method:'Tracing.tracingComplete',params:{stream:'trace-stream'}});
  socket.message({id:1,result:{}});
  await end;assert.equal((await event).stream,'trace-stream');session.close();
});
test('connect preserves the caller command timeout and independent event listeners',async()=>{
  const original=globalThis.WebSocket;
  let socket;
  globalThis.WebSocket=class extends Socket {
    constructor() {
      super();socket=this;this.readyState=0;
      queueMicrotask(()=>{this.readyState=1;this.dispatchEvent(new Event('open'));});
    }
  };
  let session;
  try {
    session=await CdpSession.connect('ws://fixture',15);
    const events=[];
    session.on('Network.responseReceived',params=>events.push(params.response.status));
    const request=session.call('Runtime.evaluate');
    socket.message({method:'Network.responseReceived',params:{response:{status:200}}});
    socket.message({id:1,result:{result:{value:42}}});
    assert.equal((await request).result.value,42);
    assert.deepEqual(events,[200]);
    assert.equal(session.timeoutMs,15);
    await assert.rejects(session.call('Page.navigate'),/timed out/);
  } finally {session?.close();globalThis.WebSocket=original;}
});
test('stable browser checks reject stale, Opera and Edge debugger endpoints',()=>{
  const expected='155.0.8059.39';
  assert.equal(validateBrowserVersion({Browser:`HeadlessChrome/${expected}`},expected).Browser,`HeadlessChrome/${expected}`);
  for(const version of [{Browser:'Chrome/154.0.0.1'},{Browser:`Chrome/${expected}`,'User-Agent':'OPR/136.0'},
    {Browser:`Chrome/${expected}`,'User-Agent':'Edg/155.0'},{}]) assert.throws(()=>validateBrowserVersion(version,expected),/Expected Chrome/);
});
test('a missing explicitly selected browser cannot silently fall back to Opera',()=>{
  const old=process.env.PEZ_BROWSER;
  try {process.env.PEZ_BROWSER='/missing/pez-diagnostic-chrome';assert.throws(browserCandidates,/PEZ_BROWSER is missing/);}
  finally {if(old===undefined)delete process.env.PEZ_BROWSER;else process.env.PEZ_BROWSER=old;}
});
test('Chrome updates accept only the matching official version/platform download',()=>{
  const version='155.0.8059.39', platform='mac-arm64';
  const row={platform,url:`https://storage.googleapis.com/chrome-for-testing-public/${version}/${platform}/chrome-${platform}.zip`};
  const manifest={channels:{Stable:{version,downloads:{chrome:[row]}}}};
  assert.equal(stableDownload(manifest,platform).version,version);
  row.url='https://example.com/untrusted.zip';assert.throws(()=>stableDownload(manifest,platform),/unexpected/);
  manifest.channels.Stable.version='../bad';assert.throws(()=>stableDownload(manifest,platform),/Invalid Stable/);
});
