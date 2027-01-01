import { describe, expect, it, vi } from 'vitest';
import {
  createCvdAlertMonitor,
  mergeClosedCvdReadings,
  CROSS_THRESHOLD,
  REARM_THRESHOLD,
} from '../cvd-alert-monitor.js';

describe('monitor request ownership', () => {
  it('drops late readings and alerts when leadership stops during a scan', async () => {
    let finish;
    const fetchReadings = vi.fn().mockResolvedValueOnce({readings:[{coin:'BTC',barTime:1,value:0}]})
      .mockImplementationOnce(() => new Promise(resolve => {finish=resolve;}));
    const onAlert=vi.fn(),onReadings=vi.fn();
    const monitor=createCvdAlertMonitor({getMoverCoins:()=>['BTC'],getIsConnected:()=>true,fetchReadings,onAlert,onReadings,isMuted:()=>false});
    await monitor.checkMovers();onReadings.mockClear();
    const old=monitor.checkMovers();monitor.stop();
    finish({readings:[{coin:'BTC',barTime:2,value:1}]});await old;
    expect(onAlert).not.toHaveBeenCalled();expect(onReadings).not.toHaveBeenCalled();
  });

  it('cannot rearm or replay alerts from an older closed bar', async () => {
    const fetchReadings=vi.fn()
      .mockResolvedValueOnce({readings:[{coin:'BTC',barTime:10,value:0}]})
      .mockResolvedValueOnce({readings:[{coin:'BTC',barTime:12,value:1}]})
      .mockResolvedValueOnce({readings:[{coin:'BTC',barTime:11,value:0}]})
      .mockResolvedValueOnce({readings:[{coin:'BTC',barTime:13,value:1}]});
    const onAlert=vi.fn();
    const monitor=createCvdAlertMonitor({getMoverCoins:()=>['BTC'],getIsConnected:()=>true,fetchReadings,onAlert,isMuted:()=>false});
    for(let i=0;i<4;i++)await monitor.checkMovers();
    expect(onAlert).toHaveBeenCalledTimes(1);
  });
});

describe('mergeClosedCvdReadings', () => {
  const versioned = (overrides = {}) => ({ coin: 'BTC', barTime: 3600, value: 0.4,
    finalized: true, sourceRevision: 42, deltaMethod: 'directional-ohlcv',
    resultId: 'a'.repeat(64), computedAtMs: 1000, weeklyCvd: { currentCvd: 20 }, ...overrides });

  it('accepts dependent enrichment repairs with the same 1h revision and closed bar', () => {
    const cache = new Map();
    mergeClosedCvdReadings(cache, [versioned()]);
    const repaired = versioned({ value: -0.6, deltaMethod: 'composite-ohlcv',
      resultId: 'b'.repeat(64), computedAtMs: 2000, weeklyCvd: { currentCvd: -50 } });
    const { coin: _coin, ...expected } = repaired;
    expect(mergeClosedCvdReadings(cache, [repaired])).toBe(1);
    expect(cache.get('BTC')).toMatchObject(expected);
    // Delayed earlier computation, older source revision, and legacy downgrade
    // must each leave the corrected value and weekly delta intact.
    expect(mergeClosedCvdReadings(cache, [versioned(),
      versioned({ sourceRevision: 41, computedAtMs: 3000 }),
      { coin: 'BTC', barTime: 3600, value: 0.9, sourceRevision: 43, finalized: true },
    ])).toBe(0);
    expect(cache.get('BTC')).toMatchObject(expected);
  });

  it('advances the unchanged-result watermark before rejecting a delayed different result', () => {
    const cache = new Map();
    mergeClosedCvdReadings(cache, [versioned()]);
    expect(mergeClosedCvdReadings(cache, [versioned({ computedAtMs: 3000 })])).toBe(0);
    expect(cache.get('BTC').computedAtMs).toBe(3000);
    expect(mergeClosedCvdReadings(cache, [versioned({ value: -0.6,
      resultId: 'b'.repeat(64), computedAtMs: 2000 })])).toBe(0);
    expect(cache.get('BTC').value).toBe(0.4);
    // An ambiguous equal-millisecond correction waits for the next poll.
    expect(mergeClosedCvdReadings(cache, [versioned({ value: -0.6,
      resultId: 'b'.repeat(64), computedAtMs: 3000 })])).toBe(0);
    expect(mergeClosedCvdReadings(cache, [versioned({ value: -0.6,
      resultId: 'b'.repeat(64), computedAtMs: 3001 })])).toBe(1);
  });

  it.each([{ resultId: 'invalid' }, { computedAtMs: 0 }, { computedAtMs: 1.5 },
    { resultId: undefined }, { computedAtMs: undefined }, { value: 1.01 }, { value: -1.01 }])(
    'rejects malformed result provenance or out-of-range normalized values (%s)', (overrides) => {
      const cache = new Map();
      expect(mergeClosedCvdReadings(cache, [versioned(overrides)])).toBe(0);
      expect(cache.size).toBe(0);
    });
  it('retains the last confirmed bar while the next closed bar awaits verification', () => {
    const cache = new Map([['BTC', { barTime: 3600, value: 0.42, finalized: true }]]);
    expect(mergeClosedCvdReadings(cache, [
      { coin: 'BTC', barTime: 7200, value: -0.8, finalized: false },
      { coin: 'ETH', barTime: 7200, value: 0.6, finalized: false },
    ])).toBe(0);
    expect(cache.get('BTC')).toMatchObject({ barTime: 3600, value: 0.42, finalized: true });
    expect(cache.has('ETH')).toBe(false);
    expect(mergeClosedCvdReadings(cache, [{ coin: 'BTC', barTime: 7200, value: -0.8, finalized: true }])).toBe(1);
    expect(cache.get('BTC')).toMatchObject({ barTime: 7200, value: -0.8, finalized: true });
  });

  it('keeps closed-bar values immutable and rejects out-of-order readings', () => {
    const cache = new Map([['HYPE', { barTime: 3600, value: 0.51 }]]);
    const updates = mergeClosedCvdReadings(cache, [
      { coin: 'HYPE', barTime: 3600, value: 0 },
      { coin: 'HYPE', barTime: 1800, value: -0.4 },
      { coin: 'HYPE', barTime: 7200, value: 0 },
      { coin: 'ETH', barTime: 7200, value: null },
    ]);

    expect(updates).toBe(1);
    expect(cache.get('HYPE')).toEqual(expect.objectContaining({ barTime: 7200, value: 0, receivedAtMs: expect.any(Number) }));
    expect(cache.has('ETH')).toBe(false);
  });

  it('adds late weekly provenance without repainting the finalized oscillator', () => {
    const cache = new Map([['BTC', { barTime: 3600, value: 0.4, finalized: true, weeklyCvd: null }]]);
    const weeklyCvd = { weekStartMs: 100, currentCvd: 20, previousCvd: -10 };
    expect(mergeClosedCvdReadings(cache, [{ coin: 'BTC', barTime: 3600, value: -0.9,
      finalized: true, weeklyCvd }])).toBe(1);
    expect(cache.get('BTC')).toMatchObject({ value: 0.4, weeklyCvd });
  });

  it('replaces a corrected closed bar and weekly delta only for a newer source revision', () => {
    const oldWeekly = { currentCvd: 20 };
    const fixedWeekly = { currentCvd: -40 };
    const cache = new Map([['BTC', { barTime: 3600, value: 0.4, finalized: true,
      sourceRevision: 7, weeklyCvd: oldWeekly }]]);
    expect(mergeClosedCvdReadings(cache, [{ coin: 'BTC', barTime: 3600, value: -0.8,
      finalized: true, sourceRevision: 8, weeklyCvd: fixedWeekly }])).toBe(1);
    expect(cache.get('BTC')).toMatchObject({ value: -0.8, sourceRevision: 8, weeklyCvd: fixedWeekly });
    expect(mergeClosedCvdReadings(cache, [{ coin: 'BTC', barTime: 3600, value: 0.9,
      finalized: true, sourceRevision: 7, weeklyCvd: oldWeekly }])).toBe(0);
    expect(cache.get('BTC')).toMatchObject({ value: -0.8, sourceRevision: 8, weeklyCvd: fixedWeekly });
    expect(mergeClosedCvdReadings(cache, [{ coin: 'BTC', barTime: 3600, value: 0.9,
      finalized: true, sourceRevision: 8, weeklyCvd: oldWeekly }])).toBe(0);
  });
});

// Harness driving the monitor with a scripted oscillator value. Each tick()
// advances the last-bar time (so the skip-recompute guard doesn't block);
// sameBar() reuses the current bar time.
function makeHarness() {
  let coins = ['BTC'];
  let value = 0;
  let barTime = 1000;
  let muted = false;
  let connected = true;
  const alerts = [];
  const fetchSpy = vi.fn(async (requested) => ({
    readings: requested.map((coin) => ({ coin, barTime, value })),
  }));

  const monitor = createCvdAlertMonitor({
    getMoverCoins: () => coins,
    fetchReadings: fetchSpy,
    onAlert: (alert) => alerts.push(alert),
    isMuted: () => muted,
    getIsConnected: () => connected,
  });

  return {
    monitor,
    alerts,
    fetchSpy,
    setCoins(next) { coins = next; },
    setMuted(next) { muted = next; },
    setConnected(next) { connected = next; },
    async tick(v) { value = v; barTime += 1000; await monitor.checkMovers(); },
    async sameBar(v) { value = v; await monitor.checkMovers(); },
  };
}

describe('cvd alert monitor', () => {
  it('updates corrected scanner results without rearming or replaying a same-bar alert', async () => {
    const cache = new Map(), alerts = [];
    const readings = [
      { barTime: 1000, value: 0.4, resultId: 'a'.repeat(64), computedAtMs: 1000 },
      { barTime: 2000, value: 0.99, resultId: 'b'.repeat(64), computedAtMs: 2000 },
      { barTime: 2000, value: 0, resultId: 'c'.repeat(64), computedAtMs: 3000 },
      { barTime: 3000, value: 0.99, resultId: 'd'.repeat(64), computedAtMs: 4000 },
    ];
    const monitor = createCvdAlertMonitor({ getMoverCoins: () => ['BTC'], getIsConnected: () => true,
      fetchReadings: async () => ({ readings: [{ coin: 'BTC', finalized: true, sourceRevision: 42, ...readings.shift() }] }),
      onReadings: values => mergeClosedCvdReadings(cache, values), onAlert: a => alerts.push(a), isMuted: () => false });
    await monitor.checkMovers(); await monitor.checkMovers(); await monitor.checkMovers();
    expect(cache.get('BTC').value).toBe(0);
    await monitor.checkMovers();
    expect(alerts).toEqual([{ coin: 'BTC', direction: 'up', value: 0.99 }]);
  });

  it('does not let an invalid normalized value consume a bar or emit an alert', async () => {
    const h = makeHarness();
    await h.tick(0.4);
    await h.tick(2);
    expect(h.alerts).toHaveLength(0);
    await h.sameBar(0.99);
    expect(h.alerts).toHaveLength(1);
  });
  it('uses one backend read-model request for the monitored set', async () => {
    const alerts = [];
    let barTime = 1000;
    let value = 0.5;
    const fetchReadings = vi.fn(async (coins) => ({
      readings: coins.map((coin) => ({ coin, barTime, value })),
    }));
    const monitor = createCvdAlertMonitor({
      getMoverCoins: () => ['BTC', 'ETH', 'BTC'],
      fetchReadings,
      onAlert: (alert) => alerts.push(alert),
      isMuted: () => false,
      getIsConnected: () => true,
    });

    await monitor.checkMovers();
    expect(fetchReadings).toHaveBeenCalledTimes(1);
    expect(fetchReadings.mock.calls[0][0]).toEqual(['BTC', 'ETH']);

    barTime += 3600;
    value = 0.99;
    await monitor.checkMovers();
    expect(fetchReadings).toHaveBeenCalledTimes(2);
    expect(alerts).toEqual([
      { coin: 'BTC', direction: 'up', value: 0.99 },
      { coin: 'ETH', direction: 'up', value: 0.99 },
    ]);
  });

  it('scans more than 40 monitored coins in ordered sequential batches', async () => {
    const coins = Array.from({ length: 45 }, (_, index) => `COIN${index}`);
    let barTime = 1000;
    let value = 0.5;
    let activeRequests = 0;
    let maxActiveRequests = 0;
    const alerts = [];
    const fetchReadings = vi.fn(async (requested) => {
      activeRequests += 1;
      maxActiveRequests = Math.max(maxActiveRequests, activeRequests);
      await Promise.resolve();
      activeRequests -= 1;
      return { readings: requested.map((coin) => ({ coin, barTime, value })) };
    });
    const monitor = createCvdAlertMonitor({
      getMoverCoins: () => coins,
      fetchReadings,
      onAlert: (alert) => alerts.push(alert),
      isMuted: () => false,
      getIsConnected: () => true,
    });

    await monitor.checkMovers();
    expect(fetchReadings.mock.calls.map(([batch]) => batch.length)).toEqual([40, 5]);
    expect(fetchReadings.mock.calls[0][0]).toEqual(coins.slice(0, 40));
    expect(fetchReadings.mock.calls[1][0]).toEqual(coins.slice(40));
    expect(maxActiveRequests).toBe(1);

    barTime += 3600;
    value = 0.99;
    await monitor.checkMovers();
    expect(fetchReadings.mock.calls.map(([batch]) => batch.length)).toEqual([40, 5, 40, 5]);
    expect(alerts.map((alert) => alert.coin)).toEqual(coins);
  });

  it('reuses an in-flight scan and permits a fresh scan after it settles', async () => {
    let resolveFirst;
    const fetchReadings = vi.fn(() => new Promise((resolve) => {
      resolveFirst = resolve;
    }));
    const monitor = createCvdAlertMonitor({
      getMoverCoins: () => ['BTC'],
      fetchReadings,
      getIsConnected: () => true,
    });

    const first = monitor.checkMovers();
    const overlapping = monitor.checkMovers();
    expect(fetchReadings).toHaveBeenCalledTimes(1);

    resolveFirst({ readings: [{ coin: 'BTC', barTime: 1000, value: 0.5 }] });
    await Promise.all([first, overlapping]);

    fetchReadings.mockResolvedValueOnce({ readings: [{ coin: 'BTC', barTime: 2000, value: 0.6 }] });
    await monitor.checkMovers();
    expect(fetchReadings).toHaveBeenCalledTimes(2);
  });

  it('clears the in-flight guard after a failed scan so the next tick can retry', async () => {
    const fetchReadings = vi.fn()
      .mockRejectedValueOnce(new Error('temporary failure'))
      .mockResolvedValueOnce({ readings: [{ coin: 'BTC', barTime: 1000, value: 0.5 }] });
    const monitor = createCvdAlertMonitor({
      getMoverCoins: () => ['BTC'],
      fetchReadings,
      getIsConnected: () => true,
    });

    await expect(monitor.checkMovers()).rejects.toThrow('temporary failure');
    await expect(monitor.checkMovers()).resolves.toBeUndefined();
    expect(fetchReadings).toHaveBeenCalledTimes(2);
  });

  it('exports the canonical ±0.98 cross and ±0.50 re-arm thresholds', () => {
    expect(CROSS_THRESHOLD).toBe(0.98);
    expect(REARM_THRESHOLD).toBe(0.5);
  });

  it('strictly respects the +0.98 crossing boundary without early trigger at 0.90 or 0.95', async () => {
    const h = makeHarness();
    await h.tick(0.5);   // baseline
    expect(h.alerts).toHaveLength(0);

    await h.tick(0.90);  // old mistaken threshold: must NOT fire
    expect(h.alerts).toHaveLength(0);

    await h.tick(0.95);  // must NOT fire
    expect(h.alerts).toHaveLength(0);

    await h.tick(0.979); // just below boundary: must NOT fire
    expect(h.alerts).toHaveLength(0);

    await h.tick(0.98);  // exactly hits boundary: fires
    expect(h.alerts).toEqual([{ coin: 'BTC', direction: 'up', value: 0.98 }]);
  });

  it('strictly respects the -0.98 crossing boundary without early trigger at -0.90 or -0.95', async () => {
    const h = makeHarness();
    await h.tick(-0.5);   // baseline
    expect(h.alerts).toHaveLength(0);

    await h.tick(-0.90);  // old mistaken threshold: must NOT fire
    expect(h.alerts).toHaveLength(0);

    await h.tick(-0.95);  // must NOT fire
    expect(h.alerts).toHaveLength(0);

    await h.tick(-0.979); // just above boundary: must NOT fire
    expect(h.alerts).toHaveLength(0);

    await h.tick(-0.98);  // exactly hits boundary: fires
    expect(h.alerts).toEqual([{ coin: 'BTC', direction: 'down', value: -0.98 }]);
  });

  it('fires once on an up-cross at +0.98 and not again while it stays above', async () => {
    const h = makeHarness();
    await h.tick(0.5);   // first finite reading → baseline only
    expect(h.alerts).toHaveLength(0);

    await h.tick(0.99);  // crosses +0.98
    expect(h.alerts).toEqual([{ coin: 'BTC', direction: 'up', value: 0.99 }]);

    await h.tick(0.995); // still above → no re-fire
    expect(h.alerts).toHaveLength(1);
  });

  it('re-arms only after pulling back inside +0.50, then fires again', async () => {
    const h = makeHarness();
    await h.tick(0.5);
    await h.tick(0.99);
    expect(h.alerts).toHaveLength(1);

    await h.tick(0.7);   // inside hysteresis band but not re-armed yet
    await h.tick(0.99);
    expect(h.alerts).toHaveLength(1); // no re-arm above 0.50, so no new fire

    await h.tick(0.3);   // drops below 0.50 → re-arms
    await h.tick(0.99);
    expect(h.alerts).toHaveLength(2);
  });

  it('handles the -0.98 down-cross symmetrically', async () => {
    const h = makeHarness();
    await h.tick(-0.5);
    await h.tick(-0.99);
    expect(h.alerts).toEqual([{ coin: 'BTC', direction: 'down', value: -0.99 }]);

    await h.tick(-0.995);
    expect(h.alerts).toHaveLength(1);

    await h.tick(-0.3);  // re-arm
    await h.tick(-0.99);
    expect(h.alerts).toHaveLength(2);
  });

  it('does not fire for a coin already beyond ±0.98 on first observation', async () => {
    const h = makeHarness();
    await h.tick(0.99);  // first ever reading is already extreme → baseline, no fire
    expect(h.alerts).toHaveLength(0);

    await h.tick(0.995);
    expect(h.alerts).toHaveLength(0);

    await h.tick(0.3);   // re-enters band → re-arms
    await h.tick(0.99);  // genuine cross observed while watching
    expect(h.alerts).toHaveLength(1);
  });

  it('prunes state for coins that drop off the mover list', async () => {
    const h = makeHarness();
    await h.tick(0.5);   // BTC baseline armed

    h.setCoins([]);      // BTC leaves the list
    await h.tick(0.99);  // BTC pruned, not processed
    expect(h.alerts).toHaveLength(0);

    h.setCoins(['BTC']); // re-appears; first reading is already extreme
    await h.tick(0.99);  // fresh baseline suppresses the fire (proves prune reset state)
    expect(h.alerts).toHaveLength(0);
  });

  it('does not reapply a reading when the confirmed bar has not advanced', async () => {
    const h = makeHarness();
    await h.tick(0.5);

    await h.sameBar(0.99); // same confirmed bar → ignored despite a changed value
    expect(h.alerts).toHaveLength(0);

    await h.tick(0.99); // the same value on the next confirmed bar is a crossing
    expect(h.alerts).toHaveLength(1);
  });

  it('advances crossing state while muted but suppresses the alert (no replay on unmute)', async () => {
    const h = makeHarness();
    h.setMuted(true);
    await h.tick(0.5);
    await h.tick(0.99);  // crosses while muted → state advances, no alert
    expect(h.alerts).toHaveLength(0);

    h.setMuted(false);
    await h.tick(0.995); // already disarmed during mute → no replay
    expect(h.alerts).toHaveLength(0);

    await h.tick(0.3);   // re-arm
    await h.tick(0.99);  // fresh cross while unmuted → fires
    expect(h.alerts).toHaveLength(1);
  });

  it('does nothing while disconnected', async () => {
    const h = makeHarness();
    h.setConnected(false);
    await h.tick(0.99);
    expect(h.fetchSpy).not.toHaveBeenCalled();
    expect(h.alerts).toHaveLength(0);
  });
});
