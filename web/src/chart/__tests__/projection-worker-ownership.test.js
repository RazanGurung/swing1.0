import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest';
import { createWeekPathProjectionOverlay } from '../week-path-projection-indicator.js';
import { createPriceProjectionOverlay } from '../price-projection-indicator.js';
import { calculateWeekPathProjectionAsync, calculatePriceProjectionAsync } from '../indicator-worker-pool.js';

vi.mock('../indicator-worker-pool.js', () => ({
  calculateWeekPathProjectionAsync: vi.fn(), calculatePriceProjectionAsync: vi.fn(),
}));

const candles = [{ t: 1700000000, o: 100, h: 102, l: 99, c: 101, v: 100 }];

describe.each([
  ['week path', calculateWeekPathProjectionAsync, (chart) => createWeekPathProjectionOverlay({
    getChart: () => chart, LineSeries: {}, LineStyle: { Solid: 0, Dashed: 1, Dotted: 2 },
  })],
  ['price map', calculatePriceProjectionAsync, (chart) => createPriceProjectionOverlay({ getChart: () => chart })],
])('%s worker ownership', (_, calculate, makeOverlay) => {
  let jobs;
  beforeEach(() => {
    jobs = [];
    vi.stubGlobal('Worker', class {});
    vi.stubGlobal('__PEZ_LIGHTWEIGHT_CHARTS_TEST_STUB__', false);
    calculate.mockImplementation(() => new Promise((resolve, reject) => jobs.push({ resolve, reject })));
  });
  afterEach(() => { vi.unstubAllGlobals(); vi.clearAllMocks(); });

  function fixture() {
    const chart = { addSeries: () => ({ setData() {}, applyOptions() {} }), removeSeries() {} };
    const overlay = makeOverlay(chart);
    overlay.setOptions({ visible: true });
    return overlay;
  }

  it('discards an older result after switching coin and accepts the current result', async () => {
    const overlay = fixture();
    overlay.setCandles(candles, 'BTC', '4h', 1);
    overlay.setCandles(candles, 'ETH', '4h', 2);
    jobs[0].resolve({ status: 'unavailable', reason: 'obsolete BTC result' });
    await Promise.resolve();
    expect(overlay.getStatus().status).toBe('pending');
    jobs[1].resolve({ status: 'unavailable', reason: 'current ETH result' });
    await Promise.resolve();
    expect(overlay.getStatus().reason).toBe('current ETH result');
  });

  it('does not publish or reattach a late result after being disabled', async () => {
    const overlay = fixture();
    const status = vi.fn();
    overlay.setOnStatusChange(status);
    overlay.setCandles(candles, 'BTC', '4h', 1);
    overlay.setOptions({ visible: false });
    status.mockClear();
    jobs[0].resolve({ status: 'unavailable', reason: 'late result' });
    await Promise.resolve();
    expect(overlay.getStatus().status).toBe('disabled');
    expect(overlay.getDebugState().attached).toBe(false);
    expect(status).not.toHaveBeenCalled();
  });

  it('reports a current calculation failure and permits a retry', async () => {
    const overlay = fixture();
    overlay.setCandles(candles, 'BTC', '4h', 1);
    jobs[0].reject(new Error('worker and fallback failed'));
    await Promise.resolve();
    await Promise.resolve();
    expect(overlay.getStatus().reason).toBe('Projection calculation failed');
    overlay.setCandles(candles, 'BTC', '4h', 1);
    expect(jobs).toHaveLength(2);
  });
});
