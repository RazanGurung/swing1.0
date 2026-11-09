import { describe, expect, it, vi } from 'vitest';
import { resetColorPalette, setPaletteColor } from '../../services/color-palette.js';
import { computeNySessionBreakoutBoxes, createNySessionBreakoutOverlay, isNewYorkSession } from '../ny-session-breakout.js';

const candle = (time, high, low) => ({ t: time, h: String(high), l: String(low) });
const utc = (year, month, day, hour, minute = 0) => Date.UTC(year, month - 1, day, hour, minute) / 1000;

describe('NY session breakout boxes', () => {
  it('uses New York weekdays and adjusts the session for daylight saving time', () => {
    expect(isNewYorkSession(utc(2024, 1, 2, 14, 29))).toBe(false);
    expect(isNewYorkSession(utc(2024, 1, 2, 14, 30))).toBe(true);
    expect(isNewYorkSession(utc(2024, 1, 2, 21))).toBe(false);
    expect(isNewYorkSession(utc(2024, 7, 2, 13, 30))).toBe(true);
    expect(isNewYorkSession(utc(2024, 7, 2, 20))).toBe(false);
    expect(isNewYorkSession(utc(2024, 7, 6, 14, 30))).toBe(false);
  });

  it('tracks separate high and low breakouts until the next New York session', () => {
    const firstOff = utc(2024, 1, 2, 21);
    const secondOff = utc(2024, 1, 2, 22);
    const thirdOff = utc(2024, 1, 2, 23);
    const boxes = computeNySessionBreakoutBoxes([
      candle(utc(2024, 1, 2, 14, 30), 101, 98),
      candle(utc(2024, 1, 2, 15), 105, 95),
      candle(utc(2024, 1, 2, 20, 30), 103, 97),
      candle(firstOff, 110, 98),
      candle(secondOff, 100, 90),
      candle(thirdOff, 113, 91),
      candle(utc(2024, 1, 3, 14, 30), 104, 96),
    ]);

    expect(boxes).toEqual([
      { side: 'above', leftTime: firstOff, rightTime: thirdOff, top: 113, bottom: 105 },
      { side: 'below', leftTime: secondOff, rightTime: thirdOff, top: 95, bottom: 90 },
    ]);
  });

  it('waits for a completed NY session before drawing boxes', () => {
    const boxes = computeNySessionBreakoutBoxes([
      candle(utc(2024, 1, 2, 13), 200, 50),
      candle(utc(2024, 1, 2, 14), 210, 40),
    ]);
    expect(boxes).toEqual([]);
  });

  it('renders with editable palette colors and detaches when disabled', () => {
    resetColorPalette();
    const rows = [
      candle(utc(2024, 1, 2, 14, 30), 105, 95),
      candle(utc(2024, 1, 2, 21), 110, 98),
    ];
    let primitive;
    const detachPrimitive = vi.fn();
    const series = {
      attachPrimitive(value) {
        primitive = value;
        value.attached({ requestUpdate: vi.fn() });
      },
      detachPrimitive,
      priceToCoordinate: (price) => 200 - price,
    };
    const indexByTime = new Map(rows.map((row, index) => [row.t, index]));
    const chart = { timeScale: () => ({
      timeToIndex: (time) => indexByTime.get(time) ?? null,
      logicalToCoordinate: (index) => index * 10,
    }) };
    const overlay = createNySessionBreakoutOverlay({
      getChart: () => chart,
      getCandleSeries: () => series,
    });
    overlay.setOptions({ visible: true });
    overlay.setCandles(rows, 'BTC', '30m');
    expect(overlay.getDebugState().boxCount).toBe(1);

    const fills = [];
    const context = {
      fillRect: vi.fn(function () { fills.push(this.fillStyle); }),
      strokeRect: vi.fn(),
    };
    const target = {
      useBitmapCoordinateSpace: (render) => render({ context, horizontalPixelRatio: 1, verticalPixelRatio: 1 }),
    };
    primitive.paneViews()[0].renderer().draw(target);
    expect(fills).toEqual(['rgba(255,80,80,0.15)']);
    expect(context.strokeRect).toHaveBeenCalledOnce();

    setPaletteColor('nyBreakoutAbove', '#123456');
    overlay.applyTheme();
    primitive.paneViews()[0].renderer().draw(target);
    expect(fills.at(-1)).toBe('rgba(18,52,86,0.15)');

    setPaletteColor('nyBreakoutAbove', '#12345680');
    overlay.applyTheme();
    primitive.paneViews()[0].renderer().draw(target);
    expect(fills.at(-1)).toBe('rgba(18,52,86,0.5)');

    setPaletteColor('nyBreakoutAbove', '#123456ff');
    overlay.applyTheme();
    primitive.paneViews()[0].renderer().draw(target);
    expect(fills.at(-1)).toBe('rgba(18,52,86,1)');

    setPaletteColor('nyBreakoutAbove', '#12345600');
    overlay.applyTheme();
    primitive.paneViews()[0].renderer().draw(target);
    expect(fills.at(-1)).toBe('rgba(18,52,86,0)');

    overlay.setOptions({ visible: false });
    expect(detachPrimitive).toHaveBeenCalledWith(primitive);
    expect(overlay.getDebugState().boxCount).toBe(0);
    resetColorPalette();
  });
});
