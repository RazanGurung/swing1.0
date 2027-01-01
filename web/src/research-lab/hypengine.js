// Hypothesis lifecycle pipeline. Every stage state is derived from fields the hypothesis lab actually publishes;
// a stage the data cannot speak to is "not reached" or "unknown", never "done".
import { esc, bar, pill } from './ui-kit.js';
import { fmtNum } from './format.js';

// Prospective requirement of the independent study (hypothesis-lab/worker.py: two disjoint cohorts, 20 events and 80 controls in total).
export const REQUIRED = { events: 20, controls: 80, cohorts: 2 };
const TRACK_TEXT = {
  needs_review: 'Track A: needs scientific review',
  waiting_data: 'Track A: waiting for data',
  related_plan: 'Track A: related plan (shares a measurement)',
};
export const STAGES = [
  ['generated', 'Generated'], ['method', 'Methodology checked'], ['corrected', 'Corrected if necessary'], ['historical', 'Historical backtesting'],
  ['forward', 'Forward validation'], ['evaluation', 'Scientific evaluation'], ['knowledge', 'Knowledge eligibility'], ['shadow', 'Shadow testing'], ['central', 'Central eligibility'],
];
const SYMBOL = { done: '✓', active: '●', waiting: '…', notreached: '–', na: '∅', unknown: '?' };

export function stageStates(h, p) {
  const s = {};
  s.generated = { state: 'done', detail: h?.created_at ? `Generated ${h.created_at.slice(0, 16).replace('T', ' ')} UTC` : 'Recorded in the hypothesis registry' };
  if (!p) {
    for (const [k] of STAGES.slice(1)) s[k] = { state: 'unknown', detail: 'No independent study record is published for this hypothesis.' };
    return s;
  }
  if (p.pilot) {
    s.method = { state: 'na', detail: 'Original Track A 24-hour pilot only; no independent protocol was derived.' };
    for (const [k] of STAGES.slice(2)) s[k] = { state: 'notreached', detail: 'Not reached: no independent study exists for this hypothesis.' };
    return s;
  }
  s.method = p.spec ? { state: 'done', detail: `Testable: ${p.spec.coin} ${p.spec.direction}, ${p.spec.hours}h, ${String(p.spec.metric).replaceAll('_', ' ')}` } : { state: 'waiting', detail: p.reason || 'Methodology not yet specified.' };
  s.corrected = p.correction ? { state: 'done', detail: p.correction } : p.spec ? { state: 'na', detail: 'No correction was needed.' } : { state: 'notreached', detail: 'Awaiting methodology.' };
  s.historical = p.history ? { state: 'done', detail: `${p.history.events} triggers, ${p.history.controls} controls, ${p.history.first?.slice(0, 10)} to ${p.history.end?.slice(0, 10)}` } : { state: 'waiting', detail: 'No historical backtest published.' };
  const f = p.forward || { events: 0, controls: 0 };
  if (p.validation) s.forward = { state: 'done', detail: `${f.events} events, ${f.controls} controls collected` };
  else if (p.history) s.forward = { state: 'active', detail: `${f.events}/${REQUIRED.events} events, ${f.controls}/${REQUIRED.controls} controls` };
  else s.forward = { state: 'notreached', detail: 'Requires a historical backtest first.' };
  s.evaluation = p.validation ? { state: 'done', detail: `Two-sided p = ${fmtNum(p.validation.p, 4)} against ${fmtNum(p.validation.alpha, 4)}` } : { state: 'notreached', detail: `Needs ${REQUIRED.events} events and ${REQUIRED.controls} controls in ${REQUIRED.cohorts} cohorts.` };
  for (const k of ['knowledge', 'shadow', 'central']) s[k] = p.validation ? { state: 'unknown', detail: 'Per-hypothesis knowledge status is not published.' } : { state: 'notreached', detail: 'Not reached: scientific evaluation is not complete.' };
  return s;
}

/** The single most useful reason a hypothesis is not moving, or null when it is progressing normally. */
export function whyWaiting(h, p) {
  if (!p) return 'No independent study record is published for this hypothesis.';
  if (p.pilot) return 'Only the original Track A 24-hour pilot exists. Independent validation was not started for this claim.';
  if (!p.spec) return p.reason || 'Unsupported methodology: no testable specification could be derived.';
  const f = p.forward || { events: 0, controls: 0 };
  const reasons = [];
  if (p.shared?.length) reasons.push(`Shared test already in progress with ${p.shared.join(', ')} (one measurement, not double-counted).`);
  if (f.events < REQUIRED.events) reasons.push(`Waiting for qualifying events: ${f.events} of ${REQUIRED.events}.`);
  if (f.controls < REQUIRED.controls) reasons.push(`Waiting for baseline observations: ${f.controls} of ${REQUIRED.controls} controls.`);
  if (p.eligible > f.events + f.controls) reasons.push(`${p.eligible - f.events - f.controls} eligible observations were excluded by overlap or cohort rules.`);
  if (!reasons.length) return p.validation ? null : 'Collected counts are complete; waiting for the statistical evaluation to run.';
  return reasons.join(' ');
}

export function pipeline(h, p) {
  const st = stageStates(h, p);
  const dots = STAGES.map(([k, label]) => `<li class="rl-st rl-st-${st[k].state}" title="${esc(`${label}: ${st[k].detail}`)}"><span class="rl-st-sym" aria-hidden="true">${SYMBOL[st[k].state]}</span><span class="rl-st-lbl">${esc(label)}</span></li>`).join('');
  const why = whyWaiting(h, p);
  const f = p?.forward;
  const meters = p && !p.pilot && p.history ? `<div class="rl-pipe-meters">
      <div class="rl-prog-row"><span>Qualifying events</span>${bar(f.events / REQUIRED.events, 'events')}<span class="rl-dim">${esc(f.events)} / ${REQUIRED.events}</span></div>
      <div class="rl-prog-row"><span>Baseline observations</span>${bar(f.controls / REQUIRED.controls, 'controls')}<span class="rl-dim">${esc(f.controls)} / ${REQUIRED.controls}</span></div>
      <div class="rl-note">Remaining: ${esc(Math.max(0, REQUIRED.events - f.events))} events, ${esc(Math.max(0, REQUIRED.controls - f.controls))} controls. Completion cannot be dated: event frequency is unknown. Eligible before overlap filtering: ${esc(p.eligible ?? 0)}.</div></div>` : '';
  return `<div class="rl-pipe"><ol class="rl-pipeline" aria-label="Hypothesis lifecycle">${dots}</ol>${meters}${why ? `<div class="rl-why">${pill('Why it is waiting', 'warn')} ${esc(why)}</div>` : ''}
    <div class="rl-note">Stage marks show only what the lab has published. “Not reached” means an earlier stage is incomplete; it does not imply failure.</div></div>`;
}
