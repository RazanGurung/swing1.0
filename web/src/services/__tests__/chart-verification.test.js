/** @vitest-environment jsdom */
import { beforeEach, afterEach, expect, it, vi } from 'vitest';
const request = vi.hoisted(() => vi.fn());
vi.mock('../chart-data.js', () => ({ fetchChartCandles: request }));
vi.mock('../../chart/chart-render.js', () => ({ initChart: vi.fn(), updateChart: vi.fn() }));
vi.mock('../rvwap-source-service.js', () => ({ hasEnabledRvwap: () => false, scheduleActiveRvwapHydration: vi.fn() }));
vi.mock('../../ui/topbar.js', () => ({ syncPriceConsumers: vi.fn() }));
beforeEach(() => { vi.resetModules(); request.mockReset(); vi.useFakeTimers(); });
afterEach(() => { vi.clearAllTimers(); vi.useRealTimers(); });
const row = t => ({ t, o: '100', h: '101', l: '99', c: '100', v: '1', n: 1 });
function response(now, verifiedThroughMs = now) {
  const rows = [row(now - 10 * 86400000), row(Math.floor(now / 60000) * 60000)];
  Object.defineProperties(rows, {
    verifiedThroughMs: { value: verifiedThroughMs },
    candleProvenance: { value: { verifiedFromMs: now - 10 * 86400000, coverageStartMs: now - 10 * 86400000, verifiedThroughMs, serverTimeMs: now, liveMaxAgeMs: 120000 } },
  });
  return rows;
}
async function setup() {
  const state = await import('../../state/store.js');
  state.AppState.trading.currentCoin = 'BTC'; state.AppState.trading.currentTimeframe = '1m';
  document.body.innerHTML = '<div id="chartWrap"></div><div id="chartTitle"></div>';
  return { ...state, ...await import('../chart-candle-service.js') };
}

it('preserves stale evidence through snapshot and live array replacement without refreshing its clock', async () => {
  const { AppState, candleProofCache, setCandleCacheEntry, fetchCandles } = await setup();
  const now = Date.now(), data = response(now, now - 86400000);
  request.mockResolvedValue(data);
  const result = await fetchCandles({ coin: 'BTC', timeframe: '1m', forceAuthoritative: true });
  expect(candleProofCache.get('BTC:1m').verifiedThroughMs).toBe(now - 86400000);
  expect(AppState.market.candleIntegrity.lastVerifiedSnapshotAt).toBe(now - 86400000);
  expect(AppState.market.candleIntegrity.lastReceivedSnapshotAt).toBe(now);
  expect(document.getElementById('chartWrap').dataset.candleStatus).toBe('stale');
  const proof = candleProofCache.get('BTC:1m');
  setCandleCacheEntry('BTC:1m', result.slice());
  expect(candleProofCache.get('BTC:1m')).toBe(proof);
});

it('sends an old repair boundary in milliseconds and accepts an empty verified sparse range', async () => {
  const { AppState, candleProofCache, setCandleCacheEntry, fetchCandles } = await setup();
  const now = Date.now(), repairFromTime = Math.floor((now - 10 * 86400000) / 1000);
  const cached = response(now); setCandleCacheEntry('BTC:1m', cached); AppState.market.candles = cached;
  const empty = [];
  Object.defineProperty(empty, 'candleProvenance', { value: { verifiedFromMs: repairFromTime * 1000, verifiedThroughMs: now, serverTimeMs: now } });
  request.mockResolvedValue(empty);
  const result = await fetchCandles({ coin: 'BTC', timeframe: '1m', forceAuthoritative: true, repairFromTime });
  expect(request.mock.calls[0][0]).toEqual(expect.objectContaining({ startTime: repairFromTime * 1000, repairFromTime: repairFromTime * 1000 }));
  expect(result).toHaveLength(2);
  expect(candleProofCache.get('BTC:1m').verifiedThroughMs).toBe(now);
});

it('paints stale resident data then verifies it on an owned retry', async () => {
  const { fetchCandles, candleProofCache } = await setup();
  const now = Date.now();
  request.mockResolvedValueOnce(response(now, now - 180000)).mockImplementation(() => Promise.resolve(response(Date.now())));
  await fetchCandles({ coin: 'BTC', timeframe: '1m' });
  expect(document.getElementById('chartWrap').dataset.candleStatus).toBe('stale');
  await vi.advanceTimersByTimeAsync(1000);
  expect(request).toHaveBeenCalledTimes(2);
  expect(request.mock.calls[1][0].repairFromTime).toBeGreaterThan(0);
  expect(candleProofCache.get('BTC:1m').verifiedThroughMs).toBe(now + 1000);
  expect(document.getElementById('chartWrap').dataset.candleStatus).toBe('verified');
});

it('does not verify a superseded selection or treat legacy data as verified', async () => {
  const { AppState, fetchCandles } = await setup();
  const now = Date.now(); request.mockResolvedValue(response(now, now - 180000));
  await fetchCandles({ coin: 'BTC', timeframe: '1m' });
  AppState.trading.currentCoin = 'ETH';
  await vi.advanceTimersByTimeAsync(1000);
  expect(request).toHaveBeenCalledTimes(1);
  AppState.trading.currentCoin = 'BTC'; request.mockResolvedValue([...response(now)]);
  await fetchCandles({ coin: 'BTC', timeframe: '1m', forceAuthoritative: true });
  expect(AppState.market.candleIntegrity.lastVerifiedSnapshotAt).toBe(0);
  expect(document.getElementById('chartWrap').dataset.candleStatus).toBe('unknown');
});
