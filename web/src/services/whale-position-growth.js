// Read-only signed-position evidence. Public buys/sells alone cannot prove that
// a wallet increased exposure. The backend supplies bounded before/after samples.
import { normalizeWhaleSample } from './whale-position-sample.js';
export function normalizeWhalePositionGrowth(raw, now = Date.now(), coin = '') {
  if (!raw || typeof raw !== 'object') return null;
  const unavailable = status => ({ status, isEligible: false, direction: 'none',
    sampledWallets: 0, verifiedWallets: 0, longAddedUsd: 0, shortAddedUsd: 0,
    longReducedUsd: 0, shortReducedUsd: 0, longAddingWallets: 0, shortAddingWallets: 0, longNetUsd: 0, shortNetUsd: 0 });
  const values = ['longAddedUsd', 'shortAddedUsd', 'longReducedUsd', 'shortReducedUsd'];
  const counts = ['sampledWallets', 'verifiedWallets', 'longAddingWallets', 'shortAddingWallets'];
  if (raw.version !== 2 || raw.source !== 'hyperliquid-clearinghouse' || (coin && raw.coin !== coin)
    || !['ready', 'partial', 'warming', 'unavailable', 'stale'].includes(raw.status)
    || !values.every(key => Number.isFinite(raw[key]) && raw[key] >= 0 && raw[key] <= Number.MAX_SAFE_INTEGER)
    || !counts.every(key => Number.isInteger(raw[key]) && raw[key] >= 0 && raw[key] <= 24)
    || !['longNetUsd', 'shortNetUsd'].every(key => Number.isFinite(raw[key]) && Math.abs(raw[key]) <= Number.MAX_SAFE_INTEGER)
    || raw.verifiedWallets > raw.sampledWallets
    || (raw.status === 'ready' && (raw.verifiedWallets === 0 || raw.verifiedWallets !== raw.sampledWallets))
    || (raw.status === 'partial' && (raw.verifiedWallets === 0 || raw.verifiedWallets >= raw.sampledWallets))
    || (!['ready', 'partial'].includes(raw.status) && raw.verifiedWallets !== 0)
    || raw.longAddingWallets > raw.verifiedWallets || raw.shortAddingWallets > raw.verifiedWallets
    || raw.longAddingWallets + raw.shortAddingWallets > raw.verifiedWallets
    || !Number.isFinite(raw.asOfMs) || raw.asOfMs <= 0 || raw.asOfMs > now + 5000) return unavailable('unavailable');
  if (now - raw.asOfMs > 90_000) return unavailable('stale');
  const base = { ...unavailable(raw.status), sampledWallets: raw.sampledWallets,
    verifiedWallets: raw.verifiedWallets, minChangeUsd: 50_000, maxAgeMs: 90_000,
    revision: raw.revision,
    sample: normalizeWhaleSample(raw.sample, now, raw.coin, raw.sampledWallets, raw.asOfMs) };
  if (!['ready', 'partial'].includes(raw.status) || raw.verifiedWallets === 0) return base;
  if (!Number.isFinite(raw.verifiedThroughMs) || !Number.isFinite(raw.oldestObservationMs)
    || raw.oldestObservationMs <= 0 || raw.verifiedThroughMs - raw.oldestObservationMs < 30_000
    || raw.asOfMs < raw.verifiedThroughMs || raw.oldestObservationMs < now - 690_000
    || raw.verifiedThroughMs > now + 5000 || now - raw.verifiedThroughMs > 90_000) return { ...unavailable('stale'), revision: raw.revision, sample: base.sample };
  const metrics = Object.fromEntries(values.map(key => [key, raw[key]]));
  if (values.some(key => metrics[key] > 0 && metrics[key] < 50_000)
    || metrics.longAddedUsd < raw.longAddingWallets * 50_000
    || metrics.shortAddedUsd < raw.shortAddingWallets * 50_000
    || (metrics.longAddedUsd > 0) !== (raw.longAddingWallets > 0)
    || (metrics.shortAddedUsd > 0) !== (raw.shortAddingWallets > 0)) return unavailable('unavailable');
  // Each omitted component is below $50K, so the signed residual has a
  // bounded magnitude even though the preview does not list every wallet.
  for (const side of ['long', 'short']) {
    const net = raw[`${side}NetUsd`];
    const filtered = metrics[`${side}AddedUsd`] - metrics[`${side}ReducedUsd`];
    const epsilon = Math.max(1, Math.abs(net), Math.abs(filtered)) * Number.EPSILON * raw.verifiedWallets;
    if (Math.abs(net - filtered) > raw.verifiedWallets * 50_000 + epsilon) return unavailable('unavailable');
  }
  // Net totals include all eligible changes, including small reductions that
  // do not appear in the >=$50K per-wallet gross totals.
  const longGrowth = raw.longNetUsd >= 50_000 && raw.longAddingWallets > 0 ? raw.longNetUsd : 0;
  const shortGrowth = raw.shortNetUsd >= 50_000 && raw.shortAddingWallets > 0 ? raw.shortNetUsd : 0;
  let direction = 'none';
  if (longGrowth > 0 || shortGrowth > 0) {
    direction = longGrowth > shortGrowth * 1.25 ? 'long'
      : shortGrowth > longGrowth * 1.25 ? 'short' : 'mixed';
  }
  const changes = (Array.isArray(raw.changes) ? raw.changes : []).filter(change =>
    /^0x[a-f0-9]{40}$/.test(change?.wallet || '')
    && Number.isFinite(change.beforeSize) && Number.isFinite(change.afterSize)
    && Number.isFinite(change.fromMs) && Number.isFinite(change.toMs)
    && change.fromMs >= raw.oldestObservationMs && change.toMs >= change.fromMs + 30_000
    && change.toMs >= raw.verifiedThroughMs && change.toMs <= raw.asOfMs).slice(0, 3)
    .map(({ wallet, beforeSize, afterSize, fromMs, toMs }) => ({ wallet, beforeSize, afterSize, fromMs, toMs }));
  return { ...base, ...metrics, changes, isEligible: true, direction,
    longNetUsd: raw.longNetUsd, shortNetUsd: raw.shortNetUsd,
    longAddingWallets: raw.longAddingWallets, shortAddingWallets: raw.shortAddingWallets,
    ageMs: Math.max(0, now - raw.verifiedThroughMs),
    oldestObservationMs: raw.oldestObservationMs, verifiedThroughMs: raw.verifiedThroughMs,
    spanMs: raw.verifiedThroughMs - raw.oldestObservationMs };
}
