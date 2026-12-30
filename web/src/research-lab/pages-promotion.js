// Autonomous Evolution & Promotion pages. PAPER RESEARCH ONLY / READ-ONLY / NO CONTROLS: nothing on these pages can promote, roll back, edit a policy or change the controller mode.
// Everything comes from the promotion controller's published snapshots. Absent evidence is shown as such, never as zero, and historical or synthetic evidence is never presented as a verified improvement.
import {
  esc, na, ABSENT, tile, tiles, sec, info, empty, pill, table, staleNote, stateGate, utc,
} from './ui-kit.js';
import { humanize, isNum, fmtInt, NA } from './format.js';

export const PROMOTION_BANNER = 'AUTONOMOUS PAPER RESEARCH ONLY / READ-ONLY VIEW / NO REAL FUNDS / MAXIMUM LEVERAGE 20×';
const lbl = (k) => esc(humanize(String(k ?? '').toLowerCase().replace(/_/g, ' ')));
const cnt = (v) => (isNum(v) ? esc(fmtInt(v)) : na(ABSENT.notPublished));
const txt = (v) => (v === null || v === undefined || v === '' ? na(ABSENT.notPublished) : esc(String(v)));
const arr = (v) => (Array.isArray(v) ? v : []);
const gate = (resp, what) => stateGate(resp, what);

const CONN_TONE = { CONNECTED_AND_CONSUMED: 'good', CONNECTED_BUT_INELIGIBLE: 'warn', SHADOW_ONLY: 'active', PROPOSAL_ONLY: 'active', DISCONNECTED: 'bad', UNAVAILABLE: 'neutral' };
const STATE_TONE = (s) => (/REJECTED|RETIRED|INELIGIBLE|ROLLED_BACK|DETERIORATION/.test(s) ? 'bad' : /ACTIVE|MONITORING|ELIGIBLE/.test(s) ? 'good' : /INSUFFICIENT|RESEARCH_ONLY/.test(s) ? 'warn' : 'active');
const VERDICT_TONE = { VERIFIED_AUTONOMOUS_IMPROVEMENT: 'good', AUTONOMOUS_REGRESSION: 'bad', AUTOMATIC_ROLLBACK_COMPLETED: 'warn', NO_MEASURABLE_IMPROVEMENT: 'warn', NO_AUTONOMOUS_CHANGE: 'neutral', CORRECTION_REJECTED: 'neutral' };
const pillOf = (k, tones, fallback = 'neutral') => pill(humanize(String(k ?? 'unknown').toLowerCase().replace(/_/g, ' ')), typeof tones === 'function' ? tones(k) : tones[k] || fallback);
const STAGES = ['Discovery', 'Historical testing', 'Walk-forward', 'Holdout', 'Shadow testing', 'Independent review', 'Promotion', 'Monitoring', 'Rollback'];
const STAGE_OF = {
  DISCOVERED: 0, EVIDENCE_SCREENING: 0, CANDIDATE_CREATED: 0, RESEARCH_ONLY: 0, HISTORICAL_SCREENING: 1, HISTORICAL_REJECTED: 1, WALK_FORWARD_TESTING: 2, WALK_FORWARD_REJECTED: 2, HOLDOUT_TESTING: 3, HOLDOUT_REJECTED: 3,
  AWAITING_PROSPECTIVE_SHADOW: 4, PROSPECTIVE_SHADOW_RUNNING: 4, INSUFFICIENT_EVIDENCE: 4, INDEPENDENT_REVIEW: 5, REVIEW_REJECTED: 5, PROMOTION_ELIGIBLE: 6, PAPER_CANARY: 6, PAPER_ACTIVE: 6, MONITORING: 7, DETERIORATION_DETECTED: 7, ROLLED_BACK: 8,
};
const failedReqs = (c) => arr(c.gate?.requirements).filter((r) => !r.passed);
const policyRows = (p) => Object.entries(p?.params || {}).filter(([, v]) => typeof v === 'number' || typeof v === 'string' || typeof v === 'boolean').map(([k, v]) => ({ k, v }));

// ------------------------------------------------------------------ 1. overview
export function pmOverview(ctx) {
  const resp = ctx.api.pmSummary;
  const g = gate(resp, 'promotion overview');
  if (g) return g;
  const d = resp.data;
  const states = d.candidates_by_state || {};
  const total = Object.values(states).reduce((a, b) => a + (isNum(b) ? b : 0), 0);
  const rq = d.requests || {};
  const last = d.last_autonomous_action;
  return `${staleNote(resp, 'Promotion data')}
    ${sec('Is JEV currently improving, and what has it learned?', `<p class="rl-lead">${esc(d.plain_language || '')}</p><div>${pillOf(d.overall_verdict, VERDICT_TONE)}</div>`,
    'This answer is derived only from recorded evidence. A promotion, a passing test or a profitable trade never produces "verified improvement".')}
    ${tiles([
    tile('Controller mode', esc(humanize(String(d.mode || '').toLowerCase().replace(/_/g, ' '))), d.mode === 'OBSERVE_ONLY' ? 'observing only: nothing can be activated' : 'set by a person, never by the controller', d.mode === 'OBSERVE_ONLY' ? 'neutral' : 'warn'),
    tile('Automatic promotion', esc(humanize(String(d.automatic_promotion_status || 'disabled').toLowerCase())), 'disabled until deployment is verified and a person enables it', d.automatic_promotion_status === 'ENABLED' ? 'warn' : 'neutral'),
    tile('Fusion champion', txt(d.champion), 'current paper policy', 'neutral'), tile('Previous champion', txt(d.previous_champion), 'kept for rollback and comparison', 'neutral'),
    tile('Frozen benchmark', txt(d.frozen_benchmark), 'never changed by a promotion', 'neutral'),
    tile('Candidates', cnt(total), total ? 'across the whole lifecycle' : 'none yet', 'neutral'),
    tile('Authorisations', cnt(rq.issued), `${fmtInt(rq.consumed ?? 0)} adopted by Fusion · ${fmtInt(rq.rejected ?? 0)} refused`, 'neutral'),
    tile('Rollback requests', cnt(rq.rollbacks_issued), 'safety or performance', rq.rollbacks_issued ? 'warn' : 'neutral'),
    tile('Leverage ceiling', `${esc(d.hard_limits?.max_leverage ?? NA)}×`, 'never clamped; real trading impossible', 'neutral')])}
    ${sec('Current evidence limitations', `<ul class="rl-list">${arr(d.limitations).map((x) => `<li>${esc(x)}</li>`).join('')}</ul>`)}
    ${sec('Last autonomous action', last ? `<div>${esc(utc(last.at_ms))} · ${esc(last.candidate_id || '')} → ${lbl(last.to_state)}<div class="rl-note">${esc(last.reason || '')}</div></div>` : empty('No autonomous action yet', 'The controller has not moved any candidate.'))}`;
}

// ------------------------------------------------------------------ 2. knowledge transfer center
export function pmKnowledge(ctx) {
  const resp = ctx.api.pmKnowledge;
  const g = gate(resp, 'knowledge transfer');
  if (g) return g;
  const d = resp.data;
  const prods = arr(d.producers);
  return `${staleNote(resp, 'Knowledge-transfer data')}
    ${info('Only findings that pass the evidence screen can become candidates. A connected producer can still be ineligible: historical evidence never supports a paper promotion.')}
    ${sec('Producers', table({ id: 'pm-producers', rows: prods, emptyText: 'No producers.', cols: [
    { key: 'name', label: 'Engine', fmt: (r) => esc(r.name || r.producer) }, { key: 'connection', label: 'Connection', fmt: (r) => pillOf(r.connection, CONN_TONE) },
    { key: 'received', label: 'Received', num: true, fmt: (r) => cnt(r.received), sort: (r) => r.received }, { key: 'quarantined', label: 'Quarantined', num: true, fmt: (r) => cnt(r.quarantined), sort: (r) => r.quarantined },
    { key: 'consumed_as_candidates', label: 'Became candidates', num: true, fmt: (r) => cnt(r.consumed_as_candidates), sort: (r) => r.consumed_as_candidates },
    { key: 'evidence_classes', label: 'Evidence classes', fmt: (r) => esc(Object.entries(r.evidence_classes || {}).map(([k, v]) => `${humanize(k.toLowerCase())}: ${v}`).join(', ') || NA) },
    { key: 'destination', label: 'Destination', fmt: (r) => esc(r.destination || NA) }, { key: 'blockers', label: 'Current blockers', fmt: (r) => esc(arr(r.blockers).join('; ') || NA) },
    { key: 'last_seen', label: 'Last seen', fmt: (r) => (r.last_seen ? esc(utc(r.last_seen)) : na(ABSENT.notConnected)), sort: (r) => r.last_seen }] }))}
    ${sec('Transfer history', table({ id: 'pm-history', rows: arr(d.history), emptyText: 'Nothing has been received yet.', cols: [
    { key: 'first_seen_ms', label: 'Received', fmt: (r) => esc(utc(r.first_seen_ms)), sort: (r) => r.first_seen_ms }, { key: 'producer', label: 'Producer', fmt: (r) => lbl(r.producer) }, { key: 'source_record', label: 'Source record', fmt: (r) => esc(String(r.source_record).slice(0, 60)) },
    { key: 'evidence_class', label: 'Evidence', fmt: (r) => lbl(r.evidence_class) }, { key: 'independent_count', label: 'Independent', num: true, fmt: (r) => cnt(r.independent_count), sort: (r) => r.independent_count },
    { key: 'status', label: 'Status', fmt: (r) => lbl(r.status) }] }))}`;
}

// ------------------------------------------------------------------ 3. candidate pipeline
export function pmPipeline(ctx) {
  const resp = ctx.api.pmCandidates;
  const g = gate(resp, 'candidate pipeline');
  if (g) return g;
  const d = resp.data;
  const cs = arr(d.candidates);
  const bar = (c) => { const at = STAGE_OF[c.state] ?? 0; return `<ol class="rl-steps" aria-label="lifecycle progress">${STAGES.map((s, i) => `<li class="${i < at ? 'done' : i === at ? 'now' : ''}">${esc(s)}</li>`).join('')}</ol>`; };
  return `${staleNote(resp, 'Candidate data')}
    ${sec('Candidate types the controller can act on', `<div class="rl-chips">${arr(d.supported_types).map((t) => pill(humanize(t.toLowerCase().replace(/_/g, ' ')), 'good', 'has a real receiver in Fusion')).join(' ') || na(ABSENT.notPublished)}</div>`,
    'Anything else is recorded as an explicit blocker, never converted into an unrelated parameter change.')}
    ${sec('Unsupported types', `<div class="rl-chips">${arr(d.unsupported_types).map((t) => pill(humanize(t.toLowerCase().replace(/_/g, ' ')), 'neutral', 'no downstream receiver')).join(' ')}</div>`)}
    ${cs.length ? cs.map((c) => `<section class="rl-sec"><div class="rl-sec-title">${esc(c.candidate_id)} · ${lbl(c.category)} ${pillOf(c.state, STATE_TONE)}</div><div class="rl-sec-body">${bar(c)}
      <div class="rl-note">Parent policy ${esc(c.parent_policy || NA)} · changes ${esc(JSON.stringify(c.changes || {}))} · origin ${lbl(c.origin)}</div>
      ${failedReqs(c).length ? `<div class="rl-note"><strong>Remaining requirements:</strong> ${esc(failedReqs(c).map((r) => humanize(r.requirement.toLowerCase().replace(/_/g, ' '))).join(', '))}</div>` : ''}
      ${arr(c.failures).map((f) => `<div class="rl-note"><strong>${lbl(f.classification)}</strong> → follow-up: ${lbl(f.follow_up)}</div>`).join('')}</div></section>`).join('') : empty('No candidates yet', 'Candidates appear when Fusion or Decision Evaluation produce a supported, bounded correction.')}`;
}

// ------------------------------------------------------------------ 4. champion history
export function pmChampions(ctx) {
  const resp = ctx.api.pmChampions;
  const g = gate(resp, 'champion history');
  if (g) return g;
  const d = resp.data;
  if (d.note) return empty('Fusion could not be read', d.note);
  const cur = d.current?.policy;
  const prev = d.previous?.policy;
  const diff = Object.keys({ ...(cur?.params || {}), ...(prev?.params || {}) }).filter((k) => JSON.stringify(cur?.params?.[k]) !== JSON.stringify(prev?.params?.[k]))
    .map((k) => ({ k, was: prev?.params?.[k], now: cur?.params?.[k] }));
  return `${staleNote(resp, 'Champion data')}
    ${tiles([tile('Current champion', txt(cur?.policy_id), esc(d.current?.portfolio || ''), 'good'), tile('Previous champion', txt(prev?.policy_id), 'rollback target', 'neutral'),
    tile('Frozen Fusion', txt(d.frozen?.policy?.policy_id), 'immutable reference policy', 'neutral'), tile('New entries', d.entries_paused ? 'Paused' : 'Open', d.entries_paused ? 'a safety rollback paused new entries' : 'normal', d.entries_paused ? 'bad' : 'neutral')])}
    ${info(d.central?.note || 'The existing Central portfolio is a separate benchmark and is never affected by a Fusion promotion.')}
    ${sec('Side by side: previous vs current champion', prev && cur ? table({ id: 'pm-diff', rows: diff, emptyText: 'The two policies are identical.', cols: [{ key: 'k', label: 'Parameter', fmt: (r) => lbl(r.k) },
    { key: 'was', label: prev.policy_id, fmt: (r) => txt(r.was) }, { key: 'now', label: cur.policy_id, fmt: (r) => txt(r.now) }] }) : empty('Only one policy exists', 'No promotion has happened, so there is nothing to compare.'))}
    ${sec('Policy bundles and activation receipts', table({ id: 'pm-bundles', rows: arr(d.bundles), emptyText: 'No bundle has been created.', cols: [
    { key: 'version', label: 'Version', num: true, fmt: (r) => cnt(r.version), sort: (r) => r.version }, { key: 'policy_id', label: 'Policy', fmt: (r) => esc(r.policy_id) }, { key: 'candidate_id', label: 'Candidate', fmt: (r) => esc(r.candidate_id) },
    { key: 'changes', label: 'Changes', fmt: (r) => esc(JSON.stringify(r.body?.changes || {})) }, { key: 'digest', label: 'Digest', fmt: (r) => esc(String(r.digest).slice(0, 12)) },
    { key: 'receipt', label: 'Activation receipt', fmt: (r) => (r.receipt ? pill(r.receipt.verified ? 'Verified' : 'Mismatch', r.receipt.verified ? 'good' : 'bad', 'Fusion decided under the promoted policy') : pill('Not yet', 'neutral')) }] }))}`;
}

// ------------------------------------------------------------------ 5. promotion evidence
export function pmEvidence(ctx) {
  const resp = ctx.api.pmCandidates;
  const g = gate(resp, 'promotion evidence');
  if (g) return g;
  const ev = ctx.api.pmEvidence?.data || {};
  const cs = arr(resp.data.candidates).filter((c) => c.gate);
  const opp = ev.opportunities || {};
  return `${staleNote(resp, 'Evidence data')}
    ${tiles([tile('Independent opportunities counted', cnt(opp.counted), 'scenarios never add to this number', 'neutral'), tile('Opportunities excluded', cnt(opp.excluded), 'incomplete evidence', 'neutral'),
    tile('Scenarios recorded', cnt(opp.scenarios_counted_as_zero_extra), 'leverages, margins and replays of one opportunity', 'neutral')])}
    ${info('Promotion needs 100 matched independent opportunities, 16 prospective weeks and an independent VALIDATED_IMPROVEMENT verdict. None of these can be supplied by historical replay or synthetic tests.')}
    ${cs.length ? cs.map((c) => `<section class="rl-sec"><div class="rl-sec-title">${esc(c.candidate_id)} · promotion requirements ${pill(c.gate.verdict === 'GATE_PASSED' ? 'All passed' : 'Blocked', c.gate.verdict === 'GATE_PASSED' ? 'good' : 'warn')}</div><div class="rl-sec-body">${table({ id: `pm-gate-${c.candidate_id}`, rows: arr(c.gate.requirements), cols: [
    { key: 'requirement', label: 'Requirement', fmt: (r) => lbl(r.requirement) }, { key: 'passed', label: 'Status', fmt: (r) => pill(r.passed ? 'Passed' : 'Not met', r.passed ? 'good' : 'bad') }, { key: 'detail', label: 'Detail', fmt: (r) => esc(r.detail || NA) }] })}</div></section>`).join('')
    : empty('No candidate has reached the promotion gate', 'Requirements are shown once a candidate is in prospective shadow testing.')}
    ${sec('Evidence screens', table({ id: 'pm-evidence', rows: arr(ev.findings), emptyText: 'No findings.', cols: [
    { key: 'producer', label: 'Producer', fmt: (r) => lbl(r.producer) }, { key: 'source_record', label: 'Record', fmt: (r) => esc(String(r.source_record).slice(0, 40)) }, { key: 'evidence_class', label: 'Evidence', fmt: (r) => lbl(r.evidence_class) },
    { key: 'independent_count', label: 'Independent', num: true, fmt: (r) => cnt(r.independent_count), sort: (r) => r.independent_count },
    { key: 'dq', label: 'Data quality', fmt: (r) => lbl(r.dimensions?.data_quality) }, { key: 'dwn', label: 'Downstream', fmt: (r) => lbl(r.dimensions?.downstream_feasibility) },
    { key: 'p', label: 'May support promotion', fmt: (r) => pill(r.permitted?.permitted?.PAPER_PROMOTION || 'NO', r.permitted?.permitted?.PAPER_PROMOTION === 'YES' ? 'good' : 'neutral') }] }))}`;
}

// ------------------------------------------------------------------ 6. learning and correction lineage
export function pmLineage(ctx) {
  const resp = ctx.api.pmLineage;
  const g = gate(resp, 'learning lineage');
  if (g) return g;
  const items = arr(resp.data.items);
  if (!items.length) return empty('No lineage yet', 'Lineage links a finding to its candidate, tests, authorisation, receipt and verdict once they exist.');
  return `${staleNote(resp, 'Lineage data')}${items.map((it) => `<section class="rl-sec"><div class="rl-sec-title">${esc(it.candidate_id)} ${it.verdict ? pillOf(it.verdict, VERDICT_TONE) : ''}</div><div class="rl-sec-body">
    <div class="rl-note"><strong>Finding</strong> ${it.finding ? `${lbl(it.finding.producer)} · ${esc(it.finding.source_record || '')} · ${lbl(it.finding.evidence_class)}` : esc(NA)}</div>
    <ol class="rl-steps">${arr(it.transitions).map((t) => `<li class="done">${lbl(t.state)}<span class="rl-note">${esc(utc(t.at_ms))}</span></li>`).join('')}</ol>
    ${arr(it.requests).length ? `<div class="rl-note"><strong>Requests</strong> ${arr(it.requests).map((r) => `${lbl(r.kind)} ${lbl(r.state)}`).join(' · ')}</div>` : ''}
    ${arr(it.receipts).length ? `<div class="rl-note"><strong>Receipts</strong> ${arr(it.receipts).map((r) => (r.verified ? 'verified' : 'mismatch')).join(' · ')}</div>` : ''}
    ${arr(it.failures).map((f) => `<div class="rl-note"><strong>Failed:</strong> ${lbl(f.classification)} → ${lbl(f.follow_up)}</div>`).join('')}</div></section>`).join('')}`;
}

// ------------------------------------------------------------------ 7. rollback monitor
export function pmRollback(ctx) {
  const resp = ctx.api.pmRollbacks;
  const g = gate(resp, 'rollback monitor');
  if (g) return g;
  const d = resp.data;
  const h = ctx.api.pmHealth?.data || {};
  return `${staleNote(resp, 'Monitoring data')}
    ${tiles([tile('Previous safe policy', txt(d.previous_safe_policy), 'restored if the champion deteriorates', 'neutral'), tile('Rollback requests', cnt(arr(d.requests).length), 'most recent 100', arr(d.requests).length ? 'warn' : 'neutral'),
    tile('Cooldown', h.cooldown_until_ms ? esc(utc(h.cooldown_until_ms)) : 'None', 'no new promotion in this scope until then', h.cooldown_until_ms ? 'warn' : 'neutral')])}
    ${info('A single ordinary losing trade never triggers a rollback. Statistical rollback needs enough decisions made after the promotion; hard safety failures roll back at once.')}
    ${sec('Monitoring checks', table({ id: 'pm-checks', rows: arr(d.checks), emptyText: 'Nothing is being monitored: no policy has been promoted.', cols: [
    { key: 'at_ms', label: 'When', fmt: (r) => esc(utc(r.at_ms)), sort: (r) => r.at_ms }, { key: 'subject', label: 'Candidate', fmt: (r) => esc(r.subject) }, { key: 'versus', label: 'Versus', fmt: (r) => txt(r.versus) },
    { key: 'verdict', label: 'Verdict', fmt: (r) => pillOf(r.verdict, (k) => (k === 'DETERIORATING' || k === 'SAFETY_FAILURE' ? 'bad' : k === 'NOT_DETERIORATING' ? 'good' : 'neutral')) }] }))}
    ${sec('Rollback requests', table({ id: 'pm-rollbacks', rows: arr(d.requests), emptyText: 'No rollback has been requested.', cols: [
    { key: 'at_ms', label: 'When', fmt: (r) => esc(utc(r.at_ms)), sort: (r) => r.at_ms }, { key: 'candidate_id', label: 'Candidate', fmt: (r) => esc(r.candidate_id) }, { key: 'request_id', label: 'Request', fmt: (r) => esc(String(r.request_id).slice(0, 18)) },
    { key: 'state', label: 'State', fmt: (r) => lbl(r.state) }] }))}`;
}

// ------------------------------------------------------------------ evidence integrity (part of independent improvement verification)
const INTEGRITY_TONE = (st) => (/CLOSED|VERIFIED/.test(st) ? 'good' : /ESCALATED|NEEDS_REVIEW|REOPENED/.test(st) ? 'bad' : 'warn');
// A raw count is never evidence by itself. Every figure below says what it counts; an unknown is shown as not available, never as zero.
function integrityPanel(resp) {
  const d = resp?.data;
  if (!d || !Array.isArray(d.census)) return sec('Evidence integrity', `<p class="rl-lead">${na(ABSENT.notPublished)}</p>`, 'The controller has not published its evidence-integrity audit yet (publisher upgrade pending).');
  const open = arr(d.findings).filter((f) => arr(d.open).includes(f.finding_id));
  return `${sec('Evidence integrity: what the counts really are', table({ id: 'pm-integrity-census', rows: arr(d.census), emptyText: 'No component has been audited yet.', cols: [
    { key: 'component', label: 'Component', fmt: (r) => lbl(r.component) }, { key: 'available', label: 'Source', fmt: (r) => pill(r.available ? 'Readable' : 'Unavailable', r.available ? 'good' : 'neutral') },
    { key: 'raw_records', label: 'Raw records', num: true, fmt: (r) => cnt(r.raw_records) }, { key: 'unique_observations', label: 'Unique observations', num: true, fmt: (r) => cnt(r.unique_observations) },
    { key: 'unique_opportunities', label: 'Unique opportunities', num: true, fmt: (r) => cnt(r.unique_opportunities) }, { key: 'independent_evidence', label: 'Independent evidence', num: true, fmt: (r) => cnt(r.independent_evidence) },
    { key: 'redundant_revisions', label: 'Redundant revisions', num: true, fmt: (r) => cnt(r.redundant_revisions) }, { key: 'empty_evidence', label: 'Empty evidence', num: true, fmt: (r) => cnt(r.empty_evidence) },
    { key: 'quarantined_evidence', label: 'Quarantined', num: true, fmt: (r) => cnt(r.quarantined_evidence) }] }), esc(d.definitions?.note || ''))}
    ${sec(`Integrity investigations (${open.length} open)`, table({ id: 'pm-integrity-findings', rows: arr(d.findings), emptyText: 'No evidence-integrity problem has been found.', cols: [
    { key: 'component', label: 'Component', fmt: (r) => lbl(r.component) }, { key: 'kind', label: 'Problem', fmt: (r) => lbl(r.kind) }, { key: 'severity', label: 'Severity', fmt: (r) => lbl(r.severity) },
    { key: 'state', label: 'State', fmt: (r) => pillOf(r.state, INTEGRITY_TONE) }, { key: 'material', label: 'Blocks promotion', fmt: (r) => (r.material ? 'Yes, until verified' : 'No (reporting only)') },
    { key: 'observed', label: 'Observed', fmt: (r) => txt(r.observed) }] }), 'A correction is closed only after a later run reproduces the corrected figures. The original records are never rewritten.')}`;
}

// ------------------------------------------------------------------ 8. independent improvement verification
export function pmImprovement(ctx) {
  const resp = ctx.api.pmImprovement;
  const g = gate(resp, 'improvement verification');
  if (g) return g;
  const d = resp.data;
  return `${staleNote(resp, 'Verification data')}
    ${sec('Verdict', `<p class="rl-lead">${esc(d.plain_language || '')}</p>${pillOf(d.overall, VERDICT_TONE)}`, esc(d.note || ''))}
    ${integrityPanel(ctx.api.pmIntegrity)}
    ${info('A verified autonomous improvement needs independent post-promotion evidence from decisions made after the promotion, an autonomous origin and no human intervention recorded against the change.')}
    ${sec('Who made each change', `<div class="rl-chips">${Object.entries(d.origin_counts || {}).map(([k, v]) => pill(`${humanize(k.toLowerCase().replace(/_/g, ' '))}: ${v}`, k === 'AUTONOMOUS' ? 'active' : 'neutral')).join(' ') || na(ABSENT.notPublished)}</div>`)}
    ${sec('Verdict history', table({ id: 'pm-verdicts', rows: arr(d.history), emptyText: 'No verdict yet.', cols: [{ key: 'at_ms', label: 'When', fmt: (r) => esc(utc(r.at_ms)), sort: (r) => r.at_ms }, { key: 'verdict', label: 'Verdict', fmt: (r) => pillOf(r.verdict, VERDICT_TONE) }] }))}
    ${sec('Recorded human and infrastructure interventions', table({ id: 'pm-interventions', rows: arr(d.interventions), emptyText: 'No intervention has been recorded.', cols: [
    { key: 'at_ms', label: 'When', fmt: (r) => esc(utc(r.at_ms)), sort: (r) => r.at_ms }, { key: 'origin', label: 'Origin', fmt: (r) => lbl(r.origin) }, { key: 'description', label: 'Description', fmt: (r) => esc(r.description) }, { key: 'ref', label: 'Reference', fmt: (r) => txt(r.ref) }] }))}`;
}

// ------------------------------------------------------------------ 9. controller health and audit
export function pmHealth(ctx) {
  const resp = ctx.api.pmHealth;
  const g = gate(resp, 'controller health');
  if (g) return g;
  const d = resp.data;
  const audit = ctx.api.pmAudit?.data || {};
  const last = d.last_run;
  return `${staleNote(resp, 'Controller health')}
    ${tiles([tile('Mode', esc(humanize(String(d.mode || '').toLowerCase().replace(/_/g, ' '))), 'changed only by a person', 'neutral'), tile('Last run', last ? esc(utc(last.finished_ms || last.started_ms)) : na(ABSENT.awaiting), last ? lbl(last.status) : '', last?.status === 'FAILED' ? 'bad' : 'neutral'),
    tile('Fusion readable', d.fusion_readable ? 'Yes' : 'No', '', d.fusion_readable ? 'neutral' : 'bad'), tile('Fusion receiver', d.receiver_present === null || d.receiver_present === undefined ? na(ABSENT.notApplicable) : d.receiver_present ? 'Present' : 'Missing', 'required before automatic modes', d.receiver_present === false ? 'bad' : 'neutral'),
    tile('Protocol', d.protocol_ok ? 'Frozen' : 'Changed', 'a changed protocol refuses to run', d.protocol_ok ? 'neutral' : 'bad'), tile('Pending requests', cnt(arr(d.pending_requests).length), 'awaiting Fusion', 'neutral')])}
    ${info(d.track_a?.note || 'Track A is never touched.')}
    ${sec('Producer connections', table({ id: 'pm-conn', rows: Object.entries(d.producers || {}).map(([k, v]) => ({ k, ...v })), emptyText: 'No producer has been read yet.', cols: [{ key: 'k', label: 'Producer', fmt: (r) => lbl(r.k) },
    { key: 'state', label: 'State', fmt: (r) => pill(r.state, r.state === 'CONNECTED' ? 'good' : 'neutral') }, { key: 'records', label: 'Records', num: true, fmt: (r) => cnt(r.records) }, { key: 'source', label: 'Source', fmt: (r) => esc(String(r.source || NA)) }] }))}
    ${sec('Incidents', table({ id: 'pm-incidents', rows: arr(d.incidents), emptyText: 'No incident recorded.', cols: [{ key: 'at_ms', label: 'When', fmt: (r) => esc(utc(r.at_ms)), sort: (r) => r.at_ms }, { key: 'kind', label: 'Kind', fmt: (r) => lbl(r.kind) },
    { key: 'ref', label: 'Reference', fmt: (r) => txt(r.ref) }, { key: 'detail', label: 'Detail', fmt: (r) => esc(String(r.detail || '').slice(0, 200)) }] }))}
    ${sec('Recent runs', table({ id: 'pm-runs', rows: arr(audit.runs), emptyText: 'No run yet.', cols: [{ key: 'started_ms', label: 'Started', fmt: (r) => esc(utc(r.started_ms)), sort: (r) => r.started_ms }, { key: 'mode', label: 'Mode', fmt: (r) => lbl(r.mode) },
    { key: 'status', label: 'Status', fmt: (r) => pill(r.status, r.status === 'OK' ? 'good' : 'bad') }, { key: 'error', label: 'Error', fmt: (r) => txt(r.error) }] }))}
    ${sec('Mode changes', table({ id: 'pm-modes', rows: arr(audit.mode_log), emptyText: 'The mode has never been changed.', cols: [{ key: 'at_ms', label: 'When', fmt: (r) => esc(utc(r.at_ms)), sort: (r) => r.at_ms }, { key: 'mode', label: 'Mode', fmt: (r) => lbl(r.mode) },
    { key: 'actor', label: 'Actor', fmt: (r) => esc(r.actor) }, { key: 'reason', label: 'Reason', fmt: (r) => txt(r.reason) }] }))}`;
}
