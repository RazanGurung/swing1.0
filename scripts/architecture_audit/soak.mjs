#!/usr/bin/env node
// Observational browser/server audit. Execution routes are intercepted locally.
import { mkdir, writeFile, appendFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { CdpSession } from '../lib/cdp-session.mjs';
import { isMutatingApiOperation } from '../../web/src/bootstrap/ui-action-manifest.js';

const origin = process.env.PEZ_URL || 'http://127.0.0.1:5002';
if (new URL(origin).hostname !== '127.0.0.1' || new URL(origin).port === '5001') {
  throw new Error('Select an isolated loopback origin, never production port 5001');
}
const cdp = process.env.PEZ_CDP_URL || 'http://127.0.0.1:9224';
const out = resolve(process.env.PEZ_AUDIT_REPORT_DIR || 'performance-results/architecture-audit-2026-09-28');
const duration = Number(process.env.PEZ_AUDIT_SOAK_MS || 15_600_000);
const interval = Number(process.env.PEZ_AUDIT_SAMPLE_MS || 30_000);
const fixedTimeframe = process.env.PEZ_AUDIT_FIXED_TIMEFRAME;
if (fixedTimeframe && fixedTimeframe !== '4h') throw new Error('Fixed boundary observation supports only 4h');
if (!Number.isFinite(duration) || duration < 60_000 || !Number.isFinite(interval) || interval < 1000) {
  throw new Error('Invalid audit duration/sample interval');
}
await mkdir(out, { recursive: true });
const sleep = ms => new Promise(r => setTimeout(r, ms));
const report = { origin, cdp, durationMs: duration, intervalMs: interval, startedAt: new Date().toISOString(),
  samples: [], exceptions: [], consoleErrors: [], failures: [], interceptedExecution: [], switches: [] };
const target = await (await fetch(`${cdp}/json/new?about:blank`, { method: 'PUT' })).json();
const session = await CdpSession.connect(target.webSocketDebuggerUrl);
const call = (method, params = {}) => session.call(method, params);
const evaluate = expression => session.evaluate(expression);
session.on('Runtime.exceptionThrown', params => {
  report.exceptions.push({ at: Date.now(), detail: params.exceptionDetails });
});
session.on('Runtime.consoleAPICalled', params => {
  if (['error', 'assert'].includes(params.type)) {
    report.consoleErrors.push({ at: Date.now(), text: params.args.map(a => a.value ?? a.description ?? '').join(' ') });
  }
});
session.on('Fetch.requestPaused', params => {
  const { request, requestId } = params;
  const path = new URL(request.url).pathname;
  const blocked = isMutatingApiOperation(request.method, path);
  if (blocked) report.interceptedExecution.push({ at: Date.now(), path, method: request.method });
  const response = blocked
    ? call('Fetch.fulfillRequest', { requestId, responseCode: 200,
      responseHeaders: [{ name: 'content-type', value: 'application/json' }],
      body: Buffer.from(JSON.stringify({ accepted: false, error: 'Audit: execution intercepted' })).toString('base64') })
    : call('Fetch.continueRequest', { requestId });
  response.catch(error => report.failures.push(String(error)));
});
const metricNames = /^(go_goroutines|go_memstats_heap_(alloc|inuse|objects)_bytes|process_(resident_memory_bytes|cpu_seconds_total)|pez_(market_upstream_subscriptions|market_subscription_shed_total|market_permanent_candle_feed_dropped_total|upstream_rate_limited_total|downstream_stream_queue_drops_total|info_lane_in_flight|candle_budget_wait_seconds_(count|sum)|candle_serve_total))/;
async function metrics(base) {
  const response = await fetch(`${base}/metrics`, { signal: AbortSignal.timeout(10_000) });
  if (!response.ok) throw new Error(`Metrics ${response.status}`);
  return (await response.text()).split('\n').filter(line => metricNames.test(line));
}
async function checkpoint() {
  report.updatedAt = new Date().toISOString();
  await writeFile(resolve(out, 'soak-checkpoint.json'), JSON.stringify(report, null, 2) + '\n');
}
try {
  await call('Runtime.enable'); await call('Page.enable'); await call('Performance.enable');
  await call('Fetch.enable', { patterns: [{ urlPattern: `${origin}/api/*` }] });
  await call('Emulation.setDeviceMetricsOverride', { width: 1600, height: 1000, deviceScaleFactor: 1, mobile: false });
  await call('Page.navigate', { url: origin });
  const end = Date.now() + duration;
  let lastAt = 0, switchIndex = 0, nextSwitch = Date.now() + 15 * 60_000, lastCheckpoint = 0;
  const selection = [['BTC', '4h'], ['ETH', fixedTimeframe || '2h'], ['xyz:SOXL', '4h'], ['ZEC', '4h']];
  while (Date.now() < end) {
    const start = Date.now();
    try {
      if (start >= nextSwitch) {
        const [coin, timeframe] = selection[switchIndex++ % selection.length];
        report.switches.push({ at: start, coin, timeframe });
        await evaluate(`(async () => { await window.switchCoin?.(${JSON.stringify(coin)}); await window.setTimeframe?.(${JSON.stringify(timeframe)}); return true; })()`);
        nextSwitch = start + 15 * 60_000;
      }
      const state = await evaluate(`(() => {
        const chart = window.getChartDebugState?.(); const scanner = window.getScannerDebugState?.();
        return { now: Date.now(), visibility: document.visibilityState,
          bundle: document.querySelector('script[type="module"][src]')?.src,
          chart: chart ? { hasChart:chart.hasChart, libraryVersion:chart.libraryVersion, selection:chart.selection,
            chartCreateCount:chart.chartCreateCount, chartRemoveCount:chart.chartRemoveCount,seriesRecreateCount:chart.seriesRecreateCount,
            exchangeCandleCount:chart.exchangeCandleCount,canonicalInvalidCount:chart.canonicalInvalidCount,
            canonicalDuplicateCount:chart.canonicalDuplicateCount,canonicalOutOfOrderCount:chart.canonicalOutOfOrderCount,
            lastClosedExchangeCandle:chart.lastClosedExchangeCandle,candleIntegrity:chart.candleIntegrity,
            indicatorSource:chart.indicatorSource,rvwapIndicatorSource:chart.rvwapIndicatorSource } : null,
          scanner:scanner ? { renderedAt:scanner.renderedAt,hydration:scanner.hydration,evaluations:scanner.evaluations } : null,
          scoreText:[...document.querySelectorAll('#scannerList .scanner-card')].map(el=>({coin:el.dataset.arg,title:el.title})),
          nodeCount:document.querySelectorAll('*').length };
      })()`);
      const [dom, performance, auditMetrics, productionMetrics] = await Promise.all([
        call('Memory.getDOMCounters'), call('Performance.getMetrics'), metrics(origin),
        metrics('http://127.0.0.1:5001').catch(error => [`unavailable: ${error}`]),
      ]);
      const perf = Object.fromEntries(performance.metrics.map(x => [x.name, x.value]));
      const sample = { at: start, intervalGapMs: lastAt ? start - lastAt : null, state, dom,
        perf: Object.fromEntries(['JSHeapUsedSize','JSHeapTotalSize','TaskDuration','LayoutDuration','RecalcStyleDuration'].map(k=>[k,perf[k]])),
        auditMetrics, productionMetrics };
      lastAt = start; report.samples.push(sample);
      await appendFile(resolve(out, 'soak-samples.jsonl'), JSON.stringify(sample) + '\n');
      if (start - lastCheckpoint >= 60_000) {
        await checkpoint(); lastCheckpoint = start;
        const evaluations = state.scanner?.evaluations || [];
        console.log(JSON.stringify({ at:new Date(start).toISOString(),samples:report.samples.length,
          hydration:state.scanner?.hydration,coreReady:evaluations.filter(x=>x.readiness==='ready').length,
          markets:evaluations.length,exceptions:report.exceptions.length,heapBytes:perf.JSHeapUsedSize,selection:state.chart?.selection }));
      }
    } catch (error) { report.failures.push({ at: start, message: String(error) }); await checkpoint(); }
    await sleep(Math.max(1000, interval - (Date.now() - start)));
  }
  await call('HeapProfiler.collectGarbage');
  report.finalDom = await call('Memory.getDOMCounters');
  report.finalPerformance = await call('Performance.getMetrics');
  const shot = await call('Page.captureScreenshot', { format: 'png' });
  await writeFile(resolve(out, 'soak-final.png'), Buffer.from(shot.data, 'base64'));
} catch (error) { report.failures.push({ at: Date.now(), message: String(error.stack || error) }); }
finally {
  report.finishedAt = new Date().toISOString();
  const buckets = new Set(report.samples.map(s => Math.floor(s.at / 14_400_000)));
  report.summary = { samples:report.samples.length,wallDurationMs:Date.now()-Date.parse(report.startedAt),
    fourHourBuckets:[...buckets],crossedFourHourBoundary:buckets.size>1,
    samplingGaps:report.samples.filter(s=>s.intervalGapMs>interval*2).map(s=>({at:s.at,gapMs:s.intervalGapMs})),
    exceptions:report.exceptions.length,consoleErrors:report.consoleErrors.length,failures:report.failures.length };
  await writeFile(resolve(out, 'soak-final.json'), JSON.stringify(report, null, 2) + '\n');
  await fetch(`${cdp}/json/close/${target.id}`).catch(() => {}); session.close();
  console.log(JSON.stringify(report.summary, null, 2));
  if (report.failures.length || report.exceptions.length) process.exitCode=1;
}
