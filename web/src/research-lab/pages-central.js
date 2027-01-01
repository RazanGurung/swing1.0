// Central Intelligence and Knowledge pages. Pure renderers over /api/research/central, /learning and /portfolios.
// Rules quoted here come from the lab READMEs published with the system (central-lab, knowledge-lab, evaluation-lab).
import {
  esc, na, ABSENT, tile, tiles, sec, note, warn, info, empty, pill, table, bar, progress, staleNote, stateGate, pnlSpan, cash, usd, prob, num, utc,
} from './ui-kit.js';
import { humanize, isNum, fmtInt } from './format.js';
import { stackBar, valueChart } from './charts.js';

const SIX = [
  ['price', 'Price ML', 'ml'], ['activity', 'Activity ML', 'ml'], ['combined', 'Combined ML', 'ml'],
  ['structure', 'Market Structure', 'structure'], ['levels', 'Support & Resistance', 'structure'], ['volume_reference', 'Volume Reference', 'structure'],
];
const decisionTone = (d) => (d === 'long' || d === 'short' ? 'active' : 'neutral');
const decisionLabel = (d) => (d === 'long' ? 'Long' : d === 'short' ? 'Short' : d ? humanize(d) : 'No decision');

/** Latest recorded weights per asset (largest timestamp) and the previous entry for comparison. */
export function latestWeights(learning) {
  const rows = learning?.data?.evaluation?.learning?.weights || [];
  const out = {};
  for (const coin of [...new Set(rows.map((r) => r.coin))]) {
    const mine = rows.filter((r) => r.coin === coin).sort((a, b) => a.t - b.t);
    out[coin] = { latest: mine.at(-1), previous: mine.length > 1 ? mine.at(-2) : null, count: mine.length, all: mine };
  }
  return out;
}

/** Latest recorded P(up) of each of the six inputs for an asset. */
export function inputForecasts(learning, coin) {
  const ml = learning?.data?.ml?.items || [];
  const an = learning?.data?.analytical?.items || [];
  const m = {};
  for (const k of ['price', 'activity', 'combined']) {
    const it = ml.find((x) => x.asset === coin && x.model === k);
    m[k] = it ? { p: it.last_p, n: it.overall?.n ?? 0, brier: it.overall?.brier, target: it.target, version: it.v } : null;
  }
  for (const k of ['structure', 'levels', 'volume_reference']) {
    const it = an.find((x) => x.id === `${k}_${coin}`);
    m[k] = it ? { p: it.p, n: it.overall?.n ?? 0, brier: it.overall?.brier, target: it.target, version: it.version } : null;
  }
  return m;
}

function agreement(d) {
  const a = d.ml;
  const b = d.structure;
  if (!isNum(a) || !isNum(b)) return { label: 'Unavailable', tone: 'neutral' };
  if (a > 0.5 && b > 0.5) return { label: 'Both families lean up', tone: 'active' };
  if (a < 0.5 && b < 0.5) return { label: 'Both families lean down', tone: 'active' };
  return { label: 'Families disagree', tone: 'warn' };
}

function decisionCard(d, c) {
  const ag = agreement(d);
  const inNeutral = isNum(d.up) && d.up > 0.49 && d.up < 0.51;
  const vetoes = Array.isArray(d.knowledge) ? d.knowledge : [];
  return `<div class="rl-dcard">
    <div class="rl-dcard-h"><strong>${esc(d.coin)}</strong> ${pill(decisionLabel(d.decision), decisionTone(d.decision))} <span class="rl-dim">target ${esc(utc(d.target))} · 8h horizon</span></div>
    <div class="rl-dcard-p"><span class="rl-big">${esc(prob(d.up))}</span><span class="rl-dim">probability of upward move</span></div>
    <dl class="rl-kv"><dt>ML family</dt><dd>${esc(prob(d.ml))}</dd><dt>Structure family</dt><dd>${esc(prob(d.structure))}</dd>
      <dt>Agreement</dt><dd>${pill(ag.label, ag.tone)}</dd>
      <dt>Neutral band</dt><dd>${inNeutral ? 'Inside the 49–51% band: no trade is taken' : 'Outside the 49–51% band'}</dd>
      <dt>Knowledge vetoes</dt><dd>${vetoes.length ? esc(vetoes.join(', ')) : 'None active'}</dd>
      <dt>Outcome</dt><dd>${isNum(d.actual_up) ? esc(d.actual_up ? 'Went up' : 'Went down') : 'Not yet known'}</dd>
      <dt>Leverage / size</dt><dd>${d.decision === 'long' || d.decision === 'short' ? na(ABSENT.notPublished, 'The decision record does not carry the selected leverage; see Risk and Leverage once a position opens.') : 'No position (abstained)'}</dd></dl>
    ${d.decision && d.decision !== 'long' && d.decision !== 'short' ? `<div class="rl-note">Reason for abstaining: ${esc(c?.policy || 'policy not published')}</div>` : ''}
  </div>`;
}

export function centralOverview(ctx) {
  const central = ctx.api.central;
  const gate = stateGate(central, 'Central Intelligence data');
  if (gate) return gate;
  const d = central.data;
  const c = d.central || {};
  const decisions = d.decisions || [];
  const inputs = SIX.map(([k, label, fam]) => {
    const wt = latestWeights(ctx.api.learning);
    const connected = Object.values(wt).some((w) => isNum(w.latest?.weights?.[k]));
    return { k, label, fam, connected };
  });
  return `${staleNote(central, 'Central Intelligence data')}
    ${tiles([
      tile('Portfolio equity', esc(usd(c.equity_usd)), `Started with ${usd(c.initial_usd, 0)} virtual capital · simulation only`),
      tile('Total P&L', pnlSpan(d.pnl?.Central?.total ?? (isNum(c.equity_usd) ? c.equity_usd - c.initial_usd : null))),
      tile('Scored decisions', esc(fmtInt(c.scored)), isNum(c.brier) ? `Brier ${c.brier.toFixed(4)}` : 'No Brier score yet: nothing has been scored'),
      tile('Knowledge integration', esc(humanize(d.knowledge?.status || 'unknown')), `${(d.knowledge?.rules || []).length} rules · veto-only authority`),
      tile('Leverage comparisons', esc(fmtInt(d.leverage_comparisons)), 'Completed comparable trials'),
      tile('Updated', esc(utc(c.updated)), ''),
    ])}
    ${sec('Current decisions', decisions.length ? `<div class="rl-dcards">${decisions.map((x) => decisionCard(x, c)).join('')}</div>` : empty('No current decision published'),
      c.policy ? `Policy: ${c.policy} Individual models stay independent research inputs and benchmarks.` : '')}
    ${sec('Connected inputs', table({ id: 'inputs', rows: inputs, emptyText: 'No inputs.', cols: [
      { key: 'label', label: 'Input' }, { key: 'fam', label: 'Family', fmt: (r) => esc(r.fam === 'ml' ? 'Machine learning' : 'Market structure') },
      { key: 'connected', label: 'Status', fmt: (r) => pill(r.connected ? 'Connected' : 'Not connected', r.connected ? 'active' : 'neutral'), sort: (r) => (r.connected ? 1 : 0) }] }),
      'Connected means the input has recorded weights in Central’s learning history. No other input feeds Central today; planned inputs (derivatives, news, macro) are not connected.')}
    ${info('Research only. Central Intelligence selects simulated paper trades. Selection for research is not authorization for live trading, and no exchange orders can originate from this dashboard.')}`;
}

export function centralDecisions(ctx) {
  const central = ctx.api.central;
  const gate = stateGate(central, 'decision history');
  if (gate) return gate;
  const d = central.data;
  const ev = d.evaluation || {};
  const rows = (d.decisions || []).map((x) => ({ ...x, status: 'current' }));
  const pending = ev.pending || [];
  const act = (v) => (v === 1 ? 'Long' : v === -1 ? 'Short' : v === 0 ? 'Skip' : NaN);
  return `${staleNote(central)}
    ${sec('Current Central decisions', table({ id: 'dec', rows, emptyText: 'No decisions published.', cols: [
      { key: 'target', label: 'Target (UTC)', fmt: (r) => esc(utc(r.target)) }, { key: 'coin', label: 'Asset' },
      { key: 'decision', label: 'Decision', fmt: (r) => pill(decisionLabel(r.decision), decisionTone(r.decision)) },
      { key: 'up', label: 'P(up)', num: true, fmt: (r) => esc(prob(r.up)) }, { key: 'ml', label: 'ML family', num: true, fmt: (r) => esc(prob(r.ml)) },
      { key: 'structure', label: 'Structure family', num: true, fmt: (r) => esc(prob(r.structure)) },
      { key: 'knowledge', label: 'Vetoes', fmt: (r) => esc((r.knowledge || []).join(', ') || 'none') },
      { key: 'actual_up', label: 'Outcome', fmt: (r) => esc(isNum(r.actual_up) ? (r.actual_up ? 'Up' : 'Down') : 'Pending') }] }),
      'Only the current slot is published. Earlier decisions appear below only after their comparison settles.')}
    ${sec('Frozen versus adaptive, per slot', table({ id: 'pend', rows: pending, emptyText: 'No open comparisons.', cols: [
      { key: 't', label: 'Target (UTC)', fmt: (r) => esc(utc(r.t)) }, { key: 'coin', label: 'Asset' }, { key: 'status', label: 'Status' },
      ...['Adaptive', 'Frozen', 'Equal'].map((k) => ({ key: k, label: k === 'Equal' ? 'Equal weight' : k, fmt: (r) => esc(act(r.actions?.[k]) || '—'), sort: (r) => r.actions?.[k] })),
      { key: 'chg', label: 'Adaptive ≠ Frozen', fmt: (r) => (r.actions?.Adaptive !== r.actions?.Frozen ? pill('Changed', 'warn') : esc('Same')), sort: (r) => (r.actions?.Adaptive !== r.actions?.Frozen ? 1 : 0) }] }),
      'Frozen keeps the original equal family weights and agreement rule using the same underlying forecasts; it is not a frozen copy of the underlying models.')}
    ${sec('Decisions changed by learning', (ev.attribution || []).length ? table({ id: 'attr', rows: ev.attribution, cols: [
      { key: 't', label: 'Target (UTC)', fmt: (r) => esc(utc(r.t)) }, { key: 'coin', label: 'Asset' }, { key: 'before', label: 'Frozen', fmt: (r) => esc(act(r.before) || '—') },
      { key: 'after', label: 'Adaptive', fmt: (r) => esc(act(r.after) || '—') }, { key: 'gain', label: 'Net difference', num: true, fmt: (r) => pnlSpan(r.gain) }] }) : empty('No decision has been changed by weighting yet', 'Entries appear when adaptive and frozen aggregation disagree on a settled slot.'))}
    ${note('Reasons are not narrated: this page shows the recorded probabilities and deterministic rules only.')}`;
}

export function centralContributions(ctx) {
  const learning = ctx.api.learning;
  const gate = stateGate(learning, 'model contribution data');
  if (gate) return gate;
  const wt = latestWeights(learning);
  const coins = Object.keys(wt);
  if (!coins.length) return empty('No weights published', 'Central has not recorded a weight set yet.');
  const blocks = coins.map((coin) => {
    const { latest, previous, count, all } = wt[coin];
    const fc = inputForecasts(learning, coin);
    const rows = SIX.map(([k, label, fam]) => {
      const w = latest.weights?.[k];
      const w0 = previous?.weights?.[k];
      const f = fc[k];
      return { k, label, fam, weight: w, prev: w0, p: f?.p, n: f?.n, brier: f?.brier, contrib: isNum(w) && isNum(f?.p) ? (w / 100) * (f.p - 0.5) * 100 : null };
    });
    const chartSeries = SIX.map(([k, label]) => ({ name: label, points: all.map((e) => ({ t: new Date(e.t).toISOString(), v: e.weights?.[k] })) }));
    return sec(`${coin} model contributions`, `
      ${stackBar({ title: `${coin} current input weights`, parts: SIX.map(([k, label]) => ({ label, value: latest.weights?.[k] })) })}
      ${table({ id: `contrib-${coin}`, rows, cols: [
        { key: 'label', label: 'Model' }, { key: 'p', label: 'Prediction P(up)', num: true, fmt: (r) => esc(prob(r.p)), sort: (r) => r.p },
        { key: 'weight', label: 'Weight %', num: true, fmt: (r) => esc(num(r.weight, 2)) }, { key: 'prev', label: 'Previous %', num: true, fmt: (r) => (previous ? esc(num(r.prev, 2)) : na(ABSENT.notApplicable, 'Only the initial weight set exists')) },
        { key: 'n', label: 'Sample size', num: true, fmt: (r) => esc(fmtInt(r.n)) },
        { key: 'brier', label: 'Reliability (Brier ↓)', num: true, fmt: (r) => (r.n > 0 && isNum(r.brier) ? esc(num(r.brier, 4)) : na(ABSENT.insufficient, 'No scored outcomes yet')), sort: (r) => r.brier },
        { key: 'contrib', label: 'Contribution (pp)', num: true, title: 'weight × (P(up) − 50%), derived from recorded values', fmt: (r) => esc(isNum(r.contrib) ? `${r.contrib >= 0 ? '+' : '−'}${Math.abs(r.contrib).toFixed(3)}` : '—') }] })}
      ${count > 1 ? valueChart({ title: `${coin} weight history (%)`, series: chartSeries, digits: 2 }) : note(`Weight history: ${count} recorded weight set (${latest.model}). The chart appears after the first weight update.`)}`,
      `Weights are percentages across all six inputs (each family holds half). ${latest.samples} scored outcomes underlie the latest set. The contribution column is derived from recorded weights and forecasts; it is not Central’s internal arithmetic.`);
  });
  const changes = learning.data?.evaluation?.learning?.changes;
  return `${staleNote(learning)}${tiles([tile('Weight updates recorded', esc(fmtInt(changes)), 'Adaptive weighting changes since start'),
    tile('Inputs connected', esc(String(SIX.length)), 'Three ML variants, three structure models')])}${blocks.join('')}
    ${sec('How weights are set', note('Per central-lab: each family gets half the weight; within a family the weight is exp(6 × summed Brier advantage over 0.5 ÷ (sample size + 32)), exponent bounded to ±0.7, using up to 120 previous scored decisions per asset for the current model version. Neither probabilities nor profitability are validated.'))}`;
}

// ------------------------------------------------------------------ knowledge

const KNOW_STAGES = [
  ['studies', 'Validated hypothesis studies'], ['registered', 'Knowledge registered'], ['shadow', 'Shadow evaluation'],
  ['eligible', 'Eligible for activation'], ['active', 'Active knowledge'], ['feedback', 'Performance feedback'], ['retired', 'Retired'],
];

export function knowledgeModel(ctx) {
  const k = ctx.api.central?.data?.knowledge;
  if (!k) return null;
  const rules = Array.isArray(k.rules) ? k.rules : [];
  const need = k.required_pairs;
  const count = (st) => rules.filter((r) => r.state === st).length;
  return {
    k, rules, need,
    counts: { studies: k.studies, registered: rules.length, shadow: count('shadow'), eligible: rules.filter((r) => r.state === 'shadow' && r.shadow >= need).length,
      active: count('active'), feedback: rules.filter((r) => r.state === 'active' && r.feedback > 0).length, retired: count('retired') },
  };
}

function lifecycle(m) {
  return `<ol class="rl-pipeline rl-know">${KNOW_STAGES.map(([key, label], i) => `<li class="rl-st ${m.counts[key] > 0 ? 'rl-st-active' : 'rl-st-notreached'}"><span class="rl-st-sym">${esc(m.counts[key])}</span><span class="rl-st-lbl">${esc(label)}</span></li>`).join('')}</ol>`;
}

export function knowledgeRegistry(ctx) {
  const central = ctx.api.central;
  const gate = stateGate(central, 'knowledge data');
  if (gate) return gate;
  const m = knowledgeModel(ctx);
  if (!m) return empty('Knowledge integration is not connected', 'No knowledge section is present in the published research data.');
  const rows = m.rules.map((r) => ({ ...r }));
  return `${staleNote(central)}
    ${tiles([tile('Status', esc(humanize(m.k.status)), `Policy updated ${utc(m.k.updated_ms)}`), tile('Studies considered', esc(fmtInt(m.k.studies)), 'Independent tests (B-0001…)'),
      tile('Knowledge entries', esc(fmtInt(m.rules.length)), m.rules.length ? '' : 'None has passed admission'), tile('Required paired comparisons', esc(fmtInt(m.need)), 'Per rule before activation'),
      tile('Active vetoes', esc(fmtInt((m.k.vetoes || []).length)), 'Currently blocking a trade')])}
    ${sec('Lifecycle', lifecycle(m), 'Counts are the number of entries currently in each stage, from the knowledge engine’s own ledger. A hypothesis does not reach knowledge until its independent test passes admission.')}
    ${sec('Knowledge entries', rows.length ? table({ id: 'know', rows, cols: [
      { key: 'test', label: 'Knowledge / source study' }, { key: 'state', label: 'Stage', fmt: (r) => pill(humanize(r.state), r.state === 'active' ? 'active' : r.state === 'retired' ? 'neutral' : 'warn') },
      { key: 'shadow', label: 'Paired comparisons', num: true, fmt: (r) => `${progress(r.shadow, r.needed ?? m.need, 'pairs')}` , sort: (r) => r.shadow },
      { key: 'shadow_gain_usd', label: 'Shadow P&L contribution', num: true, fmt: (r) => pnlSpan(r.shadow_gain_usd, 4) },
      { key: 'feedback', label: 'Decisions influenced', num: true, fmt: (r) => esc(fmtInt(r.feedback)) }, { key: 'feedback_usd', label: 'Net contribution', num: true, fmt: (r) => pnlSpan(r.feedback_usd, 4) },
      { key: 'reason', label: 'Status reason / retirement reason', fmt: (r) => esc(r.reason || '—') }] })
      : empty('No knowledge has been registered', 'A rule needs a verified independent study (two complete prospective cohorts, corrected alpha) before it enters shadow evaluation.'),
      'Not published per entry: applicable market conditions, trades prevented, avoided losses and missed profits are aggregated in Central’s leverage and veto feedback instead.')}
    ${sec('Admission and activation gate', `<ul class="rl-list">
      <li>A rule is one canonical independent test, never one vote per hypothesis.</li>
      <li>Shadow registration occurs when Central freezes an opposing decision; only closed paper positions with timely exits and complete sampled coverage qualify.</li>
      <li>After <strong>${esc(m.need)}</strong> scored pairs, one one-sided exact sign test at alpha 0.05 ÷ (rank × (rank + 1)); both 12-pair halves and the total excluding the best trade must be positive.</li>
      <li>Retirement: cumulative missed benefit of USD 100, non-positive benefit over the latest eight scored comparisons, 90 days without feedback, or missing or changed evidence.</li></ul>`, 'Source: knowledge-lab design notes. The required pair count is the value the engine publishes.')}`;
}

export function knowledgeIntegration(ctx) {
  const central = ctx.api.central;
  const gate = stateGate(central, 'knowledge integration');
  if (gate) return gate;
  const m = knowledgeModel(ctx);
  if (!m) return empty('Knowledge integration is not connected');
  const vetoes = m.k.vetoes || [];
  return `${staleNote(central)}
    ${sec('Authority of approved knowledge', `<div class="rl-authority">
      <div>${pill('May veto', 'active')} a conflicting trade on a future bar after activation</div>
      <div>${pill('Cannot', 'bad')} create a trade</div><div>${pill('Cannot', 'bad')} reverse a trade</div><div>${pill('Cannot', 'bad')} increase leverage</div></div>`,
      'A veto keeps the original leverage trial, whose selected level supplies counterfactual feedback. If the knowledge worker stops, the policy expires after 150 seconds and Central uses its original decisions. No live trading exists.')}
    ${sec('Lifecycle', lifecycle(m))}
    ${tiles([tile('Policy status', esc(humanize(m.k.status)), `Updated ${utc(m.k.updated_ms)}`), tile('Rules in shadow', esc(String(m.counts.shadow)), `Need ${m.need} pairs each`),
      tile('Rules active', esc(String(m.counts.active)), ''), tile('Vetoes in force', esc(String(vetoes.length)), vetoes.length ? '' : 'Central is acting on its original decisions')])}
    ${vetoes.length ? sec('Current vetoes', table({ id: 'vetoes', rows: vetoes.map((v) => (typeof v === 'object' ? v : { rule: String(v) })), cols: [{ key: 'rule', label: 'Rule' }, { key: 'coin', label: 'Asset' }, { key: 'reason', label: 'Reason' }] })) : ''}
    ${sec('Measured effect so far', tiles([tile('Veto benefit', pnlSpan(ctx.api.learning?.data?.evaluation?.learning?.knowledge), `${fmtInt(ctx.api.learning?.data?.evaluation?.learning?.vetoes)} clean counterfactuals`),
      tile('Trades prevented', na(ABSENT.notPublished), ''), tile('Missed profits / avoided losses', na(ABSENT.notPublished), 'Reported only as the net veto benefit')]))}`;
}
