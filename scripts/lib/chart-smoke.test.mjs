import assert from 'node:assert/strict';
import { test } from 'node:test';
import { isRecoverableUpstreamFailure, resizePreservesTimeWindow, sameIndicatorInputs } from './chart-smoke.mjs';

test('gateway deadlines use the recovery gate while application and static failures remain fatal', () => {
  assert.equal(isRecoverableUpstreamFailure({ url: 'http://127.0.0.1:5002/api/chart-candles', status: 504 }), true);
  assert.equal(isRecoverableUpstreamFailure({ url: 'http://127.0.0.1:5002/api/hl', status: 502 }), true);
  assert.equal(isRecoverableUpstreamFailure({ url: 'http://127.0.0.1:5002/api/chart-candles', status: 500 }), false);
  assert.equal(isRecoverableUpstreamFailure({ url: 'http://127.0.0.1:5002/dist/main.js', status: 504 }), false);
  assert.equal(isRecoverableUpstreamFailure({ url: 'http://127.0.0.1:5002/api/preferences', status: 504 }), false);
});

const baseline = {
  timeframe: '2h', exchangeCandleCount: 5587,
  firstExchangeCandle: { t: 1751025600000 }, lastExchangeCandle: { t: 1791244800000 },
  visibleTimeRange: { from: 1774836000, to: 1791244800 },
  visibleLogicalRange: { from: 3307, to: 5591 },
};

test('zoom invariance retries authoritative input changes, never derived-only changes', () => {
  const before = { candleSnapshotRevision: 1, indicatorSource: { signature: 'closed-1' }, rvwapIndicatorSource: { signature: 'source-1' }, rvwapSource: { loadedAt: 100, status: 'ready' }, indicators: { manualAnchoredVwap: { dataSetCount: 1 } } };
  assert.equal(sameIndicatorInputs(before, { ...before, indicators: { manualAnchoredVwap: { dataSetCount: 2 } } }), true);
  assert.equal(sameIndicatorInputs(before, { ...before, candleSnapshotRevision: 2 }), false);
  assert.equal(sameIndicatorInputs(before, { ...before, indicatorSource: { signature: 'closed-2' } }), false);
  assert.equal(sameIndicatorInputs(before, { ...before, rvwapSource: { loadedAt: 101, status: 'ready' } }), false);
});
const rounded = {
  ...baseline,
  visibleTimeRange: { ...baseline.visibleTimeRange, from: 1774828800 },
  visibleLogicalRange: { ...baseline.visibleLogicalRange, from: 3306.9999999999995 },
};

test('resize accepts the observed integer-boundary rounding without viewport movement', () => {
  assert.equal(resizePreservesTimeWindow(baseline, baseline), true);
  assert.equal(resizePreservesTimeWindow(baseline, rounded), true);
  const prepend = { ...baseline, exchangeCandleCount: 5592, firstExchangeCandle: { t: 1750989600000 },
    visibleLogicalRange: { from: 3312, to: 5596 } };
  assert.equal(resizePreservesTimeWindow(baseline, prepend), true);
});

test('resize still rejects actual pan, zoom, changed history and unexplained time jumps', () => {
  for (const after of [
    { ...rounded, visibleLogicalRange: { from: 3306.9, to: 5591 } },
    { ...rounded, visibleLogicalRange: baseline.visibleLogicalRange },
    { ...rounded, visibleLogicalRange: { from: 3306, to: 5591 } },
    { ...rounded, visibleTimeRange: { from: 1774821600, to: 1791244800 } },
    { ...rounded, firstExchangeCandle: { t: 1750989600000 } },
    { ...rounded, timeframe: '4h' },
    { ...baseline, visibleLogicalRange: { from: 3307, to: 5589 } },
    null,
  ]) assert.equal(resizePreservesTimeWindow(baseline, after), false);
});
