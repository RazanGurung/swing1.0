// Pure HTML builders for the Research Lab. Every interpolated value goes
// through escapeHtml; published research text is never treated as markup.
// Missing data renders as an explicit unavailable/empty state, never a number.

import { escapeHtml as esc } from '../utils/html.js';
import {
  NA, isNum, fmtInt, fmtNum, fmtPct, fmtBytes, fmtMs, fmtAge, fmtDateTime, fmtTimeOnly, humanize, ageSeconds,
} from './format.js';

// 'models' keeps its id (and the /model-evaluations endpoint) but is the LLM benchmark view.
export const TABS = [
  ['overview', 'Overview'],
  ['activity', 'Activity'],
  ['hypotheses', 'Hypotheses'],
  ['experiments', 'Experiments'],
  ['findings', 'Findings'],
  ['analytical', 'Analytical Models'],
  ['mlengine', 'ML Engine'],
  ['validation', 'Validation'],
  ['improvement', 'Improvement'],
  ['models', 'LLM Evaluations'],
  ['performance', 'Performance'],
  ['intelligence', 'Intelligence Performance'],
  ['analearn', 'Analytical Improvement'],
  ['mllearning', 'ML Improvement'],
  ['paper', 'Paper trading'],
  ['system', 'System'],
];

export const chip = (value, cls = '') =>
  `<span class="rl-chip rl-s-${esc(String(value ?? 'unknown').replace(/[^a-z0-9_-]/gi, ''))} ${cls}">${esc(humanize(value) || NA)}</span>`;

export function emptyState(title, detail = '') {
  return `<div class="rl-empty"><div class="rl-empty-title">${esc(title)}</div>${detail ? `<div class="rl-empty-detail">${esc(detail)}</div>` : ''}</div>`;
}

/** Banner for non-ok API states. Returns '' when data is usable. */
export function stateBanner(resp, noun = 'data') {
  if (!resp) return '';
  switch (resp.state) {
    case 'disabled':
      return emptyState('Research Lab is disabled on this server',
        resp.message || 'Set PEZ_RESEARCH_ENABLED=true and PEZ_RESEARCH_DIR, then restart JEV.');
    case 'unavailable':
      return emptyState(`No ${noun} published`, resp.message || 'The research service has not published this yet.');
    case 'invalid':
      return emptyState(`Published ${noun} was rejected`, resp.message || 'The published file failed validation.');
    default:
      return '';
  }
}

export function freshnessNote(resp, nowMs) {
  const f = resp?.freshness;
  if (!f || !f.generated_at) return '';
  const age = isNum(f.age_seconds) ? f.age_seconds + Math.max(0, (nowMs - (resp.__fetchedAt ?? nowMs)) / 1000) : ageSeconds(f.generated_at, nowMs);
  return `<div class="rl-note ${f.stale ? 'rl-warn' : ''}">Published ${esc(fmtDateTime(f.generated_at))} · ${esc(fmtAge(age))} ago${f.stale ? ' · stale' : ''}</div>`;
}

export function kvRows(obj, skip = []) {
  const rows = Object.entries(obj || {}).filter(([k, v]) => !skip.includes(k) && v !== null && v !== undefined && v !== '');
  if (!rows.length) return '';
  return `<dl class="rl-kv">${rows.map(([k, v]) => `<dt>${esc(humanize(k))}</dt><dd>${valueHtml(v)}</dd>`).join('')}</dl>`;
}

/** Render any JSON value safely. Depth-limited so hostile nesting stays cheap. */
export function valueHtml(v, depth = 0) {
  if (v === null || v === undefined) return NA;
  if (typeof v === 'boolean') return v ? 'yes' : 'no';
  if (typeof v === 'number') return esc(fmtNum(v, 6));
  if (typeof v === 'string') return esc(v);
  if (depth >= 3) return esc(JSON.stringify(v).slice(0, 200));
  if (Array.isArray(v)) {
    if (!v.length) return NA;
    return `<ul class="rl-list">${v.slice(0, 50).map((x) => `<li>${valueHtml(x, depth + 1)}</li>`).join('')}${v.length > 50 ? `<li>… ${v.length - 50} more</li>` : ''}</ul>`;
  }
  return kvRows(v) || NA;
}

export function section(title, body) {
  if (!body) return '';
  return `<div class="rl-sec"><div class="rl-sec-title">${esc(title)}</div><div class="rl-sec-body">${body}</div></div>`;
}

export function warnings(item) {
  const w = Array.isArray(item.integrity_warnings) ? item.integrity_warnings : [];
  return w.length ? `<div class="rl-warnbox">${w.map((x) => `<div>${esc(x)}</div>`).join('')}</div>` : '';
}

// ---- Overview ----

export function metric(label, value, { title = '', cls = '' } = {}) {
  const na = value === null || value === undefined || value === NA;
  return `<div class="rl-metric ${na ? 'rl-na' : ''} ${cls}" ${na ? 'title="Unavailable: not published by the research service"' : title ? `title="${esc(title)}"` : ''}>
    <div class="rl-metric-label">${esc(label)}</div><div class="rl-metric-value">${na ? NA : esc(value)}</div></div>`;
}

const SERVICE_LABEL = {
  online: 'Online', stale: 'Stale', unavailable: 'Unavailable', invalid: 'Invalid data', disabled: 'Disabled',
};

export function renderOverview(st, nowMs = Date.now()) {
  if (!st) return emptyState('Loading research status…');
  const banner = st.state === 'disabled' ? stateBanner(st) : '';
  const c = st.counts || {};
  const pub = st.published || {};
  const count = (v) => (isNum(v) ? fmtInt(v) : null);
  const last = st.latest_activity;
  const when = (iso) => (iso ? `${fmtDateTime(iso)} (${fmtAge(ageSeconds(iso, nowMs))} ago)` : null);
  const stage = pub.stage ? String(pub.stage) + (pub.stage_detail ? ` — ${pub.stage_detail}` : '') : null;
  const svc = st.service || 'unavailable';
  const notice = st.state === 'invalid' || st.state === 'unavailable'
    ? `<div class="rl-note rl-warn">${esc(st.message || '')}</div>` : '';
  return `${banner}${notice}
    <div class="rl-metrics">
      <div class="rl-metric"><div class="rl-metric-label">Research system</div><div class="rl-metric-value">${chip(svc)}</div></div>
      ${metric('Active model', pub.active_model || null)}
      ${metric('Current stage', stage)}
      ${metric('Running experiments', count(c.experiments_running))}
      ${metric('Pending experiments', count(c.experiments_pending))}
      ${metric('Completed experiments', count(c.experiments_completed))}
      ${metric('Registered hypotheses', count(c.hypotheses_registered))}
      ${metric('Validated findings', count(c.findings_validated), { title: 'Findings with a full experiment and hypothesis trace' })}
      ${metric('Rejected hypotheses', count(c.hypotheses_rejected))}
      ${metric('Research failures', count(c.research_failures), { title: 'Experiments that ended in failed status' })}
      ${metric('Last data collection', when(pub.last_data_collection_at))}
      ${metric('Last inference', when(pub.last_inference_at))}
    </div>
    <div class="rl-sec"><div class="rl-sec-title">Latest research activity</div>
      <div class="rl-sec-body">${last ? activityRow(last) : emptyState('No activity recorded', 'The research service has not logged any events.')}</div></div>
    <div class="rl-note">Counts are derived from the published registries. “${NA}” means unavailable, which is different from zero.</div>`;
}

// ---- Activity ----

export function activityRow(ev) {
  const refs = [ev.hypothesis_id, ev.experiment_id].filter(Boolean).map((x) => `<span class="rl-ref">${esc(x)}</span>`).join('');
  return `<div class="rl-event" data-seq="${esc(ev.seq)}">
    <span class="rl-event-time" title="${esc(ev.ts)}">${esc(fmtDateTime(ev.ts))}</span>
    <span class="rl-event-type">${esc(ev.type)}</span>
    ${ev.status ? chip(ev.status) : ''}
    <span class="rl-event-comp">${esc(ev.component)}</span>
    ${ev.run_id ? `<span class="rl-ref" title="Run identifier">${esc(ev.run_id)}</span>` : ''}
    ${refs}
    <span class="rl-event-msg">${esc(ev.message || '')}</span>
  </div>`;
}

export function renderActivity(state) {
  const resp = state.resp;
  if (!resp) return emptyState('Loading activity…');
  const banner = stateBanner(resp, 'activity');
  if (banner) return banner;
  const items = state.items || [];
  if (!items.length) return emptyState('No activity recorded', resp.message || '');
  const more = state.nextBeforeSeq
    ? `<button type="button" class="rl-btn" data-rl-more="activity">Load older events</button>`
    : '<div class="rl-note">Start of recorded history.</div>';
  const trunc = resp.window_truncated ? '<div class="rl-note">Only the most recent portion of the event log is searchable.</div>' : '';
  return `<div class="rl-events">${items.map(activityRow).join('')}</div>${more}${trunc}`;
}

// ---- Registries ----

export function pager(resp) {
  const p = resp?.page;
  if (!p || !p.total) return '';
  const from = p.offset + 1;
  const to = Math.min(p.offset + p.limit, p.total);
  return `<div class="rl-pager"><button type="button" class="rl-btn" data-rl-page="prev" ${p.offset <= 0 ? 'disabled' : ''}>Previous</button>
    <span>${esc(from)}–${esc(to)} of ${esc(p.total)}</span>
    <button type="button" class="rl-btn" data-rl-page="next" ${p.next_offset == null ? 'disabled' : ''}>Next</button></div>`;
}

function listWrap(resp, noun, renderItem, openIds) {
  const banner = stateBanner(resp, noun);
  if (banner) return banner;
  if (!resp.items?.length) {
    return emptyState(resp.state === 'empty' ? `No ${noun} registered yet` : `No ${noun} match these filters`, resp.message || '');
  }
  const caveats = (resp.caveats || []).map((x) => `<div class="rl-note">${esc(x)}</div>`).join('');
  const skipped = resp.skipped_invalid ? `<div class="rl-note rl-warn">${esc(resp.skipped_invalid)} malformed record(s) were skipped.</div>` : '';
  return `${caveats}${skipped}<div class="rl-cards">${resp.items.map((it) => renderItem(it, openIds)).join('')}</div>${pager(resp)}`;
}

function card(item, openIds, head, body) {
  const id = String(item.id);
  return `<details class="rl-card" data-rid="${esc(id)}" ${openIds?.has(id) ? 'open' : ''}>
    <summary>${head}</summary><div class="rl-card-body">${warnings(item)}${body}</div></details>`;
}

import { overview as studyOverview, badge as studyBadge, details as studyDetails } from './progress.js';
import { pipeline as hypPipeline } from './hypengine.js';
export function renderHypothesis(h, openIds) {
  const exps = Array.isArray(h.experiment_ids) ? h.experiment_ids : [];
  const head = `<span class="rl-id">${esc(h.id)}</span>${chip(h.status)}<span class="rl-tag" title="An explanation under test; not a validated finding">hypothesis</span>
    ${studyBadge(h.independent)}<span class="rl-card-title">${esc(h.title || 'Untitled hypothesis')}</span>
    <span class="rl-card-meta">${esc(fmtDateTime(h.created_at))}${exps.length ? ` · ${exps.length} experiment${exps.length === 1 ? '' : 's'}` : ''}</span>`;
  const body = [
    section('Research pipeline', hypPipeline(h, h.independent)),
    studyDetails(h.independent),
    section('Testable claim', h.claim ? esc(h.claim) : ''),
    section('Supporting evidence', valueHtml(h.evidence_refs ?? null) === NA ? '' : valueHtml(h.evidence_refs)),
    section('Proposed methodology', h.methodology ? esc(h.methodology) : ''),
    section('Falsification criteria', h.falsification_criteria ? valueHtml(h.falsification_criteria) : ''),
    section('Additional data required', h.required_data ? valueHtml(h.required_data) : ''),
    section('Provenance', kvRows({ originating_model: h.originating_model, prompt_version: h.prompt_version, methodology_version: h.methodology_version, created_at: h.created_at })),
    section('Associated experiments', exps.length ? exps.map((e) => `<span class="rl-ref">${esc(e)}</span>`).join(' ') : ''),
  ].join('');
  return card(h, openIds, head, body || emptyState('No further detail published'));
}

export function renderExperiment(e, openIds) {
  const head = `<span class="rl-id">${esc(e.id)}</span>${chip(e.status)}
    <span class="rl-card-title">${esc(e.title || e.methodology || 'Experiment')}</span>
    <span class="rl-card-meta">${e.hypothesis_id ? `<span class="rl-ref">${esc(e.hypothesis_id)}</span> ` : ''}${esc(fmtDateTime(e.started_at))}</span>`;
  const body = [
    section('Methodology', kvRows({ methodology: e.methodology, methodology_version: e.methodology_version, dataset_ref: e.dataset_ref })),
    section('Timing', kvRows({ created_at: e.created_at, started_at: e.started_at, completed_at: e.completed_at })),
    section('Statistical metrics', valueHtml(e.metrics ?? null) === NA ? '' : valueHtml(e.metrics)),
    section('Results', e.results ? valueHtml(e.results) : ''),
    section('Limitations', e.limitations ? valueHtml(e.limitations) : ''),
    section('Failure', e.failure ? valueHtml(e.failure) : ''),
    section('Reproducibility', e.reproducibility ? valueHtml(e.reproducibility) : ''),
  ].join('');
  return card(e, openIds, head, body || emptyState('No further detail published'));
}

export function renderFinding(f, openIds) {
  const head = `<span class="rl-id">${esc(f.id)}</span>${chip(f.validation)}${chip(f.kind, 'rl-kind')}
    <span class="rl-card-title">${esc(f.title || 'Untitled finding')}</span>
    <span class="rl-card-meta">${esc(fmtDateTime(f.created_at))}</span>`;
  const trace = [f.hypothesis_id, f.experiment_id].filter(Boolean).map((x) => `<span class="rl-ref">${esc(x)}</span>`).join(' ');
  const body = [
    section('Summary', f.summary ? esc(f.summary) : ''),
    section('Traceability', trace || '<span class="rl-warn">No hypothesis/experiment trace.</span>'),
    section('Contradictory evidence', f.contradictions ? valueHtml(f.contradictions) : ''),
    section('Limitations', f.limitations ? valueHtml(f.limitations) : ''),
    section('Recommended next steps', f.recommendations ? valueHtml(f.recommendations) : ''),
  ].join('');
  return card(f, openIds, head, body);
}

export const renderHypotheses = (resp, openIds) => {
  const report=resp?.independent;
  return (resp ? studyOverview(report) : '') + listWrap(resp, 'hypotheses',
    (h, ids) => renderHypothesis({...h, independent:report?.items?.[h.id]}, ids), openIds);
};
export const renderExperiments = (resp, openIds) => listWrap(resp, 'experiments', renderExperiment, openIds);
export const renderFindings = (resp, openIds) => listWrap(resp, 'findings', renderFinding, openIds);

// ---- Models ----

export function renderModels(resp) {
  if (!resp) return emptyState('Loading model evaluations…');
  const banner = stateBanner(resp, 'model evaluations');
  if (banner) return banner;
  if (!resp.items?.length) return emptyState(resp.state === 'empty' ? 'No evaluations recorded yet' : 'No evaluations match these filters');
  const rows = resp.items.map((m) => `<tr>
    <td>${esc(m.model)}</td><td>${esc(m.benchmark)}</td>
    <td class="n">${fmtInt(m.total)}</td><td class="n">${fmtInt(m.passed)}</td><td class="n">${fmtInt(m.failed)}</td>
    <td class="n" title="Technical errors (not reasoning failures)">${fmtInt(m.errors)}</td>
    <td class="n" title="Unscored qualitative responses are not counted as incorrect">${fmtInt(m.unscored)}</td>
    <td class="n" title="passed / (passed + failed)">${isNum(m.accuracy_scored) ? fmtPct(m.accuracy_scored) : (isNum(m.scored) && m.scored === 0 ? 'no scored' : NA)}</td>
    <td class="n">${fmtPct(m.technical_error_rate)}</td>
    <td class="n">${m.latency_ms && typeof m.latency_ms === 'object' ? `${fmtMs(m.latency_ms.p50)} / ${fmtMs(m.latency_ms.p95)}` : fmtMs(m.latency_ms)}</td>
    <td>${esc(m.model_digest ? String(m.model_digest).slice(0, 12) : NA)}</td>
    <td>${m.prompt_config ? `<span title="${esc(typeof m.prompt_config === 'string' ? m.prompt_config : JSON.stringify(m.prompt_config))}">${esc(typeof m.prompt_config === 'string' ? m.prompt_config.slice(0, 24) : 'config')}</span>` : NA}</td>
    ${m.integrity_warnings ? `<td>${warnings(m)}</td>` : '<td></td>'}
  </tr>`).join('');
  const caveats = (resp.caveats || []).map((x) => `<div class="rl-note">${esc(x)}</div>`).join('');
  return `${caveats}<div class="rl-table-wrap"><table class="rl-table"><thead><tr>
    <th>Model</th><th>Benchmark</th><th>N</th><th>Passed</th><th>Failed</th><th>Errors</th><th>Unscored</th>
    <th>Accuracy (scored)</th><th>Error rate</th><th>Latency p50 / p95</th><th>Digest</th><th>Prompt</th><th></th></tr></thead>
    <tbody>${rows}</tbody></table></div>${pager(resp)}`;
}

// ---- Performance ----

export const PERFORMANCE_METRICS = [
  ['precision', 'Precision', 'pct'], ['recall', 'Recall', 'pct'], ['f1', 'F1 score', 'num'],
  ['accuracy', 'Accuracy', 'pct'], ['specificity', 'Specificity', 'pct'],
  ['false_positive_rate', 'False-positive rate', 'pct'], ['false_negative_rate', 'False-negative rate', 'pct'],
  ['calibration', 'Probability calibration', 'num'], ['brier_score', 'Brier score', 'num'],
  ['net_expectancy', 'Net expectancy', 'num'], ['profit_factor', 'Profit factor', 'num'],
  ['max_drawdown', 'Maximum drawdown', 'pct'], ['risk_adjusted_return', 'Risk-adjusted performance', 'num'],
  ['sample_size', 'Sample size', 'int'],
];

function fmtMetric(kind, v) {
  if (!isNum(v)) return null;
  return kind === 'pct' ? fmtPct(v) : kind === 'int' ? fmtInt(v) : fmtNum(v, 4);
}

export function renderPerformance(resp) {
  if (!resp) return emptyState('Loading performance…');
  const banner = stateBanner(resp, 'performance metrics');
  const metrics = resp.data?.metrics && typeof resp.data.metrics === 'object' ? resp.data.metrics : {};
  const any = Object.keys(metrics).length > 0;
  if (banner) return banner + metricGrid({}, false);
  const regimes = Array.isArray(resp.data?.by_regime) ? resp.data.by_regime : [];
  return `${any ? '' : emptyState('No performance metrics yet', 'No experiments or hypothetical trades have produced results.')}
    ${metricGrid(metrics, true)}
    ${regimes.length ? section('Performance by market regime', tableOf(regimes)) : ''}
    <div class="rl-note">Metrics shown here are computed by the research service from recorded experiments. Unimplemented metrics are shown as not computed.</div>`;
}

function metricGrid(metrics) {
  return `<div class="rl-metrics">${PERFORMANCE_METRICS.map(([key, label, kind]) => {
    const m = metrics[key];
    const value = isNum(m) ? m : (m && typeof m === 'object' ? m.value : null);
    const text = fmtMetric(kind, value);
    const ci = m && typeof m === 'object' && isNum(m.ci_low) && isNum(m.ci_high)
      ? `<div class="rl-metric-sub">CI ${esc(fmtMetric(kind, m.ci_low))} – ${esc(fmtMetric(kind, m.ci_high))}${isNum(m.n) ? ` · n=${esc(fmtInt(m.n))}` : ''}</div>` : '';
    return `<div class="rl-metric ${text ? '' : 'rl-na'}"><div class="rl-metric-label">${esc(label)}</div>
      <div class="rl-metric-value">${text ? esc(text) : 'Not computed'}</div>${ci}</div>`;
  }).join('')}</div>`;
}

export function tableOf(rows, maxCols = 8) {
  if (!Array.isArray(rows) || !rows.length) return '';
  const cols = [];
  for (const r of rows.slice(0, 50)) {
    for (const k of Object.keys(r || {})) if (!cols.includes(k) && cols.length < maxCols) cols.push(k);
  }
  return `<div class="rl-table-wrap"><table class="rl-table"><thead><tr>${cols.map((c) => `<th>${esc(humanize(c))}</th>`).join('')}</tr></thead>
    <tbody>${rows.slice(0, 200).map((r) => `<tr>${cols.map((c) => `<td>${valueHtml(r?.[c])}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}

// ---- Paper trading ----

export function renderPaper(resp) {
  const banner = `<div class="rl-warnbox rl-safe"><strong>Simulation only.</strong> Real order execution is disabled in the Research Lab. Nothing here can place, sign or cancel an order.</div>`;
  if (!resp) return banner + emptyState('Loading paper-trading research…');
  const stateMsg = stateBanner(resp, 'paper-trading results');
  const d = resp.data || {};
  const has = (k) => Array.isArray(d[k]) && d[k].length;
  const parts = [
    isNum(d.equity) ? `<div class="rl-metrics">${metric('Hypothetical equity', fmtNum(d.equity, 2))}</div>` : '',
    has('open_positions') ? section('Open simulated positions', tableOf(d.open_positions)) : '',
    has('closed_trades') ? section('Closed simulated trades', tableOf(d.closed_trades)) : '',
    d.assumptions ? section('Cost and slippage assumptions', valueHtml(d.assumptions)) : '',
    has('abstentions') ? section('Reasons for abstaining', tableOf(d.abstentions)) : '',
    has('postmortems') ? section('Trade postmortems', tableOf(d.postmortems)) : '',
  ].join('');
  const shown = parts.trim() ? parts : (stateMsg ? '' : emptyState('No simulated trades yet', 'Paper-trading results will appear once the research engine records hypothetical trades.'));
  return banner + stateMsg + shown + `<div class="rl-note">Planned: hypothetical equity, open/closed simulated trades, entry/exit conditions, expected vs realized outcomes, costs, slippage, abstentions and postmortems.</div>`;
}

// ---- System ----

function meter(used, total) {
  if (!isNum(used) || !isNum(total) || total <= 0) return '';
  const pct = Math.min(100, Math.max(0, (used / total) * 100));
  return `<div class="rl-meter" role="meter" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct.toFixed(0)}"><div style="width:${pct.toFixed(1)}%"></div></div>`;
}

function resourceBlock(label, used, total) {
  if (!isNum(used) && !isNum(total)) return metric(label, null);
  return `<div class="rl-metric"><div class="rl-metric-label">${esc(label)}</div>
    <div class="rl-metric-value">${esc(fmtBytes(used))} <span class="rl-dim">/ ${esc(fmtBytes(total))}</span></div>${meter(used, total)}</div>`;
}

export function renderSystem(res, sources, status) {
  if (!res && !sources) return emptyState('Loading system health…');
  const p = res?.published || {};
  const o = res?.ollama || status?.ollama || {};
  const ollamaText = !o.configured ? null : o.reachable === true ? 'Reachable' : o.error === 'misconfigured' ? 'Misconfigured URL' : 'Unreachable';
  const loaded = Array.isArray(o.loaded_models) ? o.loaded_models : [];
  const gpu = p.gpu && typeof p.gpu === 'object' ? p.gpu : null;
  const queue = status?.published?.queue;
  const list = Array.isArray(sources?.data?.sources) ? sources.data.sources : [];
  const srcBanner = sources && sources.state !== 'ok' && sources.state !== 'empty' ? stateBanner(sources, 'data-source status') : '';
  return `<div class="rl-metrics">
      <div class="rl-metric"><div class="rl-metric-label">JEV backend</div><div class="rl-metric-value">${chip(res?.backend?.status === 'ok' ? 'online' : 'unavailable')}</div></div>
      <div class="rl-metric"><div class="rl-metric-label">Research service</div><div class="rl-metric-value">${chip(status?.service || 'unavailable')}</div></div>
      ${metric('Ollama', ollamaText)}
      ${metric('Active model', status?.published?.active_model || null)}
      ${metric('CPU usage', isNum(p.cpu_percent) ? `${fmtNum(p.cpu_percent, 0)}%` : null)}
      ${resourceBlock('Memory', p.memory?.used_bytes, p.memory?.total_bytes)}
      ${gpu ? (gpu.available === false ? metric('GPU', 'Not available') : resourceBlock('GPU memory', gpu.memory_used_bytes, gpu.memory_total_bytes)) : metric('GPU', null)}
      ${resourceBlock('Storage', p.storage?.used_bytes, p.storage?.total_bytes)}
      ${metric('Job queue', queue && typeof queue === 'object' ? `${fmtInt(queue.running)} running · ${fmtInt(queue.pending)} pending` : null)}
    </div>
    ${loaded.length ? section('Models loaded in Ollama', tableOf(loaded.map((m) => ({ name: m.name, size: fmtBytes(m.size_bytes), vram: fmtBytes(m.size_vram_bytes), expires_at: m.expires_at })))) : ''}
    ${res ? freshnessNote({ ...res }, Date.now()) : ''}
    <div class="rl-sec"><div class="rl-sec-title">Data sources</div><div class="rl-sec-body">
      ${srcBanner || (list.length ? tableOf(list) : emptyState('No data sources reported', 'A source is only listed once the collector publishes its status. Planned exchanges are not assumed connected.'))}
    </div></div>
    <div class="rl-note">Host metrics are published by the research service; the JEV server does not sample the host on each request.</div>`;
}

export { fmtTimeOnly };
