import test from 'node:test';
import assert from 'node:assert/strict';
import { compareClosedHistory } from './chart-history-smoke.mjs';

const row = (t, extra = {}) => ({ t, o: '10', h: '12', l: '9', c: '11', v: '2', n: 20, ...extra });
test('exchange comparison detects missing traded buckets and stale completed OHLCV', () => {
  const result = compareClosedHistory([row(1000, { c: '10', v: '1', n: 10 })], [row(1000), row(2000)], {
    startTime: 1000, throughTime: 3000, width: 1000,
  });
  assert.equal(result.compared, 2);
  assert.deepEqual(result.differences.map(d => d.field || 'missing'), ['c', 'v', 'n', 'missing']);
});
test('exchange comparison excludes the extra leading bucket and unclosed tail', () => {
  const result = compareClosedHistory([row(2000)], [row(1000), row(2000), row(3000)], {
    startTime: 1500, throughTime: 3500, width: 1000,
  });
  assert.equal(result.compared, 1);
  assert.deepEqual(result.differences, []);
});
