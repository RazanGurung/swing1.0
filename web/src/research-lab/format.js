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

// ---- Official product naming (presentation only) -----------------------------------------------------------------------------------------------------------------------------------
// "Decision Fusion" is JEV Brain; the original Central Intelligence is "Original CI", the benchmark. This maps what a person READS. It never touches identifiers: fusion-lab, fusion.db, fusion-primary,
// /api/research/fusion/, fusion_decisions and every other technical name stay exactly as they are (they are not matched: see NOT_IDENT_*). Stored and published records are never altered; the translation is
// applied to text as it is displayed. The mathematical sense of the word (forecast fusion, sensor fusion) is left alone.
export const BRAIN = 'JEV Brain';
export const CI = 'Original CI';
const NOT_IDENT_BEFORE = '(?<![\\w/.\\-])';                                  // not inside fusion-lab, /api/research/fusion, x.fusion
const NOT_IDENT_AFTER = '(?![\\w\\-]|\\.\\w|/)';                             // not fusion-primary, fusion.db, fusion/brain, fusion_decisions
const NOT_MATH = '(?<!\\b(?:forecast|sensor|probability|signal|data|evidence|member|model)\\s)';   // "forecast fusion" is a statistical operation
const F = (s) => new RegExp(NOT_IDENT_BEFORE + NOT_MATH + s + NOT_IDENT_AFTER, 'gi');
const NAMING_RULES = [
  [F('Original\\s+Central\\s+(?:vs\\.?|versus)\\s+(?:JEV\\s+Brain|(?:Decision\\s+)?Fusion)'), `${CI} vs ${BRAIN}`],
  [F('Central\\s+(?:vs\\.?|versus)\\s+(?:Decision\\s+)?Fusion'), `${CI} vs ${BRAIN}`],
  [F('JEV\\s+Central\\s+Brain'), BRAIN],
  [F('(?<!JEV\\s)Central\\s+Brain'), BRAIN],
  [F('Central\\s+Decision\\s+Fusion'), BRAIN],
  [F('Decision\\s+Fusion'), BRAIN],
  [F('Fusion\\s+(?:Intelligence|Engine|Model)'), BRAIN],
  [F('Fusion\\s+(Dashboard|Decisions|Portfolio|Paper\\s+Trading|Performance|Learning|Evaluation|Challengers|Champion|Frozen\\s+Baseline|Investigations)'), `${BRAIN} $1`],
  [F('Original\\s+Central\\s+Intelligence'), `${CI} \u2014 Benchmark`],
  [F('Central\\s+Intelligence\\s+Portfolio'), `${CI} Benchmark Portfolio`],
  [F('Original\\s+Central(?:\\s*\\((?:the\\s+)?benchmark\\))?'), `${CI} \u2014 Benchmark`],
  [F('Fusion'), BRAIN],
];
/** Official wording for a piece of user-facing text. Idempotent, and the identity for text that names nothing. */
export function brand(text) {
  if (typeof text !== 'string' || !text || !/fusion|central/i.test(text)) return text;
  let out = text;
  for (const [re, to] of NAMING_RULES) out = out.replace(re, to);
  return out;
}

// What a portfolio id is called to a person. The id itself is kept as the technical identifier (title attribute and option values are never changed).
const PORTFOLIO_NAMES = [
  [/^fusion-primary$/i, `${BRAIN} \u2014 Primary Portfolio`],
  [/^fusion-frozen-baseline$/i, `${BRAIN} Frozen Baseline`],
  [/^fusion-challenger-(.+)$/i, (m) => `${BRAIN} Challenger ${m[1]}`],
  [/^fusion-ablation-(.+)$/i, (m) => `${BRAIN} ablation \u2014 ${m[1].replace(/-/g, ' ')}`],
  [/^central$/i, `${CI} \u2014 Benchmark`],
];
export function portfolioLabel(id) {
  const s = String(id ?? '').trim();
  for (const [re, to] of PORTFOLIO_NAMES) {
    const m = s.match(re);
    if (m) return typeof to === 'function' ? to(m) : to;
  }
  return null;
}

const SKIP_TEXT = 'code,pre,script,style,textarea,[data-tech],.rl-tech';
const BRAND_ATTRS = ['aria-label', 'title', 'placeholder', 'alt'];
/** Applies the official names to everything a person or a screen reader meets under root: text, aria-label, title, placeholder, alt. Identifiers inside <code>, <pre> and [data-tech] are untouched. */
export function brandDom(root) {
  if (!root || !root.ownerDocument) return root;
  const doc = root.ownerDocument;
  const walker = doc.createTreeWalker(root, 4 /* NodeFilter.SHOW_TEXT */);
  const nodes = [];
  for (let n = walker.nextNode(); n; n = walker.nextNode()) nodes.push(n);
  for (const n of nodes) {
    const el = n.parentElement;
    if (!el || el.closest(SKIP_TEXT)) continue;
    const raw = n.nodeValue;
    const whole = portfolioLabel(raw);
    if (whole) {                                                   // a cell that is exactly a portfolio id: show the name, keep the id as secondary technical information
      n.nodeValue = raw.replace(raw.trim(), whole);
      if (!el.getAttribute('title')) el.setAttribute('title', `Technical identifier: ${raw.trim()}`);
      continue;
    }
    const b = brand(raw);
    if (b !== raw) n.nodeValue = b;
  }
  const els = root.querySelectorAll ? [root, ...root.querySelectorAll('[aria-label],[title],[placeholder],[alt]')] : [];
  for (const el of els) {
    if (el.closest && el.closest(SKIP_TEXT)) continue;
    for (const a of BRAND_ATTRS) {
      const v = el.getAttribute && el.getAttribute(a);
      if (v) {
        const b = brand(v);
        if (b !== v) el.setAttribute(a, b);
      }
    }
  }
  return root;
}
