/** @vitest-environment jsdom */

import { describe, expect, it, vi } from 'vitest';
import { resetColorPalette, setPaletteColor } from '../../services/color-palette.js';
import { AppState } from '../../state/store.js';

describe('lightweight chart theme', () => {
  it('refreshes dimmed base colors when changing to the Renko contrast factor', async () => {
    const previous = AppState.ui.candleOverlay;
    const { applyThemeIfNeeded, buildThemeOptions } = await import('../lightweight-chart-theme.js');
    const buildTheme = () => buildThemeOptions({ colorType: { Solid: 'solid' }, crosshairMode: { Normal: 0 } });
    try {
      AppState.ui.candleOverlay = { mode: 'heikinAshi', baseCandles: 'dimmed', contrast: 0.5 };
      const baseline = buildTheme();
      AppState.ui.candleOverlay.mode = 'renko';
      const candleSeries = { applyOptions: vi.fn() };
      expect(applyThemeIfNeeded({ chart: { applyOptions: vi.fn() }, candleSeries, lastThemeKey: baseline.key, buildTheme }).changed).toBe(true);
      expect(candleSeries.applyOptions.mock.calls[0][0].upColor).not.toBe(baseline.candles.upColor);
    } finally {
      AppState.ui.candleOverlay = previous;
    }
  });

  it('keeps layout toggles from reapplying colors while detecting floor changes', async () => {
    document.body.className = '';
    const { applyThemeIfNeeded, buildThemeOptions } = await import('../lightweight-chart-theme.js');
    const buildTheme = () => buildThemeOptions({ colorType: { Solid: 'solid' }, crosshairMode: { Normal: 0 } });
    const chart = { applyOptions: vi.fn() };
    const candleSeries = { applyOptions: vi.fn() };
    const baseline = buildTheme();
    try {
      document.body.classList.add('movers-collapsed');
      expect(applyThemeIfNeeded({ chart, candleSeries, lastThemeKey: baseline.key, buildTheme }).changed).toBe(false);
      expect(chart.applyOptions).not.toHaveBeenCalled();
      expect(candleSeries.applyOptions).not.toHaveBeenCalled();
      document.body.style.backgroundColor = 'rgb(20, 30, 40)';
      expect(applyThemeIfNeeded({ chart, candleSeries, lastThemeKey: baseline.key, buildTheme }).changed).toBe(true);
      expect(chart.applyOptions.mock.calls[0][0].layout.background.color).toBe('rgb(20, 30, 40)');
    } finally {
      document.body.className = '';
      document.body.style.backgroundColor = '';
    }
  });

  it('enables stable time-scale edge behavior for lightweight charts', async () => {
    document.body.className = '';
    const {
      buildThemeOptions,
      calculateChartConflationFactor,
    } = await import('../lightweight-chart-theme.js');

    const theme = buildThemeOptions({
      colorType: { Solid: 'solid' },
      crosshairMode: { Normal: 0 },
    });

    expect(theme.chart.autoSize).toBe(true);
    expect(theme.chart.layout.attributionLogo).toBe(false);
    expect(theme.chart.timeScale).toEqual(
      expect.objectContaining({
        rightOffset: 5,
        // fixLeftEdge stays off so panning back streams in history smoothly
        // instead of hitting a wall at the oldest loaded bar.
        fixLeftEdge: false,
        fixRightEdge: false,
        rightBarStaysOnScroll: true,
        lockVisibleTimeRangeOnResize: true,
        minBarSpacing: 0.5,
        barSpacing: 8,
        maxBarSpacing: 25,
        enableConflation: true,
        conflationThresholdFactor: 1,
        precomputeConflationOnInit: false,
      })
    );
    expect(theme.chart.handleScroll).toEqual(
      expect.objectContaining({
        horzTouchDrag: true,
        vertTouchDrag: true,
      })
    );
    expect(theme.chart.handleScale).toEqual(
      expect.objectContaining({
        pinch: true,
      })
    );
    expect(calculateChartConflationFactor(1, 1)).toBe(1);
    expect(calculateChartConflationFactor(0.4, 1)).toBe(2);
    expect(calculateChartConflationFactor(0.1, 1)).toBe(8);
    expect(calculateChartConflationFactor(0.1, 2)).toBe(4);
  });

  it('does not reapply navigation options during a palette refresh', async () => {
    resetColorPalette();
    document.body.className = '';
    const applyOptions = vi.fn();
    const candleApply = vi.fn();
    const { applyThemeIfNeeded, buildThemeOptions } = await import('../lightweight-chart-theme.js');
    const buildTheme = () => buildThemeOptions({
      colorType: { Solid: 'solid' },
      crosshairMode: { Normal: 0 },
    });

    const result = applyThemeIfNeeded({
      chart: { applyOptions },
      candleSeries: { applyOptions: candleApply },
      lastThemeKey: 'stale-key',
      buildTheme,
    });

    expect(result.changed).toBe(true);
    expect(applyOptions).toHaveBeenCalledTimes(1);
    const applied = applyOptions.mock.calls[0][0];
    expect(applied).not.toHaveProperty('timeScale');
    expect(applied).not.toHaveProperty('handleScroll');
    expect(applied).not.toHaveProperty('handleScale');
    expect(applied.layout).toEqual(expect.objectContaining({ attributionLogo: false }));
    expect(candleApply).toHaveBeenCalledTimes(1);

    setPaletteColor('chartCrosshair', '#12345680');
    const refreshed = applyThemeIfNeeded({
      chart: { applyOptions },
      candleSeries: { applyOptions: candleApply },
      lastThemeKey: result.themeKey,
      buildTheme,
    });
    expect(refreshed.changed).toBe(true);
    expect(applyOptions.mock.calls[1][0].crosshair.vertLine.color).toBe('#12345680');
    expect(applyOptions.mock.calls[1][0]).not.toHaveProperty('timeScale');
    resetColorPalette();
  });
});
