// Differential replay against a preserved source root. No network or trading.
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { isDeepStrictEqual } from 'node:util';
import { createHash } from 'node:crypto';
if (!process.argv[2]) throw Error('Usage: node scanner_incremental_parity.mjs <baseline-source-root>');
const load = async root => {
  const module = path => import(pathToFileURL(resolve(root, path)).href);
  return { service: await module('web/src/services/scanner-service.js'), state: await module('web/src/state/store.js') };
};
const before = await load(process.argv[2]), after = await load('.');
const interval = 14_400_000, start = Date.UTC(2026, 9, 8, 14, 1);
const hashes = [], modes = ['dense', 'sparse', 'unordered', 'duplicates', 'malformed', 'month', 'week', 'year'];
for (const mode of modes) {
  const at = mode === 'month' ? Date.UTC(2026, 9, 31, 23, 59) : mode === 'week' ? Date.UTC(2026, 9, 11, 23, 59)
    : mode === 'year' ? Date.UTC(2026, 11, 31, 23, 59) : start;
  const bucket = Math.floor(at / interval) * interval;
  const original = Array.from({ length: 1000 }, (_, index) => {
    const t = bucket - (999 - index) * interval, o = 100 + Math.sin(index / 19) * 6;
    return { t, T: t + interval - 1, o: String(o), h: String(o + 2), l: String(o - 2), c: String(o + 0.1),
      v: String((index % 19 + 1) / 13), cvdDelta: (index % 17 - 8) / 7 };
  }).filter((row, index) => mode !== 'sparse' || index % 7 !== 0 || index === 999);
  if (mode === 'unordered') [original[23], original[700]] = [original[700], original[23]];
  if (mode === 'duplicates') original.splice(450, 0, { ...original[450] });
  if (mode === 'malformed') { original[100].v = 'bad'; original[300].c = 'bad'; original[700].cvdDelta = null; }
  const engines = [before, after].map(engine => ({ ...engine, rows: structuredClone(original), indicators: new Map() }));
  for (let step = 0; step < 40; step++) {
    const now = at + step * 30_000, price = 95 + (step % 31) / 2;
    const outputs = engines.map(({ service, state, rows, indicators }) => {
      // Exercise tail changes, interior correction, row growth, period rolls,
      // zero volume, delta fallback, dense/sparse proof and freshness fences.
      if (step === 10) Object.assign(rows[rows.length - 50], { o: '180', h: '185', l: '170', c: '181', v: '10000', cvdDelta: '-9876' });
      if (step === 20) rows.push({ ...rows.at(-1), t: rows.at(-1).t + interval, T: rows.at(-1).T + interval });
      if (step < 20) {
        const tail = rows.at(-1), midpoint = Number(tail.o);
        rows[rows.length - 1] = { ...tail, h: String(Math.max(midpoint + 2, price)), l: String(Math.min(midpoint - 2, price)),
          c: String(price), v: step % 11 ? String((step + 1) / 7) : '0', cvdDelta: step % 5 ? String((step - 20) / 17) : null };
      }
      const verifiedAt = step >= 35 ? at : now;
      state.rvwapSourceCache.set('PARITY', rows);
      state.rvwapSourceMetaCache.set('PARITY', { verifiedAt, verifiedFromMs: rows[0].t,
        tailUpdatedAt: now, coverageStartMs: mode === 'dense' ? 0 : rows[0].t, gapFromMs: step === 32 ? rows.at(-2).t : 0 });
      return service.evaluateMarketUniverse({ now, minScore: 0, coinIndicatorCache: indicators,
        assetSnapshots: { PARITY: { markPx: 100, change: 5, dayNtlVlm: 80e6, oi: 60e6, funding: 0.001, ath: 200, atl: 70 } },
        allMids: { PARITY: String(price) }, lastPriceUpdateAt: { PARITY: now } });
    });
    if (!isDeepStrictEqual(outputs[0], outputs[1])) throw Error(`Scanner parity failed: ${mode} step ${step}`);
    hashes.push(createHash('sha256').update(JSON.stringify(outputs[1])).digest('hex'));
  }
}
console.log(JSON.stringify({ passed: hashes.length, modes, outputSHA256: createHash('sha256').update(hashes.join('\n')).digest('hex'),
  qualification: 'Exact full opportunity-object equality for 320 sequential evaluations; no tolerance or score threshold relaxation.' }, null, 2));
