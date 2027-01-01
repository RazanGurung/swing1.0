// Analytical Model Registry views. Pure HTML builders: every interpolated value is escaped, missing values
// render as an explicit unavailable/empty state (never zero), probability scores are never described as profit,
// and sealed validation results are never drawn.

import { escapeHtml as esc } from '../utils/html.js';
import {
  NA, isNum, fmtInt, fmtNum, fmtPct, fmtSigned, fmtDuration, fmtUtc, fmtAge, humanize, ageSeconds,
} from './format.js';
import {
  chip, emptyState, stateBanner, section, kvRows, valueHtml, tableOf, metric, warnings, pager,
} from './render.js';
import { dotPlot, lineChart, histogram, calibrationPlot, progressBar } from './charts.js';

const LIFE_LABEL = {
  planned: 'Planned', awaiting_data: 'Awaiting data', under_development: 'Under development', training: 'Training', evaluating: 'Evaluating',
  experimental: 'Experimental', inconclusive: 'Inconclusive', rejected: 'Rejected', awaiting_independent_validation: 'Awaiting independent validation',
  under_independent_validation: 'Under independent validation', independently_validated: 'Independently validated', degraded: 'Degraded',
  suspended: 'Suspended', retired: 'Retired', unknown: 'Unknown',
};
const EVIDENCE_LABEL = {
  retrospective_exploratory: 'Retrospective, exploratory', prospective_live_insufficient: 'Walk-forward + live (insufficient)',
  prospective_live_limited: 'Walk-forward + live (limited)', independent_pending: 'Independent (sealed)', independent_final: 'Independent (final)', none: 'None',
};
const KIND_LABEL = {
  training_run: 'Training run', walk_forward: 'Walk-forward', retrospective: 'Retrospective', prospective: 'Prospective (live shadow)',
  independent_prospective: 'Independent validation', backtest: 'Backtest', out_of_sample: 'Out-of-sample',
};
const HINT = {
  brier: 'Brier score: mean squared error of a probability forecast. 0 is perfect, 0.25 matches always saying 50%. Lower is better. It measures forecast quality, not profit.',
  crps: 'CRPS: distance between a forecast distribution and what happened, in basis points. Lower is better. Not profit.',
  qlike: 'QLIKE: loss for volatility forecasts. Lower is better.',
  logloss: 'Log loss: penalizes confident wrong probabilities. Lower is better.',
};

export const lifeChip = (id) => `<span class="rl-chip rl-s-${esc(String(id).replace(/[^a-z_]/g, ''))}">${esc(LIFE_LABEL[id] || humanize(id))}</span>`;
const opChip = (s) => chip(s === 'not_applicable' ? 'n/a' : s);
const candLabel = (k) => (k === 'coin' ? '50% (coin flip)' : k === 'frequency' ? 'training frequency' : humanize(k));
const dirText = (d) => (d === 'lower_is_better' ? 'lower is better' : d === 'higher_is_better' ? 'higher is better' : '');
const upTo = (n, s) => (String(s ?? '').length > n ? `${String(s).slice(0, n)}…` : String(s ?? ''));
const num4 = (v) => (isNum(v) ? v.toFixed(4) : NA);
const verdictChip = (st, label) => (st ? `<span class="rl-chip rl-v-${esc(st)}" title="${esc(label || '')}">${esc(humanize(st))}</span>` : '<span class="rl-chip rl-s-unknown">not assessed</span>');

export function registryBanner(resp) {
  if (!resp) return '';
  const parts = [];
  const f = resp.freshness;
  if (resp.exporter?.state === 'error') {
    parts.push(`<div class="rl-warnbox">The registry exporter failed at ${esc(fmtUtc(resp.exporter.last_attempt_at))}: ${esc(resp.exporter.error || 'unknown error')}. Showing the last good snapshot${resp.exporter.last_success_at ? ` (${esc(fmtUtc(resp.exporter.last_success_at))})` : ''}.</div>`);
  } else if (f?.stale && f.generated_at) {
    parts.push(`<div class="rl-warnbox">The registry snapshot is stale (published ${esc(fmtUtc(f.generated_at))}, ${esc(fmtAge(f.age_seconds))} ago). Values below may not reflect the running systems.</div>`);
  }
  return parts.join('');
}

function sourceWarnings(summary) {
  const src = summary?.sources || [];
  const bad = src.filter((s) => s.state !== 'fresh');
  if (!bad.length) return '';
  return `<div class="rl-warnbox">${bad.map((s) => `<div><strong>${esc(s.label)}</strong> is ${esc(s.state)}${s.observed_at ? ` (last observed ${esc(fmtUtc(s.observed_at))}, ${esc(fmtAge(s.age_seconds))} ago)` : ''}. Dependent values may be out of date.</div>`).join('')}</div>`;
}

// ---------------------------------------------------------------- overview + list

export function renderModelOverview(sum) {
  if (!sum || sum.state === 'disabled' || sum.state === 'unavailable' || sum.state === 'invalid') return stateBanner(sum, 'model registry');
  const d = sum.data || {};
  const n = (v) => (isNum(v) ? fmtInt(v) : null);
  const imp = d.improvement || {};
  const rec = d.reconciliation || {};
  const lc = d.latest_training;
  const le = d.latest_evaluation;
  const fam = (d.families || []).map((f) => `<tr class="${f.status === 'planned' ? 'rl-planned' : ''}">
      <td>${esc(f.name)}</td><td>${f.status === 'planned' ? chip('planned') : chip('implemented')}</td><td class="n">${fmtInt(f.models)}</td>
      <td>${(f.subfamilies || []).map((s) => `<span class="rl-sub rl-sub-${esc(s.status)}" title="${esc(s.status)}">${esc(s.name)}</span>`).join(' ')}</td></tr>`).join('');
  return `${sourceWarnings(d)}
    <div class="rl-metrics">
      ${metric('Registered models', n(d.total_registered), { title: 'Individual models. Versions, evaluations and training runs are not counted here.' })}
      ${metric('Families with models', n(d.implemented_families))}
      ${metric('Planned subfamilies (no models)', n(d.planned_subfamilies))}
      ${metric('Experimental', n(d.experimental))}
      ${metric('Under development', n(d.under_development))}
      ${metric('Training now', n(d.training))}
      ${metric('Evaluating', n(d.evaluating))}
      ${metric('Awaiting data', n(d.awaiting_data))}
      ${metric('In independent validation', n(d.independent_validation))}
      ${metric('Independently validated', n(d.accepted))}
      ${metric('Rejected', n(d.rejected))}
      ${metric('Inconclusive', n(d.inconclusive))}
      ${metric('Retired', n(d.retired))}
      ${metric('Drift flagged', n(d.drifting?.length))}
      ${metric('Improved vs previous version', n(imp.improving_vs_previous_version), { title: (d.improving || []).join(', ') })}
      ${metric('Deteriorated / drifting', n(d.deteriorated?.length))}
      ${metric('Latest training', lc ? `${fmtUtc(lc.at)} · ${lc.model_id}` : null)}
      ${metric('Latest evaluation', le ? `${fmtUtc(le.at)} · ${le.model_id}` : null)}
    </div>
    <div class="rl-note">Separate questions, separately counted: improved on previous version ${esc(fmtInt(imp.improving_vs_previous_version))} · beating a baseline with interval excluding zero ${esc(fmtInt(imp.beating_baseline_interval_excludes_zero))} · beating a baseline by point estimate only ${esc(fmtInt(imp.beating_baseline_point_estimate_only))} · meeting acceptance criteria ${esc(fmtInt(imp.meeting_acceptance_criteria))} · independently demonstrated ${esc(fmtInt(imp.independently_demonstrated))}.</div>
    <details class="rl-fold"><summary>Model families, and what is planned (not implemented)</summary>
      <div class="rl-table-wrap"><table class="rl-table"><thead><tr><th>Family</th><th>Status</th><th>Models</th><th>Subfamilies (planned ones have no results)</th></tr></thead><tbody>${fam}</tbody></table></div></details>
    <div class="rl-note">Reconciliation: ${esc(fmtInt(rec.models))} models · ${esc(fmtInt(rec.model_versions))} versions · ${esc(fmtInt(rec.evaluation_records))} evaluation records (${esc(Object.entries(rec.evaluation_records_by_kind || {}).map(([k, v]) => `${v} ${humanize(k)}`).join(', '))}) · ${esc(fmtInt(rec.identical_reproductions_collapsed))} identical reproductions collapsed into their original evaluation.</div>`;
}

const ASSET_OPTIONS = ['BTC', 'ETH'];
const EVAL_TYPES = ['walk_forward', 'retrospective', 'prospective', 'independent_prospective'];
const STAGES = ['none', 'prospective_shadow', 'awaiting_first_issue', 'collecting', 'final'];
const LIFE_IDS = Object.keys(LIFE_LABEL).filter((k) => k !== 'unknown');

function opt(list, value, labeler = (x) => humanize(x)) {
  return `<option value="">All</option>${list.map((o) => `<option value="${esc(o)}" ${o === value ? 'selected' : ''}>${esc(labeler(o))}</option>`).join('')}`;
}
const sel = (name, label, list, value, labeler) => `<label class="rl-field"><span>${esc(label)}</span><select data-rl-filter="${esc(name)}">${opt(list, value, labeler)}</select></label>`;

export function modelToolbar(f, families = []) {
  return `<label class="rl-field rl-grow"><span>Search</span><input type="search" data-rl-filter="q" value="${esc(f.q)}" placeholder="id, name, family or target" maxlength="200" autocomplete="off" spellcheck="false"></label>
    ${sel('family', 'Family', families.map((x) => x.id), f.family, (id) => families.find((x) => x.id === id)?.name || id)}
    ${sel('lifecycle', 'Lifecycle', LIFE_IDS, f.lifecycle, (id) => LIFE_LABEL[id])}
    ${sel('asset', 'Asset', ASSET_OPTIONS, f.asset, (x) => x)}
    ${sel('timeframe', 'Timeframe', ['4h'], f.timeframe, (x) => x)}
    ${sel('evaluation_type', 'Evaluation', EVAL_TYPES, f.evaluation_type)}
    ${sel('trend', 'Trend', ['improving', 'deteriorating'], f.trend)}
    ${sel('validation_stage', 'Validation stage', STAGES, f.validation_stage)}
    ${sel('data_available', 'Data', ['true', 'false'], f.data_available, (x) => (x === 'true' ? 'Available' : 'Awaiting data'))}
    ${sel('sort', 'Sort by', ['name', 'family', 'lifecycle', 'last_training_at', 'last_evaluation_at', 'evaluation_n', 'improvement'], f.sort)}`;
}

export function renderModelList(resp, selectedId = null) {
  if (!resp) return emptyState('Loading models…');
  const banner = stateBanner(resp, 'analytical models');
  if (banner) return banner;
  if (!resp.items?.length) return emptyState(resp.state === 'empty' ? 'No analytical models are registered' : 'No models match these filters');
  const rows = resp.items.map((m) => {
    const pm = m.primary_metric || {};
    const ci = Array.isArray(pm.interval95) ? `${fmtSigned(pm.interval95[0], 3)} … ${fmtSigned(pm.interval95[1], 3)}` : 'no interval';
    const sealed = pm.status === 'sealed';
    const fresh = m.freshness?.state;
    return `<tr class="rl-row ${m.id === selectedId ? 'rl-sel' : ''}" data-rl-model="${esc(m.id)}" tabindex="0" role="button" aria-label="Open ${esc(m.name)}">
      <td class="rl-id">${esc(m.id)}</td><td>${esc(m.name)}</td><td>${esc(m.family_name)}</td><td>${esc(m.version ?? NA)}</td>
      <td>${esc((m.assets || []).join(', '))}</td><td>${esc(m.timeframe || NA)}</td><td>${esc(upTo(24, m.horizon))}</td><td title="${esc(m.target)}">${esc(upTo(34, m.target))}</td>
      <td>${lifeChip(m.lifecycle)}</td>
      <td class="n">${fmtInt(m.training_n)}</td><td class="n">${fmtInt(m.evaluation_n)}</td>
      <td title="${esc(pm.name)} · ${esc(dirText(pm.direction))}">${esc(pm.name || NA)}<br><span class="rl-dim">${sealed ? 'sealed' : esc(num4(pm.value))}</span></td>
      <td>${sealed ? NA : esc(num4(pm.baseline_value))}<br><span class="rl-dim">${esc(upTo(26, pm.baseline_name))}</span></td>
      <td class="n">${sealed ? 'sealed' : esc(fmtSigned(pm.delta))}<br>${verdictChip(pm.status, pm.verdict)}</td>
      <td class="n">${sealed ? NA : esc(ci)}</td>
      <td>${esc(fmtUtc(m.last_training_at))}</td><td>${esc(fmtUtc(m.last_evaluation_at))}</td>
      <td>${fresh ? chip(fresh === 'static_historical' ? 'historical' : fresh) : NA}</td>
      <td>${chip(m.drift_status === 'no_drift_flag' ? 'no flag' : m.drift_status === 'drift_flagged' ? 'drift' : 'not assessed')}</td></tr>`;
  }).join('');
  return `${registryBanner(resp)}${(resp.caveats || []).map((x) => `<div class="rl-note">${esc(x)}</div>`).join('')}
    <div class="rl-table-wrap"><table class="rl-table rl-models"><thead><tr><th>ID</th><th>Model</th><th>Family</th><th>Ver.</th><th>Asset</th><th>TF</th><th>Horizon</th><th>Target</th><th>Lifecycle</th>
      <th>Train n</th><th>Eval n</th><th>Primary metric</th><th>Baseline</th><th>vs baseline</th><th>95% interval</th><th>Last training</th><th>Last evaluation</th><th>Freshness</th><th>Drift</th></tr></thead><tbody>${rows}</tbody></table></div>
    <div class="rl-note">Click a row for the full research profile. “vs baseline” is model minus baseline in the metric's own units; the sign that counts as better depends on the metric (shown in the profile).</div>${pager(resp)}`;
}

// ---------------------------------------------------------------- detail

export const DETAIL_SECTIONS = [['identity', 'Identity'], ['method', 'Methodology'], ['performance', 'Performance'], ['evaluations', 'Evaluations'],
  ['versions', 'Versions'], ['mistakes', 'Mistakes & learning'], ['related', 'Related research']];

const list = (a) => (Array.isArray(a) && a.length ? `<ul class="rl-list">${a.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>` : NA);

export function detailHeader(d) {
  const s = d.status || {};
  return `<div class="rl-dh"><button type="button" class="rl-btn" data-rl-back="1">← All models</button>
    <div class="rl-dh-title"><span class="rl-id">${esc(d.id)}</span> ${esc(d.name)}</div>
    <div class="rl-dims" aria-label="Three separate status dimensions">
      <span title="${esc(s.lifecycle?.explanation)}"><em>Lifecycle</em> ${lifeChip(s.lifecycle?.id)}</span>
      <span title="${esc(s.operational?.explanation)}"><em>Operational health</em> ${opChip(s.operational?.state)}</span>
      <span title="${esc(s.evidence?.explanation)}"><em>Scientific evidence</em> <span class="rl-chip rl-ev-${esc(s.evidence?.independent ? 'ind' : 'ret')}">${esc(EVIDENCE_LABEL[s.evidence?.level] || humanize(s.evidence?.level))}</span></span>
    </div>
    <div class="rl-dsubs" role="tablist">${DETAIL_SECTIONS.map(([id, label]) => `<button type="button" role="tab" class="rl-tab rl-sub ${id === d.__section ? 'active' : ''}" data-rl-dsec="${id}" aria-selected="${id === d.__section}">${esc(label)}</button>`).join('')}</div></div>`;
}

function identity(d) {
  const p = d.profile || {};
  const s = d.status || {};
  return `${section('What it is', `<p>${esc(p.description)}</p>`)}
    ${section('What it predicts', esc(p.predicts))}${section('Why it exists', esc(p.purpose))}
    ${section('Status and evidence (kept as three separate dimensions)', `<dl class="rl-kv">
      <dt>Lifecycle</dt><dd>${lifeChip(s.lifecycle?.id)} ${esc(s.lifecycle?.explanation)} <span class="rl-dim">Source: ${esc((s.lifecycle?.evidence_source || []).join(', '))}</span></dd>
      <dt>Operational health</dt><dd>${opChip(s.operational?.state)} ${esc(s.operational?.explanation)}</dd>
      <dt>Scientific evidence</dt><dd>${esc(EVIDENCE_LABEL[s.evidence?.level] || s.evidence?.level)} — ${esc(s.evidence?.explanation)}</dd></dl>`)}
    ${section('Identity', kvRows({ id: d.id, family: d.family_name, subfamily: d.subfamily_name, 'also covers': (d.extra_subfamilies || []).map((x) => x.name).join(', '), version: d.versions?.at(-1)?.version,
      assets: (p.assets || []).join(', '), timeframe: p.timeframe, 'prediction horizon': p.horizon, 'prediction target': p.target, created: fmtUtc(p.created_at), 'last modified': fmtUtc(p.last_modified_at) }))}
    ${section('Assumptions', list(p.assumptions))}${section('Inputs', list(p.inputs))}${section('Outputs', list(p.outputs))}${section('Known limitations', list(p.limitations))}`;
}

function method(d) {
  const m = d.methodology || {};
  return `${section('Algorithm', esc(m.algorithm))}${section('Features', list(m.features))}
    ${section('Feature definitions', kvRows(m.feature_definitions || {}) || NA)}
    ${section('Training configuration', esc(m.training_config))}${section('Label definition', esc(m.label_definition))}
    ${section('Windows', kvRows({ training: m.training_window, testing: m.testing_window, 'minimum samples': m.minimum_samples }))}
    ${section('Data sources', list(m.data_sources))}${section('Calibration', esc(m.calibration))}${section('Baselines', list(m.baselines))}
    ${section('Acceptance criteria', esc(m.acceptance_criteria))}${section('Rejection criteria', esc(m.rejection_criteria))}${section('Leakage prevention', esc(m.leakage_prevention))}`;
}

function contrastRows(contrasts) {
  const rows = Object.entries(contrasts || {}).map(([k, c]) => ({
    comparison: humanize(k), difference: isNum(c.delta) ? fmtSigned(c.delta, 4) : NA,
    interval: Array.isArray(c.interval95) ? `${fmtSigned(c.interval95[0], 3)} … ${fmtSigned(c.interval95[1], 3)}` : 'none',
    verdict: c.verdict ? humanize(c.verdict) : NA, n: c.n ?? c.origins ?? '', blocks: c.blocks ?? '',
  }));
  return rows.length ? tableOf(rows) : '';
}

function performance(d, wf) {
  const pm = d.primary_metric || {};
  const cur = pm.current;
  if (!cur) return emptyState('No performance available', 'This model has no stored evaluation yet. Nothing is estimated.');
  if (cur.sealed) {
    return `<div class="rl-warnbox rl-sealed"><strong>Sealed.</strong> The independent validation withholds interim performance until the authorized final evaluation. No score, error or calibration exists for this dashboard to show.</div>
      ${section('Coverage only', d.evaluations?.[0]?.coverage ? kvRows({ 'matched pairs': d.evaluations[0].coverage.matched_pairs, 'due pairs': d.evaluations[0].coverage.due_pairs, 'expected pairs': d.evaluations[0].coverage.expected_pairs }) : NA)}`;
  }
  const top = `<div class="rl-metrics">
    ${metric(`${pm.name} (${dirText(pm.direction)})`, isNum(cur.value) ? num4(cur.value) : null, { title: pm.explain })}
    ${metric(`Baseline: ${cur.baseline_name}`, isNum(cur.baseline_value) ? num4(cur.baseline_value) : null)}
    ${metric('Difference (model − baseline)', isNum(cur.delta) ? fmtSigned(cur.delta) : null)}
    ${metric('Relative', isNum(cur.relative) ? `${fmtSigned(cur.relative * 100, 2)}%` : null)}
    ${metric('95% interval', Array.isArray(cur.interval95) ? `${fmtSigned(cur.interval95[0], 3)} … ${fmtSigned(cur.interval95[1], 3)}` : null)}
    <div class="rl-metric"><div class="rl-metric-label">Verdict</div><div class="rl-metric-value">${verdictChip(cur.status, cur.verdict_label)}</div></div></div>
    <div class="rl-note">${esc(pm.explain)} ${cur.verdict_label ? `<strong>${esc(cur.verdict_label)}.</strong>` : ''} Scope: ${esc(cur.scope || NA)} · evidence tier: ${esc(humanize(cur.evidence_tier))} · as of ${esc(fmtUtc(cur.as_of))}. ${cur.interval_method ? `Interval: ${esc(cur.interval_method)}.` : ''}</div>`;
  const rs = d.performance?.reference_scores;
  const refPlot = rs && Object.keys(rs).length ? dotPlot({ title: `${pm.name} by method (same observations)`, rows: Object.entries(rs).map(([k, v]) => ({ label: humanize(k), value: v, cls: k === cur.candidate ? 'rl-c-model' : '' })),
    refs: [], lowerIsBetter: pm.direction === 'lower_is_better' }) : '';
  const ar = wf?.asset_results;
  const perAsset = ar ? tableOf(Object.entries(ar).map(([a, v]) => ({ asset: a, n: v.n, ...Object.fromEntries(Object.entries(v.crps_bp || v.loss || v.brier_pos || {}).map(([k, x]) => [humanize(k), isNum(x) ? x.toFixed(3) : NA])) }))) : '';
  const cmp = wf?.comparisons ? tableOf(Object.entries(wf.comparisons).map(([k, c]) => ({ comparison: humanize(k), difference: fmtSigned(c.delta, 5), 'adjusted upper bound': fmtSigned(c.adjusted_upper, 5), passed: c.passed ? 'yes' : 'no' }))) : '';
  const drift = d.drift?.status !== 'not_assessed'
    ? kvRows({ status: humanize(d.drift.status), 'largest feature shift': isNum(d.drift.max_shift) ? d.drift.max_shift.toFixed(3) : null, threshold: d.drift.threshold, 'live Brier degraded': d.drift.live_degraded ? 'yes' : 'no' })
    : `<span class="rl-dim">${esc(d.drift.explanation)}</span>`;
  return `${top}${refPlot}${section('Comparison with baselines', contrastRows(wf?.contrasts) || NA)}${section('Performance by asset', perAsset || NA)}
    ${cmp ? section('Pre-registered comparisons', cmp) : ''}${section('Drift', drift)}
    ${section('Performance by timeframe and market condition', '<span class="rl-dim">Only the 4h timeframe is evaluated. No per-regime results are stored for this model.</span>')}
    <div class="rl-note">Probability and distribution scores describe forecast quality. They do not measure trading profitability.</div>`;
}

function evaluations(d) {
  const ev = d.evaluations || [];
  if (!ev.length) return emptyState('No evaluations recorded');
  const rows = ev.map((e) => {
    const future = e.is_future_performance;
    const c = Object.values(e.contrasts || {})[0];
    return `<tr><td>${esc(fmtUtc(e.at))}</td><td>${esc(KIND_LABEL[e.kind] || humanize(e.kind))}</td><td>${esc(e.version ?? NA)}</td>
      <td>${future ? '<span class="rl-chip rl-ev-ind" title="Genuine future data">future data</span>' : '<span class="rl-chip rl-ev-ret" title="Historical data that was available at design time">historical</span>'}${e.sealed ? ' <span class="rl-chip rl-s-warning">sealed</span>' : ''}</td>
      <td>${e.sealed ? NA : isNum(e.candidate_value) ? `${esc(humanize(e.candidate || ''))} ${esc(num4(e.candidate_value))} vs ${esc(humanize(e.baseline || ''))} ${esc(num4(e.baseline_value))}` : esc(e.note || (e.summary ? Object.entries(e.summary).map(([k, v]) => `${humanize(k)}: ${typeof v === 'string' ? upTo(14, v) : v}`).join(' · ') : NA))}</td>
      <td>${c && !e.sealed ? `${esc(fmtSigned(c.delta))} ${verdictChip(c.verdict && (c.verdict.startsWith('better') ? 'better' : c.verdict.startsWith('worse') ? 'worse' : 'no_clear_difference'))}` : NA}</td>
      <td>${esc(e.decision?.text ? upTo(110, e.decision.text) : e.status || NA)}</td>
      <td>${e.reproductions > 1 ? `${esc(e.reproductions)} identical runs` : ''}</td></tr>`;
  }).join('');
  return `<div class="rl-note">Historical and walk-forward results use data that existed when the model was designed. Only the “future data” rows can show genuine predictive performance. Rejected and failed evaluations are kept.</div>
    <div class="rl-table-wrap"><table class="rl-table"><thead><tr><th>When (UTC)</th><th>Type</th><th>Version</th><th>Data</th><th>Result</th><th>Difference</th><th>Decision</th><th>Reproduction</th></tr></thead><tbody>${rows}</tbody></table></div>
    ${ev.map((e) => (e.contrasts || e.checks) ? `<details class="rl-fold"><summary>${esc(KIND_LABEL[e.kind] || e.kind)} ${esc(e.version)} — details</summary>${contrastRows(e.contrasts) || ''}${e.checks ? section('Checks', valueHtml(e.checks)) : ''}${e.scores_sha256 ? `<div class="rl-note">scores.json SHA-256 ${esc(e.scores_sha256)}${(e.reports || []).map((r) => ` · ${esc(r.file)} ${esc(r.sha256.slice(0, 12))}`).join('')}</div>` : ''}</details>` : '').join('')}`;
}

function versions(d) {
  const v = d.versions || [];
  if (!v.length) return emptyState('No versions recorded');
  const cards = [...v].reverse().map((x) => {
    const pf = x.performance || {};
    const prev = x.vs_previous;
    return `<div class="rl-ver ${x.current ? 'rl-ver-cur' : ''}"><div class="rl-ver-h"><strong>Version ${esc(x.version)}</strong>${x.current ? ' <span class="rl-chip rl-s-online">current</span>' : ''}
      <span class="rl-dim">parent ${esc(x.parent_version ?? 'none')} · ${esc(fmtUtc(x.created_at))}</span> ${chip(x.decision)}</div>
      <dl class="rl-kv"><dt>What changed</dt><dd>${esc(x.change_summary)}</dd><dt>Why</dt><dd>${esc(x.reason)}</dd>
      <dt>Features</dt><dd>${(x.features_added || []).length || (x.features_removed || []).length ? esc(`+${(x.features_added || []).join(', ')} −${(x.features_removed || []).join(', ')}`) : esc(x.feature_change_note || 'No change recorded')}</dd>
      <dt>Configuration</dt><dd>${(x.config_changes || []).length ? esc(x.config_changes.join('; ')) : esc(x.config_change_note || 'No change recorded')}</dd>
      <dt>Performance</dt><dd>${pf.challenger_value != null ? `challenger ${esc(humanize(pf.challenger))} ${esc(num4(pf.challenger_value))} vs frequency ${esc(num4(pf.baseline_frequency))}` : pf.candidate_value != null ? `${esc(humanize(pf.candidate || ''))} ${esc(num4(pf.candidate_value))} vs baseline ${esc(num4(pf.baseline_value))}` : NA}</dd>
      <dt>Against previous version</dt><dd>${prev ? (prev.comparable_same_observations === false ? esc(prev.note) : isNum(prev.delta) ? `${esc(fmtSigned(prev.delta, 3))} (${esc(prev.note)})` : `${esc(num4(prev.selected_value_before))} → ${esc(num4(prev.selected_value_after))} (${esc(prev.note)})`) : 'No previous version'}</dd>
      <dt>Selected for research</dt><dd>${x.selected_for_research ? esc(typeof x.selected_for_research === 'string' ? x.selected_for_research : 'yes') : 'no'}</dd>
      <dt>Decision reason</dt><dd>${list(x.decision_reason)}</dd></dl></div>`;
  }).join('');
  return `<div class="rl-note">Unsuccessful versions are preserved. Versions are comparable only when evaluated on identical observations.</div>${cards}`;
}

function mistakes(d, preds) {
  const m = d.mistakes || {};
  const ladder = `<div class="rl-ladder">${(m.ladder || []).map((s) => `<span class="rl-step"><b>${esc(s.stage)}</b> ${esc(s.label)}</span>`).join('')}</div>`;
  const parts = [`<div class="rl-note">A model is not said to have “learned” because it retrained or produced a new version. Each item below shows how far along this ladder it got:</div>${ladder}`];
  if (m.state === 'sealed') parts.push('<div class="rl-warnbox rl-sealed">Predictions and errors are sealed by the independent validation protocol until the final evaluation.</div>');
  if (m.state === 'not_imported') parts.push(`<div class="rl-note">${esc(m.note)}</div>`);
  if (m.state === 'no_matured_predictions') parts.push(`<div class="rl-empty"><div class="rl-empty-title">No predictions have matured</div><div class="rl-empty-detail">${esc(m.note)} ${esc(m.pending)} forecast(s) are waiting for their outcome.</div></div>`);
  if (m.observed) {
    const o = m.observed;
    parts.push(`<div class="rl-metrics">${metric('Matured live forecasts', fmtInt(o.n))}${metric('False upward calls', fmtInt(o.false_up))}${metric('False downward calls', fmtInt(o.false_down))}
      ${metric('Mean error (forecast − outcome)', fmtSigned(o.mean_error))}${metric('Brier (selected)', num4(o.brier_selected))}${metric('Brier (baseline)', num4(o.brier_baseline))}</div><div class="rl-note">${esc(o.scope)}</div>`);
  }
  if (m.walk_forward_observed) {
    const c = m.walk_forward_observed.candidates;
    parts.push(section(`Walk-forward errors on the untouched final fold (version ${m.walk_forward_observed.version}; historical, not live)`,
      tableOf(Object.entries(c).map(([k, v]) => ({ candidate: humanize(k), 'false upward calls': v.false_up, 'false downward calls': v.false_down, 'mean bias': fmtSigned(v.bias) })))));
  }
  const pat = m.patterns || [];
  parts.push(section('Observed failure patterns', pat.length ? `<div class="rl-table-wrap"><table class="rl-table"><thead><tr><th>Stage</th><th>Pattern</th><th>Explanation</th><th>Source</th></tr></thead><tbody>${pat.map((p) => `<tr><td title="${esc(p.stage_label)}">${esc(p.stage)} · ${esc(p.stage_label)}</td><td>${esc(p.description)}${p.narrative ? ' <span class="rl-dim">(from report text)</span>' : ''}</td><td>${esc(p.explanation)}</td><td>${esc(p.source)}</td></tr>`).join('')}</tbody></table></div>` : '<span class="rl-dim">None recorded.</span>'));
  const cor = m.corrections || [];
  parts.push(section('Corrections', cor.length ? `<div class="rl-table-wrap"><table class="rl-table"><thead><tr><th>Stage reached</th><th>Correction</th><th>Before → after</th><th>Independent improvement?</th></tr></thead><tbody>${cor.map((c) => `<tr><td>${esc(c.stage)} · ${esc(c.stage_label)}</td><td>${esc(c.description)}${c.derived ? ' <span class="rl-dim">(derived from stored scores)</span>' : ''}</td>
    <td>${esc(Object.entries(c.before || {}).map(([k, v]) => `${humanize(k)} ${isNum(v) ? v.toFixed(4) : v}`).join(', '))} → ${esc(Object.entries(c.after || {}).map(([k, v]) => `${humanize(k)} ${isNum(v) ? v.toFixed(4) : v}`).join(', '))}</td>
    <td>No — ${esc(c.independent_note)}</td></tr>`).join('')}</tbody></table></div>` : '<span class="rl-dim">No corrections recorded.</span>'));
  if (m.state === 'historical') parts.push(section('Historical errors', esc(m.note)));
  if (m.state === 'historical' || m.state === 'available' || m.state === 'no_matured_predictions') parts.push(predictionsBlock(preds));
  return parts.join('');
}

export function predictionsBlock(p) {
  if (!p || !p.resp) return `<div class="rl-sec"><div class="rl-sec-title">Predictions</div><button type="button" class="rl-btn" data-rl-load-preds="1">Load stored predictions</button></div>`;
  const r = p.resp;
  if (r.state === 'unavailable' || r.state === 'disabled') return section('Predictions', emptyState('No stored predictions', r.message || ''));
  if (!r.items?.length) return section('Predictions', emptyState('No predictions match', ''));
  if (r.items[0].historical) {
    const history = r.items.map(x => `<tr><td>${esc(fmtUtc(x.issued_at))}</td><td>${esc(x.asset)}</td><td>v${esc(x.version)}</td><td>${esc(x.choice)}</td><td>${esc(x.target)}</td><td>${esc(num4(x.forecast))}</td><td>${esc(num4(x.outcome))}</td><td>${esc(fmtSigned(x.error))}</td><td>${esc(fmtSigned(x.return_bp))}</td><td>${esc(x.metric)}</td><td>${esc(num4(x.loss))}</td></tr>`).join('');
    return section('Historical replay · newest first', `<div class="rl-note">For events, forecast is a probability and outcome is 1 for yes or 0 for no. Error is forecast minus outcome. The loss column uses the original evaluation metric.</div><div class="rl-table-wrap"><table class="rl-table"><thead><tr><th>Simulated issue (UTC)</th><th>Asset</th><th>Version</th><th>Candidate</th><th>Target</th><th>Forecast</th><th>Outcome</th><th>Error</th><th>Return (bp)</th><th>Metric</th><th>Loss</th></tr></thead><tbody>${history}</tbody></table></div>${pager(r)}`);
  }
  const rows = r.items.map((x) => `<tr><td>${esc(fmtUtc(x.slot_open))}</td><td>${esc(x.asset)}</td><td>v${esc(x.version)}</td><td>${esc(x.choice)}</td><td class="n">${esc(num4(x.selected_probability))}</td><td>${esc(x.call)}</td>
    <td>${x.status === 'matured' ? esc(x.outcome === 1 ? 'up' : 'down') : '<span class="rl-dim">pending until ' + esc(fmtUtc(x.matures_at)) + '</span>'}</td><td class="n">${x.status === 'matured' ? esc(fmtSigned(x.error)) : NA}</td><td>${x.error_type ? chip(x.error_type) : x.status === 'matured' ? chip('correct') : ''}</td></tr>`).join('');
  return section('Predictions (newest first)', `<div class="rl-table-wrap"><table class="rl-table"><thead><tr><th>Slot (UTC)</th><th>Asset</th><th>Version</th><th>Choice</th><th>P(up)</th><th>Call</th><th>Outcome</th><th>Error</th><th>Result</th></tr></thead><tbody>${rows}</tbody></table></div>${pager(r)}`);
}

function related(d) {
  const r = d.relations || {};
  const rel = (r.related_models || []).map((m) => `<li><a href="#" data-rl-model="${esc(m.id)}">${esc(m.id)}</a> — ${esc(m.relation)}${m.note ? ` <span class="rl-dim">(${esc(m.note)})</span>` : ''}</li>`).join('');
  return `<div class="rl-note">${esc(r.note)}</div>
    ${section('Related models (explicit relationships only)', rel ? `<ul class="rl-list">${rel}</ul>` : 'None recorded.')}
    ${section('Previous / subsequent versions', `${esc((r.previous_versions || []).join(', ') || 'none')} / ${esc((r.subsequent_versions || []).join(', ') || 'none')}`)}
    ${section('Hypotheses', (r.hypotheses || []).length ? list(r.hypotheses) : 'None linked.')}${section('Experiments', (r.experiments || []).length ? list(r.experiments) : 'None linked.')}
    ${section('Findings', (r.findings || []).length ? list(r.findings) : 'None linked.')}
    ${section('Sources', (d.sources || []).length ? `<ul class="rl-list">${d.sources.map((s) => `<li>${esc(s.kind)}: ${esc(s.ref)}${s.sha256 ? ` <span class="rl-dim">sha256 ${esc(s.sha256.slice(0, 12))}</span>` : ''}</li>`).join('')}</ul>` : NA)}`;
}

export function renderModelDetail(resp, section_ = 'identity', preds = null) {
  if (!resp) return emptyState('Loading model…');
  const banner = stateBanner(resp, 'model record');
  if (banner) return banner;
  const d = { ...resp.data, __section: section_ };
  const wf = (d.evaluations || []).find((e) => e.contrasts && e.kind !== 'prospective' && !e.sealed);
  const body = { identity, method, performance: (x) => performance(x, wf), evaluations, versions, mistakes: (x) => mistakes(x, preds), related }[section_] || identity;
  return `${registryBanner(resp)}${detailHeader(d)}<div class="rl-dbody">${body(d)}</div>`;
}

// ---------------------------------------------------------------- ML engine

const HEALTH_NOTE = { healthy: 'The most recent cycle completed on schedule.', delayed: 'A scheduled cycle has been missed.', stale: 'No recent successful cycle. An old status is not proof of health.', unknown: 'Health cannot be determined.' };

export function renderMLEngine(resp) {
  if (!resp) return emptyState('Loading ML engine…');
  const banner = stateBanner(resp, 'ML engine data');
  if (banner) return banner;
  const e = resp.data || {};
  if (e.state === 'unavailable') return emptyState('The ML engine is not readable from this host', e.message || '');
  const h = e.health || {};
  const head = `${registryBanner(resp)}<div class="rl-metrics">
    <div class="rl-metric"><div class="rl-metric-label">Engine health</div><div class="rl-metric-value">${chip(h.state)}</div><div class="rl-metric-sub">${esc(HEALTH_NOTE[h.state] || '')}</div></div>
    ${metric('Last successful execution', h.last_successful_execution ? `${fmtUtc(h.last_successful_execution)} (${fmtAge(ageSeconds(h.last_successful_execution))} ago)` : null)}
    ${metric('Last attempted execution', h.last_attempted_execution ? fmtUtc(h.last_attempted_execution) : null, { title: h.attempt_source })}
    ${metric('Next scheduled execution (derived)', h.next_scheduled_execution ? fmtUtc(h.next_scheduled_execution) : null, { title: h.schedule_note })}
    ${metric('Last training', h.last_training_at ? fmtUtc(h.last_training_at) : null)}${metric('Last evaluation', h.last_evaluation_at ? fmtUtc(h.last_evaluation_at) : null)}
    ${metric('Production use', h.production === false ? 'None (research only)' : null)}
    ${metric('Failed attempts in journal', isNum(h.journal_failure_count) ? fmtInt(h.journal_failure_count) : null, { title: 'Unavailable when the service journal cannot be read' })}</div>
    <div class="rl-note">${esc(h.explanation)} Attempt history comes from: ${esc(h.attempt_source || 'unavailable')}. Schedule source: ${esc(h.schedule_source || 'unavailable')}.</div>`;
  const assets = Object.entries(e.assets || {}).map(([a, x]) => `<tr><td><strong>${esc(a)}</strong></td><td>v${esc(x.current_version)}</td><td class="n">${fmtInt(x.eligible_observations)}</td><td class="n">${fmtInt(x.newly_matured)}</td>
    <td class="rl-prog-cell">${progressBar(x.retrain_progress, { label: `${a} retraining progress` })}<span class="rl-dim">${esc(fmtInt(x.newly_matured))} / ${esc(fmtInt(x.retrain_threshold))}</span></td>
    <td>${esc(fmtUtc(x.latest_close))}</td><td class="n">${fmtInt(x.late_candles)}</td><td class="n">${fmtInt(x.gap_candles)}</td><td class="n">${fmtInt(x.forecasts_pending)}</td><td class="n">${fmtInt(x.matured_predictions)}</td>
    <td>${esc(humanize(x.forecast_status))}</td><td>${esc(humanize(x.choice))}</td><td>${(x.flags || []).map((f) => chip(f)).join(' ') || NA}</td></tr>`).join('');
  const cands = Object.entries(e.candidates || {}).map(([a, c]) => {
    const rows = c.rows.map((r) => `<tr class="${r.is_selected ? 'rl-sel' : ''}"><td>${esc(candLabel(r.candidate))}${r.is_selected ? ' <span class="rl-chip rl-s-online">selected</span>' : ''}${r.is_challenger ? ' <span class="rl-chip rl-s-testing">challenger</span>' : ''}${r.role === 'baseline' ? ' <span class="rl-tag">baseline</span>' : ''}</td>
      <td>${esc(r.role === 'baseline' ? '—' : r.adjusted ? `${r.feature_set} + bias correction` : r.feature_set)}</td><td class="n">${num4(r.training_brier)}</td><td class="n">${num4(r.validation_brier)}</td><td class="n">${num4(r.test_brier)}</td><td class="n">${num4(r.test_logloss)}</td>
      <td class="n">${fmtSigned(r.test_bias, 3)}</td><td class="n">${fmtSigned(r.vs_frequency)}</td><td class="n">${fmtSigned(r.vs_coin)}</td>
      <td>${r.criteria ? Object.entries(r.criteria).map(([k, ok]) => `<span class="rl-crit ${ok ? 'rl-ok' : 'rl-bad'}" title="${esc(humanize(k))}">${ok ? '✓' : '✗'}</span>`).join('') : ''}</td></tr>`).join('');
    const plot = dotPlot({ title: `${a}: test-fold Brier by candidate (version ${c.version})`, rows: c.rows.filter((r) => r.role === 'candidate').map((r) => ({ label: candLabel(r.candidate), value: r.test_brier, cls: r.is_challenger ? 'rl-c-model' : '' })),
      refs: c.rows.filter((r) => r.role === 'baseline').map((r) => ({ label: r.candidate === 'coin' ? '50% baseline' : 'frequency baseline', value: r.test_brier, cls: r.candidate === 'coin' ? 'rl-c-coin' : 'rl-c-base' })) });
    const ch = e.champions?.[a];
    const why = ch ? `<div class="rl-champ"><div class="rl-sec-title">${esc(a)} — champion and challengers</div>
      <dl class="rl-kv"><dt>Selected for research</dt><dd>${esc(candLabel(ch.selected))} <span class="rl-dim">(${esc(ch.research_only_note)})</span></dd><dt>Baselines</dt><dd>Training frequency; 50% coin flip</dd>
      <dt>Best challenger</dt><dd>${esc(candLabel(ch.challenger))}: ${esc(num4(ch.comparison.challenger_value))} vs frequency ${esc(num4(ch.comparison.frequency_value))} (required improvement ${esc(ch.comparison.required_improvement)})</dd>
      <dt>Other challengers</dt><dd>${esc(ch.other_challengers.map(humanize).join(', '))}</dd>
      <dt>Why the baseline was kept</dt><dd>${ch.retained_because.length ? list(ch.retained_because) : 'All criteria met.'}</dd>
      <dt>Performance improved?</dt><dd>${ch.performance_improved ? 'The challenger beat the frequency baseline by at least 0.001 on the final fold, but did not satisfy every acceptance criterion.' : 'Not by the required margin.'}</dd>
      <dt>Sufficient evidence?</dt><dd>No. ${esc(ch.evidence_note)}</dd></dl></div>` : '';
    return `<div class="rl-sec"><div class="rl-sec-title">${esc(a)} candidates — version ${esc(c.version)}</div>${plot}
      <div class="rl-table-wrap"><table class="rl-table"><thead><tr><th>Candidate</th><th>Features</th><th title="${esc(HINT.brier)}">Train Brier</th><th title="Mean of the first two validation folds">Validation Brier</th><th>Test Brier</th><th title="${esc(HINT.logloss)}">Test log loss</th><th>Bias</th><th>vs frequency</th><th>vs 50%</th><th title="Validation vs frequency, vs 50%, test vs frequency, vs 50%, offsets, bias, overfit">Criteria</th></tr></thead><tbody>${rows}</tbody></table></div>
      <div class="rl-note">Lower Brier is better. Criteria ticks are derived from stored scores with the engine's published rule; only the best-ranked challenger is tested as the winner. Drift: largest feature shift ${esc(num4(c.drift_max))} (threshold 1).</div>${why}</div>`;
  }).join('');
  const cov = lineChart({ title: 'Late and missing candles per cycle', series: ['BTC', 'ETH'].flatMap((a, i) => [
    { name: `${a} late`, cls: i ? 'rl-c-b2' : 'rl-c-b1', points: (e.coverage || []).filter((c) => c.asset === a).map((c) => ({ t: c.at, v: c.late })) },
  ]) });
  const tl = (e.timeline || []).slice(0, 60).map((t) => `<div class="rl-event"><span class="rl-event-time">${esc(fmtUtc(t.at))}</span><span class="rl-event-type">${esc(humanize(t.type))}</span><span class="rl-event-comp">${esc(t.asset)}</span>${t.derived ? '<span class="rl-tag" title="Reconstructed from persisted state">derived</span>' : ''}<span class="rl-event-msg">${esc(t.text)}</span></div>`).join('');
  const errs = e.error_history || {};
  return `${head}
    ${section('Per-asset state', `<div class="rl-table-wrap"><table class="rl-table"><thead><tr><th>Asset</th><th>Version</th><th>Eligible rows</th><th>New matured</th><th>Progress to retrain</th><th>Latest close (UTC)</th><th>Late</th><th>Gaps</th><th>Awaiting outcome</th><th>Matured</th><th>Forecast</th><th>Choice</th><th>Flags</th></tr></thead><tbody>${assets}</tbody></table></div><div class="rl-note">${esc(Object.values(e.assets || {})[0]?.threshold_note || '')} Late = first seen after the 30-minute window.</div>`)}
    ${cands || emptyState('No candidate comparison yet')}${cov ? section('Data coverage over time', cov) : ''}
    ${section('Learning activity (derived events are labelled)', tl ? `<div class="rl-events">${tl}</div>` : emptyState('No stored activity'))}
    ${section('Error history', errs.failures?.length ? tableOf(errs.failures) : `<span class="rl-dim">${esc(errs.state === 'unavailable' ? 'The journal could not be read, so failed attempts are unknown.' : 'No failed attempts in the retained journal window.')} ${esc(errs.note)}</span>`)}
    <div class="rl-note">Selection for research is never authorization for live trading. Design: ${esc(e.design?.version)}; production=${esc(String(e.design?.production))}.</div>`;
}

// ---------------------------------------------------------------- validation

export function renderValidation(resp, nowMs = Date.now()) {
  if (!resp) return emptyState('Loading validation…');
  const banner = stateBanner(resp, 'validation data');
  if (banner) return banner;
  const v = resp.data || {};
  if (v.state === 'unavailable') return emptyState('Validation status is not readable from this host', v.message || '');
  const t = v.timing || {};
  const c = v.coverage || {};
  const p = v.pipeline || {};
  const m = v.model || {};
  const sealed = v.sealed !== false;
  const blocks = (c.block_counts || []).map((n, i) => `<div class="rl-blk" title="Block ${i + 1}: ${n} of ${c.block_size} paired forecasts"><div class="rl-blk-bar"><div style="height:${Math.min(100, (n / (c.block_size || 84)) * 100)}%"></div><i style="bottom:${((c.min_required_per_block || 0) / (c.block_size || 84)) * 100}%"></i></div><span>${i + 1}</span></div>`).join('');
  const assets = Object.entries(m.assets || {}).map(([a, x]) => ({ asset: a, 'training cutoff (UTC)': fmtUtc(x.cutoff), 'training rows': x.n, 'event threshold (bp)': isNum(x.threshold) ? x.threshold.toFixed(4) : NA, 'training event rate': isNum(x.rate) ? fmtPct(x.rate, 2) : NA }));
  const health = Object.entries(v.data_health || {}).map(([a, h]) => ({ asset: a, 'candles seen': h.count, 'last close (UTC)': fmtUtc(h.last_close), 'last seen (UTC)': fmtUtc(h.latest_seen), late: h.late, gaps: h.gaps, stale: h.stale ? 'yes' : 'no' }));
  return `${registryBanner(resp)}
    <div class="${sealed ? 'rl-warnbox rl-sealed' : 'rl-warnbox rl-safe'}"><strong>${sealed ? 'Performance is sealed.' : 'Final evaluation published.'}</strong> ${esc(v.sealed_message)}</div>
    <div class="rl-metrics">${metric('Validation stage', v.stage)}${metric('Phase', humanize(t.phase))}${metric('First forecast issue (UTC)', fmtUtc(t.start))}${metric('Final label deadline (UTC)', fmtUtc(t.end))}
      ${metric(t.phase === 'before_start' ? 'Time until first issue' : 'Time remaining', fmtDuration(t.phase === 'before_start' ? t.seconds_until_start : t.seconds_remaining))}
      ${metric('Window elapsed', isNum(t.elapsed_fraction) ? fmtPct(t.elapsed_fraction, 1) : 'Not started')}
      ${metric('Matched paired observations', `${fmtInt(c.matched_pairs)} of ${fmtInt(c.expected_pairs)}`)}${metric('Due so far', fmtInt(c.due_pairs))}
      ${metric('Minimum required coverage', `${fmtInt(c.min_required_overall)} overall (90%) · ${fmtInt(c.min_required_per_block)} per block (80%)`)}
      <div class="rl-metric"><div class="rl-metric-label">Pipeline health</div><div class="rl-metric-value">${chip(p.stale ? 'stale' : p.status === 'error' ? 'failed' : 'healthy')}</div><div class="rl-metric-sub">status “${esc(p.status)}”, last run ${esc(fmtAge(p.age_seconds))} ago</div></div></div>
    ${isNum(t.elapsed_fraction) ? '' : '<div class="rl-note">The holdout window has not opened. Candle counts below are diagnostics from before the first required feature window.</div>'}
    ${section('Overall paired coverage', `${progressBar(c.matched_fraction_of_total, { min: 0.9, label: 'Paired coverage' })}<div class="rl-note">${esc(fmtPct(c.matched_fraction_of_total, 1))} of ${esc(fmtInt(c.expected_pairs))} planned pairs; tick marks the 90% minimum.</div>`)}
    ${section('Coverage by 14-day block (10 blocks of 84; tick = 80% minimum)', `<div class="rl-blks">${blocks}</div>`)}
    ${section('Frozen model', `${kvRows({ name: m.name, version: m.version, 'model SHA-256': m.model_sha256, 'snapshot SHA-256': m.snapshot_sha256, comparator: m.comparator, target: m.target })}${assets.length ? tableOf(assets) : ''}`)}
    ${section('Protocol (authoritative: ' + (v.protocol?.authoritative_source || 'protocol file') + ')', kvRows({ design: v.protocol?.design, target: v.protocol?.target, 'primary comparison': v.protocol?.primary, 'pass criteria': v.protocol?.pass_criteria, 'interim reporting': v.protocol?.interim, 'planned forecast timestamps': v.protocol?.slots, 'step (hours)': v.protocol?.step_hours, promotion: v.protocol?.promotion === false ? 'none' : v.protocol?.promotion }))}
    ${section('Data freshness and observations', `${health.length ? tableOf(health) : NA}<div class="rl-note">${esc(v.data_health_note)}</div>`)}
    ${section('Missing / late observations', valueHtml(c.missing) === NA ? NA : valueHtml(c.missing))}
    ${v.final ? section('Official final result', kvRows(v.final)) : ''}
    <div class="rl-note">This validation is independent of the seven-day Track A research verification and does not use its data.</div>`;
}

// ---------------------------------------------------------------- improvement

export function renderImprovement(resp) {
  if (!resp) return emptyState('Loading improvement analytics…');
  const banner = stateBanner(resp, 'improvement analytics');
  if (banner) return banner;
  const d = resp.data || {};
  const q = (d.questions || []).map((x) => `<div class="rl-q"><div class="rl-q-h">${esc(x.q)}</div><div>${esc(x.answer)}</div>${(x.ids || []).length ? `<div class="rl-dim">${(x.ids || []).map((i) => `<a href="#" data-rl-model="${esc(i)}">${esc(i)}</a>`).join(', ')}</div>` : ''}</div>`).join('');
  const per = (d.per_model || []).map((m) => `<tr><td><a href="#" data-rl-model="${esc(m.id)}">${esc(m.name)}</a><br><span class="rl-dim">${esc(m.family_name)}</span></td>
    <td>${esc(m.activity.versions)} version(s), ${esc(m.activity.evaluations)} evaluation record(s)<br><span class="rl-dim">last eval ${esc(fmtUtc(m.activity.last_evaluation_at))}</span></td>
    <td title="${esc(m.evidence.explanation)}">${esc(m.evidence.label)}<br><span class="rl-dim">n=${esc(fmtInt(m.evidence.sample_size))}${m.evidence.independent ? ' · independent' : ''} · ${esc(fmtInt(m.evidence.live_matured_predictions))} live matured</span></td>
    <td>${verdictChip(m.demonstrated.vs_baseline, m.demonstrated.vs_baseline_label)} <span class="rl-dim">vs ${esc(upTo(24, m.demonstrated.baseline))}</span><br>${m.demonstrated.vs_previous_version ? verdictChip(m.demonstrated.vs_previous_version) : '<span class="rl-dim">no prior version to compare</span>'}
      <span class="rl-dim">independent: ${esc(m.demonstrated.independent)}</span></td></tr>`).join('');
  const mvb = (d.model_vs_baseline || []).filter((r) => isNum(r.delta)).map((r) => ({ model: r.name, metric: r.metric, candidate: humanize(r.candidate || ''), 'model value': isNum(r.model_value) ? num4(r.model_value) : NA, baseline: `${r.baseline_name}: ${isNum(r.baseline_value) ? num4(r.baseline_value) : NA}`, difference: fmtSigned(r.delta), interval: Array.isArray(r.interval95) ? `${fmtSigned(r.interval95[0], 3)} … ${fmtSigned(r.interval95[1], 3)}` : 'none', verdict: humanize(r.status || '') }));
  const vc = (d.version_comparison || []).map((m) => {
    const pts = m.points.filter((p) => isNum(p.candidate_value));
    return `<div class="rl-vc"><div class="rl-sec-title">${esc(m.name)} — ${esc(m.metric)} (${esc(dirText(m.direction))})</div>${pts.length ? tableOf(m.points.map((p) => ({ version: p.version, 'at (UTC)': fmtUtc(p.at), candidate: num4(p.candidate_value), baseline: num4(p.baseline_value), 'same observations as previous': p.comparable_to_previous == null ? 'n/a (first)' : p.comparable_to_previous ? 'yes' : 'no' }))) : NA}${pts.length < 2 ? '<div class="rl-note">A single version cannot show improvement.</div>' : ''}</div>`;
  }).join('');
  const byAsset = (d.by_asset || []).length ? tableOf(d.by_asset.map((r) => ({ model: r.model_id, asset: r.asset, metric: r.metric, model: num4(r.model_value), baseline: num4(r.baseline_value), difference: fmtSigned(r.delta), n: r.n }))) : NA;
  const cal = d.calibration;
  const calHtml = cal?.state === 'available' ? calibrationPlot({ title: 'Forecast vs observed frequency (live matured forecasts)', bins: cal.bins }) + `<div class="rl-note">${esc(cal.note)}</div>` : `<span class="rl-dim">${esc(cal?.note || 'No data.')}</span>`;
  const err = d.error_distribution;
  const errHtml = err?.state === 'available' ? histogram({ title: 'Forecast error (prediction − outcome)', bins: err.bins.map((b) => ({ label: b.lo.toFixed(1), n: b.n })) }) : `<span class="rl-dim">${esc(err?.note || 'No data.')}</span>`;
  const cov = lineChart({ title: 'Late candles per engine cycle', series: ['BTC', 'ETH'].map((a, i) => ({ name: a, cls: i ? 'rl-c-b2' : 'rl-c-b1', points: (d.data_coverage || []).filter((c) => c.asset === a).map((c) => ({ t: c.at, v: c.late })) })) });
  const act = (d.activity || []).length ? tableOf(d.activity.map((a) => ({ 'day (UTC)': a.day, 'training runs': a.training_runs, 'evaluation records': a.evaluations, 'engine cycles': a.cycles, 'forecasts issued': a.forecasts }))) : NA;
  const drift = (d.drift_history || []).length ? tableOf(d.drift_history.map((x) => ({ model: x.model_id, version: x.version, 'at (UTC)': fmtUtc(x.at), 'largest feature shift': isNum(x.max_shift) ? x.max_shift.toFixed(3) : 'n/a', flags: (x.flags || []).join(', ') || 'none' }))) : NA;
  const dec = (d.decisions || []).length ? tableOf(d.decisions.map((x) => ({ model: x.model_id, version: x.version, 'at (UTC)': fmtUtc(x.at), decision: humanize(x.decision), reason: upTo(100, (x.reasons || [])[0] || '') }))) : NA;
  const fam = (d.families || []).length ? tableOf(d.families.map((f) => ({ family: f.family_name, models: f.models, 'beating baseline': f.beating_baseline, rejected: f.rejected, 'independently validated': f.independently_validated, 'useful value demonstrated': f.useful_predictive_value_demonstrated ? 'yes' : 'not yet' }))) : NA;
  return `${registryBanner(resp)}
    ${(d.notes || []).map((x) => `<div class="rl-note">${esc(x)}</div>`).join('')}
    ${section('Direct answers (computed from the records)', `<div class="rl-qs">${q}</div>`)}
    ${section('Activity, evidence quality and demonstrated improvement — kept separate', `<div class="rl-table-wrap"><table class="rl-table"><thead><tr><th>Model</th><th>Activity (work done)</th><th>Evidence quality</th><th>Demonstrated improvement</th></tr></thead><tbody>${per}</tbody></table></div>`)}
    ${section('Model versus baseline (each metric in its own units; never aggregated)', mvb.length ? tableOf(mvb) : NA)}
    ${section('By model family', fam)}${section('Version comparison', vc || NA)}${section('Performance by asset', byAsset)}
    ${section('Calibration', calHtml)}${section('Forecast error distribution', errHtml)}
    ${section('Performance by market regime', `<span class="rl-dim">${esc(d.by_regime?.note || 'Not available.')}</span>`)}
    ${section('Data coverage over time', cov || '<span class="rl-dim">No coverage history.</span>')}
    ${section('Drift history', drift)}${section('Training and evaluation activity by day', act)}${section('Candidate acceptance and rejection history', dec)}`;
}

export { warnings };
