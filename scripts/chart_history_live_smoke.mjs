#!/usr/bin/env node
// Live candle-content and CVD-recovery checks against an isolated smoke server.
import { writeFile } from 'node:fs/promises';
import { compareClosedHistory } from './lib/chart-history-smoke.mjs';

const app = process.env.PEZ_URL || 'http://127.0.0.1:5002';
const reportPath = process.env.PEZ_CHART_HISTORY_SMOKE_REPORT;
const result = { startedAt: new Date().toISOString(), checks: [], parity: [], cvd: [] };
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const save = async () => { if (reportPath) await writeFile(reportPath, JSON.stringify(result, null, 2) + '\n'); };
function check(ok, label, detail) {
  result.checks.push({ ok, label, detail });
  console.log(`${ok ? 'PASS' : 'FAIL'} ${label}${ok ? '' : ': ' + JSON.stringify(detail)}`);
}
async function read(url, body) {
  const started = performance.now();
  const response = await fetch(url, {
    method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body), signal: AbortSignal.timeout(130000),
  });
  const rows = await response.json();
  if (!response.ok || !Array.isArray(rows)) throw Error(`Candle read ${response.status}: ${JSON.stringify(rows)}`);
  return { rows, ms: Math.round(performance.now() - started), proof: response.headers.get('x-pez-candle-provenance'), store: response.headers.get('x-pez-candle-store') === '1' };
}
const chart = request => read(`${app}/api/chart-candles`, { ...request, urgency: 'visible', ...(request.coin.includes(':') ? { dex: request.coin.split(':')[0] } : {}) });

try {
  const now = Date.now();
  const today = new Date(now);
  const week = Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate()) - ((today.getUTCDay() + 6) % 7) * 86400000;
  const pending = new Set(['BTC', 'ETH', 'HYPE', 'xyz:SILVER', 'xyz:SP500']);
  const deadline = Date.now() + 180000;
  do {
    for (const coin of [...pending]) {
      const endTime = Date.now();
      const response = await chart({ coin, interval: '4h', startTime: week, endTime });
      const closed = response.rows.filter(row => Number(row.t) + 14400000 <= endTime);
      const fallback = closed.filter(row => row.cvdDelta == null || !Number.isFinite(Number(row.cvdDelta))).length;
      const sample = { coin, observedAt: new Date().toISOString(), closed: closed.length, fallback, ms: response.ms, proof: response.proof };
      result.cvd.push(sample);
      if (closed.length > 0 && fallback === 0) {
        check(true, `${coin} current-week completed 4h CVD fully enriched`, sample);
        pending.delete(coin);
      } else console.log(`WAIT ${coin} CVD ${fallback}/${closed.length} fallback buckets`);
    }
    await save();
    if (pending.size && Date.now() < deadline) await sleep(5000);
  } while (pending.size && Date.now() < deadline);
  for (const coin of pending) check(false, `${coin} CVD recovery converges within the bounded retry window`);

  for (const coin of ['BTC', 'ETH', 'HYPE']) {
    for (const [interval, width] of [['15m', 900000], ['1h', 3600000], ['4h', 14400000]]) {
      const endTime = Date.now();
      const startTime = Math.floor((endTime - 86400000) / width) * width;
      const request = { coin, interval, startTime, endTime };
      const local = await chart(request);
      const exchange = await read('https://api.hyperliquid.xyz/info', { type: 'candleSnapshot', req: request });
      // Exclude the two most recently closed buckets to avoid a finalization
      // race while independently reading two real upstream snapshots.
      const comparison = compareClosedHistory(local.rows, exchange.rows, {
        startTime, throughTime: Math.floor(endTime / width) * width - 2 * width, width,
      });
      const sample = { coin, interval, ...comparison, ms: local.ms, store: local.store, proof: local.proof };
      result.parity.push(sample);
      check(comparison.compared > 0 && comparison.differences.length === 0,
        `${coin} ${interval} completed OHLCV/trade counts match exchange`, sample);
      await save();
    }
  }
} catch (error) {
  check(false, 'history smoke completed', String(error));
}
result.finishedAt = new Date().toISOString();
result.ok = result.checks.length >= 14 && result.checks.every(item => item.ok);
await save();
console.log(JSON.stringify({ ok: result.ok, checks: result.checks.length, comparedClosedCandles: result.parity.reduce((n, item) => n + item.compared, 0) }));
if (!result.ok) process.exitCode = 1;
