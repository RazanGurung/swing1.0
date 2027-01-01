/** @vitest-environment jsdom */
import { beforeEach, afterEach, expect, it, vi } from 'vitest';
const mocks = vi.hoisted(() => ({ fetchCandles: vi.fn(), ensureActiveCvdRefresh: vi.fn(), getCachedChartCandles: vi.fn(() => null) }));
vi.mock('../../services/chart-candle-service.js', () => mocks);
vi.mock('../../services/market-service.js', () => mocks);
vi.mock('../../chart/chart-render.js', () => ({ scheduleChartRender: vi.fn(), bufferLiveChartCandle: vi.fn() }));
vi.mock('../../render/trades.js', () => ({ renderLiquidations: vi.fn(), renderOrderFlow: vi.fn(), renderTrades: vi.fn() }));
beforeEach(() => { vi.resetModules(); mocks.fetchCandles.mockReset(); vi.useFakeTimers(); });
afterEach(() => { vi.clearAllTimers(); vi.useRealTimers(); });
const row = t => ({ t, o: '100', h: '102', l: '99', c: '101', v: '1', n: 1, s: 'BTC', i: '1m' });

it.each(['pending', 'verified', 'unavailable'])('verifies one missing minute and records only evidence-backed outcomes: %s', async status => {
  const { AppState, candleCache, candleProofCache } = await import('../../state/store.js');
  const { handleCandle } = await import('../market-ws.js');
  const now = Date.now(), t = Math.floor(now / 60000) * 60000;
  AppState.trading.currentCoin = 'BTC'; AppState.trading.currentTimeframe = '1m';
  AppState.market.candles = [row(t - 120000)]; candleCache.set('BTC:1m', AppState.market.candles);
  mocks.fetchCandles.mockImplementation(async () => {
    if (status !== 'pending') candleProofCache.set('BTC:1m', {
      coverageStartMs: status === 'verified' ? t - 120000 : t,
      verifiedThroughMs: now,
      truncatedBeforeMs: status === 'unavailable' ? t : 0,
      gapFromMs: 0,
    });
    return [row(t - 120000), row(t)]; // Tail advance alone must not prove repair.
  });
  handleCandle(row(t));
  await vi.waitFor(() => expect(mocks.fetchCandles).toHaveBeenCalledTimes(1));
  await vi.advanceTimersByTimeAsync(0);
  expect(AppState.market.candleIntegrity.repairSuccesses).toBe(status === 'verified' ? 1 : 0);
  expect(AppState.market.candleIntegrity.unavailableRepairs).toBe(status === 'unavailable' ? 1 : 0);
  expect(AppState.market.candleIntegrity.activeRepair === null).toBe(status !== 'pending');
});
