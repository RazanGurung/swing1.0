// Model Rehabilitation pages. Everything shown comes from the engine's published, read-only snapshots. Missing values stay
// visible as "unavailable"/"not published"; historical and walk-forward results are labelled as not prospective evidence.
import {
  esc, na, ABSENT, tile, tiles, sec, note, info, empty, pill, table, progress, staleNote, stateGate, num, utc,
} from './ui-kit.js';
import { humanize, isNum, fmtInt, NA } from './format.js';
import { execEvidenceFacts } from './engine-health.js';

const CLASS_TONE = {
  HEALTHY: 'active', INSUFFICIENT_EVIDENCE: 'neutral', DECLINING: 'warn', UNDERPERFORMING: 'warn', REJECTED: 'bad', REHABILITATION_ELIGIBLE: 'warn',
  REHABILITATION_IN_PROGRESS: 'active', WAITING_FOR_DATA: 'neutral', BLOCKED: 'bad', UNSUPPORTED: 'neutral', UNKNOWN: 'neutral',
};
const VERDICT_TONE = { REHABILITATION_SUCCESSFUL: 'good', IMPROVED: 'good', SHADOW_TESTING: 'active', DEGRADED: 'bad', INTEGRITY_FAILURE: 'bad' };
const classPill = (c) => pill(humanize(String(c || 'UNKNOWN').toLowerCase()), CLASS_TONE[c] || 'neutral');
const verdictPill = (v) => (v ? pill(humanize(String(v).toLowerCase()), VERDICT_TONE[v] || 'neutral') : na(ABSENT.awaiting, 'No terminal verdict yet'));
const when = (v) => (v ? esc(utc(v)) : esc(NA));
const val = (v, d = 4) => (isNum(v) ? esc(num(v, d)) : na(ABSENT.unavailable));
const gate = (resp, what) => stateGate(resp, what);
const items = (resp) => (Array.isArray(resp?.items) ? resp.items : []);
const SCOPE = 'Research only. Rehabilitated candidates are never activated in production or Central Intelligence.';

// ------------------------------------------------------------------ overview

export function rehabOverview(ctx) {
  const resp = ctx.api.rehabSummary;
  const g = gate(resp, 'model rehabilitation summary');
  if (g) return g;
  const s = resp.data;
  const eng = s.engine || {};
  return `${staleNote(resp, 'Rehabilitation data')}
    ${info(`${s.conclusion || 'NO CONFIRMED IMPROVEMENT'}. ${SCOPE}`)}
    ${tiles([
    tile('Models monitored', esc(fmtInt(s.monitored_models)), 'Read-only adapters'), tile('Healthy', esc(fmtInt(s.healthy)), '', 'neutral'),
    tile('Underperforming', esc(fmtInt(s.underperforming)), '', s.underperforming ? 'warn' : 'neutral'), tile('Rejected', esc(fmtInt(s.rejected)), 'Remain visible', s.rejected ? 'warn' : 'neutral'),
    tile('Eligible', esc(fmtInt(s.eligible)), 'Passed the evidence gate'), tile('In rehabilitation', esc(fmtInt(s.in_progress)), ''),
    tile('Awaiting evidence', esc(fmtInt(s.awaiting_evidence)), 'Not judged yet'), tile('Blocked / unsupported', esc(`${fmtInt(s.blocked)} / ${fmtInt(s.unsupported)}`), '')])}
    ${tiles([
    tile('Hypotheses', esc(fmtInt(s.hypotheses)), ''), tile('Candidates', esc(fmtInt(s.candidates_generated)), ''), tile('Historical tests', esc(fmtInt(s.historical_tests_completed)), 'Not prospective'),
    tile('Walk-forward', esc(fmtInt(s.walk_forward_completed)), 'Not prospective'), tile('In shadow test', esc(fmtInt(s.in_shadow)), 'Prospective'),
    tile('Successful', esc(fmtInt(s.successful)), 'Passed independent review', s.successful ? 'good' : 'neutral'), tile('Failed', esc(fmtInt(s.failed)), 'Remembered by research memory'),
    tile('Shadow predictions', esc(fmtInt(s.shadow_predictions)), `${fmtInt(s.missed_opportunities)} missed opportunities recorded`)])}
    ${sec('Engine', `<div class="rl-facts">
      <div><span class="rl-dim">Software</span> ${esc(eng.software || NA)}</div><div><span class="rl-dim">Protocol</span> ${esc(eng.protocol || NA)}</div>
      <div><span class="rl-dim">Open cycles</span> ${esc(fmtInt(s.open_cycles))}</div></div>${execEvidenceFacts(eng, resp.freshness)}
      ${eng.stale ? info('The engine has not completed a run recently. Its published data may be out of date.') : ''}`,
    eng.next_expected?.derived_from ? `Next run is derived from the timer calendar: ${eng.next_expected.derived_from}.` : '')}
    ${sec('Classification', Object.entries(s.by_classification || {}).map(([k, v]) => `${classPill(k)} <strong>${esc(fmtInt(v))}</strong>`).join(' &nbsp; ') || empty('No models assessed yet'))}`;
}

// ------------------------------------------------------------------ models

/** The existing evaluators publish either a verdict string or a decision object; render both without losing the facts. */
const existing = (m) => {
  const d = m.existing_decision;
  if (d && typeof d === 'object') {
    const flags = Array.isArray(d.flags) && d.flags.length ? `flags: ${d.flags.map((f) => humanize(f)).join(', ')}` : 'no flags';
    return `${d.rejected ? 'rejected' : 'not rejected'} · selected ${d.selected ?? NA} · ${flags}`;
  }
  const v = m.existing_verdict;
  if (v && typeof v === 'object') return Object.entries(v).map(([k, x]) => `${humanize(k)}: ${typeof x === 'object' ? JSON.stringify(x) : x}`).join(' · ');
  return d || v || NA;
};

const waiting = (w) => {
  if (!w) return na(ABSENT.notApplicable);
  if (isNum(w.have) && isNum(w.need)) return esc(`${w.reason}: ${fmtInt(w.have)} of ${fmtInt(w.need)}`);
  if (isNum(w.complete_blocks)) return esc(`${w.reason}: ${w.complete_blocks} of ${w.required_blocks} blocks`);
  return esc(w.reason || NA);
};

export function rehabModels(ctx) {
  const resp = ctx.api.rehabModels;
  const g = gate(resp, 'rehabilitation models');
  if (g) return g;
  const rows = items(resp);
  if (!rows.length) return empty('No models are registered with the rehabilitation engine yet');
  const cands = items(ctx.api.rehabCandidates);
  const detail = rows.map((m) => {
    const mine = cands.filter((c) => c.model_id === m.id);
    return `<details class="rl-detail"><summary>${esc(m.label || m.id)} ${classPill(m.classification)}</summary>
      <div class="rl-note">${esc(m.reason || '')}</div>
      <div class="rl-facts"><div><span class="rl-dim">Model id</span> ${esc(m.id)}</div><div><span class="rl-dim">Version</span> ${esc(m.version ?? NA)}</div>
        <div><span class="rl-dim">Evidence mode</span> ${esc(humanize(String(m.evidence_mode || 'unavailable').toLowerCase()))}</div><div><span class="rl-dim">Assessed</span> ${when(m.assessed_at)}</div>
        <div><span class="rl-dim">Existing evaluation</span> ${esc(existing(m))}</div></div>
      ${(m.diagnoses || []).length ? `<div class="rl-sec-title rl-spaced">Diagnoses</div>${(m.diagnoses || []).map((d) => `<div>${pill(humanize(String(d.code).toLowerCase()), d.evidence === 'SUPPORTED' ? 'warn' : 'neutral')} <span class="rl-dim">${esc(humanize(String(d.evidence).toLowerCase()))} (association, not proven cause)</span></div>`).join('')}` : note('No diagnosis recorded.')}
      ${mine.length ? `<div class="rl-sec-title rl-spaced">Candidates</div>${mine.map((c) => `<div>${esc(c.id)} · ${esc(humanize(c.strategy))} ${verdictPill(c.verdict)}</div>`).join('')}` : note('No candidate has been generated for this model.')}
    </details>`;
  }).join('');
  return `${staleNote(resp, 'Rehabilitation data')}
    ${table({ id: 'rehab-models', rows, emptyText: 'No models.', cols: [
    { key: 'id', label: 'Model', fmt: (r) => esc(r.label || r.id), sort: (r) => r.id }, { key: 'asset', label: 'Asset' }, { key: 'family', label: 'Family', fmt: (r) => esc(humanize(r.family || '')) },
    { key: 'classification', label: 'Status', fmt: (r) => classPill(r.classification) },
    { key: 'labeled', label: 'Labelled observations', num: true, fmt: (r) => (isNum(r.labeled) ? esc(fmtInt(r.labeled)) : na(ABSENT.unavailable)), title: 'Forward-labelled evaluations, or historical replay when the mode says so' },
    { key: 'skill_vs_baseline', label: 'Skill vs baseline (Brier)', num: true, fmt: (r) => (isNum(r.skill_vs_baseline) ? esc(num(r.skill_vs_baseline, 4)) : na(ABSENT.insufficient)), title: 'Positive is better than the training-frequency baseline; interval is in the model detail' },
    { key: 'stage', label: 'Stage', fmt: (r) => (r.stage ? esc(humanize(String(r.stage).toLowerCase())) : na(ABSENT.notApplicable)) },
    { key: 'candidates', label: 'Candidates', num: true }, { key: 'waiting_for', label: 'Waiting for', fmt: (r) => waiting(r.waiting_for), sort: () => '' }] })}
    <div class="rl-sec-title rl-spaced">Model details</div>${detail}
    ${note('Skill compares the model with the training-frequency baseline on the same observations. Rejected models stay listed; nothing here changes an existing model.')}`;
}

// ------------------------------------------------------------------ candidates

const metricRow = (m) => `<tr><td>${esc(m.metric)}</td><td class="n">${val(m.original)}</td><td class="n">${val(m.candidate)}</td><td class="n">${val(m.difference)}</td><td>${esc(m.better)}</td></tr>`;

export function rehabCandidates(ctx) {
  const resp = ctx.api.rehabCandidates;
  const g = gate(resp, 'rehabilitation candidates');
  if (g) return g;
  const rows = items(resp);
  if (!rows.length) return empty('No candidates have been generated', 'Candidates appear only after a model passes the evidence gate and a supported diagnosis exists.');
  const detail = rows.map((c) => {
    const h = c.hypothesis;
    const sh = c.shadow;
    const r = c.review;
    return `<details class="rl-detail"><summary>${esc(c.id)} · ${esc(humanize(c.strategy))} ${verdictPill(c.verdict)}</summary>
      <div class="rl-note">${esc(c.verdict_reason || '')}</div>
      <div class="rl-facts"><div><span class="rl-dim">Parent</span> ${esc(c.lineage?.parent || NA)}</div><div><span class="rl-dim">Created</span> ${when(c.created_at)}</div>
        <div><span class="rl-dim">Training cutoff</span> ${when(c.training_cutoff)}</div><div><span class="rl-dim">Family size</span> ${esc(fmtInt(c.family_size))}</div>
        <div><span class="rl-dim">Seed</span> ${esc(c.seed ?? NA)}</div><div><span class="rl-dim">Software</span> ${esc(c.software || NA)}</div></div>
      ${h ? `<div class="rl-sec-title rl-spaced">Hypothesis</div><div>${esc(h.weakness)} → ${esc(h.expected)}</div><div class="rl-dim">Primary metric: ${esc(h.primary_metric)} · required observations ${esc(fmtInt(h.required_n))} · fixed before testing</div>` : ''}
      <div class="rl-sec-title rl-spaced">Historical screen</div>${c.historical ? `<div>${c.historical.passed ? pill('Passed', 'neutral') : pill('Failed', 'bad')} ${esc(c.historical.note)}</div>` : note('Not run.')}
      <div class="rl-sec-title rl-spaced">Walk-forward</div>${c.walk_forward ? `<div>${c.walk_forward.passed === true ? pill('Passed', 'neutral') : c.walk_forward.passed === false ? pill('Failed', 'bad') : na(ABSENT.awaiting)} <span class="rl-dim">historical reconstruction, not prospective</span></div>` : note('Not run.')}
      <div class="rl-sec-title rl-spaced">Prospective shadow test</div>${sh ? `${progress(sh.complete_blocks ?? 0, sh.required_blocks ?? 0, 'Review blocks')}<div class="rl-dim">Shadow predictions are registered before the target candle opens; downtime is recorded as missed, never reconstructed. Review due ${when(sh.review_due)}</div>` : note('Not started.')}
      ${r?.summary ? `<div class="rl-sec-title rl-spaced">Independent review</div><div>${verdictPill(r.verdict)} <span class="rl-dim">${esc(utc(r.reviewed_at))}</span></div>` : ''}
    </details>`;
  }).join('');
  return `${staleNote(resp, 'Rehabilitation data')}
    ${table({ id: 'rehab-cands', rows, emptyText: 'No candidates.', cols: [
    { key: 'id', label: 'Candidate' }, { key: 'model_id', label: 'Parent model' }, { key: 'strategy', label: 'Strategy', fmt: (r) => esc(humanize(r.strategy || '')) },
    { key: 'status', label: 'Status', fmt: (r) => esc(humanize(String(r.status || '').toLowerCase())) }, { key: 'verdict', label: 'Verdict', fmt: (r) => verdictPill(r.verdict) },
    { key: 'created_at', label: 'Created (UTC)', fmt: (r) => when(r.created_at) }] })}
    <div class="rl-sec-title rl-spaced">Candidate details</div>${detail}
    ${note(`${SCOPE} A candidate counts only after the fixed prospective review window.`)}`;
}

// ------------------------------------------------------------------ before / after comparison

export function rehabComparison(ctx) {
  const resp = ctx.api.rehabCandidates;
  const g = gate(resp, 'rehabilitation comparisons');
  if (g) return g;
  const reviewed = items(resp).filter((c) => c.review?.summary);
  if (!reviewed.length) {
    return empty('No prospective comparison exists yet', 'A before/after comparison is shown only after a candidate completes the fixed shadow review window. Historical screens are not used here.');
  }
  return reviewed.map((c) => {
    const s = c.review.summary;
    const rowsHtml = [
      { metric: 'Brier score', better: 'lower', original: s.brier_parent, candidate: s.brier_candidate, difference: isNum(s.brier_parent) && isNum(s.brier_candidate) ? s.brier_candidate - s.brier_parent : null },
      { metric: 'Log loss (paired gain)', better: 'higher', original: null, candidate: null, difference: s.logloss_gain },
      { metric: 'Mean signed error (bias)', better: 'closer to 0', original: s.bias_parent, candidate: s.bias_candidate, difference: null },
      { metric: 'Prediction coverage', better: 'higher', original: 1, candidate: s.coverage, difference: null },
      { metric: 'Net paper result', better: 'higher', original: s.financial?.parent?.net, candidate: s.financial?.candidate?.net, difference: null },
      { metric: 'Maximum drawdown', better: 'lower', original: s.financial?.parent?.max_drawdown, candidate: s.financial?.candidate?.max_drawdown, difference: null },
    ].map(metricRow).join('');
    return sec(`${c.id} vs ${c.lineage?.parent || c.model_id}`, `<div>${verdictPill(c.review.verdict)} <span class="rl-dim">${esc(fmtInt(s.n))} paired observations · prospective shadow review</span></div>
      <div class="rl-table-wrap"><table class="rl-table"><thead><tr><th>Metric</th><th class="n">Original</th><th class="n">Candidate</th><th class="n">Difference</th><th>Better direction</th></tr></thead><tbody>${rowsHtml}</tbody></table></div>`,
    'Unavailable metrics stay unavailable; they are never shown as zero.');
  }).join('');
}

// ------------------------------------------------------------------ learning / research memory

function correctionBlock(c) {
  if (!c) return '';
  const fails = c.failures || [];
  const pauses = c.pauses || [];
  const links = c.followups || [];
  const byClass = Object.entries(c.failures_by_class || {});
  return `${sec('Why corrections failed, and what happened next', `${byClass.length ? `<div class="rl-chips">${byClass.map(([k, n]) => `${pill(humanize(String(k).toLowerCase().replace(/_/g, ' ')), k === 'SCIENTIFIC_FAILURE' ? 'bad' : 'neutral')} <span class="rl-dim">× ${esc(fmtInt(n))}</span>`).join(' ')}</div>` : ''}
    ${table({ id: 'rehab-failures', rows: fails.slice(0, 60), emptyText: 'No failed correction has been analysed yet.', cols: [{ key: 'recorded_at', label: 'Recorded (UTC)', fmt: (r) => when(r.recorded_at) }, { key: 'model_id', label: 'Model' },
    { key: 'failure_class', label: 'Failure class', fmt: (r) => esc(humanize(String(r.failure_class).toLowerCase().replace(/_/g, ' '))) }, { key: 'stage', label: 'Stage', fmt: (r) => esc(humanize(String(r.stage || '').toLowerCase().replace(/_/g, ' '))) },
    { key: 'recommended', label: 'Recommended next step', fmt: (r) => esc(r.recommended?.action ? `${humanize(String(r.recommended.action).toLowerCase().replace(/_/g, ' '))}${r.recommended.reason ? `: ${r.recommended.reason}` : ''}` : NA) }] })}`,
  c.note || 'Only a scientific failure counts toward a repeated-failure pause; a lack of new information or of an allowed intervention does not.')}
    ${sec('Follow-up experiments', table({ id: 'rehab-followups', rows: links, emptyText: 'No follow-up has been generated. A follow-up needs a stored failure analysis that justifies one.', cols: [{ key: 'candidate_id', label: 'Follow-up candidate' },
    { key: 'follows', label: 'Follows' }, { key: 'mechanism', label: 'Mechanism', fmt: (r) => esc(humanize(String(r.mechanism || '').toLowerCase().replace(/_/g, ' '))) }, { key: 'depth', label: 'Depth', num: true }] }), 'Follow-ups are bounded in depth and never repeat an equivalent configuration.')}
    ${sec('Research paused until new evidence', table({ id: 'rehab-pauses', rows: pauses, emptyText: 'No model is paused.', cols: [{ key: 'opened_at', label: 'Opened (UTC)', fmt: (r) => when(r.opened_at) }, { key: 'model_id', label: 'Model' },
    { key: 'reason_class', label: 'Reason', fmt: (r) => esc(humanize(String(r.reason_class || '').toLowerCase().replace(/_/g, ' '))) },
    { key: 'condition', label: 'Resumes when', fmt: (r) => esc(r.condition?.basis || r.reason || NA) }] }), 'A pause states a measurable reconsideration condition; it is never an indefinite stop.')}`;
}

export function rehabLearning(ctx) {
  const resp = ctx.api.rehabLearning;
  const g = gate(resp, 'rehabilitation research memory');
  if (g) return g;
  const d = resp.data;
  const rows = d.entries || [];
  return `${staleNote(resp, 'Rehabilitation data')}
    ${tiles(Object.entries(d.by_status || {}).map(([k, v]) => tile(humanize(String(k).toLowerCase()), esc(fmtInt(v)), '')))}
    ${rows.length ? table({ id: 'rehab-memory', rows, cols: [
    { key: 'recorded_at', label: 'Recorded (UTC)', fmt: (r) => when(r.recorded_at) }, { key: 'asset', label: 'Asset' }, { key: 'family', label: 'Family' },
    { key: 'weakness', label: 'Weakness', fmt: (r) => esc(humanize(String(r.weakness || '').toLowerCase())) }, { key: 'intervention', label: 'Intervention', fmt: (r) => esc(humanize(r.intervention || '')) },
    { key: 'outcome', label: 'Outcome', fmt: (r) => esc(humanize(String(r.outcome || '').toLowerCase())) }, { key: 'evidence_n', label: 'Observations', num: true },
    { key: 'conclusion', label: 'Conclusion' }, { key: 'status', label: 'Status', fmt: (r) => esc(humanize(String(r.status || '').toLowerCase())) }] })
    : empty('No lessons recorded yet', 'Research memory is written only from completed experiments. Nothing is invented to fill it.')}
    ${correctionBlock(d.correction)}
    ${note(d.note || 'Failed approaches are remembered and not repeated unless evidence has materially grown.')}`;
}

// ------------------------------------------------------------------ independent improvement verification

const WIN = [['last_24_hours', '24 hours'], ['last_7_days', '7 days'], ['last_30_days', '30 days'], ['lifetime', 'Lifetime']];
const cell = (v) => {
  if (v === null || v === undefined) return na(ABSENT.unavailable);
  if (typeof v === 'object') return esc(Object.entries(v).map(([k, n]) => `${humanize(k)}: ${n}`).join(', ') || '0');
  return isNum(v) && v > 0 && v < 1 ? esc(`${(v * 100).toFixed(1)}%`) : esc(String(v));
};

export function rehabVerify(ctx) {
  const resp = ctx.api.rehabPerf;
  const g = gate(resp, 'rehabilitation verification report');
  if (g) return g;
  const d = resp.data;
  const qs = d.questions || [];
  const body = qs.map((q) => `<tr><td>${esc(q.question)}</td>${WIN.map(([k]) => `<td class="n">${q.metric ? cell(d[k]?.[q.metric]) : na(ABSENT.insufficient, 'Needs history that does not exist yet')}</td>`).join('')}</tr>`).join('');
  return `${staleNote(resp, 'Rehabilitation data')}
    ${info(`${d.conclusion || 'NO CONFIRMED IMPROVEMENT'}. ${d.conclusion_note || ''}`)}
    <div class="rl-table-wrap"><table class="rl-table"><thead><tr><th>Question</th>${WIN.map(([, l]) => `<th class="n">${esc(l)}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table></div>
    ${sec('Persistence after acceptance', `<div>${esc(d.persistence_after_acceptance || NA)}</div>`)}
    ${sec('Success rate over time', `<div>${esc(d.success_rate_trend?.verdict || NA)}</div>`, 'Comparable only once two 30-day cohorts each have at least five terminal candidates.')}`;
}

// ------------------------------------------------------------------ engine health

export function rehabEngine(ctx) {
  const resp = ctx.api.rehabStatus;
  const g = gate(resp, 'rehabilitation engine status');
  if (g) return g;
  const d = resp.data;
  const e = d.engine || {};
  const r = d.last_resources;
  const inc = ctx.api.rehabIncidents?.data?.incidents || [];
  const srcs = Object.entries(d.sources || {});
  return `${staleNote(resp, 'Rehabilitation engine data')}
    ${tiles([tile('Last successful run', e.last_success ? esc(utc(e.last_success)) : na(ABSENT.awaiting), e.stale ? 'Stale' : '', e.stale ? 'warn' : 'neutral'),
    tile('Runs recorded', esc(fmtInt(e.runs_total)), ''), tile('Unresolved incidents', esc(fmtInt(d.unresolved_incidents)), '', d.unresolved_incidents ? 'warn' : 'neutral'),
    tile('Resource deferrals (24h)', esc(fmtInt(d.resource_deferrals_24h)), 'Runs postponed to protect other services')])}
    ${sec('Execution evidence', execEvidenceFacts(e, resp.freshness))}
    ${sec('Current experiments', (d.queue?.cycles || []).length ? table({ id: 'rehab-queue', rows: d.queue.cycles, cols: [
    { key: 'cycle', label: 'Cycle' }, { key: 'model', label: 'Model' }, { key: 'stage', label: 'Stage', fmt: (r2) => esc(humanize(String(r2.stage).toLowerCase())) },
    { key: 'status', label: 'Status' }, { key: 'reason', label: 'Waiting reason', fmt: (r2) => esc(r2.reason || NA) }] }) : empty('No experiment is open'))}
    ${sec('Scheduled tasks', Object.keys(d.tasks || {}).length ? table({ id: 'rehab-tasks', rows: Object.entries(d.tasks).map(([k, v]) => ({ task: k, ...v })), cols: [
    { key: 'task', label: 'Task' }, { key: 'last_run', label: 'Last finished (UTC)', fmt: (r2) => when(r2.last_run) }, { key: 'status', label: 'Result' }] }) : empty('No task has run yet'))}
    ${sec('Source freshness', srcs.length ? table({ id: 'rehab-src', rows: srcs.map(([k, v]) => ({ source: k, ...v })), cols: [
    { key: 'source', label: 'Source' }, { key: 'status', label: 'Status' }, { key: 'latest_source', label: 'Latest source data (UTC)', fmt: (r2) => when(r2.latest_source) }, { key: 'read_at', label: 'Read at (UTC)', fmt: (r2) => when(r2.read_at) }] }) : empty('No source has been read yet'))}
    ${sec('Last resource sample', r ? `<div class="rl-facts"><div><span class="rl-dim">Load average</span> ${val(r.loadavg, 2)}</div><div><span class="rl-dim">Free disk</span> ${isNum(r.free_disk_mb) ? esc(`${fmtInt(r.free_disk_mb)} MB`) : esc(NA)}</div>
      <div><span class="rl-dim">Free memory</span> ${isNum(r.free_mem_mb) ? esc(`${fmtInt(r.free_mem_mb)} MB`) : esc(NA)}</div><div><span class="rl-dim">Engine database</span> ${isNum(r.db_mb) ? esc(`${num(r.db_mb, 1)} MB`) : esc(NA)}</div>
      <div><span class="rl-dim">Decision</span> ${esc(r.decision || NA)}</div><div><span class="rl-dim">Sampled</span> ${when(r.at)}</div></div>` : empty('No resource sample yet'))}
    ${sec('Incidents', inc.length ? table({ id: 'rehab-inc', rows: inc, cols: [{ key: 'kind', label: 'Kind' }, { key: 'ref', label: 'Reference' }, { key: 'detail', label: 'Detail' },
    { key: 'count', label: 'Count', num: true }, { key: 'last_seen', label: 'Last seen (UTC)', fmt: (r2) => when(r2.last_seen) }, { key: 'resolved', label: 'Resolved', fmt: (r2) => (r2.resolved ? when(r2.resolved) : esc('Open')) }] }) : empty('No incidents recorded'))}
    ${note(`${d.production_activation ? `Production activation: ${d.production_activation}. ` : ''}The engine runs on its own schedule; this page never starts or triggers it.`)}`;
}
