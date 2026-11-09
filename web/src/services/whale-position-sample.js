const THRESHOLD = 50_000;
const AGE = 90_000;
const address = value => /^0x[a-f0-9]{40}$/.test(value || '') && !/^0x0{40}$/.test(value);
const finite = value => Number.isFinite(value) && Math.abs(value) <= Number.MAX_SAFE_INTEGER;

export function positionChangeKind(before, after) {
  if (before > 0 && after < 0) return 'flip-long-short';
  if (before < 0 && after > 0) return 'flip-short-long';
  if (before === 0 && after > 0) return 'open-long';
  if (before === 0 && after < 0) return 'open-short';
  if (before > 0 && after === 0) return 'close-long';
  if (before < 0 && after === 0) return 'close-short';
  if (after > before && after > 0) return 'add-long';
  if (after < before && after < 0) return 'add-short';
  if (after < before && after > 0) return 'reduce-long';
  if (after > before && after < 0) return 'reduce-short';
  return '';
}

function summarize(wallets, price) {
  const totals = { exposureWallets: 0, comparisonWallets: 0, longExposureUsd: 0, shortExposureUsd: 0,
    longAddingWallets: 0, shortAddingWallets: 0,
    longReducingWallets: 0, shortReducingWallets: 0, openedWallets: 0, closedWallets: 0, flippedWallets: 0,
    longLargestShare: 0, shortLargestShare: 0, longNetExLargestUsd: 0, shortNetExLargestUsd: 0, minSpanMs: 0, maxSpanMs: 0 };
  const positive = { long: 0, short: 0 }, largest = { long: 0, short: 0 };
  for (const row of wallets) {
    if (row.exposureEligible) {
      totals.exposureWallets++;
      totals.longExposureUsd += Math.max(row.afterSize, 0) * price;
      totals.shortExposureUsd += Math.max(-row.afterSize, 0) * price;
    }
    if (!row.comparisonEligible) continue;
    totals.comparisonWallets++;
    const span = row.toMs - row.fromMs;
    totals.minSpanMs = totals.minSpanMs ? Math.min(totals.minSpanMs, span) : span;
    totals.maxSpanMs = Math.max(totals.maxSpanMs, span);
    const long = (Math.max(row.afterSize, 0) - Math.max(row.beforeSize, 0)) * price;
    const short = (Math.max(-row.afterSize, 0) - Math.max(-row.beforeSize, 0)) * price;
    for (const [side, delta] of [['long', long], ['short', short]]) {
      totals[`${side}NetExLargestUsd`] += delta;
      if (delta >= THRESHOLD) { totals[`${side}AddingWallets`]++; positive[side] += delta; largest[side] = Math.max(largest[side], delta); }
      if (delta <= -THRESHOLD) totals[`${side}ReducingWallets`]++;
    }
    if (Math.max(Math.abs(long), Math.abs(short)) < THRESHOLD) continue;
    if (row.beforeSize === 0 && row.afterSize !== 0) totals.openedWallets++;
    else if (row.beforeSize !== 0 && row.afterSize === 0) totals.closedWallets++;
    else if (row.beforeSize * row.afterSize < 0) totals.flippedWallets++;
  }
  for (const side of ['long', 'short']) {
    totals[`${side}LargestShare`] = positive[side] ? largest[side] / positive[side] : 0;
    totals[`${side}NetExLargestUsd`] -= largest[side];
  }
  return totals;
}

// Optional enrichment is independently checked against the complete wallet
// list. Bad enrichment cannot invent exposure or alter legacy growth scoring.
export function normalizeWhaleSample(raw, now, coin, sampledWallets, asOfMs) {
  if (!raw || raw.version !== 1 || !Array.isArray(raw.wallets) || raw.wallets.length !== sampledWallets
    || raw.wallets.length > 24 || !finite(raw.price) || raw.price < 0 || !finite(raw.quoteMs) || raw.quoteMs < 0
    || raw.quoteMs > asOfMs + 5000 || !Array.isArray(raw.events) || raw.events.length > 20) return null;
  const seen = new Set();
  for (const row of raw.wallets) {
    if (!address(row?.wallet) || seen.has(row.wallet) || !['warming', 'stale', 'unavailable', 'verified'].includes(row.status)
      || typeof row.exposureEligible !== 'boolean' || typeof row.comparisonEligible !== 'boolean'
      || !['beforeSize', 'afterSize', 'fromMs', 'toMs'].every(key => finite(row[key]))
      || row.fromMs < 0 || row.toMs < row.fromMs || row.toMs > asOfMs + 5000
      || (row.comparisonEligible && (!row.exposureEligible || row.toMs - row.fromMs < 30_000 || row.fromMs < asOfMs - 690_000))
      || (row.exposureEligible && (!(raw.price > 0) || !(raw.quoteMs > 0) || asOfMs - raw.quoteMs > AGE
        || row.toMs <= 0 || asOfMs - row.toMs > AGE))
      || (row.status === 'verified') !== row.comparisonEligible
      || (['stale', 'unavailable'].includes(row.status) && row.exposureEligible)) return null;
    seen.add(row.wallet);
  }
  const supplied = summarize(raw.wallets, raw.price);
  if (Object.entries(supplied).some(([key, value]) => !finite(value) || !finite(raw[key])
    || Math.abs(raw[key] - value) > Math.max(1, Math.abs(value)) * 1e-9)) return null;
  const wallets = raw.wallets.map(row => {
    const exposureEligible = row.exposureEligible && now - raw.quoteMs <= AGE && now - row.toMs <= AGE;
    return { ...row, exposureEligible, comparisonEligible: row.comparisonEligible && exposureEligible,
      status: row.exposureEligible && !exposureEligible ? 'stale' : row.status };
  });
  const events = [];
  const eventIds = new Set();
  for (const event of raw.events) {
    if (!event || typeof event.id !== 'string' || event.id.length > 180 || eventIds.has(event.id)
      || event.coin !== coin || !address(event.wallet)
      || !['beforeSize', 'afterSize', 'fromMs', 'toMs', 'price', 'quoteMs'].every(key => finite(event[key]))
      || event.fromMs <= 0 || event.toMs - event.fromMs < 30_000 || event.toMs - event.fromMs > 180_000
      || event.toMs > asOfMs + 5000 || event.price <= 0 || event.quoteMs <= 0
      || event.quoteMs > event.toMs + 5000 || event.toMs - event.quoteMs > AGE
      || event.kind !== positionChangeKind(event.beforeSize, event.afterSize)
      || event.id !== `${coin}:${event.wallet}:${event.fromMs}:${event.toMs}`) continue;
    const long = (Math.max(event.afterSize, 0) - Math.max(event.beforeSize, 0)) * event.price;
    const short = (Math.max(-event.afterSize, 0) - Math.max(-event.beforeSize, 0)) * event.price;
    if (!event.kind || !finite(long) || !finite(short) || Math.max(Math.abs(long), Math.abs(short)) < THRESHOLD
      || now - event.toMs > 600_000) continue;
    eventIds.add(event.id);
    events.push({ ...event, longDeltaUsd: long, shortDeltaUsd: short });
  }
  events.sort((a, b) => b.toMs - a.toMs || a.id.localeCompare(b.id));
  return { ...summarize(wallets, raw.price), wallets, events, price: raw.price, quoteMs: raw.quoteMs,
    exposureStatus: !wallets.length ? 'unavailable' : wallets.every(row => row.exposureEligible) ? 'ready'
      : wallets.some(row => row.exposureEligible) ? 'partial' : 'unavailable' };
}
