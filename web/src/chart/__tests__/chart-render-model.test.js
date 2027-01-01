import { describe, expect, it, vi } from 'vitest';

import {
  buildLightweightRenderModel,
  getChartRuntime,
} from '../chart-render-model.js';

describe('chart render model', () => {
  it('builds a runtime snapshot from app state', () => {
    const runtime = getChartRuntime({
      appState: {
        trading: {
          currentCoin: 'BTC',
          currentTimeframe: '1m',
          currentPrice: 101,
        },
        ui: {},
        market: {
          candles: [{ t: 1 }],
          allMids: { BTC: 101 },
        },
      },
      scalePreviewLevels: [{ id: 'preview-1' }],
    });

    expect(runtime).toEqual(
      expect.objectContaining({
        currentCoin: 'BTC',
        currentTimeframe: '1m',
        currentPrice: 101,
        scalePreviewLevels: [{ id: 'preview-1' }],
      })
    );
  });

  it('builds a lightweight render model and returns the next render flags', () => {
    const syncOrderLines = vi.fn();
    const syncPositionLines = vi.fn();
    const syncPreviewLines = vi.fn();
    const syncOrderLabels = vi.fn();
    const syncPositionLabels = vi.fn();
    const syncLivePriceLine = vi.fn();

    const result = buildLightweightRenderModel({
      ctx: { clearRect: vi.fn() },
      width: 800,
      height: 400,
      runtime: {
        currentCoin: 'BTC',
        currentTimeframe: '1m',
        currentPrice: 105,
        candles: [
          { t: 1, o: '99', h: '101', l: '98', c: '100' },
          { t: 2, o: '100', h: '103', l: '99', c: '102' },
        ],
        allMids: { BTC: 105 },
        scalePreviewLevels: [{ id: 'preview-1' }],
      },
      candles: [
        { t: 1, o: '99', h: '101', l: '98', c: '100' },
        { t: 2, o: '100', h: '105', l: '99', c: '105' },
      ],
      overlayState: { shouldShowOverlay: false },
      levels: {
        positions: [{ price: 101 }],
        orders: [{ price: 100 }],
        liquidations: [{ price: 95 }],
        levels: [{ price: 104 }],
      },
      needsFitContent: true,
      syncOrderLines,
      syncPositionLines,
      syncPreviewLines,
      syncOrderLabels,
      syncPositionLabels,
      syncLivePriceLine,
    });

    // syncLightweightChart is the caller's responsibility (buildRenderModel
    // in chart-render.js), not buildLightweightRenderModel's. The price-line
    // / overlay-line sync calls remain owned by this function.
    expect(syncOrderLines).toHaveBeenCalledWith([{ price: 100 }]);
    expect(syncPositionLines).toHaveBeenCalledWith([{ price: 101 }], [{ price: 95 }]);
    expect(syncPreviewLines).toHaveBeenCalledWith([{ id: 'preview-1' }]);
    expect(syncOrderLabels).toHaveBeenCalledWith([{ price: 100 }], 'BTC');
    expect(syncPositionLabels).toHaveBeenCalledWith([{ price: 101 }], 'BTC');
    expect(syncLivePriceLine).toHaveBeenCalledWith(105, 100);
    expect(result.nextNeedsFitContent).toBe(false);
    expect(result.nextForceVisibleRangeSync).toBe(false);
    expect(result.model).toEqual(
      expect.objectContaining({
        W: 800,
        H: 400,
        loading: false,
      })
    );
  });

});
