// Intelligence Engines overview: one reporting page over what the five shadow research engines and Central Intelligence have published.
// It is a consumer of published evidence only. It computes no new score, ranks nothing across engines, and never adds counts that are not the
// same kind of thing (for example, twenty leverage alternatives built from one Central opportunity are one observation, not twenty).
import {
  esc, na, ABSENT, tile, tiles, sec, note, info, warn, empty, pill, table, pnlSpan, usd, utc,
} from './ui-kit.js';
import { humanize, isNum, fmtInt, NA } from './format.js';
import { runEvidence } from './engine-health.js';

const go = (page, label) => `<a href="#" data-rl-go="${esc(page)}">${esc(label)}</a>`;
const when = (v) => (v ? esc(utc(v)) : na(ABSENT.awaiting));
const count = (v) => (isNum(v) ? esc(fmtInt(v)) : na(ABSENT.unavailable));
const usable = (r) => !!(r && r.state === 'ok' && !r.__error && r.data && Object.keys(r.data).length);
const stateWord = (r) => {
  if (!r) return 'Loading';
  if (r.__error) return 'Report unavailable';
  return { disabled: 'Research Lab disabled', unavailable: 'Report unavailable', invalid: 'Data integrity issue', degraded: 'Snapshot inconsistent', ok: 'Available' }[r.state] || 'Report unavailable';
};
const age = (fresh) => {
  const a = fresh?.age_seconds;
  if (!isNum(a)) return na(ABSENT.unavailable);
  if (a < 90) return esc(`${Math.round(a)} s ago`);
  if (a < 5400) return esc(`${Math.round(a / 60)} min ago`);
  if (a < 172800) return esc(`${(a / 3600).toFixed(1)} h ago`);
  return esc(`${Math.round(a / 86400)} d ago`);
};
const CONCLUSION = (c) => (c ? humanize(String(c).toLowerCase().replace(/ /g, '_')) : null);

/** Labels that keep what JEV did apart from what an experimental engine only recorded. */
const MODE = {
  active: pill('Active paper portfolio', 'good', 'Central Intelligence’s own paper account'),
  shadow: pill('Shadow research only', 'active', 'Records what it would have decided; changes nothing'),
  disabled: pill('Integration disabled', 'neutral', 'No path exists from this engine into Central Intelligence'),
};

function engineRows(ctx) {
  const a = ctx.api;
  const rows = [];

  const rs = a.rehabSummary;
  const rst = a.rehabStatus;
  const rsd = usable(rs) ? rs.data : null;
  rows.push({
    key: 'rehab', name: 'Model Rehabilitation', page: 'rehab_overview', health: 'rehab_engine', resp: rs,
    ev: rsd ? runEvidence(rsd.engine, rs.freshness) : null, incidents: usable(rst) ? rst.data.unresolved_incidents : null,
    prod: usable(rst) ? rst.data.production_activation : (rsd?.production_activation ?? null),
    stage: rsd ? (isNum(rsd.open_cycles) && rsd.open_cycles > 0 ? `${fmtInt(rsd.open_cycles)} open experiment cycle(s)` : 'No experiment open') : null,
    conclusion: rsd ? CONCLUSION(rsd.conclusion) : null,
  });

  const ws = a.wtSummary;
  const wst = a.wtStatus;
  const wsd = usable(ws) ? ws.data : null;
  rows.push({
    key: 'weighting', name: 'Dynamic Model Weighting', page: 'wt_overview', health: 'wt_engine', resp: ws,
    ev: wsd ? runEvidence(wsd.engine, ws.freshness) : null, incidents: usable(wst) ? wst.data.unresolved_incidents : null,
    prod: usable(wst) ? wst.data.production_activation : null,
    stage: wsd ? `${fmtInt(wsd.policies)} experimental weighting policies` : null,
    conclusion: wsd ? CONCLUSION(wsd.conclusion) : null,
  });

  const ks = a.rkSummary;
  const kst = a.rkStatus;
  const ksd = usable(ks) ? ks.data : null;
  rows.push({
    key: 'risk', name: 'Risk & Capital Intelligence', page: 'rk_overview', health: 'rk_engine', resp: ks,
    ev: usable(kst) ? runEvidence(kst.data.engine, kst.freshness) : null, incidents: usable(kst) ? kst.data.unresolved_incidents : null,
    prod: usable(kst) ? kst.data.production_activation : null,
    stage: ksd ? `${fmtInt(ksd.counts?.policies)} experimental risk policies` : null,
    conclusion: ksd ? CONCLUSION(ksd.conclusion) : null,
  });
  const xs = a.exSummary;
  const xst = a.exStatus;
  const xsd = usable(xs) ? xs.data : null;
  const xd = usable(xst) ? xst.data : null;
  rows.push({
    key: 'execution', name: 'Entry & Exit Intelligence', page: 'ex_overview', health: 'ex_engine', resp: xs,
    ev: xd ? runEvidence({ last_success: xd.last_successful_run?.finished, last_attempt: xd.last_attempted_run?.started, last_attempt_status: xd.last_attempted_run?.status }, xst.freshness) : null,
    incidents: xd && isNum(xd.unresolved_incidents) ? xd.unresolved_incidents : null,
    prod: xd ? (xd.production_activation === false ? 'disabled: no production activation' : null) : null,
    stage: xsd ? `${fmtInt(xsd.policies?.total)} experimental execution policies` : null,
    conclusion: xsd ? CONCLUSION(xsd.conclusion) : null,
  });

  const ms = a.rgSummary;
  const mh = a.rgHealth;
  const msd = usable(ms) ? ms.data : null;
  const mhd = usable(mh) ? mh.data : null;
  const runs = mhd?.runs || [];
  const iso = (v) => (isNum(v) ? new Date(v).toISOString() : null);
  const lastOk = runs.find((r) => r.status === 'OK');
  rows.push({
    key: 'regime', name: 'Market Regime Intelligence', page: 'mr_overview', health: 'mr_health', resp: ms,
    ev: mhd ? runEvidence({ last_success: iso(lastOk?.finished_ms), last_attempt: iso(runs[0]?.started_ms), last_attempt_status: runs[0]?.status }, mh.freshness) : null,
    incidents: mhd && isNum(mhd.incidents_open) ? mhd.incidents_open : null,
    prod: msd ? (msd.production_activation === false ? 'disabled: no production activation' : null) : null,
    stage: msd ? `${fmtInt(msd.evidence_classes?.PROSPECTIVE)} prospective regime labels` : null,
    conclusion: msd ? CONCLUSION(msd.conclusion?.status) : null,
  });
  return rows;
}

function statusSection(ctx) {
  const rows = engineRows(ctx);
  const c = ctx.api.central;
  const cd = usable(c) ? c.data : null;
  const body = table({
    id: 'intel-engines', rows, emptyText: 'No engine has published anything yet.',
    cols: [
      { key: 'name', label: 'Engine', fmt: (r) => go(r.page, r.name), sort: (r) => r.name },
      { key: 'mode', label: 'Research mode', fmt: (r) => `${MODE.shadow} ${/^disabled/i.test(String(r.prod || '')) ? MODE.disabled : na(ABSENT.unavailable, 'The engine did not publish its integration status')}` },
      { key: 'avail', label: 'Data', fmt: (r) => (usable(r.resp) ? pill(r.ev?.snapshotStale ? 'Report stale' : 'Available', r.ev?.snapshotStale ? 'warn' : 'good') : pill(stateWord(r.resp), r.resp?.state === 'invalid' ? 'bad' : 'neutral')) },
      { key: 'snap', label: 'Snapshot published', fmt: (r) => (r.ev ? `${when(r.ev.snapshotAt)} <span class="rl-dim">${age(r.resp?.freshness)}</span>` : na(ABSENT.unavailable)) },
      { key: 'done', label: 'Last completed run', fmt: (r) => (r.ev ? when(r.ev.lastCompleted) : na(ABSENT.unavailable)) },
      { key: 'att', label: 'Last attempt', fmt: (r) => (r.ev ? `${when(r.ev.lastAttempted)}<div class="rl-dim">${esc(r.ev.interpretation)}</div>` : na(ABSENT.unavailable)) },
      { key: 'inc', label: 'Unresolved incidents', num: true, fmt: (r) => (isNum(r.incidents) ? esc(fmtInt(r.incidents)) : na(ABSENT.unavailable)), sort: (r) => r.incidents ?? null },
      { key: 'stage', label: 'Current stage', fmt: (r) => esc(r.stage || NA) },
      { key: 'conc', label: 'Stated conclusion', fmt: (r) => (r.conclusion ? pill(r.conclusion, 'neutral') : na(ABSENT.awaiting)) },
    ],
  });
  const central = cd ? `<div class="rl-facts"><div><span class="rl-dim">Mode</span> ${MODE.active}</div>
      <div><span class="rl-dim">Real execution</span> ${esc(cd.real_execution_enabled ? 'enabled' : 'disabled')}</div>
      <div><span class="rl-dim">Last update</span> ${when(cd.central?.updated)}</div>
      <div><span class="rl-dim">Scored decisions</span> ${count(cd.central?.scored)}</div></div>` : empty(`Central Intelligence: ${stateWord(c).toLowerCase()}`);
  return sec('Intelligence engines', `${body}<div class="rl-sec-title rl-spaced">Central Intelligence</div>${central}`,
    'A timer calendar is a calculation, not a reading from systemd, and a snapshot cannot show that an engine is running now.');
}

function improvementSection(ctx) {
  const a = ctx.api;
  const rs = usable(a.rehabSummary) ? a.rehabSummary.data : null;
  const ws = usable(a.wtSummary) ? a.wtSummary.data : null;
  const ks = usable(a.rkSummary) ? a.rkSummary.data : null;
  const xs = usable(a.exSummary) ? a.exSummary.data : null;
  const ms = usable(a.rgSummary) ? a.rgSummary.data : null;
  const row = (label, value, hint = '') => ({ label, value, hint });
  const reh = rs ? [
    row('Models monitored', count(rs.monitored_models)), row('Underperforming', count(rs.underperforming)), row('Eligible for rehabilitation', count(rs.eligible)),
    row('Awaiting enough evidence', count(rs.awaiting_evidence)), row('Candidates generated', count(rs.candidates_generated)),
    row('Candidates that failed', count(rs.failed)), row('Candidates in shadow testing', count(rs.in_shadow)), row('Confirmed improvements', count(rs.successful)),
    row('Shadow predictions', count(rs.shadow_predictions)),
  ] : [];
  const wt = ws ? [
    row('Experimental policies', count(ws.policies)), row('Shadow decisions recorded', count(ws.counts?.shadow_decisions), 'Not independent observations'),
    row('Settled decisions', count(ws.settled_decisions)), row('Observations', count(ws.counts?.observations)),
    row('Completed scientific reviews', count(ws.counts?.statistical_reviews)), row('Accepted by review', count(ws.accepted)),
  ] : [];
  const rk = ks ? [
    row('Central opportunities observed', count(ks.counts?.opportunities), 'The independent unit of evidence'), row('Settled', count(ks.counts?.settled)),
    row('Prospective (decided before the outcome)', count(ks.counts?.prospective)), row('Experimental risk policies', count(ks.counts?.policies)),
    row('Shadow decisions recorded', count(ks.counts?.decisions), 'Many policies decide the same opportunity; not independent'),
  ] : [];
  const ex = xs ? [
    row('Central opportunities observed', count(xs.opportunities?.total), 'The independent unit of evidence'), row('Prospective (registered before the outcome)', count(xs.opportunities?.prospective)),
    row('Reconstructed after the fact', count(xs.opportunities?.historical_reconstruction), 'Never counted as confirmation'), row('Experimental execution policies', count(xs.policies?.total)),
    row('Simulations recorded', count(xs.simulations?.total), 'Many policies replay the same opportunity; not independent'),
  ] : [];
  const mr = ms ? [
    row('Prospective regime labels', count(ms.evidence_classes?.PROSPECTIVE), 'Classified in real time'), row('Reconstructed labels', count(ms.evidence_classes?.HISTORICAL_RECONSTRUCTION), 'Never counted as prospective evidence'),
    row('Independently validated reviews', count(ms.evidence_classes?.INDEPENDENTLY_VALIDATED)),
    row('Prospective weeks of evidence', isNum(ms.conclusion?.prospective_weeks) ? esc(ms.conclusion.prospective_weeks.toFixed(1)) : na(ABSENT.unavailable), `${ms.conclusion?.required_weeks ?? 16} required for validation`),
  ] : [];
  const fs = usable(a.fuOverview) ? a.fuOverview.data : null;
  const fu = fs ? [
    row('Fusion decisions recorded', count(fs.counts?.decisions), 'Includes no-trade decisions'), row('Prospective decisions', count(fs.counts?.prospective), 'Decided before the outcome'),
    row('Paper trades settled', count(fs.counts?.settled)), row('Independent conclusion vs Central', esc(String(fs.conclusion || 'INSUFFICIENT_EVIDENCE').toLowerCase().replace(/_/g, ' ')), 'Evaluator only; a higher return so far is not an improvement'),
  ] : [];
  const block = (title, page, items, state) => `<div class="rl-sec-title rl-spaced">${go(page, title)}</div>${items.length ? table({
    id: `intel-imp-${page}`, rows: items, cols: [{ key: 'label', label: 'Measure' }, { key: 'value', label: 'Value', num: true, fmt: (r) => r.value }, { key: 'hint', label: '', fmt: (r) => esc(r.hint) }],
  }) : empty(`${title}: ${stateWord(state).toLowerCase()}`)}`;
  return sec('Autonomous improvement',
    `${info('Each engine counts a different kind of thing, so these figures are shown side by side and never added together. Human intervention is not recorded in any published snapshot, so it is not shown.')}
     ${block('Model Rehabilitation', 'rehab_overview', reh, a.rehabSummary)}${block('Dynamic Model Weighting', 'wt_overview', wt, a.wtSummary)}${block('Risk & Capital Intelligence', 'rk_overview', rk, a.rkSummary)}${block('Entry & Exit Intelligence', 'ex_overview', ex, a.exSummary)}${block('Market Regime Intelligence', 'mr_overview', mr, a.rgSummary)}${block('Central Decision Fusion (consumes all five)', 'fu_overview', fu, a.fuOverview)}`);
}

function financialSection(ctx) {
  const a = ctx.api;
  const c = usable(a.central) ? a.central.data.central : null;
  const rows = [];
  if (c) {
    const net = isNum(c.equity_usd) && isNum(c.initial_usd) ? c.equity_usd - c.initial_usd : null;
    rows.push({
      portfolio: 'Central Intelligence paper account', label: MODE.active, basis: 'Actual paper trades with simulated fills', start: c.initial_usd, now: c.equity_usd, net,
      derived: true, evidence: 'Actual paper portfolio', link: go('pt_overview', 'Portfolio Overview'),
    });
  }
  const nw = usable(a.wtNet) ? a.wtNet.data : null;
  if (nw) {
    rows.push({
      portfolio: 'Weighting policies versus Central', label: MODE.shadow, basis: `Counterfactual positions on ${fmtInt(nw.reference_trades)} Central reference trades`, start: nw.account_usd, now: null, net: null,
      evidence: nw.statistically_confirmed ? 'Scientifically confirmed' : 'Preliminary, not confirmed', note: nw.answer_note || '', link: go('wt_netroi', 'Net ROI vs Central'),
    });
  }
  const headline = usable(a.rkSummary) ? (a.rkSummary.data.headline || []).find((h) => h.policy_id === 'central_incumbent@1') : null;
  if (headline) {
    rows.push({
      portfolio: 'Risk engine, Central’s own policy', label: MODE.shadow, basis: 'Recorded outcomes of Central’s own leverage trials, historical and prospective combined', start: null, now: null, net: headline.lifetime?.net_pnl_usd,
      evidence: 'Historical and prospective combined', note: 'Experimental policies are compared on their own page, separated into reconstructed and prospective evidence.', link: go('rk_compare', 'Policy Comparison'),
    });
  }
  const body = rows.length ? table({
    id: 'intel-fin', rows, cols: [
      { key: 'portfolio', label: 'Portfolio', fmt: (r) => esc(r.portfolio) }, { key: 'label', label: 'Status', fmt: (r) => r.label },
      { key: 'basis', label: 'Basis', fmt: (r) => esc(r.basis) },
      { key: 'start', label: 'Initial equity', num: true, fmt: (r) => (isNum(r.start) ? esc(usd(r.start)) : na(ABSENT.notApplicable)) },
      { key: 'now', label: 'Current equity', num: true, fmt: (r) => (isNum(r.now) ? esc(usd(r.now)) : na(ABSENT.notApplicable)) },
      { key: 'net', label: 'Net result', num: true, fmt: (r) => (isNum(r.net) ? `${pnlSpan(r.net)}${r.derived ? ' <span class="rl-dim">(equity − initial)</span>' : ''}` : na(ABSENT.unavailable, 'Not published in a comparable form')), sort: (r) => r.net ?? null },
      { key: 'evidence', label: 'Evidence', fmt: (r) => pill(r.evidence, r.evidence.startsWith('Actual') ? 'good' : 'neutral') },
      { key: 'link', label: 'Details', fmt: (r) => `${r.link}${r.note ? `<div class="rl-dim">${esc(r.note)}</div>` : ''}` },
    ],
  }) : empty('No financial evidence has been published yet');
  return sec('Financial evidence', `${warn('These portfolios use different assumptions and periods. They are listed, never ranked against each other. Realized and unrealized profit, drawdown and compounded return are on each engine’s own pages.')}${body}`);
}

function learnedSection(ctx) {
  const a = ctx.api;
  const items = [];
  const push = (engine, page, list, map) => { for (const x of (list || []).slice(0, 4)) items.push({ engine, page, ...map(x) }); };
  if (usable(a.rehabLearning)) push('Model Rehabilitation', 'rehab_learning', a.rehabLearning.data.entries, (x) => ({ text: x.conclusion || x.outcome || x.weakness, status: x.status, n: x.evidence_n, at: x.recorded_at }));
  if (usable(a.wtLearning)) push('Dynamic Model Weighting', 'wt_learning', a.wtLearning.data.entries, (x) => ({ text: x.finding || x.outcome, status: x.status, n: x.evidence_n, at: x.recorded_at }));
  if (usable(a.rkLearning)) {
    push('Risk & Capital Intelligence', 'rk_learning', a.rkLearning.data.findings, (x) => ({ text: x.finding, status: x.status, n: x.evidence_opportunities, at: x.recorded_at }));
    push('Risk & Capital Intelligence', 'rk_learning', a.rkLearning.data.memory, (x) => ({ text: x.finding, status: x.status, n: x.evidence_n, at: x.recorded_at }));
  }
  if (usable(a.exLearning)) push('Entry & Exit Intelligence', 'ex_learning', a.exLearning.data.findings, (x) => ({ text: x.finding, status: x.status, n: x.evidence_n, at: x.recorded_at }));
  if (usable(a.rgLearning)) {
    push('Market Regime Intelligence', 'mr_learning', a.rgLearning.data.memory, (x) => {
      let why = null;
      try { why = JSON.parse(x.proposed_correction)?.why; } catch { why = null; }
      return { text: `${humanize(String(x.kind).toLowerCase())} (${x.asset}, seen ${x.count} times)${why ? `: ${why}` : ''}`, status: x.disposition, n: x.count, at: x.last_ms };
    });
  }
  const clean = items.filter((i) => i.text);
  return sec('What JEV has recorded', clean.length ? table({
    id: 'intel-learned', rows: clean, cols: [
      { key: 'engine', label: 'Engine', fmt: (r) => go(r.page, r.engine) }, { key: 'text', label: 'Recorded finding', fmt: (r) => esc(r.text) },
      { key: 'status', label: 'Status', fmt: (r) => (r.status ? pill(humanize(String(r.status).toLowerCase()), r.status === 'HINDSIGHT_ONLY' ? 'neutral' : 'active') : na(ABSENT.awaiting)) },
      { key: 'n', label: 'Evidence n', num: true, fmt: (r) => count(r.n) }, { key: 'at', label: 'Recorded (UTC)', fmt: (r) => when(r.at) },
    ],
  }) : empty('Nothing has been recorded yet', 'Findings appear only when an engine stores a conclusion with its supporting evidence.'),
  'Each line is copied from an engine’s own research memory. This page generates no claim of improvement.');
}

export function intelOverview(ctx) {
  const anyUp = ['rehabSummary', 'wtSummary', 'rkSummary', 'exSummary', 'rgSummary'].some((k) => usable(ctx.api[k]));
  return `<div class="rl-warnbox rl-sealed" role="note"><strong>What is JEV researching, what has it learned, and is it independently improving?</strong>
      Everything here is read from published reports. The five engines below are experimental and run alongside the Central paper account; none of them changes a Central order, leverage or position.</div>
    ${anyUp ? '' : warn('None of the five engines has published data to this server yet.')}
    ${statusSection(ctx)}${improvementSection(ctx)}${financialSection(ctx)}${learnedSection(ctx)}
    ${note('A missing report never means zero activity, and an unpublished figure is shown as unavailable rather than as a value.')}`;
}
