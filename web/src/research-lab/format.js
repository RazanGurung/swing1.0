// Formatting helpers for the Research Lab. Every helper returns an honest
// placeholder for missing values: null/undefined is "unavailable", never 0.

export const NA = '—';

export function isNum(v) {
  return typeof v === 'number' && Number.isFinite(v);
}

export function fmtInt(v) {
  return isNum(v) ? Math.round(v).toLocaleString('en-US') : NA;
}

export function fmtNum(v, digits = 2) {
  return isNum(v) ? v.toLocaleString('en-US', { maximumFractionDigits: digits }) : NA;
}

export function fmtPct(v, digits = 1) {
  return isNum(v) ? `${(v * 100).toFixed(digits)}%` : NA;
}

export function fmtBytes(v) {
  if (!isNum(v) || v < 0) return NA;
  const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB'];
  let n = v;
  let i = 0;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i += 1; }
  return `${n.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
}

export function fmtMs(v) {
  if (!isNum(v)) return NA;
  return v >= 1000 ? `${(v / 1000).toFixed(2)} s` : `${Math.round(v)} ms`;
}

export function parseTime(v) {
  if (typeof v !== 'string' || !v) return null;
  const t = Date.parse(v);
  return Number.isNaN(t) ? null : t;
}

export function fmtAge(seconds) {
  if (!isNum(seconds)) return NA;
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${s % 60}s`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
  return `${Math.floor(s / 86400)}d ${Math.floor((s % 86400) / 3600)}h`;
}

export function fmtDateTime(v) {
  const t = parseTime(v);
  if (t === null) return NA;
  const d = new Date(t);
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

export function fmtTimeOnly(v) {
  const t = parseTime(v);
  if (t === null) return NA;
  const d = new Date(t);
  const pad = (n) => String(n).padStart(2, '0');
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

/** Age in seconds of an ISO timestamp relative to `nowMs`, or null. */
export function ageSeconds(iso, nowMs = Date.now()) {
  const t = parseTime(iso);
  return t === null ? null : Math.max(0, (nowMs - t) / 1000);
}

export function humanize(key) {
  return String(key ?? '').replaceAll('_', ' ').replace(/\s+/g, ' ').trim();
}

/** Signed number with explicit sign; unavailable -> placeholder. */
export function fmtSigned(v, digits = 4) {
  if (!isNum(v)) return NA;
  return `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(digits)}`;
}

export function fmtDuration(seconds) {
  if (!isNum(seconds)) return NA;
  const s = Math.max(0, Math.round(seconds));
  const d = Math.floor(s / 86400);
  const h = Math.floor((s % 86400) / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (d) return `${d}d ${h}h`;
  if (h) return `${h}h ${m}m`;
  return `${m}m`;
}

/** Explicit UTC timestamp (scientifically relevant times are never shown in local time). */
export function fmtUtc(v) {
  const t = parseTime(v);
  if (t === null) return NA;
  return `${new Date(t).toISOString().slice(0, 16).replace('T', ' ')} UTC`;
}
