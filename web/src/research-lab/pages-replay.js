// Historical Replay & Learning pages. HISTORICAL RESEARCH ONLY / SIMULATED PORTFOLIOS / NO LIVE INFLUENCE / MAXIMUM LEVERAGE 20×.
// Everything comes from the replay engine's published snapshots. Absent evidence is shown as such, never as zero. A historical number is never presented as live performance or as
// prospective evidence: replay cannot supply the 16 prospective weeks, and candle-bounded outcomes are intervals, never point results.
import {
  esc, na, ABSENT, tile, tiles, sec, info, empty, pill, table, staleNote, stateGate, utc,
} from './ui-kit.js';
import { humanize, isNum, fmtInt, NA } from './format.js';

export const REPLAY_BANNER = 'HISTORICAL RESEARCH ONLY / SIMULATED PORTFOLIOS / NO LIVE INFLUENCE / MAXIMUM LEVERAGE 20×';
const lbl = (k) => esc(humanize(String(k ?? '').toLowerCase().replace(/_/g, ' ')));
const cnt = (v) => (isNum(v) ? esc(fmtInt(v)) : na(ABSENT.notPublished));
const usd = (v) => (isNum(v) ? `<span class="${v > 0 ? 'rl-pos' : v < 0 ? 'rl-neg' : 'rl-flat'}">${esc(`${v > 0 ? '+' : v < 0 ? '−' : ''}$${Math.abs(v).toFixed(2)}`)}</span>` : na(ABSENT.insufficient));
const label = (resp, key) => resp?.data?.labels?.[key] || '';
const gate = (resp, what) => stateGate(resp, what);
const evidenceTag = (text) => `<div class="rl-note"><strong>${esc(text)}</strong></div>`;

const LEVEL_TONE = { LEVEL_1_CANDLE: 'warn', LEVEL_2_ENHANCED: 'active', LEVEL_3_EXECUTION: 'good', INSUFFICIENT: 'bad', NONE: 'bad' };
const GATE_TONE = { PASS: 'good', FAIL: 'bad', QUARANTINED: 'warn', INSUFFICIENT_EVIDENCE: 'neutral', NOT_COMPARABLE: 'neutral' };
const CLASS_TONE = { INSUFFICIENT_EVIDENCE: 'neutral', NO_MEASURABLE_IMPROVEMENT: 'neutral', HISTORICAL_REGRESSION: 'bad', HISTORICAL_IMPROVEMENT: 'warn', WALK_FORWARD_IMPROVEMENT: 'active', AWAITING_PROSPECTIVE_VALIDATION: 'active' };
const tone = (k, tones) => pill(humanize(String(k ?? 'unknown').toLowerCase().replace(/_/g, ' ')), tones[k] || 'neutral');

// ------------------------------------------------------------------ 1. overview
export function rpOverview(ctx) {
  const resp = ctx.api.rpSummary;
  const g = gate(resp, 'historical replay overview');
  if (g) return g;
  const d = resp.data;
  const exps = ctx.api.rpExperiments?.data?.experiments || [];
  const decisions = exps.reduce((n, e) => n + (e.decisions || 0), 0);
  const noData = d.state === 'NO_DATA';
  return `${staleNote(resp, 'Historical replay data')}
    ${tiles([
    tile('Mode', esc(humanize(String(d.mode || '').toLowerCase().replace(/_/g, ' '))), 'nothing here reaches a live decision or portfolio', 'neutral'),
    tile('Experiments', cnt(exps.length), noData ? 'none run yet' : 'immutable, each with its own ledger', 'neutral'),
    tile('Replayed decisions', cnt(decisions), 'historical reconstruction, never prospective', 'neutral'),
    tile('Leverage ceiling', `${esc(d.hard_limits?.max_leverage ?? NA)}×`, 'never clamped: an out-of-range value is refused', 'neutral'),
    tile('Protocol', esc(String(d.protocol_sha || NA).slice(0, 12)), esc(d.protocol || ''), 'neutral')])}
    ${noData ? empty('Nothing has been replayed yet', 'Run an inventory and an experiment; until then this page shows no numbers rather than zeros.') : ''}
    ${sec('What each kind of number means', `<ul class="rl-list">${Object.entries(d.labels || {}).map(([k, v]) => `<li><strong>${lbl(k)}</strong> — ${esc(v)}</li>`).join('')}</ul>`,
    'A replayed result can reject an idea or support a diagnosis. It can never validate an improvement: only prospective shadow evidence can.')}
    ${sec('Stores the engine reads (read-only)', `<div class="rl-chips">${Object.entries(d.stores || {}).map(([k, v]) => pill(`${humanize(k)}: ${v ? 'present' : 'absent'}`, v ? 'active' : 'bad')).join(' ')}</div>`)}`;
}

// ------------------------------------------------------------------ 2. coverage and evidence levels
export function rpCoverage(ctx) {
  const resp = ctx.api.rpCoverage;
  const g = gate(resp, 'historical coverage');
  if (g) return g;
  const d = resp.data;
  if (d.state === 'NO_DATA') return empty('No coverage audit has been recorded', 'Run the inventory task; coverage is measured from the stores, never assumed.');
  const rows = [];
  for (const [asset, months] of Object.entries(d.capability_matrix || {})) for (const [month, m] of Object.entries(months)) rows.push({ asset, month, ...m });
  const byLevel = rows.reduce((a, r) => ({ ...a, [r.level]: (a[r.level] || 0) + 1 }), {});
  const t = d.totals || {};
  return `${staleNote(resp, 'Coverage data')}${evidenceTag('HISTORICAL RESEARCH: what the canonical stores contain')}
    ${tiles([tile('Months with execution-grade data', cnt(byLevel.LEVEL_3_EXECUTION || 0), 'books, marks and funding all present', 'neutral'), tile('Months with enhanced data', cnt(byLevel.LEVEL_2_ENHANCED || 0), 'marks or funding or books', 'neutral'),
    tile('Candle-only months', cnt(byLevel.LEVEL_1_CANDLE || 0), 'outcomes are bounded intervals', 'warn'), tile('Missing candles', cnt(t.missing), `${fmtInt(t.unrecoverable_gaps ?? 0)} unrecoverable gaps`, 'neutral'),
    tile('Conflicts', cnt(t.conflicts), 'same timestamp, different values', t.conflicts ? 'bad' : 'neutral')])}
    ${d.venue_note ? info(d.venue_note) : ''}${d.monthly_candle_note ? info(d.monthly_candle_note) : ''}
    ${sec('Evidence level by month', table({ id: 'rp-matrix', rows, emptyText: 'No months.', cols: [
    { key: 'asset', label: 'Asset' }, { key: 'month', label: 'Month' }, { key: 'level', label: 'Evidence level', fmt: (r) => tone(r.level, LEVEL_TONE) },
    { key: 'c', label: 'Candles', num: true, fmt: (r) => cnt(r.counts?.candles), sort: (r) => r.counts?.candles }, { key: 'b', label: 'Books', num: true, fmt: (r) => cnt(r.counts?.books), sort: (r) => r.counts?.books },
    { key: 'm', label: 'Marks', num: true, fmt: (r) => cnt(r.counts?.marks), sort: (r) => r.counts?.marks }, { key: 'f', label: 'Funding', num: true, fmt: (r) => cnt(r.counts?.funding), sort: (r) => r.counts?.funding }] }),
    'The level is what the data in that month can support. LEVEL_1 outcomes are conservative/optimistic intervals and can never confirm a correction.')}`;
}

// ------------------------------------------------------------------ 3. experiments and portfolios
export function rpExperiments(ctx) {
  const resp = ctx.api.rpExperiments;
  const g = gate(resp, 'replay experiments');
  if (g) return g;
  const exps = resp.data.experiments || [];
  if (!exps.length) return empty('No experiments have been run', 'An experiment is immutable: it records its configuration, its input generation and its own isolated portfolios.');
  const rows = exps.map((e) => {
    const lv = Object.fromEntries((e.outcomes || []).map((o) => [o.evidence_level, o]));
    return { id: e.experiment_id, kind: e.kind, decisions: e.decisions, seed: e.random_seed, invalid: e.invalidated, l1: lv.LEVEL_1_CANDLE, l3: lv.LEVEL_3_EXECUTION, gen: e.body?.generation };
  });
  return `${staleNote(resp, 'Experiment data')}${evidenceTag('SIMULATED PORTFOLIO: historical replay of recorded candles; never live paper trading')}
    ${sec('Experiments', table({ id: 'rp-experiments', rows, cols: [
    { key: 'id', label: 'Experiment' }, { key: 'kind', label: 'Kind', fmt: (r) => lbl(r.kind) }, { key: 'decisions', label: 'Decisions', num: true, fmt: (r) => cnt(r.decisions), sort: (r) => r.decisions },
    { key: 'l1', label: 'Candle-bounded P&L (conservative … optimistic)', fmt: (r) => (r.l1 ? `${usd(r.l1.pnl_conservative)} … ${usd(r.l1.pnl_optimistic)}` : na(ABSENT.notApplicable)), sort: (r) => r.l1?.pnl_conservative },
    { key: 'l3', label: 'Simulated P&L (execution-grade)', num: true, fmt: (r) => (r.l3 ? usd(r.l3.pnl_confirmed ?? r.l3.pnl_conservative) : na(ABSENT.notApplicable)), sort: (r) => r.l3?.pnl_conservative },
    { key: 'gen', label: 'Input generation', fmt: (r) => esc(r.gen || NA) }, { key: 'invalid', label: 'Valid', fmt: (r) => (r.invalid ? pill('Invalidated', 'bad', 'a look-ahead or integrity incident invalidated this experiment') : pill('Valid', 'good')) }] }),
    'Frozen Central is not replayed: its historical decisions cannot be reproduced without its own recorded state, so it is reported unavailable, never approximated.')}`;
}

// ------------------------------------------------------------------ 4. parity
export function rpParity(ctx) {
  const resp = ctx.api.rpParity;
  const g = gate(resp, 'historical-to-live parity');
  if (g) return g;
  const d = resp.data;
  const gates = d.latest_gates || [];
  return `${staleNote(resp, 'Parity data')}${evidenceTag('HISTORICAL-TO-LIVE PARITY: how well replay reproduces recorded live behaviour')}
    ${gates.length ? sec('Independent gates (latest run)', table({ id: 'rp-gates', rows: gates, cols: [{ key: 'gate', label: 'Gate', fmt: (r) => lbl(r.gate) }, { key: 'status', label: 'Status', fmt: (r) => tone(r.status, GATE_TONE) },
    { key: 'comparable', label: 'Comparable cases', num: true, fmt: (r) => cnt(r.comparable), sort: (r) => r.comparable }, { key: 'quarantined', label: 'Quarantined', num: true, fmt: (r) => cnt(r.quarantined), sort: (r) => r.quarantined },
    { key: 'reasons', label: 'Reasons', fmt: (r) => esc(String(r.reasons || '').slice(0, 160)) }] }), esc(d.note || '')) : empty('No parity run has been recorded', 'Parity compares the replay with what the live system actually recorded; with nothing recorded there is nothing to compare.')}`;
}

// ------------------------------------------------------------------ 5. verification and holdout
export function rpVerify(ctx) {
  const resp = ctx.api.rpVerification;
  const g = gate(resp, 'independent improvement verification');
  if (g) return g;
  const d = resp.data;
  const f = d.findings || [];
  const hold = d.holdout_access || [];
  return `${staleNote(resp, 'Verification data')}${evidenceTag('HISTORICAL RESEARCH: replay can never supply the 16 prospective weeks; prospective shadow evidence is separate')}
    ${info('The strongest classification a replay can reach is "awaiting prospective validation". Improvements measured on candle-bounded outcomes are diagnostic only.')}
    ${sec('Findings', f.length ? table({ id: 'rp-findings', rows: f, cols: [{ key: 'subject', label: 'Subject' }, { key: 'versus', label: 'Versus' }, { key: 'classification', label: 'Classification', fmt: (r) => tone(r.classification, CLASS_TONE) },
    { key: 'experiment_id', label: 'Experiment' }, { key: 'created_ms', label: 'Recorded', fmt: (r) => esc(utc(r.created_ms)), sort: (r) => r.created_ms }] }) : empty('No comparisons have been verified yet'))}
    ${sec('Sealed holdout', hold.length ? `<div class="rl-chips">${hold.map((h) => pill(`${humanize(String(h.purpose).toLowerCase())}: opened ${h.n}×`, 'warn')).join(' ')}</div>` : tiles([tile('Holdout reads', '0', 'never opened: still untouched', 'good')]),
    'Every read of the sealed holdout is recorded permanently. A holdout that has been read is described as exposed, never as untouched.')}`;
}

// ------------------------------------------------------------------ 6. health and incidents
export function rpHealth(ctx) {
  const resp = ctx.api.rpIncidents;
  const g = gate(resp, 'replay incidents');
  if (g) return g;
  const inc = resp.data.incidents || [];
  const bad = inc.filter((i) => i.invalidates).length;
  return `${staleNote(resp, 'Incident data')}
    ${tiles([tile('Incidents recorded', cnt(inc.length), 'most recent 100', inc.length ? 'warn' : 'neutral'), tile('Invalidating', cnt(bad), 'look-ahead or integrity faults that void an experiment', bad ? 'bad' : 'neutral')])}
    ${sec('Incidents', inc.length ? table({ id: 'rp-incidents', rows: inc, cols: [{ key: 'at_ms', label: 'When', fmt: (r) => esc(utc(r.at_ms)), sort: (r) => r.at_ms }, { key: 'kind', label: 'Kind', fmt: (r) => lbl(r.kind) },
    { key: 'experiment_id', label: 'Experiment' }, { key: 'ref', label: 'Reference' }, { key: 'detail', label: 'Detail' }, { key: 'invalidates', label: 'Invalidates', fmt: (r) => (r.invalidates ? pill('Yes', 'bad') : 'No') }] }) : empty('No incidents recorded'))}`;
}
