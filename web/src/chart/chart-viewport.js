// Logical indices belong to the combined chart timeline, not to one series.
// Anchor both edges by time so inserted/removed rows also preserve fractional
// bars and margins outside the data. All full-series mutations use this policy.
const transactions = new WeakSet();
const validRange = range => range && Number.isFinite(range.from) && Number.isFinite(range.to);

export function preserveChartViewport(timeScale, mutate, { rows = [], getRows = () => rows, suppress = fn => fn() } = {}) {
  if (!timeScale || transactions.has(timeScale)) return mutate();
  const range = timeScale.getVisibleLogicalRange?.();
  if (!validRange(range)) return mutate();
  const lookup = (time, index) => {
    const value = timeScale.timeToIndex ? timeScale.timeToIndex(time, false) : index;
    return value != null && Number.isFinite(value) ? value : null;
  };
  const anchor = (time, index) => {
    if (time == null) return null;
    const logical = lookup(time, index);
    return logical == null ? null : { time, logical };
  };
  const rowAnchor = index => {
    if (!rows.length) return null;
    // Find a series row near a chart-wide logical edge without assuming the
    // two index spaces match (other series may contribute additional times).
    let lo = 0, hi = rows.length - 1;
    while (lo < hi) {
      const mid = (lo + hi) >>> 1;
      const logical = lookup(rows[mid].time, mid);
      if (logical != null && logical < index) lo = mid + 1;
      else hi = mid;
    }
    return anchor(rows[lo].time, lo);
  };
  const times = timeScale.getVisibleRange?.();
  const from = anchor(times?.from) || rowAnchor(range.from);
  const to = anchor(times?.to) || rowAnchor(range.to);
  const fallback = [from, to, rowAnchor(-Infinity), rowAnchor(Infinity)];
  const resolve = (edge, primary) => {
    for (const item of [primary, ...fallback]) {
      if (!item) continue;
      // Use chart-wide indices when available; supplied rows also support a
      // single-series scale adapter.
      const index = timeScale.timeToIndex
        ? timeScale.timeToIndex(item.time, false)
        : getRows().findIndex(row => row.time === item.time);
      if (index != null && index >= 0 && Number.isFinite(index)) return edge + index - item.logical;
    }
    return null;
  };
  transactions.add(timeScale);
  try {
    return mutate();
  } finally {
    transactions.delete(timeScale);
    const nextFrom = resolve(range.from, from), nextTo = resolve(range.to, to);
    // With no surviving anchors there is no old timestamp window to preserve.
    // A scale-only adapter can preserve its unchanged logical range.
    const next = nextFrom != null && nextTo != null ? { from: nextFrom, to: nextTo }
      : !timeScale.timeToIndex && !rows.length ? range : null;
    if (validRange(next) && next.to > next.from) {
      suppress(() => timeScale.setVisibleLogicalRange?.(next));
    }
  }
}
