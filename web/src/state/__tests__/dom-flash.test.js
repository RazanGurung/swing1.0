import { describe, expect, it } from 'vitest';
import { DOM_FLASH_HOUR_MS as HOUR, DOM_FLASH_MAX_BASELINE_AGE_MS,
  domFlashIntensity, estimateDomExecutionSize, getDomFlashThreshold } from '../dom-flash.js';

const now = 200 * HOUR + 30000;
function candles(coin, size = 100, count = 168) {
  return Array.from({ length: count }, (_, i) => ({ s: coin, i: '1h',
    t: (200 - count + i) * HOUR, h: '10', l: '10', c: '10',
    v: String(size * 100 / 10), n: 100 }));
}

describe('DOM historical flash calibration', () => {
  it('uses the median hourly mean, excluding live, old, invalid and other-market candles', () => {
    const history = candles('SOL');
    history[0].v = '100000000'; // one extreme hour must not set the baseline
    const extra = [
      { ...history[1], t: 200 * HOUR, v: '100000000' }, // still open
      { ...history[1], t: 31 * HOUR }, // outside seven days
      { ...history[1], s: 'ETH', t: 190 * HOUR, v: '100000000' },
      { ...history[1], n: 0, t: 190 * HOUR },
      { ...history[1], h: 'NaN', t: 190 * HOUR },
      { ...history[1], i: '4h', t: 190 * HOUR },
    ];
    expect(estimateDomExecutionSize([...history, ...extra], 'SOL', now))
      .toEqual({ typical: 100, hours: 168, trades: 16800, asOf: 200 * HOUR });
  });

  it('deduplicates hourly snapshots and averages the middle pair for an even sample', () => {
    const history = candles('ETH', 100, 24);
    for (let i = 12; i < 24; i++) history[i].v = '2000';
    expect(estimateDomExecutionSize([...history, ...history], 'ETH', now).typical).toBe(150);
    expect(estimateDomExecutionSize([...history, ...history], 'ETH', now).hours).toBe(24);
  });

  it('requires 24 active hours and 1000 executions; empty hours do not count', () => {
    expect(estimateDomExecutionSize(candles('SOL', 100, 23), 'SOL', now)).toBeNull();
    expect(estimateDomExecutionSize(candles('SOL', 100, 24).map(c => ({ ...c, n: 10 })), 'SOL', now)).toBeNull();
    expect(estimateDomExecutionSize(null, 'SOL', now)).toBeNull();
  });

  it('anchors BTC, scales other markets, floors quiet markets and keeps qualified books distinct', () => {
    const market = { domFlashBaselines: new Map([
      ['BTC', { typical: 10000, asOf: 200 * HOUR }],
      ['ETH', { typical: 8000, asOf: 200 * HOUR }],
      ['xyz:ETH', { typical: 200, asOf: 200 * HOUR }],
      ['DUST', { typical: 1, asOf: 200 * HOUR }],
    ]) };
    expect(getDomFlashThreshold(market, 'BTC', now)).toBe(100000);
    expect(getDomFlashThreshold(market, 'ETH', now)).toBe(80000);
    expect(getDomFlashThreshold(market, 'xyz:ETH', now)).toBe(2000);
    expect(getDomFlashThreshold(market, 'DUST', now)).toBe(1000);
    expect(domFlashIntensity(20000, 80000)).toBe(domFlashIntensity(500, 2000));
    expect(domFlashIntensity(100000)).toBe(1);
    expect(domFlashIntensity(0)).toBe(0.08);
  });

  it('falls back to $100k for missing, invalid, future or stale history', () => {
    expect(getDomFlashThreshold({}, 'SOL', now)).toBe(100000);
    const market = { domFlashBaselines: new Map([
      ['BTC', { typical: 10000, asOf: now }],
      ['SOL', { typical: 100, asOf: now - DOM_FLASH_MAX_BASELINE_AGE_MS }],
    ]) };
    expect(getDomFlashThreshold(market, 'SOL', now)).toBe(100000);
    market.domFlashBaselines.set('SOL', { typical: 100, asOf: now + 1 });
    expect(getDomFlashThreshold(market, 'SOL', now)).toBe(100000);
    market.domFlashBaselines.set('SOL', { typical: Infinity, asOf: now });
    expect(getDomFlashThreshold(market, 'SOL', now)).toBe(100000);
    expect(getDomFlashThreshold(market, 'BTC', now)).toBe(100000);
  });
});
