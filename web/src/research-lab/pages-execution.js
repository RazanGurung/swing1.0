// Entry & Exit Intelligence pages. SHADOW RESEARCH ONLY: nothing here changes Central Intelligence, an order, a leverage or a position.
// Everything comes from the execution engine's published snapshots. Absent evidence is shown as such, never as zero; simulated results
// (position-specific replays) are always labelled apart from Central's own recorded outcomes and from prospective evidence.
import {
  esc, na, ABSENT, tile, tiles, sec, note, info, warn, empty, pill, table, staleNote, stateGate, pnlSpan, usd, utc,
} from './ui-kit.js';
import { humanize, isNum, fmtInt, NA } from './format.js';

const CEILING = 20;
const SCOPE = `Shadow research only. Nothing here changes Central Intelligence, an order, a leverage or a position. Absolute leverage ceiling: ${CEILING}×.`;
const LABEL_TONE = {
  CONFIRMED_IMPROVEMENT: 'good', HISTORICAL_SUPPORT: 'active', PROSPECTIVE_TESTING: 'active', PRELIMINARY_PATTERN: 'active',
  EARLY_OBSERVATION: 'neutral', INSUFFICIENT_EVIDENCE: 'neutral', BENCHMARK: 'neutral', NO_CONFIRMED_IMPROVEMENT: 'warn', DEGRADED: 'bad', REJECTED: 'bad', INTEGRITY_FAILURE: 'bad',
};
const CONCLUSION = {
  INSUFFICIENT_EVIDENCE: 'Insufficient evidence: no frozen review is possible yet, so no execution improvement is claimed.',
  NO_CONFIRMED_IMPROVEMENT: 'No confirmed improvement: completed reviews did not show a benefit over Central.',
  ORIGINAL_ENTRY_POLICY_SUPERIOR: 'Central’s original entry is currently superior.',
  ORIGINAL_EXIT_POLICY_SUPERIOR: 'Central’s original exit is currently superior.',
  ADAPTIVE_EXECUTION_UNDERPERFORMING: 'Adaptive execution is underperforming its benchmarks.',
  POSITION_SIMULATION_INCOMPLETE: 'Position-specific simulation is incomplete, so no conclusion is possible.',
  EXECUTION_IMPROVEMENT_CONFIRMED: 'A completed frozen review confirmed an execution improvement over Central.',
};
const EVIDENCE_NOTE = {
  ACTUAL_CENTRAL_EXECUTION: 'Central’s own recorded outcome',
  POSITION_SPECIFIC_SIMULATION: 'Simulated through Central’s own mechanics',
  HISTORICAL_POSITION_REPLAY: 'Historical replay',
  PROSPECTIVE_SHADOW_EXECUTION: 'Prospective shadow execution',
  SCALED_MARGIN_ESTIMATE: 'Scaled estimate (never confirmable)',
  CONSERVATIVE_BOUNDED_ESTIMATE: 'Bounded estimate (never confirmable)',
  INCOMPLETE_EVIDENCE: 'Incomplete evidence (never confirmable)',
  UNRESOLVED: 'Unresolved (never confirmable)',
};
const WINDOWS = ['24h', '7d', '30d', '60d', '90d', 'lifetime'];
const WINDOW_LABEL = { '24h': '24 hours', '7d': '7 days', '30d': '30 days', '60d': '60 days', '90d': '90 days', lifetime: 'Lifetime' };

const name = (id) => String(id || '').replace(/@\d+$/, '').replace(/_/g, ' ');
const when = (v) => (v ? esc(utc(v)) : esc(NA));
const money = (v) => (isNum(v) ? esc(usd(v)) : na(ABSENT.unavailable));
const signed = (v) => (isNum(v) ? pnlSpan(v) : na(ABSENT.unavailable));
const pctOf = (v, d = 2) => (isNum(v) ? esc(`${(v * 100).toFixed(d)}%`) : na(ABSENT.unavailable));
const lev = (v) => (isNum(v) ? esc(`${v}×`) : v === 'central' ? esc('Central’s own') : na(ABSENT.unavailable));
const count = (v) => (isNum(v) ? esc(fmtInt(v)) : esc(NA));
const label = (v) => (v ? pill(humanize(String(v).toLowerCase()), LABEL_TONE[v] || 'neutral') : na(ABSENT.awaiting));
const banner = () => `<div class="rl-warnbox rl-sealed" role="note"><strong>SHADOW RESEARCH ONLY</strong> — ${esc(SCOPE)}</div>`;

/** A paired difference versus a benchmark: mean per opportunity with its interval, or an honest statement that there is none. */
const diff = (v) => {
  if (!v || !isNum(v.n) || v.n === 0) return na(ABSENT.awaiting, v?.status ? humanize(String(v.status).toLowerCase()) : 'No comparable opportunity yet');
  const m = isNum(v.mean_usd) ? `${v.mean_usd >= 0 ? '+' : '−'}${Math.abs(v.mean_usd).toFixed(2)}` : NA;
  const lo = isNum(v.lower_bound_usd) ? v.lower_bound_usd.toFixed(2) : NA;
  const hi = isNum(v.upper_bound_usd) ? v.upper_bound_usd.toFixed(2) : NA;
  return `${esc(`${m} / opp`)} <span class="rl-dim">[${esc(lo)}, ${esc(hi)}] n=${esc(fmtInt(v.n))}</span>`;
};
const diffSort = (v) => (v && isNum(v.mean_usd) ? v.mean_usd : null);

// ------------------------------------------------------------------ overview

export function exOverview(ctx) {
  const resp = ctx.api.exSummary;
  const g = stateGate(resp, 'execution summary');
  if (g) return g;
  const s = resp.data;
  const o = s.opportunities || {};
  const c = s.central_benchmark || {};
  const best = s.best_preliminary;
  const fid = s.simulator_fidelity || {};
  const ev = s.simulations?.by_evidence || {};
  return `${staleNote(resp, 'Execution data')}${banner()}
    ${info(CONCLUSION[s.conclusion] || String(s.conclusion || 'INSUFFICIENT_EVIDENCE').replace(/_/g, ' '))}
    ${tiles([
    tile('Central opportunities', count(o.total), `${fmtInt(o.central_completed)} completed · ${fmtInt(o.central_skips)} skipped`),
    tile('Prospective', count(o.prospective), 'Registered before the outcome was known', o.prospective ? 'active' : 'neutral'),
    tile('Reconstructed', count(o.historical_reconstruction), 'Computed after the fact; never confirmation'),
    tile('Policies under study', count(s.policies?.total), `${fmtInt(s.policies?.active_experiments)} active experiments`),
    tile('Simulations', count(s.simulations?.total), `${fmtInt(s.decisions)} shadow decisions`),
    tile('Central net result', c.net_pnl_usd !== undefined ? signed(c.net_pnl_usd) : na(ABSENT.awaiting), 'Its own recorded paper outcomes'),
    tile('Leverage ceiling', esc(`${CEILING}×`), 'Enforced in every layer')])}
    ${sec('Best preliminary observation', best ? `<div class="rl-facts"><div><span class="rl-dim">Policy</span> ${esc(name(best.policy_id))} ${label(best.evidence_label)}</div>
      <div><span class="rl-dim">Versus Central</span> ${diff(best.vs_central)}</div></div>${warn(best.caution ? `Caution: ${best.caution}. This is not a verified improvement.` : 'This is not a verified improvement.')}` : empty('No comparison is possible yet', 'It needs at least one settled Central opportunity.'),
    'Ranked by the lower bound of the paired difference, not by raw profit.')}
    ${sec('Simulator fidelity', fid.comparable ? `<div class="rl-facts"><div><span class="rl-dim">Replays compared with Central’s own ledger</span> ${esc(fmtInt(fid.comparable))}</div>
      <div><span class="rl-dim">Mean difference</span> ${signed(fid.mean_difference_usd)} per opportunity</div>
      <div><span class="rl-dim">Reconciliation</span> ${Object.entries(fid.reconciliation || {}).map(([k, v]) => `${pill(humanize(k.toLowerCase()), k === 'EXACT_REPLAY' ? 'good' : 'warn')} ×${esc(fmtInt(v))}`).join(' ')}</div></div>${note(fid.note || '')}` : empty('Not measurable yet', 'Needs a completed Central opportunity to replay.'))}
    ${sec('How each result is classified', table({ id: 'ex-evidence', rows: Object.entries(ev).map(([k, v]) => ({ k, v })), emptyText: 'No simulation yet.', cols: [
    { key: 'k', label: 'Evidence class', fmt: (r) => esc(humanize(r.k.toLowerCase())) }, { key: 'd', label: 'Meaning', fmt: (r) => esc(EVIDENCE_NOTE[r.k] || '') },
    { key: 'v', label: 'Records', num: true, fmt: (r) => esc(fmtInt(r.v)) }] }), 'Estimates, incomplete and unresolved results are never counted as confirming evidence.')}
    ${sec('Central benchmark (its own outcomes)', `<div class="rl-facts"><div><span class="rl-dim">Net ROI</span> ${pctOf(c.roi)}</div><div><span class="rl-dim">Fees</span> ${money(c.fees_usd)}</div>
      <div><span class="rl-dim">Funding</span> ${signed(c.funding_usd)}</div><div><span class="rl-dim">Liquidations</span> ${count(c.liquidations)}</div>
      <div><span class="rl-dim">Maximum drawdown</span> ${pctOf(c.max_drawdown)}</div><div><span class="rl-dim">Win rate</span> ${pctOf(c.win_rate, 1)}</div></div>`)}
    ${note(s.champion_note ? `Research champion: ${s.champion_note}.` : '')}${note(s.statement || SCOPE)}`;
}

// ------------------------------------------------------------------ entry / exit

const policyTable = (id, rows, cols, emptyText) => table({ id, rows, emptyText, cols: [
  { key: 'policy_id', label: 'Policy', fmt: (r) => esc(name(r.policy_id)) },
  { key: 'evidence_label', label: 'Evidence', fmt: (r) => label(r.evidence_label), sort: (r) => r.evidence_label || '' }, ...cols] });

const asset = (a, d) => (d ? `<div class="rl-sec-title rl-spaced">${esc(a)}</div>${d}` : '');

export function exEntry(ctx) {
  const resp = ctx.api.exEntries;
  const g = stateGate(resp, 'entry intelligence');
  if (g) return g;
  const d = resp.data;
  const opps = ctx.api.exOpportunities?.data;
  const blocks = ['BTC', 'ETH'].map((a) => {
    const cur = (opps?.current || []).find((x) => x.asset === a);
    if (!cur) return sec(a, empty('No Central opportunity observed yet'));
    return sec(`${a} — target ${utc(cur.target_open)}`, `
      <div class="rl-facts"><div><span class="rl-dim">Central direction</span> ${esc(cur.central_direction)} · P(up) ${isNum(cur.probability_up) ? esc(cur.probability_up.toFixed(4)) : na()}</div>
      <div><span class="rl-dim">Central leverage</span> ${lev(cur.central_leverage)}</div>
      <div><span class="rl-dim">Evidence</span> ${pill(humanize(String(cur.provenance || '').toLowerCase()), cur.provenance === 'PROSPECTIVE' ? 'active' : 'neutral')}</div>
      <div><span class="rl-dim">Forecast horizon</span> ${when(cur.horizon)}</div>
      <div><span class="rl-dim">Market regime</span> ${cur.regime ? esc(humanize(String(cur.regime).toLowerCase())) : na(ABSENT.notApplicable, cur.regime_note || 'Market Regime Intelligence is not connected')}</div></div>
      ${table({ id: `ex-cur-${a}`, rows: cur.decisions || [], emptyText: 'No shadow decision registered yet.', cols: [
    { key: 'policy_id', label: 'Policy', fmt: (r) => esc(name(r.policy_id)) }, { key: 'action', label: 'Entry action', fmt: (r) => esc(humanize(String(r.action).toLowerCase())) },
    { key: 'leverage', label: 'Leverage', num: true, fmt: (r) => (r.action === 'SKIP_TRADE' ? na(ABSENT.notApplicable, 'No exposure') : lev(r.leverage)) },
    { key: 'margin_usd', label: 'Margin', num: true, fmt: (r) => (r.action === 'SKIP_TRADE' ? na(ABSENT.notApplicable, 'No exposure') : money(r.margin_usd)) },
    { key: 'expires', label: 'Expires (UTC)', fmt: (r) => when(r.expires) }, { key: 'reason', label: 'Why', fmt: (r) => esc(r.reason || '') }] })}`);
  }).join('');
  return `${staleNote(resp, 'Execution data')}${banner()}
    ${info('Every waiting policy expires. A waiting policy that never fills is recorded as no exposure, never as a profit or a loss.')}
    ${blocks}
    ${sec('Entry policies versus Central’s own entry', policyTable('ex-entries', d.table || [], [
    { key: 'opportunities', label: 'Opportunities', num: true, fmt: (r) => count(r.opportunities) }, { key: 'filled', label: 'Filled', num: true, fmt: (r) => count(r.filled) },
    { key: 'fill_rate', label: 'Fill rate', num: true, fmt: (r) => pctOf(r.fill_rate, 1), sort: (r) => r.fill_rate ?? null },
    { key: 'expired', label: 'Expired', num: true, fmt: (r) => count(r.expired) }, { key: 'skipped', label: 'Skipped', num: true, fmt: (r) => count(r.skipped) },
    { key: 'vs_central', label: 'Versus Central', num: true, fmt: (r) => diff(r.vs_central), sort: (r) => diffSort(r.vs_central) },
    { key: 'vs_immediate', label: 'Versus immediate entry', num: true, fmt: (r) => diff(r.vs_immediate), sort: (r) => diffSort(r.vs_immediate) }], 'No entry policy has been simulated yet.'), d.note)}
    ${sec('Entry quality seen so far', (d.entry_quality_classes || []).length ? `<div class="rl-facts">${d.entry_quality_classes.map((k) => pill(humanize(k.toLowerCase()), 'neutral')).join(' ')}</div>` : empty('Not classified yet'))}`;
}

export function exExit(ctx) {
  const resp = ctx.api.exExits;
  const g = stateGate(resp, 'exit intelligence');
  if (g) return g;
  const d = resp.data;
  return `${staleNote(resp, 'Execution data')}${banner()}
    ${info('Exit policies are measured against Central’s own exit on the same entry. Stops never widen and a price gap is settled at the executable price, not the stop level.')}
    ${sec('Exit policies versus Central’s own exit', policyTable('ex-exits', d.table || [], [
    { key: 'resolved', label: 'Resolved', num: true, fmt: (r) => count(r.resolved) }, { key: 'dormant', label: 'Dormant', num: true, fmt: (r) => count(r.dormant), title: 'Waiting for an input that is not available yet' },
    { key: 'gb', label: 'Profit given back', num: true, fmt: (r) => money(r.mean_profit_given_back_usd), sort: (r) => r.mean_profit_given_back_usd ?? null },
    { key: 'vs_central', label: 'Versus Central', num: true, fmt: (r) => diff(r.vs_central), sort: (r) => diffSort(r.vs_central) },
    { key: 'vs_immediate', label: 'Versus immediate entry', num: true, fmt: (r) => diff(r.vs_immediate), sort: (r) => diffSort(r.vs_immediate) },
    { key: 'awaiting_input', label: 'Needs', fmt: (r) => (r.awaiting_input ? pill(humanize(String(r.awaiting_input).toLowerCase()), 'warn') : esc('')) }], 'No exit policy has been simulated yet.'),
    'A dormant policy is waiting for an input (for example a regime label) and is never counted as evidence.')}
    ${sec('Holding-duration research', (d.holding_duration_research || []).length ? table({ id: 'ex-hold', rows: d.holding_duration_research, cols: [
    { key: 'policy_id', label: 'Policy', fmt: (r) => esc(name(r.policy_id)) }, { key: 'hold_ms', label: 'Hold', num: true, fmt: (r) => esc(`${Math.round(r.hold_ms / 60000)} min`) },
    { key: 'vs_central', label: 'Versus Central', num: true, fmt: (r) => diff(r.vs_central) }, { key: 'note', label: 'Note', fmt: (r) => esc(r.note || '') }] }) : empty('No holding-duration study yet'))}`;
}

// ------------------------------------------------------------------ interactive trade replay

const tcolor = (state) => ({ ENTRY_FILL: 'good', EXIT_FILL: 'active', LIQUIDATION: 'bad', EXIT_TRIGGER: 'warn' }[state] || 'neutral');

function replayChart(t, sim) {
  const path = (t.path || []).filter((p) => isNum(p[0]) && isNum(p[1]));
  if (path.length < 2) return empty('No price path published for this trade');
  const W = 640;
  const H = 190;
  const l = 58;
  const r = W - 12;
  const t0 = path[0][0];
  const t1 = path[path.length - 1][0];
  const vals = path.map((p) => p[1]);
  const ev = (sim?.events || []).filter((e) => isNum(e.px) && isNum(e.t));
  const lo0 = Math.min(...vals, ...ev.map((e) => e.px));
  const hi0 = Math.max(...vals, ...ev.map((e) => e.px));
  const pad = (hi0 - lo0 || 1) * 0.08;
  const lo = lo0 - pad;
  const hi = hi0 + pad;
  const X = (ms) => l + ((Math.min(Math.max(ms, t0), t1) - t0) / (t1 - t0 || 1)) * (r - l);
  const Y = (v) => 12 + ((hi - v) / (hi - lo)) * (H - 40);
  const d = path.map((p, i) => `${i ? 'L' : 'M'}${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join(' ');
  const marks = ev.map((e) => `<circle cx="${X(e.t).toFixed(1)}" cy="${Y(e.px).toFixed(1)}" r="5" class="rl-ch-dot rl-tone-${tcolor(e.event)}"><title>${esc(humanize(String(e.event).toLowerCase()))} ${esc(utc(e.t))} at ${esc(usd(e.px))}</title></circle>`).join('');
  const hm = (ms) => esc(new Date(ms).toISOString().slice(5, 16).replace('T', ' '));
  return `<figure class="rl-fig"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Public mark price with simulated fills"><title>Public mark price with simulated fills</title>
    <line x1="${l}" x2="${r}" y1="${H - 22}" y2="${H - 22}" class="rl-ch-axis"/>
    <text x="${l - 4}" y="${Y(hi - pad) + 3}" text-anchor="end" class="rl-ch-lbl">${esc(Math.round(hi - pad).toLocaleString('en-US'))}</text>
    <text x="${l - 4}" y="${Y(lo + pad) + 3}" text-anchor="end" class="rl-ch-lbl">${esc(Math.round(lo + pad).toLocaleString('en-US'))}</text>
    <text x="${l}" y="${H - 6}" class="rl-ch-lbl">${hm(t0)}</text><text x="${r}" y="${H - 6}" text-anchor="end" class="rl-ch-lbl">${hm(t1)}</text>
    <path d="${d}" class="rl-ch-line rl-c-b1" fill="none"/>${marks}</svg>
    <figcaption>Public mark price (UTC). ${esc(t.path_note || '')}</figcaption></figure>`;
}

export function exReplay(ctx) {
  const resp = ctx.api.exTrades;
  const g = stateGate(resp, 'trade replay');
  if (g) return g;
  const index = resp.data.trades || [];
  const sel = ctx.ui?.exTrade;
  const tr = ctx.api.exTrade;
  const picker = index.length ? `<div class="rl-chips" role="group" aria-label="Choose a trade to replay">${index.map((x) => `<button type="button" class="rl-chipbtn${x.key === sel ? ' active' : ''}" data-rl-trade="${esc(x.key)}" aria-pressed="${x.key === sel}">${esc(x.asset)} ${esc(utc(x.target_open))}</button>`).join('')}</div>` : empty('No trade has been observed yet');
  let body = '';
  if (sel && tr && tr.state === 'ok' && tr.data) {
    const t = tr.data;
    const sims = t.simulations || [];
    const pid = ctx.ui?.exTradePolicy && sims.some((s) => s.policy_id === ctx.ui.exTradePolicy) ? ctx.ui.exTradePolicy : (sims.find((s) => s.policy_id === 'immediate_entry@1') || sims[0])?.policy_id;
    const sim = sims.find((s) => s.policy_id === pid);
    const a = t.attribution || {};
    const c = t.central || {};
    body = `${sec(`${t.asset} ${esc(t.direction)} — target ${utc(t.target_open)}`, `
      <div class="rl-facts"><div><span class="rl-dim">Evidence</span> ${pill(humanize(String(t.provenance || '').toLowerCase()), t.provenance === 'PROSPECTIVE' ? 'active' : 'neutral')}</div>
      <div><span class="rl-dim">Central</span> ${lev(c.leverage)} · ${money(c.margin_usd)} → ${signed(c.pnl_usd)} (${esc(c.exit_reason ? humanize(String(c.exit_reason).toLowerCase()) : NA)})</div>
      <div><span class="rl-dim">Reconciliation</span> ${t.reconciliation ? pill(humanize(String(t.reconciliation.classification).toLowerCase()), t.reconciliation.classification === 'EXACT_REPLAY' ? 'good' : 'warn') : na(ABSENT.awaiting)}</div>
      <div><span class="rl-dim">Market regime</span> ${t.regime_changes ? esc(`${t.regime_changes.length} changes`) : na(ABSENT.notApplicable, t.regime_note || 'Market Regime Intelligence is not connected')}</div></div>
      <div class="rl-chips" role="group" aria-label="Choose a policy">${sims.map((s) => `<button type="button" class="rl-chipbtn${s.policy_id === pid ? ' active' : ''}" data-rl-trade-policy="${esc(s.policy_id)}" aria-pressed="${s.policy_id === pid}">${esc(name(s.policy_id))}</button>`).join('')}</div>
      ${sim ? replayChart(t, sim) : empty('No simulation for this trade')}`, t.replay_note)}
      ${sim ? sec(`${name(sim.policy_id)} — ${humanize(String(sim.status).toLowerCase())}`, `
        <div class="rl-facts"><div><span class="rl-dim">Evidence</span> ${pill(humanize(String(sim.evidence).toLowerCase()), 'neutral')}${sim.approximate ? ' ≈ approximate' : ''}</div>
        <div><span class="rl-dim">Leverage / margin</span> ${lev(sim.leverage)} · ${money(sim.margin_usd)}</div>
        <div><span class="rl-dim">Net result</span> ${isNum(sim.net_pnl_usd) ? signed(sim.net_pnl_usd) : na(ABSENT.unavailable, 'Unresolved results are never shown as zero')}</div>
        <div><span class="rl-dim">Best / worst while open</span> ${signed(sim.mfe_usd)} / ${signed(sim.mae_usd)}</div>
        <div><span class="rl-dim">Entry → exit</span> ${when(sim.entry)} → ${when(sim.exit)}</div>
        <div><span class="rl-dim">Flags</span> ${(sim.flags || []).length ? esc(sim.flags.map((f) => humanize(String(f).toLowerCase())).join(', ')) : esc('none')}</div></div>
        <div class="rl-sec-title rl-spaced">Position lifecycle</div>
        ${table({ id: 'ex-life', rows: sim.lifecycle || [], emptyText: 'No lifecycle recorded.', cols: [{ key: 'at', label: 'UTC', fmt: (r) => when(r.at) }, { key: 'state', label: 'State', fmt: (r) => esc(humanize(String(r.state).toLowerCase())) }, { key: 'trigger', label: 'Trigger', fmt: (r) => esc(r.trigger || '') }] })}
        <div class="rl-sec-title rl-spaced">Fills and triggers</div>
        ${table({ id: 'ex-events', rows: sim.events || [], emptyText: 'No event recorded.', cols: [{ key: 't', label: 'UTC', fmt: (r) => when(r.t) }, { key: 'event', label: 'Event', fmt: (r) => pill(humanize(String(r.event).toLowerCase()), tcolor(r.event)) },
    { key: 'px', label: 'Price', num: true, fmt: (r) => (isNum(r.px) ? money(r.px) : esc('')) }, { key: 'qty', label: 'Quantity', num: true, fmt: (r) => (isNum(r.qty) ? esc(r.qty.toFixed(6)) : esc('')) },
    { key: 'reason', label: 'Reason', fmt: (r) => esc(r.reason || r.basis || '') }] })}`) : ''}
      ${sec('Attribution', `<div class="rl-facts">
        <div><span class="rl-dim">Prediction</span> ${a.prediction?.available ? pill(a.prediction.correct ? 'Correct' : 'Wrong', a.prediction.correct ? 'good' : 'warn') : na(ABSENT.awaiting)} ${isNum(a.prediction?.signed_move_bps) ? esc(`${a.prediction.signed_move_bps.toFixed(1)} bp in the predicted direction`) : ''}</div>
        <div><span class="rl-dim">Entry</span> ${a.entry ? pill(humanize(String(a.entry.classification).toLowerCase()), 'neutral') : na(ABSENT.awaiting)} ${isNum(a.entry?.slippage_bps) ? esc(`slippage ${a.entry.slippage_bps.toFixed(2)} bp`) : ''}</div>
        <div><span class="rl-dim">Exit (hindsight only)</span> ${a.exit?.available ? esc(`${(a.exit.capture_ratio * 100).toFixed(1)}% of the best gross profit captured`) : na(ABSENT.awaiting)}</div>
        <div><span class="rl-dim">Costs</span> gross ${signed(a.costs?.gross_pnl_usd)} · fees ${money(a.costs?.fees_usd)} · funding ${signed(a.costs?.funding_usd)}</div>
        <div><span class="rl-dim">Excursions</span> best ${signed(a.excursions?.mfe_usd)} · worst ${signed(a.excursions?.mae_usd)}</div>
        <div><span class="rl-dim">Liquidated</span> ${a.leverage_margin ? esc(a.leverage_margin.liquidated ? 'yes' : 'no') : na(ABSENT.awaiting)}</div></div>${note(a.costs?.note || '')}`, 'Exit and excursion figures are hindsight, labelled as such; they are never used as decision inputs.')}`;
  } else if (sel && tr && tr.state && tr.state !== 'ok') {
    body = empty('This trade is not available', tr.__error || 'It may have been replaced by a newer snapshot.');
  } else if (sel) {
    body = empty('Loading trade…');
  } else if (index.length) {
    body = info('Choose a trade above. The replay uses public mark prices and Central’s own settlement mechanics; it is read-only and cannot place or change an order.');
  }
  return `${staleNote(resp, 'Execution data')}${banner()}${sec('Trades', picker)}${body}`;
}

// ------------------------------------------------------------------ leverage and margin

export function exLeverage(ctx) {
  const resp = ctx.api.exSimulations;
  const g = stateGate(resp, 'leverage and margin simulation');
  if (g) return g;
  const d = resp.data;
  const rows = d.leverage_matrix || [];
  return `${staleNote(resp, 'Execution data')}${banner()}
    ${info('Each cell is a position-specific simulation: it walks the order book for that position’s own size, then applies fees, funding and liquidation. It is not Central’s result scaled by margin.')}
    ${sec('Policy results by leverage', table({ id: 'ex-matrix', rows, emptyText: 'No simulation yet.', cols: [
    { key: 'policy_id', label: 'Policy', fmt: (r) => esc(name(r.policy_id)) }, { key: 'leverage', label: 'Leverage', num: true, fmt: (r) => lev(r.leverage), sort: (r) => (isNum(r.leverage) ? r.leverage : 0) },
    { key: 'n', label: 'Opportunities', num: true, fmt: (r) => count(r.n) }, { key: 'mean_usd', label: 'Mean net', num: true, fmt: (r) => signed(r.mean_usd), sort: (r) => r.mean_usd ?? null },
    { key: 'net_pnl_usd', label: 'Total net', num: true, fmt: (r) => signed(r.net_pnl_usd), sort: (r) => r.net_pnl_usd ?? null },
    { key: 'liquidated', label: 'Liquidated', num: true, fmt: (r) => count(r.liquidated), sort: (r) => r.liquidated ?? null },
    { key: 'evidence', label: 'Evidence', fmt: (r) => esc((r.evidence || []).map((e) => humanize(String(e).toLowerCase())).join(', ')) },
    { key: 'approximate', label: 'Approximate', num: true, fmt: (r) => (r.approximate ? pill(`${r.approximate} approximate`, 'warn') : esc('none')) }] }),
    d.scaled_estimates_note)}
    ${note(`Absolute leverage ceiling ${d.maximum_leverage ?? CEILING}×. ${d.venue_maximum_note || ''}`)}`;
}

// ------------------------------------------------------------------ policy leaderboard

export function exPolicies(ctx) {
  const resp = ctx.api.exPolicies;
  const g = stateGate(resp, 'policy leaderboard');
  if (g) return g;
  const policies = resp.data.policies || [];
  const cmp = ctx.api.exComparisons?.data?.windows || {};
  const cell = (pid, w) => {
    const row = (cmp[w] || []).find((x) => x.policy_id === pid);
    const m = row?.metrics;
    if (!m || !m.opportunities) return na(ABSENT.awaiting, 'No settled opportunity in this window');
    return `${signed(m.net_pnl_usd)} <span class="rl-dim">n=${esc(fmtInt(m.opportunities))}</span>`;
  };
  return `${staleNote(resp, 'Execution data')}${banner()}
    ${info('A leaderboard position is not a proven result. Only a completed frozen review of prospective evidence can confirm an improvement.')}
    ${sec('Policies', table({ id: 'ex-policies', rows: policies, emptyText: 'No policy registered yet.', cols: [
    { key: 'policy_id', label: 'Policy', fmt: (r) => esc(name(r.policy_id)) }, { key: 'kind', label: 'Kind', fmt: (r) => esc(humanize(String(r.kind || '').toLowerCase())) },
    { key: 'evidence_label', label: 'Evidence', fmt: (r) => label(r.evidence_label), sort: (r) => r.evidence_label || '' },
    { key: 'status', label: 'Review', fmt: (r) => (r.status ? pill(humanize(String(r.status).toLowerCase()), LABEL_TONE[r.status] || 'neutral') : na(ABSENT.awaiting, 'The frozen review has not run for this policy')) },
    { key: 'resolved', label: 'Resolved', num: true, fmt: (r) => count(r.resolved) }, { key: 'prospective', label: 'Prospective', num: true, fmt: (r) => count(r.prospective) },
    { key: 'unresolved', label: 'Unresolved', num: true, fmt: (r) => count(r.unresolved) }] }), 'Level 3 (active paper integration) is disabled and cannot be enabled by this engine.')}
    ${sec('Net result by window', table({ id: 'ex-windows', rows: policies, emptyText: 'No policy.', cols: [{ key: 'policy_id', label: 'Policy', fmt: (r) => esc(name(r.policy_id)) },
    ...WINDOWS.map((w) => ({ key: w, label: WINDOW_LABEL[w], num: true, fmt: (r) => cell(r.policy_id, w) }))] }),
    'Windows are preliminary diagnostics; they are never treated as statistical confirmation.')}
    ${sec('Versus Central, lifetime', table({ id: 'ex-vs', rows: (cmp.lifetime || []).filter((x) => x.policy_id !== 'central_original@1'), emptyText: 'No comparison yet.', cols: [
    { key: 'policy_id', label: 'Policy', fmt: (r) => esc(name(r.policy_id)) },
    { key: 'vs_central', label: 'All evidence', num: true, fmt: (r) => diff(r.vs_central), sort: (r) => diffSort(r.vs_central) },
    { key: 'vs_central_prospective', label: 'Prospective only', num: true, fmt: (r) => diff(r.vs_central_prospective), sort: (r) => diffSort(r.vs_central_prospective) }] }))}`;
}

// ------------------------------------------------------------------ missed and avoided

export function exMissed(ctx) {
  const resp = ctx.api.exLearning;
  const g = stateGate(resp, 'missed and avoided opportunities');
  if (g) return g;
  const m = resp.data.missed_avoided || {};
  const hs = ctx.api.exSimulations?.data?.hindsight || [];
  const counts = Object.entries(m.counts || {}).map(([k, v]) => ({ k, v }));
  return `${staleNote(resp, 'Execution data')}${banner()}
    ${info('These labels are hindsight. A skipped profitable opportunity is not automatically a mistake, and an avoided loss is not automatically skill.')}
    ${sec('Counts by label', table({ id: 'ex-missed', rows: counts, emptyText: 'No missed or avoided opportunity recorded.', cols: [
    { key: 'k', label: 'Label', fmt: (r) => esc(humanize(r.k.toLowerCase())) }, { key: 'v', label: 'Records', num: true, fmt: (r) => esc(fmtInt(r.v)) }] }), m.note)}
    ${sec('Hindsight comparisons', hs.length ? table({ id: 'ex-hind', rows: hs, cols: Object.keys(hs[0]).map((k) => ({ key: k, label: humanize(k), fmt: (r) => esc(String(r[k] ?? NA)) })) }) : empty('Nothing to compare yet'))}`;
}

// ------------------------------------------------------------------ what JEV learned

export function exLearning(ctx) {
  const resp = ctx.api.exLearning;
  const g = stateGate(resp, 'execution learning');
  if (g) return g;
  const d = resp.data;
  return `${staleNote(resp, 'Execution data')}${banner()}
    ${info(d.note || 'Every statement here is backed by a stored measurement.')}
    ${sec('Findings', table({ id: 'ex-findings', rows: d.findings || [], emptyText: 'No finding has been recorded yet.', cols: [
    { key: 'finding', label: 'Finding' }, { key: 'status', label: 'Status', fmt: (r) => pill(humanize(String(r.status).toLowerCase()), r.status === 'PRELIMINARY_OBSERVATION' ? 'neutral' : 'active') },
    { key: 'hist', label: 'Reconstructed n', num: true, fmt: (r) => count(r.historical_n) }, { key: 'pros', label: 'Prospective n', num: true, fmt: (r) => count(r.prospective_n) },
    { key: 'effect_usd', label: 'Effect / opp', num: true, fmt: (r) => signed(r.effect_usd), sort: (r) => r.effect_usd ?? null }] }),
    'A preliminary observation needs prospective confirmation before it can change anything.')}
    ${sec('Recurring execution mistakes', table({ id: 'ex-mistakes', rows: d.mistakes || [], emptyText: 'No recurring mistake has been identified.', cols: [
    { key: 'kind', label: 'Kind', fmt: (r) => esc(humanize(String(r.kind).toLowerCase())) }, { key: 'asset', label: 'Asset' }, { key: 'description', label: 'Description' },
    { key: 'occurrences', label: 'Occurrences', num: true, fmt: (r) => count(r.occurrences) }, { key: 'impact_usd', label: 'Impact', num: true, fmt: (r) => signed(r.impact_usd), sort: (r) => r.impact_usd ?? null },
    { key: 'status', label: 'Status', fmt: (r) => pill(humanize(String(r.status).toLowerCase()), r.learned ? 'good' : 'neutral') },
    { key: 'recurrence_after_correction', label: 'Recurred after correction', num: true, fmt: (r) => count(r.recurrence_after_correction) }] }),
    'A mistake is only marked learned when it stops recurring after a correction, with proof.')}
    ${sec('Research memory', table({ id: 'ex-memory', rows: d.research_memory || [], emptyText: 'No lesson has been recorded yet.', cols: [
    { key: 'kind', label: 'Kind', fmt: (r) => esc(humanize(String(r.kind || '').toLowerCase())) }, { key: 'finding', label: 'Lesson' }, { key: 'outcome', label: 'Outcome' }] }))}
    ${sec('Promotion decisions', table({ id: 'ex-promo', rows: d.promotions || [], emptyText: 'No policy has been reviewed for promotion.', cols: [
    { key: 'policy_id', label: 'Policy', fmt: (r) => esc(name(r.policy_id)) }, { key: 'level', label: 'Level', num: true }, { key: 'decision', label: 'Decision' }, { key: 'reason', label: 'Reason' }] }), d.levels_note)}`;
}

// ------------------------------------------------------------------ engine health

export function exEngine(ctx) {
  const resp = ctx.api.exStatus;
  const g = stateGate(resp, 'execution engine status');
  if (g) return g;
  const d = resp.data;
  const att = d.last_attempted_run;
  const ok = d.last_successful_run;
  const inc = ctx.api.exIncidents?.data || {};
  const integ = Object.entries(d.integrations || {}).map(([k, v]) => ({ name: k, ...v }));
  return `${staleNote(resp, 'Execution engine data')}${banner()}
    ${tiles([
    tile('Current state', esc(humanize(String(d.current_state || 'unknown').toLowerCase())), att ? `Last attempt ${utc(att.finished || att.started)} · ${humanize(String(att.status).toLowerCase())}` : '', d.current_state === 'IDLE' ? 'neutral' : 'active'),
    tile('Last successful run', ok ? esc(utc(ok.finished)) : na(ABSENT.awaiting), `${fmtInt(d.completed_runs)} completed runs`),
    tile('Pending simulations', count(d.pending_simulations), 'Drains over later runs'), tile('Reconciliation mismatches', count(d.reconciliation_mismatches), '', d.reconciliation_mismatches ? 'warn' : 'neutral'),
    tile('Resource deferrals', count(d.resource_deferrals)), tile('Stale sources', count((d.stale_sources || []).length), '', (d.stale_sources || []).length ? 'warn' : 'neutral')])}
    ${sec('Sources', table({ id: 'ex-src', rows: Object.entries(d.sources || {}).map(([k, v]) => ({ source: k, ...v })), emptyText: 'No source has been read yet.', cols: [{ key: 'source', label: 'Source', fmt: (r) => esc(humanize(r.source)) },
    { key: 'status', label: 'Status', fmt: (r) => esc(humanize(String(r.status))) }, { key: 'at', label: 'Read at (UTC)', fmt: (r) => when(r.at) }, { key: 'detail', label: 'Detail', fmt: (r) => esc(r.detail || '') }] }))}
    ${sec('Optional integrations', table({ id: 'ex-integ', rows: integ, cols: [{ key: 'name', label: 'Integration', fmt: (r) => esc(humanize(r.name)) },
    { key: 'status', label: 'Status', fmt: (r) => esc(humanize(String(r.status))) }, { key: 'detail', label: 'Detail', fmt: (r) => esc(r.detail || r.note || '') }] }),
    'Each integration is optional and read-only. A missing engine never blocks this one, and no regime or attribution evidence is invented in its place.')}
    ${sec('Scheduled tasks', table({ id: 'ex-tasks', rows: Object.entries(d.tasks || {}).map(([k, v]) => ({ task: k, ...v })), emptyText: 'No task has run yet.', cols: [{ key: 'task', label: 'Task', fmt: (r) => esc(humanize(r.task)) },
    { key: 'last_finished', label: 'Last finished (UTC)', fmt: (r) => when(r.last_finished) }, { key: 'last_success', label: 'Last success (UTC)', fmt: (r) => when(r.last_success) },
    { key: 'state', label: 'Result', fmt: (r) => pill(humanize(String(r.state || '').toLowerCase()), r.state === 'OK' ? 'good' : 'warn') }] }))}
    ${sec('Reconciliation against Central’s own ledger', table({ id: 'ex-recon', rows: inc.reconciliation || [], emptyText: 'Nothing reconciled yet.', cols: [
    { key: 'target_open', label: 'Target (UTC)', fmt: (r) => when(r.target_open) }, { key: 'asset', label: 'Asset' }, { key: 'classification', label: 'Result', fmt: (r) => pill(humanize(String(r.classification).toLowerCase()), r.classification === 'EXACT_REPLAY' ? 'good' : 'warn') },
    { key: 'recorded_pnl_usd', label: 'Central recorded', num: true, fmt: (r) => signed(r.recorded_pnl_usd) }, { key: 'replay_pnl_usd', label: 'Simulator replay', num: true, fmt: (r) => signed(r.replay_pnl_usd) },
    { key: 'difference_usd', label: 'Difference', num: true, fmt: (r) => signed(r.difference_usd) }] }))}
    ${sec('Incidents', table({ id: 'ex-inc', rows: inc.incidents || [], emptyText: 'No incidents recorded.', cols: [{ key: 'kind', label: 'Kind' }, { key: 'ref', label: 'Reference' }, { key: 'detail', label: 'Detail' }, { key: 'count', label: 'Count', num: true }, { key: 'last_seen', label: 'Last seen (UTC)', fmt: (r) => when(r.last_seen) }] }))}
    ${note(`Mode: ${d.mode || 'SHADOW_ONLY'}. Absolute leverage ceiling ${d.max_leverage ?? CEILING}×. Production activation: ${d.production_activation ? 'enabled' : 'disabled'}. The engine runs on its own schedule; this page never starts or triggers it.`)}`;
}
