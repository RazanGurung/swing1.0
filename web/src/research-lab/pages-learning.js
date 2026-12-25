// Learning and improvement pages. Only recorded events appear; nothing is generated to look busy.
import {
  esc, na, ABSENT, tile, tiles, sec, note, warn, info, empty, pill, table, progress, staleNote, stateGate, pnlSpan, prob, num, utc, isoOf,
} from './ui-kit.js';
import { humanize, isNum, fmtInt, NA } from './format.js';
import { REQUIRED, whyWaiting } from './hypengine.js';
import { inputForecasts, latestWeights } from './pages-central.js';
import { nameOf } from './pages-paper.js';

const link = (page, id, label) => `<a href="#" data-rl-go="${esc(page)}" ${id ? `data-rl-id="${esc(id)}"` : ''}>${esc(label)}</a>`;
const ENGINE = 'Awaiting model improvement engine';

// ------------------------------------------------------------------ hypothesis improvement

export function hypothesisImprovement(ctx) {
  const resp = ctx.api.hyp;
  const gate = stateGate(resp, 'hypothesis research data');
  if (gate) return gate;
  const p = resp.data.progress;
  if (!p?.items) return empty('No independent hypothesis study is published');
  const items = Object.entries(p.items).map(([id, v]) => ({ id, ...v }));
  const studies = items.filter((x) => x.history);
  const corrected = items.filter((x) => x.correction);
  const completed = items.filter((x) => x.validation);
  const rows = studies.map((x) => ({ ...x, delta: x.history.delta, early: x.history.early?.delta, late: x.history.late?.delta,
    consistent: isNum(x.history.early?.delta) && isNum(x.history.late?.delta) ? Math.sign(x.history.early.delta) === Math.sign(x.history.late.delta) : null }));
  return `${staleNote(resp)}
    ${tiles([tile('Independent studies', esc(String(p.tests)), 'Distinct historical-and-forward tests'), tile('Hypotheses linked to a study', esc(String(p.links)), 'Several claims can share one measurement'),
      tile('Automatic corrections', esc(String(p.corrected)), 'Derived test replaced the original claim’s ambiguous control'), tile('Forward observations', esc(fmtInt(p.observations)), 'Eligible since the studies started'),
      tile('Completed validations', esc(String(completed.length)), completed.length ? '' : 'No study has finished its two cohorts')])}
    ${info('Improvement here means the research process getting stricter and more complete, not claims being proven. No hypothesis has been validated until its forward cohorts finish and the corrected-alpha test passes.')}
    ${sec('Historical backtest results (exploratory)', table({ id: 'hbt', rows, emptyText: 'No backtests published.', cols: [
      { key: 'id', label: 'Hypothesis', fmt: (r) => link('hypotheses', r.id, r.id) }, { key: 'test', label: 'Study' },
      { key: 'spec', label: 'Test', fmt: (r) => esc(`${r.spec.coin} ${r.spec.direction} · ${r.spec.hours}h · ${humanize(r.spec.metric)}`) },
      { key: 'events', label: 'Triggers', num: true, fmt: (r) => esc(String(r.history.events)), sort: (r) => r.history.events }, { key: 'controls', label: 'Controls', num: true, fmt: (r) => esc(String(r.history.controls)), sort: (r) => r.history.controls },
      { key: 'delta', label: 'Effect (pp)', num: true, fmt: (r) => esc(isNum(r.delta) ? `${r.delta > 0 ? '+' : '−'}${Math.abs(r.delta).toFixed(2)}` : NA), sort: (r) => r.delta },
      { key: 'early', label: 'First half', num: true, fmt: (r) => esc(isNum(r.early) ? r.early.toFixed(2) : NA) }, { key: 'late', label: 'Second half', num: true, fmt: (r) => esc(isNum(r.late) ? r.late.toFixed(2) : NA) },
      { key: 'consistent', label: 'Halves agree', fmt: (r) => (r.consistent == null ? na(ABSENT.insufficient) : pill(r.consistent ? 'Same sign' : 'Opposite signs', r.consistent ? 'neutral' : 'warn')), sort: (r) => (r.consistent ? 1 : 0) },
      { key: 'period', label: 'Period (UTC)', fmt: (r) => esc(`${r.history.first.slice(0, 10)} → ${r.history.end.slice(0, 10)}`) }] }),
      'Effect = triggered minus control, in percentage points, before costs. Historical results are exploratory and never change trading decisions. Each study replays one reusable archive (SHA-256 recorded in the study).')}
    ${sec('Forward validation progress', studies.length ? studies.map((x) => `<div class="rl-prog-block"><strong>${esc(x.id)}</strong> <span class="rl-dim">${esc(x.test)} · ${esc(humanize(x.state))}</span>
      ${progress(x.forward.events, REQUIRED.events, 'Qualifying events')}${progress(x.forward.controls, REQUIRED.controls, 'Baseline observations')}
      <div class="rl-note">${esc(whyWaiting({ id: x.id }, x) || 'Progressing.')}</div></div>`).join('') : empty('No forward validation is running'),
      `The independent protocol needs ${REQUIRED.events} qualifying events and ${REQUIRED.controls} controls in two disjoint cohorts. Event frequency is unknown, so no completion date is given.`)}
    ${sec('Automatic corrections', corrected.length ? table({ id: 'corr', rows: corrected, cols: [{ key: 'id', label: 'Hypothesis', fmt: (r) => link('hypotheses', r.id, r.id) }, { key: 'test', label: 'Study' },
      { key: 'correction', label: 'Correction and why' }, { key: 'outcome', label: 'Did it improve the result?', fmt: () => na(ABSENT.engine || ENGINE, 'No before/after evaluation of corrections is recorded') }] }) : empty('No corrections recorded'))}`;
}

// ------------------------------------------------------------------ model comparison

export function modelComparison(ctx) {
  const learning = ctx.api.learning;
  const gate = stateGate(learning, 'model comparison data');
  if (gate) return gate;
  const ml = learning.data?.ml?.items || [];
  const an = (learning.data?.analytical?.items || []).filter((x) => !x.id.startsWith('transition'));
  const tr = (learning.data?.analytical?.items || []).filter((x) => x.id.startsWith('transition'));
  const rowOf = (family, label, o, p, version, frozenP) => ({ family, label, n: o?.n ?? 0, brier: o?.brier, gain: o?.gain, freq: o?.frequency, p, version, frozenP });
  const targets = ['BTC', 'ETH'].map((coin) => {
    const rows = [
      ...ml.filter((x) => x.asset === coin).map((x) => rowOf('Machine learning', humanize(x.model), x.overall, x.last_p, x.v, x.last_f)),
      ...an.filter((x) => x.id.endsWith(coin)).map((x) => rowOf('Market structure', humanize(x.id.slice(0, -4)), x.overall, x.p, x.version, x.frozen)),
    ];
    return { coin, rows };
  });
  const tbl = (coin, rows) => table({ id: `cmp-${coin}`, rows, emptyText: 'No models.', cols: [
    { key: 'family', label: 'Family' }, { key: 'label', label: 'Model' }, { key: 'version', label: 'Version', num: true },
    { key: 'p', label: 'Latest P(up)', num: true, fmt: (r) => esc(prob(r.p)) }, { key: 'n', label: 'Scored', num: true },
    { key: 'brier', label: 'Brier ↓', num: true, fmt: (r) => (r.n > 0 && isNum(r.brier) ? esc(num(r.brier, 5)) : na(ABSENT.insufficient, 'No scored forecasts')), sort: (r) => r.brier },
    { key: 'gain', label: 'Gain vs v1', num: true, fmt: (r) => (r.n > 0 && isNum(r.gain) ? esc(num(r.gain, 5)) : '—'), sort: (r) => r.gain },
    { key: 'freq', label: 'Gain vs frequency', num: true, fmt: (r) => (r.n > 0 && isNum(r.freq) ? esc(num(r.freq, 5)) : '—'), sort: (r) => r.freq }] });
  return `${staleNote(learning)}
    ${info('Only forecasts of the same target are compared here: the probability that the next eight-hour return is positive. Trend-state transitions, volatility forecasts and historical studies predict different things and are shown separately.')}
    ${targets.map((t) => sec(`${t.coin} — probability of a positive eight-hour return`, tbl(t.coin, t.rows),
      'Brier: mean squared error of the probability (lower is better, 0.25 = coin flip). Gains compare with the same model’s frozen version 1 and with the frequency benchmark on identical observations. A dash means nothing has been scored.')).join('')}
    ${sec('Trend-state transition (a different target)', table({ id: 'trans', rows: tr, emptyText: 'No transition models.', cols: [
      { key: 'id', label: 'Model', fmt: (r) => esc(`${humanize(r.id.slice(0, -4))} ${r.id.slice(-3)}`) }, { key: 'version', label: 'Version', num: true }, { key: 'p', label: 'P(trend state changes)', num: true, fmt: (r) => esc(prob(r.p)) },
      { key: 'n', label: 'Scored', num: true, fmt: (r) => esc(String(r.overall?.n ?? 0)) }] }),
      'This is the probability that the trend state differs after eight hours. It carries no bullish or bearish direction and has no simulated P&L.')}
    ${sec('Volatility and distribution models', note('The volatility horizon, regime and statistical-response models are scored with QLIKE and CRPS on retrospective data; they are not comparable with probability scores. See Model Registry and Analytical Improvement.'))}`;
}

// ------------------------------------------------------------------ learning history

export function buildTimeline(ctx) {
  const ev = [];
  const L = ctx.api.learning?.data || {};
  const P = ctx.api.portfolios?.data || {};
  const C = ctx.api.central?.data || {};
  for (const w of L.evaluation?.learning?.weights || []) {
    ev.push({ at: new Date(w.t).toISOString(), type: 'weight_changed', comp: 'Central Intelligence', asset: w.coin, model: w.model, text: w.model === 'Initial weights' ? `Initial equal weights set (${w.samples} outcomes)` : `Largest weight shift: ${humanize(w.model)} ${w.delta >= 0 ? '+' : '−'}${Math.abs(w.delta).toFixed(2)} pp (${w.samples} outcomes)`, go: ['contributions'] });
  }
  for (const v of L.ml?.versions || []) {
    ev.push({ at: new Date(v.created).toISOString(), type: v.v > 1 ? 'model_retrained' : 'model_fitted', comp: 'ML engine', asset: v.asset, model: 'directional ML', text: `${v.asset} version ${v.v} fitted (${v.reason}); selected: ${v.selected}${v.flags?.length ? `; warnings: ${v.flags.join(', ')}` : ''}`, go: ['mlengine'] });
  }
  for (const it of L.analytical?.items || []) {
    if (it.created) ev.push({ at: new Date(it.created).toISOString(), type: it.version > 1 ? 'model_retrained' : 'model_fitted', comp: 'Structure engine', asset: it.id.slice(-3), model: it.id, text: `${humanize(it.id.slice(0, -4))} ${it.id.slice(-3)} version ${it.version} fitted; selected: ${it.selected}`, go: ['analytical', `struct-${it.id.slice(0, -4).replaceAll('_', '-').replace('structure', 'market-structure')}-${it.id.slice(-3).toLowerCase()}`] });
  }
  for (const t of P.closed_trades || []) {
    ev.push({ at: isoOf(t.target_utc), type: 'trade_closed', comp: 'Paper trading', asset: t.coin, model: t.model, text: `${nameOf(t.model)} ${t.coin} closed at ${t.leverage_x}×: net ${t.pnl >= 0 ? '+' : '−'}$${Math.abs(t.pnl).toFixed(2)} (${humanize(t.status)})`, go: ['pt_trades'] });
  }
  for (const t of P.abstentions || []) {
    ev.push({ at: isoOf(t.target_utc), type: 'trade_abstained', comp: 'Paper trading', asset: t.coin, model: t.model, text: `${nameOf(t.model)} ${t.coin} abstained: ${humanize(t.status)} (P up ${(t.probability_up * 100).toFixed(1)}%)`, go: ['pt_trades'] });
  }
  for (const f of P.funding_history || []) {
    ev.push({ at: isoOf(f.utc), type: 'funding_settled', comp: 'Paper feed', asset: f.coin, model: f.model, text: `${nameOf(f.model)} ${f.coin} funding ${f.usd >= 0 ? '+' : '−'}$${Math.abs(f.usd).toFixed(5)} (${f.method})`, go: ['pt_trades'] });
  }
  for (const d of C.decisions || []) {
    ev.push({ at: isoOf(d.target), type: 'central_decision', comp: 'Central Intelligence', asset: d.coin, model: 'Central', text: `Decision for the ${d.target.slice(11, 16)} UTC slot: ${d.decision} (P up ${(d.up * 100).toFixed(1)}%)`, go: ['central_decisions'] });
  }
  for (const r of C.knowledge?.rules || []) {
    ev.push({ at: new Date(C.knowledge.updated_ms).toISOString(), type: 'knowledge_registered', comp: 'Knowledge engine', asset: '', model: r.test, text: `${r.test} is ${r.state} (${r.shadow}/${r.needed} pairs)`, go: ['knowledge'] });
  }
  for (const h of ctx.api.hypotheses?.items || []) {
    ev.push({ at: h.created_at, type: 'hypothesis_generated', comp: 'Hypothesis engine', asset: '', model: h.originating_model || '', text: `${h.id} generated: ${h.title}`, go: ['hypotheses', h.id] });
  }
  for (const [id, p] of Object.entries(ctx.api.hyp?.data?.progress?.items || {})) {
    if (p.correction && p.started) ev.push({ at: p.started, type: 'hypothesis_corrected', comp: 'Hypothesis engine', asset: '', model: '', text: `${id} corrected: ${p.correction}`, go: ['hypotheses', id] });
  }
  for (const m of ctx.api.models?.items || []) {
    if (m.lifecycle === 'rejected' && m.last_evaluation_at) ev.push({ at: m.last_evaluation_at, type: 'model_rejected', comp: 'Model registry', asset: (m.assets || []).join('/'), model: m.id, text: `${m.name} rejected at evaluation`, go: ['analytical', m.id] });
  }
  return ev.filter((e) => e.at && Number.isFinite(Date.parse(e.at))).sort((a, b) => Date.parse(b.at) - Date.parse(a.at));
}

const TYPE_LABEL = {
  hypothesis_generated: 'Hypothesis generated', hypothesis_corrected: 'Hypothesis corrected', model_fitted: 'Model fitted', model_retrained: 'Model retrained', model_rejected: 'Model rejected',
  weight_changed: 'Weight changed', central_decision: 'Central decision', trade_closed: 'Trade closed', trade_abstained: 'Abstained', funding_settled: 'Funding settled', knowledge_registered: 'Knowledge',
};

export function learningHistory(ctx) {
  const all = buildTimeline(ctx);
  const f = ctx.ui.historyFilter || '';
  const shown = (f ? all.filter((e) => e.type === f) : all).slice(0, 300);
  const types = [...new Set(all.map((e) => e.type))];
  const chips = `<div class="rl-chips" role="group" aria-label="Event type"><button type="button" class="rl-chipbtn ${f ? '' : 'active'}" data-rl-hfilter="">All (${all.length})</button>${types.map((t) => `<button type="button" class="rl-chipbtn ${f === t ? 'active' : ''}" data-rl-hfilter="${esc(t)}">${esc(TYPE_LABEL[t] || humanize(t))} (${all.filter((e) => e.type === t).length})</button>`).join('')}</div>`;
  const rows = shown.map((e) => `<div class="rl-event"><span class="rl-event-time">${esc(utc(e.at))}</span><span class="rl-event-type">${esc(TYPE_LABEL[e.type] || humanize(e.type))}</span>
    <span class="rl-event-comp">${esc(e.comp)}${e.asset ? ` · ${esc(e.asset)}` : ''}</span><span class="rl-event-msg">${esc(e.text)}</span>${e.go ? link(e.go[0], e.go[1], 'Open →') : ''}</div>`).join('');
  return `${info('Every entry below is a recorded event from a published source. Nothing is simulated to show activity. Prediction scoring, mistake detection and performance-change events will appear when outcomes mature; none has yet.')}
    ${chips}${rows ? `<div class="rl-events">${rows}</div>` : empty('No recorded events match')}
    ${all.length > shown.length ? note(`Showing the newest ${shown.length} of ${all.length} events.`) : ''}`;
}

// ------------------------------------------------------------------ mistakes

export function mistakeAnalysis(ctx) {
  const learning = ctx.api.learning;
  const gate = stateGate(learning, 'mistake data');
  if (gate) return gate;
  const m = learning.data?.evaluation?.mistakes || [];
  const ml = learning.data?.ml?.items || [];
  const an = learning.data?.analytical?.items || [];
  const rows = [
    ...m.map((x) => ({ src: 'Central input', coin: x.coin, model: x.model, errors: x.errors, repeat: x.repeat })),
    ...ml.map((x) => ({ src: 'ML variant', coin: x.asset, model: x.model, errors: x.overall?.followups ?? 0, repeat: x.overall?.repeat ?? 0 })),
    ...an.map((x) => ({ src: 'Structure model', coin: x.id.slice(-3), model: x.id.slice(0, -4), errors: x.overall?.followups ?? 0, repeat: x.overall?.repeat ?? 0 })),
  ];
  const totalErr = rows.reduce((a, r) => a + (r.errors || 0), 0);
  const rejected = (ctx.api.improvement?.data?.decisions || []).filter((d) => /reject|retain|no_candidate/i.test(d.decision));
  const stages = ['Original model', 'Failure detected', 'Failure analysis', 'Possible root cause', 'Proposed correction', 'Challenger version created', 'Historical backtest', 'Independent validation', 'Shadow testing', 'Promotion or rejection'];
  return `${staleNote(learning)}
    ${tiles([tile('Scored errors with follow-up', esc(fmtInt(totalErr)), 'Wrong direction followed by another forecast'), tile('Rejected / retained-baseline decisions', esc(String(rejected.length)), 'From the model registry'),
      tile('Failure analyses recorded', na(ENGINE), 'No analysis engine exists yet')])}
    ${sec('Repeated direction errors', table({ id: 'rep', rows, emptyText: 'No data.', cols: [{ key: 'src', label: 'Source' }, { key: 'coin', label: 'Asset' }, { key: 'model', label: 'Model', fmt: (r) => esc(humanize(r.model)) },
      { key: 'errors', label: 'Errors with a follow-up', num: true }, { key: 'repeat', label: 'Repeated', num: true },
      { key: 'rate', label: 'Repeat %', num: true, fmt: (r) => (r.errors ? esc(`${((100 * r.repeat) / r.errors).toFixed(1)}%`) : na(ABSENT.insufficient)), sort: (r) => (r.errors ? r.repeat / r.errors : null) }] }),
      'A repeat is another wrong direction on the next adjacent forecast. Overlapping eight-hour windows can share one market move, so this is descriptive.')}
    ${sec('Rejected model development timelines', rejected.length ? rejected.map((r) => `<details class="rl-fold"><summary>${link('analytical', r.model_id, r.name)} · ${esc(r.version)} · ${esc(humanize(r.decision))} · ${esc(utc(r.at))}</summary>
      <ol class="rl-devline">${stages.map((s, i) => `<li class="${i < 2 ? 'rl-done' : 'rl-wait'}"><span>${esc(s)}</span> ${i === 0 ? esc(`${r.name} ${r.version}`) : i === 1 ? esc((r.reasons || [])[0] || 'Rejected against its baseline') : na(ENGINE)}</li>`).join('')}</ol></details>`).join('') : empty('No rejected models recorded'),
      'Only the first two stages are recorded facts. The remaining stages await the Autonomous Model Improvement Engine, which has not been implemented; no challenger versions, causes or corrections are invented here.')}`;
}
