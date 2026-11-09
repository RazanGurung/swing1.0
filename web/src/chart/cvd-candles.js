import { normalizeTimestamp } from '../utils/candle-time.js';

// Prefer an enriched row when duplicate timestamps mix nullable CVD deltas.
export function dedupeAndSort(candles) {
  if (!Array.isArray(candles)) return [];
  const byTime = new Map();
  for (const c of candles) {
    const t = normalizeTimestamp(c?.t ?? c?.time);
    if (t > 0) {
      const existing = byTime.get(t);
      if (!existing || existing.cvdDelta == null || c.cvdDelta != null) {
        byTime.set(t, c);
      }
    }
  }
  return [...byTime.values()].sort((a, b) =>
    normalizeTimestamp(a.t ?? a.time) - normalizeTimestamp(b.t ?? b.time));
}

export function lastCandleTime(candles) {
  if (!Array.isArray(candles) || candles.length === 0) return 0;
  const last = candles[candles.length - 1];
  return normalizeTimestamp(last?.t ?? last?.time);
}
