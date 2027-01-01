import { expect, it } from 'vitest';
import { createSeriesSyncController } from '../lightweight-chart-series.js';

it.each([true, false])('keeps native rows and fractional history aligned when projection comes first: %s', projectionFirst => {
  let native = [], meta = null, signature = '', range = { from: 0.25, to: 1.75 };
  const series = {
    setData: rows => { native = rows.slice(); },
    update: row => {
      const index = native.findIndex(item => item.time === row.time);
      if (index < 0) native.push(row); else native[index] = row;
    },
  };
  const controller = createSeriesSyncController({
    getCandleSeries: () => series,
    getLastSeriesMeta: () => meta, setLastSeriesMeta: value => { meta = value; },
    getLastDataSignature: () => signature, setLastDataSignature: value => { signature = value; },
    applyThemeIfNeeded() {},
    getTimeScale: () => ({ getVisibleLogicalRange: () => range, setVisibleLogicalRange: value => { range = value; } }),
  });
  const row = t => ({ t, o: '100', h: '110', l: '90', c: '101', v: '1' });
  let canonical = [row(1700000000), row(1700000060)];
  controller.syncSeries({ candles: canonical, coin: 'BTC', timeframe: '1m' });
  for (let i = 2; i < 5; i++) {
    const next = row(1700000000 + i * 60);
    const project = () => controller.updateSeries({ candle: next, candles: canonical, coin: 'BTC', timeframe: '1m', updateKind: 'projection', preserveCanonicalMeta: true });
    if (projectionFirst) project();
    canonical = [canonical[1], next];
    controller.updateSeries({ candle: next, candles: canonical, coin: 'BTC', timeframe: '1m' });
    if (!projectionFirst) project();
    expect(native.map(item => item.time)).toEqual(canonical.map(item => item.t));
  }
  expect(range).toEqual({ from: -2.75, to: -1.25 });
  expect(controller.getDebugState().headEvictionSetDataCount).toBe(3);
});
