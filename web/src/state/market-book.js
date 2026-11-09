// Per-coin order-book depth caching — mirrors market-trades.js's tradeCache so
// switching between watchlist/tracked coins restores the DOM ladder's book
// instantly instead of showing "Waiting for book..." until the next live tick.
// Bounded implicitly by pruneMarketCoinCaches's keepCoins eviction (active +
// tracked + watchlist, the same coin set trades already cache for) — no
// separate LRU cap needed.

function ensureBookCache(marketState) {
  if (!(marketState.bookCache instanceof Map)) marketState.bookCache = new Map();
  return marketState.bookCache;
}

// ingestBook caches a normalized book ({bids, asks}) for ANY subscribed coin
// (active or background) — unlike the pre-fix handleBook, which discarded
// background coins' ticks entirely.
function ingestBook(marketState, coin, book) {
  if (!marketState || !coin || !book) return;
  ensureBookCache(marketState).set(coin, book);
}

// getCachedBook returns the coin's most recently cached book, or null.
function getCachedBook(marketState, coin) {
  if (!marketState || !coin) return null;
  return marketState.bookCache?.get(coin) || null;
}

function overlayBookSide(fresh, deeper, bid) {
  if (!fresh.length) return [];
  const boundary = fresh[fresh.length - 1].px;
  // Everything inside the fresh snapshot's coverage is authoritative, including
  // removed levels. Retain only levels beyond that boundary from older depth.
  return fresh.concat(deeper.filter(level => bid ? level.px < boundary : level.px > boundary));
}

function mergeLiveBook(marketState, coin, book, { kind = 'deep', time = Date.now(), now = Date.now() } = {}) {
  if (!marketState || !coin || !book?.bids?.length || !book?.asks?.length) return null;
  if (!['deep', 'fast', 'bbo'].includes(kind) || book.bids[0].px >= book.asks[0].px) return null;
  if (!(marketState.bookFeedCache instanceof Map)) marketState.bookFeedCache = new Map();
  const sources = marketState.bookFeedCache.get(coin) || {};
  const timestamp = Number(time);
  if (!Number.isFinite(timestamp) || timestamp <= 0 || sources[kind]?.time > timestamp) return null;
  sources[kind] = { ...book, time: timestamp, receivedAt: now };
  marketState.bookFeedCache.set(coin, sources);

  // These are independent complete snapshots, never diffs. Old deep levels
  // expire if their feed stops; a late slow snapshot cannot rewind fresher BBO.
  const deep = sources.deep && now - sources.deep.receivedAt <= 10000 ? sources.deep : null;
  const fast = sources.fast && now - sources.fast.receivedAt <= 3000 ? sources.fast : null;
  const bbo = sources.bbo && now - sources.bbo.receivedAt <= 2000 ? sources.bbo : null;
  let base = deep || fast || bbo;
  if (!base) return null;
  const overlay = source => {
    if (!source || source === base || source.time < base.time) return;
    base = { bids: overlayBookSide(source.bids, base.bids, true),
      asks: overlayBookSide(source.asks, base.asks, false), time: source.time };
  };
  overlay(fast);
  overlay(bbo);
  if (base.bids[0].px >= base.asks[0].px) return null;
  const merged = { bids: base.bids, asks: base.asks, time: base.time,
    depthTime: deep?.time || 0, fastTime: fast?.time || 0, bboTime: bbo?.time || 0 };
  ingestBook(marketState, coin, merged);
  return merged;
}

export { ensureBookCache, ingestBook, getCachedBook, mergeLiveBook };
