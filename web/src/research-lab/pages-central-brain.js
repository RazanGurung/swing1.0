// JEV Central Brain pages: the learning loop, the reasoning layer and specialist accountability. Presentation only: every figure comes from a Fusion publication
// (brain.json, brain_reasoning.json, brain_specialists.json). Unknown is never zero; activity is never presented as improvement; a model's text is never shown.
import { esc, na, ABSENT, tile, tiles, sec, note, info, warn, empty, pill, table, staleNote, stateGate } from './ui-kit.js';
import { humanize, isNum, fmtInt, NA } from './format.js';

const lbl = (k) => esc(humanize(String(k ?? '').toLowerCase().replace(/_/g, ' ')));
const cnt = (v) => (isNum(v) ? esc(fmtInt(v)) : na(ABSENT.unavailable));
const p3 = (v) => (isNum(v) ? esc(v.toFixed(3)) : na(ABSENT.unavailable));
const rate = (v) => (isNum(v) ? esc(`${(v * 100).toFixed(0)}%`) : na(ABSENT.unavailable));
const secs = (v) => (isNum(v) ? esc(`${v.toFixed(1)} s`) : na(ABSENT.unavailable));
const arr = (v) => (Array.isArray(v) ? v : []);
const obj = (v) => (v && typeof v === 'object' && !Array.isArray(v) ? v : {});
const enabledPill = (on, what) => pill(on ? `${what} enabled` : `${what} not enabled`, on ? 'active' : 'neutral', on ? '' : 'Nothing here has run on this deployment yet; this is not a fault');
const BANNER = 'ADVISORY AND OBSERVATIONAL — NOTHING ON THIS PAGE CHANGES A DECISION, A THRESHOLD OR A PORTFOLIO';
const lead = (html) => `<div class="rl-note">${html}</div>`;
const banner = () => `<div class="rl-warnbox rl-sealed" role="note"><strong>${esc(BANNER)}</strong></div>`;

export const MODE_TONE = {
  THREE_MODEL_DELIBERATION: 'active', TWO_MODEL_DELIBERATION: 'active', SINGLE_MODEL_REVIEW: 'neutral', DEFERRED_RESOURCE_LIMIT: 'neutral', UNAVAILABLE: 'bad', DETERMINISTIC_ONLY: 'neutral',
};
export const modePill = (m) => pill(humanize(String(m || 'DETERMINISTIC_ONLY').toLowerCase().replace(/_/g, ' ')), MODE_TONE[m] || 'neutral');

// ------------------------------------------------------------------ learning loop

export function cbLearning(ctx) {
  const resp = ctx.api.cbBrain;
  const g = stateGate(resp, 'Central Brain learning');
  if (g) return g;
  const d = resp.data;
  const c = obj(d.counts);
  const dq = obj(d.decision_quality);
  const hs = obj(d.hindsight);
  const bl = obj(d.backlog);
  const cats = Object.entries(obj(dq.categories)).map(([k, v]) => ({ k, question: v.question, n: v.n }));
  const unresolved = Object.entries(obj(bl.unresolved_reasons)).map(([k, n]) => ({ k, n }));
  return `${staleNote(resp, 'Central Brain learning data')}${banner()}
    ${lead(`${enabledPill(d.enabled === true, 'Learning')} ${enabledPill(d.challenger_bridge_enabled === true, 'Challenger bridge')} ${esc('Recording a mistake, investigating it, testing a correction and demonstrating an improvement are different things; only the last counts, and it is judged elsewhere, by the independent evaluator.')}`)}
    ${sec('What the brain has examined', tiles([
      tile('Decisions recorded', cnt(c.total_decisions), 'Every decision, taken or rejected'), tile('Executed trades', cnt(c.executed_trades)), tile('Rejected opportunities', cnt(c.rejected_opportunities)),
      tile('Reflections completed', cnt(c.completed_reflections), `${isNum(c.decisions_without_a_reflection) ? fmtInt(c.decisions_without_a_reflection) : NA} without one`),
      tile('Awaiting outcomes', cnt(c.decisions_awaiting_outcomes), 'Not zero and not resolved'), tile('Research questions', cnt(c.research_questions_generated)),
      tile('Corrections attempted', cnt(c.corrections_attempted)), tile('Failed corrections investigated', cnt(c.failed_corrections_investigated))]))}
    ${sec('Rejected trades and what they would have done', tiles([
      tile('Profitable rejected alternatives', cnt(c.profitable_rejected_alternatives), 'A possible unnecessary restriction'), tile('Avoided losses', cnt(c.avoided_losses), 'A possible effective safeguard'),
      tile('Inconclusive outcomes', cnt(c.inconclusive_outcomes), 'Evidence too weak to call')]) +
      `<div class="rl-note">${esc('Restriction verdict:')} ${pill(humanize(String(hs.verdict || 'INSUFFICIENT_EVIDENCE').toLowerCase().replace(/_/g, ' ')), 'neutral')} ${isNum(hs.with_reliable_comparator) ? fmtInt(hs.with_reliable_comparator) : NA} of ${isNum(hs.rejections) ? fmtInt(hs.rejections) : NA} rejections have a reliable comparator${isNum(hs.needed) ? `; ${fmtInt(hs.needed)} are needed` : ''}. ${esc(arr(hs.reasons).join(' '))}</div>
      ${note(hs.hindsight_note || 'Best-in-hindsight outcomes are never reported as achievable performance.')}`)}
    ${sec('Decisions judged separately from their outcome', table({ id: 'cb-cats', rows: cats, emptyText: 'No decision has been judged yet.', cols: [
      { key: 'k', label: 'Category', fmt: (r) => lbl(r.k) }, { key: 'question', label: 'Question the brain asks', fmt: (r) => esc(r.question || NA) }, { key: 'n', label: 'Decisions', num: true, fmt: (r) => cnt(r.n) }] })
      + (isNum(dq.unresolved_decisions) ? note(`${fmtInt(dq.unresolved_decisions)} decision(s) are unresolved: their outcome cannot yet be stated.`) : ''))}
    ${sec('Evidence still missing', table({ id: 'cb-unres', rows: unresolved, emptyText: 'Nothing is recorded as unresolved.', cols: [{ key: 'k', label: 'Reason', fmt: (r) => lbl(r.k) }, { key: 'n', label: 'Decisions', num: true, fmt: (r) => cnt(r.n) }] }) + (bl.note ? note(bl.note) : ''))}
    ${sec('Not measured', Object.keys(obj(d.not_measured)).length ? `<div class="rl-facts">${Object.entries(obj(d.not_measured)).map(([k, v]) => `<div><span class="rl-dim">${lbl(k)}</span> ${esc(String(v))}</div>`).join('')}</div>` : empty('Nothing is listed as unmeasured', ''))}`;
}

// ------------------------------------------------------------------ reasoning and deliberation

export function cbReasoning(ctx) {
  const resp = ctx.api.cbReasoning;
  const g = stateGate(resp, 'the reasoning layer');
  if (g) return g;
  const d = resp.data;
  const items = arr(d.deliberations);
  const models = Object.entries(obj(d.models)).map(([k, m]) => ({ key: k, ...m }));
  const byMode = Object.entries(obj(obj(d.value).by_mode)).filter(([, v]) => v.deliberations > 0).map(([k, v]) => ({ k, ...v }));
  const adv = obj(d.advisory);
  return `${staleNote(resp, 'reasoning-layer data')}${banner()}
    ${lead(`${pill(d.has_run === true ? 'Models have run' : 'No model has run', d.has_run === true ? 'active' : 'neutral', 'Whether the layer is switched on is a deployment setting this page cannot see')} ${esc(`The mode below is derived from what actually ran, not from configuration. Models propose questions and experiments; they never set a trade, leverage, margin or threshold (influences a decision: ${adv.influences_decision === false ? 'no' : NA}; agreement counted as proof: ${adv.consensus_is_proof === false ? 'no' : NA}).`)}`)}
    ${tiles([tile('Current mode', modePill(d.current_mode), esc(d.current_mode_reason || '')), tile('Deliberations recorded', cnt(d.deliberations_total)), tile('Model identities seen', cnt(models.length), 'A changed digest is a new identity')])}
    ${sec('Recent deliberations', table({ id: 'cb-delib', rows: items, emptyText: 'No deliberation has been recorded. The deterministic path stands alone; this is the normal state while the reasoning layer is not enabled.', cols: [
      { key: 'opened_ms', label: 'Opened (UTC)', fmt: (r) => esc(isNum(r.opened_ms) ? new Date(r.opened_ms).toISOString().replace('T', ' ').slice(0, 16) : NA), sort: (r) => r.opened_ms },
      { key: 'purpose', label: 'Purpose', fmt: (r) => lbl(r.purpose) }, { key: 'mode', label: 'Mode', fmt: (r) => modePill(r.mode) },
      { key: 'models_valid', label: 'Valid / tried', num: true, fmt: (r) => esc(`${r.models_valid ?? NA} / ${r.models_attempted ?? NA}`) }, { key: 'independent_families', label: 'Families', num: true, fmt: (r) => cnt(r.independent_families) },
      { key: 'supported_observations', label: 'Supported', num: true, fmt: (r) => cnt(r.supported_observations) }, { key: 'unresolved_disagreements', label: 'Disagreements', num: true, fmt: (r) => cnt(r.unresolved_disagreements) },
      { key: 'rejected_claims', label: 'Claims rejected', num: true, fmt: (r) => cnt(r.rejected_claims) }, { key: 'proposed_experiments', label: 'Experiments proposed', num: true, fmt: (r) => cnt(r.proposed_experiments) },
      { key: 'usable_for_decision', label: 'Usable for the decision', fmt: (r) => (r.usable_for_decision ? pill('Yes', 'active') : pill('No', 'neutral', 'Late or not pre-decision output is stored but never used for that decision')) }] }))}
    ${sec('Model reliability', table({ id: 'cb-models', rows: models, emptyText: 'No model has run.', cols: [
      { key: 'model_id', label: 'Model', fmt: (r) => `${esc(r.model_id)} <span class="rl-dim">${esc(r.key.split('@')[1] ? `@${String(r.key.split('@')[1]).slice(0, 8)}` : '')}</span>` }, { key: 'family', label: 'Family', fmt: (r) => esc(r.family) },
      { key: 'attempts', label: 'Attempts', num: true, fmt: (r) => cnt(r.attempts) }, { key: 'valid_output_rate', label: 'Valid output', num: true, fmt: (r) => rate(r.valid_output_rate) },
      { key: 'downgrade_rate', label: 'Downgraded', num: true, fmt: (r) => rate(r.downgrade_rate) }, { key: 'failed', label: 'Failures', fmt: (r) => esc(Object.entries(obj(r.failed)).map(([k, n]) => `${humanize(k.toLowerCase().replace(/_/g, ' '))} ${n}`).join(', ') || 'none') },
      { key: 'seconds_mean', label: 'Mean time', num: true, fmt: (r) => secs(r.seconds_mean) }, { key: 'useful_suggestion_rate', label: 'Suggestions that led anywhere', num: true, fmt: (r) => na(ABSENT.notPublished) }] }) + note('Whether a model’s suggestions led to accepted or replicated experiments needs downstream results that this page does not have, so it is shown as unavailable rather than estimated.'))}
    ${sec('Does model assistance add value?', byMode.length ? table({ id: 'cb-value', rows: byMode, cols: [{ key: 'k', label: 'Mode', fmt: (r) => modePill(r.k) }, { key: 'deliberations', label: 'Deliberations', num: true, fmt: (r) => cnt(r.deliberations) },
      { key: 'accepted_per_deliberation', label: 'Accepted experiments each', num: true, fmt: (r) => (isNum(r.accepted_per_deliberation) ? p3(r.accepted_per_deliberation) : na(ABSENT.unavailable)) }] }) : empty('No comparison is possible yet', 'It needs recorded deliberations and their downstream experiment outcomes.'))}
      ${obj(d.value).note ? note(d.value.note) : ''}
    ${arr(d.unknown).length ? sec('Not known', `<ul class="rl-list">${arr(d.unknown).map((u) => `<li>${esc(u)}</li>`).join('')}</ul>`) : ''}`;
}

// ------------------------------------------------------------------ specialist accountability

export function cbAgents(ctx) {
  const resp = ctx.api.cbSpecialists;
  const g = stateGate(resp, 'specialist accountability');
  if (g) return g;
  const d = resp.data;
  const rows = Object.entries(obj(d.specialists)).map(([k, s]) => ({ k, ...s }));
  const measured = rows.filter((r) => r.status === 'MEASURED');
  const thin = rows.filter((r) => r.status !== 'MEASURED');
  return `${staleNote(resp, 'specialist accountability data')}${banner()}
    ${info(d.note || '')}
    ${sec('Forecast quality of each directional specialist', table({ id: 'cb-spec', rows: measured, emptyText: 'No specialist has enough settled outcomes to be scored yet.', cols: [
      { key: 'k', label: 'Specialist', fmt: (r) => esc(r.k) }, { key: 'n', label: 'Outcomes', num: true, fmt: (r) => cnt(r.n) }, { key: 'brier', label: 'Brier', num: true, fmt: (r) => p3(r.brier) },
      { key: 'brier_skill_vs_coin', label: 'Skill vs coin', num: true, fmt: (r) => p3(r.brier_skill_vs_coin) }, { key: 'brier_minus_ensemble', label: 'vs fused forecast', num: true, fmt: (r) => p3(r.brier_minus_ensemble) },
      { key: 'hit_rate', label: 'Hit rate', num: true, fmt: (r) => rate(r.hit_rate) }, { key: 'decisive_correct', label: 'Decisive right / wrong', num: true, fmt: (r) => esc(`${r.decisive_correct ?? NA} / ${r.decisive_wrong ?? NA}`) }] }) + note('Lower Brier is better. “vs fused forecast” below zero means this specialist was closer than the fused forecast on the same opportunities. This is forecast quality, not trading value.'))}
    ${thin.length ? sec('Not yet scored', table({ id: 'cb-spec-thin', rows: thin, cols: [{ key: 'k', label: 'Specialist', fmt: (r) => esc(r.k) }, { key: 'n', label: 'Outcomes', num: true, fmt: (r) => cnt(r.n) },
      { key: 'min_n', label: 'Needed', num: true, fmt: (r) => cnt(r.min_n) }, { key: 'status', label: 'Status', fmt: (r) => lbl(r.status) }] }) + note('A specialist below the minimum is reported as insufficient and never ranked.')) : ''}
    ${measured.length ? sec('How Fusion treated each specialist', table({ id: 'cb-rel', rows: measured.flatMap((r) => Object.entries(obj(r.relation_to_fusion)).map(([rel, v]) => ({ k: r.k, rel, n: v.n, hit_rate: v.hit_rate }))), cols: [
      { key: 'k', label: 'Specialist', fmt: (r) => esc(r.k) }, { key: 'rel', label: 'Fusion', fmt: (r) => lbl(r.rel) }, { key: 'n', label: 'Decisions', num: true, fmt: (r) => cnt(r.n) }, { key: 'hit_rate', label: 'Specialist hit rate', num: true, fmt: (r) => rate(r.hit_rate) }] })) : ''}
    ${note(d.version_partition || '')}`;
}
