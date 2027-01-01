import test from 'node:test';
import assert from 'node:assert/strict';
import { waitForHealthyBackend } from './backend-health.mjs';
const healthy = { status: 200, value: { status: 'ok', ready: true, market_websocket: true } };
test('health acceptance outwaits a cached transient failure', async () => {
  let now = 0;
  const result = await waitForHealthyBackend(async () => now < 11000
    ? { status: 200, value: { status: 'degraded' } } : healthy,
  { now: () => now, sleep: async ms => { now += ms; } });
  assert.deepEqual(result, healthy);
  assert.equal(now, 11000);
});
test('health acceptance still rejects persistent degradation', async () => {
  let now = 0;
  await assert.rejects(waitForHealthyBackend(async () => ({ status: 200, value: { status: 'degraded' } }),
    { timeoutMs: 12000, now: () => now, sleep: async ms => { now += ms; } }), /did not become healthy.*degraded/);
  assert.equal(now, 12000);
});
test('HTTP success alone cannot accept unready or disconnected health', async () => {
  let now = 0;
  await assert.rejects(waitForHealthyBackend(async () => ({ status: 200, value: { status: 'ok', ready: true, market_websocket: false } }),
    { timeoutMs: 2000, now: () => now, sleep: async ms => { now += ms; } }), /market_websocket/);
});
