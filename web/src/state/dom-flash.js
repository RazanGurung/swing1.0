// Historical execution-size calibration for the DOM's taker flash only.
export const DOM_FLASH_BTC_THRESHOLD = 100000;
export const DOM_FLASH_MIN_THRESHOLD = 1000;
export const DOM_FLASH_HOUR_MS = 3600000;
export const DOM_FLASH_HISTORY_MS = 7 * 24 * DOM_FLASH_HOUR_MS;
export const DOM_FLASH_MAX_BASELINE_AGE_MS = 24 * DOM_FLASH_HOUR_MS;

// Median of hourly mean execution values, not median individual trade size.
// Use completed candles in a fixed seven-day range, not 168 active hours.
export function estimateDomExecutionSize(candles, coin, now = Date.now()) {
  const end = Math.floor(now / DOM_FLASH_HOUR_MS) * DOM_FLASH_HOUR_MS;
  const hours = new Map();
  for (const candle of Array.isArray(candles) ? candles : []) {
    const t = Number(candle.t);
    const n = Number(candle.n);
    const v = Number(candle.v);
    const prices = [candle.h, candle.l, candle.c].map(Number);
    if (candle.s !== coin || candle.i !== '1h'
      || !Number.isSafeInteger(t) || t % DOM_FLASH_HOUR_MS !== 0
      || t < end - DOM_FLASH_HISTORY_MS || t >= end
      || !Number.isSafeInteger(n) || n <= 0 || !Number.isFinite(v) || v <= 0
      || !prices.every(price => Number.isFinite(price) && price > 0)) continue;
    const size = v * (prices[0] + prices[1] + prices[2]) / 3 / n;
    if (!Number.isFinite(size) || size <= 0) continue;
    if (!hours.has(t) || hours.get(t).n <= n) hours.set(t, { n, size });
  }
  const trades = [...hours.values()].reduce((total, hour) => total + hour.n, 0);
  // A new or sparse market needs enough history before changing its scale.
  if (hours.size < 24 || trades < 1000) return null;
  const sizes = [...hours.values()].map(hour => hour.size).sort((a, b) => a - b);
  const middle = Math.floor(sizes.length / 2);
  const typical = sizes.length % 2 ? sizes[middle] : (sizes[middle - 1] + sizes[middle]) / 2;
  return { typical, hours: sizes.length, trades, asOf: end };
}

export function getDomFlashThreshold(market, coin, now = Date.now()) {
  if (coin === 'BTC') return DOM_FLASH_BTC_THRESHOLD;
  const baseline = market?.domFlashBaselines?.get(coin);
  const btc = market?.domFlashBaselines?.get('BTC');
  const usable = value => Number.isFinite(value?.typical) && value.typical > 0
    && Number.isFinite(value.asOf) && value.asOf <= now
    && now - value.asOf < DOM_FLASH_MAX_BASELINE_AGE_MS;
  if (!usable(baseline) || !usable(btc)) return DOM_FLASH_BTC_THRESHOLD;
  const threshold = DOM_FLASH_BTC_THRESHOLD * baseline.typical / btc.typical;
  return Number.isFinite(threshold) ? Math.max(DOM_FLASH_MIN_THRESHOLD, threshold) : DOM_FLASH_BTC_THRESHOLD;
}

export function domFlashIntensity(notional, threshold = DOM_FLASH_BTC_THRESHOLD) {
  const value = Number(notional);
  return Math.min(1, Math.max(0.08, Math.sqrt((Number.isFinite(value) ? Math.max(0, value) : 0) / threshold)));
}
