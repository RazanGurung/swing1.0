// Shared building blocks for the Research Lab pages. All text is escaped; missing values render as an explicit state.
import { escapeHtml as esc } from '../utils/html.js';
import { NA, isNum, fmtNum, fmtInt, humanize } from './format.js';

export { esc };

/** Honest absence states, always visible and never styled as a value. */
export const ABSENT = {
  notPublished: 'Not published',
  awaiting: 'Awaiting data',
  notConnected: 'Not connected',
  notApplicable: 'Not applicable',
  insufficient: 'Insufficient evidence',
  unavailable: 'Unavailable',
  engine: 'Awaiting model improvement engine',
};

export const na = (kind = ABSENT.notPublished, why = '') => `<span class="rl-absent" title="${esc(why)}">${esc(kind)}</span>`;

export const cash = (v, d = 2) => (isNum(v) ? `${v < 0 ? '−' : v > 0 ? '+' : ''}$${Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d })}` : NA);
export const usd = (v, d = 2) => (isNum(v) ? `$${v.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d })}` : NA);
export const pct = (v, d = 2) => (isNum(v) ? `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(d)}%` : NA);
export const prob = (v) => (isNum(v) ? `${(v * 100).toFixed(1)}%` : NA);
export const num = (v, d = 4) => (isNum(v) ? fmtNum(v, d) : NA);
export const utc = (v) => {
  const t = typeof v === 'number' ? v : Date.parse(typeof v === 'string' ? (v.includes('T') ? v : `${v.replace(' ', 'T')}Z`) : '');
  return Number.isFinite(t) ? `${new Date(t).toISOString().slice(0, 16).replace('T', ' ')} UTC` : NA;
};
export const isoOf = (v) => {
  const t = typeof v === 'number' ? v : Date.parse(typeof v === 'string' ? (v.includes('T') ? v : `${v.replace(' ', 'T')}Z`) : '');
  return Number.isFinite(t) ? new Date(t).toISOString() : null;
};

/** Sign-coloured P&L: green only for an actual positive realized/unrealized number. */
export const pnlSpan = (v, d = 2) => (isNum(v) ? `<span class="${v > 0 ? 'rl-pos' : v < 0 ? 'rl-neg' : 'rl-flat'}">${esc(cash(v, d))}</span>` : esc(NA));

/** tone: good | bad | warn | active | neutral. Green (good) must only be used for verified positive outcomes. */
export const tile = (label, value, sub = '', tone = 'neutral', title = '') =>
  `<div class="rl-metric rl-tone-${esc(tone)}" ${title ? `title="${esc(title)}"` : ''}><div class="rl-metric-label">${esc(label)}</div>` +
  `<div class="rl-metric-value">${value ?? esc(NA)}</div>${sub ? `<div class="rl-metric-sub">${esc(sub)}</div>` : ''}</div>`;
export const tiles = (items) => `<div class="rl-metrics">${items.join('')}</div>`;

export const sec = (title, body, note = '') =>
  `<section class="rl-sec"><div class="rl-sec-title">${esc(title)}</div><div class="rl-sec-body">${body}</div>${note ? `<div class="rl-note">${esc(note)}</div>` : ''}</section>`;
export const note = (t) => `<div class="rl-note">${esc(t)}</div>`;
export const warn = (t) => `<div class="rl-warnbox">${esc(t)}</div>`;
export const info = (t) => `<div class="rl-warnbox rl-sealed">${esc(t)}</div>`;
export const empty = (title, detail = '') => `<div class="rl-empty"><div class="rl-empty-title">${esc(title)}</div>${detail ? `<div class="rl-empty-detail">${esc(detail)}</div>` : ''}</div>`;

/** Status pill with an explicit tone; `label` is shown, `tone` drives colour. */
export const pill = (label, tone = 'neutral', title = '') => `<span class="rl-pill rl-tone-${esc(tone)}" ${title ? `title="${esc(title)}"` : ''}>${esc(label)}</span>`;

const HEALTH_TONE = { healthy: 'active', running: 'active', delayed: 'warn', stale: 'warn', failed: 'bad', unknown: 'neutral', unavailable: 'neutral', fresh: 'active', online: 'active', disabled: 'neutral' };
export const healthPill = (state) => pill(humanize(state || 'unknown'), HEALTH_TONE[state] || 'neutral');

/**
 * Sortable table. cols: [{key, label, fmt?(row)->html, sort?(row)->primitive, num?, title?}]. Sorting is done in the DOM by the controller
 * (th[data-rl-sort]); cells carry data-v so it never re-reads formatted text.
 */
export function table({ id, cols, rows, emptyText = 'No records.', rowAttrs = null, caption = '' }) {
  if (!rows.length) return empty(emptyText);
  const head = cols.map((c, i) => `<th ${c.title ? `title="${esc(c.title)}"` : ''} data-rl-sort="${i}" class="${c.num ? 'n' : ''}" aria-sort="none" tabindex="0">${esc(c.label)}</th>`).join('');
  const body = rows.map((r) => `<tr ${rowAttrs ? rowAttrs(r) : ''}>${cols.map((c) => {
    const html = c.fmt ? c.fmt(r) : esc(r[c.key] ?? NA);
    let sv = c.sort ? c.sort(r) : r[c.key];
    if (sv !== null && typeof sv === 'object') sv = ''; // objects and arrays have no sortable value
    return `<td class="${c.num ? 'n' : ''}" data-v="${esc(isNum(sv) ? sv : sv ?? '')}">${html}</td>`;
  }).join('')}</tr>`).join('');
  return `<div class="rl-table-wrap">${caption ? `<div class="rl-note">${esc(caption)}</div>` : ''}<table class="rl-table rl-sortable" ${id ? `data-rl-table="${esc(id)}"` : ''}><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
}

/** Sorts a rendered .rl-sortable table in place by column index (numeric when every cell value is numeric). */
export function sortTable(tbl, index, dir) {
  const tbody = tbl.tBodies[0];
  const rows = [...tbody.rows];
  const val = (r) => r.cells[index]?.dataset.v ?? '';
  const numeric = rows.every((r) => val(r) === '' || Number.isFinite(Number(val(r))));
  rows.sort((a, b) => {
    const x = val(a);
    const y = val(b);
    if (x === '' && y !== '') return 1;
    if (y === '' && x !== '') return -1;
    const c = numeric ? Number(x) - Number(y) : String(x).localeCompare(String(y));
    return dir === 'desc' ? -c : c;
  });
  rows.forEach((r) => tbody.appendChild(r));
  [...tbl.tHead.rows[0].cells].forEach((th, i) => th.setAttribute('aria-sort', i === index ? (dir === 'desc' ? 'descending' : 'ascending') : 'none'));
}

export const bar = (fraction, label = '', tone = 'active') => {
  const f = isNum(fraction) ? Math.min(1, Math.max(0, fraction)) : 0;
  return `<div class="rl-meter rl-prog rl-tone-${esc(tone)}" role="meter" aria-label="${esc(label)}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${(f * 100).toFixed(0)}"><div style="width:${(f * 100).toFixed(1)}%"></div></div>`;
};

/** n / d progress with a real denominator. Never used for estimates. */
export const progress = (n, d, label) => `<div class="rl-prog-row"><span>${esc(label)}</span>${bar(d ? n / d : 0, label)}<span class="rl-dim">${esc(fmtInt(n))} / ${esc(fmtInt(d))}</span></div>`;

export const stale = (resp, thresholdSeconds = 600) => {
  const f = resp?.freshness;
  return !!(f && (f.stale || (typeof f.age_seconds === 'number' && f.age_seconds > thresholdSeconds)));
};
export const staleNote = (resp, label = 'This data') => (stale(resp) ? warn(`${label} is stale (published ${utc(resp.freshness?.generated_at)}). Values may not reflect the running systems.`) : '');
/** Banner for a non-ok API state. Returns '' when usable. */
export function stateGate(resp, what) {
  if (!resp) return empty(`Loading ${what}…`);
  if (resp.state === 'disabled') return empty('Research Lab is disabled on this server', resp.message || '');
  if (resp.state === 'unavailable') return empty(`${what} not published`, resp.message || resp.__error || 'The producing system has not published this yet.');
  if (resp.state === 'degraded') return empty(`${what} is being republished`, resp.message || 'No internally consistent snapshot could be read yet; nothing is shown rather than a mix of two generations.');
  if (resp.state === 'invalid') return empty(`Published ${what} was rejected`, resp.message || '');
  if (resp.__error) return empty(`${what} unavailable`, resp.__error);
  return '';
}
