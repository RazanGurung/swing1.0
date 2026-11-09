/** @vitest-environment jsdom */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const fetchChartCandles = vi.hoisted(() => vi.fn());
vi.mock('../chart-data.js', () => ({ fetchChartCandles }));
vi.mock('../../chart/chart-render.js', () => ({ initChart: vi.fn(), updateChart: vi.fn() }));
vi.mock('../rvwap-source-service.js', () => ({
  hasEnabledRvwap: () => false, scheduleActiveRvwapHydration: vi.fn(),
}));
vi.mock('../../ui/topbar.js', () => ({ syncPriceConsumers: vi.fn() }));

describe('first-paint chart cache readiness', () => {
  let store, service;
  const now = Date.UTC(2026, 9, 23, 12);
  const row = t => ({ t, o: '100', h: '102', l: '99', c: '101', v: '10', cvdDelta: 0 });
  const full = () => [row(now - 200 * 86400000), row(now)];

  beforeEach(async () => {
    vi.resetModules();
    vi.useFakeTimers();
    vi.setSystemTime(now);
    fetchChartCandles.mockReset();
    store = await import('../../state/store.js');
    service = await import('../chart-candle-service.js');
    store.AppState.trading.currentCoin = 'BTC';
    store.AppState.trading.currentTimeframe = '4h';
    store.AppState.market.allMids = { BTC: '101' };
  });
  afterEach(() => { vi.clearAllTimers(); vi.useRealTimers(); vi.restoreAllMocks(); });

  it('adopts a complete fresh cache by reference without another snapshot or request', async () => {
    const candles = full();
    store.setCandleCacheEntry('BTC:4h', candles);
    store.AppState.market.candles = candles;
    const revision = store.AppState.market.candleSnapshotRevision;
    expect(service.getCachedChartCandles('BTC', '4h')).toBe(candles);
    await expect(service.fetchCandles({ coin: 'BTC', timeframe: '4h' })).resolves.toBe(candles);
    expect(fetchChartCandles).not.toHaveBeenCalled();
    expect(store.AppState.market.candleSnapshotRevision).toBe(revision);
  });

  it.each(['partial', 'old-tail', 'stale-proof', 'empty'])('keeps a %s cache out of first paint', kind => {
    let candles = full();
    if (kind === 'partial') candles = [row(now - 4 * 3600000), row(now)];
    if (kind === 'old-tail') candles = [row(now - 200 * 86400000), row(now - 86400000)];
    if (kind === 'empty') candles = [];
    const proof = kind === 'stale-proof' ? {
      hasEvidence: true, verifiedThroughMs: now - 3600000, receivedAt: now,
      serverTimeMs: now, liveMaxAgeMs: 120000,
    } : undefined;
    store.setCandleCacheEntry('BTC:4h', candles, proof);
    expect(service.getCachedChartCandles('BTC', '4h')).toBeNull();
    expect(store.candleCache.get('BTC:4h')).toBe(candles); // Retain merge base.
  });

  it('completes inline scrollback before committing the first snapshot', async () => {
    let finishHistory;
    fetchChartCandles.mockResolvedValueOnce([row(now - 4 * 3600000), row(now)])
      .mockImplementationOnce(() => new Promise(resolve => { finishHistory = resolve; }));
    const loading = service.fetchCandles({ coin: 'BTC', timeframe: '4h' });
    for (let i = 0; i < 20 && !finishHistory; i++) await Promise.resolve();
    expect(finishHistory).toBeTypeOf('function');
    expect(store.AppState.market.candles).toHaveLength(0);
    finishHistory([row(now - 200 * 86400000)]);
    await loading;
    expect(store.AppState.market.candles).toHaveLength(3);
    expect(store.AppState.market.candleSnapshotRevision).toBe(1);
    expect(service.getCachedChartCandles('BTC', '4h')).toBe(store.AppState.market.candles);
  });

  it('reuses a short listing after a successful empty history walk', async () => {
    fetchChartCandles.mockResolvedValueOnce([row(now - 4 * 3600000), row(now)])
      .mockResolvedValueOnce([]);
    const candles = await service.fetchCandles({ coin: 'BTC', timeframe: '4h' });
    expect(candles).toHaveLength(2);
    expect(service.getCachedChartCandles('BTC', '4h')).toBe(candles);
    await service.fetchCandles({ coin: 'BTC', timeframe: '4h' });
    expect(fetchChartCandles).toHaveBeenCalledTimes(2);
  });

  it('keeps newer staged ticks when the first REST snapshot commits', async () => {
    let finish;
    fetchChartCandles.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    const loading = service.fetchCandles({ coin: 'BTC', timeframe: '4h' });
    for (let i = 0; i < 20 && !finish; i++) await Promise.resolve();
    store.setCandleCacheEntry('BTC:4h', [{ ...row(now), c: '102', n: 12, v: '12' }]);
    finish(full().map(c => ({ ...c, n: 10 })));
    await loading;
    expect(store.AppState.market.candles).toHaveLength(2);
    expect(store.AppState.market.candles.at(-1)).toMatchObject({ c: '102', n: 12 });
  });

  it('reuses a sparse verified market and trusts backend coverage without an extra history walk', async () => {
    const candles = [row(now - 3 * 86400000)];
    Object.defineProperty(candles, 'candleProvenance', { value: {
      coverageStartMs: now - 200 * 86400000, verifiedThroughMs: now,
      verifiedFromMs: now - 200 * 86400000, serverTimeMs: now,
    } });
    fetchChartCandles.mockResolvedValue(candles);
    const loaded = await service.fetchCandles({ coin: 'BTC', timeframe: '4h' });
    expect(fetchChartCandles).toHaveBeenCalledOnce();
    expect(service.getCachedChartCandles('BTC', '4h')).toBe(loaded);
    await service.fetchCandles({ coin: 'BTC', timeframe: '4h' });
    expect(fetchChartCandles).toHaveBeenCalledOnce();
    await vi.advanceTimersByTimeAsync(120001);
    expect(service.getCachedChartCandles('BTC', '4h')).toBeNull();
  });

  it.each([
    new TypeError('connection interrupted'),
    Object.assign(new Error('internal error'), { status: 500 }),
    Object.assign(new Error('request canceled'), { status: 504 }),
  ])(
    'automatically retries a blank active chart after a transient failure: %s', async error => {
      vi.spyOn(console, 'error').mockImplementation(() => {});
      fetchChartCandles.mockRejectedValueOnce(error).mockResolvedValue(full());
      expect(await service.fetchCandles({ coin: 'BTC', timeframe: '4h' })).toBeNull();
      await vi.advanceTimersByTimeAsync(1000);
      expect(fetchChartCandles).toHaveBeenCalledTimes(2);
      expect(store.AppState.market.candles).toHaveLength(2);
    }
  );

  it('does not retry a rejected request or a superseded chart', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    fetchChartCandles.mockRejectedValueOnce(Object.assign(new Error('invalid'), { status: 400 }));
    await service.fetchCandles({ coin: 'BTC', timeframe: '4h' });
    await vi.advanceTimersByTimeAsync(1000);
    expect(fetchChartCandles).toHaveBeenCalledOnce();
    fetchChartCandles.mockRejectedValueOnce(new TypeError('connection interrupted'));
    await service.fetchCandles({ coin: 'BTC', timeframe: '4h' });
    store.AppState.trading.currentCoin = 'ETH';
    await vi.advanceTimersByTimeAsync(1000);
    expect(fetchChartCandles).toHaveBeenCalledTimes(2);
  });

  it('loads a cold builder chart alongside metadata and keeps a newer live quote', async () => {
    const api = await import('../api.js');
    const { setMarketPrice } = await import('../../state/market-state.js');
    store.AppState.trading.currentCoin = 'xyz:GOLD';
    let finishMetadata;
    vi.spyOn(api, 'hlPost').mockImplementation(() => new Promise(resolve => { finishMetadata = resolve; }));
    fetchChartCandles.mockResolvedValue(full());
    const loading = service.fetchCandles({ coin: 'xyz:GOLD', timeframe: '4h' });
    for (let i = 0; i < 20; i++) await Promise.resolve();
    try {
      expect(fetchChartCandles).toHaveBeenCalledOnce();
      setMarketPrice('xyz:GOLD', 117);
    } finally {
      finishMetadata([{ universe: [{ name: 'GOLD' }] }, [{ markPx: '110' }]]);
      await loading;
    }
    expect(store.AppState.market.allMids['xyz:GOLD']).toBe('117');
  });

  it('warms HYPE through the hover session without fetching or painting the active BTC chart', async () => {
    const { configureMarketSession, requestChartCandles } = await import('../market-session.js');
    configureMarketSession({ fetchCandles: service.fetchCandles });
    fetchChartCandles.mockResolvedValue(full());
    await requestChartCandles('HYPE', '15m', { background: true });
    expect(fetchChartCandles).toHaveBeenCalledOnce();
    expect(fetchChartCandles.mock.calls[0][0]).toMatchObject({
      coin: 'HYPE', interval: '15m', urgency: 'prefetch', background: true,
    });
    expect(store.candleCache.get('HYPE:15m')).toHaveLength(2);
    expect(store.AppState.trading.currentCoin).toBe('BTC');
    expect(store.AppState.market.candles).toHaveLength(0);
  });

  it('paints a cached chart first, then repairs missing CVD without restarting the warm-up wait', async () => {
    const completed = { ...row(now - 4 * 3600000) };
    delete completed.cvdDelta;
    const cached = [row(now - 200 * 86400000), completed, row(now)];
    store.setCandleCacheEntry('BTC:4h', cached);
    store.AppState.market.candles = cached;
    fetchChartCandles.mockResolvedValue(cached.map(c => ({ ...c, cvdDelta: 9 })));
    expect(await service.fetchCandles({ coin: 'BTC', timeframe: '4h' })).toBe(cached);
    expect(fetchChartCandles).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(0);
    expect(fetchChartCandles).toHaveBeenCalledOnce();
    expect(store.AppState.market.candles[1].cvdDelta).toBe(9);
    await vi.advanceTimersByTimeAsync(30000);
    expect(fetchChartCandles).toHaveBeenCalledOnce();
  });

  it('cancels a cached CVD upgrade when the selection changes before its callback', async () => {
    const cached = [row(now - 200 * 86400000), { ...row(now - 4 * 3600000), cvdDelta: null }, row(now)];
    store.setCandleCacheEntry('BTC:4h', cached);
    store.AppState.market.candles = cached;
    await service.fetchCandles({ coin: 'BTC', timeframe: '4h' });
    store.AppState.trading.currentCoin = 'ETH';
    await vi.advanceTimersByTimeAsync(0);
    expect(fetchChartCandles).not.toHaveBeenCalled();
  });
});
