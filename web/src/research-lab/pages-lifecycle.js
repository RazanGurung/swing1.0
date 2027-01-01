// Research / knowledge lifecycle, correction pipeline and per-decision lineage. Read-only.
// A transition is classified from records, never from the existence of code:
//   CONFIRMED_BY_RECORDS       a publication holds records for it (count > 0)
//   WAITING_FOR_EVIDENCE       the publication reports zero: the step exists and has produced nothing yet
//   CONFIGURED_UNCONFIRMED     the source has the step but its publication does not report it (count not published)
//   DISABLED                   the publication says it is switched off
//   MISSING                    the source audit found no such step
//   UNSUPPORTED_BY_PUBLICATIONS no publication can say either way
// Zero and "not published" are different: a null count is never shown as 0.
import { esc, note, warn, sec, table, pill, na, ABSENT } from './ui-kit.js';
import { fmtInt, humanize, isNum } from './format.js';

const U = (r) => (r && r.state === 'ok' && !r.__error && r.data && typeof r.data === 'object' ? r.data : null);
const arr = (v) => (Array.isArray(v) ? v : []);
const go = (page, label) => `<a href="#" data-rl-go="${esc(page)}">${esc(label)}</a>`;
export const CLASS_TONE = { CONFIRMED_BY_RECORDS: 'good', WAITING_FOR_EVIDENCE: 'warn', CONFIGURED_UNCONFIRMED: 'warn', DISABLED: 'neutral', MISSING: 'bad', UNSUPPORTED_BY_PUBLICATIONS: 'neutral' };
const cls = (c) => pill(humanize(c.toLowerCase().replace(/_/g, ' ')), CLASS_TONE[c] || 'neutral');

/** Classify one transition. `count` null/undefined means the publication does not report it. */
export function classify({ count, disabled = false, inSource = true, published = true }) {
  if (!inSource) return 'MISSING';
  if (disabled && !(count > 0)) return 'DISABLED'; // records that exist are still records; only an empty step is labelled disabled
  if (!published || count === null || count === undefined) return inSource === 'unknown' ? 'UNSUPPORTED_BY_PUBLICATIONS' : 'CONFIGURED_UNCONFIRMED';
  return count > 0 ? 'CONFIRMED_BY_RECORDS' : 'WAITING_FOR_EVIDENCE';
}

const stageCount = (ev, name) => { const s = arr(ev?.stages).find((x) => x.stage === name); return s ? (s.count ?? null) : undefined; };
const linkedItems = (lin) => arr(lin?.items);
const lastState = (it) => it.state || arr(it.states).slice(-1)[0]?.state || null;

/** The explicit chain for one Decision Evaluation review: review -> question(s) -> correction proposal(s) -> their recorded state. Identity only; never time proximity. */
export function decisionLineage(api, review) {
  if (!review?.review_id) return { questions: [], proposals: [], missing: ['No Decision Evaluation review is linked to this decision, so nothing downstream can be attached to it.'] };
  const qs = arr(U(api.deQuestions)?.items).filter((q) => arr(q.body?.decision_references).includes(review.review_id));
  const lin = linkedItems(U(api.deLineage));
  const qids = new Set(qs.map((q) => q.question_id));
  const proposals = lin.filter((p) => qids.has(p.question_id) || arr(p.links).some((l) => l.ref_kind === 'research_question' && qids.has(l.ref_id) && l.basis === 'EXPLICIT'));
  const missing = [];
  if (!U(api.deQuestions)) missing.push('Research questions are not published.');
  else if (!qs.length) missing.push('No research question cites this review as evidence.');
  if (qs.length && !U(api.deLineage)) missing.push('Correction lineage is not published.');
  else if (qs.length && !proposals.length) missing.push('No correction proposal is linked to the question(s) that cite this review.');
  return { questions: qs, proposals, missing };
}

export const lineageStage8 = (api, review) => {
  const L = decisionLineage(api, review);
  if (!L.proposals.length) return { text: L.questions.length ? `Question ${L.questions.map((q) => esc(q.question_id)).join(', ')} (${L.questions.map((q) => esc(humanize(String(q.status).toLowerCase()))).join(', ')}) cites this review in its pattern evidence. That is an association, not causation.` : '', missing: L.missing };
  const received = new Set(arr(U(api.fuCorrections)?.proposals).map((x) => x.proposal_id || x.id));
  const rec = (p) => (U(api.fuCorrections) ? (received.has(p.proposal_id) ? ' Received by Fusion\u2019s inbox.' : ' Not listed in Fusion\u2019s corrections publication.') : ' Fusion receipt is not published.');
  return { text: `<span class="rl-dim">Association through pattern evidence: the question cites this decision review. It does not show this decision caused the proposal.</span><br>` + L.proposals.map((p) => `Proposal ${esc(p.proposal_id)} (${esc(p.family ? humanize(String(p.family).toLowerCase().replace(/_/g, ' ')) : 'family unpublished')}) is ${esc(humanize(String(lastState(p) || 'unknown').toLowerCase().replace(/_/g, ' ')))}, standing ${esc(humanize(String(p.standing || 'unknown').toLowerCase().replace(/_/g, ' ')))}; via question ${esc(p.question_id)}.${rec(p)}`).join('<br>'), missing: [] };
};
export const lineageStage9 = (api, review) => {
  const L = decisionLineage(api, review);
  const promoted = L.proposals.filter((p) => ['PROMOTED', 'POST_PROMOTION'].includes(lastState(p)));
  if (promoted.length) return { text: promoted.map((p) => `Proposal ${esc(p.proposal_id)} reached ${esc(lastState(p))}. Whether knowledge derived from it is applied is not recorded per decision.`).join('<br>'), missing: [] };
  const why = [];
  if (!L.proposals.length) why.push('There is no correction proposal to promote.');
  else why.push(`The linked proposal(s) stand at ${[...new Set(L.proposals.map((p) => String(lastState(p) || 'unknown')))].map((x) => `${esc(humanize(x.toLowerCase().replace(/_/g, ' ')))} \u00d7${L.proposals.filter((p) => String(lastState(p) || 'unknown') === x).length}`).join(', ')}; none has been promoted or retained as knowledge.`);
  why.push('No publication records knowledge application per decision.');
  return { text: '', missing: why };
};

function transitions(api) {
  const ev = U(api.deEvolution); const lin = U(api.deLineage); const qs = arr(U(api.deQuestions)?.items);
  const items = linkedItems(lin);
  const st = (n) => items.filter((i) => n.includes(lastState(i))).length;
  const refQ = qs.filter((q) => arr(q.body?.decision_references).length).length;
  const promoOff = U(api.fuCorrections)?.promotion_authorised === false || /OBSERVE|DISABLED|OFF/.test(String(U(api.pmSummary)?.mode || ''));
  const T = [
    { from: 'Decision Evaluation', to: 'Research questions', count: U(api.deQuestions) ? refQ : null, detail: U(api.deQuestions) ? `${fmtInt(refQ)} of ${fmtInt(qs.length)} question(s) cite specific decision reviews as evidence.` : 'Research questions are not published.', where: 'de_learning' },
    { from: 'Research questions', to: 'Correction proposals', count: lin ? items.filter((i) => arr(i.links).some((l) => l.ref_kind === 'research_question' && l.basis === 'EXPLICIT')).length : null, detail: lin ? `${fmtInt(items.length)} proposal(s), each with explicit question links.` : 'Correction lineage is not published.', where: 'pm_lineage' },
    { from: 'Correction proposals', to: 'Failure investigations', count: null, detail: 'No publication records an investigation of a failed or rejected proposal.', where: 'pm_lineage', inSource: 'unknown' },
    { from: 'Failure investigations', to: 'Alternative corrections', count: null, detail: 'No publication records an alternative correction generated after a failure.', where: 'pm_lineage', inSource: 'unknown' },
    { from: 'Alternative corrections', to: 'Historical replay', count: stageCount(ev, 'HISTORICAL_SCREENING'), detail: `Decision Evaluation stage HISTORICAL_SCREENING: ${stageCount(ev, 'HISTORICAL_SCREENING') === null ? 'count not published' : stageCount(ev, 'HISTORICAL_SCREENING') === undefined ? 'stage absent' : fmtInt(stageCount(ev, 'HISTORICAL_SCREENING'))}.`, where: 'rp_overview' },
    { from: 'Historical replay', to: 'Shadow testing', count: stageCount(ev, 'PROSPECTIVE_SHADOW_TEST'), detail: `Stage PROSPECTIVE_SHADOW_TEST: ${stageCount(ev, 'PROSPECTIVE_SHADOW_TEST') === null ? 'count not published' : stageCount(ev, 'PROSPECTIVE_SHADOW_TEST') === undefined ? 'stage absent' : fmtInt(stageCount(ev, 'PROSPECTIVE_SHADOW_TEST'))}.`, where: 'pt_overview' },
    { from: 'Shadow testing', to: 'Independent validation', count: stageCount(ev, 'INDEPENDENT_REVIEW'), detail: `Stage INDEPENDENT_REVIEW: ${stageCount(ev, 'INDEPENDENT_REVIEW') === null ? 'count not published' : stageCount(ev, 'INDEPENDENT_REVIEW') === undefined ? 'stage absent' : fmtInt(stageCount(ev, 'INDEPENDENT_REVIEW'))}.`, where: 'fu_verify' },
    { from: 'Independent validation', to: 'Promotion or rejection', count: lin ? items.filter((i) => /REJECT|PROMOT|ROLLED/.test(String(lastState(i)))).length : null, disabled: promoOff,
      detail: lin ? `${fmtInt(st(['REJECTED', 'REJECTED_WITH_REASON']))} rejected, ${fmtInt(st(['PROMOTED']))} promoted, of ${fmtInt(items.length)} proposal(s).${promoOff ? ' Automatic promotion is reported as not authorised.' : ''}` : 'Correction lineage is not published.', where: 'pm_overview' },
  ];
  return T.map((t) => ({ ...t, klass: classify({ count: t.count, disabled: t.disabled, inSource: t.inSource ?? true, published: t.count !== null && t.count !== undefined }) }));
}

/** How many recorded decisions are associated with research questions through pattern evidence, and whether the two publications agree on proposal identities. */
export function associationStats(api) {
  const dec = arr(U(api.fuDecisions)?.items).filter((d) => d.role === 'PRIMARY');
  const reviews = arr(U(api.deDecisions)?.items).filter((r) => r.source_engine === 'FUSION');
  const qs = arr(U(api.deQuestions)?.items);
  const cited = new Set(qs.flatMap((q) => arr(q.body?.decision_references)));
  const matched = dec.map((d) => reviews.find((r) => r.portfolio_id === d.portfolio && r.asset === d.asset && r.slot === d.slot)).filter(Boolean);
  const assoc = matched.filter((r) => cited.has(r.review_id));
  const qIds = new Set(qs.filter((q) => arr(q.body?.decision_references).some((id) => assoc.some((r) => r.review_id === id))).map((q) => q.question_id));
  const lin = arr(U(api.deLineage)?.items);
  const props = lin.filter((p) => qIds.has(p.question_id));
  const fu = new Set(arr(U(api.fuCorrections)?.proposals).map((x) => x.proposal_id || x.id));
  const both = lin.filter((p) => fu.has(p.proposal_id)).length;
  return { decisions: dec.length, matched: matched.length, associated: assoc.length, questions: qIds.size, proposals: props.length, totalQuestions: qs.length, totalProposals: lin.length,
    proposalQuestions: new Set(lin.map((p) => p.question_id).filter(Boolean)).size, idMatch: U(api.fuCorrections) && U(api.deLineage) ? both : null };
}

/** Evidence integrity. Settled scenarios are simulations, not independent opportunities; empty examples are not usable evidence. Read only if a publication carries it. */
export function integrityOf(api) {
  const d = U(api.fuCorrections)?.integrity || U(api.deEvolution)?.integrity || U(api.lvCoverage)?.integrity || null;
  return d && typeof d === 'object' ? d : null;
}

/** The closed-loop return path, read only from publications that the new wiring adds. A missing publication is "not published", never zero. */
export function returnPath(api) {
  const fb = U(api.rehabLearning)?.specialist_feedback;
  const rc = U(api.pmKnowledge)?.receipts;
  const cands = arr(U(api.pmCandidates)?.candidates);
  const hand = {}; cands.forEach((c) => { const st = c.handoff?.state; if (st) hand[st] = (hand[st] || 0) + 1; });
  const sum = (o) => Object.values(o || {}).reduce((a, b) => a + (isNum(b) ? b : 0), 0);
  const fbOk = fb && fb.status === 'AVAILABLE';
  const tr = U(api.pmKnowledge)?.transfer; const fl = U(api.pmKnowledge)?.flags; const cm = U(api.pmCandidates)?.capability_matrix;
  const num = (ok, n) => (ok ? esc(fmtInt(n)) : na(ABSENT.notPublished));
  const rows = [
    ['Specialist feedback received by rehabilitation', num(fbOk, sum(fb?.intake)), 'pieces of feedback given a recorded disposition (routed, excluded or expired)'],
    ['Feedback that corroborated a model\u2019s own diagnosis', num(fbOk, fb?.consumption?.CORROBORATED || 0), 'it only reorders a model\u2019s own diagnoses; it never opens a cycle'],
    ['Corroborated feedback that led to a proposed candidate', num(fbOk, fb?.events?.CANDIDATE_PROPOSED || 0), 'the model\u2019s own plan contained the corroborated diagnosis'],
    ['Corroborated feedback that did not', num(fbOk, fb?.events?.NOT_PROPOSED || 0), 'a reason is recorded for each'],
    ['Feedback by lifecycle state', fbOk ? esc(Object.entries(fb.lifecycle || {}).map(([k, n]) => `${humanize(String(k).toLowerCase().replace(/_/g, ' '))} ${n}`).join(', ') || 'none') : na(ABSENT.notPublished), 'folded from the recorded rows; a state is reached only from a record'],
    ['Paired Central-versus-Fusion diagnostics', tr && tr.paired ? esc(Object.entries(tr.paired).map(([k, n]) => `${humanize(k.toLowerCase())} ${n}`).join(', ') || 'none recorded') : na(ABSENT.notPublished), 'recorded-decision replay only; never prospective evidence, never a promotion input'],
    ['Retained corrections written to the Fusion inbox', tr && isNum(tr.shadow_requests) ? esc(fmtInt(tr.shadow_requests)) : na(ABSENT.notPublished), 'a proposal for Fusion\u2019s own receiver; historical replay confers no prospective credit'],
    ['Activation stage', fl && isNum(fl.stage) ? esc(`${fl.stage} of 6 switches in sequence${fl.switches.some((x) => x.out_of_sequence) ? '; a switch is on without its prerequisite' : ''}; mode ${fl.mode}`) : na(ABSENT.notPublished), 'each switch is an operator action; everything is off unless it exists'],
    ['Promotion types with a receiver', cm ? esc(`${cm.rows.filter((x) => x.receiver).length} of ${cm.rows.length}`) : na(ABSENT.notPublished), 'a type with no receiver is an explicit blocker, never converted into another change'],
    ['Candidates by replay-to-shadow state', cands.length ? esc(Object.entries(hand).map(([k, n]) => `${humanize(k.toLowerCase().replace(/_/g, ' '))} ${n}`).join(', ') || 'none') : na(ABSENT.notPublished), 'derived from the lifecycle history; a prospective observation count is not part of the publication'],
    ['Findings with a consumer receipt', rc && rc.by_stage ? esc(Object.entries(rc.by_stage).map(([k, n]) => `${humanize(k.toLowerCase().replace(/_/g, ' '))} ${n}`).join(', ') || 'none') : na(ABSENT.notPublished), rc ? (rc.enabled ? 'receipt collection is on' : 'receipt collection is switched off') : ''],
  ];
  return sec('Closed-loop return path', table({ id: 'cf-return', rows, cols: [{ key: '0', label: 'Step', fmt: (r) => esc(r[0]) }, { key: '1', label: 'Recorded', fmt: (r) => r[1] }, { key: '2', label: 'Meaning', fmt: (r) => esc(r[2]) }] }),
    'Read from the rehabilitation learning, promotion knowledge and promotion candidate publications. These exist only where the integration is deployed and switched on; absence is not zero.');
}

export function uxCorrectionFlow(ctx) {
  const T = transitions(ctx.api);
  const tally = {}; T.forEach((t) => { tally[t.klass] = (tally[t.klass] || 0) + 1; });
  const ev = U(ctx.api.deEvolution);
  return `${warn('Proposed is not tested. Tested is not validated. Validated is not activated. Activated is not proven profitable. Each row is classified from records only; nothing here changes how JEV learns.')}
    ${note(`${T.length} transitions: ${Object.entries(tally).map(([k, n]) => `${n} ${humanize(k.toLowerCase().replace(/_/g, ' '))}`).join(', ')}.`)}
    ${sec('Correction pipeline', table({ id: 'cf', rows: T, cols: [{ key: 'f', label: 'From', fmt: (t) => esc(t.from) }, { key: 't', label: 'To', fmt: (t) => esc(t.to) }, { key: 'k', label: 'Classification', fmt: (t) => cls(t.klass) },
      { key: 'd', label: 'Evidence', fmt: (t) => esc(t.detail) }, { key: 'w', label: 'Detail', fmt: (t) => go(t.where, 'open') }] }),
      'Classification: confirmed = records exist; waiting = the publication reports zero; configured/unconfirmed = the step exists but is not reported; unsupported = no publication can say; missing = no such step in source; disabled = switched off.')}
    ${(() => { const A = associationStats(ctx.api); return sec('How decisions relate to corrections', table({ id: 'cf-assoc', rows: [
      ['Primary decisions listed', A.decisions, 'recorded Fusion decisions in the listed window'],
      ['Matched to a Decision Evaluation review', A.matched, 'by portfolio, asset and slot'],
      ['Associated with a research question through pattern evidence', A.associated, 'an association; it does not show a decision caused a correction'],
      ['Distinct questions reached through those decisions', A.questions, ''],
      ['Proposals belonging to those questions', A.proposals, 'through the question, not the decision'],
      ['All research questions / all proposals', `${A.totalQuestions} / ${A.totalProposals}`, `${A.proposalQuestions} distinct question(s) own proposals`],
      ['Proposal ids present in both Decision Evaluation and Fusion publications', A.idMatch === null ? 'Not published' : `${A.idMatch} of ${A.totalProposals}`, 'the two records agree on identities when these match']].map(([k, v, d]) => ({ k, v, d })),
      cols: [{ key: 'k', label: 'Relationship' }, { key: 'v', label: 'Count', num: true, fmt: (r) => esc(String(r.v)) }, { key: 'd', label: 'Meaning' }] })); })()}
    ${returnPath(ctx.api)}
    ${(() => { const I = integrityOf(ctx.api); const pr = (v) => (isNum(v) ? esc(fmtInt(v)) : na(ABSENT.notPublished)); if (!I) return sec('Evidence integrity', note('No evidence-integrity publication is available. Required fields: registered opportunities, recorded learning examples, usable examples, empty examples, settled scenarios. Where these exist only in operational logs they are not shown.')); const usable = isNum(I.usable_examples) && isNum(I.recorded_examples) && I.recorded_examples > 0 ? `${((I.usable_examples / I.recorded_examples) * 100).toFixed(1)}%` : null; return sec('Evidence integrity', table({ id: 'cf-int', rows: [['Registered opportunities', I.registered_opportunities], ['Recorded learning examples', I.recorded_examples], ['Usable examples', I.usable_examples], ['Empty examples (not usable evidence)', I.empty_examples], ['Settled scenarios (simulations, not independent opportunities)', I.settled_scenarios]].map(([k, v]) => ({ k, v })), cols: [{ key: 'k', label: 'Measure' }, { key: 'v', label: 'Value', num: true, fmt: (r) => pr(r.v) }] }) + note(usable ? `${usable} of the recorded examples are usable. Empty examples are never counted as evidence, and settled scenarios are never counted as independent opportunities.` : 'The usable proportion cannot be computed from the published fields.')); })()}
    ${ev ? sec('Stage counts as published', table({ id: 'cf-stages', rows: arr(ev.stages), cols: [{ key: 's', label: 'Stage', fmt: (s) => esc(humanize(String(s.stage).toLowerCase().replace(/_/g, ' '))) }, { key: 'c', label: 'Count', num: true, fmt: (s) => (isNum(s.count) ? esc(fmtInt(s.count)) : na(ABSENT.notPublished, 'a stage that has not reported is not zero')) }] })) : ''}`;
}

export function uxResearchFlow(ctx) {
  const a = ctx.api; const ev = U(a.deEvolution); const lin = linkedItems(U(a.deLineage));
  const qs = arr(U(a.deQuestions)?.items);
  const kn = U(a.fuContrib)?.engines?.knowledge;
  const abl = arr(U(a.fuContrib)?.ablations).find((x) => x.component === 'no-knowledge');
  const hist = arr(U(a.pmKnowledge)?.history);
  const verified = arr(U(a.pmImprovement)?.history).filter((h) => /VERIFIED/.test(String(h.verdict))).length;
  const S = [
    ['Research question', U(a.deQuestions) ? qs.length : null, 'Decision Evaluation questions', 'de_learning'],
    ['Hypothesis', stageCount(ev, 'IMPROVEMENT_HYPOTHESIS'), 'Improvement hypotheses recorded by Decision Evaluation', 'de_learning'],
    ['Experiment', stageCount(ev, 'CANDIDATE_POLICY'), 'Candidate policies built from hypotheses', 'de_learning'],
    ['Evaluation', stageCount(ev, 'WALK_FORWARD_VALIDATION'), 'Walk-forward validation stage', 'de_verify'],
    ['Validated finding', U(a.pmImprovement) ? verified : null, 'Independently verified improvements (promotion-lab)', 'pm_improvement'],
    ['Knowledge memory', U(a.pmKnowledge) ? hist.length : null, 'Research findings retained by the promotion controller (promotion/knowledge.json). This is not the policy Fusion reads', 'pm_knowledge'],
    ['Intended consumer', null, 'Fusion\u2019s Knowledge Policy (knowledge-lab policy.json, a separate store). Whether a retained finding is ever transferred into it is unconfirmed', 'wf_workflow'],
    ['Actual consumption', kn ? (kn.used || 0) : null, kn ? `Consulted: Fusion read the knowledge policy in ${fmtInt(kn.decisions)} recorded decision(s); used in ${fmtInt(kn.used || 0)}.` : 'No Fusion usage rows', 'wf_workflow'],
    ['Measured contribution', abl ? abl.matched : null, abl ? `Matched ablation without knowledge: ${abl.matched} matched, ${String(abl.conclusion).replace(/_/g, ' ').toLowerCase()}.` : 'No knowledge ablation is published', 'fu_contrib'],
  ].map(([stage, count, what, where], i) => ({ i: i + 1, stage, count, what, where, klass: i === 6 ? 'CONFIGURED_UNCONFIRMED' : classify({ count, published: count !== null && count !== undefined }) }));
  return `${warn('A validated finding that no consumer reads has changed nothing. Each stage is classified from records; the last three stages are the test of whether learning reached behaviour.')}
    ${sec('From question to measured contribution', table({ id: 'rf', rows: S, cols: [{ key: 'i', label: '#', num: true }, { key: 's', label: 'Stage', fmt: (r) => esc(r.stage) }, { key: 'k', label: 'Classification', fmt: (r) => cls(r.klass) },
      { key: 'c', label: 'Count', num: true, fmt: (r) => (isNum(r.count) ? esc(fmtInt(r.count)) : na(ABSENT.notPublished)) }, { key: 'w', label: 'What the count is', fmt: (r) => esc(r.what) }, { key: 'l', label: '', fmt: (r) => go(r.where, 'open') }] }))}
    ${note('Consulted is not influential: Fusion can read a knowledge policy in every decision and still have no active rule to apply. The number of active rules is shown by the Knowledge Transfer Center.')}`;
}

export const LC_NEEDS = ['rehabLearning', 'pmCandidates', 'deDecisions', 'fuDecisions', 'lvCoverage', 'deQuestions', 'deLineage', 'deEvolution', 'fuCorrections', 'pmSummary', 'pmKnowledge', 'pmImprovement', 'fuContrib'];
