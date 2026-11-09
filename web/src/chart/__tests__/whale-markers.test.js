/** @vitest-environment jsdom */
import { describe, expect, it, vi } from 'vitest';

import {
  formatNotionalCompact,
  getWhaleRadius,
  normalizeTimestamp,
  computeWhaleMarkers,
  createWhaleMarkersOverlay,
  projectMarkersToDisplay,
  MEGA_WHALE_USD,
  MAJOR_WHALE_USD,
  WHALE_GRADES,
} from '../whale-markers.js';

describe('formatNotionalCompact', () => {
  it('formats USD values into clean compact string labels', () => {
    expect(formatNotionalCompact(0)).toBe('$0');
    expect(formatNotionalCompact(500)).toBe('$500');
    expect(formatNotionalCompact(100000)).toBe('$100k');
    expect(formatNotionalCompact(250000)).toBe('$250k');
    expect(formatNotionalCompact(1000000)).toBe('$1.0M');
    expect(formatNotionalCompact(1250000)).toBe('$1.3M');
    expect(formatNotionalCompact(10500000)).toBe('$11M');
  });
});

describe('normalizeTimestamp', () => {
  it('converts millisecond timestamps to unix seconds', () => {
    expect(normalizeTimestamp(1700000000000)).toBe(1700000000);
    expect(normalizeTimestamp(1700000000)).toBe(1700000000);
    expect(normalizeTimestamp(0)).toBe(0);
  });
});

describe('getWhaleRadius', () => {
  it('scales circle radii logarithmically with trade notional', () => {
    const r100k = getWhaleRadius(100000, 100000);
    const r250k = getWhaleRadius(250000, 100000);
    const r500k = getWhaleRadius(500000, 100000);
    const r1m = getWhaleRadius(1000000, 100000);
    const r5m = getWhaleRadius(5000000, 100000);

    expect(r100k).toBeGreaterThanOrEqual(3.5);
    expect(r250k).toBeGreaterThan(r100k);
    expect(r500k).toBeGreaterThan(r250k);
    expect(r1m).toBeGreaterThan(r500k);
    expect(r5m).toBeGreaterThanOrEqual(r1m);
    expect(r5m).toBeLessThanOrEqual(14);
  });
});

describe('computeWhaleMarkers', () => {
  it('computes historical whale markers using HLC3 typical price and USD notional', () => {
    const candles = [
      // 1. Below minNotional ($90k) -> ignored
      { t: 1700000000, o: 90000, h: 91000, l: 89000, c: 90000, v: 1.0, cvdDelta: 0.5 },
      // 2. Regular whale ($180k) -> buyer-dominant by cvdDelta
      { t: 1700000060, o: 90000, h: 91000, l: 89000, c: 90000, v: 2.0, cvdDelta: 1.0 },
      // 3. Major whale ($360k) -> seller-dominant by cvdDelta
      { t: 1700000120, o: 90000, h: 92000, l: 89000, c: 90000, v: 4.0, cvdDelta: -2.0 },
      // 4. Mega whale ($1.35M) -> buyer-dominant
      { t: 1700000180, o: 90000, h: 93000, l: 89000, c: 90000, v: 15.0, cvdDelta: 8.0 },
    ];

    const markers = computeWhaleMarkers(candles, { minNotional: 100000, clusterRadius: 0 });
    expect(markers).toHaveLength(3);

    // Marker 1 ($180k)
    expect(markers[0].time).toBe(1700000060);
    expect(markers[0].price).toBeCloseTo((91000 + 89000 + 90000) / 3);
    expect(markers[0].notional).toBe(180000);
    expect(markers[0].isBuy).toBe(true);
    expect(markers[0].isMajorWhale).toBe(false);
    expect(markers[0].isMegaWhale).toBe(false);

    // Marker 2 ($360k)
    expect(markers[1].time).toBe(1700000120);
    expect(markers[1].price).toBeCloseTo((92000 + 89000 + 90000) / 3);
    expect(markers[1].notional).toBe(360000);
    expect(markers[1].isBuy).toBe(false);
    expect(markers[1].isMajorWhale).toBe(true);
    expect(markers[1].isMegaWhale).toBe(false);

    // Marker 3 ($1.35M)
    expect(markers[2].time).toBe(1700000180);
    expect(markers[2].price).toBeCloseTo((93000 + 89000 + 90000) / 3);
    expect(markers[2].notional).toBe(1350000);
    expect(markers[2].isBuy).toBe(true);
    expect(markers[2].isMajorWhale).toBe(true);
    expect(markers[2].isMegaWhale).toBe(true);
  });

  it('falls back to close >= open when cvdDelta is unavailable', () => {
    const candles = [
      { t: 1700000000, o: 90000, h: 92000, l: 89000, c: 91000, v: 2.0 },
      { t: 1700000060, o: 91000, h: 91500, l: 89000, c: 89500, v: 2.0 },
    ];

    const markers = computeWhaleMarkers(candles, { minNotional: 100000, clusterRadius: 0 });
    expect(markers).toHaveLength(2);
    expect(markers[0].isBuy).toBe(true); // 91000 >= 90000
    expect(markers[1].isBuy).toBe(false); // 89500 < 91000
  });

  it('detects tape speed surges from trade count n at important swing levels', () => {
    // 10 baseline candles with normal tape speed (n = 40)
    const candles = [];
    for (let i = 0; i < 10; i++) {
      candles.push({
        t: 1700000000 + (i * 60),
        o: 100, h: 102, l: 98, c: 100,
        v: 1500, n: 40, // $150k turnover
      });
    }

    // Candle 10: high tape speed (n = 160 -> 4x baseline) and 1.8x+ RVOL at a new swing high
    candles.push({
      t: 1700000000 + (10 * 60),
      o: 100, h: 105, l: 99, c: 104,
      v: 2800, n: 160,
    });

    // Candle 11: ordinary bar with baseline volume and baseline tape speed (filtered out)
    candles.push({
      t: 1700000000 + (11 * 60),
      o: 104, h: 104.5, l: 103, c: 103.5,
      v: 1500, n: 40,
    });

    const markers = computeWhaleMarkers(candles, { minNotional: 100000 });
    const surgeMarker = markers.find((m) => m.time === 1700000000 + (10 * 60));
    expect(surgeMarker).toBeDefined();
    expect(surgeMarker.tapeSpeedRatio).toBeGreaterThanOrEqual(3.5);
    expect(['swing', 'breakout']).toContain(surgeMarker.levelType);

    const ordinaryMarker = markers.find((m) => m.time === 1700000000 + (11 * 60));
    expect(ordinaryMarker).toBeUndefined();
  });

  it('requires 1.8x relative volume for tape speed and trade size Grade 1 signals', () => {
    const baseline = Array.from({ length: 20 }, (_, i) => ({
      t: 1700000000 + i * 60,
      o: 100, h: 102, l: 98, c: 100,
      v: i % 2 === 0 ? 200 : 1800,
      n: 50,
    }));
    const markerTime = 1700000000 + 20 * 60;

    for (const tradeCount of [120, 30]) {
      const candidate = (volume) => ({
        t: markerTime,
        o: 100, h: 105, l: 99, c: 100,
        v: volume,
        n: tradeCount,
      });
      const below = computeWhaleMarkers([...baseline, candidate(1700)], { clusterRadius: 0 });
      const above = computeWhaleMarkers([...baseline, candidate(1900)], { clusterRadius: 0 });

      expect(below.find((marker) => marker.time === markerTime)).toBeUndefined();
      expect(above.find((marker) => marker.time === markerTime)?.grade).toBe(WHALE_GRADES.ACTIVE);
    }
  });

  it('qualifies absorption wicks at range extremes', () => {
    const candles = [];
    for (let i = 0; i < 10; i++) {
      candles.push({
        t: 1700000000 + (i * 60),
        o: 100, h: 102, l: 98, c: 100,
        v: 1000, n: 50,
      });
    }

    // Absorption wick: upper wick rejection (high = 106, close = 101, upper wick 5 / 7 = 71%)
    candles.push({
      t: 1700000000 + (10 * 60),
      o: 100, h: 106, l: 99, c: 101,
      v: 3000, n: 150, // 3x volume surge
    });

    const markers = computeWhaleMarkers(candles, { minNotional: 100000 });
    const absorptionMarker = markers.find((m) => m.time === 1700000000 + (10 * 60));
    expect(absorptionMarker).toBeDefined();
    expect(['absorption', 'sweep']).toContain(absorptionMarker.levelType);
  });

  it('corrects inverted polarity at capitulation lows (lower wick absorption) to bullish cyan', () => {
    const candles = [];
    for (let i = 0; i < 15; i++) {
      candles.push({
        t: 1700000000 + (i * 60),
        o: 100, h: 102, l: 98, c: 100,
        v: 1000, n: 50,
      });
    }

    // Capitulation bottom: panic market selling (cvdDelta = -5000), but whales absorb on limit bids
    // leaving a massive lower rejection wick (l = 85, c = 98, o = 96, h = 99 -> wick is 11 / 14 = 78%)
    candles.push({
      t: 1700000000 + (15 * 60),
      o: 96, h: 99, l: 85, c: 98,
      v: 6000, n: 400,
      cvdDelta: -5000,
    });

    const markers = computeWhaleMarkers(candles, { minNotional: 100000, clusterRadius: 0 });
    const bottomMarker = markers.find((m) => m.time === 1700000000 + (15 * 60));
    expect(bottomMarker).toBeDefined();
    // Must be bullish (cyan) because whales absorbed the retail panic selling!
    expect(bottomMarker.isBuy).toBe(true);
  });

  it('corrects inverted polarity at blow-off tops (upper wick distribution) to bearish red', () => {
    const candles = [];
    for (let i = 0; i < 15; i++) {
      candles.push({
        t: 1700000000 + (i * 60),
        o: 100, h: 102, l: 98, c: 100,
        v: 1000, n: 50,
      });
    }

    // Blow-off top: retail FOMO market buying (cvdDelta = +5000), but whales distribute limit asks
    // leaving a massive upper rejection wick (l = 100, o = 102, c = 101, h = 115 -> upper wick is 13 / 15 = 86%)
    candles.push({
      t: 1700000000 + (15 * 60),
      o: 102, h: 115, l: 100, c: 101,
      v: 6000, n: 400,
      cvdDelta: 5000,
    });

    const markers = computeWhaleMarkers(candles, { minNotional: 100000, clusterRadius: 0 });
    const topMarker = markers.find((m) => m.time === 1700000000 + (15 * 60));
    expect(topMarker).toBeDefined();
    // Must be bearish (red) because whales distributed into retail FOMO buying!
    expect(topMarker.isBuy).toBe(false);
  });

  it('suppresses adjacent cluster bars to leave only the dominant climax peak', () => {
    const candles = [];
    for (let i = 0; i < 10; i++) {
      candles.push({
        t: 1700000000 + (i * 60),
        o: 100, h: 101, l: 99, c: 100,
        v: 1000, n: 50,
      });
    }

    // Multi-bar run: three consecutive high-speed breakout bars (indices 10, 11, 12)
    candles.push({
      t: 1700000000 + (10 * 60),
      o: 100, h: 104, l: 100, c: 103,
      v: 3000, n: 120, // $309k
    });
    candles.push({
      t: 1700000000 + (11 * 60), // dominant climax bar
      o: 103, h: 110, l: 102, c: 109,
      v: 8000, n: 350, // $872k
    });
    candles.push({
      t: 1700000000 + (12 * 60),
      o: 109, h: 111, l: 107, c: 108,
      v: 4500, n: 220, // $486k
    });

    // Default clusterRadius = 2: only the climax bar (index 11) is retained
    const clusteredMarkers = computeWhaleMarkers(candles, { minNotional: 100000, clusterRadius: 2 });
    expect(clusteredMarkers.some((m) => m.time === 1700000000 + (10 * 60))).toBe(false);
    expect(clusteredMarkers.some((m) => m.time === 1700000000 + (11 * 60))).toBe(true);
    expect(clusteredMarkers.some((m) => m.time === 1700000000 + (12 * 60))).toBe(false);

    // With clusterRadius = 0: all three candidates are emitted
    const rawMarkers = computeWhaleMarkers(candles, { minNotional: 100000, clusterRadius: 0 });
    const runMarkers = rawMarkers.filter((m) => m.time >= 1700000000 + (10 * 60));
    expect(runMarkers).toHaveLength(3);
  });
});

describe('projectMarkersToDisplay', () => {
  it('returns markers as-is when displayCandles is empty or display timeframe matches anchor timeframe', () => {
    const markers = [{ time: 1700000000, price: 50000, notional: 1500000, grade: 3 }];
    expect(projectMarkersToDisplay([], [], '4h', [], '15m')).toEqual([]);
    expect(projectMarkersToDisplay(markers, [], '4h', [], '15m')).toEqual(markers);
    expect(projectMarkersToDisplay(markers, [], '4h', [{ t: 1700000000, v: 100 }], '4h')).toEqual(markers);
  });

  it('projects 4H whale markers onto the enclosing macro candle on higher timeframes (8h, 12h, 1d, 1w, 1M)', () => {
    const dayStart = 1700006400; // Nov 14 00:00:00 UTC
    // 4H whale print at 04:00 on Nov 14 (dayStart + 14400)
    const marker4h = [
      {
        time: dayStart + 14400,
        price: 52000,
        notional: 2500000,
        grade: 3,
      },
    ];

    // Daily display candles
    const dailyCandles = [
      { t: dayStart, o: 50000, h: 53000, l: 49500, c: 52500, v: 500000 },
      { t: dayStart + 86400, o: 52500, h: 54000, l: 52000, c: 53500, v: 400000 },
    ];

    const projectedDaily = projectMarkersToDisplay(marker4h, [], '4h', dailyCandles, '1d');
    expect(projectedDaily).toHaveLength(1);
    // Must map to dayStart (00:00), NOT tomorrow (dayStart + 86400)
    expect(projectedDaily[0].time).toBe(dayStart);
    // Must preserve execution price $52,000 exactly
    expect(projectedDaily[0].price).toBe(52000);
    expect(projectedDaily[0].anchorTime).toBe(dayStart + 14400);
    expect(projectedDaily[0].anchorPrice).toBe(52000);

    // 8H display candles: 00:00, 08:00, 16:00
    const candles8h = [
      { t: dayStart, o: 50000, h: 52500, l: 49500, c: 52000, v: 200000 },
      { t: dayStart + 28800, o: 52000, h: 53000, l: 51500, c: 52800, v: 180000 },
    ];
    const projected8h = projectMarkersToDisplay(marker4h, [], '4h', candles8h, '8h');
    expect(projected8h).toHaveLength(1);
    // 04:00 4H print falls into 00:00-08:00 8H bar
    expect(projected8h[0].time).toBe(dayStart);
    expect(projected8h[0].price).toBe(52000);

    // 1W display candles: Monday 00:00
    const mondayStart = 1700438400; // Monday Nov 20 00:00:00 UTC
    // Wednesday 12:00 UTC print
    const wednesdayMarker = [
      {
        time: mondayStart + 2 * 86400 + 12 * 3600,
        price: 60000,
        notional: 3000000,
        grade: 3,
      },
    ];
    const weeklyCandles = [{ t: mondayStart, v: 1000000 }];
    const projectedWeekly = projectMarkersToDisplay(wednesdayMarker, [], '4h', weeklyCandles, '1w');
    expect(projectedWeekly).toHaveLength(1);
    expect(projectedWeekly[0].time).toBe(mondayStart);
    expect(projectedWeekly[0].price).toBe(60000);
  });

  it('keeps only the strongest 4H signal in each higher timeframe candle', () => {
    const weekStart = 1700438400;
    const markers = [
      { time: weekStart + 14400, price: 100, grade: 1, peakScore: 1100 },
      { time: weekStart + 86400, price: 110, grade: 3, peakScore: 3200 },
      { time: weekStart + 2 * 86400, price: 120, grade: 2, peakScore: 2300 },
      { time: weekStart + 8 * 86400, price: 130, grade: 2, peakScore: 2400 },
    ];
    const weeks = [{ t: weekStart }, { t: weekStart + 7 * 86400 }];

    const projected = projectMarkersToDisplay(markers, [], '4h', weeks, '1w');
    expect(projected).toHaveLength(2);
    expect(projected[0]).toMatchObject({ time: weekStart, anchorTime: markers[1].time, price: 110, grade: 3 });
    expect(projected[1]).toMatchObject({ time: weeks[1].t, anchorTime: markers[3].time, price: 130 });
  });

  it('projects 4H whale marker onto the peak volume climax candle within the 4H window on lower timeframes', () => {
    const anchorTime = 1700000000;
    const markers = [
      {
        time: anchorTime,
        price: 50000,
        notional: 2500000,
        grade: 3,
        direction: 'bull',
      },
    ];

    // Generate sixteen 15m candles covering the 4-hour window [anchorTime, anchorTime + 14400)
    const displayCandles = [];
    for (let i = 0; i < 16; i++) {
      displayCandles.push({
        t: anchorTime + i * 900,
        o: 50000 + i * 10,
        h: 50020 + i * 10,
        l: 49980 + i * 10,
        c: 50010 + i * 10,
        v: 1000,
      });
    }

    // Set bar at index 7 (t = anchorTime + 6300) as the peak volume climax bar
    displayCandles[7].v = 45000;
    displayCandles[7].h = 50200;
    displayCandles[7].l = 49950;
    displayCandles[7].c = 50150;
    const expectedTypicalPrice = (50200 + 49950 + 50150) / 3;

    const projected = projectMarkersToDisplay(markers, [], '4h', displayCandles, '15m');
    expect(projected).toHaveLength(1);
    expect(projected[0].time).toBe(anchorTime + 7 * 900);
    expect(projected[0].price).toBeCloseTo(expectedTypicalPrice, 2);
    expect(projected[0].anchorTime).toBe(anchorTime);
    expect(projected[0].anchorPrice).toBe(50000);
    expect(projected[0].notional).toBe(2500000);
    expect(projected[0].grade).toBe(3);
    expect(projected[0].direction).toBe('bull');
  });

  it('preserves multi-timeframe consistency across different lower timeframes (e.g. 1h vs 15m)', () => {
    const anchorTime = 1700000000;
    const markers = [
      {
        time: anchorTime,
        price: 50000,
        notional: 3000000,
        grade: 3,
      },
    ];

    // 1-hour candles: 4 bars
    const candles1h = [
      { t: anchorTime, o: 50000, h: 50100, l: 49900, c: 50050, v: 5000 },
      { t: anchorTime + 3600, o: 50050, h: 50300, l: 50000, c: 50250, v: 28000 }, // peak 1h bar
      { t: anchorTime + 7200, o: 50250, h: 50280, l: 50100, c: 50150, v: 8000 },
      { t: anchorTime + 10800, o: 50150, h: 50200, l: 50000, c: 50020, v: 4000 },
    ];

    const projected1h = projectMarkersToDisplay(markers, [], '4h', candles1h, '1h');
    expect(projected1h).toHaveLength(1);
    expect(projected1h[0].time).toBe(anchorTime + 3600);
    expect(projected1h[0].price).toBeCloseTo((50300 + 50000 + 50250) / 3, 2);
    expect(projected1h[0].notional).toBe(3000000);
  });
});

describe('createWhaleMarkersOverlay', () => {
  function setupOverlay() {
    let attachedPrimitive = null;
    const seriesMock = {
      attachPrimitive: vi.fn((p) => { attachedPrimitive = p; }),
      detachPrimitive: vi.fn((p) => { if (attachedPrimitive === p) attachedPrimitive = null; }),
      priceToCoordinate: vi.fn((price) => Number(price) / 100),
    };
    const chartMock = {
      timeScale: () => ({
        getVisibleLogicalRange: () => ({ from: 0, to: 100 }),
        timeToIndex: vi.fn((time) => Math.floor((Number(time) - 1700000000) / 10)),
        logicalToCoordinate: vi.fn((idx) => idx * 10),
      }),
    };

    const overlay = createWhaleMarkersOverlay({
      getChart: () => chartMock,
      getCandleSeries: () => seriesMock,
    });

    return { overlay, seriesMock, chartMock, getAttached: () => attachedPrimitive };
  }

  it('attaches and detaches primitive based on visibility options', () => {
    const { overlay, seriesMock } = setupOverlay();

    overlay.setOptions({ visible: true });
    expect(seriesMock.attachPrimitive).toHaveBeenCalledTimes(1);

    overlay.setOptions({ visible: false });
    expect(seriesMock.detachPrimitive).toHaveBeenCalledTimes(1);
  });

  it('provides autoscaleInfo returning null to maintain zero vertical price distortion', () => {
    const { overlay, getAttached } = setupOverlay();
    overlay.setOptions({ visible: true });
    const primitive = getAttached();
    expect(primitive).toBeTruthy();
    expect(primitive.autoscaleInfo()).toBeNull();
  });

  it('filters historical candles below minNotional and updates debug state', () => {
    const { overlay } = setupOverlay();
    const candles = [
      { t: 1700000060, o: 90000, h: 91000, l: 89000, c: 90000, v: 1.0 }, // $90k -> below
      { t: 1700000120, o: 90000, h: 91000, l: 89000, c: 90000, v: 2.0 }, // $180k -> qualifies
      { t: 1700000180, o: 90000, h: 91000, l: 89000, c: 90000, v: 12.0 }, // $1.08M -> qualifies
    ];

    overlay.setOptions({ visible: true, minNotional: 150000, clusterRadius: 0 });
    overlay.setCandles(candles, 'BTC', '');

    const debug = overlay.getDebugState();
    expect(debug.visible).toBe(true);
    expect(debug.minNotional).toBe(150000);
    expect(debug.coin).toBe('BTC');
    expect(debug.markerCount).toBe(2);
    expect(debug.attached).toBe(true);
  });

  it('recomputes markers dynamically when minNotional option changes', () => {
    const { overlay } = setupOverlay();
    const candles = [
      { t: 1700000060, o: 90000, h: 91000, l: 89000, c: 90000, v: 1.5 }, // $135k
      { t: 1700000120, o: 90000, h: 91000, l: 89000, c: 90000, v: 3.5 }, // $315k
      { t: 1700000180, o: 90000, h: 91000, l: 89000, c: 90000, v: 15.0 }, // $1.35M
    ];

    overlay.setOptions({ visible: true, minNotional: 100000, clusterRadius: 0 });
    overlay.setCandles(candles, 'BTC', '');
    expect(overlay.getDebugState().markerCount).toBe(3);

    // Increase minNotional to $250k
    overlay.setOptions({ minNotional: 250000 });
    expect(overlay.getDebugState().markerCount).toBe(2);

    // Increase minNotional to $1M
    overlay.setOptions({ minNotional: 1000000 });
    expect(overlay.getDebugState().markerCount).toBe(1);
  });

  it('shows only 3x RVOL events by default while retaining a qualifying Grade 1 ring', () => {
    const { overlay } = setupOverlay();
    const baseTime = 1700000000;
    const baseline = Array.from({ length: 20 }, (_, i) => ({
      t: baseTime + i * 60,
      o: 100, h: 102, l: 98, c: 100,
      v: i % 2 === 0 ? 100 : 1900,
      n: 50,
    }));
    const markerTime = baseTime + 20 * 60;
    const candidate = (volume) => ({
      t: markerTime,
      o: 100, h: 105, l: 99, c: 100,
      v: volume,
      n: 50,
    });

    overlay.setOptions({ visible: true, clusterRadius: 0 });
    overlay.setCandles([...baseline, candidate(2500)], 'BTC', '4h');
    expect(overlay.getDebugState().minRvol).toBe(3);
    expect(overlay._getInternalState().markers.find((m) => m.time === markerTime)).toBeUndefined();

    overlay.setOptions({ minRvol: 0 });
    expect(overlay._getInternalState().markers.find((m) => m.time === markerTime)?.grade).toBe(WHALE_GRADES.ACTIVE);

    overlay.setOptions({ minRvol: 3 });
    overlay.setCandles([...baseline, candidate(3300)], 'BTC', '4h');
    const significant = overlay._getInternalState().markers.find((m) => m.time === markerTime);
    expect(significant?.grade).toBe(WHALE_GRADES.ACTIVE);
    expect(significant?.rvol).toBeCloseTo(3.3);
  });

  it('renders circles and distinguishes mega whales over $1M with badges and dashed halos', () => {
    const { overlay, getAttached } = setupOverlay();
    const candles = [
      // Standard whale: $180k
      { t: 1700000060, o: 90000, h: 91000, l: 89000, c: 90000, v: 2.0, cvdDelta: 1.0 },
      // Major whale: $350k
      { t: 1700000120, o: 90000, h: 91000, l: 89000, c: 90000, v: 3.88, cvdDelta: -2.0 },
      // Mega whale: $1.5M
      { t: 1700000180, o: 90000, h: 91000, l: 89000, c: 90000, v: 16.67, cvdDelta: 10.0 },
    ];

    overlay.setOptions({ visible: true, minNotional: 100000, clusterRadius: 0 });
    overlay.setCandles(candles, 'BTC', '');

    const primitive = getAttached();
    const paneView = primitive.paneViews()[0];
    expect(paneView).toBeTruthy();
    expect(paneView.zOrder()).toBe('bottom');

    const ctx = {
      save: vi.fn(),
      restore: vi.fn(),
      beginPath: vi.fn(),
      arc: vi.fn(),
      fill: vi.fn(),
      stroke: vi.fn(),
      setLineDash: vi.fn(),
      fillRect: vi.fn(),
      strokeRect: vi.fn(),
      fillText: vi.fn(),
      measureText: vi.fn(() => ({ width: 40 })),
    };

    const target = {
      useBitmapCoordinateSpace: vi.fn((fn) => fn({
        context: ctx,
        horizontalPixelRatio: 2,
        verticalPixelRatio: 2,
        bitmapSize: { width: 1000, height: 600 },
      })),
    };

    paneView.renderer().draw(target);

    expect(target.useBitmapCoordinateSpace).toHaveBeenCalledTimes(1);
    expect(ctx.arc).toHaveBeenCalled();
    // setLineDash is called for the mega whale dashed accent ring
    expect(ctx.setLineDash).toHaveBeenCalledWith([expect.any(Number), expect.any(Number)]);
    // Clean bubbles without dollar amount text badges to keep candlesticks legible
    expect(ctx.fillText).not.toHaveBeenCalled();
  });

  it('strictly excludes the current forming bar and updates only when closed candles complete', () => {
    const { overlay } = setupOverlay();
    const now = Date.now();
    // Closed candle (completed bucket): 1h duration, ended well in past
    const closedCandle = {
      t: now - 7200000,
      T: now - 3600000,
      o: 90000, h: 91000, l: 89000, c: 90000,
      v: 3.0, // $270k
      cvdDelta: 1.0,
    };
    // Forming candle (current open bucket): ends in future
    const formingCandle = {
      t: now - 1800000,
      T: now + 1800000,
      o: 90000, h: 92000, l: 89000, c: 91000,
      v: 20.0, // huge volume, but live/forming!
      cvdDelta: 10.0,
    };

    overlay.setOptions({ visible: true, minNotional: 100000, clusterRadius: 0 });
    overlay.setCandles([closedCandle, formingCandle], 'BTC', '1h');

    // Only the closed candle must be retained
    const internal = overlay._getInternalState();
    expect(internal.rawCandles).toHaveLength(1);
    expect(internal.rawCandles[0].t).toBe(closedCandle.t);
    expect(internal.markers).toHaveLength(1);
    expect(internal.markers[0].notional).toBe(270000);

    // Live update on forming candle should NOT add forming candle
    formingCandle.v = 30.0;
    overlay.updateLast([closedCandle, formingCandle], '1h');
    expect(internal.rawCandles).toHaveLength(1);

    // When forming candle completes and becomes closed
    const newlyClosedCandle = {
      ...formingCandle,
      T: now - 1000, // completed
    };
    overlay.updateLast([closedCandle, newlyClosedCandle], '1h');
    expect(internal.rawCandles).toHaveLength(2);
    expect(internal.markers).toHaveLength(2);
  });

  it('assigns discerning grades (1, 2, 3) and preserves visual hierarchy', () => {
    const candles = [];
    // 20 baseline bars
    for (let i = 0; i < 20; i++) {
      candles.push({
        t: 1700000000 + (i * 60),
        o: 100, h: 102, l: 98, c: 100,
        v: 1000, n: 50, // $100k baseline, ATN = $2000
      });
    }

    // Bar 20: Grade 1 - Active whale (sweep of prior high with elevated volume and trade concentration)
    candles.push({
      t: 1700000000 + (20 * 60),
      o: 100, h: 104, l: 99, c: 101, // Sweep high (h > 102, c < 102)
      v: 2400, n: 60, // $242k, RVOL = 2.4x, ATN = $4040 (2x baseline ATN)
    });

    // Bar 21-25: Normal consolidation
    for (let i = 21; i <= 25; i++) {
      candles.push({
        t: 1700000000 + (i * 60),
        o: 101, h: 102, l: 100, c: 101,
        v: 1000, n: 50,
      });
    }

    // Bar 26: Grade 2 - Major whale (absorption at low, RVOL >= 3.2x, strong ATN)
    candles.push({
      t: 1700000000 + (26 * 60),
      o: 101, h: 102, l: 96, c: 101, // Lower wick 5/6 = 83% absorption
      v: 3500, n: 70, // $353k, RVOL = 3.5x, ATN = $5050 (2.5x baseline)
    });

    // Bar 27-31: Normal consolidation
    for (let i = 27; i <= 31; i++) {
      candles.push({
        t: 1700000000 + (i * 60),
        o: 101, h: 102, l: 100, c: 101,
        v: 1000, n: 50,
      });
    }

    // Bar 32: Grade 3 - Apex / Mega climax (massive mega-whale blowout, >= $1M)
    candles.push({
      t: 1700000000 + (32 * 60),
      o: 101, h: 112, l: 101, c: 111,
      v: 10000, n: 120, // $1.11M, RVOL = 11x, mega print
    });

    const markers = computeWhaleMarkers(candles, { minNotional: 100000, clusterRadius: 2 });
    const g1Marker = markers.find((m) => m.time === 1700000000 + (20 * 60));
    const g2Marker = markers.find((m) => m.time === 1700000000 + (26 * 60));
    const g3Marker = markers.find((m) => m.time === 1700000000 + (32 * 60));

    expect(g1Marker).toBeDefined();
    expect(g1Marker.grade).toBe(WHALE_GRADES.ACTIVE);
    expect(g1Marker.levelType).toBe('sweep');

    expect(g2Marker).toBeDefined();
    expect(g2Marker.grade).toBe(WHALE_GRADES.MAJOR);
    expect(g2Marker.isMajorWhale).toBe(true);

    expect(g3Marker).toBeDefined();
    expect(g3Marker.grade).toBe(WHALE_GRADES.MEGA);
    expect(g3Marker.isMegaWhale).toBe(true);
  });

  it('is discerning and does NOT mark ordinary high-turnover bars that lack relative volume and structure', () => {
    const candles = [];
    // 25 bars with high baseline turnover ($2M per bar on a major asset)
    for (let i = 0; i < 25; i++) {
      candles.push({
        t: 1700000000 + (i * 300),
        o: 50000, h: 50200, l: 49800, c: 50000,
        v: 40, n: 500, // $2,000,000 turnover per bar
      });
    }

    // Bar 25: ordinary bar with standard turnover ($2.1M), normal range, inside consolidation
    candles.push({
      t: 1700000000 + (25 * 300),
      o: 50000, h: 50150, l: 49900, c: 50050,
      v: 42, n: 510, // $2,102,100 turnover (RVOL = 1.05x, Z-Score ~ 0.2)
    });

    // In the old implementation, $2.1M turnover would automatically qualify as a climax because 2.1M >= 500k.
    // In our discerning implementation, this ordinary bar is correctly ignored!
    const markers = computeWhaleMarkers(candles, { minNotional: 100000 });
    const ordinaryMarker = markers.find((m) => m.time === 1700000000 + (25 * 300));
    expect(ordinaryMarker).toBeUndefined();
  });

  it('grades circle radii with strict size hierarchy between tiers', () => {
    // Grade 1 (Active): 3.5px to 4.3px
    const rG1Min = getWhaleRadius(100000, 100000, WHALE_GRADES.ACTIVE);
    const rG1Max = getWhaleRadius(5000000, 100000, WHALE_GRADES.ACTIVE);
    expect(rG1Min).toBeCloseTo(3.5, 1);
    expect(rG1Max).toBeLessThanOrEqual(4.4);

    // Grade 2 (Major): 5.5px to 6.8px
    const rG2Min = getWhaleRadius(100000, 100000, WHALE_GRADES.MAJOR);
    const rG2Max = getWhaleRadius(5000000, 100000, WHALE_GRADES.MAJOR);
    expect(rG2Min).toBeCloseTo(5.5, 1);
    expect(rG2Max).toBeLessThanOrEqual(6.9);
    expect(rG2Min).toBeGreaterThan(rG1Max); // Grade 2 is strictly larger than Grade 1

    // Grade 3 (Mega Climax): 8.5px to 10.5px
    const rG3Min = getWhaleRadius(100000, 100000, WHALE_GRADES.MEGA);
    const rG3Max = getWhaleRadius(5000000, 100000, WHALE_GRADES.MEGA);
    expect(rG3Min).toBeCloseTo(8.5, 1);
    expect(rG3Max).toBeLessThanOrEqual(10.6);
    expect(rG3Min).toBeGreaterThan(rG2Max); // Grade 3 is strictly larger than Grade 2
  });

  it('strictly eliminates consecutive bars and enforces minimum spacing between markers', () => {
    const candles = [];
    for (let i = 0; i < 30; i++) {
      candles.push({
        t: 1700000000 + (i * 60),
        o: 100, h: 102, l: 98, c: 100,
        v: 1000, n: 50,
      });
    }

    // Create a 5-bar high volume breakout run (bars 20 to 24)
    for (let i = 20; i <= 24; i++) {
      candles[i] = {
        t: 1700000000 + (i * 60),
        o: 100 + (i - 20),
        h: 104 + (i - 20),
        l: 99 + (i - 20),
        c: 103 + (i - 20),
        v: 3000 + (i === 22 ? 5000 : 0), // bar 22 is climax peak
        n: 100,
      };
    }

    const markers = computeWhaleMarkers(candles, { minNotional: 100000, clusterRadius: 10 });
    // Verify that NO two markers are adjacent (at least 9 bars between them)
    for (let i = 1; i < markers.length; i++) {
      const barDiff = (markers[i].time - markers[i - 1].time) / 60;
      expect(barDiff).toBeGreaterThanOrEqual(9);
    }
  });

  it('projects 4H anchor markers onto display candles in createWhaleMarkersOverlay', () => {
    const { overlay } = setupOverlay();
    overlay.setOptions({ visible: true, minNotional: 100000 });

    const anchorCandles = [];
    const baseTime = 1700000000;
    // 25 baseline 4H bars
    for (let i = 0; i < 25; i++) {
      anchorCandles.push({
        t: baseTime + i * 14400,
        o: 100, h: 102, l: 98, c: 100,
        v: 500, n: 50,
      });
    }
    // Mega whale print on bar 15
    anchorCandles[15] = {
      t: baseTime + 15 * 14400,
      o: 100, h: 110, l: 99, c: 108,
      v: 25000, n: 800,
    };

    // 15m display candles
    const displayCandles = [];
    for (let i = 0; i < 25 * 16; i++) {
      displayCandles.push({
        t: baseTime + i * 900,
        o: 100, h: 101, l: 99, c: 100,
        v: 100,
      });
    }
    // Peak volume within bar 15's window (sub-bar 6)
    const peak15mIndex = 15 * 16 + 6;
    displayCandles[peak15mIndex].v = 12000;
    displayCandles[peak15mIndex].h = 109;
    displayCandles[peak15mIndex].l = 104;
    displayCandles[peak15mIndex].c = 108;

    overlay.setCandles(anchorCandles, 'BTC', '4h', {
      displayCandles,
      displayTimeframe: '15m',
    });

    const state = overlay._getInternalState();
    expect(state.displayTimeframe).toBe('15m');
    const marker = state.markers.find((m) => m.anchorTime === baseTime + 15 * 14400);
    expect(marker).toBeTruthy();
    expect(marker.time).toBe(baseTime + peak15mIndex * 900);
    expect(marker.price).toBeCloseTo((109 + 104 + 108) / 3, 2);
  });

  it('qualifies low-cap altcoins purely by ticker-relative volume and structure without requiring arbitrary USD minimums', () => {
    // Generate 30 baseline bars on a low-cap altcoin trading $20,000 avg volume
    const candles = [];
    const baseTime = 1700000000;
    for (let i = 0; i < 30; i++) {
      candles.push({
        t: baseTime + i * 14400,
        o: 1.00, h: 1.02, l: 0.98, c: 1.00,
        v: 20000, n: 50, // $20,000 notional per bar
      });
    }

    // Significant institutional sweep / breakout surge on bar 25:
    // Volume surges to 85,000 ($85k notional) - well below $100k or $1M, but 4.25x relative volume (RVOL)
    // with price sweeping prior swing high and strong wick
    candles[25] = {
      t: baseTime + 25 * 14400,
      o: 1.00, h: 1.15, l: 0.99, c: 1.02, // upper wick sweep
      v: 85000, n: 350,
      cvdDelta: -15000,
    };

    // With default minNotional (0), ticker-relative statistics qualify this footprint
    const markers = computeWhaleMarkers(candles, { clusterRadius: 0 });
    expect(markers.length).toBeGreaterThanOrEqual(1);
    const altMarker = markers.find((m) => m.time === baseTime + 25 * 14400);
    expect(altMarker).toBeTruthy();
    expect(altMarker.rvol).toBeGreaterThan(3.5);
    expect(altMarker.volumeZScore).toBeGreaterThan(2.5);
    expect(altMarker.notional).toBe(85000 * 1.02); // ~$86.7k
  });

  it('scales circle radius strictly by relative volume (rvol) when evaluated', () => {
    // Grade 1: base 3.5px, scales smoothly with rvol
    const rG1Low = getWhaleRadius(50000, 0, WHALE_GRADES.ACTIVE, 1.5);
    const rG1High = getWhaleRadius(50000, 0, WHALE_GRADES.ACTIVE, 5.0);
    expect(rG1Low).toBeCloseTo(3.5, 1);
    expect(rG1High).toBeGreaterThan(rG1Low);
    expect(rG1High).toBeLessThanOrEqual(4.4);

    // Grade 2: base 5.5px, scales with rvol
    const rG2Low = getWhaleRadius(50000, 0, WHALE_GRADES.MAJOR, 2.0);
    const rG2High = getWhaleRadius(50000, 0, WHALE_GRADES.MAJOR, 5.0);
    expect(rG2Low).toBeGreaterThanOrEqual(5.5);
    expect(rG2High).toBeGreaterThan(rG2Low);
    expect(rG2High).toBeLessThanOrEqual(6.9);

    // Grade 3: base 8.5px, scales with rvol
    const rG3Low = getWhaleRadius(50000, 0, WHALE_GRADES.MEGA, 2.5);
    const rG3High = getWhaleRadius(50000, 0, WHALE_GRADES.MEGA, 5.0);
    expect(rG3Low).toBeGreaterThanOrEqual(8.5);
    expect(rG3High).toBeGreaterThan(rG3Low);
    expect(rG3High).toBeLessThanOrEqual(10.6);
  });

  it('keeps separated whale bubbles and suppresses overlapping visible rings', () => {
    let attachedPrimitive = null;
    const seriesMock = {
      attachPrimitive: vi.fn((p) => { attachedPrimitive = p; }),
      detachPrimitive: vi.fn((p) => { if (attachedPrimitive === p) attachedPrimitive = null; }),
      priceToCoordinate: vi.fn(() => 200), // same vertical price level
    };

    // barSpacing between bars
    let barSpacing = 30;
    const chartMock = {
      timeScale: () => ({
        getVisibleLogicalRange: () => ({ from: 0, to: 100 }),
        timeToIndex: vi.fn((time) => Math.floor((Number(time) - 1700000000) / 10)),
        logicalToCoordinate: vi.fn((idx) => idx * barSpacing),
      }),
    };

    const overlay = createWhaleMarkersOverlay({
      getChart: () => chartMock,
      getCandleSeries: () => seriesMock,
    });

    overlay.setOptions({ visible: true, clusterRadius: 0 });

    // Two candidates on adjacent bars:
    // Marker A (t = 1700000100, idx = 10): Grade 2 Major Whale
    // Marker B (t = 1700000110, idx = 11): Grade 3 Apex Climax
    const candles = [
      { t: 1700000100, o: 100, h: 105, l: 99, c: 104, v: 2500, n: 100 },
      { t: 1700000110, o: 100, h: 120, l: 95, c: 118, v: 25000, n: 800 },
    ];
    overlay.setCandles(candles, 'BTC', '');

    const primitive = attachedPrimitive;
    const paneView = primitive.paneViews()[0];

    const drawnCircles = [];
    const ctx = {
      save: vi.fn(),
      restore: vi.fn(),
      beginPath: vi.fn(),
      arc: vi.fn((cx, cy, r) => { drawnCircles.push({ cx, cy, r }); }),
      fill: vi.fn(),
      stroke: vi.fn(),
      setLineDash: vi.fn(),
    };

    const target = {
      useBitmapCoordinateSpace: vi.fn((fn) => fn({
        context: ctx,
        horizontalPixelRatio: 1,
        verticalPixelRatio: 1,
        bitmapSize: { width: 1000, height: 600 },
      })),
    };

    // Both bubbles render when their visible rings are separated.
    // Grade 2 draws 2 arcs, Grade 3 draws 3 arcs -> total 5 arcs!
    paneView.renderer().draw(target);
    expect(drawnCircles.length).toBe(5);

    // At 15px spacing the rings overlap; the stronger Grade 3 signal wins.
    barSpacing = 15;
    drawnCircles.length = 0;
    paneView.renderer().draw(target);
    expect(drawnCircles.length).toBe(3);

    // Exact coordinate overlap also keeps only the dominant Grade 3 marker.
    barSpacing = 0;
    drawnCircles.length = 0;
    paneView.renderer().draw(target);
    expect(drawnCircles.length).toBe(3); // dominant Grade 3 marker only
    expect(drawnCircles[0].cx).toBe(0);
  });

  it('activates 4H continuous hydration in rvwap-source-service when whale markers are visible', async () => {
    const { hasEnabledRvwap } = await import('../../services/rvwap-source-service.js');
    const { AppState } = await import('../../state/store.js');

    // When RVWAP lookbacks are empty and whale markers are off:
    AppState.ui.rvwapLookbacks = [];
    AppState.ui.whaleMarkersVisible = false;
    expect(hasEnabledRvwap()).toBe(false);

    // When whale markers are enabled:
    AppState.ui.whaleMarkersVisible = true;
    expect(hasEnabledRvwap()).toBe(true);

    // Cleanup
    AppState.ui.whaleMarkersVisible = false;
  });
});
