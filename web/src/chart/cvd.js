import { normalizeTimestamp } from '../utils/candle-time.js';
const POSITIVE_COLOR = 'rgba(34,204,230,0.70)';
const NEGATIVE_COLOR = 'rgba(255,80,80,0.70)';
const NEUTRAL_COLOR  = 'rgba(150,150,150,0.40)';

const DEFAULT_PALETTE = Object.freeze({
  positive: POSITIVE_COLOR,
  negative: NEGATIVE_COLOR,
  neutral:  NEUTRAL_COLOR,
});

const CANONICAL_WEEKLY_ANCHOR = '1W-MON00';
const LEGACY_WEEKLY_ANCHOR = '1W-MON14';
const WEEK_SECONDS = 7 * 24 * 60 * 60;
const MONDAY_EPOCH_OFFSET_SECONDS = 4 * 24 * 60 * 60;

// Unix epoch (1970-01-01) was a Thursday. Shifting by four days makes the
// integer week boundary Monday 00:00 UTC for anchored CVD.
function mondayUtcWeekStart(timeSeconds) {
  return Math.floor((timeSeconds - MONDAY_EPOCH_OFFSET_SECONDS) / WEEK_SECONDS)
    * WEEK_SECONDS + MONDAY_EPOCH_OFFSET_SECONDS;
}

function normalizeCvdAnchorTimeframe(timeframe = '1D') {
  const raw = String(timeframe || '1D');
  const upper = raw.toUpperCase();
  if (
    upper === CANONICAL_WEEKLY_ANCHOR ||
    upper === LEGACY_WEEKLY_ANCHOR ||
    upper === '1W' ||
    upper === 'W' ||
    upper === 'WEEKLY' ||
    upper === 'WEEK'
  ) {
    return CANONICAL_WEEKLY_ANCHOR;
  }
  return raw;
}

function getStartOfPeriod(timeSeconds, timeframe) {
  const tf = normalizeCvdAnchorTimeframe(timeframe || '1D').toUpperCase();
  if (tf === 'CONTINUOUS' || tf === 'NONE') return 0;
  if (tf === CANONICAL_WEEKLY_ANCHOR || tf === LEGACY_WEEKLY_ANCHOR) {
    return mondayUtcWeekStart(timeSeconds);
  }
  const date = new Date(timeSeconds * 1000);
  if (tf === '1M' || tf === 'M' || tf === 'MONTHLY') {
    date.setUTCDate(1);
    date.setUTCHours(0, 0, 0, 0);
  } else {
    date.setUTCHours(0, 0, 0, 0);
  }
  return Math.floor(date.getTime() / 1000);
}

function isCustomAnchorTimeframe(timeframe) {
  const tf = (timeframe || '').toUpperCase();
  return tf === 'CUSTOM' || tf === 'MANUAL' || tf === 'VISIBLE';
}

function isWeeklyAnchorTimeframe(timeframe) {
  return normalizeCvdAnchorTimeframe(timeframe).toUpperCase() === CANONICAL_WEEKLY_ANCHOR;
}

function isNewPeriod(currentTimeSeconds, previousTimeSeconds, timeframe) {
  if (!(previousTimeSeconds > 0)) return true;
  return getStartOfPeriod(currentTimeSeconds, timeframe) !== getStartOfPeriod(previousTimeSeconds, timeframe);
}

function colorForDelta(delta, palette = DEFAULT_PALETTE) {
  if (delta > 0) return palette.positive;
  if (delta < 0) return palette.negative;
  return palette.neutral;
}

function parseBar(bar) {
  if (!bar) return null;
  const t = normalizeTimestamp(bar.t ?? bar.time);
  if (!(t > 0)) return null;
  const o = Number.parseFloat(bar.o ?? bar.open);
  const c = Number.parseFloat(bar.c ?? bar.close);
  if (!Number.isFinite(o) || !Number.isFinite(c)) return null;
  const rawV = Number.parseFloat(bar.v ?? bar.volume);
  const v = Number.isFinite(rawV) && rawV > 0 ? rawV : 0;
  const rawDelta = bar.cvdDelta != null ? Number(bar.cvdDelta) : undefined;
  const cvdDelta = Number.isFinite(rawDelta) ? rawDelta : undefined;
  return { t, o, c, v, cvdDelta };
}

function directionalDeltaForBar(bar) {
  if (!bar || !(bar.v > 0)) return 0;
  if (bar.c > bar.o) return bar.v;
  if (bar.c < bar.o) return -bar.v;
  return 0;
}

function createState(inputs = {}) {
  const anchorTimeframe = normalizeCvdAnchorTimeframe(inputs.anchorTimeframe || '1D');
  const anchorStartTime = normalizeTimestamp(inputs.anchorStartTime);
  const palette = { ...DEFAULT_PALETTE, ...(inputs.palette || {}) };
  const useCustomAnchor = anchorStartTime > 0 || isCustomAnchorTimeframe(anchorTimeframe);
  const useWeeklyAnchor = isWeeklyAnchorTimeframe(anchorTimeframe);

  let cumDelta = 0;
  let cumBeforeLast = 0;
  let lastTime = 0;
  let lastWasAnchor = false;
  let customAnchorReached = !useCustomAnchor;
  let lastWeekKey = -1;

  function ingest(bar) {
    const parsed = parseBar(bar);
    if (!parsed) return null;
    const { t } = parsed;

    if (lastTime > 0 && t < lastTime) return null;

    if (useCustomAnchor && !customAnchorReached && t < anchorStartTime) {
      lastTime = t;
      lastWasAnchor = false;
      return { time: t, whitespace: true };
    }

    let isAnchor;
    if (t === lastTime) {
      cumDelta = cumBeforeLast;
      isAnchor = lastWasAnchor;
    } else {
      if (useWeeklyAnchor) {
        const weekKey = mondayUtcWeekStart(t);
        isAnchor = weekKey !== lastWeekKey;
        if (isAnchor) {
          lastWeekKey = weekKey;
          cumDelta = 0;
        }
      } else if (useCustomAnchor && !customAnchorReached && t >= anchorStartTime) {
        customAnchorReached = true;
        isAnchor = true;
        if (isAnchor) cumDelta = 0;
      } else {
        isAnchor = useCustomAnchor ? false : isNewPeriod(t, lastTime, anchorTimeframe);
        if (isAnchor) cumDelta = 0;
      }
      cumBeforeLast = cumDelta;
      lastTime = t;
      lastWasAnchor = isAnchor;
    }

    const delta = parsed.cvdDelta != null ? parsed.cvdDelta : directionalDeltaForBar(parsed);
    const nextCum = cumDelta + delta;
    cumDelta = Number.isFinite(nextCum) ? nextCum : (Number.isFinite(delta) ? delta : 0);

    return {
      time: t,
      value: cumDelta,
      color: colorForDelta(delta, palette),
      isAnchor,
    };
  }

  function snapshot() {
    return {
      cumDelta,
      cumBeforeLast,
      lastTime,
      lastWasAnchor,
      customAnchorReached,
      lastWeekKey,
    };
  }

  function restore(snap = {}) {
    if (!snap) return;
    cumDelta = Number.isFinite(snap.cumDelta) ? snap.cumDelta : 0;
    cumBeforeLast = Number.isFinite(snap.cumBeforeLast) ? snap.cumBeforeLast : 0;
    lastTime = Number.isFinite(snap.lastTime) ? snap.lastTime : 0;
    lastWasAnchor = Boolean(snap.lastWasAnchor);
    customAnchorReached = Boolean(snap.customAnchorReached);
    lastWeekKey = Number.isFinite(snap.lastWeekKey) ? snap.lastWeekKey : -1;
  }

  return { ingest, snapshot, restore };
}

function calculate(bars, inputs = {}) {
  const runner = createState(inputs);
  const rows = [];
  if (!Array.isArray(bars)) return rows;
  for (let i = 0; i < bars.length; i += 1) {
    const row = runner.ingest(bars[i]);
    if (row) rows.push(row);
  }
  return rows;
}

const CVD = { calculate, createState };

export {
  CANONICAL_WEEKLY_ANCHOR,
  CVD,
  DEFAULT_PALETTE,
  LEGACY_WEEKLY_ANCHOR,
  POSITIVE_COLOR,
  NEGATIVE_COLOR,
  NEUTRAL_COLOR,
  normalizeCvdAnchorTimeframe,
};
export default CVD;
