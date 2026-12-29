// Decision Evaluation pages. READ-ONLY EVALUATION / NO PRIMARY PORTFOLIO INFLUENCE / MAXIMUM LEVERAGE 20×.
// Everything comes from the evaluation engine's published snapshots. Absent evidence is shown as such, never as zero. A single outcome is never presented as skill:
// only the independent assessments, with their frozen evidence requirements, can say so.
import {
  esc, na, ABSENT, tile, tiles, sec, info, warn, empty, pill, table, staleNote, stateGate, utc,
} from './ui-kit.js';
import { humanize, isNum, fmtInt, NA } from './format.js';

export const EVALUATION_BANNER = 'READ-ONLY EVALUATION / NO PRIMARY PORTFOLIO INFLUENCE / MAXIMUM LEVERAGE 20×';
const banner = () => `<div class="rl-warnbox rl-sealed" role="note"><strong>${esc(EVALUATION_BANNER)}</strong> — These pages describe decisions that were already recorded. Nothing here can change Central Intelligence, the Fusion primary portfolio, an order, a leverage or a position, and this dashboard has no control that could.</div>`;

const FIN = ['PROFIT', 'LOSS', 'BREAK_EVEN', 'MISSED_PROFIT', 'AVOIDED_LOSS', 'UNRESOLVED'];
const QUAL = ['SUPPORTED_BY_AVAILABLE_EVIDENCE', 'QUESTIONABLE', 'PROCESS_VIOLATION', 'RECURRING_WEAKNESS', 'INSUFFICIENT_EVIDENCE'];
const FIN_TONE = { PROFIT: 'good', AVOIDED_LOSS: 'good', LOSS: 'bad', MISSED_PROFIT: 'warn', BREAK_EVEN: 'neutral', UNRESOLVED: 'neutral' };
const QUAL_TONE = { SUPPORTED_BY_AVAILABLE_EVIDENCE: 'good', QUESTIONABLE: 'warn', PROCESS_VIOLATION: 'bad', RECURRING_WEAKNESS: 'bad', INSUFFICIENT_EVIDENCE: 'neutral' };
const CONCL_TONE = { INDEPENDENTLY_VALIDATED: 'good', POTENTIAL_REPEATABLE_ADVANTAGE: 'active', INSUFFICIENT_EVIDENCE: 'neutral', INCONCLUSIVE: 'neutral', NO_DEMONSTRATED_ADVANTAGE: 'neutral', DETERIORATING: 'bad' };
const STATE_TONE = { HEALTHY: 'good', INSUFFICIENT_EVIDENCE_HEALTHY: 'neutral', WATCH: 'warn', DEGRADED: 'bad', FAILED: 'bad' };
const lbl = (k) => esc(humanize(String(k ?? '').toLowerCase().replace(/_/g, ' ')));
const tag = (k, tones) => (k ? pill(humanize(String(k).toLowerCase().replace(/_/g, ' ')), tones[k] || 'neutral') : esc(NA));
const concl = (c) => tag(c || 'INSUFFICIENT_EVIDENCE', CONCL_TONE);
const cnt = (v) => (isNum(v) ? esc(fmtInt(v)) : esc(NA));
const dollars = (v, d = 2) => (isNum(v) ? `<span class="${v > 0 ? 'rl-pos' : v < 0 ? 'rl-neg' : 'rl-flat'}">${esc(`${v > 0 ? '+' : v < 0 ? '−' : ''}$${Math.abs(v).toFixed(d)}`)}</span>` : na(ABSENT.insufficient));
const money = (v) => (isNum(v) ? `${v < 0 ? '−' : ''}$${Math.abs(v).toFixed(2)}` : NA);
const pc = (v, d = 1) => (isNum(v) ? esc(`${(v * 100).toFixed(d)}%`) : na(ABSENT.unavailable));
const gate = (resp, what) => stateGate(resp, what);
const crumb = (resp) => staleNote(resp, 'Decision evaluation data');
const OPP_KEY = /^O-[a-f0-9]{24}$/;

// ------------------------------------------------------------------ 1. decision evaluation (outcome matrix + drill-down)

function matrix(sum, sel) {
  const m = sum.outcome_matrix || {};
  const head = QUAL.map((q) => `<th scope="col">${lbl(q)}</th>`).join('');
  const rows = FIN.map((f) => `<tr><th scope="row">${tag(f, FIN_TONE)}</th>${QUAL.map((q) => {
    const n = m[`${f}|${q}`] || 0;
    const on = sel === `${f}|${q}`;
    return `<td class="n">${n ? `<button type="button" class="rl-chipbtn${on ? ' active' : ''}" data-rl-dematrix="${f}|${q}" aria-pressed="${on}" title="Show these decisions">${esc(fmtInt(n))}</button>` : '<span class="rl-dim">0</span>'}</td>`;
  }).join('')}</tr>`).join('');
  return `<div class="rl-table-wrap"><table class="rl-table" data-rl-table="de-matrix"><thead><tr><th scope="col">What happened ↓ · evidence quality →</th>${head}</tr></thead><tbody>${rows}</tbody></table></div>`;
}

function detailView(resp, key) {
  if (!key) return '';
  const g = gate(resp, 'this decision');
  if (g) return g;
  const x = resp.data;
  const d = x.decision || {};
  const ev = (x.evaluations || []).slice(-1)[0] || null;
  const t = d.times || {};
  const alt = (x.links || []).filter((l) => !ev || l.rev === ev.rev);
  return sec(`Decision ${esc(d.review_id || key)}`, `
    <div class="rl-facts"><div><span class="rl-dim">Engine</span> ${lbl(d.source_engine)} · ${esc(d.portfolio_id || NA)}</div><div><span class="rl-dim">Asset</span> ${esc(d.asset || NA)}</div>
    <div><span class="rl-dim">Decision</span> ${d.action === 'TRADE' ? `trade at ${esc(d.leverage)}×, $${esc(d.margin_usd ?? NA)} margin` : 'no trade'}</div><div><span class="rl-dim">Provenance</span> ${lbl(d.provenance)}</div>
    <div><span class="rl-dim">Regime</span> ${esc(d.regime || NA)}</div><div><span class="rl-dim">Status</span> ${lbl(x.status?.status)} <span class="rl-dim">${esc(x.status?.reason || '')}</span></div></div>
    ${sec('When each thing was known (UTC)', `<div class="rl-facts">${Object.entries(t).map(([k, v]) => `<div><span class="rl-dim">${lbl(k.replace(/_ms$/, ''))}</span> ${isNum(v) ? esc(utc(v)) : na(ABSENT.notPublished)}</div>`).join('')}</div>`, 'The evaluation only ever uses information that existed at the decision freeze time.')}
    ${(x.conditions || []).length ? sec('Why it did not trade', table({ id: 'de-cond', rows: x.conditions, cols: [{ key: 'condition', label: 'Condition', fmt: (r) => lbl(r.condition) },
    { key: 'role', label: 'Role', fmt: (r) => (r.role === 'FIRST_STOP' ? pill('First stop', 'active', 'The first condition the decision pipeline hit; later conditions were not tested by the pipeline') : lbl(r.role)) },
    { key: 'blocking', label: 'Independently blocking', fmt: (r) => (r.blocking ? 'Yes' : 'No') }] }), 'When several conditions would block independently, relaxing the first stop alone changes nothing.') : ''}
    ${ev ? sec('Evaluation', `<div class="rl-facts"><div><span class="rl-dim">What happened</span> ${tag(ev.financial_outcome, FIN_TONE)}</div><div><span class="rl-dim">Decision quality</span> ${tag(ev.quality, QUAL_TONE)}</div>
      <div><span class="rl-dim">Realised</span> ${dollars(ev.realized_net_usd)}</div><div><span class="rl-dim">Alternative (${lbl(ev.alt_name)})</span> ${dollars(ev.alt_net_usd)} ${ev.alt_evidence ? `<span class="rl-dim">${lbl(ev.alt_evidence)}</span>` : ''}</div>
      <div><span class="rl-dim">Evidence</span> ${lbl(ev.evidence_provenance)}</div><div><span class="rl-dim">Learning disposition</span> ${lbl(ev.learning_disposition)}</div></div>
      ${ev.hindsight_cell ? `<div class="rl-note">In hindsight the best settled alternative was ${esc(ev.hindsight_cell)} (${dollars(ev.hindsight_net_usd)}). That is hindsight only, not an achievable policy and not the estimate used above.</div>` : ''}
      ${(ev.root_causes || []).length ? `<div class="rl-chips">${ev.root_causes.map((c) => `${pill(humanize(String(c.cause).toLowerCase().replace(/_/g, ' ')), 'neutral', c.evidence)} <span class="rl-dim">${lbl(c.confidence)}</span>`).join(' ')}</div>` : ''}
      ${(ev.limitations || []).length ? `<ul class="rl-list">${ev.limitations.map((l) => `<li>${esc(l)}</li>`).join('')}</ul>` : ''}`, 'Root causes are associations found in the record, never proven causes; UNEXPLAINED is a valid answer.') : ''}
    ${alt.length ? sec('Alternatives used', table({ id: 'de-alts', rows: alt, cols: [{ key: 'alt_name', label: 'Alternative', fmt: (r) => lbl(r.alt_name) }, { key: 'status', label: 'Status', fmt: (r) => lbl(r.status) },
    { key: 'net_pnl_usd', label: 'Net P&L', num: true, fmt: (r) => dollars(r.net_pnl_usd), sort: (r) => r.net_pnl_usd }, { key: 'evidence_class', label: 'Evidence', fmt: (r) => lbl(r.evidence_class) },
    { key: 'opportunity_id', label: 'Leverage opportunity', fmt: (r) => (OPP_KEY.test(r.opportunity_id || '') ? `<button type="button" class="rl-linkbtn" data-rl-lvopp="${esc(r.opportunity_id)}">${esc(r.opportunity_id)}</button>` : esc(r.opportunity_id || NA)) },
    { key: 'reason', label: 'Note', fmt: (r) => esc(r.reason || '') }] }), 'Reused from the leverage engine\'s own settled simulations; nothing was re-simulated or scaled.') : ''}`);
}

export function deOverview(ctx) {
  const resp = ctx.api.deSummary;
  const g = gate(resp, 'decision evaluation overview');
  if (g) return g;
  const d = resp.data;
  const list = ctx.api.deDecisions;
  const sel = ctx.ui?.deCell || '';
  const [sf, sq] = sel ? sel.split('|') : ['', ''];
  const items = (list?.data?.items || []).filter((r) => !sel || (r.financial_outcome === sf && r.quality === sq));
  const covRows = d.coverage || [];
  return `${crumb(resp)}${banner()}
    ${info('Two independent dimensions: what happened financially, and whether the decision was supported by the evidence available at the time. A profit is not proof of a good decision and a loss is not proof of a bad one.')}
    ${tiles([
    tile('Decisions reviewed', cnt(d.total_decisions), `${fmtInt(d.accepted ?? 0)} trades · ${fmtInt(d.rejected ?? 0)} rejections`),
    tile('Profitable trades', cnt(d.profitable_trades), `${fmtInt(d.losing_trades ?? 0)} losing · ${fmtInt(d.break_even ?? 0)} break-even`),
    tile('Avoided losses', cnt(d.avoided_losses), 'Rejections whose simulated alternative lost'),
    tile('Missed profits', cnt(d.missed_profits), 'Rejections whose simulated alternative gained', d.missed_profits > d.avoided_losses ? 'warn' : 'neutral'),
    tile('Unresolved or awaiting evidence', cnt((d.unresolved || 0) + (d.awaiting_evidence || 0)), `${fmtInt(d.excluded ?? 0)} excluded with a stated reason`, (d.unresolved || 0) + (d.awaiting_evidence || 0) ? 'warn' : 'good'),
    tile('Evaluation health', pill(humanize(String(d.health || 'unknown').toLowerCase().replace(/_/g, ' ')), STATE_TONE[d.health] || 'neutral'), d.health_explanation || '')])}
    ${sec('Outcome matrix', matrix(d, sel), 'Select a cell to list those decisions. Counts are per decision; independent opportunities are counted separately wherever a conclusion is drawn.')}
    ${sec('Coverage of matured decisions', table({ id: 'de-cov', rows: covRows, emptyText: 'No decision has matured yet: nothing can be evaluated and nothing is wrong.', cols: [{ key: 'engine', label: 'Engine', fmt: (r) => lbl(r.engine) }, { key: 'portfolio', label: 'Portfolio' },
    { key: 'matured', label: 'Matured', num: true, fmt: (r) => cnt(r.matured) }, { key: 'evaluated_rate', label: 'Evaluated', num: true, fmt: (r) => pc(r.evaluated_rate), sort: (r) => r.evaluated_rate },
    { key: 'documented_rate', label: 'Evaluated or explained', num: true, fmt: (r) => pc(r.documented_rate), sort: (r) => r.documented_rate }, { key: 'backlog', label: 'Backlog', num: true, fmt: (r) => cnt(r.backlog) }] }), 'Measured against matured decisions only; nothing disappears silently.')}
    ${sec(sel ? `Decisions: ${lbl(sf)} · ${lbl(sq)}` : 'Decisions', `${sel ? `<div class="rl-chips"><button type="button" class="rl-chipbtn" data-rl-dematrix="">Clear filter</button></div>` : ''}${table({ id: 'de-list', rows: items, emptyText: list?.state === 'ok' ? 'No decision matches.' : 'The decision list is not published yet.',
    rowAttrs: (r) => `data-rl-dereview="${esc(r.review_id)}" tabindex="0"`, cols: [{ key: 'target_ms', label: 'Target open (UTC)', fmt: (r) => esc(utc(r.target_ms)), sort: (r) => r.target_ms }, { key: 'source_engine', label: 'Engine', fmt: (r) => lbl(r.source_engine) },
    { key: 'asset', label: 'Asset' }, { key: 'action', label: 'Decision', fmt: (r) => (r.action === 'TRADE' ? `${esc(r.leverage)}×` : 'No trade') }, { key: 'first_reason', label: 'First stop', fmt: (r) => (r.first_reason ? lbl(r.first_reason) : esc(NA)) },
    { key: 'financial_outcome', label: 'What happened', fmt: (r) => (r.financial_outcome ? tag(r.financial_outcome, FIN_TONE) : lbl(r.status)) }, { key: 'quality', label: 'Evidence quality', fmt: (r) => (r.quality ? tag(r.quality, QUAL_TONE) : esc(NA)) },
    { key: 'alt_net_usd', label: 'Alternative', num: true, fmt: (r) => dollars(r.alt_net_usd), sort: (r) => r.alt_net_usd }, { key: 'realized_net_usd', label: 'Realised', num: true, fmt: (r) => dollars(r.realized_net_usd), sort: (r) => r.realized_net_usd },
    { key: 'evidence_provenance', label: 'Evidence', fmt: (r) => (r.evidence_provenance === 'PROSPECTIVE_SHADOW' ? pill('Prospective', 'good') : r.evidence_provenance ? pill('Reconstructed', 'neutral', 'Reported separately and never counted as prospective') : esc(NA)) }] })}`, 'Select a row to see why it was rejected, what was compared and what the evaluation could not establish.')}
    ${detailView(ctx.api.deDetail, ctx.ui?.deReview)}`;
}

// ------------------------------------------------------------------ 2. opportunity & abstention intelligence

export function deAbstention(ctx) {
  const resp = ctx.api.deAbstentions;
  const g = gate(resp, 'abstention intelligence');
  if (g) return g;
  const d = resp.data;
  const th = ctx.api.deThresholds?.data;
  const cons = (d.conservatism || []).filter((c) => c.signal);
  const reasons = d.rejection_reasons || [];
  const top = reasons.reduce((a, r) => a + r.n, 0);
  return `${crumb(resp)}${banner()}
    ${info('Abstaining is a decision. These figures compare each rejection with the predeclared 1× original-direction alternative the leverage engine already settled. Hindsight-best figures are shown separately and are never the estimate of missed profit; JEV never forces itself to trade.')}
    ${tiles([
    tile('Abstention rate', pc(d.abstention_rate), `${fmtInt(d.abstentions ?? 0)} rejections · ${fmtInt(d.evaluated ?? 0)} with a settled alternative`),
    tile('Would have profited', pc(d.pct_would_have_profited), 'Share of evaluated rejections'),
    tile('Would have lost', pc(d.pct_would_have_lost), 'Share of evaluated rejections'),
    tile('Losses avoided', dollars(d.avoided_losses_usd), 'Capital preserved by abstaining'),
    tile('Profit forgone', dollars(d.missed_profits_usd), 'Capital idle unnecessarily'),
    tile('Net value of abstaining', dollars(d.net_value_of_abstention_usd), 'Avoided losses minus forgone profit', isNum(d.net_value_of_abstention_usd) && d.net_value_of_abstention_usd < 0 ? 'warn' : 'neutral')])}
    ${d.incomplete_evidence?.unavailable ? info(`${fmtInt(d.incomplete_evidence.unavailable)} rejections have no settled alternative yet (pending, unresolved or not registered by the leverage engine); they are not in these totals.`) : ''}
    ${cons.length ? `<div class="rl-warnbox" role="note"><strong>Possible excessive conservatism.</strong> ${cons.map((c) => `${lbl(c.engine)} rejected ${pc(c.abstention_rate)} of ${fmtInt(c.decisions)} decisions, mostly for ${lbl(c.dominant_reason)}.`).join(' ')} This is a signal to investigate, not a finding: abstaining may be correct.</div>` : ''}
    ${sec('Why decisions were rejected', table({ id: 'de-reasons', rows: reasons, emptyText: 'No rejection recorded.', cols: [{ key: 'reason', label: 'Recorded reason', fmt: (r) => lbl(r.reason) }, { key: 'n', label: 'Rejections', num: true, fmt: (r) => cnt(r.n) },
    { key: 'share', label: 'Share', num: true, fmt: (r) => pc(top ? r.n / top : null), sort: (r) => r.n }] }), 'The pipeline records only the first condition it hit.')}
    ${sec('Conditions that would independently block', `<p>${fmtInt(d.overlapping_blocking?.multiple ?? 0)} of ${fmtInt(d.overlapping_blocking?.evaluated ?? 0)} evaluated rejections had more than one independent blocking condition.</p>${table({ id: 'de-combos', rows: d.overlapping_blocking?.combinations || [], emptyText: 'No data.',
    cols: [{ key: 'conditions', label: 'Blocking conditions', fmt: (r) => esc((r.conditions || []).map((c) => humanize(String(c).toLowerCase().replace(/_/g, ' '))).join(' + ')) }, { key: 'n', label: 'Rejections', num: true, fmt: (r) => cnt(r.n) }] })}`, d.overlapping_blocking?.note || '')}
    ${sec('By asset', table({ id: 'de-asset', rows: Object.entries(d.by_asset || {}).map(([k, v]) => ({ k, ...v })), emptyText: 'No evaluated rejection yet.', cols: [{ key: 'k', label: 'Asset' }, { key: 'n', label: 'Evaluated', num: true, fmt: (r) => cnt(r.n) },
    { key: 'avoided', label: 'Avoided', num: true, fmt: (r) => cnt(r.avoided) }, { key: 'avoided_usd', label: 'Avoided $', num: true, fmt: (r) => dollars(r.avoided_usd) }, { key: 'missed', label: 'Missed', num: true, fmt: (r) => cnt(r.missed) }, { key: 'missed_usd', label: 'Forgone $', num: true, fmt: (r) => dollars(r.missed_usd) }] }))}
    ${sec('Threshold sensitivity (research only)', `${table({ id: 'de-sens', rows: d.threshold_sensitivity || [], emptyText: 'Threshold replay has not run yet.', cols: [{ key: 'candidate', label: 'Candidate', fmt: (r) => `${esc(r.candidate)}${r.research_only ? ` ${pill('Outside authorised bounds', 'neutral', 'Isolated research only: it can never be promoted')}` : ''}` },
    { key: 'participation', label: 'Trades taken', num: true, fmt: (r) => pc(r.participation), sort: (r) => r.participation }, { key: 'net_vs_incumbent_usd', label: 'Net vs current', num: true, fmt: (r) => (r.no_effect ? pill('No effect', 'neutral', 'Another condition blocks every changed decision') : dollars(r.net_vs_incumbent_usd)), sort: (r) => r.net_vs_incumbent_usd },
    { key: 'conclusion', label: 'Independent conclusion', fmt: (r) => concl(r.conclusion) }] })}${th?.note ? `<div class="rl-note">${esc(th.note)}</div>` : ''}`, 'Every candidate replays the whole eligible opportunity set, never only the trades that happened. A larger number here is a preliminary observation, not an improvement.')}
    ${d.cost_accuracy?.n ? sec('Cost estimate accuracy', `<p>Over ${fmtInt(d.cost_accuracy.n)} comparable trades, the estimated cost minus the realised cost averaged ${esc(isNum(d.cost_accuracy.mean_estimated_minus_realised_per_notional) ? `${(d.cost_accuracy.mean_estimated_minus_realised_per_notional * 100).toFixed(3)}%` : NA)} of notional.</p>`, d.cost_accuracy.note || '') : ''}
    ${sec('Hindsight only', `<p>The best settled scenario of each rejected opportunity would have made ${dollars(d.hindsight_optimal?.total_usd)} in total.</p>`, d.hindsight_optimal?.note || '')}`;
}

// ------------------------------------------------------------------ 3. autonomous learning & evolution

const STAGE_LABEL = { OBSERVATION: 'Observation', DECISION_REVIEW: 'Decision review', RECURRING_PATTERN: 'Recurring pattern', RESEARCH_QUESTION: 'Research question', IMPROVEMENT_HYPOTHESIS: 'Improvement proposal', CANDIDATE_POLICY: 'Candidate policy',
  HISTORICAL_SCREENING: 'Historical screening', WALK_FORWARD_VALIDATION: 'Walk-forward validation', PROSPECTIVE_SHADOW_TEST: 'Prospective shadow test', INDEPENDENT_REVIEW: 'Independent review', RETAIN_OR_REJECT: 'Retain or reject' };

const STANDING_TONE = { PROPOSAL_ONLY: 'neutral', UNDER_EXPERIMENT: 'active', SHADOW_TESTING: 'active', INDEPENDENTLY_VALIDATED_NOT_PROMOTED: 'good', PROMOTED_ISOLATED: 'good', ROLLED_BACK: 'bad', CLOSED_WITHOUT_IMPROVEMENT: 'neutral' };
const BASIS_TONE = { EXPLICIT: 'good', INFERRED_ASSOCIATION: 'warn' };


// A published lineage is untrusted input: repeated proposal identifiers keep their first record, and a parent chain that loops is flagged instead of followed.
export function cleanLineage(raw) {
  const seen = new Set();
  const items = [];
  let duplicates = 0;
  for (const it of Array.isArray(raw) ? raw : []) {
    if (!it || typeof it.proposal_id !== 'string' || !it.proposal_id) continue;
    if (seen.has(it.proposal_id)) { duplicates += 1; continue; }
    seen.add(it.proposal_id);
    items.push(it);
  }
  const parent = new Map(items.map((i) => [i.proposal_id, i.parent_proposal_id || null]));
  const cyclic = new Set();
  for (const i of items) {
    const path = [];
    let cur = i.proposal_id;
    while (cur && parent.has(cur) && !path.includes(cur)) { path.push(cur); cur = parent.get(cur); }
    if (cur && path.includes(cur)) path.slice(path.indexOf(cur)).forEach((x) => cyclic.add(x)); // only the members of the loop, not what merely hangs off it
  }
  return { items, duplicates, cyclic };
}

const CHAIN_LABEL = { OPPORTUNITY: 'Original opportunity', DECISION: 'Decision', FINANCIAL_OUTCOME: 'Financial outcome', DECISION_QUALITY: 'Decision-quality assessment', MISTAKE: 'Mistake identified', ROOT_CAUSE: 'Root-cause analysis',
  CORRECTION_PROPOSAL: 'Correction proposal', CHALLENGER_EXPERIMENT: 'Challenger experiment', HISTORICAL_TESTING: 'Historical testing', WALK_FORWARD: 'Walk-forward evaluation', PROSPECTIVE_SHADOW: 'Prospective shadow testing',
  INDEPENDENT_VALIDATION: 'Independent validation', PROMOTION_OR_REJECTION: 'Promotion or rejection', POST_PROMOTION: 'Post-promotion evaluation', ROLLBACK_OR_CORRECTION: 'Rollback or subsequent correction' };
const evid = (e) => esc(Object.entries(e || {}).filter(([, v]) => v !== null && v !== undefined && v !== '').slice(0, 5).map(([k, v]) => `${k.replace(/_/g, ' ')} ${typeof v === 'number' && /_ms$/.test(k) ? utc(v) : v}`).join(' · '));

function chainView(ch, flags) {
  if (!ch || !Array.isArray(ch.stages)) return empty('No chain published for this proposal', 'The publication carries the proposal but not its stage chain.');
  const rows = ch.stages.filter((s) => s && s.stage);
  return `${flags}<div class="rl-chain" role="list">${rows.map((s) => `<div class="rl-chain-step ${s.status === 'RECORDED' ? 'rl-chain-on' : 'rl-chain-off'}" role="listitem"><strong>${esc(CHAIN_LABEL[s.stage] || humanize(String(s.stage).toLowerCase().replace(/_/g, ' ')))}</strong>
    ${s.status === 'RECORDED' ? `${pill('Recorded', 'good')}<div class="rl-dim">${(s.evidence || []).slice(0, 3).map(evid).join('<br>')}${(s.evidence || []).length > 3 ? `<br>+${esc(fmtInt(s.evidence.length - 3))} more` : ''}</div>` : `${pill('Not recorded', 'neutral')}<div class="rl-dim">${esc(s.missing || 'no supporting record')}</div>`}</div>`).join('')}</div>
    <div class="rl-note">${esc(ch.basis || '')} ${ch.last_successful_transition ? `Last transition: ${lbl(ch.last_successful_transition.state)} at ${esc(utc(ch.last_successful_transition.at_ms))}.` : ''} ${ch.rejection_reason ? `Rejection reason: ${esc(ch.rejection_reason)}.` : ''} Retries: ${isNum(ch.retry_count) ? esc(fmtInt(ch.retry_count)) : esc(NA)}. ${esc(ch.parent_note || '')}</div>`;
}

// How far each proposal has travelled, who said so, and which links are recorded identifiers rather than guesses.
function correctionLoop(ctx) {
  const resp = ctx.api.deLineage;
  if (!resp || resp.state === 'unavailable' || !resp.data || !Array.isArray(resp.data.items)) {
    const bad = resp && ['invalid', 'degraded'].includes(resp.state);
    return sec('Correction lifecycle', empty(bad ? 'The lineage publication could not be read' : 'Lineage publication not available yet',
      bad ? `${esc(resp.message || '')} Nothing is shown rather than a lineage that cannot be trusted. The rest of Decision Evaluation is unaffected.`
        : 'Compatible publisher upgrade pending: the deployed Decision Evaluation release does not yet publish correction lineage. Evaluation, patterns, questions and the other pages on this engine are unaffected, and nothing is substituted for the missing lineage (the promotion controller\'s own lineage is a different record).'));
  }
  const lin = resp.data;
  const { items, duplicates, cyclic } = cleanLineage(lin.items);
  const sel = items.find((x) => x.proposal_id === ctx.ui?.deProposal);
  const flags = `${duplicates ? warn(`${fmtInt(duplicates)} repeated proposal identifier(s) in the publication were ignored; the first record of each is shown.`) : ''}${cyclic.size ? warn(`${fmtInt(cyclic.size)} proposal(s) have a circular parent relationship; it was not followed.`) : ''}`;
  const counts = Object.entries(lin.standing_counts || {});
  return `${sec('Correction lifecycle', `${counts.length ? `<div class="rl-chips">${counts.map(([k, n]) => `${tag(k, STANDING_TONE)} <span class="rl-dim">× ${esc(fmtInt(n))}</span>`).join(' ')}</div>` : ''}
    ${table({ id: 'de-lineage', rows: items, emptyText: 'No correction proposal has been published yet.', rowAttrs: (r) => `data-rl-deproposal="${esc(r.proposal_id)}" tabindex="0"`, cols: [
    { key: 'proposal_id', label: 'Proposal', fmt: (r) => esc(r.proposal_id) }, { key: 'target', label: 'Target', fmt: (r) => lbl(r.target_engine) },
    { key: 'changes', label: 'Bounded change', fmt: (r) => esc(Object.entries(r.changes || {}).map(([k, v]) => `${k} ${v[0]} → ${v[1]}`).join('; ') || NA) },
    { key: 'state', label: 'State', fmt: (r) => lbl(r.state) }, { key: 'standing', label: 'Standing', fmt: (r) => tag(r.standing, STANDING_TONE) },
    { key: 'explicit_links', label: 'Recorded links', num: true, fmt: (r) => cnt(r.explicit_links) }, { key: 'inferred_links', label: 'Inferred only', num: true, fmt: (r) => cnt(r.inferred_links) }] })}`,
  `${lin.note || ''} A proposal that no engine has recorded yet is shown as proposal only: nothing is assumed to be accepted, tested or promoted. ${(lin.verified_autonomous_corrections || []).length} correction(s) have reached independent validation through recorded identifiers.`)}
    ${sel ? sec(`Chain for ${esc(sel.proposal_id)}: opportunity to outcome`, chainView(sel.chain, flags), 'Only stages supported by a record that carries the identifiers of both neighbours are shown as recorded. A stage that has not happened, or that no engine has recorded, says what is missing.') : flags}
    ${sel ? sec(`Ledger for ${esc(sel.proposal_id)}`, `${table({ id: 'de-ledger-states', rows: sel.states || [], emptyText: 'No state recorded.', cols: [{ key: 'at_ms', label: 'When (UTC)', fmt: (r) => esc(utc(r.at_ms)), sort: (r) => r.at_ms },
      { key: 'state', label: 'State', fmt: (r) => lbl(r.state) }, { key: 'reason', label: 'Reason given by the engine that decided', fmt: (r) => esc(r.reason || '') }, { key: 'source_ref', label: 'Source', fmt: (r) => esc(r.source_ref) }] })}
      ${table({ id: 'de-ledger-links', rows: sel.links || [], emptyText: 'No link recorded.', cols: [{ key: 'stage', label: 'Stage', fmt: (r) => lbl(r.stage) }, { key: 'ref', label: 'Record', fmt: (r) => esc(`${r.ref_kind} ${r.ref_id}`) },
      { key: 'basis', label: 'Basis', fmt: (r) => tag(r.basis, BASIS_TONE) }, { key: 'source_ref', label: 'Source', fmt: (r) => esc(r.source_ref) }] })}`,
    'EXPLICIT means both engines store the same identifier. An inferred association only shares a parameter and a direction and is never counted as a verified correction.') : ''}
    ${sec('Why did the weakness occur — competing explanations', (lin.root_causes || []).length ? (lin.root_causes || []).slice(0, 6).map((rc) => `<div class="rl-subsec"><strong>${esc(rc.question_id)}</strong> ${tag(rc.analysis?.leading_explanation || 'UNRESOLVED', { UNRESOLVED: 'neutral' })}
      <span class="rl-dim">${esc(fmtInt(rc.analysis?.reviews ?? 0))} reviews, ${esc(fmtInt(rc.analysis?.settled_alternatives ?? 0))} with a settled alternative</span>
      ${table({ id: `de-rc-${rc.question_id}`, rows: rc.analysis?.explanations || [], emptyText: '', cols: [{ key: 'id', label: 'Explanation', fmt: (r) => lbl(r.id) }, { key: 'statement', label: 'Statement', fmt: (r) => esc(r.statement) },
      { key: 'status', label: 'Testable now', fmt: (r) => esc(r.status === 'NOT_TESTABLE_WITH_STORED_EVIDENCE' ? 'No: evidence not stored' : 'Yes') }, { key: 'test', label: 'What would separate it', fmt: (r) => esc(r.test) }] })}</div>`).join('')
      : empty('No analysis yet', 'A root-cause analysis needs enough reviewed decisions behind a recurring abstention or weakness question.'), 'A leading explanation is a working hypothesis for the next experiment, never a finding.')}`;
}

export function deLearning(ctx) {
  const resp = ctx.api.dePatterns;
  const g = gate(resp, 'autonomous learning');
  if (g) return g;
  const p = resp.data;
  const q = ctx.api.deQuestions?.data;
  const ev = ctx.api.deEvolution?.data;
  const stages = ev?.stages || [];
  const items = p.items || [];
  const sel = ctx.ui?.dePattern;
  const pat = items.find((x) => x.pattern_id === sel);
  return `${crumb(resp)}${banner()}
    ${info('A pattern needs several independent opportunities before it is more than an observation. Generating experiments or recording mistakes is not self-improvement; this page shows how far each finding has actually travelled through validation.')}
    ${sec('Learning pipeline', stages.length ? `<div class="rl-stages" role="list">${stages.map((s) => `<div class="rl-stage" role="listitem"><div class="rl-stage-n">${isNum(s.count) ? esc(fmtInt(s.count)) : na(ABSENT.notPublished, 'Counted by the engine that owns this stage')}</div><div class="rl-dim">${esc(STAGE_LABEL[s.stage] || humanize(String(s.stage).toLowerCase()))}</div></div>`).join('')}</div>` : empty('Not published yet.'),
    ev?.note || '')}
    ${sec('Patterns', table({ id: 'de-patterns', rows: items, emptyText: 'No pattern has recurred often enough to be recorded yet. A single observation stays in its decision review.',
    rowAttrs: (r) => `data-rl-depattern="${esc(r.pattern_id)}" tabindex="0"`, cols: [{ key: 'kind', label: 'Kind', fmt: (r) => lbl(r.kind) }, { key: 'key', label: 'Pattern', fmt: (r) => esc(String(r.key).split('|').map((x) => humanize(x.toLowerCase().replace(/_/g, ' '))).join(' · ')) },
    { key: 'state', label: 'State', fmt: (r) => pill(humanize(String(r.state).toLowerCase().replace(/_/g, ' ')), r.state === 'VALIDATED' || r.state === 'RETAINED' ? 'good' : r.state === 'RETIRED' ? 'neutral' : 'active') },
    { key: 'independent_count', label: 'Independent', num: true, fmt: (r) => cnt(r.independent_count) }, { key: 'impact_usd', label: 'Impact', num: true, fmt: (r) => dollars(r.impact_usd), sort: (r) => r.impact_usd },
    { key: 'conclusion', label: 'Independent conclusion', fmt: (r) => concl(r.conclusion) }, { key: 'last_ms', label: 'Last seen (UTC)', fmt: (r) => esc(utc(r.last_ms)), sort: (r) => r.last_ms }] }), p.note || 'Select a row to see how it was assessed.')}
    ${pat ? sec(`Pattern ${esc(pat.key)}`, `<div class="rl-facts"><div><span class="rl-dim">Evidence</span> ${lbl(pat.evidence_class)}</div><div><span class="rl-dim">Mean per opportunity</span> ${dollars(pat.body?.assessment?.mean)}</div>
      <div><span class="rl-dim">Interval</span> ${pat.body?.assessment?.ci ? esc(pat.body.assessment.ci.map(money).join(' to ')) : esc(NA)}</div><div><span class="rl-dim">Reading</span> ${esc(pat.body?.interpretation || NA)}</div></div>
      <div class="rl-note">${esc(pat.body?.assessment?.reason || '')}</div>
      ${table({ id: 'de-pat-events', rows: pat.events || [], emptyText: 'No history.', cols: [{ key: 'at_ms', label: 'When (UTC)', fmt: (r) => esc(utc(r.at_ms)), sort: (r) => r.at_ms }, { key: 'state', label: 'State', fmt: (r) => lbl(r.state) }, { key: 'independent_count', label: 'Independent', num: true, fmt: (r) => cnt(r.independent_count) }, { key: 'note', label: 'Note', fmt: (r) => esc(r.note || '') }] })}`) : ''}
    ${correctionLoop(ctx)}
    ${sec('Research questions', table({ id: 'de-questions', rows: q?.items || [], emptyText: 'No research question has been raised yet.', cols: [{ key: 'created_ms', label: 'Raised (UTC)', fmt: (r) => esc(utc(r.created_ms)), sort: (r) => r.created_ms },
    { key: 'kind', label: 'Question', fmt: (r) => lbl(r.body?.kind) }, { key: 'observation', label: 'Observation', fmt: (r) => esc(r.body?.observation || '') }, { key: 'proposed', label: 'Candidate correction', fmt: (r) => esc((r.body?.candidate_correction || []).map((c) => `${c.parameter} ${c.from_value} → ${c.to_value}${c.within_bounds ? '' : ' (outside bounds: research only)'}`).join('; ') || NA) },
    { key: 'status', label: 'Status', fmt: (r) => lbl(r.status) }] }), 'Generated from fixed templates; nothing is submitted to another engine. A proposal waits for that engine\'s own authorised validation lifecycle.')}`;
}

// ------------------------------------------------------------------ 4. independent improvement verification

export function deVerify(ctx) {
  const resp = ctx.api.deVerification;
  const g = gate(resp, 'independent improvement verification');
  if (g) return g;
  const v = resp.data;
  const a = v.answer || {};
  const h = ctx.api.deHealth?.data;
  const hs = h?.health;
  const chains = v.improvement_chains || [];
  return `${crumb(resp)}${banner()}
    <div class="rl-warnbox rl-sealed" role="note"><strong>Is JEV improving itself?</strong> ${concl(a.conclusion)} ${esc(a.reason || '')}</div>
    ${a.required_for_validation ? info(`Required before a correction counts as validated: ${a.required_for_validation}.`) : ''}
    ${tiles([
    tile('Autonomous corrections promoted', cnt(chains.filter((c) => String(c.chain?.verdict || '').toUpperCase() === 'PROMOTED').length), `${fmtInt(chains.length)} chains recorded`),
    tile('Proposals waiting', cnt((v.proposals?.PROPOSED || 0) + (v.proposals?.RESEARCH_ONLY || 0)), 'Awaiting the owning engine\'s validation'),
    tile('Recurring weaknesses open', cnt(v.open_recurring_weaknesses), 'Repeated process or evidence problems'),
    tile('Evaluation health', hs ? pill(humanize(String(hs.state).toLowerCase().replace(/_/g, ' ')), STATE_TONE[hs.state] || 'neutral') : esc(NA), hs?.explanation || '')])}
    ${sec('Value of the primary portfolio\'s decisions', v.primary_portfolio_value ? `<div class="rl-facts"><div><span class="rl-dim">Independent opportunities</span> ${cnt(v.primary_portfolio_value.n)} <span class="rl-dim">(${fmtInt(v.primary_portfolio_value.n_prospective ?? 0)} prospective)</span></div><div><span class="rl-dim">Mean per opportunity</span> ${dollars(v.primary_portfolio_value.mean)}</div>
      <div><span class="rl-dim">Interval</span> ${v.primary_portfolio_value.ci ? esc(v.primary_portfolio_value.ci.map(money).join(' to ')) : esc(NA)}</div><div><span class="rl-dim">Conclusion</span> ${concl(v.primary_portfolio_value.conclusion)}</div></div><div class="rl-note">${esc(v.primary_portfolio_value.reason || '')}</div>` : empty('Not enough evidence yet.'),
    'Selected trades compared with taking every eligible opportunity at the same size, per independent opportunity, net of costs.')}
    ${sec('Skill or luck', v.selection_vs_random?.n_taken ? `<p>The ${fmtInt(v.selection_vs_random.n_taken)} opportunities actually taken earned ${dollars(v.selection_vs_random.observed)} against an average of ${dollars(v.selection_vs_random.null_mean)} for matched random selections (p = ${esc(isNum(v.selection_vs_random.p) ? v.selection_vs_random.p.toFixed(3) : NA)}). A small sample cannot separate skill from luck.</p>` : empty('No trades to compare yet.'), v.selection_vs_random?.note || '')}
    ${sec('Decision quality so far', `<div class="rl-chips">${Object.entries(v.decision_quality || {}).map(([k, n]) => `${tag(k, QUAL_TONE)} <span class="rl-dim">× ${n}</span>`).join(' ') || esc(NA)}</div>`)}
    ${sec('Who made each change', table({ id: 'de-prov', rows: Object.entries(v.provenance_counts || {}).map(([k, n]) => ({ k, n })), emptyText: 'No change to any decision engine has been recorded yet.', cols: [{ key: 'k', label: 'Source of the change', fmt: (r) => lbl(r.k) }, { key: 'n', label: 'Events', num: true, fmt: (r) => cnt(r.n) }] }),
    'A change made by a person, a software deployment, an infrastructure fix, a data-source change or a new algorithm version is listed under its own provenance and is never claimed as autonomous learning.')}
    ${sec('Improvement chains', table({ id: 'de-chains', rows: chains, emptyText: 'No autonomous correction has completed a verifiable chain yet.', cols: [{ key: 'candidate_id', label: 'Correction', fmt: (r) => esc(r.candidate_id) },
    { key: 'engine', label: 'Engine', fmt: (r) => lbl(r.engine) }, { key: 'hypothesis', label: 'Hypothesis', fmt: (r) => esc(r.chain?.hypothesis || NA) },
    { key: 'validation', label: 'Validation so far', fmt: (r) => esc((r.chain?.validation || []).map((x) => `${humanize(String(x.stage).toLowerCase().replace(/_/g, ' '))}: ${humanize(String(x.verdict).toLowerCase().replace(/_/g, ' '))}`).join(' → ') || 'not started') },
    { key: 'verdict', label: 'Verdict', fmt: (r) => lbl(r.chain?.verdict) }, { key: 'provenance', label: 'Provenance', fmt: (r) => lbl(r.chain?.provenance) },
    { key: 'after', label: 'Result after change', fmt: (r) => (r.chain?.subsequent_performance ? esc(JSON.stringify(r.chain.subsequent_performance).slice(0, 80)) : na(ABSENT.awaiting)) }] }), 'Weakness → proposal → test → retained or rejected → measured result. The result after a change is shown only once a promotion has happened.')}
    ${sec('Fusion against Central', table({ id: 'de-fvc', rows: v.fusion_vs_central || [], emptyText: 'No independent comparison has been published yet.', cols: [{ key: 'subject', label: 'Subject', fmt: (r) => esc(r.subject || NA) }, { key: 'versus', label: 'Versus', fmt: (r) => esc(r.versus || NA) },
    { key: 'conclusion', label: 'Conclusion', fmt: (r) => concl(r.conclusion) }] }), 'Taken from the existing evaluators; this engine does not re-decide their verdicts.')}
    ${sec('Limits of this verification', `<ul class="rl-list">${(v.limits || []).map((l) => `<li>${esc(l)}</li>`).join('')}</ul>`)}
    ${hs ? sec('Evaluation pipeline health', `${hs.findings?.length ? `<ul class="rl-list">${hs.findings.map((f) => `<li>${pill(humanize(String(f.severity).toLowerCase()), f.severity === 'WATCH' ? 'warn' : 'bad')} ${esc(f.detail)}${(f.diagnosis || []).length ? ` <span class="rl-dim">— ${esc(f.diagnosis.map((x) => x.detail).join('; '))}</span>` : ''}</li>`).join('')}</ul>` : '<p>No condition to report.</p>'}`, hs.explanation || '') : ''}`;
}
