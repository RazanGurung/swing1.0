import { normalizeTimestamp } from '../utils/candle-time.js';
import { CVD } from './cvd.js';

export const DEFAULT_LOOKBACK_DAYS = 30;
const SECONDS_PER_DAY = 86400;
const RATIO_DIVISOR = 5;
const MIN_PRICE_BAND_SECONDS = 6 * 3600;
const MIN_EXTREME_SAMPLES = 2;
export const CVD_SCALE = 0.25;
export const DEFAULT_CVD_RATIO = '1:1';
export const CVD_RATIO_PRESETS = Object.freeze([
  '1:1',
]);

export function parseCvdRatio(ratio) {
  if (typeof ratio === 'number' && Number.isFinite(ratio) && ratio > 0) {
    return ratio;
  }
  if (typeof ratio === 'string') {
    const trimmed = ratio.trim();
    if (trimmed === '1:1') return CVD_SCALE;
    const match = trimmed.match(/^(\d+(?:\.\d+)?)\s*[:/]\s*(\d+(?:\.\d+)?)$/);
    if (match) {
      const priceWeight = parseFloat(match[1]);
      const volumeWeight = parseFloat(match[2]);
      const total = priceWeight + volumeWeight;
      if (total > 0 && Number.isFinite(volumeWeight / total)) {
        return volumeWeight / total;
      }
    }
    const parsed = parseFloat(trimmed);
    if (Number.isFinite(parsed) && parsed > 0) {
      return parsed;
    }
  }
  return CVD_SCALE;
}

const EPS = 1e-9;
const MIN_AMP_PERIODS = 8;
const BEAR_COLOR = 'rgba(255,80,80,0.50)';
const BULL_COLOR = 'rgba(34,204,230,0.50)';
const NEUTRAL_COLOR = 'rgba(150,150,150,0.30)';

function dedupeAndSort(bars) {
  if (!Array.isArray(bars)) return [];
  const byTime = new Map();
  for (const bar of bars) {
    const t = normalizeTimestamp(bar?.t);
    if (t > 0) byTime.set(t, bar);
  }
  return [...byTime.values()].sort((a, b) => normalizeTimestamp(a.t) - normalizeTimestamp(b.t));
}

function colorForValue(value) {
  if (value > 0) return BULL_COLOR;
  if (value < 0) return BEAR_COLOR;
  return NEUTRAL_COLOR;
}

function timeExtreme(times, values, windowSec, minSamples, isMax) {
  const n = values.length;
  const out = new Array(n);
  const dq = [];
  const win = [];
  let dqHead = 0;
  let winHead = 0;
  const need = Math.max(1, Math.floor(minSamples));
  for (let i = 0; i < n; i += 1) {
    const lo = times[i] - windowSec;
    while (dqHead < dq.length && times[dq[dqHead]] < lo) dqHead += 1;
    while (winHead < win.length && times[win[winHead]] < lo) winHead += 1;
    const v = values[i];
    if (Number.isFinite(v)) {
      while (dq.length > dqHead) {
        const back = values[dq[dq.length - 1]];
        if (isMax ? back <= v : back >= v) dq.pop();
        else break;
      }
      dq.push(i);
      win.push(i);
    }
    const count = win.length - winHead;
    out[i] = (dq.length > dqHead && count >= need) ? values[dq[dqHead]] : undefined;
  }
  return out;
}

function clamp(v, lo, hi) {
  return Math.min(Math.max(v, lo), hi);
}

function computeOscillator(bars, lookbackDays, cvdScale = CVD_SCALE) {
  const n = bars.length;
  const cvdRows = CVD.calculate(bars, { anchorTimeframe: 'CONTINUOUS' });
  const times = new Array(n);
  const raw = new Array(n);
  const highs = new Array(n);
  const lows = new Array(n);
  const closes = new Array(n);
  for (let i = 0; i < n; i += 1) {
    const bar = bars[i];
    times[i] = normalizeTimestamp(bar.t);
    highs[i] = Number.parseFloat(bar.h);
    lows[i] = Number.parseFloat(bar.l);
    closes[i] = Number.parseFloat(bar.c);
    const cv = cvdRows[i] && !cvdRows[i].whitespace ? Number(cvdRows[i].value) : undefined;
    raw[i] = Number.isFinite(cv) ? cv : (i > 0 ? raw[i - 1] : 0);
  }

  const days = Number.isFinite(lookbackDays) && lookbackDays > 0 ? lookbackDays : DEFAULT_LOOKBACK_DAYS;
  const normSec = days * SECONDS_PER_DAY;
  const ratioSec = Math.max(normSec / RATIO_DIVISOR, MIN_PRICE_BAND_SECONDS);
  let barSec = 300;
  if (n > 1) {
    const step = (times[n - 1] - times[0]) / (n - 1);
    if (step > 0) barSec = step;
  }
  const distSec = Math.max(ratioSec, 50 * barSec);

  const oscHi = timeExtreme(times, raw, normSec, MIN_EXTREME_SAMPLES, true);
  const oscLo = timeExtreme(times, raw, normSec, MIN_EXTREME_SAMPLES, false);
  const hiHigh = timeExtreme(times, highs, ratioSec, MIN_EXTREME_SAMPLES, true);
  const loLow = timeExtreme(times, lows, ratioSec, MIN_EXTREME_SAMPLES, false);

  const scale = Number.isFinite(cvdScale) && cvdScale > 0 ? cvdScale : CVD_SCALE;

  const oscScaled = new Array(n);
  for (let i = 0; i < n; i += 1) {
    const priceHi = i > 0 ? hiHigh[i - 1] : undefined;
    const priceLo = i > 0 ? loLow[i - 1] : undefined;
    const hi = oscHi[i];
    const lo = oscLo[i];
    if (!Number.isFinite(priceHi) || !Number.isFinite(priceLo)
      || !Number.isFinite(hi) || !Number.isFinite(lo)) {
      oscScaled[i] = undefined;
      continue;
    }
    const oscNorm = (raw[i] - lo) / Math.max(hi - lo, 1e-10);
    const priceRng = priceHi - priceLo;
    const priceMid = priceLo + priceRng * 0.5;
    oscScaled[i] = priceMid + (oscNorm - 0.5) * priceRng * scale;
  }

  const rawDist = new Array(n);
  for (let i = 0; i < n; i += 1) {
    const prevScaled = i > 0 ? oscScaled[i - 1] : undefined;
    const prevClose = i > 0 ? closes[i - 1] : undefined;
    rawDist[i] = (Number.isFinite(prevScaled) && Number.isFinite(prevClose))
      ? prevClose - prevScaled
      : undefined;
  }

  const absDist = rawDist.map((d) => (Number.isFinite(d) ? Math.abs(d) : undefined));
  const distAmp = timeExtreme(times, absDist, distSec, MIN_AMP_PERIODS, true);

  const osc = new Array(n);
  for (let i = 0; i < n; i += 1) {
    const d = rawDist[i];
    const amp = distAmp[i];
    osc[i] = (Number.isFinite(d) && Number.isFinite(amp))
      ? clamp(d / Math.max(amp, EPS), -1, 1)
      : undefined;
  }
  return osc;
}

function calculate(targetBars, {
  timeframe = '4h',
  lookbackDays = DEFAULT_LOOKBACK_DAYS,
  ratio = DEFAULT_CVD_RATIO,
  cvdScale,
} = {}) {
  const targets = dedupeAndSort(targetBars);
  if (targets.length === 0) return [];

  const resolvedScale = Number.isFinite(cvdScale) && cvdScale > 0
    ? cvdScale
    : parseCvdRatio(ratio);

  const computeBars = targets;
  const osc = computeOscillator(computeBars, lookbackDays, resolvedScale);
  const computeTimes = computeBars.map((bar) => normalizeTimestamp(bar.t));

  const rows = new Array(targets.length);
  let ci = 0;
  for (let ti = 0; ti < targets.length; ti += 1) {
    const t = normalizeTimestamp(targets[ti].t);
    while (ci + 1 < computeTimes.length && computeTimes[ci + 1] <= t) ci += 1;
    const value = computeTimes[ci] <= t ? osc[ci] : undefined;
    rows[ti] = Number.isFinite(value)
      ? { time: t, value, color: colorForValue(value) }
      : { time: t };
  }
  return rows;
}

const CvdOscillator = { calculate };

export {
  CvdOscillator,
  BEAR_COLOR,
  BULL_COLOR,
  NEUTRAL_COLOR,
  colorForValue,
  computeOscillator,
};
export default CvdOscillator;
