import { computeVolumeProfilesPure, computeHeikinAshiPure, computeRenkoBricksPure } from './indicator-worker-code.js';
import { computeWeekPathProjection } from '../research/week-path-projection.js';
import { computePriceProjection } from '../research/price-projection.js';

self.onmessage = ({ data: { id, type, payload } }) => {
  const start = performance.now();
  try {
    let result;
    switch (type) {
      case 'VOLUME_PROFILES': result = computeVolumeProfilesPure(payload.candles, payload.options); break;
      case 'HEIKIN_ASHI': result = computeHeikinAshiPure(payload.candles); break;
      case 'RENKO_BRICKS': result = computeRenkoBricksPure(payload.candles, payload.options); break;
      case 'WEEK_PATH_PROJECTION': result = computeWeekPathProjection(payload.candles, payload.options); break;
      case 'PRICE_PROJECTION': result = computePriceProjection(payload.candles, payload.options); break;
      default: throw new Error(`Unknown indicator computation type: ${type}`);
    }
    self.postMessage({ id, success: true, result, durationMs: performance.now() - start });
  } catch (error) {
    self.postMessage({ id, success: false, error: error.message, durationMs: performance.now() - start });
  }
};
