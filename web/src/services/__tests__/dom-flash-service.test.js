import { describe, expect, it, vi } from 'vitest';
import { createDomFlashCalibrationService } from '../dom-flash-service.js';
import { DOM_FLASH_HOUR_MS as HOUR, getDomFlashThreshold } from '../../state/dom-flash.js';

function history(coin, now, size) {
  const end = Math.floor(now / HOUR) * HOUR;
  return Array.from({ length: 168 }, (_, i) => ({ s: coin, i: '1h',
    t: end - (168 - i) * HOUR, h: '10', l: '10', c: '10', n: 100, v: String(size * 10) }));
}

describe('DOM flash history loading', () => {
  it('shares BTC reads, deduplicates pending loads and refreshes only after the next hour', async () => {
    let now = 200 * HOUR + 1000;
    const market = {};
    const fetchCandles = vi.fn(async ({ coin }) => history(coin, now, coin === 'BTC' ? 10000 : 2000));
    const onUpdate = vi.fn();
    const service = createDomFlashCalibrationService({ market, fetchCandles, getNow: () => now, onUpdate });
    await Promise.all([service.refresh('xyz:NVDA'), service.refresh('xyz:NVDA'), service.refresh('SOL')]);
    expect(fetchCandles.mock.calls.map(([req]) => req.coin)).toEqual(['BTC', 'xyz:NVDA', 'SOL']);
    expect(fetchCandles).toHaveBeenCalledWith({ coin: 'xyz:NVDA', dex: 'xyz', interval: '1h',
      startTime: 32 * HOUR, endTime: 200 * HOUR - 1, urgency: 'prefetch', background: true });
    expect(getDomFlashThreshold(market, 'xyz:NVDA', now)).toBe(20000);
    expect(onUpdate).toHaveBeenCalledTimes(3);
    await service.refresh('xyz:NVDA');
    expect(fetchCandles).toHaveBeenCalledTimes(3);
    now = 201 * HOUR;
    await service.refresh('xyz:NVDA');
    expect(fetchCandles).toHaveBeenCalledTimes(5);
  });

  it('keeps prior calibration through failures, backs off and recovers', async () => {
    let now = 200 * HOUR + 1000;
    const market = {};
    const fetchCandles = vi.fn(async ({ coin }) => history(coin, now, coin === 'BTC' ? 10000 : 1000));
    const service = createDomFlashCalibrationService({ market, fetchCandles, getNow: () => now });
    await service.refresh('SOL');
    now = 201 * HOUR;
    fetchCandles.mockImplementation(() => { throw Error('temporary failure'); });
    await service.refresh('SOL');
    expect(getDomFlashThreshold(market, 'SOL', now)).toBe(10000);
    await service.refresh('SOL');
    expect(fetchCandles).toHaveBeenCalledTimes(4);
    now += 60000;
    fetchCandles.mockImplementation(async ({ coin }) => history(coin, now, coin === 'BTC' ? 10000 : 2000));
    await service.refresh('SOL');
    expect(getDomFlashThreshold(market, 'SOL', now)).toBe(20000);
  });

  it('falls back for insufficient history and never requests an empty ticker', async () => {
    const now = 200 * HOUR;
    const market = {};
    const fetchCandles = vi.fn(async ({ coin }) => history(coin, now, 1000).slice(0, 2));
    const service = createDomFlashCalibrationService({ market, fetchCandles, getNow: () => now });
    await service.refresh('');
    expect(fetchCandles).not.toHaveBeenCalled();
    await service.refresh('NEW');
    expect(getDomFlashThreshold(market, 'NEW', now)).toBe(100000);
    expect(market.domFlashBaselines.size).toBe(0);
  });
});
