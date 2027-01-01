// @vitest-environment node
import { describe, it, expect } from 'vitest';
import { build } from 'esbuild';
import { runInNewContext } from 'node:vm';
import { fileURLToPath } from 'node:url';
import { indicatorWorkerBundlePlugin } from '../../../indicator-worker-build.mjs';
import { computeWeekPathProjection } from '../../research/week-path-projection.js';
import { computePriceProjection } from '../../research/price-projection.js';
import {
  computeVolumeProfilesPure,
  computeHeikinAshiPure,
  computeRenkoBricksPure,
} from '../indicator-worker-code.js';

describe('production indicator worker', () => {
  it('bundles every job and preserves the complete projection results', async () => {
    const { outputFiles } = await build({
      entryPoints: [fileURLToPath(new URL('../compiled-indicator-worker.js', import.meta.url))],
      bundle: true, minify: true, format: 'esm', write: false,
      plugins: [indicatorWorkerBundlePlugin],
    });
    const bundled = await import(`data:text/javascript;base64,${Buffer.from(outputFiles[0].text).toString('base64')}`);
    const candles = Array.from({ length: 2200 }, (_, index) => {
      const close = 100 * Math.exp(index * 0.0001 + Math.sin(index / 10) * 0.01);
      return { t: 1704067200 + index * 4 * 3600, o: close * 0.999, h: close * 1.002,
        l: close * 0.998, c: close, v: 100 + index % 31 };
    });
    const options = { timeframe: '4h', period: 'visible', bins: 20, brickMode: 'fixed', fixedSize: 2, currentMonthOnly: true };
    const jobs = [
      ['VOLUME_PROFILES', computeVolumeProfilesPure(candles, options)],
      ['HEIKIN_ASHI', computeHeikinAshiPure(candles)],
      ['RENKO_BRICKS', computeRenkoBricksPure(candles, options)],
      ['WEEK_PATH_PROJECTION', computeWeekPathProjection(candles, options)],
      ['PRICE_PROJECTION', computePriceProjection(candles, options)],
    ];
    expect(jobs[3][1].status).toBe('ready');
    expect(jobs[4][1].status).toBe('ready');
    const responses = [];
    const self = { postMessage: (response) => responses.push(response) };
    runInNewContext(bundled.COMPILED_INDICATOR_WORKER_SCRIPT, { self, performance });
    for (const [index, [type, expected]] of jobs.entries()) {
      self.onmessage({ data: { id: index, type, payload: { candles, options } } });
      const response = responses.at(-1);
      expect(response.success, response.error).toBe(true);
      expect(response.id).toBe(index);
      expect(JSON.stringify(response.result)).toBe(JSON.stringify(expected));
    }
  });

  it('runs all three minified jobs with the same output as their source helpers', async () => {
    const { outputFiles } = await build({
      entryPoints: [fileURLToPath(new URL('../indicator-worker-code.js', import.meta.url))],
      bundle: true, minify: true, format: 'esm', write: false,
    });
    const bundled = await import(`data:text/javascript;base64,${Buffer.from(outputFiles[0].text).toString('base64')}`);
    const candles = Array.from({ length: 100 }, (_, index) => ({
      t: 1704067200000 + index * 3600000,
      o: 100 + index, h: 103 + index, l: 98 + index, c: 101 + index, v: 1000,
    }));
    const options = { period: 'visible', bins: 20, minBars: 3, brickMode: 'fixed', fixedSize: 2 };
    const responses = [];
    const self = { postMessage: (response) => responses.push(response) };
    runInNewContext(bundled.INDICATOR_WORKER_SCRIPT, { self, performance });
    const jobs = [
      ['VOLUME_PROFILES', computeVolumeProfilesPure(candles, options)],
      ['HEIKIN_ASHI', computeHeikinAshiPure(candles)],
      ['RENKO_BRICKS', computeRenkoBricksPure(candles, options)],
    ];
    for (const [index, [type, expected]] of jobs.entries()) {
      self.onmessage({ data: { id: index, type, payload: { candles, options } } });
      const response = responses.at(-1);
      expect(response.success, response.error).toBe(true);
      expect(response.id).toBe(index);
      expect(JSON.stringify(response.result)).toBe(JSON.stringify(expected));
    }
  });
});
