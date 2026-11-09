import { AppState } from '../state/store.js';
import { fetchChartCandles } from './chart-data.js';
import { getDex } from '../utils/helpers.js';
import { DOM_FLASH_HOUR_MS, DOM_FLASH_HISTORY_MS, estimateDomExecutionSize } from '../state/dom-flash.js';

// Load only the visible ticker and the shared BTC reference. The backend owns
// candle caching; background requests use its existing concurrency/rate limits.
export function createDomFlashCalibrationService({
  market,
  fetchCandles = fetchChartCandles,
  getNow = () => Date.now(),
  onUpdate = () => {},
} = {}) {
  const pending = new Map();
  const nextAttempt = new Map();

  function load(coin) {
    if (pending.has(coin)) return pending.get(coin);
    const now = getNow();
    if (now < (nextAttempt.get(coin) || 0)) return Promise.resolve(null);
    const end = Math.floor(now / DOM_FLASH_HOUR_MS) * DOM_FLASH_HOUR_MS;
    // Bound navigation caches, retaining BTC and the requested ticker.
    for (const key of nextAttempt.keys()) {
      if (nextAttempt.size < 128) break;
      if (key === 'BTC' || key === coin || pending.has(key)) continue;
      nextAttempt.delete(key);
      market.domFlashBaselines?.delete(key);
    }
    const work = Promise.resolve().then(async () => {
      try {
        const candles = await fetchCandles({ coin, interval: '1h',
          startTime: end - DOM_FLASH_HISTORY_MS, endTime: end - 1,
          ...(getDex(coin) ? { dex: getDex(coin) } : {}),
          urgency: 'prefetch', background: true });
        const baseline = estimateDomExecutionSize(candles, coin, now);
        if (!(market.domFlashBaselines instanceof Map)) market.domFlashBaselines = new Map();
        if (baseline) market.domFlashBaselines.set(coin, baseline);
        else market.domFlashBaselines.delete(coin);
        nextAttempt.set(coin, end + DOM_FLASH_HOUR_MS);
        onUpdate(coin);
        return baseline;
      } catch {
        // Retain a previously successful baseline through transient failures.
        nextAttempt.set(coin, getNow() + 60000);
        return null;
      } finally {
        pending.delete(coin);
      }
    });
    pending.set(coin, work);
    return work;
  }

  return {
    refresh(coin) {
      if (!coin) return Promise.resolve([]);
      return Promise.all((coin === 'BTC' ? ['BTC'] : ['BTC', coin]).map(load));
    },
  };
}

// Callback supplied by the renderer avoids importing its UI dependency graph.
let scheduleUpdate = () => {};
const calibration = createDomFlashCalibrationService({
  market: AppState.market,
  onUpdate: () => scheduleUpdate(),
});
export function refreshDomFlashCalibration(coin, onUpdate) {
  scheduleUpdate = onUpdate;
  return calibration.refresh(coin);
}
