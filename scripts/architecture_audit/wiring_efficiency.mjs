// Local computation benchmark; accepts a source root for paired before/after runs.
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { createHash } from 'node:crypto';
import { performance } from 'node:perf_hooks';
const sourceRoot = resolve(process.argv[2] || '.');
const load = path => import(pathToFileURL(resolve(sourceRoot, path)).href);
const { evaluateMarketUniverse } = await load('web/src/services/scanner-service.js');
const { rvwapSourceCache, rvwapSourceMetaCache } = await load('web/src/state/store.js');
const { mergeCandle } = await load('web/src/state/market-candles.js');
const interval = 4 * 60 * 60_000;
const now = 1_800_000_000_000;
const bucket = Math.floor(now / interval) * interval;
const digest = value => createHash('sha256').update(JSON.stringify(value)).digest('hex');
const median = values => [...values].sort((a, b) => a - b)[Math.floor(values.length / 2)];
const observations = [];
for (const live of [false, true]) {
  const assetSnapshots = {}, allMids = {};
  const coinIndicatorCache = new Map();
  rvwapSourceCache.clear(); rvwapSourceMetaCache.clear();
  for (let coinIndex = 0; coinIndex < 38; coinIndex++) {
    const coin = `COIN${coinIndex}`;
    const rows = Array.from({ length: 5000 }, (_, index) => {
      const t = bucket - (5000 - index - Number(live)) * interval;
      const o = 100 + Math.sin(index / 17) * 5;
      return { t, T: t + interval - 1, o: String(o), h: String(o + 2), l: String(o - 2), c: String(o + 1),
        v: String(100 + index % 50), cvdDelta: index % 2 ? 10 : -5 };
    });
    rvwapSourceCache.set(coin, rows);
    rvwapSourceMetaCache.set(coin, { verifiedAt: now, verifiedFromMs: rows[0].t,
      tailUpdatedAt: now, coverageStartMs: rows[0].t, gapFromMs: 0 });
    assetSnapshots[coin] = { updatedAt: now, markPx: 100, change: '4', oi: 100_000_000, dayNtlVlm: 80_000_000, funding: 0.001, ath: 150, atl: 50 };
    allMids[coin] = '100';
  }
  const input = { assetSnapshots, allMids, coinIndicatorCache, now, minScore: 0 };
  evaluateMarketUniverse(input);
  const times = [];
  let result;
  for (let index = 0; index < 15; index++) {
    if (live) for (const coin of Object.keys(allMids)) allMids[coin] = String(100 + index / 100);
    const start = performance.now();
    result = evaluateMarketUniverse(input);
    times.push(performance.now() - start);
  }
  observations.push({ case: live ? 'scanner-changing-live-tail' : 'scanner-unchanged-history', coins: 38, rowsPerCoin: 5000,
    medianMs: median(times), samplesMs: times, resultHash: digest(result) });
  // Retain a same-array interior correction probe for paired output parity.
  rvwapSourceCache.get('COIN0')[4567].v = Number(rvwapSourceCache.get('COIN0')[4567].v) + 300;
  rvwapSourceCache.get('COIN0')[4998].cvdDelta += 500;
  observations.push({ case: live ? 'live-interior-correction' : 'closed-interior-correction', resultHash: digest(evaluateMarketUniverse(input)) });
}
const initial = Array.from({ length: 40000 }, (_, index) => ({ t: bucket - (40000 - index) * interval, o: 100, h: 102, l: 99, c: 101, v: 10, n: 1 }));
const candleTimes = [];
let tail;
for (let sample = 0; sample < 7; sample++) {
  let rows = initial;
  const start = performance.now();
  for (let tick = 0; tick < 300; tick++) rows = mergeCandle({ existing: rows, incoming: { ...initial.at(-1), n: tick + 1, c: 101 + tick / 1000 } });
  candleTimes.push(performance.now() - start);
  tail = rows.at(-1);
}
observations.push({ case: 'candle-tail-300-ticks', rows: 40000, medianMs: median(candleTimes), samplesMs: candleTimes, resultHash: digest(tail) });
console.log(JSON.stringify({ sourceRoot, node: process.version, qualification: 'Synthetic local computation; not browser or exchange latency.', observations }, null, 2));
