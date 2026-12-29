// Pure arithmetic for the historical-campaign page. Everything is computed from published rows; nothing is estimated or defaulted.
const num = (v) => typeof v === 'number' && Number.isFinite(v);

// A count that is known only if the publication actually carries it. Absent stays null; a published 0 stays 0.
export const knownCount = (v) => (num(v) && v >= 0 ? v : null);

// Brier rows -> per-scope paired comparison. Lower Brier is better, so corrected - original < 0 is an improvement.
// Combined figures are weighted by each row's matched-forecast count, never by a plain average of rows.
export function summarizeAccuracy(rows) {
  const valid = [];
  let excluded = 0;
  for (const r of Array.isArray(rows) ? rows : []) {
    if (num(r?.n) && r.n > 0 && num(r.brier_original) && num(r.brier_corrected) && r.asset) valid.push(r);
    else excluded += 1;
  }
  const scope = (label, rs) => {
    const n = rs.reduce((a, r) => a + r.n, 0);
    if (!rs.length || !n) return { label, weeks: 0, matched: 0, original: null, corrected: null, diff: null, improved: 0, deteriorated: 0, unchanged: 0 };
    const original = rs.reduce((a, r) => a + r.brier_original * r.n, 0) / n;
    const corrected = rs.reduce((a, r) => a + r.brier_corrected * r.n, 0) / n;
    const d = (r) => r.brier_corrected - r.brier_original;
    return { label, weeks: rs.length, matched: n, original, corrected, diff: corrected - original, improved: rs.filter((r) => d(r) < 0).length, deteriorated: rs.filter((r) => d(r) > 0).length, unchanged: rs.filter((r) => d(r) === 0).length };
  };
  const assets = [...new Set(valid.map((r) => r.asset))].sort();
  // Combined weeks: one row per calendar week, pooling both assets by matched count, so "weeks improved" counts weeks and not asset-weeks.
  const byWeek = new Map();
  for (const r of valid) {
    const w = byWeek.get(r.week_start_ms) || { week_start_ms: r.week_start_ms, asset: 'ALL', n: 0, o: 0, c: 0 };
    w.n += r.n; w.o += r.brier_original * r.n; w.c += r.brier_corrected * r.n;
    byWeek.set(r.week_start_ms, w);
  }
  const weekly = [...byWeek.values()].map((w) => ({ week_start_ms: w.week_start_ms, asset: 'ALL', n: w.n, brier_original: w.o / w.n, brier_corrected: w.c / w.n })).sort((a, b) => a.week_start_ms - b.week_start_ms);
  return { all: scope('Combined (weighted by matched forecasts)', weekly), perAsset: assets.map((a) => scope(a, valid.filter((r) => r.asset === a))), rows: valid.sort((a, b) => a.week_start_ms - b.week_start_ms || String(a.asset).localeCompare(String(b.asset))), excluded };
}

export const verdictOf = (diff) => (diff === null ? 'unavailable' : diff < 0 ? 'improved' : diff > 0 ? 'deteriorated' : 'unchanged');

// Campaign progress derived only from counts the summary actually publishes.
export function progressOf(hc) {
  const total = knownCount(hc?.batches_total);
  const done = knownCount(hc?.batches_complete);
  const failed = knownCount(hc?.batches_failed);
  const deferred = knownCount(hc?.batches_deferred);
  return {
    total, done, failed, deferred,
    pending: total !== null && done !== null ? Math.max(total - done, 0) : null,
    pct: total !== null && total > 0 && done !== null ? (done / total) * 100 : null,
    // A combined figure exists only when both parts are known.
    failedOrDeferred: failed !== null && deferred !== null ? failed + deferred : null,
  };
}
