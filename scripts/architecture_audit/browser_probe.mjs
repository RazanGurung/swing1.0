// Read-only supplemental checks against the already running isolated browser.
import { writeFile } from 'node:fs/promises';
import { CdpSession } from '../lib/cdp-session.mjs';
const cdp = process.env.PEZ_CDP_URL || 'http://127.0.0.1:9224';
const targets = await (await fetch(`${cdp}/json/list`)).json();
const target = targets.find(t => t.type === 'page' && t.url === 'http://127.0.0.1:5002/');
if (!target) throw new Error('Isolated audit page missing');
const session = await CdpSession.connect(target.webSocketDebuggerUrl, 10000);
const call = (method, params = {}) => session.call(method, params);
const logs = [];
session.on('Log.entryAdded', params => logs.push(params.entry));
try {
  await call('Log.enable');
  const result = await call('Runtime.evaluate', { awaitPromise: true, returnByValue: true, expression: `(async () => {
    const workerResult = await new Promise(resolve => {
      let worker, url, timer;
      const done = result => { clearTimeout(timer); worker?.terminate(); if(url) URL.revokeObjectURL(url); resolve(result); };
      try { url = URL.createObjectURL(new Blob(['self.postMessage("worker-ran")'], {type:'application/javascript'}));
        worker = new Worker(url); worker.onmessage = event => done({ran:true,message:event.data});
        worker.onerror = event => { event.preventDefault(); done({ran:false,error:event.message || 'Worker error event'}); };
        timer = setTimeout(() => done({ran:false,error:'timeout'}), 3000);
      } catch(error) { done({ran:false,error:String(error)}); }
    });
    return {at:Date.now(), visibility:document.visibilityState, viewport:{width:innerWidth,height:innerHeight,chartWidth:document.getElementById("chartWrap")?.offsetWidth,chartHeight:document.getElementById("chartWrap")?.offsetHeight}, workerResult,
      workerStats:window.getIndicatorWorkerStats?.(), chart:window.getChartDebugState?.(),
      scanner:window.getScannerDebugState?.(), functions:['switchCoin','setTimeframe'].map(k=>({name:k,type:typeof window[k]}))};
  })()` });
  if(result.exceptionDetails) throw new Error(JSON.stringify(result.exceptionDetails));
  await new Promise(resolve => setTimeout(resolve, 300));
  const report = { targetId:target.id, result:result.result.value, logs };
  await writeFile(process.env.PEZ_AUDIT_PROBE_REPORT || 'performance-results/architecture-audit-2026-09-28/browser-probe.json', JSON.stringify(report,null,2)+'\n');
  console.log(JSON.stringify({workerResult:report.result.workerResult,workerStats:report.result.workerStats,logs:logs.map(x=>x.text)}));
} finally {session.close();}
