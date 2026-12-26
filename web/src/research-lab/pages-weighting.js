// Dynamic Model Weighting pages. Shadow mode only: Central Intelligence's own recorded weights stay the only active ones.
// Everything comes from the weighting engine's published snapshots; absent evidence is shown as such, never as zero.
import {
  esc, na, ABSENT, tile, tiles, sec, note, info, warn, empty, pill, table, progress, staleNote, stateGate, num, utc,
} from './ui-kit.js';
import { humanize, isNum, fmtInt, NA } from './format.js';

const MEMBERS = ['price', 'activity', 'combined', 'structure', 'levels', 'volume_reference'];
const VERDICT_TONE = { RESEARCH_ACCEPTED: 'good', PREDICTIVE_IMPROVEMENT: 'good', SHADOW_TESTING: 'active', DEGRADED: 'bad', INTEGRITY_FAILURE: 'bad', RESEARCH_REJECTED: 'bad' };
const STATE_TONE = { STABLE: 'neutral', IMPROVING: 'active', WATCHLIST: 'warn', DECLINING: 'warn', DEGRADED: 'bad', RECOVERING: 'active', INSUFFICIENT_EVIDENCE: 'neutral', INTEGRITY_BLOCKED: 'bad' };
const SCOPE = 'Shadow mode only. Nothing here changes Central Intelligence, an order, a leverage or a position size.';
const items = (r) => (Array.isArray(r?.items) ? r.items : []);
const pillOf = (v, map = VERDICT_TONE) => (v ? pill(humanize(String(v).toLowerCase()), map[v] || 'neutral') : na(ABSENT.awaiting));
const when = (v) => (v ? esc(utc(v)) : esc(NA));
const w = (v) => (isNum(v) ? esc(`${(v * 100).toFixed(1)}%`) : na(ABSENT.unavailable));
const p4 = (v) => (isNum(v) ? esc(v.toFixed(4)) : na(ABSENT.unavailable));
const label = (id) => humanize(id);

const policyName = (id) => String(id || '').replace(/@\d+$/, '').replace(/_/g, ' ');

/** The shadow policy to display next to the incumbent: the champion if one exists, otherwise the equal-family benchmark. */
function chosen(cur) {
  const asset = cur;
  if (asset?.shadow_champion && asset.policies?.[asset.shadow_champion]) return asset.shadow_champion;
  return asset?.policies?.['equal_family@1'] ? 'equal_family@1' : Object.keys(asset?.policies || {})[0];
}

// ------------------------------------------------------------------ overview

export function wtOverview(ctx) {
  const resp = ctx.api.wtSummary;
  const g = stateGate(resp, 'dynamic weighting summary');
  if (g) return g;
  const s = resp.data;
  const c = s.counts || {};
  const e = s.engine || {};
  const cur = ctx.api.wtCurrent?.data?.assets;
  const assetBlock = (asset) => {
    const a = cur?.[asset];
    if (!a?.incumbent) return sec(asset, empty('No Central decision observed yet'));
    const inc = a.incumbent;
    const pid = chosen(a);
    const d = a.policies?.[pid];
    return sec(`${asset} — next target ${utc(inc.target_open)}`, `
      <div class="rl-facts"><div><span class="rl-dim">Central (active)</span> ${esc(inc.central_decision)} · P(up) ${p4(inc.central_p)}</div>
      <div><span class="rl-dim">Shadow policy shown</span> ${esc(policyName(pid) || NA)} ${a.shadow_champion ? pill('champion', 'good') : pill('benchmark', 'neutral')}</div>
      <div><span class="rl-dim">Shadow P(up)</span> ${d ? p4(d.p_combined) : na(ABSENT.awaiting)}</div>
      <div><span class="rl-dim">Shadow action</span> ${d ? esc(d.action + (d.abstain_reason ? ` (${humanize(d.abstain_reason.toLowerCase())})` : '')) : esc(NA)}</div>
      <div><span class="rl-dim">Eligible / excluded models</span> ${d ? esc(`${(d.eligible || []).length} / ${Object.keys(d.excluded || {}).length}`) : esc(NA)}</div>
      <div><span class="rl-dim">Model agreement</span> ${d ? esc(humanize(String(d.disagreement_class || '').toLowerCase())) : esc(NA)}</div>
      <div><span class="rl-dim">Effective models</span> ${d && isNum(d.effective_models) ? esc(d.effective_models.toFixed(2)) : esc(NA)}</div>
      <div><span class="rl-dim">Frozen at</span> ${when(inc.frozen_at)}</div></div>`,
    'Active weights are Central’s recorded ones; shadow weights are an experiment registered before the outcome is known.');
  };
  return `${staleNote(resp, 'Weighting data')}
    ${info(`${String(s.conclusion || 'INSUFFICIENT_EVIDENCE').replace(/_/g, ' ')}. ${SCOPE}`)}
    ${tiles([
    tile('Central decisions observed', esc(fmtInt(c.observations)), `${fmtInt(s.settled_decisions)} settled`), tile('Shadow decisions', esc(fmtInt(c.shadow_decisions)), 'Registered before the target opened'),
    tile('Missed opportunities', esc(fmtInt(c.missed_opportunities)), 'Recorded, never reconstructed'), tile('Policies', esc(fmtInt(s.policies)), `${fmtInt(s.accepted)} research-accepted`),
    tile('Completed reviews', esc(fmtInt(c.statistical_reviews)), 'Fixed-window, independent'), tile('Lessons recorded', esc(fmtInt(c.research_memory)), 'From completed reviews')])}
    ${assetBlock('BTC')}${assetBlock('ETH')}
    ${sec('Engine', `<div class="rl-facts"><div><span class="rl-dim">Software</span> ${esc(e.software || NA)}</div><div><span class="rl-dim">Protocol</span> ${esc(e.protocol || NA)}</div>
      <div><span class="rl-dim">Last successful run</span> ${when(e.last_success)}</div><div><span class="rl-dim">Next expected run</span> ${when(e.next_expected?.at)}</div></div>
      ${e.stale ? info('The engine has not completed a run recently; this data may be out of date.') : ''}`)}`;
}

// ------------------------------------------------------------------ weight comparison

export function wtWeights(ctx) {
  const resp = ctx.api.wtCurrent;
  const g = stateGate(resp, 'current weights');
  if (g) return g;
  return ['BTC', 'ETH'].map((asset) => {
    const a = resp.data.assets?.[asset];
    if (!a?.incumbent) return sec(asset, empty('No Central decision observed yet'));
    const inc = a.incumbent;
    const all = Object.keys(a.policies || {}).filter((p) => a.policies[p] && p !== 'central_replica@1');
    // Wide comparison stays readable: the champion (if any) and the two benchmarks; every policy is still listed below.
    const shown = [a.shadow_champion, 'equal_family@1', 'equal_member@1'].filter((p, i, arr) => p && all.includes(p) && arr.indexOf(p) === i);
    const cols = shown.map((p) => ({ id: p, d: a.policies[p] }));
    const everyone = all.length ? `<details class="rl-detail"><summary>All ${esc(all.length)} shadow policies for this decision</summary>${table({ id: `wt-all-${asset}`, rows: all.map((p) => ({ id: p, ...a.policies[p] })), cols: [
      { key: 'id', label: 'Policy', fmt: (r) => esc(policyName(r.id)) }, { key: 'p_combined', label: 'Shadow P(up)', num: true, fmt: (r) => p4(r.p_combined) },
      { key: 'action', label: 'Action', fmt: (r) => esc(r.action + (r.abstain_reason ? ` (${humanize(String(r.abstain_reason).toLowerCase())})` : '')) },
      { key: 'effective_models', label: 'Effective models', num: true, fmt: (r) => (isNum(r.effective_models) ? esc(r.effective_models.toFixed(2)) : esc(NA)) },
      { key: 'disagreement_class', label: 'Agreement', fmt: (r) => esc(humanize(String(r.disagreement_class || '').toLowerCase())) }] })}</details>` : '';
    const rows = MEMBERS.map((m) => ({ m, incumbent: inc.central_weights?.[m], p: inc.inputs?.[m]?.p, v: inc.inputs?.[m]?.v, n: inc.central_samples?.[m] }));
    const head = `<tr><th>Model</th><th class="n">Version</th><th class="n">Original P(up)</th><th class="n">Samples (Central)</th><th class="n">Central (active)</th>${cols.map((c) => `<th class="n" title="Shadow only">${esc(policyName(c.id))}</th>`).join('')}</tr>`;
    const body = rows.map((r) => `<tr><td>${esc(label(r.m))}</td><td class="n">${esc(r.v ?? NA)}</td><td class="n">${p4(r.p)}</td><td class="n">${isNum(r.n) ? esc(fmtInt(r.n)) : esc(NA)}</td><td class="n">${w(r.incumbent)}</td>` +
      `${cols.map((c) => `<td class="n">${c.d?.weights && isNum(c.d.weights[r.m]) ? w(c.d.weights[r.m]) : na(ABSENT.notApplicable, 'Excluded from this decision or no decision registered')}</td>`).join('')}</tr>`).join('');
    const foot = `<tr><td><strong>Combined P(up)</strong></td><td></td><td></td><td></td><td class="n">${p4(inc.central_p)}</td>${cols.map((c) => `<td class="n">${c.d ? p4(c.d.p_combined) : na(ABSENT.awaiting)}</td>`).join('')}</tr>
      <tr><td>Action</td><td></td><td></td><td></td><td class="n">${esc(inc.central_decision)}</td>${cols.map((c) => `<td class="n">${c.d ? esc(c.d.action) : esc(NA)}</td>`).join('')}</tr>`;
    const why = cols.filter((c) => c.d?.explanation && Object.keys(c.d.explanation).length).map((c) => `<details class="rl-detail"><summary>Why ${esc(policyName(c.id))} weighted each model this way</summary>
      ${table({ id: `wt-why-${asset}-${c.id}`, rows: Object.entries(c.d.explanation).map(([m, x]) => ({ m, ...x })), cols: [
    { key: 'm', label: 'Model', fmt: (r) => esc(label(r.m)) }, { key: 'status', label: 'Evidence status', fmt: (r) => esc(humanize(String(r.status || '').toLowerCase())) },
    { key: 'settled_observations', label: 'Settled observations', num: true }, { key: 'previous_weight', label: 'Previous', num: true, fmt: (r) => w(r.previous_weight) },
    { key: 'proposed_weight', label: 'Proposed', num: true, fmt: (r) => w(r.proposed_weight) }, { key: 'final_weight', label: 'Final', num: true, fmt: (r) => w(r.final_weight) },
    { key: 'adjustments', label: 'Adjustments', fmt: (r) => esc((r.adjustments || []).map((x) => humanize(x.toLowerCase())).join(', ') || 'none') }] })}
      <div class="rl-note">${esc(`Evidence cutoff ${c.d.evidence_cutoff ? utc(c.d.evidence_cutoff) : NA}. ${c.d.fallback ? `Fallback: ${c.d.fallback}.` : 'No fallback was needed.'}`)}</div></details>`).join('');
    return sec(`${asset} — target ${utc(inc.target_open)}`, `<div class="rl-table-wrap"><table class="rl-table"><thead>${head}</thead><tbody>${body}${foot}</tbody></table></div>${why}${everyone}`,
      'Central’s column is what is active. Shadow columns were registered before the outcome and cannot be edited afterwards.');
  }).join('') + note(SCOPE);
}

// ------------------------------------------------------------------ reliability, calibration, redundancy

const cellColor = (r) => {
  if (!isNum(r)) return '';
  const a = Math.min(1, Math.abs(r));
  return `style="background:${r >= 0 ? `rgba(230,140,40,${(a * 0.55).toFixed(2)})` : `rgba(70,140,230,${(a * 0.55).toFixed(2)})`}"`;
};

export function wtReliability(ctx) {
  const resp = ctx.api.wtReliability;
  const g = stateGate(resp, 'reliability estimates');
  if (g) return g;
  const corr = ctx.api.wtCorr?.data?.assets || {};
  return ['BTC', 'ETH'].map((asset) => {
    const rows = (resp.data.assets?.[asset] || []).filter((x) => x.window === 'lifetime' || x.window === 'recent');
    const det = resp.data.deterioration?.[asset] || {};
    const matrix = corr[asset];
    const members = matrix?.members || MEMBERS;
    const pairs = new Map((matrix?.pairs || []).flatMap((p) => [[`${p.a}|${p.b}`, p], [`${p.b}|${p.a}`, p]]));
    const heat = matrix ? `<div class="rl-table-wrap"><table class="rl-table"><thead><tr><th></th>${members.map((m) => `<th class="n">${esc(label(m))}</th>`).join('')}</tr></thead><tbody>${members.map((a) => `<tr><th>${esc(label(a))}</th>${members.map((b) => {
      if (a === b) return '<td class="n">1.00</td>';
      const p = pairs.get(`${a}|${b}`);
      if (!p || p.forecast_correlation == null) return `<td class="n" title="${esc(p?.matched ?? 0)} matched observations">${na(ABSENT.insufficient, 'Not enough matched observations; this is not zero correlation')}</td>`;
      return `<td class="n" ${cellColor(p.forecast_correlation)} title="n=${esc(p.matched)}; error correlation ${isNum(p.error_correlation) ? p.error_correlation.toFixed(2) : 'n/a'}">${esc(p.forecast_correlation.toFixed(2))}${p.redundant ? ' ●' : ''}</td>`;
    }).join('')}</tr>`).join('')}</tbody></table></div>` : empty('No correlation estimate yet');
    return sec(`${asset} model reliability`, rows.length ? table({ id: `wt-rel-${asset}`, rows, cols: [
      { key: 'member', label: 'Model', fmt: (r) => esc(label(r.member)) }, { key: 'version', label: 'Version', num: true }, { key: 'window', label: 'Window', fmt: (r) => esc(humanize(r.window)) },
      { key: 'n', label: 'Settled', num: true }, { key: 'effective_n', label: 'Effective n', num: true, fmt: (r) => (isNum(r.effective_n) ? esc(r.effective_n.toFixed(0)) : na(ABSENT.unavailable)), title: 'Reduced when consecutive outcomes are correlated' },
      { key: 'brier', label: 'Brier', num: true, fmt: (r) => p4(r.brier) }, { key: 'skill_vs_coin', label: 'Skill vs 50/50', num: true, fmt: (r) => (isNum(r.skill_vs_coin) ? esc(r.skill_vs_coin.toFixed(4)) : na(ABSENT.insufficient)), title: 'Positive beats a constant 0.5 forecast (Brier 0.25)' },
      { key: 'calibration_slope', label: 'Calibration slope', num: true, fmt: (r) => (isNum(r.calibration_slope) ? esc(r.calibration_slope.toFixed(2)) : na(ABSENT.insufficient)), title: '1.0 is calibrated; below 1 is overconfident' },
      { key: 'ece', label: 'ECE', num: true, fmt: (r) => (isNum(r.ece) ? esc(r.ece.toFixed(3)) : na(ABSENT.insufficient)) },
      { key: 'state', label: 'Research state', fmt: (r) => (r.window === 'lifetime' && det[r.member] ? pillOf(det[r.member].state, STATE_TONE) : esc('')), sort: () => '' }] }) : empty('No reliability estimate yet', 'Estimates appear once Central has settled decisions.'),
    'Windows are counted in settled 4-hour decisions. Missing estimates stay unavailable and are never treated as zero skill.') +
      sec(`${asset} forecast correlation (redundancy)`, heat, '● marks near-duplicate forecasts. Hover a cell for sample size and error correlation. Insufficient evidence is not zero correlation.');
  }).join('');
}

// ------------------------------------------------------------------ regimes

export function wtRegimes(ctx) {
  const resp = ctx.api.wtRegimes;
  const g = stateGate(resp, 'regime weighting status');
  if (g) return g;
  const d = resp.data;
  return `${info(`Regime-conditioned weighting: ${String(d.status || 'NOT_CONNECTED').replace(/_/g, ' ')}.`)}
    ${sec('Market Regime Intelligence integration', `<div class="rl-facts"><div><span class="rl-dim">Status</span> ${esc(humanize(String(d.integration?.status || 'not_connected')))}</div>
      <div><span class="rl-dim">Detail</span> ${esc(d.integration?.detail || NA)}</div></div>`, d.note || '')}
    ${empty('No regime weighting matrix', 'A regime × model weight matrix is shown only after a regime snapshot is published and enough regime-specific outcomes exist. Nothing is simulated.')}`;
}

// ------------------------------------------------------------------ comparison and leaderboard

export function wtCompare(ctx) {
  const resp = ctx.api.wtPolicies;
  const g = stateGate(resp, 'weighting policies');
  if (g) return g;
  const rows = items(resp);
  const cmp = ctx.api.wtComparisons?.data;
  const best = (r) => r.interim || {};
  return `${staleNote(resp, 'Weighting data')}
    ${info('Interim figures below are descriptive. Only a completed fixed-window review is a verdict, and a simpler method may legitimately stay ahead.')}
    ${table({ id: 'wt-board', rows, emptyText: 'No policies.', cols: [
    { key: 'id', label: 'Policy', fmt: (r) => esc(policyName(r.id)) }, { key: 'role', label: 'Role', fmt: (r) => esc(humanize(r.role)) },
    { key: 'settled', label: 'Settled shadow decisions', num: true, fmt: (r) => esc(fmtInt(r.settled)) },
    { key: 'brier', label: 'Brier (interim)', num: true, fmt: (r) => (isNum(best(r).brier_policy) ? p4(best(r).brier_policy) : na(ABSENT.insufficient)), sort: (r) => best(r).brier_policy },
    { key: 'gain', label: 'Gain vs Central', num: true, title: 'Positive means a lower Brier score than Central on the same slots', fmt: (r) => (isNum(best(r).gain) ? esc(`${best(r).gain >= 0 ? '+' : '−'}${Math.abs(best(r).gain).toFixed(5)}`) : na(ABSENT.insufficient)), sort: (r) => best(r).gain },
    { key: 'ci', label: '95% interval', fmt: (r) => (best(r).ci ? esc(`${best(r).ci[0].toFixed(5)} … ${best(r).ci[1].toFixed(5)}`) : na(ABSENT.insufficient)), sort: () => '' },
    { key: 'coverage', label: 'Calls vs Central', num: true, fmt: (r) => (r.coverage?.ratio != null ? esc(`${(r.coverage.ratio * 100).toFixed(0)}%`) : na(ABSENT.insufficient)), sort: (r) => r.coverage?.ratio },
    { key: 'missed', label: 'Missed', num: true }, { key: 'verdict', label: 'Status', fmt: (r) => pillOf(r.verdict), sort: (r) => r.verdict }] })}
    ${sec('Net paper performance and drawdown', empty('Not connected', cmp?.financial?.detail || 'No counterfactual execution is simulated; historical simulated results are never shown as paper PnL.'))}
    ${sec('Completed independent reviews', (cmp?.reviews || []).length ? table({ id: 'wt-reviews', rows: cmp.reviews, cols: [
    { key: 'policy_id', label: 'Policy', fmt: (r) => esc(policyName(r.policy_id)) }, { key: 'verdict', label: 'Verdict', fmt: (r) => pillOf(r.verdict) },
    { key: 'gain', label: 'Gain', num: true, fmt: (r) => (isNum(r.summary?.gain) ? esc(r.summary.gain.toFixed(5)) : esc(NA)), sort: (r) => r.summary?.gain },
    { key: 'n', label: 'Decisions', num: true, fmt: (r) => esc(fmtInt(r.summary?.n)), sort: (r) => r.summary?.n }, { key: 'reason', label: 'Reason' },
    { key: 'reviewed_at', label: 'Reviewed (UTC)', fmt: (r) => when(r.reviewed_at) }] }) : empty('No review has completed', 'Each policy is judged once, after its fixed window of weekly blocks has settled.'))}
    ${sec('Historical reconstruction (not prospective)', (cmp?.historical_reconstruction || []).length ? table({ id: 'wt-hist', rows: cmp.historical_reconstruction, cols: [
    { key: 'policy_id', label: 'Policy', fmt: (r) => esc(policyName(r.policy_id)) }, { key: 'provenance', label: 'Provenance', fmt: (r) => pill('Historical reconstruction', 'warn') },
    { key: 'gain', label: 'Gain vs Central', num: true, fmt: (r) => (isNum(r.summary?.gain) ? esc(r.summary.gain.toFixed(5)) : esc(NA)), sort: (r) => r.summary?.gain },
    { key: 'n', label: 'Decisions', num: true, fmt: (r) => esc(fmtInt(r.summary?.n)), sort: (r) => r.summary?.n }] }) : empty('No historical reconstruction yet', 'It requires enough settled history; it is always shown separately from prospective shadow evidence.'))}`;
}

// ------------------------------------------------------------------ learning and verification

const WIN = [['last_24_hours', '24 hours'], ['last_7_days', '7 days'], ['last_30_days', '30 days'], ['last_90_days', '90 days'], ['lifetime', 'Lifetime']];
const cell = (v) => {
  if (v === null || v === undefined) return na(ABSENT.unavailable);
  if (typeof v === 'object') return esc(Object.entries(v).map(([k, n]) => `${humanize(k)}: ${n}`).join(', ') || '0');
  return esc(String(v));
};

export function wtLearning(ctx) {
  const l = ctx.api.wtLearning;
  const pf = ctx.api.wtPerf;
  const g = stateGate(l, 'weighting research memory');
  if (g) return g;
  const entries = l.data.entries || [];
  const verify = pf && !stateGate(pf, '') ? `${sec('Independent improvement verification', `<div>${info(`${String(pf.data.conclusion || '').replace(/_/g, ' ')}. ${pf.data.conclusion_note || ''}`)}</div>
    <div class="rl-table-wrap"><table class="rl-table"><thead><tr><th>Question</th>${WIN.map(([, t]) => `<th class="n">${esc(t)}</th>`).join('')}</tr></thead><tbody>${(pf.data.questions || []).map((q) =>
    `<tr><td>${esc(q.question)}</td>${WIN.map(([k]) => `<td class="n">${q.metric ? cell(pf.data.windows?.[k]?.[q.metric]) : na(ABSENT.insufficient, 'Needs evidence that does not exist yet')}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`)}` : '';
  return `${staleNote(l, 'Weighting data')}
    ${entries.length ? table({ id: 'wt-memory', rows: entries, cols: [
    { key: 'recorded_at', label: 'Recorded (UTC)', fmt: (r) => when(r.recorded_at) }, { key: 'kind', label: 'Approach', fmt: (r) => esc(humanize(r.kind)) },
    { key: 'finding', label: 'Finding' }, { key: 'evidence_n', label: 'Decisions', num: true }, { key: 'status', label: 'Status', fmt: (r) => esc(humanize(String(r.status).toLowerCase())) }] })
    : empty('No lessons recorded yet', 'A lesson is written only when a policy completes its fixed review. Nothing is invented to fill this page.')}
    ${note(l.data.note || '')}${verify}`;
}

// ------------------------------------------------------------------ engine health

export function wtEngine(ctx) {
  const resp = ctx.api.wtStatus;
  const g = stateGate(resp, 'weighting engine status');
  if (g) return g;
  const d = resp.data;
  const e = d.engine || {};
  const inc = ctx.api.wtIncidents?.data?.incidents || [];
  const opt = Object.values(d.optional_integrations || {});
  return `${staleNote(resp, 'Weighting engine data')}
    ${tiles([tile('Last successful run', e.last_success ? esc(utc(e.last_success)) : na(ABSENT.awaiting), e.stale ? 'Stale' : '', e.stale ? 'warn' : 'neutral'),
    tile('Runs recorded', esc(fmtInt(e.runs_total)), ''), tile('Pending settlements', esc(fmtInt(d.pending_settlements)), 'Decisions awaiting an outcome'),
    tile('Unresolved incidents', esc(fmtInt(d.unresolved_incidents)), '', d.unresolved_incidents ? 'warn' : 'neutral'), tile('Resource deferrals (24h)', esc(fmtInt(d.resource_deferrals_24h)), '')])}
    ${sec('Sources', Object.keys(d.sources || {}).length ? table({ id: 'wt-src', rows: Object.entries(d.sources).map(([k, v]) => ({ source: k, ...v })), cols: [
    { key: 'source', label: 'Source' }, { key: 'status', label: 'Status' }, { key: 'latest_source', label: 'Latest source data (UTC)', fmt: (r) => when(r.latest_source) },
    { key: 'read_at', label: 'Read at (UTC)', fmt: (r) => when(r.read_at) }, { key: 'detail', label: 'Detail', fmt: (r) => esc(r.detail || '') }] }) : empty('No source has been read yet'))}
    ${sec('Optional integrations', table({ id: 'wt-opt', rows: opt, cols: [{ key: 'name', label: 'Engine' }, { key: 'status', label: 'Status', fmt: (r) => esc(humanize(String(r.status))) },
    { key: 'consumed', label: 'Used by weighting', fmt: (r) => (r.consumed ? pill('Yes', 'active') : pill('Not yet', 'neutral')) }, { key: 'detail', label: 'Detail' }] }), 'Each integration has a versioned interface and a recorded fallback. An engine being available does not mean its output is used.')}
    ${sec('Scheduled tasks', Object.keys(d.tasks || {}).length ? table({ id: 'wt-tasks', rows: Object.entries(d.tasks).map(([k, v]) => ({ task: k, ...v })), cols: [
    { key: 'task', label: 'Task' }, { key: 'last_run', label: 'Last finished (UTC)', fmt: (r) => when(r.last_run) }, { key: 'status', label: 'Result' }] }) : empty('No task has run yet'))}
    ${sec('Incidents', inc.length ? table({ id: 'wt-inc', rows: inc, cols: [{ key: 'kind', label: 'Kind' }, { key: 'ref', label: 'Reference' }, { key: 'detail', label: 'Detail' },
    { key: 'count', label: 'Count', num: true }, { key: 'last_seen', label: 'Last seen (UTC)', fmt: (r) => when(r.last_seen) }] }) : empty('No incidents recorded'))}
    ${note(`${d.production_activation ? `Production activation: ${d.production_activation}. ` : ''}The engine runs on its own schedule; this page never starts or triggers it.`)}`;
}
