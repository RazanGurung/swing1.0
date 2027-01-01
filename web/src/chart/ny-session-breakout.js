import { colorOpacity, colorWithAlpha, getPaletteColor } from '../services/color-palette.js';

const nyClock = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York',
  weekday: 'short',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
});

function seconds(time) {
  const value = Number(time);
  if (!Number.isFinite(value) || value <= 0) return 0;
  return value >= 100_000_000_000 ? Math.floor(value / 1000) : Math.floor(value);
}

export function isNewYorkSession(time) {
  const t = seconds(time);
  if (!t) return false;
  const parts = nyClock.formatToParts(new Date(t * 1000));
  const get = (type) => parts.find((part) => part.type === type)?.value;
  const day = get('weekday');
  if (day === 'Sat' || day === 'Sun') return false;
  const minute = Number(get('hour')) * 60 + Number(get('minute'));
  return minute >= 9 * 60 + 30 && minute < 16 * 60;
}

// Each side keeps one box for the entire off-session, matching the Pine logic.
// A later break raises/lowers its price edge; its right edge follows the last
// outside-session bar, including bars that return inside the NY range.
export function computeNySessionBreakoutBoxes(candles) {
  const boxes = [];
  let nyHigh = NaN;
  let nyLow = NaN;
  let referenceHigh = NaN;
  let referenceLow = NaN;
  let above = null;
  let below = null;
  let active = false;
  let previousSession = false;
  let previousTime = 0;

  for (const candle of Array.isArray(candles) ? candles : []) {
    const time = seconds(candle?.t);
    const high = Number(candle?.h);
    const low = Number(candle?.l);
    if (!time || !Number.isFinite(high) || !Number.isFinite(low) || high < low) continue;
    const inSession = isNewYorkSession(time);

    if (inSession && !previousSession) {
      if (above) above.rightTime = previousTime;
      if (below) below.rightTime = previousTime;
      above = null;
      below = null;
      active = false;
      nyHigh = high;
      nyLow = low;
    } else if (inSession) {
      nyHigh = Math.max(nyHigh, high);
      nyLow = Math.min(nyLow, low);
    }

    if (!inSession && previousSession && Number.isFinite(nyHigh) && Number.isFinite(nyLow)) {
      referenceHigh = nyHigh;
      referenceLow = nyLow;
      active = true;
    }

    if (!inSession && active) {
      if (high > referenceHigh) {
        if (!above) {
          above = { side: 'above', leftTime: time, rightTime: time, top: high, bottom: referenceHigh };
          boxes.push(above);
        } else {
          above.top = Math.max(above.top, high);
          above.rightTime = time;
        }
      } else if (above) {
        above.rightTime = previousTime;
      }

      if (low < referenceLow) {
        if (!below) {
          below = { side: 'below', leftTime: time, rightTime: time, top: referenceLow, bottom: low };
          boxes.push(below);
        } else {
          below.bottom = Math.min(below.bottom, low);
          below.rightTime = time;
        }
      } else if (below) {
        below.rightTime = previousTime;
      }
    }

    previousSession = inSession;
    previousTime = time;
  }
  return boxes.slice(-500);
}

export function createNySessionBreakoutOverlay({ getChart, getCandleSeries } = {}) {
  if (typeof getChart !== 'function' || typeof getCandleSeries !== 'function') {
    throw new Error('createNySessionBreakoutOverlay requires getChart and getCandleSeries');
  }

  let chart = null;
  let series = null;
  let requestUpdate = null;
  let visible = false;
  let lastKey = '';
  let boxes = [];
  let colors = {};

  function redraw() {
    try { requestUpdate?.(); } catch {}
  }

  function applyTheme() {
    const above = getPaletteColor('nyBreakoutAbove');
    const below = getPaletteColor('nyBreakoutBelow');
    const aboveAlpha = Number(colorOpacity(above).toFixed(2));
    const belowAlpha = Number(colorOpacity(below).toFixed(2));
    colors = {
      aboveFill: colorWithAlpha(above.slice(0, 7), aboveAlpha),
      aboveBorder: colorWithAlpha(above.slice(0, 7), Math.min(1, aboveAlpha * 2)),
      belowFill: colorWithAlpha(below.slice(0, 7), belowAlpha),
      belowBorder: colorWithAlpha(below.slice(0, 7), Math.min(1, belowAlpha * 2)),
    };
    redraw();
  }

  function draw(target) {
    if (!chart || !series || !visible || boxes.length === 0) return;
    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hpr, verticalPixelRatio: vpr }) => {
      const scale = chart.timeScale();
      for (const box of boxes) {
        const leftIndex = scale.timeToIndex(box.leftTime, true);
        const rightIndex = scale.timeToIndex(box.rightTime, true);
        if (leftIndex == null || rightIndex == null) continue;
        const left = scale.logicalToCoordinate(leftIndex);
        const right = scale.logicalToCoordinate(rightIndex);
        if (left == null || right == null) continue;
        const next = scale.logicalToCoordinate(rightIndex + 1);
        const previous = scale.logicalToCoordinate(leftIndex - 1);
        const barWidth = next != null ? Math.abs(next - right)
          : previous != null ? Math.abs(left - previous) : 6;
        const x = (Math.min(left, right) - barWidth / 2) * hpr;
        const width = Math.max(1, (Math.abs(right - left) + barWidth) * hpr);
        const yTop = series.priceToCoordinate(box.top);
        const yBottom = series.priceToCoordinate(box.bottom);
        if (yTop == null || yBottom == null) continue;
        const y = Math.min(yTop, yBottom) * vpr;
        const height = Math.max(1, Math.abs(yBottom - yTop) * vpr);
        ctx.fillStyle = box.side === 'above' ? colors.aboveFill : colors.belowFill;
        ctx.fillRect(x, y, width, height);
        ctx.strokeStyle = box.side === 'above' ? colors.aboveBorder : colors.belowBorder;
        ctx.lineWidth = Math.max(1, vpr);
        ctx.strokeRect(x, y, width, height);
      }
    });
  }

  const view = { zOrder: () => 'bottom', renderer: () => ({ draw }) };
  const primitive = {
    attached(params) { requestUpdate = params?.requestUpdate || null; },
    detached() { requestUpdate = null; },
    updateAllViews() {},
    paneViews: () => [view],
  };

  function detach() {
    if (series?.detachPrimitive) {
      try { series.detachPrimitive(primitive); } catch {}
    }
    chart = null;
    series = null;
    requestUpdate = null;
    boxes = [];
    lastKey = '';
  }

  function attach() {
    const nextChart = getChart();
    const nextSeries = getCandleSeries();
    if (!visible || !nextChart || !nextSeries) return false;
    if (chart === nextChart && series === nextSeries) return true;
    detach();
    if (typeof nextSeries.attachPrimitive !== 'function') return false;
    try {
      nextSeries.attachPrimitive(primitive);
      chart = nextChart;
      series = nextSeries;
      applyTheme();
      return true;
    } catch (error) {
      console.warn('[ny-session-breakout] attach failed:', error);
      detach();
      return false;
    }
  }

  function setOptions(options = {}) {
    visible = options.visible === true;
    if (!visible) detach();
  }

  function setCandles(candles, coin = '', timeframe = '', revision = 0) {
    if (!attach()) return;
    const rows = Array.isArray(candles) ? candles : [];
    const first = rows[0];
    const last = rows[rows.length - 1];
    const key = [coin, timeframe, revision, rows.length, first?.t, last?.t, last?.h, last?.l].join(':');
    if (key === lastKey) return;
    lastKey = key;
    boxes = computeNySessionBreakoutBoxes(rows);
    redraw();
  }

  return {
    setOptions,
    setCandles,
    updateLast: setCandles,
    applyTheme,
    detach,
    getDebugState: () => ({ attached: Boolean(chart && series), visible, boxCount: boxes.length, colors: { ...colors } }),
  };
}
