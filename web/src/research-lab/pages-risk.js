// Risk & Capital Intelligence pages. SHADOW RESEARCH ONLY: nothing here changes Central Intelligence, an order, a leverage or a position size.
// Everything comes from the risk engine's published snapshots. Absent evidence is shown as such, never as zero, and reconstructed
// (historical) results are always kept visibly apart from prospective ones.
import {
  esc, na, ABSENT, tile, tiles, sec, note, info, warn, empty, pill, table, bar, staleNote, stateGate, pnlSpan, usd, utc,
} from './ui-kit.js';
import { humanize, isNum, fmtInt, NA } from './format.js';
import { execEvidenceFacts } from './engine-health.js';

const CEILING = 20;
const SCOPE = `Shadow research only. Nothing here changes Central Intelligence, an order, a leverage or a position size. Absolute leverage ceiling: ${CEILING}×.`;
const LABEL_TONE = {
  STATISTICALLY_SUPPORTED: 'good', HISTORICALLY_SUPPORTED: 'active', PRELIMINARY_EVIDENCE: 'active', PROSPECTIVE_TESTING: 'active',
  EARLY_OBSERVATION: 'neutral', INSUFFICIENT_EVIDENCE: 'neutral', NO_CONFIRMED_IMPROVEMENT: 'warn', DEGRADED: 'bad', REJECTED: 'bad',
};
const STATE_TONE = { NORMAL: 'neutral', RECOVERY: 'active', CAUTION: 'warn', REDUCED_RISK: 'warn', DEFENSIVE: 'bad', CAPITAL_PRESERVATION: 'bad' };
const SIGNAL_TONE = { POSITIVE_SIGNAL: 'active', NEGATIVE_SIGNAL: 'warn', NO_CLEAR_SIGNAL: 'neutral', TOO_FEW_OBSERVATIONS: 'neutral' };
const ANSWER_TONE = { PRELIMINARY_POSITIVE_SIGNAL: 'active', PRELIMINARY_NEGATIVE_SIGNAL: 'warn', NO_CLEAR_SIGNAL: 'neutral', INSUFFICIENT_EVIDENCE: 'neutral', NOT_CONNECTED: 'neutral' };
const CONCLUSION = {
  INSUFFICIENT_EVIDENCE: 'Insufficient evidence: no completed fixed-window review exists yet, so no improvement is claimed.',
  NO_CONFIRMED_IMPROVEMENT: 'No confirmed improvement: completed reviews did not show a benefit over Central.',
  FIXED_1X_CURRENTLY_SUPERIOR: 'Fixed 1× is currently superior to the adaptive policies.',
  EXISTING_POLICY_CURRENTLY_SUPERIOR: 'Central’s existing policy is currently superior.',
  ADAPTIVE_LEVERAGE_UNDERPERFORMING: 'Adaptive leverage is underperforming its benchmarks.',
  ADAPTIVE_RISK_IMPROVEMENT_CONFIRMED: 'A completed frozen review confirmed an improvement over Central and fixed 1×.',
};

const name = (id) => String(id || '').replace(/@\d+$/, '').replace(/_/g, ' ');
const when = (v) => (v ? esc(utc(v)) : esc(NA));
const pctOf = (v, d = 2) => (isNum(v) ? esc(`${(v * 100).toFixed(d)}%`) : na(ABSENT.unavailable));
const lev = (v) => (isNum(v) ? esc(`${v}×`) : na(ABSENT.unavailable));
const dec1 = (v) => (isNum(v) ? esc(v.toFixed(2)) : na(ABSENT.unavailable));
const money = (v) => (isNum(v) ? esc(usd(v)) : na(ABSENT.unavailable));
const signed = (v) => (isNum(v) ? pnlSpan(v) : na(ABSENT.unavailable));
const labelPill = (v) => (v ? pill(humanize(String(v).toLowerCase()), LABEL_TONE[v] || 'neutral') : na(ABSENT.awaiting));
const banner = () => `<div class="rl-warnbox rl-sealed" role="note"><strong>SHADOW RESEARCH ONLY</strong> — ${esc(SCOPE)}</div>`;

// ------------------------------------------------------------------ overview

export function rkOverview(ctx) {
  const resp = ctx.api.rkSummary;
  const g = stateGate(resp, 'risk summary');
  if (g) return g;
  const s = resp.data;
  const c = s.counts || {};
  const st = ctx.api.rkStatus?.data;
  const central = (s.headline || []).find((h) => h.policy_id === 'central_incumbent@1')?.lifetime;
  const rows = [...(s.headline || [])].sort((a, b) => (b.lifetime?.net_pnl_usd ?? -Infinity) - (a.lifetime?.net_pnl_usd ?? -Infinity));
  return `${staleNote(resp, 'Risk data')}${banner()}
    ${info(CONCLUSION[s.conclusion] || String(s.conclusion || 'INSUFFICIENT_EVIDENCE').replace(/_/g, ' '))}
    ${tiles([
    tile('Opportunities observed', esc(fmtInt(c.opportunities)), `${fmtInt(c.settled)} settled`), tile('Prospective opportunities', esc(fmtInt(c.prospective)), 'Registered before the outcome was known', c.prospective ? 'active' : 'neutral'),
    tile('Shadow decisions', esc(fmtInt(c.decisions)), `${fmtInt(c.policies)} policies`), tile('Central net result', central ? pnlSpan(central.net_pnl_usd) : na(ABSENT.awaiting), 'Its own recorded paper outcomes'),
    tile('Missed opportunities', esc(fmtInt(st?.missed_opportunities)), 'Recorded, never reconstructed as prospective'),
    tile('Leverage ceiling', esc(`${CEILING}×`), 'Enforced in every layer', 'neutral')])}
    ${sec('Policies, lifetime', table({ id: 'rk-policies', rows, emptyText: 'No policy has settled an opportunity yet.', cols: [
    { key: 'policy_id', label: 'Policy', fmt: (r) => esc(name(r.policy_id)) }, { key: 'role', label: 'Role', fmt: (r) => esc(humanize(r.role || '')) },
    { key: 'evidence_label', label: 'Evidence', fmt: (r) => labelPill(r.evidence_label), sort: (r) => r.evidence_label || '' },
    { key: 'net', label: 'Net result', num: true, fmt: (r) => signed(r.lifetime?.net_pnl_usd), sort: (r) => r.lifetime?.net_pnl_usd ?? null },
    { key: 'roi', label: 'Net ROI', num: true, fmt: (r) => pctOf(r.lifetime?.net_roi), sort: (r) => r.lifetime?.net_roi ?? null },
    { key: 'trades', label: 'Trades', num: true, fmt: (r) => (isNum(r.lifetime?.trades) ? esc(fmtInt(r.lifetime.trades)) : esc(NA)), sort: (r) => r.lifetime?.trades ?? null },
    { key: 'nt', label: 'No trade', num: true, fmt: (r) => (isNum(r.lifetime?.no_trade) ? esc(fmtInt(r.lifetime.no_trade)) : esc(NA)), sort: (r) => r.lifetime?.no_trade ?? null },
    { key: 'avg', label: 'Avg leverage', num: true, fmt: (r) => (isNum(r.lifetime?.avg_leverage) ? esc(`${r.lifetime.avg_leverage.toFixed(2)}×`) : na(ABSENT.notApplicable, 'No trades')), sort: (r) => r.lifetime?.avg_leverage ?? null },
    { key: 'max', label: 'Max leverage', num: true, fmt: (r) => lev(r.lifetime?.max_leverage), sort: (r) => r.lifetime?.max_leverage ?? null },
    { key: 'dd', label: 'Max drawdown', num: true, fmt: (r) => pctOf(r.lifetime?.max_drawdown), sort: (r) => r.lifetime?.max_drawdown ?? null },
    { key: 'liq', label: 'Liquidations', num: true, fmt: (r) => (isNum(r.lifetime?.liquidations) ? esc(fmtInt(r.lifetime.liquidations)) : esc(NA)), sort: (r) => r.lifetime?.liquidations ?? null }] }),
    'Lifetime figures combine prospective and reconstructed evidence; the Policy Comparison page separates them. A higher net result is not a verified improvement.')}
    ${sec('Questions JEV is asking itself', table({ id: 'rk-questions', rows: s.questions || [], emptyText: 'No comparison is available yet.', cols: [
    { key: 'question', label: 'Question' }, { key: 'answer', label: 'Answer', fmt: (r) => pill(humanize(String(r.answer).toLowerCase()), ANSWER_TONE[r.answer] || 'neutral') },
    { key: 'detail', label: 'Evidence', fmt: (r) => esc(r.detail || '') }] }), 'Descriptive signals only. A question is answered with a verdict only after the frozen review.')}
    ${note(s.note || SCOPE)}`;
}

// ------------------------------------------------------------------ current decisions

const candidateTable = (d, id) => table({ id, rows: d.candidates || [], emptyText: 'No candidates were assessed.', rowAttrs: (r) => (r.selected ? 'class="rl-selected" aria-selected="true"' : ''), cols: [
  { key: 'leverage', label: 'Leverage', num: true, fmt: (r) => esc(r.leverage === 0 ? 'No trade' : `${r.leverage}×`) },
  { key: 'eligible', label: 'Status', fmt: (r) => (r.selected ? pill('Selected', 'good') : r.eligible ? pill('Eligible', 'neutral') : pill('Rejected', 'warn')), sort: (r) => (r.selected ? 2 : r.eligible ? 1 : 0) },
  { key: 'margin_usd', label: 'Margin', num: true, fmt: (r) => money(r.margin_usd) }, { key: 'notional_usd', label: 'Notional', num: true, fmt: (r) => money(r.notional_usd) },
  { key: 'expected_net_usd', label: 'Expected net', num: true, fmt: (r) => signed(r.expected_net_usd), sort: (r) => r.expected_net_usd ?? null },
  { key: 'lower_bound_usd', label: 'Cautious estimate', num: true, title: 'Lower bound of the expected net result', fmt: (r) => signed(r.lower_bound_usd), sort: (r) => r.lower_bound_usd ?? null },
  { key: 'estimated_downside_usd', label: 'Stress downside', num: true, fmt: (r) => money(r.estimated_downside_usd), sort: (r) => r.estimated_downside_usd ?? null },
  { key: 'cost_usd', label: 'Fees and slippage', num: true, fmt: (r) => money(r.cost_usd) },
  { key: 'funding_usd', label: 'Funding', num: true, fmt: (r) => (isNum(r.funding_usd) ? signed(r.funding_usd) : na(ABSENT.unavailable, 'No funding rate was available')), sort: (r) => r.funding_usd ?? null },
  { key: 'liquidation_distance', label: 'Liquidation distance', num: true, fmt: (r) => (isNum(r.liquidation_distance) ? esc(`${(r.liquidation_distance * 100).toFixed(2)}%${r.liquidation_approximate ? ' ≈' : ''}`) : na(ABSENT.notApplicable)), sort: (r) => r.liquidation_distance ?? null },
  { key: 'rejections', label: 'Why not', fmt: (r) => esc((r.rejections || []).map((x) => humanize(String(x).toLowerCase())).join(', ') || (r.leverage === 0 ? '' : 'none')) }] });

export function rkCurrent(ctx) {
  const resp = ctx.api.rkCurrent;
  const g = stateGate(resp, 'current risk decisions');
  if (g) return g;
  const blocks = ['BTC', 'ETH'].map((asset) => {
    const a = resp.data.assets?.[asset];
    if (!a) return sec(asset, empty('No Central opportunity observed yet'));
    const o = a.opportunity;
    const d = a.decisions?.[a.recommendation_policy];
    const compare = Object.values(a.decisions || {}).filter(Boolean);
    return sec(`${asset} — target ${utc(o.target_open)}`, `
      <div class="rl-facts"><div><span class="rl-dim">Central direction</span> ${esc(o.side)} · P(up) ${isNum(o.p) ? esc(o.p.toFixed(4)) : na()}</div>
      <div><span class="rl-dim">Central leverage / margin (active)</span> ${esc(`${o.central_leverage}× / ${usd(o.central_margin_usd)}`)} <span class="rl-dim">cap</span> ${esc(`${o.central_cap}×`)}</div>
      <div><span class="rl-dim">Evidence</span> ${pill(humanize(String(o.provenance || '').toLowerCase()), o.provenance === 'PROSPECTIVE' ? 'active' : 'neutral')}</div></div>
      ${d ? `<div class="rl-facts"><div><span class="rl-dim">Shadow recommendation (${esc(name(d.policy_id))})</span> <strong>${esc(d.action === 'NO_TRADE' ? 'No trade' : `${d.leverage}× · margin ${usd(d.margin_usd)} · notional ${usd(d.notional_usd)}`)}</strong></div>
      <div><span class="rl-dim">Maximum feasible now</span> ${lev(d.maximum_feasible)} <span class="rl-dim">of an absolute</span> ${esc(`${d.absolute_ceiling}×`)}</div>
      <div><span class="rl-dim">Risk budget</span> ${money(d.risk_budget_usd)}</div>
      <div><span class="rl-dim">Evidence status</span> ${labelPill(d.evidence_status)} <span class="rl-dim">effective sample</span> ${dec1(d.effective_n)}</div>
      <div><span class="rl-dim">Drawdown state</span> ${pill(humanize(String(d.drawdown_state || 'unknown').toLowerCase()), STATE_TONE[d.drawdown_state] || 'neutral')}</div>
      <div><span class="rl-dim">Registered</span> ${when(d.registered_at)} <span class="rl-dim">evidence up to</span> ${when(d.evidence_cutoff)}</div></div>` : empty('No shadow decision registered for this opportunity yet')}
      ${(a.why_this_leverage || []).length ? `<div class="rl-sec-title rl-spaced">Why this leverage</div><ul class="rl-list">${a.why_this_leverage.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}
      ${d ? `<details class="rl-detail"><summary>All ${esc((d.candidates || []).length)} leverage candidates, 0× to ${esc(CEILING)}×</summary>${candidateTable(d, `rk-cand-${asset}`)}</details>` : ''}
      <div class="rl-sec-title rl-spaced">Same opportunity, different policies</div>
      ${table({ id: `rk-cmp-${asset}`, rows: compare, cols: [{ key: 'policy_id', label: 'Policy', fmt: (r) => esc(name(r.policy_id)) },
    { key: 'leverage', label: 'Leverage', num: true, fmt: (r) => esc(r.action === 'NO_TRADE' ? 'No trade' : `${r.leverage}×`) }, { key: 'margin_usd', label: 'Margin', num: true, fmt: (r) => money(r.margin_usd) },
    { key: 'reason', label: 'Reason', fmt: (r) => esc(humanize(String(r.reason || '').toLowerCase())) }] })}`, a.note);
  }).join('');
  return `${staleNote(resp, 'Risk data')}${banner()}${blocks}`;
}

// ------------------------------------------------------------------ leverage evidence

export function rkLeverage(ctx) {
  const resp = ctx.api.rkLeverage;
  const g = stateGate(resp, 'leverage evidence');
  if (g) return g;
  const d = resp.data;
  const per = (asset) => sec(`${asset} — what Central's own trials say per leverage`, table({ id: `rk-lev-${asset}`, rows: d.by_leverage?.[asset] || [], emptyText: 'No settled opportunity yet.', cols: [
    { key: 'leverage', label: 'Leverage', num: true, fmt: (r) => esc(`${r.leverage}×`) }, { key: 'opportunities', label: 'Opportunities', num: true, fmt: (r) => esc(fmtInt(r.opportunities)) },
    { key: 'prospective', label: 'Prospective', num: true, fmt: (r) => esc(fmtInt(r.prospective)) }, { key: 'reconstructed', label: 'Reconstructed', num: true, fmt: (r) => esc(fmtInt(r.reconstructed)) },
    { key: 'mean_net_usd', label: 'Mean net', num: true, fmt: (r) => signed(r.mean_net_usd) }, { key: 'worst_usd', label: 'Worst', num: true, fmt: (r) => signed(r.worst_usd) },
    { key: 'best_usd', label: 'Best', num: true, fmt: (r) => signed(r.best_usd) }, { key: 'losing_share', label: 'Losing share', num: true, fmt: (r) => pctOf(r.losing_share, 1) }] }));
  const dist = (r) => {
    const total = Object.values(r.distribution || {}).reduce((a, b) => a + b, 0);
    return total ? Object.entries(r.distribution).sort((a, b) => Number(a[0]) - Number(b[0])).map(([l, n]) => `<div class="rl-prog-row"><span>${esc(l)}×</span>${bar(n / total, `${l}×`)}<span class="rl-dim">${esc(fmtInt(n))}</span></div>`).join('') : na(ABSENT.notApplicable, 'No trades');
  };
  return `${staleNote(resp, 'Risk data')}${banner()}
    ${tiles([tile('Independent opportunities', esc(fmtInt(d.independent_opportunities)), 'Each counts once however many leverages Central simulated'), tile('Absolute ceiling', esc(`${d.absolute_ceiling}×`), 'Never exceeded')])}
    ${per('BTC')}${per('ETH')}
    ${sec('Leverage actually chosen, by policy', table({ id: 'rk-pol-lev', rows: d.by_policy || [], emptyText: 'No decision yet.', cols: [
    { key: 'policy_id', label: 'Policy', fmt: (r) => esc(name(r.policy_id)) }, { key: 'decisions', label: 'Decisions', num: true, fmt: (r) => esc(fmtInt(r.decisions)) },
    { key: 'trades', label: 'Trades', num: true, fmt: (r) => esc(fmtInt(r.trades)) }, { key: 'no_trade', label: 'No trade', num: true, fmt: (r) => esc(fmtInt(r.no_trade)) },
    { key: 'average_leverage', label: 'Average', num: true, fmt: (r) => (isNum(r.average_leverage) ? esc(`${r.average_leverage.toFixed(2)}×`) : na(ABSENT.notApplicable, 'No trades')), sort: (r) => r.average_leverage ?? null },
    { key: 'maximum_leverage', label: 'Maximum', num: true, fmt: (r) => lev(r.maximum_leverage), sort: (r) => r.maximum_leverage ?? null },
    { key: 'distribution', label: 'Distribution', fmt: dist }] }))}
    ${warn((d.limitations || []).join(' '))}${note(d.note || '')}`;
}

// ------------------------------------------------------------------ capital allocation

export function rkAllocation(ctx) {
  const resp = ctx.api.rkAllocation;
  const g = stateGate(resp, 'capital allocation');
  if (g) return g;
  const d = resp.data;
  return `${staleNote(resp, 'Risk data')}${banner()}
    ${sec('Shadow portfolios', table({ id: 'rk-alloc-port', rows: d.portfolios || [], emptyText: 'No portfolio snapshot yet.', cols: [
    { key: 'policy_id', label: 'Policy', fmt: (r) => esc(name(r.policy_id)) }, { key: 'at', label: 'As of (UTC)', fmt: (r) => when(r.at) },
    { key: 'equity_usd', label: 'Equity', num: true, fmt: (r) => money(r.equity_usd) }, { key: 'cash_usd', label: 'Cash', num: true, fmt: (r) => money(r.cash_usd) },
    { key: 'committed_margin_usd', label: 'Margin committed', num: true, fmt: (r) => money(r.committed_margin_usd) }, { key: 'notional_usd', label: 'Notional exposure', num: true, fmt: (r) => money(r.notional_usd) },
    { key: 'effective_leverage', label: 'Effective leverage', num: true, fmt: (r) => (isNum(r.effective_leverage) ? esc(`${r.effective_leverage.toFixed(2)}×`) : na()) },
    { key: 'open_positions', label: 'Open positions', num: true, fmt: (r) => esc(fmtInt(r.open_positions)) }] }), d.note)}
    ${sec(`Latest BTC/ETH reservations${d.latest_group_start ? ` — ${utc(d.latest_group_start)}` : ''}`, table({ id: 'rk-alloc-res', rows: d.reservations || [], emptyText: 'No capital was reserved for the latest opportunity.', cols: [
    { key: 'policy_id', label: 'Policy', fmt: (r) => esc(name(r.policy_id)) }, { key: 'asset', label: 'Asset' },
    { key: 'available_before_usd', label: 'Available before', num: true, fmt: (r) => money(r.available_before_usd) }, { key: 'reserved_margin_usd', label: 'Reserved', num: true, fmt: (r) => money(r.reserved_margin_usd) },
    { key: 'available_after_usd', label: 'Available after', num: true, fmt: (r) => money(r.available_after_usd) },
    { key: 'correlation', label: 'BTC/ETH correlation', num: true, fmt: (r) => (isNum(r.correlation) ? esc(r.correlation.toFixed(2)) : na(ABSENT.unavailable)) },
    { key: 'correlation_source', label: 'Correlation source', fmt: (r) => esc(humanize(String(r.correlation_source || '').toLowerCase())) }] }),
    'Reservations are sequential and atomic; capital reserved for one asset is unavailable to the other.')}`;
}

// ------------------------------------------------------------------ drawdown protection

export function rkDrawdown(ctx) {
  const resp = ctx.api.rkDrawdown;
  const g = stateGate(resp, 'drawdown protection');
  if (g) return g;
  const d = resp.data;
  const p = d.protection_effect;
  return `${staleNote(resp, 'Risk data')}${banner()}
    ${sec('Current protection state', table({ id: 'rk-dd-cur', rows: d.current || [], emptyText: 'No portfolio has been evaluated yet.', cols: [
    { key: 'policy_id', label: 'Policy', fmt: (r) => esc(name(r.policy_id)) },
    { key: 'state', label: 'State', fmt: (r) => (r.state ? pill(humanize(r.state.toLowerCase()), STATE_TONE[r.state] || 'neutral') : na(ABSENT.awaiting)) },
    { key: 'drawdown', label: 'Drawdown now', num: true, fmt: (r) => pctOf(r.drawdown) }, { key: 'max_drawdown', label: 'Maximum drawdown', num: true, fmt: (r) => pctOf(r.max_drawdown) },
    { key: 'equity_usd', label: 'Equity', num: true, fmt: (r) => money(r.equity_usd) }, { key: 'peak_usd', label: 'Peak', num: true, fmt: (r) => money(r.peak_usd) }] }), d.note)}
    ${sec('Did protection help?', p ? `<div class="rl-facts"><div><span class="rl-dim">Matched opportunities</span> ${esc(fmtInt(p.matched_opportunities))}</div>
      <div><span class="rl-dim">Losses potentially avoided</span> ${money(p.losses_potentially_avoided_usd)}</div>
      <div><span class="rl-dim">Profits potentially missed</span> ${money(p.profits_potentially_missed_usd)}</div></div>${note(p.note)}` : empty('Not measurable yet', 'Needs settled opportunities for both the protected and the unprotected policy.'))}
    ${sec('State changes', table({ id: 'rk-dd-changes', rows: d.state_changes || [], emptyText: 'No state change has been recorded.', cols: [
    { key: 'at', label: 'UTC', fmt: (r) => when(r.at) }, { key: 'policy_id', label: 'Policy', fmt: (r) => esc(name(r.policy_id)) },
    { key: 'state', label: 'State', fmt: (r) => pill(humanize(String(r.state).toLowerCase()), STATE_TONE[r.state] || 'neutral') }, { key: 'drawdown', label: 'Drawdown', num: true, fmt: (r) => pctOf(r.drawdown) }, { key: 'reason', label: 'Reason' }] }))}`;
}

// ------------------------------------------------------------------ policy comparison and verification

const WINDOW_LABEL = { last_24_hours: '24 hours', last_7_days: '7 days', last_30_days: '30 days', last_60_days: '60 days', last_90_days: '90 days', lifetime: 'Lifetime' };

export function rkCompare(ctx) {
  const resp = ctx.api.rkPortfolios;
  const g = stateGate(resp, 'policy comparison');
  if (g) return g;
  const policies = resp.data.policies || [];
  const wins = resp.data.windows || [];
  const reviews = ctx.api.rkComparisons?.data?.reviews || [];
  const cell = (e, w, prov) => {
    const m = e.windows?.[w]?.[prov]?.metrics;
    if (!m || !m.opportunities) return na(ABSENT.awaiting, 'No settled opportunity in this window');
    return `${pnlSpan(m.net_pnl_usd)} <span class="rl-dim">n=${esc(fmtInt(m.opportunities))}</span>`;
  };
  const vs = (e, prov) => {
    const v = e.windows?.lifetime?.[prov]?.versus?.['central_incumbent@1'];
    if (!v || !v.n) return na(ABSENT.awaiting);
    return `${pill(humanize(String(v.signal).toLowerCase()), SIGNAL_TONE[v.signal] || 'neutral')} <span class="rl-dim">${isNum(v.mean_diff_usd) ? esc(`${v.mean_diff_usd >= 0 ? '+' : '−'}${Math.abs(v.mean_diff_usd).toFixed(2)} / opp, n=${v.n}`) : ''}</span>`;
  };
  return `${staleNote(resp, 'Risk data')}${banner()}
    ${info('A leaderboard position is not a proven result. Prospective evidence (decided before the outcome) and reconstructed evidence (computed afterwards) are never mixed in one figure.')}
    ${sec('Versus Central, lifetime', table({ id: 'rk-cmp-central', rows: policies.filter((e) => e.policy_id !== 'central_incumbent@1'), emptyText: 'No challenger registered yet.', cols: [
    { key: 'policy_id', label: 'Policy', fmt: (e) => esc(name(e.policy_id)) }, { key: 'role', label: 'Role', fmt: (e) => esc(humanize(e.role || '')) },
    { key: 'evidence_label', label: 'Evidence', fmt: (e) => labelPill(e.evidence_label) }, { key: 'verdict', label: 'Frozen review', fmt: (e) => (e.verdict ? pill(humanize(String(e.verdict).toLowerCase()), LABEL_TONE[e.verdict] || 'neutral') : na(ABSENT.awaiting, 'The frozen review has not run for this policy')) },
    { key: 'pros', label: 'Prospective vs Central', fmt: (e) => vs(e, 'PROSPECTIVE') }, { key: 'hist', label: 'Reconstructed vs Central', fmt: (e) => vs(e, 'HISTORICAL_RECONSTRUCTION') },
    { key: 'pd', label: 'Prospective decisions', num: true, fmt: (e) => esc(fmtInt(e.prospective_decisions)) }] }))}
    ${['PROSPECTIVE', 'HISTORICAL_RECONSTRUCTION'].map((prov) => sec(`Net result by window — ${prov === 'PROSPECTIVE' ? 'prospective evidence' : 'reconstructed evidence'}`, table({ id: `rk-win-${prov}`, rows: policies, emptyText: 'No policy.', cols: [
    { key: 'policy_id', label: 'Policy', fmt: (e) => esc(name(e.policy_id)) },
    ...wins.map((w) => ({ key: w, label: WINDOW_LABEL[w] || humanize(w), num: true, fmt: (e) => cell(e, w, prov), sort: (e) => e.windows?.[w]?.[prov]?.metrics?.net_pnl_usd ?? null }))] }),
    prov === 'PROSPECTIVE' ? 'These are the only results that can count towards the frozen review.' : 'Computed after the fact from evidence that existed at each moment; informative, never a confirmation.')).join('')}
    ${sec('Completed frozen reviews', reviews.length ? table({ id: 'rk-reviews', rows: reviews, cols: [{ key: 'policy_id', label: 'Policy', fmt: (r) => esc(name(r.policy_id)) },
    { key: 'verdict', label: 'Verdict', fmt: (r) => pill(humanize(String(r.verdict).toLowerCase()), LABEL_TONE[r.verdict] || 'neutral') }, { key: 'reviewed_at', label: 'Reviewed (UTC)', fmt: (r) => when(r.reviewed_at) },
    { key: 'family_size', label: 'Policies in the family', num: true }] }) : empty('No review has completed', 'A review needs at least 12 complete prospective weekly blocks and runs once per policy.'),
    'Level 3 (active paper integration) is disabled and cannot be enabled by this engine.')}`;
}

// ------------------------------------------------------------------ trade review

export function rkTrades(ctx) {
  const resp = ctx.api.rkTrades;
  const g = stateGate(resp, 'trade review');
  if (g) return g;
  const d = resp.data;
  const rows = d.opportunities || [];
  const body = rows.map((o) => `<details class="rl-detail"><summary>${esc(o.asset)} · ${esc(utc(o.target_open))} · ${esc(o.side)} · Central ${esc(`${o.central.leverage}×`)} ${o.settled ? `→ ${esc(usd(o.central.pnl_usd))}` : '(open)'} · ${esc(humanize(String(o.provenance).toLowerCase()))}</summary>
    <div class="rl-facts"><div><span class="rl-dim">Central exit</span> ${esc(o.central.exit_reason ? humanize(String(o.central.exit_reason).toLowerCase()) : NA)}</div>
    <div><span class="rl-dim">Hindsight</span> ${o.hindsight ? `${esc(o.hindsight.best_leverage)}× would have been best (${esc(usd(o.hindsight.best_pnl_usd))}). ${esc(o.hindsight.label)}` : na(ABSENT.awaiting, 'Not settled')}</div>
    <div><span class="rl-dim">Fees and funding</span> ${esc(o.fees_funding?.reason || NA)}</div>
    <div><span class="rl-dim">Maximum adverse / favourable</span> ${na(ABSENT.unavailable, o.excursions?.reason || '')}</div></div>
    ${o.leverage_curve_fixed_margin ? table({ id: `rk-curve-${o.asset}-${o.start_ms}`, rows: o.leverage_curve_fixed_margin, caption: 'Net result at each leverage, fixed $500 margin (Central’s own trial).', cols: [
    { key: 'leverage', label: 'Leverage', num: true, fmt: (r) => esc(`${r.leverage}×`) }, { key: 'pnl_usd', label: 'Net result', num: true, fmt: (r) => signed(r.pnl_usd) }] }) : ''}
    ${table({ id: `rk-dec-${o.asset}-${o.start_ms}`, rows: o.decisions || [], emptyText: 'No shadow decision.', cols: [{ key: 'policy_id', label: 'Policy', fmt: (r) => esc(name(r.policy_id)) },
    { key: 'action', label: 'Decision', fmt: (r) => esc(r.action === 'NO_TRADE' ? 'No trade' : `${r.leverage}× · ${usd(r.margin_usd)}`) },
    { key: 'pnl_usd', label: 'Settled', num: true, fmt: (r) => (r.settled ? `${signed(r.pnl_usd)}${r.approximate ? ' ≈' : ''}` : na(ABSENT.awaiting)), sort: (r) => r.pnl_usd ?? null },
    { key: 'provenance', label: 'Evidence', fmt: (r) => esc(humanize(String(r.provenance).toLowerCase())) }, { key: 'reason', label: 'Reason', fmt: (r) => esc(humanize(String(r.reason || '').toLowerCase())) }] })}
    </details>`).join('');
  return `${staleNote(resp, 'Risk data')}${banner()}${rows.length ? body : empty('No opportunity has been observed yet')}${d.truncated ? note('Only the most recent opportunities are listed.') : ''}${note(d.note || '')}`;
}

// ------------------------------------------------------------------ what JEV learned

export function rkLearning(ctx) {
  const resp = ctx.api.rkLearning;
  const g = stateGate(resp, 'risk learning');
  if (g) return g;
  const d = resp.data;
  const rec = d.recurrence || {};
  return `${staleNote(resp, 'Risk data')}${banner()}
    ${tiles([tile('Settled opportunities', esc(fmtInt(d.counts?.settled)), `${fmtInt(d.counts?.prospective)} prospective`),
    tile('Higher leverage reversed a profit', esc(fmtInt(rec.higher_leverage_reversed_profit)), isNum(rec.rate) ? `${(rec.rate * 100).toFixed(1)}% of settled opportunities` : 'Rate not measurable yet'),
    tile('Missed opportunities', esc(fmtInt(d.counts?.missed)), 'Never reconstructed as prospective')])}
    ${sec('Findings', table({ id: 'rk-findings', rows: d.findings || [], emptyText: 'No finding has been recorded yet.', cols: [
    { key: 'recorded_at', label: 'Recorded (UTC)', fmt: (r) => when(r.recorded_at) }, { key: 'kind', label: 'Kind', fmt: (r) => esc(humanize(String(r.kind).toLowerCase())) }, { key: 'asset', label: 'Asset' },
    { key: 'finding', label: 'Finding' }, { key: 'status', label: 'Status', fmt: (r) => pill(humanize(String(r.status).toLowerCase()), r.status === 'HINDSIGHT_ONLY' ? 'neutral' : 'active') }] }), d.provenance_note)}
    ${sec('Research memory', table({ id: 'rk-memory', rows: d.memory || [], emptyText: 'No lesson has been recorded yet.', cols: [{ key: 'recorded_at', label: 'Recorded (UTC)', fmt: (r) => when(r.recorded_at) },
    { key: 'kind', label: 'Kind', fmt: (r) => esc(humanize(String(r.kind).toLowerCase())) }, { key: 'finding', label: 'Lesson' }, { key: 'outcome', label: 'Outcome' }, { key: 'status', label: 'Status', fmt: (r) => esc(humanize(String(r.status).toLowerCase())) }] }),
    'Unsuccessful approaches are kept so they are not tried again.')}`;
}

// ------------------------------------------------------------------ engine health

export function rkEngine(ctx) {
  const resp = ctx.api.rkStatus;
  const g = stateGate(resp, 'risk engine status');
  if (g) return g;
  const d = resp.data;
  const e = d.engine || {};
  const inc = ctx.api.rkIncidents?.data?.incidents || [];
  const integ = Object.entries(d.integrations || {}).map(([k, v]) => ({ name: k, ...v }));
  return `${staleNote(resp, 'Risk engine data')}${banner()}
    ${tiles([tile('Last successful run', e.last_success ? esc(utc(e.last_success)) : na(ABSENT.awaiting), e.stale ? 'Stale' : '', e.stale ? 'warn' : 'neutral'), tile('Runs recorded', esc(fmtInt(e.runs_total))),
    tile('Pending settlements', esc(fmtInt(d.pending_settlements)), 'Opportunities awaiting an outcome'), tile('Unresolved incidents', esc(fmtInt(d.unresolved_incidents)), '', d.unresolved_incidents ? 'warn' : 'neutral'),
    tile('Resource deferrals (24h)', esc(fmtInt(d.resource_deferrals_24h)))])}
    ${sec('Execution evidence', execEvidenceFacts(e, resp.freshness))}
    ${sec('Sources', Object.keys(d.sources || {}).length ? table({ id: 'rk-src', rows: Object.entries(d.sources).map(([k, v]) => ({ source: k, ...v })), cols: [{ key: 'source', label: 'Source' },
    { key: 'status', label: 'Status' }, { key: 'latest_source', label: 'Latest source data (UTC)', fmt: (r) => when(r.latest_source) }, { key: 'read_at', label: 'Read at (UTC)', fmt: (r) => when(r.read_at) }, { key: 'detail', label: 'Detail', fmt: (r) => esc(r.detail || '') }] }) : empty('No source has been read yet'))}
    ${sec('Optional integrations', table({ id: 'rk-integ', rows: integ, cols: [{ key: 'name', label: 'Integration', fmt: (r) => esc(humanize(r.name)) }, { key: 'contract', label: 'Contract' },
    { key: 'status', label: 'Status', fmt: (r) => esc(humanize(String(r.status))) }, { key: 'used_for', label: 'How it is used', fmt: (r) => esc(r.used_for || '') }] }),
    'Each integration is a versioned, read-only contract with a recorded fallback. The engine reduces exposure on advice from another engine; it never increases it.')}
    ${sec('Scheduled tasks', Object.keys(d.tasks || {}).length ? table({ id: 'rk-tasks', rows: Object.entries(d.tasks).map(([k, v]) => ({ task: k, ...v })), cols: [{ key: 'task', label: 'Task' }, { key: 'last_run', label: 'Last finished (UTC)', fmt: (r) => when(r.last_run) }, { key: 'status', label: 'Result' }] }) : empty('No task has run yet'))}
    ${sec('Incidents', inc.length ? table({ id: 'rk-inc', rows: inc, cols: [{ key: 'kind', label: 'Kind' }, { key: 'ref', label: 'Reference' }, { key: 'detail', label: 'Detail' }, { key: 'count', label: 'Count', num: true },
    { key: 'last_seen', label: 'Last seen (UTC)', fmt: (r) => when(r.last_seen) }] }) : empty('No incidents recorded'))}
    ${note(`Mode: ${d.operating_mode || 'SHADOW RESEARCH ONLY'}. Absolute leverage ceiling ${d.absolute_leverage_ceiling ?? CEILING}×. Production activation: ${d.production_activation || 'disabled'}. The engine runs on its own schedule; this page never starts or triggers it.`)}`;
}
