// Shared I/O and descriptive metrics for the frozen projection validators.
// Horizon selection, chronological splits and promotion gates stay in each CLI.
import fs from 'node:fs';
import { gunzipSync } from 'node:zlib';

export function readSnapshotDocuments(snapshotPath) {
  const raw = snapshotPath.endsWith('.gz')
    ? gunzipSync(fs.readFileSync(snapshotPath)).toString('utf8')
    : fs.readFileSync(snapshotPath, 'utf8');
  return raw.trim().split('\n').map((line) => JSON.parse(line));
}

function average(values) {
  const clean = values.filter(Number.isFinite);
  return clean.length ? clean.reduce((sum, value) => sum + value, 0) / clean.length : null;
}

/**
 * Expand snapshot series to row candles.
 * Supports v1 `{ candles: [...] }` and v2 columnar `{ t,T,o,h,l,c,v }`.
 */
export function expandSeriesCandles(source) {
  if (Array.isArray(source?.candles)) return source.candles;
  const t = source?.t;
  if (!Array.isArray(t) || t.length === 0) return [];
  const T = source.T || [];
  const o = source.o || [];
  const h = source.h || [];
  const l = source.l || [];
  const c = source.c || [];
  const v = source.v || [];
  const rows = new Array(t.length);
  for (let i = 0; i < t.length; i += 1) {
    rows[i] = {
      t: t[i],
      T: T[i],
      o: o[i],
      h: h[i],
      l: l[i],
      c: c[i],
      v: v[i],
    };
  }
  return rows;
}

export function summarizeForecasts(rows) {
  return {
    samples: rows.length,
    meanPinballLoss: average(rows.map((row) => row.pinball)),
    meanAbsoluteLogError: average(rows.map((row) => row.absoluteError)),
    zeroReturnMeanAbsoluteLogError: average(rows.map((row) => row.zeroError)),
    brierScore: average(rows.map((row) => row.brier)),
    climatologyBrierScore: average(rows.map((row) => row.climatologyBrier)),
    coverage50: average(rows.map((row) => row.covered50)),
    coverage80: average(rows.map((row) => row.covered80)),
    meanInterval50Width: average(rows.map((row) => row.width50)),
    meanInterval80Width: average(rows.map((row) => row.width80)),
    meanInterval50Score: average(rows.map((row) => row.intervalScore50)),
    meanInterval80Score: average(rows.map((row) => row.intervalScore80)),
  };
}
