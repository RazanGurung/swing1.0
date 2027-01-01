// Display-only DOM observations. Scanner/backend latest-500 samples stay intact.
// Exact timestamp expiry; bounded storage; reconnect/gap coverage is explicit.
export const DOM_WINDOW_MS = 30000;
export const DOM_RETENTION_MS = 60000;
export const DOM_MAX_PRINTS = 12000;
const BOOK_GAP_MS = 3500;

function runtime(market, coin, epoch, now) {
  if (!(market.domPressureCache instanceof Map)) market.domPressureCache = new Map();
  let state = market.domPressureCache.get(coin);
  if (!state || state.epoch !== epoch) {
    state = { epoch, since: now, prints: [], prices: [], lastBookAt: 0, limitedUntil: 0, version: 0, memo: new Map() };
    market.domPressureCache.set(coin, state);
  }
  return state;
}

export function observeDomBook(market, coin, book, epoch = 0, now = Date.now()) {
  if (!coin || !book?.bids?.length || !book?.asks?.length) return;
  const mid = (book.bids[0].px + book.asks[0].px) / 2;
  if (!(mid > 0)) return;
  const state = runtime(market, coin, epoch, now);
  if (state.lastBookAt && now < state.lastBookAt) return;
  expire(state, now);
  if (state.lastBookAt && now - state.lastBookAt > BOOK_GAP_MS) {
    state.since = now;
    state.prices = [];
  }
  state.lastBookAt = now;
  // Keep at most four quote samples/second plus the sample before the cutoff.
  if (!state.prices.length || now - state.prices.at(-1).time >= 250) state.prices.push({ time: now, mid });
  state.lastMid = mid;
  while (state.prices.length > 1 && state.prices[1].time < now - DOM_RETENTION_MS) state.prices.shift();
}

function expire(state, now) {
  const cutoff = now - DOM_RETENTION_MS;
  let count = 0;
  while (count < state.prints.length && state.prints[count].time <= cutoff) count++;
  if (count) { state.prints.splice(0, count); state.version++; state.memo.clear(); }
}

export function ingestDomPressureTrades(market, coin, normalized, epoch = 0, now = Date.now()) {
  if (!coin || !Array.isArray(normalized)) return;
  const state = runtime(market, coin, epoch, now);
  expire(state, now);
  let added = false;
  let ordered = true;
  let lastTime = state.prints.at(-1)?.time ?? -Infinity;
  for (const trade of normalized) {
    if (!(trade.px > 0) || !(trade.sz > 0) || !Number.isFinite(trade.px) || !Number.isFinite(trade.sz)
      || !['B', 'A', 'buy', 'sell'].includes(trade.side) || !Number.isFinite(trade.time)
      || trade.time <= now - DOM_RETENTION_MS || trade.time > now + 2000) continue;
    const time = Math.min(now, trade.time);
    if (time < lastTime) ordered = false;
    lastTime = time;
    state.prints.push({ px: trade.px, sz: trade.sz, time,
      isBuy: trade.side === 'B' || trade.side === 'buy', notional: trade.px * trade.sz });
    added = true;
  }
  if (!added) return;
  // Live batches normally append in timestamp order. Sort only a late or
  // internally reordered batch; expiry and the capacity limit still see the
  // same ordered window without scanning it again on every normal tick.
  if (!ordered) state.prints.sort((a, b) => a.time - b.time);
  if (state.prints.length > DOM_MAX_PRINTS) {
    const removed = state.prints.splice(0, state.prints.length - DOM_MAX_PRINTS);
    state.limitedUntil = Math.max(state.limitedUntil, removed.at(-1).time + DOM_RETENTION_MS);
  }
  state.version++;
  state.memo.clear();
}

export function getDomPressure(market, coin, { epoch = 0, now = Date.now(), windowMs = DOM_WINDOW_MS } = {}) {
  const state = market.domPressureCache?.get(coin);
  const empty = { levels: new Map(), buy: 0, sell: 0, whaleBuy: 0, whaleSell: 0,
    count: 0, whaleCount: 0, ready: false, limited: false, returnBps: null, windowMs };
  if (!state || state.epoch !== epoch) return empty;
  const duration = Math.min(DOM_RETENTION_MS, Math.max(1000, windowMs));
  const cutoff = now - duration;
  expire(state, now);
  const threshold = Number(market.flowMetaCache?.get(coin)?.whaleFlowThresholdUsd) || 100000;
  let cached = state.memo.get(duration);
  if (!cached || cached.version !== state.version || cached.threshold !== threshold || now >= cached.expiresAt) {
    const value = { ...empty, windowMs: duration, levels: new Map() };
    let expiresAt = Infinity;
    for (const trade of state.prints) {
      if (trade.time <= cutoff) continue;
      expiresAt = Math.min(expiresAt, trade.time + duration);
      value.count++;
      value[trade.isBuy ? 'buy' : 'sell'] += trade.notional;
      if (trade.notional >= threshold) {
        value.whaleCount++;
        value[trade.isBuy ? 'whaleBuy' : 'whaleSell'] += trade.notional;
      }
      const level = value.levels.get(trade.px) || { px: trade.px, buyVol: 0, sellVol: 0 };
      level[trade.isBuy ? 'buyVol' : 'sellVol'] += trade.sz;
      value.levels.set(trade.px, level);
    }
    cached = { value, version: state.version, threshold, expiresAt };
    state.memo.set(duration, cached);
  }
  const fresh = state.lastBookAt > 0 && now - state.lastBookAt <= BOOK_GAP_MS;
  let baseline = null;
  for (const price of state.prices) {
    if (price.time <= cutoff) baseline = price;
    else break;
  }
  const last = state.prices.at(-1);
  const limited = state.limitedUntil > 0 && now < state.limitedUntil - DOM_RETENTION_MS + duration;
  return { ...cached.value, ready: now - state.since >= duration && fresh && !limited,
    limited,
    returnBps: baseline && last && fresh ? (state.lastMid / baseline.mid - 1) * 10000 : null };
}

export function pressureLabel(buy, sell) {
  const total = buy + sell;
  if (!(total > 0)) return 'NO SAMPLE';
  const share = buy / total;
  return share > 0.55 ? 'BUY LEAN'
    : share < 0.45 ? 'SELL LEAN' : 'BALANCED';
}

export function describeDomResponse(flow, tickBps = 0) {
  if (flow.limited) return 'LIMITED SAMPLE';
  if (!flow.ready) return 'WARMING';
  if (flow.count < 5) return flow.count ? 'THIN SAMPLE' : 'NO RECENT TRADES';
  const label = pressureLabel(flow.buy, flow.sell);
  if (label === 'BALANCED') return 'MIXED';
  if (flow.returnBps === null) return 'PRICE WARMING';
  const buy = label === 'BUY LEAN';
  const signed = flow.returnBps * (buy ? 1 : -1);
  const movement = Math.max(0.5, tickBps);
  return `${buy ? 'BUY' : 'SELL'} PRESSURE · ${signed > movement ? 'ADVANCING' : signed < -movement ? 'OPPOSED' : 'STALLED'}`;
}
