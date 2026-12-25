// Tiny dependency-free SVG charts. Colors come from the terminal's CSS tokens; every chart has a title,
// is paired with a table by its caller, and refuses to draw when there is no real data.
import { escapeHtml as esc } from '../utils/html.js';
import { isNum } from './format.js';

const W = 520;

/** Dot plot on a shared numeric axis (the axis need not start at zero). rows: [{label, value, cls}], refs: [{label, value, cls}] */
export function dotPlot({ title, rows, refs = [], digits = 4, lowerIsBetter = true }) {
  const vals = [...rows, ...refs].map((r) => r.value).filter(isNum);
  if (!vals.length) return '';
  let lo = Math.min(...vals);
  let hi = Math.max(...vals);
  if (hi === lo) { lo -= 0.001; hi += 0.001; }
  const pad = (hi - lo) * 0.12;
  lo -= pad; hi += pad;
  const left = 170;
  const right = W - 16;
  const x = (v) => left + ((v - lo) / (hi - lo)) * (right - left);
  const rowH = 22;
  const top = 14 + 11 * Math.max(1, refs.length);
  const H = top + rows.length * rowH + 22;
  const ticks = [lo + pad, (lo + hi) / 2, hi - pad];
  // Reference labels are staggered on separate lines so close values cannot collide.
  const refLines = refs.filter((r) => isNum(r.value)).map((r, i) =>
    `<line x1="${x(r.value)}" x2="${x(r.value)}" y1="${10 + i * 11}" y2="${H - 22}" class="rl-ch-ref ${esc(r.cls || '')}"/>` +
    `<text x="${x(r.value) + 4}" y="${19 + i * 11}" text-anchor="start" class="rl-ch-lbl">${esc(r.label)}</text>`).join('');
  const dots = rows.filter((r) => isNum(r.value)).map((r, i) => {
    const y = top + i * rowH + rowH / 2;
    return `<text x="${left - 8}" y="${y + 4}" text-anchor="end" class="rl-ch-lbl">${esc(r.label)}</text>` +
      `<circle cx="${x(r.value)}" cy="${y}" r="5" class="rl-ch-dot ${esc(r.cls || '')}"><title>${esc(r.label)}: ${esc(r.value.toFixed(digits))}</title></circle>`;
  }).join('');
  const axis = ticks.map((t) => `<text x="${x(t)}" y="${H - 6}" text-anchor="middle" class="rl-ch-lbl">${esc(t.toFixed(digits))}</text>`).join('');
  return `<figure class="rl-fig"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(title)}"><title>${esc(title)}</title>` +
    `<line x1="${left}" x2="${right}" y1="${H - 20}" y2="${H - 20}" class="rl-ch-axis"/>${refLines}${dots}${axis}</svg>` +
    `<figcaption>${esc(title)} · ${lowerIsBetter ? 'lower is better' : 'higher is better'} · axis does not start at zero</figcaption></figure>`;
}

/** Simple multi-series line chart over ISO times. series: [{name, cls, points:[{t, v}]}] */
export function lineChart({ title, series, digits = 0 }) {
  const pts = series.flatMap((s) => s.points).filter((p) => isNum(p.v) && Number.isFinite(Date.parse(p.t)));
  if (!pts.length) return '';
  const ts = pts.map((p) => Date.parse(p.t));
  let t0 = Math.min(...ts);
  let t1 = Math.max(...ts);
  if (t0 === t1) { t0 -= 3600e3; t1 += 3600e3; }
  const vmax = Math.max(1, ...pts.map((p) => p.v));
  const H = 130;
  const l = 34;
  const r = W - 10;
  const X = (t) => l + ((Date.parse(t) - t0) / (t1 - t0)) * (r - l);
  const Y = (v) => H - 22 - (v / vmax) * (H - 40);
  const lines = series.map((s) => {
    const p = s.points.filter((q) => isNum(q.v)).sort((a, b) => Date.parse(a.t) - Date.parse(b.t));
    if (!p.length) return '';
    const d = p.map((q, i) => `${i ? 'L' : 'M'}${X(q.t).toFixed(1)},${Y(q.v).toFixed(1)}`).join(' ');
    return `<path d="${d}" class="rl-ch-line ${esc(s.cls || '')}" fill="none"/>` +
      p.map((q) => `<circle cx="${X(q.t).toFixed(1)}" cy="${Y(q.v).toFixed(1)}" r="3" class="rl-ch-dot ${esc(s.cls || '')}"><title>${esc(s.name)} ${esc(q.t)}: ${esc(q.v.toFixed(digits))}</title></circle>`).join('');
  }).join('');
  const legend = series.map((s, i) => `<span class="rl-leg"><i class="rl-sw ${esc(s.cls || '')}"></i>${esc(s.name)}</span>`).join('');
  return `<figure class="rl-fig"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(title)}"><title>${esc(title)}</title>` +
    `<line x1="${l}" x2="${r}" y1="${H - 22}" y2="${H - 22}" class="rl-ch-axis"/>` +
    `<text x="${l - 4}" y="${Y(vmax) + 3}" text-anchor="end" class="rl-ch-lbl">${esc(vmax.toFixed(digits))}</text><text x="${l - 4}" y="${Y(0) + 3}" text-anchor="end" class="rl-ch-lbl">0</text>` +
    `<text x="${l}" y="${H - 6}" class="rl-ch-lbl">${esc(new Date(t0).toISOString().slice(5, 16).replace('T', ' '))}</text>` +
    `<text x="${r}" y="${H - 6}" text-anchor="end" class="rl-ch-lbl">${esc(new Date(t1).toISOString().slice(5, 16).replace('T', ' '))}</text>${lines}</svg>` +
    `<figcaption>${esc(title)} (UTC)</figcaption><div class="rl-legend">${legend}</div></figure>`;
}

/** Column histogram. bins: [{label, n}] */
export function histogram({ title, bins }) {
  const max = Math.max(0, ...bins.map((b) => b.n));
  if (!max) return '';
  const H = 120;
  const bw = (W - 40) / bins.length;
  const bars = bins.map((b, i) => {
    const h = (b.n / max) * (H - 36);
    return `<rect x="${20 + i * bw + 2}" y="${H - 22 - h}" width="${bw - 4}" height="${h}" rx="2" class="rl-ch-bar"><title>${esc(b.label)}: ${esc(b.n)}</title></rect>` +
      `<text x="${20 + i * bw + bw / 2}" y="${H - 8}" text-anchor="middle" class="rl-ch-lbl">${esc(b.label)}</text>`;
  }).join('');
  return `<figure class="rl-fig"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(title)}"><title>${esc(title)}</title>${bars}</svg><figcaption>${esc(title)}</figcaption></figure>`;
}

/** Reliability diagram points: [{mean_forecast, observed_rate, n}] against the diagonal. */
export function calibrationPlot({ title, bins }) {
  if (!bins.length) return '';
  const S = 200;
  const p = (v) => 30 + v * (S - 40);
  const q = (v) => S - 20 - v * (S - 40);
  const dots = bins.map((b) => `<circle cx="${p(b.mean_forecast)}" cy="${q(b.observed_rate)}" r="${Math.min(9, 3 + Math.sqrt(b.n))}" class="rl-ch-dot"><title>forecast ${esc(b.mean_forecast.toFixed(2))}, observed ${esc(b.observed_rate.toFixed(2))}, n=${esc(b.n)}</title></circle>`).join('');
  return `<figure class="rl-fig"><svg viewBox="0 0 ${S} ${S}" role="img" aria-label="${esc(title)}" style="max-width:240px"><title>${esc(title)}</title>` +
    `<line x1="${p(0)}" y1="${q(0)}" x2="${p(1)}" y2="${q(1)}" class="rl-ch-ref"/><rect x="${p(0)}" y="${q(1)}" width="${p(1) - p(0)}" height="${q(0) - q(1)}" fill="none" class="rl-ch-axis"/>${dots}` +
    `<text x="${p(0.5)}" y="${S - 4}" text-anchor="middle" class="rl-ch-lbl">forecast</text></svg><figcaption>${esc(title)}</figcaption></figure>`;
}

/** Horizontal progress bar with an optional required-minimum tick. */
export function progressBar(fraction, { min = null, label = '' } = {}) {
  const f = isNum(fraction) ? Math.min(1, Math.max(0, fraction)) : 0;
  const tick = isNum(min) ? `<i class="rl-tick" style="left:${(Math.min(1, Math.max(0, min)) * 100).toFixed(1)}%"></i>` : '';
  return `<div class="rl-meter rl-prog" role="meter" aria-label="${esc(label)}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${(f * 100).toFixed(0)}"><div style="width:${(f * 100).toFixed(1)}%"></div>${tick}</div>`;
}

/** Line chart for signed values (P&L, equity, weights). series: [{name, cls, points:[{t, v}]}]. Draws a zero line when in range. */
export function valueChart({ title, series, unit = '', digits = 2, height = 150 }) {
  const pts = series.flatMap((s) => s.points).filter((p) => isNum(p.v) && Number.isFinite(Date.parse(p.t)));
  if (!pts.length) return '';
  const ts = pts.map((p) => Date.parse(p.t));
  let t0 = Math.min(...ts);
  let t1 = Math.max(...ts);
  if (t0 === t1) { t0 -= 3600e3; t1 += 3600e3; }
  let lo = Math.min(...pts.map((p) => p.v));
  let hi = Math.max(...pts.map((p) => p.v));
  if (lo === hi) { lo -= 1; hi += 1; }
  const pad = (hi - lo) * 0.1;
  lo -= pad; hi += pad;
  const l = 46;
  const r = W - 10;
  const H = height;
  const X = (t) => l + ((Date.parse(t) - t0) / (t1 - t0)) * (r - l);
  const Y = (v) => 10 + ((hi - v) / (hi - lo)) * (H - 34);
  const palette = ['rl-c-b1', 'rl-c-b2', 'rl-c-b3', 'rl-c-b4', 'rl-c-b5'];
  const lines = series.map((s, i) => {
    const p = s.points.filter((q) => isNum(q.v)).sort((a, b) => Date.parse(a.t) - Date.parse(b.t));
    if (!p.length) return '';
    const cls = s.cls || palette[i % palette.length];
    const d = p.map((q, k) => `${k ? 'L' : 'M'}${X(q.t).toFixed(1)},${Y(q.v).toFixed(1)}`).join(' ');
    return `<path d="${d}" class="rl-ch-line ${esc(cls)}" fill="none"/>` +
      p.map((q) => `<circle cx="${X(q.t).toFixed(1)}" cy="${Y(q.v).toFixed(1)}" r="3" class="rl-ch-dot ${esc(cls)}"><title>${esc(s.name)} ${esc(q.t)}: ${esc(q.v.toFixed(digits))}${esc(unit)}</title></circle>`).join('');
  }).join('');
  const zero = lo < 0 && hi > 0 ? `<line x1="${l}" x2="${r}" y1="${Y(0)}" y2="${Y(0)}" class="rl-ch-ref rl-c-coin"/>` : '';
  const legend = series.map((s, i) => `<span class="rl-leg"><i class="rl-sw ${esc(s.cls || palette[i % palette.length])}"></i>${esc(s.name)}</span>`).join('');
  return `<figure class="rl-fig"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(title)}"><title>${esc(title)}</title>` +
    `<line x1="${l}" x2="${r}" y1="${H - 22}" y2="${H - 22}" class="rl-ch-axis"/>${zero}` +
    `<text x="${l - 4}" y="${Y(hi - pad) + 3}" text-anchor="end" class="rl-ch-lbl">${esc((hi - pad).toFixed(digits))}</text>` +
    `<text x="${l - 4}" y="${Y(lo + pad) + 3}" text-anchor="end" class="rl-ch-lbl">${esc((lo + pad).toFixed(digits))}</text>` +
    `<text x="${l}" y="${H - 6}" class="rl-ch-lbl">${esc(new Date(t0).toISOString().slice(5, 16).replace('T', ' '))}</text>` +
    `<text x="${r}" y="${H - 6}" text-anchor="end" class="rl-ch-lbl">${esc(new Date(t1).toISOString().slice(5, 16).replace('T', ' '))}</text>${lines}</svg>` +
    `<figcaption>${esc(title)} (UTC${unit ? `, ${esc(unit)}` : ''})</figcaption><div class="rl-legend">${legend}</div></figure>`;
}

/** Stacked 100% bar for weights: parts [{label, value}] */
export function stackBar({ title, parts }) {
  const total = parts.reduce((a, p) => a + (isNum(p.value) ? p.value : 0), 0);
  if (!total) return '';
  let acc = 0;
  const rects = parts.filter((p) => isNum(p.value) && p.value > 0).map((p, i) => {
    const w = (p.value / total) * (W - 20);
    const x = 10 + acc;
    acc += w;
    return `<rect x="${x.toFixed(1)}" y="6" width="${Math.max(0, w - 2).toFixed(1)}" height="22" rx="3" class="rl-seg rl-seg-${i % 8}"><title>${esc(p.label)}: ${esc(((p.value / total) * 100).toFixed(1))}%</title></rect>`;
  }).join('');
  const legend = parts.map((p, i) => `<span class="rl-leg"><i class="rl-sw rl-seg-${i % 8}"></i>${esc(p.label)} ${isNum(p.value) ? esc(((p.value / total) * 100).toFixed(1)) + '%' : ''}</span>`).join('');
  return `<figure class="rl-fig"><svg viewBox="0 0 ${W} 34" role="img" aria-label="${esc(title)}"><title>${esc(title)}</title>${rects}</svg><figcaption>${esc(title)}</figcaption><div class="rl-legend rl-wrap">${legend}</div></figure>`;
}
