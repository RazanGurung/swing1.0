// Authoritative volume history. Browser caches are disposable; the server owns
// accumulation, checkpoint identities, lifetime and coverage.
import { clearDomTradeActivity } from './dom-ladder-state.js';

const CACHE_LIMIT = 8;
const levelTotal = level => level.buyVol + level.sellVol;
const indexFor = (price, spacing) => Math.round(price / spacing);
const emptyGrouping = spacing => ({ spacing, buckets: new Map(), maximum: 0, poc: null });

export function getDomProfile(market, coin) { return market?.domProfileCache?.get(coin) || null; }
export function setDomProfileError(market, coin, error) {
  if (!(market.domProfileErrors instanceof Map)) market.domProfileErrors = new Map();
  market.domProfileErrors.set(coin, String(error || 'Profile unavailable'));
  // Same coin count bound as the authoritative cache, independent of warm-set pruning.
  while (market.domProfileErrors.size > CACHE_LIMIT) market.domProfileErrors.delete(market.domProfileErrors.keys().next().value);
}
function updateBucket(grouping, price, before, after) {
  const idx = indexFor(Number(price), grouping.spacing);
  const bucket = grouping.buckets.get(idx) || { buyVol: 0, sellVol: 0, count: 0, lastTime: 0 };
  bucket.buyVol += after.buyVol - (before?.buyVol || 0);
  bucket.sellVol += after.sellVol - (before?.sellVol || 0);
  bucket.count += after.count - (before?.count || 0);
  bucket.lastTime = Math.max(bucket.lastTime, after.lastTime);
  grouping.buckets.set(idx, bucket);
  const total = levelTotal(bucket);
  if (total > grouping.maximum || (total === grouping.maximum && (grouping.poc === null || idx < grouping.poc))) {
    grouping.maximum = total; grouping.poc = idx;
  }
}
const finiteNonnegative = value => Number.isFinite(value) && value >= 0;

// Absolute levels + predecessor revision prevent both multiplying replays and
// treating a partial frame after a dropped message as a complete profile.
export function applyDomProfile(market, coin, message, now = Date.now()) {
  if (!market || !coin || !message || message.coin !== coin || message.network !== 'mainnet'
    || typeof message.profileId !== 'string' || !message.profileId
    || !Number.isSafeInteger(message.generation) || message.generation < 1
    || !Number.isSafeInteger(message.revision) || message.revision < 1
    || !Array.isArray(message.levels) || message.levels.length > 50000
    || !finiteNonnegative(message.buyVol) || !finiteNonnegative(message.sellVol)
    || !Number.isSafeInteger(message.count) || message.count < 0) return false;
  if (!(market.domProfileCache instanceof Map)) market.domProfileCache = new Map();
  if (!(market.domProfileHeads instanceof Map)) market.domProfileHeads = new Map();
  const head = market.domProfileHeads.get(coin);
  if (head && (message.generation < head.generation || (message.generation === head.generation && (message.profileId !== head.id || message.revision < head.revision)))) return false;
  const previous = getDomProfile(market, coin);
  if (previous && (message.generation < previous.meta.generation
    || (message.generation === previous.meta.generation && (message.profileId !== previous.meta.profileId || message.revision < previous.meta.revision)))) return false;
  if (!message.full && (!previous || message.profileId !== previous.meta.profileId
    || message.baseRevision !== previous.meta.revision || previous.needsSnapshot)) {
    if (previous) previous.needsSnapshot = true;
    return false;
  }
  // Duplicate revisions may refresh coverage/checkpoint/status, never levels.
  const sameRevision = previous && message.profileId === previous.meta.profileId && message.revision === previous.meta.revision;
  if (sameRevision && !message.full && message.levels.length) return false;
  if (previous && message.profileId === previous.meta.profileId && (message.buyVol < previous.meta.buyVol || message.sellVol < previous.meta.sellVol || message.count < previous.meta.count)) { previous.needsSnapshot = true; return false; }
  const levels = new Map();
  let buy = 0, sell = 0, count = 0;
  for (const level of message.levels) {
    if (typeof level.price !== 'string' || !(Number(level.price) > 0) || !Number.isFinite(Number(level.price))
      || !finiteNonnegative(level.buyVol) || !finiteNonnegative(level.sellVol)
      || !Number.isSafeInteger(level.count) || level.count < 1 || !Number.isFinite(level.lastTime)
      || levels.has(level.price)) return false;
    const old = !message.full && previous?.levels.get(level.price);
    if (old && (level.buyVol < old.buyVol || level.sellVol < old.sellVol || level.count < old.count || level.lastTime < old.lastTime)) { previous.needsSnapshot = true; return false; }
    levels.set(level.price, { ...level }); buy += level.buyVol; sell += level.sellVol; count += level.count;
  }
  const near = (a, b) => Math.abs(a - b) <= Math.max(1, Math.abs(b)) * 1e-9;
  if (message.full && (!near(buy, message.buyVol) || !near(sell, message.sellVol) || count !== message.count || levels.size !== message.levelCount)) return false;
  if (!message.full) {
    let nextBuy = previous.meta.buyVol, nextSell = previous.meta.sellVol, nextCount = previous.meta.count, nextSize = previous.levels.size;
    for (const [price, level] of levels) {
      const old = previous.levels.get(price);
      nextBuy += level.buyVol - (old?.buyVol || 0); nextSell += level.sellVol - (old?.sellVol || 0);
      nextCount += level.count - (old?.count || 0); if (!old) nextSize++;
    }
    if (!near(nextBuy, message.buyVol) || !near(nextSell, message.sellVol) || nextCount !== message.count || nextSize !== message.levelCount) { previous.needsSnapshot = true; return false; }
  }
  const entry = message.full ? { levels, grouping: null } : previous;
  if (!message.full && !sameRevision) {
    for (const [price, level] of levels) {
      if (entry.grouping) updateBucket(entry.grouping, price, entry.levels.get(price), level);
      entry.levels.set(price, level);
    }
  }
  const { levels: ignored, ...meta } = message;
  entry.meta = meta; entry.receivedAt = now; entry.needsSnapshot = false;
  market.domProfileCache.delete(coin); market.domProfileCache.set(coin, entry);
  market.domProfileErrors?.delete(coin);
  market.domProfileHeads.set(coin, { id: meta.profileId, generation: meta.generation, revision: meta.revision, startedAt: Number(meta.startedAt) || 0 });
  while (market.domProfileHeads.size > 256) market.domProfileHeads.delete(market.domProfileHeads.keys().next().value);
  while (market.domProfileCache.size > CACHE_LIMIT) market.domProfileCache.delete(market.domProfileCache.keys().next().value);
  if ((head && (meta.generation > head.generation || meta.profileId !== head.id))
    || (previous && (meta.generation > previous.meta.generation || meta.profileId !== previous.meta.profileId))) {
    clearDomTradeActivity(market, coin);
  }
  return true;
}

export function groupDomProfile(market, coin, spacing) {
  const profile = getDomProfile(market, coin);
  if (!profile || !(spacing > 0)) return emptyGrouping(spacing);
  if (!profile.grouping || profile.grouping.spacing !== spacing) {
    profile.grouping = emptyGrouping(spacing);
    for (const [price, level] of profile.levels) updateBucket(profile.grouping, price, null, level);
  }
  return profile.grouping;
}

export function domProfileStatus(market, coin, now = Date.now(), connected = true) {
  if (market?.domProfileErrors?.has(coin)) return /capacity/i.test(market.domProfileErrors.get(coin)) ? 'CAPACITY' : 'UNAVAILABLE';
  const profile = getDomProfile(market, coin);
  if (!profile) return 'WAITING';
  if (profile.needsSnapshot) return 'SYNCING';
  if (!connected || now - profile.receivedAt > 20000) return 'OFFLINE';
  return profile.meta.status || 'WAITING';
}
