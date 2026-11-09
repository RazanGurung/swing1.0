/** @vitest-environment jsdom */
import { describe, expect, it, vi } from 'vitest';

import {
  computeLiquidationClusters,
  createLiquidationClustersOverlay,
  formatNotionalCompact,
  positionTimeDecay,
  resampleCandlesTo2h,
  selectBalancedLadder,
  POSITION_HALF_LIFE_SEC,
  TURNOVER_TO_OI_RATIO,
} from '../liquidation-clusters.js';

describe('formatNotionalCompact', () => {
  it('formats USD values into compact string labels', () => {
    expect(formatNotionalCompact(0)).toBe('$0');
    expect(formatNotionalCompact(500)).toBe('$500');
    expect(formatNotionalCompact(1500)).toBe('$2k');
    expect(formatNotionalCompact(50000)).toBe('$50k');
    expect(formatNotionalCompact(1200000)).toBe('$1.2M');
  });
});

describe('computeLiquidationClusters', () => {
  it('filters liquidations by coin and clusters nearby prices', () => {
    const liquidations = [
      // BTC long liquidations (forced sells) near 90000
      { coin: 'BTC', side: 'A', px: '90000', sz: '1', time: 1700000000 },
      { coin: 'BTC', side: 'A', px: '90050', sz: '2', time: 1700000100 },
      // BTC short liquidation (forced buy) near 91000
      { coin: 'BTC', side: 'B', px: '91000', sz: '1.5', time: 1700000200 },
      // ETH liquidation (should be ignored when coin is BTC)
      { coin: 'ETH', side: 'A', px: '3000', sz: '10', time: 1700000300 },
    ];

    const clusters = computeLiquidationClusters(liquidations, 'BTC', { clusterThresholdPct: 0.002 });
    expect(clusters).toHaveLength(2);

    const longCluster = clusters.find((c) => c.side === 'long');
    expect(longCluster).toBeTruthy();
    expect(longCluster.count).toBe(2);
    // Total notional: 90000*1 + 90050*2 = 270100
    expect(longCluster.notional).toBe(270100);
    expect(longCluster.price).toBeCloseTo(90033.33, 1);

    const shortCluster = clusters.find((c) => c.side === 'short');
    expect(shortCluster).toBeTruthy();
    expect(shortCluster.count).toBe(1);
    expect(shortCluster.notional).toBe(136500);
  });
});

describe('createLiquidationClustersOverlay', () => {
  it('attaches primitive when visible and draws badges', () => {
    let attachedPrimitive = null;
    const seriesMock = {
      attachPrimitive: vi.fn((p) => { attachedPrimitive = p; }),
      detachPrimitive: vi.fn((p) => { if (attachedPrimitive === p) attachedPrimitive = null; }),
      priceToCoordinate: vi.fn((price) => price),
    };
    const chartMock = {
      timeScale: () => ({
        getVisibleLogicalRange: () => ({ from: 0, to: 100 }),
        logicalToCoordinate: vi.fn((idx) => idx * 10),
      }),
    };

    const overlay = createLiquidationClustersOverlay({
      getChart: () => chartMock,
      getCandleSeries: () => seriesMock,
    });

    const liquidations = [
      { coin: 'BTC', side: 'A', px: '90000', sz: '1', time: 1700000000 },
    ];

    overlay.setOptions({ visible: true });
    overlay.updateLiquidations(liquidations, 'BTC');
    expect(seriesMock.attachPrimitive).toHaveBeenCalledTimes(1);

    const debug = overlay.getDebugState();
    expect(debug.visible).toBe(true);
    expect(debug.clusterCount).toBe(1);

    // Call draw
    const paneView = attachedPrimitive.paneViews()[0];
    const ctx = {
      save: vi.fn(),
      restore: vi.fn(),
      fillRect: vi.fn(),
      strokeRect: vi.fn(),
      beginPath: vi.fn(),
      moveTo: vi.fn(),
      lineTo: vi.fn(),
      stroke: vi.fn(),
      setLineDash: vi.fn(),
      fillText: vi.fn(),
      measureText: vi.fn(() => ({ width: 60 })),
    };
    const target = {
      useBitmapCoordinateSpace: vi.fn((fn) => fn({ context: ctx, horizontalPixelRatio: 1, verticalPixelRatio: 1 })),
    };
    paneView.renderer().draw(target);
    expect(target.useBitmapCoordinateSpace).toHaveBeenCalled();
    expect(ctx.fillText).toHaveBeenCalled();

    overlay.detach();
    expect(seriesMock.detachPrimitive).toHaveBeenCalled();
  });

  it('reads dynamic colors from color palette and updates on applyTheme', async () => {
    const { getLiquidationColors } = await import('../liquidation-clusters.js');
    const { resetColorPalette, setPaletteColor } = await import('../../services/color-palette.js');

    resetColorPalette();
    expect(getLiquidationColors().short).toBe('#22cce6');
    expect(getLiquidationColors().long).toBe('#ff5050');

    setPaletteColor('liqShort', '#00e5ff');
    setPaletteColor('liqLong', '#ff1744');

    expect(getLiquidationColors().short).toBe('#00e5ff');
    expect(getLiquidationColors().long).toBe('#ff1744');

    resetColorPalette();
  });

  it('guarantees autoscaleInfo returns null to prevent chart vertical scale distortion', () => {
    let attachedPrimitive = null;
    const seriesMock = {
      attachPrimitive: vi.fn((p) => { attachedPrimitive = p; }),
      detachPrimitive: vi.fn(),
      priceToCoordinate: vi.fn((p) => p),
    };
    const chartMock = {
      timeScale: () => ({
        getVisibleLogicalRange: () => ({ from: 0, to: 100 }),
        logicalToCoordinate: vi.fn((idx) => idx * 10),
      }),
    };

    const overlay = createLiquidationClustersOverlay({
      getChart: () => chartMock,
      getCandleSeries: () => seriesMock,
    });

    overlay.setOptions({ visible: true });
    overlay.updateLiquidations([], 'BTC');

    expect(attachedPrimitive).toBeTruthy();
    expect(typeof attachedPrimitive.autoscaleInfo).toBe('function');
    expect(attachedPrimitive.autoscaleInfo()).toBeNull();
  });

  it('computes structural liquidity pools from closed candles with mitigation tracking', () => {
    // 25 candles with a prominent swing high at candle 8 ($92,000) and swing low at candle 16 ($88,000)
    // Current price is $90,000 at candle 24
    const candles = [];
    const baseTime = 1700000000;
    for (let i = 0; i < 25; i++) {
      let h = 90200;
      let l = 89800;
      let c = 90000;
      let o = 90000;
      let v = 10;

      if (i === 8) {
        // Swing high (resistance / buy stops)
        h = 92000;
        l = 90000;
        c = 91500;
        v = 50;
      } else if (i === 16) {
        // Swing low (support / sell stops)
        h = 90000;
        l = 88000;
        c = 88500;
        v = 50;
      }
      candles.push({ t: baseTime + i * 3600, o, h, l, c, v });
    }

    const clusters = computeLiquidationClusters([], 'BTC', {
      candles,
      timeframe: '1h',
      currentPrice: 90000,
      swingRadius: 3,
    });

    expect(clusters.length).toBeGreaterThanOrEqual(2);

    const shortPool = clusters.find((c) => c.side === 'short' && c.price >= 91000);
    expect(shortPool).toBeTruthy();
    expect(shortPool.isPool).toBe(true);
    expect(Math.abs(shortPool.price - 92000)).toBeLessThan(100);

    const longPool = clusters.find((c) => c.side === 'long' && c.price <= 89000);
    expect(longPool).toBeTruthy();
    expect(longPool.isPool).toBe(true);
    expect(Math.abs(longPool.price - 88000)).toBeLessThan(100);
  });

  it('filters out swept liquidity pools when subsequent price breaks through them', () => {
    const candles = [];
    const baseTime = 1700000000;
    for (let i = 0; i < 25; i++) {
      let h = 90200;
      let l = 89800;
      let c = 90000;
      let o = 90000;
      let v = 10;

      if (i === 8) {
        // Swing high at $92,000
        h = 92000;
        v = 50;
      } else if (i === 20) {
        // Later candle sweeps above $92,000 reaching $92,500
        h = 92500;
        v = 30;
      }
      candles.push({ t: baseTime + i * 3600, o, h, l, c, v });
    }

    const activeClusters = computeLiquidationClusters([], 'BTC', {
      candles,
      timeframe: '1h',
      currentPrice: 90000,
      swingRadius: 3,
      includeSwept: false,
    });

    // The swept $92,000 swing high should NOT be in active unmitigated pools
    const sweptPool = activeClusters.find((c) => c.isPool && c.side === 'short' && Math.abs(c.price - 92000) < 100);
    expect(sweptPool).toBeFalsy();
  });

  it('merges live confirmed exchange liquidations with high conviction weighting', () => {
    const candles = [];
    const baseTime = 1700000000;
    for (let i = 0; i < 20; i++) {
      candles.push({ t: baseTime + i * 3600, o: 90000, h: 90500, l: 89500, c: 90000, v: 10 });
    }

    const liveLiquidations = [
      { coin: 'BTC', side: 'B', px: '91500', sz: '10', value: 915000, time: baseTime + 19 * 3600 },
    ];

    const clusters = computeLiquidationClusters(liveLiquidations, 'BTC', {
      candles,
      timeframe: '1h',
      currentPrice: 90000,
    });

    const confirmedCluster = clusters.find((c) => c.confirmed === true);
    expect(confirmedCluster).toBeTruthy();
    expect(confirmedCluster.side).toBe('short');
    expect(confirmedCluster.price).toBeCloseTo(91500, 0);
    expect(confirmedCluster.notional).toBeGreaterThanOrEqual(915000);
  });

  it('supports setCandles and updateLast overlay lifecycle methods', () => {
    const seriesMock = {
      attachPrimitive: vi.fn(),
      detachPrimitive: vi.fn(),
      priceToCoordinate: vi.fn((p) => p),
    };
    const chartMock = {
      timeScale: () => ({
        getVisibleLogicalRange: () => ({ from: 0, to: 100 }),
        logicalToCoordinate: vi.fn((idx) => idx * 10),
      }),
    };

    const overlay = createLiquidationClustersOverlay({
      getChart: () => chartMock,
      getCandleSeries: () => seriesMock,
    });

    overlay.setOptions({ visible: true });

    const candles = [
      { t: 1700000000, o: 90000, h: 91000, l: 89000, c: 90000, v: 10 },
      { t: 1700003600, o: 90000, h: 92000, l: 89000, c: 90500, v: 20 },
    ];

    overlay.setCandles(candles, 'BTC', '1h');
    let debug = overlay.getDebugState();
    expect(debug.visible).toBe(true);
    expect(debug.hasCandles).toBe(true);
    expect(debug.coin).toBe('BTC');

    // Update last candle
    overlay.updateLast(candles, '1h');
    debug = overlay.getDebugState();
    expect(debug.hasCandles).toBe(true);
  });

  it('renders persistent clouds anchored at origin without horizontal lines and labels without long/short', () => {
    let attachedPrimitive = null;
    let activeSeries = {
      attachPrimitive: vi.fn((p) => { attachedPrimitive = p; }),
      detachPrimitive: vi.fn((p) => { if (attachedPrimitive === p) attachedPrimitive = null; }),
      priceToCoordinate: vi.fn(() => 200),
    };
    const chartMock = {
      timeScale: () => ({
        getVisibleLogicalRange: () => ({ from: 0, to: 100 }),
        timeToIndex: vi.fn(() => 10),
        logicalToCoordinate: vi.fn((idx) => idx * 10),
      }),
    };

    const overlay = createLiquidationClustersOverlay({
      getChart: () => chartMock,
      getCandleSeries: () => activeSeries,
    });

    const liquidations = [
      { coin: 'BTC', side: 'B', px: '95000', sz: '10', value: 950000, time: 1700000000 },
    ];

    overlay.setOptions({ visible: true });
    overlay.updateLiquidations(liquidations, 'BTC');

    const ctx = {
      save: vi.fn(),
      restore: vi.fn(),
      fillRect: vi.fn(),
      strokeRect: vi.fn(),
      beginPath: vi.fn(),
      moveTo: vi.fn(),
      lineTo: vi.fn(),
      stroke: vi.fn(),
      setLineDash: vi.fn(),
      fillText: vi.fn(),
      measureText: vi.fn(() => ({ width: 80 })),
      canvas: { width: 1200, height: 600 },
    };

    const target = {
      useBitmapCoordinateSpace: vi.fn((fn) => fn({ context: ctx, horizontalPixelRatio: 1, verticalPixelRatio: 1 })),
    };

    const paneView = attachedPrimitive.paneViews()[0];
    paneView.renderer().draw(target);

    // Verify horizontal lines are NOT drawn through the cloud
    expect(ctx.setLineDash).not.toHaveBeenCalled();

    // Verify badge label does NOT contain 'Short' or 'Long'
    expect(ctx.fillText).toHaveBeenCalledWith(expect.not.stringContaining('Short'), expect.any(Number), expect.any(Number));
    expect(ctx.fillText).toHaveBeenCalledWith(expect.stringContaining('$950k'), expect.any(Number), expect.any(Number));

    // Badge should be anchored near origin: xStartPx = 10 * 10 = 100; badgeX = 104
    // badgeX = 104, badgeW = 80 + 10 = 90, badgeH = 24
    expect(ctx.fillRect).toHaveBeenCalledWith(104, expect.any(Number), 90, 24);

    // Test persistence: detaching series does not wipe clusters
    overlay.detach();
    const debugAfterDetach = overlay.getDebugState();
    expect(debugAfterDetach.clusterCount).toBe(1);

    // Recreate series (e.g. timeframe change)
    const newSeries = {
      attachPrimitive: vi.fn((p) => { attachedPrimitive = p; }),
      detachPrimitive: vi.fn(),
      priceToCoordinate: vi.fn(() => 250),
    };
    activeSeries = newSeries;

    // Attach to new series and redraw
    expect(overlay.attachIfNeeded()).toBe(true);
    expect(newSeries.attachPrimitive).toHaveBeenCalledTimes(1);

    paneView.renderer().draw(target);
    expect(ctx.fillText).toHaveBeenCalledWith(expect.stringContaining('$950k'), expect.any(Number), expect.any(Number));
  });

  it('computes 2D time and price areas and renders canvas clouds with gradients', () => {
    const candles = [
      { t: 1700000000, o: 90000, h: 90500, l: 89500, c: 90000, v: 10 },
      { t: 1700003600, o: 90000, h: 93000, l: 89800, c: 92500, v: 50 }, // Swing high at 93000
      { t: 1700007200, o: 92500, h: 92600, l: 91500, c: 92000, v: 20 },
      { t: 1700010800, o: 92000, h: 92200, l: 87000, c: 87500, v: 60 }, // Swing low at 87000
      { t: 1700014400, o: 87500, h: 90000, l: 87500, c: 89500, v: 15 },
    ];

    const clusters = computeLiquidationClusters([], 'BTC', {
      candles,
      timeframe: '1h',
      currentPrice: 89500,
      swingRadius: 1,
    });

    expect(clusters.length).toBeGreaterThanOrEqual(2);
    const pool = clusters[0];
    expect(pool.startTime).toBeGreaterThan(0);
    expect(pool.priceLow).toBeLessThan(pool.price);
    expect(pool.priceHigh).toBeGreaterThan(pool.price);

    let attachedPrimitive = null;
    const seriesMock = {
      attachPrimitive: vi.fn((p) => { attachedPrimitive = p; }),
      detachPrimitive: vi.fn(),
      priceToCoordinate: vi.fn((px) => {
        if (px >= 92000) return 100;
        if (px <= 88000) return 400;
        return 250;
      }),
    };
    const chartMock = {
      timeScale: () => ({
        timeToIndex: vi.fn((time) => (time - 1700000000) / 3600),
        logicalToCoordinate: vi.fn((idx) => idx * 50),
      }),
    };

    const overlay = createLiquidationClustersOverlay({
      getChart: () => chartMock,
      getCandleSeries: () => seriesMock,
    });

    overlay.setOptions({ visible: true });
    overlay.setCandles(candles, 'BTC', '1h');

    const gradMock = { addColorStop: vi.fn() };
    const ctx = {
      save: vi.fn(),
      restore: vi.fn(),
      fillRect: vi.fn(),
      strokeRect: vi.fn(),
      beginPath: vi.fn(),
      moveTo: vi.fn(),
      lineTo: vi.fn(),
      stroke: vi.fn(),
      fill: vi.fn(),
      setLineDash: vi.fn(),
      fillText: vi.fn(),
      measureText: vi.fn(() => ({ width: 70 })),
      createLinearGradient: vi.fn(() => gradMock),
      roundRect: vi.fn(),
      canvas: { width: 1000, height: 600 },
    };
    const target = {
      useBitmapCoordinateSpace: vi.fn((fn) => fn({ context: ctx, horizontalPixelRatio: 1, verticalPixelRatio: 1 })),
    };

    const paneView = attachedPrimitive.paneViews()[0];
    paneView.renderer().draw(target);

    // Verify canvas cloud gradient was created for the price area
    expect(ctx.createLinearGradient).toHaveBeenCalled();
    expect(gradMock.addColorStop).toHaveBeenCalledWith(0, expect.any(String));
    expect(gradMock.addColorStop).toHaveBeenCalledWith(0.5, expect.any(String));
    expect(gradMock.addColorStop).toHaveBeenCalledWith(1, expect.any(String));
  });

  it('formats large notional values in billions with short form like $2.5B, $10.5B', () => {
    expect(formatNotionalCompact(2_500_000_000)).toBe('$2.5B');
    expect(formatNotionalCompact(10_470_000_000)).toBe('$10.5B');
    expect(formatNotionalCompact(24_076_000_000)).toBe('$24.1B');
    expect(formatNotionalCompact(29_869_000_000)).toBe('$29.9B');
    expect(formatNotionalCompact(850_000_000)).toBe('$850M');
  });

  it('extends active cloud to canvasW and terminates cleared cloud at crossing candle', () => {
    const candles = [
      { t: 1700000000, o: 80000, h: 81000, l: 79000, c: 80000, v: 100 },
      { t: 1700003600, o: 80000, h: 85000, l: 79500, c: 84000, v: 500 }, // High volume node
      { t: 1700007200, o: 84000, h: 84500, l: 83000, c: 83500, v: 50 },
      { t: 1700010800, o: 83500, h: 89000, l: 83000, c: 88500, v: 200 }, // Spikes to 89000, sweeping 25x short liq (~87.2k)
      { t: 1700014400, o: 88500, h: 89200, l: 88000, c: 88500, v: 50 },
    ];

    let attachedPrimitive = null;
    const seriesMock = {
      attachPrimitive: vi.fn((p) => { attachedPrimitive = p; }),
      detachPrimitive: vi.fn(),
      priceToCoordinate: vi.fn((px) => (93000 - px) * 0.03 + 200),
    };
    const chartMock = {
      timeScale: () => ({
        timeToIndex: vi.fn((t) => (t - 1700000000) / 3600),
        logicalToCoordinate: vi.fn((idx) => idx * 100),
      }),
    };

    const overlay = createLiquidationClustersOverlay({
      getChart: () => chartMock,
      getCandleSeries: () => seriesMock,
      options: { lookbackBars: 10, swingRadius: 1 },
    });

    overlay.setOptions({ visible: true });
    overlay.setCandles(candles, 'BTC', '1h');

    const ctx = {
      save: vi.fn(),
      restore: vi.fn(),
      fillRect: vi.fn(),
      strokeRect: vi.fn(),
      beginPath: vi.fn(),
      moveTo: vi.fn(),
      lineTo: vi.fn(),
      stroke: vi.fn(),
      fill: vi.fn(),
      setLineDash: vi.fn(),
      fillText: vi.fn(),
      measureText: vi.fn(() => ({ width: 60 })),
      roundRect: vi.fn(),
      canvas: { width: 1000, height: 600 },
    };
    const target = {
      useBitmapCoordinateSpace: vi.fn((fn) => fn({ context: ctx, horizontalPixelRatio: 1, verticalPixelRatio: 1 })),
    };

    const paneView = attachedPrimitive.paneViews()[0];
    paneView.renderer().draw(target);

    // roundRect should be called to draw cloud capsules
    expect(ctx.roundRect).toHaveBeenCalled();

    // Verify stacked label format: top line has leverage tier (e.g. '10x', '25x', '50x' or 'Pool'), bottom line has notional value
    const fillTextCalls = ctx.fillText.mock.calls;
    expect(fillTextCalls.length).toBeGreaterThan(0);
    const tierBadges = fillTextCalls.filter(([text]) => /^(\u2022\s+)?(\d+x|Pool|Liq)$/.test(text));
    const notionalBadges = fillTextCalls.filter(([text]) => /^\$[\d.]+/.test(text));
    expect(tierBadges.length).toBeGreaterThan(0);
    expect(notionalBadges.length).toBeGreaterThan(0);
    for (const [text] of fillTextCalls) {
      expect(text).not.toContain('Long');
      expect(text).not.toContain('Short');
    }
  });

  describe('positionTimeDecay', () => {
    it('returns 1.0 for new candles and decays exponentially to 0.15 floor', () => {
      const now = 1700000000;
      // Immediate candle
      expect(positionTimeDecay(now, now)).toBe(1.0);
      // One half-life (72 hours)
      const halfLifeLater = now + POSITION_HALF_LIFE_SEC;
      expect(positionTimeDecay(now, halfLifeLater)).toBeCloseTo(0.50, 1);
      // Two half-lives (144 hours)
      const twoHalfLivesLater = now + POSITION_HALF_LIFE_SEC * 2;
      expect(positionTimeDecay(now, twoHalfLivesLater)).toBeCloseTo(0.25, 1);
      // Very old candle (30 days) floors at 0.05
      const oldCandle = now + 86400 * 30;
      expect(positionTimeDecay(now, oldCandle)).toBe(0.05);
    });
  });

  describe('selectBalancedLadder', () => {
    it('balances leverage tiers across 50x, 25x, and 10x rather than allowing 10x dominance', () => {
      const curPx = 84000;
      const candidates = [
        { id: '10x-1', price: 92000, leverageTier: 10, notional: 50_000_000, side: 'short', cleared: false },
        { id: '10x-2', price: 91500, leverageTier: 10, notional: 45_000_000, side: 'short', cleared: false },
        { id: '10x-3', price: 90000, leverageTier: 10, notional: 40_000_000, side: 'short', cleared: false },
        { id: '10x-4', price: 89000, leverageTier: 10, notional: 35_000_000, side: 'short', cleared: false },
        { id: '10x-5', price: 88500, leverageTier: 10, notional: 30_000_000, side: 'short', cleared: false },
        { id: '25x-1', price: 87100, leverageTier: 25, notional: 25_000_000, side: 'short', cleared: false },
        { id: '50x-1', price: 85500, leverageTier: 50, notional: 12_000_000, side: 'short', cleared: false },
        { id: 'pool-1', price: 88000, isPool: true, notional: 20_000_000, side: 'short', cleared: false },
      ];

      const selected = selectBalancedLadder(candidates, 5, curPx, true);
      expect(selected).toHaveLength(5);

      // Must include the pool/confirmed cluster
      expect(selected.some((c) => c.id === 'pool-1')).toBe(true);
      // Must include the nearest 50x
      expect(selected.some((c) => c.leverageTier === 50)).toBe(true);
      // Must include the nearest 25x
      expect(selected.some((c) => c.leverageTier === 25)).toBe(true);
    });
  });

  describe('calibrated notional realism & zombie cluster clearance isolation', () => {
    it('produces realistic perp notional scales ($1M-$100M) and isolates cleared clusters from active wicks', () => {
      // Create 50 BTC 2h bars:
      // Base turnover per bar: 3,000 BTC * $84,000 = ~$250M
      // At bar 20: volume node at 82,750 (50x short liq = 84,239; 25x short liq = 85,894)
      // At bar 35: a wick reaches high of 84,800, piercing the 50x short liq (84,239), but not the 25x (85,894)
      // Subsequent bars trade around 84,100
      const baseTime = 1700000000;
      const candles = [];
      for (let i = 0; i < 50; i++) {
        let o = 84000;
        let c = 84100;
        let h = 84400;
        let l = 83800;
        let v = 2500; // 2500 BTC turnover (~$210M)

        if (i === 20) {
          // Volume accumulation node at 82,750
          o = 82500;
          c = 82750;
          h = 83000;
          l = 82200;
          v = 6000; // ~$500M turnover
        } else if (i === 35) {
          // Wick spike piercing 50x liq (reaching 84,800)
          h = 84800;
          v = 3500;
        }

        candles.push({ t: baseTime + i * 7200, o, h, l, c, v });
      }

      const clusters = computeLiquidationClusters([], 'BTC', {
        candles,
        timeframe: '2h',
        currentPrice: 84100,
        includeSwept: true,
      });

      expect(clusters.length).toBeGreaterThan(0);

      // Verify that NO cluster has runaway notional like $53.9B or billions
      for (const cl of clusters) {
        expect(cl.notional).toBeLessThan(1_000_000_000); // Must be under $1B (typical realistic range $5M - $100M)
        expect(cl.notional).toBeGreaterThanOrEqual(100_000);
      }

      // Check swept 50x level (~84,239): it must have cleared: true and clearTime matching bar 35
      const swept50x = clusters.find(
        (c) => c.side === 'short' && Math.abs(c.price - 84239) < 200,
      );
      if (swept50x) {
        expect(swept50x.cleared).toBe(true);
        expect(swept50x.clearTime).toBe(baseTime + 35 * 7200);
      }

      // Active shorts above the wick (e.g. 85,894) must be cleared: false and clearTime: null
      const active25x = clusters.find(
        (c) => c.side === 'short' && c.price >= 85500,
      );
      if (active25x) {
        expect(active25x.cleared).toBe(false);
        expect(active25x.clearTime).toBeNull();
      }
    });
  });

  describe('resampleCandlesTo2h', () => {
    it('aggregates 1h candles into canonical 2h OHLCV buckets', () => {
      // 4 x 1h candles = 2 x 2h buckets
      // 00:00 - 01:00 UTC, 01:00 - 02:00 UTC -> 00:00 - 02:00 2h bar
      const t0 = 1700006400 * 1000; // Even 2h boundary
      const candles1h = [
        { t: t0, o: 80000, h: 80500, l: 79800, c: 80200, v: 100 },
        { t: t0 + 3600 * 1000, o: 80200, h: 81000, l: 80100, c: 80800, v: 150 },
        { t: t0 + 7200 * 1000, o: 80800, h: 81200, l: 80600, c: 80900, v: 120 },
        { t: t0 + 10800 * 1000, o: 80900, h: 81500, l: 80700, c: 81400, v: 180 },
      ];

      const resampled = resampleCandlesTo2h(candles1h);
      expect(resampled).toHaveLength(2);

      // First 2h bucket:
      // Open from bar 1 (80000), High is max(80500, 81000) = 81000, Low is min(79800, 80100) = 79800, Close from bar 2 (80800), Volume = 250
      expect(resampled[0].t).toBe(t0);
      expect(resampled[0].o).toBe(80000);
      expect(resampled[0].h).toBe(81000);
      expect(resampled[0].l).toBe(79800);
      expect(resampled[0].c).toBe(80800);
      expect(resampled[0].v).toBe(250);
      expect(resampled[0].i).toBe('2h');

      // Second 2h bucket:
      expect(resampled[1].t).toBe(t0 + 7200 * 1000);
      expect(resampled[1].o).toBe(80800);
      expect(resampled[1].h).toBe(81500);
      expect(resampled[1].l).toBe(80600);
      expect(resampled[1].c).toBe(81400);
      expect(resampled[1].v).toBe(300);
    });

    it('aggregates 15m candles into canonical 2h OHLCV buckets', () => {
      const t0 = 1700006400 * 1000;
      const candles15m = [];
      for (let i = 0; i < 8; i++) {
        candles15m.push({
          t: t0 + i * 900 * 1000,
          o: 80000 + i * 10,
          h: 80050 + i * 10,
          l: 79950 + i * 10,
          c: 80020 + i * 10,
          v: 25,
        });
      }

      const resampled = resampleCandlesTo2h(candles15m);
      expect(resampled).toHaveLength(1);
      expect(resampled[0].t).toBe(t0);
      expect(resampled[0].o).toBe(80000);
      expect(resampled[0].c).toBe(80090);
      expect(resampled[0].v).toBe(200);
    });
  });

  describe('cross-timeframe stability and canonical resolution', () => {
    it('maintains identical cluster levels and notional numbers across timeframe switches', () => {
      // Create 50 2h candles with structural swings and volume accumulation
      const baseTime = 1700000000;
      const candles2h = [];
      for (let i = 0; i < 50; i++) {
        let o = 84000;
        let c = 84100;
        let h = 84500;
        let l = 83500;
        let v = 2500;
        if (i === 15) {
          h = 86500;
          v = 7000;
        } else if (i === 30) {
          l = 82000;
          v = 8000;
        }
        candles2h.push({
          t: (baseTime + i * 7200) * 1000,
          o,
          h,
          l,
          c,
          v,
        });
      }

      // Create 1d candles representing the same period (e.g. ~4 days = 4 candles)
      const candles1d = [];
      for (let i = 0; i < 4; i++) {
        candles1d.push({
          t: (baseTime + i * 86400) * 1000,
          o: 84000,
          h: 84500,
          l: 83500,
          c: 84100,
          v: 36000, // 12x 2h volume
        });
      }

      let attachedPrimitive = null;
      const seriesMock = {
        attachPrimitive: vi.fn((p) => { attachedPrimitive = p; }),
        detachPrimitive: vi.fn((p) => { if (attachedPrimitive === p) attachedPrimitive = null; }),
        priceToCoordinate: vi.fn((price) => price),
      };
      const chartMock = {
        timeScale: () => ({
          getVisibleLogicalRange: () => ({ from: 0, to: 100 }),
          logicalToCoordinate: vi.fn((idx) => idx * 10),
        }),
      };

      const overlay = createLiquidationClustersOverlay({
        getChart: () => chartMock,
        getCandleSeries: () => seriesMock,
      });
      overlay.setOptions({ visible: true });

      // Step 1: Render on 2h chart
      overlay.updateLiquidations([], 'BTC', candles2h, '2h');
      const debug2h = overlay.getDebugState();
      expect(debug2h.clusterCount).toBeGreaterThan(0);
      const clusters2h = [...overlay.getClusters()];

      // Step 2: Switch timeframe to 1d, providing canonicalCandles (or relying on cached 2h)
      overlay.updateLiquidations([], 'BTC', candles1d, '1d', { canonicalCandles: candles2h });
      const debug1d = overlay.getDebugState();
      expect(debug1d.clusterCount).toBe(debug2h.clusterCount);
      const clusters1d = overlay.getClusters();

      // Cluster levels and notionals must be 100% IDENTICAL
      for (let i = 0; i < clusters2h.length; i++) {
        expect(clusters1d[i].price).toBeCloseTo(clusters2h[i].price, 2);
        expect(clusters1d[i].notional).toBeCloseTo(clusters2h[i].notional, 0);
        expect(clusters1d[i].side).toBe(clusters2h[i].side);
      }

      // Step 3: Switch timeframe to 15m (simulating intraday view)
      const candles15m = [];
      for (let i = 0; i < 40; i++) {
        candles15m.push({
          t: (baseTime + i * 900) * 1000,
          o: 84000,
          h: 84200,
          l: 83900,
          c: 84100,
          v: 375,
        });
      }
      overlay.updateLiquidations([], 'BTC', candles15m, '15m');
      const debug15m = overlay.getDebugState();
      expect(debug15m.clusterCount).toBe(debug2h.clusterCount);
      const clusters15m = overlay.getClusters();

      for (let i = 0; i < clusters2h.length; i++) {
        expect(clusters15m[i].price).toBeCloseTo(clusters2h[i].price, 2);
        expect(clusters15m[i].notional).toBeCloseTo(clusters2h[i].notional, 0);
      }
    });
  });

  describe('cumulative heatmap and liquidity balance profile', () => {
    it('renders cumulative heatmap bars and liquidity balance HUD to the right of current bar', () => {
      let attachedPrimitive = null;
      const seriesMock = {
        attachPrimitive: vi.fn((p) => { attachedPrimitive = p; }),
        detachPrimitive: vi.fn(),
        priceToCoordinate: vi.fn((price) => (100000 - price) / 100),
      };
      const chartMock = {
        timeScale: () => ({
          getVisibleLogicalRange: () => ({ from: 0, to: 100 }),
          logicalToCoordinate: vi.fn((idx) => idx * 10),
        }),
      };

      const overlay = createLiquidationClustersOverlay({
        getChart: () => chartMock,
        getCandleSeries: () => seriesMock,
      });

      const baseTime = 1700000000;
      const candles = [];
      for (let i = 0; i < 50; i++) {
        let h = 84500;
        let l = 83500;
        let v = 2500;
        if (i === 15) { h = 87000; v = 7000; }
        if (i === 30) { l = 81000; v = 8000; }
        candles.push({
          t: (baseTime + i * 7200) * 1000,
          o: 84000,
          h,
          l,
          c: 84100,
          v,
        });
      }

      overlay.setOptions({ visible: true, showHeatmap: true });
      overlay.updateLiquidations([], 'BTC', candles, '2h');

      const debug = overlay.getDebugState();
      expect(debug.showHeatmap).toBe(true);

      const ctx = {
        save: vi.fn(),
        restore: vi.fn(),
        fillRect: vi.fn(),
        strokeRect: vi.fn(),
        beginPath: vi.fn(),
        moveTo: vi.fn(),
        lineTo: vi.fn(),
        stroke: vi.fn(),
        fillText: vi.fn(),
        measureText: vi.fn(() => ({ width: 40 })),
      };
      const target = {
        useBitmapCoordinateSpace: vi.fn((fn) => fn({ context: ctx, horizontalPixelRatio: 1, verticalPixelRatio: 1 })),
      };

      const paneView = attachedPrimitive.paneViews()[0];
      paneView.renderer().draw(target);

      const fillTextCalls = ctx.fillText.mock.calls.map(([text]) => String(text));

      // 1. Must render cumulative labels with 'Σ$'
      const cumLabels = fillTextCalls.filter((t) => t.startsWith('Σ$'));
      expect(cumLabels.length).toBeGreaterThan(0);

      // 2. Total delta with percent at current price (▲ / ▼) should NOT be rendered
      const shortSummaries = fillTextCalls.filter((t) => t.includes('▲'));
      const longSummaries = fillTextCalls.filter((t) => t.includes('▼'));
      expect(shortSummaries.length).toBe(0);
      expect(longSummaries.length).toBe(0);

      // 3. Test toggling heatmap off via setHeatmapVisible
      overlay.setHeatmapVisible(false);
      expect(overlay.getDebugState().showHeatmap).toBe(false);
    });
  });

  describe('mathematical hardening & edge case verifications', () => {
    it('handles sparse/malformed candles with nulls and NaNs gracefully in resampleCandlesTo2h', () => {
      const t0 = 1700006400 * 1000;
      const malformed = [
        null,
        undefined,
        { t: 0, o: 80000, h: 81000, l: 79000, c: 80500, v: 10 },
        { t: t0, o: NaN, h: 81000, l: 79000, c: 80500, v: 10 }, // NaN open
        { t: t0 + 1000, o: 80000, h: 80500, l: 79500, c: 80200, v: 50 },
        { t: t0 + 3600 * 1000, o: 80200, h: 81000, l: 80100, c: 80800, v: 60 },
      ];

      const resampled = resampleCandlesTo2h(malformed);
      expect(resampled).toHaveLength(1);
      expect(resampled[0].t).toBe(t0);
      expect(resampled[0].o).toBe(80000);
      expect(resampled[0].h).toBe(81000);
      expect(resampled[0].l).toBe(79500);
      expect(resampled[0].c).toBe(80800);
      expect(resampled[0].v).toBe(110);
    });

    it('tolerates sparse sweepCheckBars containing nulls without throwing', () => {
      const baseTime = 1700000000;
      const candles = [
        { t: baseTime, o: 90000, h: 90500, l: 89500, c: 90000, v: 10 },
        null,
        { t: baseTime + 3600, o: 90000, h: 93000, l: 89800, c: 92500, v: 50 },
        undefined,
        { t: baseTime + 7200, o: 92500, h: 92600, l: 91500, c: 92000, v: 20 },
        { t: baseTime + 10800, o: 92000, h: 92200, l: 87000, c: 87500, v: 60 },
        { t: baseTime + 14400, o: 87500, h: 90000, l: 87500, c: 89500, v: 15 },
      ];

      expect(() => {
        computeLiquidationClusters([], 'BTC', {
          candles,
          timeframe: '1h',
          currentPrice: 89500,
          swingRadius: 1,
        });
      }).not.toThrow();
    });

    it('preserves the highest leverage tier when merging candidate clusters', () => {
      // Bar at 80,000 generates 50x (81,440), 25x (83,040), 10x (87,600)
      // Second bar at 80,100 generates 50x (81,541.8), 25x (83,143.8)
      // The 50x clusters (within 0.3% of each other) should preserve 50x tier
      const candles = [
        { t: 1700000000, o: 80000, h: 80200, l: 79800, c: 80000, v: 10000 },
        { t: 1700007200, o: 80000, h: 80300, l: 79900, c: 80100, v: 10000 },
        { t: 1700014400, o: 80100, h: 80200, l: 79900, c: 80050, v: 500 },
        { t: 1700021600, o: 80050, h: 80150, l: 79950, c: 80000, v: 500 },
        { t: 1700028800, o: 80000, h: 80100, l: 79900, c: 80000, v: 500 },
        { t: 1700036000, o: 80000, h: 80100, l: 79900, c: 80000, v: 500 },
        { t: 1700043200, o: 80000, h: 80100, l: 79900, c: 80000, v: 500 },
      ];

      const clusters = computeLiquidationClusters([], 'BTC', {
        candles,
        timeframe: '2h',
        currentPrice: 80000,
        clusterThresholdPct: 0.005, // 0.5% tolerance to merge 81,440 and 81,542
      });

      const cluster50 = clusters.find((c) => Math.abs(c.price - 81500) < 200);
      expect(cluster50).toBeTruthy();
      expect(cluster50.leverageTier).toBe(50);
    });

    it('returns deterministically sorted ladder even when cluster count <= maxCount', () => {
      const candidates = [
        { id: '1', price: 90000, notional: 100000, side: 'short', cleared: true },
        { id: '2', price: 91000, notional: 500000, side: 'short', cleared: false },
        { id: '3', price: 92000, notional: 200000, side: 'short', cleared: false },
      ];

      const selected = selectBalancedLadder(candidates, 5, 89000, true);
      expect(selected).toHaveLength(3);
      // Active first, then by notional descending
      expect(selected[0].id).toBe('2'); // 500k active
      expect(selected[1].id).toBe('3'); // 200k active
      expect(selected[2].id).toBe('1'); // 100k cleared
    });
  });
});




it('keeps external ETF dollar context out of index price clusters', () => {
 const event={coin:'xyz:SP500',side:'Sell',px:'500',sz:'2',value:1000,time:1700000000,venue:'bybit',originalSymbol:'SPYUSDT',priceKind:'bankruptcy',priceComparable:false};
 expect(computeLiquidationClusters([event],'xyz:SP500')).toEqual([]);
 expect(computeLiquidationClusters([{...event,px:'5000',priceComparable:true}],'xyz:SP500')).toHaveLength(1);
 expect(event.value).toBe(1000);
});
