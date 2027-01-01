// Market Regime Intelligence pages. SHADOW RESEARCH ONLY / NO ACTIVE TRADING INFLUENCE: nothing here changes Central Intelligence, an order, a leverage or a position.
// Everything comes from the regime engine's published snapshots. Absent evidence is shown as such, never as zero. Historical reconstruction,
// prospective classification and independently validated improvement are always labelled apart; confidence is an uncalibrated margin, not a probability.
import {
  esc, na, ABSENT, tile, tiles, sec, note, info, warn, empty, pill, table, staleNote, stateGate, utc,
} from './ui-kit.js';
import { humanize, isNum, fmtInt, NA } from './format.js';

const SCOPE = 'SHADOW RESEARCH ONLY / NO ACTIVE TRADING INFLUENCE. Regime labels describe the market; they do not alter any order, leverage, position or Central decision, and this dashboard has no control that could.';
const banner = () => `<div class="rl-warnbox rl-sealed" role="note"><strong>SHADOW RESEARCH ONLY</strong> — ${esc(SCOPE)}</div>`;
const STATUS_TONE = {
  VALIDATED_IMPROVEMENT: 'good', IMPROVING: 'active', COLLECTING_EVIDENCE: 'active', INSUFFICIENT_EVIDENCE: 'neutral', INCONCLUSIVE: 'neutral',
  NO_MEASURABLE_IMPROVEMENT: 'warn', DETERIORATING: 'bad', REJECTED: 'bad',
};
const REGIME_COLOR = {
  bullish: '#2f9e6e', bearish: '#c4493d', sideways: '#8a93a6', unknown: '#3a4152',
};
const regimeColor = (r) => REGIME_COLOR[String(r || 'unknown').split('_')[0]] || REGIME_COLOR.unknown;
const regimeName = (r) => (r ? humanize(String(r).replace(/_/g, ' ')) : NA);
const regimeChip = (r) => (r ? `<span class="rl-pill" style="border-color:${regimeColor(r)}"><span aria-hidden="true" style="display:inline-block;width:.6em;height:.6em;border-radius:50%;background:${regimeColor(r)};margin-right:.4em"></span>${esc(regimeName(r))}</span>` : na(ABSENT.awaiting));
const when = (ms) => (isNum(ms) ? esc(utc(ms)) : esc(NA));
const n4 = (v, d = 3) => (isNum(v) ? esc(v.toFixed(d)) : na(ABSENT.unavailable));
const pc = (v, d = 1) => (isNum(v) ? esc(`${(v * 100).toFixed(d)}%`) : na(ABSENT.unavailable));
const cnt = (v) => (isNum(v) ? esc(fmtInt(v)) : esc(NA));
const usd = (v) => (isNum(v) ? esc(`${v < 0 ? '−' : ''}$${Math.abs(v).toFixed(2)}`) : na(ABSENT.unavailable));
const provPill = (p) => (p === 'PROSPECTIVE' || p === 'P' ? pill('Prospective', 'active', 'Classified in real time, before the outcome was known')
  : pill('Historical reconstruction', 'neutral', 'Computed after the fact; never counted as prospective evidence'));
const statusPill = (s) => pill(humanize(String(s || 'INSUFFICIENT_EVIDENCE').toLowerCase()), STATUS_TONE[s] || 'neutral');
const ASSETS = ['BTC', 'ETH'];
const assetSec = (a, body) => `<div class="rl-sec-title rl-spaced">${esc(a)}</div>${body}`;

// ------------------------------------------------------------------ 1. overview

export function mrOverview(ctx) {
  const resp = ctx.api.rgSummary;
  const g = stateGate(resp, 'market regime summary');
  if (g) return g;
  const s = resp.data;
  const cur = ctx.api.rgCurrent?.data?.assets || {};
  const st = s.conclusion || {};
  const ev = s.evidence_classes || {};
  const assets = ASSETS.map((a) => {
    const c = cur[a] || s.current?.[a];
    if (!c || c.available === false) return sec(a, empty('Not classified yet', c?.reason || 'The engine has not stored a classification for this asset.'));
    const sec2 = c.secondary || {};
    const fc = c.transition_forecasts || {};
    return sec(a, `<div class="rl-facts">
      <div><span class="rl-dim">Confirmed regime</span> ${regimeChip(c.confirmed_regime)} ${c.stale ? pill('Stale', 'warn') : ''}</div>
      <div><span class="rl-dim">Raw (unconfirmed) label</span> ${regimeChip(c.raw_regime)}</div>
      <div><span class="rl-dim">Confidence</span> ${n4(c.confidence)} <span class="rl-dim">(uncalibrated margin, not a probability)</span></div>
      <div><span class="rl-dim">Bars in regime</span> ${cnt(c.bars_in_regime)} · <span class="rl-dim">stability</span> ${n4(c.stability, 2)}</div>
      ${c.provenance ? `<div><span class="rl-dim">Evidence</span> ${provPill(c.provenance)}</div>` : ''}
      ${Object.keys(fc).length ? `<div><span class="rl-dim">Chance the regime changes within</span> ${Object.entries(fc).map(([h, v]) => `${esc(h)} bars: ${pc(v?.p_change)}`).join(' · ')}</div>` : ''}
      ${isNum(sec2.trend_strength) ? `<div><span class="rl-dim">Trend strength</span> ${n4(sec2.trend_strength, 2)}</div>` : ''}
      ${c.timestamps ? `<div><span class="rl-dim">Classification available</span> ${when(c.timestamps.classification_available_ms)}</div>` : ''}</div>`);
  }).join('');
  const x = (s.cross_asset || ctx.api.rgCurrent?.data?.cross_asset) || {};
  return `${staleNote(resp, 'Regime data')}${banner()}
    ${info(st.reason ? `${humanize(String(st.status || '').toLowerCase())}: ${st.reason}.` : 'No independent evaluation has completed yet, so no improvement is claimed.')}
    ${tiles([
    tile('Evaluation status', statusPill(st.status), `${(st.prospective_weeks ?? 0).toFixed ? Number(st.prospective_weeks ?? 0).toFixed(1) : st.prospective_weeks} of ${st.required_weeks ?? 16} prospective weeks`),
    tile('Prospective labels', cnt(ev.PROSPECTIVE), 'Classified in real time', ev.PROSPECTIVE ? 'active' : 'neutral'),
    tile('Reconstructed labels', cnt(ev.HISTORICAL_RECONSTRUCTION), 'Computed after the fact; never confirmation'),
    tile('Validated reviews', cnt(ev.INDEPENDENTLY_VALIDATED), 'Frozen independent reviews that passed'),
    tile('Algorithm', esc(String(s.engine?.algorithm || NA).split('@')[0]), s.engine?.taxonomy ? `Taxonomy ${s.engine.taxonomy}` : '')])}
    ${assets}
    ${sec('Cross-asset context', isNum(x.correlation) ? `<div class="rl-facts"><div><span class="rl-dim">BTC–ETH return correlation</span> ${n4(x.correlation, 2)}</div><div><span class="rl-dim">Regime alignment</span> ${esc(humanize(String(x.alignment ?? 'unknown')))}</div></div>` : empty('Not computed yet', x.reason || ''))}
    ${note(s.note || '')}`;
}

// ------------------------------------------------------------------ 2. timeline

function timelineSvg(points) {
  const pts = points.filter((p) => isNum(p.close));
  if (pts.length < 2) return empty('No price history to chart yet');
  const W = 900;
  const H = 180;
  const lo = Math.min(...pts.map((p) => p.close));
  const hi = Math.max(...pts.map((p) => p.close));
  const span = hi - lo || 1;
  const x = (i) => (i / (points.length - 1)) * W;
  const y = (v) => H - 8 - ((v - lo) / span) * (H - 16);
  let bands = '';
  let start = 0;
  for (let i = 1; i <= points.length; i += 1) {
    if (i === points.length || points[i].regime !== points[start].regime) {
      const x0 = x(start);
      const x1 = i === points.length ? W : x(i);
      bands += `<rect x="${x0.toFixed(1)}" y="0" width="${Math.max(1, x1 - x0).toFixed(1)}" height="${H}" fill="${regimeColor(points[start].regime)}" opacity="0.22"><title>${esc(regimeName(points[start].regime))}</title></rect>`;
      start = i;
    }
  }
  const line = points.map((p, i) => (isNum(p.close) ? `${x(i).toFixed(1)},${y(p.close).toFixed(1)}` : null)).filter(Boolean).join(' ');
  return `<svg class="rl-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Price with regime periods shaded" preserveAspectRatio="none" style="width:100%;height:12rem">${bands}<polyline points="${line}" fill="none" stroke="currentColor" stroke-width="1.6" vector-effect="non-scaling-stroke"/></svg>`;
}

export function mrTimeline(ctx) {
  const resp = ctx.api.rgTimeline;
  const g = stateGate(resp, 'regime timeline');
  if (g) return g;
  const d = resp.data;
  const legend = ['bullish', 'bearish', 'sideways', 'unknown'].map((r) => `<span class="rl-pill" style="border-color:${regimeColor(r)}">${esc(humanize(r))}</span>`).join(' ');
  const blocks = ASSETS.map((a) => {
    const t = d.assets?.[a];
    if (!t || !(t.points || []).length) return sec(a, empty('No classifications yet'));
    const pr = t.points.filter((p) => p.prov === 'P').length;
    return sec(`${a} — last ${t.points.length} four-hour bars`, `${timelineSvg(t.points)}
      <div class="rl-note">${esc(String(pr))} prospective · ${esc(String(t.points.length - pr))} historical reconstruction in this window. Shading is the confirmed regime; the line is the close price.</div>
      ${table({ id: `mr-tr-${a}`, rows: [...t.transitions].reverse(), emptyText: 'No confirmed transition in this window.', cols: [
    { key: 't', label: 'Confirmed (UTC)', fmt: (r) => when(r.t), sort: (r) => r.t },
    { key: 'frm', label: 'From', fmt: (r) => regimeChip(r.frm) }, { key: 'to', label: 'To', fmt: (r) => regimeChip(r.to) },
    { key: 'kinds', label: 'Kind', fmt: (r) => esc((r.kinds || []).map((k) => humanize(String(k).toLowerCase())).join(', ') || NA) },
    { key: 'delay_bars', label: 'Detection delay (bars)', num: true, fmt: (r) => cnt(r.delay_bars) },
    { key: 'prov', label: 'Evidence', fmt: (r) => provPill(r.prov) }] })}`);
  }).join('');
  return `${staleNote(resp, 'Regime data')}${banner()}
    ${info('Every label shown was computed from information available when its candle closed and was observed. Historical reconstruction is marked and never counted as prospective evidence.')}
    <div class="rl-facts">${legend}</div>${blocks}${note(d.price_note || '')}`;
}

// ------------------------------------------------------------------ 3. transitions

const heat = (p) => (isNum(p) ? `background:rgba(80,140,220,${(0.08 + 0.55 * p).toFixed(2)})` : '');

export function mrTransitions(ctx) {
  const resp = ctx.api.rgTransitions;
  const g = stateGate(resp, 'transition intelligence');
  if (g) return g;
  const d = resp.data;
  const fcast = ctx.api.rgForecasts?.data;
  const blocks = ASSETS.map((a) => {
    const m = d.matrix?.[a] || {};
    const dur = d.durations?.[a] || {};
    const cal = d.calibration?.[a];
    const rows = Object.entries(m);
    const matrix = rows.length ? table({ id: `mr-m-${a}`, rows: rows.map(([f, v]) => ({ f, n: v.n, next: v.next })), cols: [
      { key: 'f', label: 'Leaving regime', fmt: (r) => regimeChip(r.f) }, { key: 'n', label: 'Transitions', num: true, fmt: (r) => cnt(r.n) },
      { key: 'next', label: 'What came next', fmt: (r) => Object.entries(r.next).map(([k, v]) => `<span style="${heat(v.probability)};padding:0 .35em;border-radius:3px">${esc(regimeName(k))} ${pc(v.probability, 0)} <span class="rl-dim">(${esc(String(v.count))})</span></span>`).join(' ') }] }) : empty('No completed transition yet');
    const durTable = Object.keys(dur).length ? table({ id: `mr-d-${a}`, rows: Object.entries(dur).map(([k, v]) => ({ k, ...v })), cols: [
      { key: 'k', label: 'Regime', fmt: (r) => regimeChip(r.k) }, { key: 'n', label: 'Completed episodes', num: true, fmt: (r) => cnt(r.n) },
      { key: 'median', label: 'Median (bars)', num: true, fmt: (r) => cnt(r.median) }, { key: 'p25', label: 'p25', num: true, fmt: (r) => cnt(r.p25) },
      { key: 'p75', label: 'p75', num: true, fmt: (r) => cnt(r.p75) }, { key: 'max', label: 'Longest', num: true, fmt: (r) => cnt(r.max) }] }) : empty('No completed episode yet');
    const calBlock = cal ? `<div class="rl-facts"><div><span class="rl-dim">Resolved forecasts</span> ${cnt(cal.n)}</div><div><span class="rl-dim">Brier</span> ${n4(cal.brier)} <span class="rl-dim">vs causal base rate</span> ${n4(cal.brier_reference)}</div>
      <div><span class="rl-dim">Brier skill</span> ${n4(cal.brier_skill)} ${isNum(cal.brier_skill) && cal.brier_skill <= 0 ? pill('No better than the base rate', 'warn') : ''}</div><div><span class="rl-dim">Log loss</span> ${n4(cal.log_loss)}</div></div>
      ${table({ id: `mr-cal-${a}`, rows: cal.reliability || [], emptyText: 'No reliability bins.', cols: [
    { key: 'bin', label: 'Forecast range', fmt: (r) => esc(`${(r.bin[0] * 100).toFixed(0)}–${(r.bin[1] * 100).toFixed(0)}%`) }, { key: 'n', label: 'Forecasts', num: true, fmt: (r) => cnt(r.n) },
    { key: 'mean_forecast', label: 'Mean forecast', num: true, fmt: (r) => pc(r.mean_forecast) }, { key: 'observed', label: 'Observed change rate', num: true, fmt: (r) => pc(r.observed) }] })}`
      : empty('No resolved forecast yet', 'A forecast resolves only after its horizon has passed.');
    const latest = fcast?.latest?.[a];
    return assetSec(a, `${sec('Next-regime probabilities', matrix)}${sec('How long each regime lasts', durTable)}
      ${sec('Latest transition forecast', latest && Object.keys(latest).length ? `<div class="rl-facts">${Object.entries(latest).map(([h, v]) => `<div><span class="rl-dim">Within ${esc(h)} bars</span> ${pc(v.p_change)} <span class="rl-dim">(${esc(humanize(String(v.method || '')))}, ${esc(String(v.n_durations ?? NA))} past durations)</span></div>`).join('')}</div>` : empty('No forecast issued yet'),
    'Forecasts are stored before their outcome is known.')}
      ${sec('Forecast calibration', calBlock)}`);
  }).join('');
  return `${staleNote(resp, 'Regime data')}${banner()}${info('A false transition is a confirmed change that reverted within a few bars. Probabilities come only from episodes completed before each forecast.')}${blocks}${note(d.note || '')}`;
}

// ------------------------------------------------------------------ 4. model performance by regime

const REGIMES = ['bullish_low', 'bullish_normal', 'bullish_high', 'sideways_low', 'sideways_normal', 'sideways_high', 'bearish_low', 'bearish_normal', 'bearish_high'];
const cell = (c) => {
  if (!c || !isNum(c.skill_vs_coin)) return `<td class="n" title="${esc(c ? `n=${c.n} — below the minimum sample` : 'No observation')}">${na(c ? ABSENT.insufficient : ABSENT.awaiting)}${c ? ` <span class="rl-dim">n=${esc(String(c.n))}</span>` : ''}</td>`;
  const tone = c.skill_vs_coin > 0 ? 'rgba(47,158,110,.25)' : 'rgba(196,73,61,.25)';
  return `<td class="n" style="background:${tone}" title="${esc(`CI [${isNum(c.ci_low) ? c.ci_low.toFixed(4) : NA}, ${isNum(c.ci_high) ? c.ci_high.toFixed(4) : NA}]`)}">${esc(c.skill_vs_coin.toFixed(4))} <span class="rl-dim">n=${esc(String(c.n))}</span></td>`;
};

export function mrModels(ctx) {
  const resp = ctx.api.rgModels;
  const g = stateGate(resp, 'model performance by regime');
  if (g) return g;
  const rows = resp.data.models_by_regime?.rows || [];
  const unl = resp.data.models_by_regime?.unlabelled;
  if (!rows.length) {
    return `${staleNote(resp, 'Regime data')}${banner()}${empty('No settled model observation could be joined to a regime label yet', 'The weighting engine has not recorded settled member forecasts, or none fall inside a labelled period.')}${note(resp.data.note || '')}`;
  }
  const models = [...new Set(rows.map((r) => r.model))].sort();
  const by = new Map(rows.map((r) => [`${r.asset}|${r.model}|${r.regime}`, r]));
  const blocks = ASSETS.map((a) => {
    const ms = models.filter((m) => rows.some((r) => r.asset === a && r.model === m));
    if (!ms.length) return assetSec(a, empty('No observation'));
    const head = `<tr><th>Model</th>${REGIMES.map((r) => `<th>${esc(regimeName(r))}</th>`).join('')}</tr>`;
    const body = ms.map((m) => `<tr><td>${esc(m)}</td>${REGIMES.map((r) => cell(by.get(`${a}|${m}|${r}`))).join('')}</tr>`).join('');
    return assetSec(a, `<div class="rl-table-wrap"><table class="rl-table" data-rl-table="mr-models-${esc(a)}"><thead>${head}</thead><tbody>${body}</tbody></table></div>`);
  }).join('');
  return `${staleNote(resp, 'Regime data')}${banner()}
    ${info('Cells show Brier skill against a 50/50 forecast (higher is better). A cell with too few observations is unavailable, not zero. All rows here are historical reconstruction, never confirmation.')}
    ${blocks}${isNum(unl) ? note(`${fmtInt(unl)} observations had no regime label available at the time and were excluded.`) : ''}${note(resp.data.note || '')}`;
}

// ------------------------------------------------------------------ 5. integration

const stageCell = (v, yes = 'Yes', no = 'No') => (v === true ? pill(yes, 'active') : v === false ? pill(no, 'neutral') : na(ABSENT.awaiting, 'Not reported by the consumer'));

export function mrIntegration(ctx) {
  const resp = ctx.api.rgIntegrations;
  const g = stateGate(resp, 'engine integration');
  if (g) return g;
  const e = resp.data.engines || {};
  const rows = Object.entries(e).map(([k, v]) => ({ k, ...v }));
  return `${staleNote(resp, 'Regime data')}${banner()}
    ${info('A stage is shown as reached only when the consuming engine’s own published snapshot says so. Having an adapter in code is never reported as operational, and only the consumer’s own frozen review can validate an improvement.')}
    ${table({ id: 'mr-integration', rows, emptyText: 'No consumer reported.', cols: [
    { key: 'k', label: 'Engine', fmt: (r) => esc(humanize(r.k)) },
    { key: 'adapter_implemented', label: 'Adapter implemented', fmt: (r) => stageCell(r.adapter_implemented) },
    { key: 'snapshot_available', label: 'Snapshot available', fmt: (r) => stageCell(r.snapshot_available) },
    { key: 'snapshot_consumed', label: 'Snapshot consumed', fmt: (r) => stageCell(r.snapshot_consumed) },
    { key: 'eligible_observations_recorded', label: 'Eligible observations', num: true, fmt: (r) => (isNum(r.eligible_observations_recorded) ? cnt(r.eligible_observations_recorded) : na(ABSENT.awaiting)) },
    { key: 'policy_evaluated', label: 'Policy evaluated', fmt: (r) => stageCell(r.policy_evaluated) },
    { key: 'improvement_validated', label: 'Improvement validated', fmt: (r) => stageCell(r.improvement_validated) },
    { key: 'note', label: 'Note', fmt: (r) => esc(r.note || '') }] })}
    ${note(`Contract: ${resp.data.contract || 'regime-v1'}. ${resp.data.note || ''}`)}`;
}

// ------------------------------------------------------------------ 6. risk & leverage by regime

export function mrRisk(ctx) {
  const resp = ctx.api.rgRisk;
  const g = stateGate(resp, 'risk context');
  if (g) return g;
  const d = resp.data;
  const rows = d.central_leverage_by_regime || [];
  return `${staleNote(resp, 'Regime data')}${banner()}
    ${info(`Context only: this describes what Central did and how it ended in each regime. It recommends nothing and issues no leverage. Absolute leverage ceiling: ${d.leverage_ceiling ?? 20}×.`)}
    ${tiles([tile('Leverage ceiling', esc(`${d.leverage_ceiling ?? 20}×`), 'Enforced in every layer')])}
    ${table({ id: 'mr-risk', rows, emptyText: 'No settled Central trade could be joined to a regime label yet.', cols: [
    { key: 'asset', label: 'Asset' }, { key: 'regime', label: 'Regime at entry', fmt: (r) => regimeChip(r.regime) }, { key: 'n', label: 'Trades', num: true, fmt: (r) => cnt(r.n) },
    { key: 'mean_leverage', label: 'Mean leverage', num: true, fmt: (r) => (isNum(r.mean_leverage) ? esc(`${r.mean_leverage.toFixed(1)}×`) : na(ABSENT.insufficient)) },
    { key: 'liquidation_rate', label: 'Liquidation rate', num: true, fmt: (r) => pc(r.liquidation_rate) },
    { key: 'mean_net_usd', label: 'Mean net result', num: true, fmt: (r) => usd(r.mean_net_usd) },
    { key: 'status', label: 'Status', fmt: (r) => statusPill(r.status) }] })}
    ${note(d.note || '')}`;
}

// ------------------------------------------------------------------ 7. trade execution by regime

export function mrTrades(ctx) {
  const resp = ctx.api.rgTrades;
  const g = stateGate(resp, 'trades by regime');
  if (g) return g;
  const d = resp.data.central_trades_by_regime || {};
  const ex = ctx.api.rgExecution?.data?.trades || [];
  return `${staleNote(resp, 'Regime data')}${banner()}
    ${info('Central’s own settled results, unmodified, grouped by the label that was available at entry. A cell below the minimum sample is unavailable, not zero.')}
    ${tiles([tile('Settled trades', cnt(d.n_trades), 'In the Central ledger'), tile('Without a usable label', cnt(d.unlabelled), 'Excluded; no label was available at entry')])}
    ${sec('Central results by entry regime', table({ id: 'mr-trades', rows: d.rows || [], emptyText: 'No settled trade could be joined to a regime label yet.', cols: [
    { key: 'asset', label: 'Asset' }, { key: 'regime', label: 'Regime', fmt: (r) => regimeChip(r.regime) }, { key: 'provenance', label: 'Evidence', fmt: (r) => provPill(r.provenance) },
    { key: 'n', label: 'Trades', num: true, fmt: (r) => cnt(r.n) }, { key: 'mean_net_usd', label: 'Mean net', num: true, fmt: (r) => usd(r.mean_net_usd) },
    { key: 'win_rate', label: 'Win rate', num: true, fmt: (r) => pc(r.win_rate) },
    { key: 'ci', label: 'Interval', fmt: (r) => (isNum(r.ci_low) ? esc(`[${r.ci_low.toFixed(2)}, ${r.ci_high.toFixed(2)}]`) : na(ABSENT.insufficient)) },
    { key: 'status', label: 'Status', fmt: (r) => statusPill(r.status) }] }))}
    ${sec('Regime changes during positions', table({ id: 'mr-exec', rows: ex.slice(-50).reverse(), emptyText: 'No settled position yet.', cols: [
    { key: 'asset', label: 'Asset' }, { key: 'entry_regime', label: 'At entry', fmt: (r) => regimeChip(r.entry_regime) }, { key: 'exit_regime', label: 'At exit', fmt: (r) => regimeChip(r.exit_regime) },
    { key: 'changes', label: 'Changes observed before exit', num: true, fmt: (r) => cnt((r.changes_observed_during_position || []).length) },
    { key: 'holding_hours', label: 'Held (h)', num: true, fmt: (r) => (isNum(r.holding_hours) ? esc(r.holding_hours.toFixed(1)) : esc(NA)) },
    { key: 'net_usd', label: 'Net', num: true, fmt: (r) => usd(r.net_usd) }] }), 'Only changes that were observable before the exit are listed.')}
    ${note(resp.data.note || '')}`;
}

// ------------------------------------------------------------------ 8. autonomous learning

const correctionText = (raw) => {
  try { return JSON.parse(raw)?.why || NA; } catch { return NA; }
};

export function mrLearning(ctx) {
  const resp = ctx.api.rgLearning;
  const g = stateGate(resp, 'autonomous learning');
  if (g) return g;
  const d = resp.data;
  const ex = ctx.api.rgExperiments?.data;
  const algos = d.algorithms || [];
  return `${staleNote(resp, 'Regime data')}${banner()}
    ${info('The engine records its own mistakes, proposes bounded changes, and tests them. A validated challenger is only recorded; the published algorithm never changes by itself.')}
    ${tiles([tile('Algorithms tracked', cnt(algos.length), 'Incumbent plus challengers'), tile('Mistake kinds', cnt((d.mistakes_by_kind || []).length), 'Identified so far'),
    tile('Experiments', cnt((ex?.experiments || []).length), ex ? `At most ${ex.max_active_challengers} challengers active` : '')])}
    ${sec('Mistakes identified', table({ id: 'mr-mist', rows: d.mistakes_by_kind || [], emptyText: 'No mistake recorded yet.', cols: [
    { key: 'kind', label: 'Kind', fmt: (r) => esc(humanize(String(r.kind).toLowerCase())) }, { key: 'provenance', label: 'Evidence', fmt: (r) => provPill(r.provenance) }, { key: 'n', label: 'Count', num: true, fmt: (r) => cnt(r.n) }] }))}
    ${sec('Lessons retained', table({ id: 'mr-mem', rows: d.memory || [], emptyText: 'Nothing retained yet.', cols: [
    { key: 'kind', label: 'Pattern', fmt: (r) => esc(humanize(String(r.kind || '').toLowerCase())) }, { key: 'asset', label: 'Asset' },
    { key: 'count', label: 'Times seen', num: true, fmt: (r) => cnt(r.count) },
    { key: 'proposed_correction', label: 'Proposed correction', fmt: (r) => esc(correctionText(r.proposed_correction)) },
    { key: 'disposition', label: 'Status', fmt: (r) => esc(humanize(String(r.disposition || '').toLowerCase())) }] }))}
    ${sec('Algorithms and challengers', table({ id: 'mr-alg', rows: algos, emptyText: 'No algorithm recorded.', cols: [
    { key: 'algorithm_id', label: 'Algorithm', fmt: (r) => esc(String(r.algorithm_id).split('@')[0] + (String(r.algorithm_id).includes('@') ? `@${String(r.algorithm_id).split('@')[1].slice(0, 6)}` : '')) },
    { key: 'role', label: 'Role', fmt: (r) => esc(humanize(String(r.role || '').toLowerCase())) }, { key: 'stage', label: 'Stage', fmt: (r) => esc(humanize(String(r.challenger_stage || r.stage || '').toLowerCase())) },
    { key: 'reason', label: 'Reason', fmt: (r) => esc(r.reason || '') }] }))}
    ${sec('Experiments', table({ id: 'mr-exp', rows: ex?.experiments || [], emptyText: 'No experiment has run yet.', cols: [
    { key: 'family', label: 'Family', fmt: (r) => esc(r.family || NA) }, { key: 'stage', label: 'Stage', fmt: (r) => esc(humanize(String(r.stage || '').toLowerCase())) },
    { key: 'outcome', label: 'Outcome', fmt: (r) => statusPill(r.outcome) }, { key: 'p_adjusted', label: 'Adjusted p', num: true, fmt: (r) => n4(r.p_adjusted) },
    { key: 'created_ms', label: 'Started', fmt: (r) => when(r.created_ms), sort: (r) => r.created_ms }] }), 'p-values are corrected for the number of candidates tried (Holm).')}
    ${note(d.note || '')}`;
}

// ------------------------------------------------------------------ 9. independent improvement evaluation

export function mrEvaluation(ctx) {
  const resp = ctx.api.rgEvaluation;
  const g = stateGate(resp, 'independent evaluation');
  if (g) return g;
  const d = resp.data;
  const st = d.status || {};
  const th = d.thresholds || {};
  const blocks = ASSETS.map((a) => {
    const r = d.reports?.[a]?.ALL;
    if (!r) return sec(a, empty('Not evaluated yet'));
    const vd = r.volatility_discrimination || {};
    const de = r.directional_edge || {};
    const rv = r.realized_variance_by_class || {};
    const tr = r.transitions || {};
    return sec(a, `<div class="rl-facts">
      <div><span class="rl-dim">Classified bars</span> ${cnt(r.classified_bars)} of ${cnt(r.total_bars)} · <span class="rl-dim">abstention</span> ${pc(r.abstention_rate)}</div>
      <div><span class="rl-dim">Regime switches per 100 bars</span> ${n4(r.switch_rate_per_100_bars, 1)}</div>
      <div><span class="rl-dim">Volatility discrimination</span> ${vd.status ? na(ABSENT.insufficient) : `${n4(vd.qlike_gain_mean, 5)} <span class="rl-dim">QLIKE gain, n=${esc(String(vd.n))}</span>`}</div>
      <div><span class="rl-dim">Realised variance, high vs low class</span> ${isNum(rv.ratio_high_to_low) ? esc(`${rv.ratio_high_to_low.toFixed(2)}×`) : na(ABSENT.unavailable)} <span class="rl-dim">(n ${esc(String(rv.n_high ?? NA))}/${esc(String(rv.n_low ?? NA))})</span></div>
      <div><span class="rl-dim">Directional edge</span> ${de.status ? na(ABSENT.insufficient) : `${n4(de.mean_edge, 4)} <span class="rl-dim">interval [${isNum(de.interval?.[0]) ? de.interval[0].toFixed(3) : NA}, ${isNum(de.interval?.[1]) ? de.interval[1].toFixed(3) : NA}] n=${esc(String(de.n))}</span>`}</div>
      <div><span class="rl-dim">False transitions</span> ${pc(tr.false_rate)} <span class="rl-dim">of ${esc(String(tr.resolved ?? NA))} resolved</span></div></div>`);
  }).join('');
  return `${staleNote(resp, 'Regime data')}${banner()}
    ${info(st.reason || 'No evaluation reason published.')}
    ${tiles([tile('Status', statusPill(st.status), 'Against predeclared targets'), tile('Prospective weeks', esc(isNum(st.prospective_weeks) ? st.prospective_weeks.toFixed(1) : NA), `of ${st.required_weeks ?? 16} required for validation`)])}
    ${blocks}
    ${sec('How each status is decided', table({ id: 'mr-rules', rows: Object.entries(d.rules || {}).map(([k, v]) => ({ k, v })), emptyText: 'Not published.', cols: [
    { key: 'k', label: 'Status', fmt: (r) => statusPill(r.k) }, { key: 'v', label: 'Rule', fmt: (r) => esc(String(r.v)) }] }), Object.keys(th).length ? `Predeclared thresholds: ${Object.entries(th).map(([k, v]) => `${humanize(k)} ${v}`).join(', ')}.` : '')}
    ${note('Targets are measured independently of the classifier’s own labels. Reconstruction never counts as prospective evidence, and validation requires the full prospective period.')}`;
}

// ------------------------------------------------------------------ 10. system health

export function mrHealth(ctx) {
  const resp = ctx.api.rgHealth;
  const g = stateGate(resp, 'regime engine health');
  if (g) return g;
  const d = resp.data;
  const gaps = Object.entries(d.missing_intervals || {}).flatMap(([a, l]) => (l || []).map((x) => ({ asset: a, ...x })));
  return `${staleNote(resp, 'Regime data')}${banner()}
    ${tiles([tile('Mode', esc(humanize(String(d.mode || NA))), 'Last publication'), tile('Last publication', esc(d.last_publication ? utc(d.last_publication) : NA)),
    tile('Open incidents', cnt(d.incidents_open), '', d.incidents_open ? 'warn' : 'neutral'), tile('Database', isNum(d.database?.size_mb) ? esc(`${d.database.size_mb} MB`) : esc(NA), d.database?.path_exists ? 'Present' : 'Missing')])}
    ${sec('Data sources', table({ id: 'mr-src', rows: d.sources || [], emptyText: 'No source reported.', cols: [
    { key: 'source', label: 'Source' }, { key: 'status', label: 'Status', fmt: (r) => pill(humanize(String(r.status)), r.status === 'available' ? 'active' : 'warn') },
    { key: 'detail', label: 'Detail', fmt: (r) => esc(r.detail || '') }, { key: 'latest_source_ms', label: 'Latest candle observed', fmt: (r) => when(r.latest_source_ms) }] }))}
    ${sec('Recent runs', table({ id: 'mr-runs', rows: d.runs || [], emptyText: 'No run recorded.', cols: [
    { key: 'run_id', label: 'Run', num: true }, { key: 'mode', label: 'Mode' }, { key: 'status', label: 'Status', fmt: (r) => pill(humanize(String(r.status).toLowerCase()), r.status === 'OK' ? 'active' : r.status === 'FAILED' ? 'bad' : 'neutral') },
    { key: 'started_ms', label: 'Started', fmt: (r) => when(r.started_ms), sort: (r) => r.started_ms }, { key: 'error', label: 'Error', fmt: (r) => esc(r.error || '') }] }))}
    ${sec('Missing candle intervals', gaps.length ? table({ id: 'mr-gaps', rows: gaps, cols: [{ key: 'asset', label: 'Asset' }, { key: 'after_open_ms', label: 'After candle', fmt: (r) => when(r.after_open_ms) }, { key: 'missing_bars', label: 'Missing 4h bars', num: true, fmt: (r) => cnt(r.missing_bars) }] }) : empty('No gap in the candle history'),
    'Gaps produce an explicit unknown regime; labels are never carried across them.')}
    ${sec('Resources', `<div class="rl-facts"><div><span class="rl-dim">CPUs</span> ${cnt(d.resources?.cpus)}</div><div><span class="rl-dim">Free disk</span> ${isNum(d.resources?.free_disk_mb) ? esc(`${Math.round(d.resources.free_disk_mb)} MB`) : na(ABSENT.unavailable)}</div>
      <div><span class="rl-dim">Load average</span> ${d.resources?.loadavg ? esc(String(d.resources.loadavg)) : na(ABSENT.unavailable)}</div></div>`)}`;
}
