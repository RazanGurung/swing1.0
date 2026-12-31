// Central Decision Fusion pages. AUTONOMOUS PAPER TRADING ONLY / NO REAL FUNDS / NO CONTROL OVER EXISTING CENTRAL.
// Everything comes from the fusion engine's published snapshots. Absent evidence is shown as such, never as zero. A preliminary difference is never
// presented as an improvement: only the independent evaluator's conclusion, which needs the full frozen evidence requirements, can say so.
import {
  esc, na, ABSENT, tile, tiles, sec, note, info, warn, empty, pill, table, staleNote, stateGate, pnlSpan, usd, utc, progress,
} from './ui-kit.js';
import { humanize, isNum, fmtInt, NA } from './format.js';
import { valueChart } from './charts.js';

export const FUSION_BANNER = 'AUTONOMOUS PAPER TRADING ONLY / NO REAL FUNDS / NO CONTROL OVER EXISTING CENTRAL';
const banner = () => `<div class="rl-warnbox rl-sealed" role="note"><strong>${esc(FUSION_BANNER)}</strong> — Decision Fusion trades only its own virtual portfolios. It reads the existing Central Intelligence and never changes it, its orders, leverage or positions, and this dashboard has no control that could.</div>`;

const TONE = {
  VALIDATED_IMPROVEMENT: 'good', FUSION_OUTPERFORMING: 'active', COLLECTING_EVIDENCE: 'active', COMPARABLE: 'neutral', INCONCLUSIVE: 'neutral',
  INSUFFICIENT_EVIDENCE: 'neutral', FUSION_UNDERPERFORMING: 'bad',
};
const concl = (c) => pill(humanize(String(c || 'INSUFFICIENT_EVIDENCE').toLowerCase()), TONE[c] || 'neutral');
const ROLE_TONE = { PRIMARY: 'active', FROZEN: 'good', CHALLENGER: 'neutral', ABLATION: 'neutral' };
const role = (r) => pill(humanize(String(r || '').toLowerCase()), ROLE_TONE[r] || 'neutral');
const cnt = (v) => (isNum(v) ? esc(fmtInt(v)) : esc(NA));
const lev = (v) => (isNum(v) ? esc(`${v}×`) : esc(NA));
const roiPct = (v) => (isNum(v) ? `<span class="${v > 0 ? 'rl-pos' : v < 0 ? 'rl-neg' : 'rl-flat'}">${esc(`${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v * 100).toFixed(2)}%`)}</span>` : na(ABSENT.insufficient));
const p3 = (v) => (isNum(v) ? esc(v.toFixed(3)) : na(ABSENT.unavailable));
const pc = (v) => (isNum(v) ? esc(`${(v * 100).toFixed(1)}%`) : na(ABSENT.unavailable));
const sideChip = (s) => (s ? pill(humanize(String(s).toLowerCase()), 'active') : esc(NA));
const act = (a) => (a === 'TRADE' ? pill('Trade', 'active') : pill('No trade', 'neutral', 'No trade is a measured decision, not a missing one'));
const lbl = (k) => esc(humanize(String(k ?? '').toLowerCase().replace(/_/g, ' ')));
const gate = (resp, what) => stateGate(resp, what);
const crumb = (resp) => staleNote(resp, 'Decision Fusion data');

// ------------------------------------------------------------------ 1. command center

export function fuOverview(ctx) {
  const resp = ctx.api.fuOverview;
  const g = gate(resp, 'decision fusion overview');
  if (g) return g;
  const d = resp.data;
  const pf = d.portfolios || [];
  const primary = pf.find((p) => p.portfolio_id === d.primary) || pf.find((p) => p.role === 'PRIMARY');
  const frozen = pf.find((p) => p.role === 'FROZEN');
  const c = d.central || {};
  const k = d.counts || {};
  const eng = ctx.api.fuStatus?.data || {};
  return `${crumb(resp)}${banner()}
    ${info(`Independent conclusion: ${humanize(String(d.conclusion || 'INSUFFICIENT_EVIDENCE').toLowerCase())}. A higher return so far is a preliminary observation, not a verified improvement; a verified improvement needs the full frozen evidence requirements.`)}
    ${tiles([
    tile('Fusion equity', primary ? esc(usd(primary.equity_usd)) : na(ABSENT.awaiting), primary ? `Started with ${usd(primary.initial_equity_usd, 0)}` : '', 'neutral'),
    tile('Fusion ROI', roiPct(primary?.roi), 'Primary Fusion portfolio, since start'),
    tile('Central ROI (matched)', roiPct(c.roi), 'Same decision slots as Fusion'),
    tile('Frozen baseline ROI', roiPct(frozen?.roi), 'Original Fusion, never changed'),
    tile('Independent conclusion', concl(d.conclusion), 'Evaluator, Holm-corrected'),
    tile('Open positions', cnt(d.open_positions), 'Fusion paper portfolios only'),
    tile('Decisions', cnt(k.decisions), `${fmtInt(k.prospective ?? 0)} prospective`),
    tile('Settled trades', cnt(k.settled), `${fmtInt(k.trades ?? 0)} opened`)])}
    ${sec('Portfolios', table({ id: 'fu-pf', rows: pf, emptyText: 'No portfolio exists yet.', cols: [
    { key: 'portfolio_id', label: 'Portfolio', fmt: (r) => `${esc(r.portfolio_id)} ${role(r.role)}` }, { key: 'equity_usd', label: 'Equity', num: true, fmt: (r) => esc(usd(r.equity_usd)), sort: (r) => r.equity_usd },
    { key: 'roi', label: 'ROI', num: true, fmt: (r) => roiPct(r.roi), sort: (r) => r.roi }, { key: 'realized_usd', label: 'Realized', num: true, fmt: (r) => pnlSpan(r.realized_usd), sort: (r) => r.realized_usd },
    { key: 'reserved_usd', label: 'Margin in use', num: true, fmt: (r) => esc(usd(r.reserved_usd)), sort: (r) => r.reserved_usd }] }), `Epoch ${utc(d.epoch)}. Every account starts with the same capital as Central.`)}
    ${sec('Latest decisions', table({ id: 'fu-latest', rows: d.latest_decisions || [], emptyText: 'No decision has been recorded yet.', cols: [
    { key: 'target', label: 'Target slot (UTC)', fmt: (r) => esc(utc(r.target)), sort: (r) => r.target }, { key: 'portfolio', label: 'Portfolio', fmt: (r) => esc(r.portfolio) }, { key: 'asset', label: 'Asset' },
    { key: 'action', label: 'Decision', fmt: (r) => act(r.action) }, { key: 'side', label: 'Side', fmt: (r) => sideChip(r.side) }, { key: 'leverage', label: 'Leverage', num: true, fmt: (r) => (r.action === 'TRADE' ? lev(r.leverage) : esc(NA)) },
    { key: 'reason', label: 'No-trade reason', fmt: (r) => esc(r.reason ? humanize(String(r.reason).toLowerCase()) : '') }] }))}
    ${eng.engine ? note(`Engine ${eng.engine.software || ''} · protocol ${eng.engine.protocol || ''} · absolute leverage ceiling ${eng.absolute_leverage_ceiling ?? 20}×.`) : ''}`;
}

// ------------------------------------------------------------------ 2. Central vs Fusion

const WINDOWS = [['24', '24H'], ['168', '7D'], ['720', '30D'], ['2160', '90D'], ['ALL', 'ALL'], ['MATCHED_SINCE_START', 'Matched since Fusion start']];
const winKey = (w) => String(w);

function cmpTable(list) {
  return table({ id: 'fu-cmp', rows: list || [], emptyText: 'No comparison has been evaluated for this window yet.', cols: [
    { key: 'subject', label: 'Fusion portfolio', fmt: (r) => esc(r.subject) }, { key: 'versus', label: 'Versus', fmt: (r) => esc(r.versus) },
    { key: 'matched', label: 'Matched decisions', num: true, fmt: (r) => cnt(r.matched), sort: (r) => r.matched },
    { key: 'mean_difference', label: 'Mean difference / decision', num: true, fmt: (r) => (isNum(r.mean_difference) ? pnlSpan(r.mean_difference, 4) : na(ABSENT.insufficient)), sort: (r) => r.mean_difference },
    { key: 'interval', label: '95% interval', fmt: (r) => (r.interval ? esc(`${r.interval[0].toFixed(3)} … ${r.interval[1].toFixed(3)}`) : na(ABSENT.insufficient, 'Needs the frozen minimum number of matched decisions')) },
    { key: 'p_holm', label: 'Holm p', num: true, fmt: (r) => p3(r.p_holm), sort: (r) => r.p_holm },
    { key: 'prospective_weeks', label: 'Prospective weeks', num: true, fmt: (r) => esc(isNum(r.prospective_weeks) ? r.prospective_weeks.toFixed(1) : NA) },
    { key: 'conclusion', label: 'Conclusion', fmt: (r) => concl(r.conclusion) }] });
}

export function fuCompare(ctx) {
  const resp = ctx.api.fuComparison;
  const g = gate(resp, 'Central versus Fusion');
  if (g) return g;
  const d = resp.data;
  const sel = winKey(ctx.ui?.fuWindow || 'MATCHED_SINCE_START');
  const key = Object.keys(d.windows || {}).find((w) => winKey(w) === sel || (sel === 'ALL' && w === 'ALL')) ?? 'MATCHED_SINCE_START';
  const w = (d.windows || {})[key] || {};
  const chips = Object.keys(d.windows || {}).map((k) => {
    const label = (WINDOWS.find(([v]) => v === winKey(k)) || [, humanize(String(k).toLowerCase())])[1];
    return `<button type="button" class="rl-chipbtn${k === key ? ' active' : ''}" data-rl-fuwin="${esc(k)}" aria-pressed="${k === key}">${esc(label)}</button>`;
  }).join('');
  const rows = Object.entries(w.rows || {}).map(([id, m]) => ({ id, ...m }));
  const curves = Object.entries(d.curves || {}).filter(([, pts]) => (pts || []).length)
    .map(([id, pts]) => ({ name: id, points: pts.map(([t, v]) => ({ t: new Date(t).toISOString(), v })) }));
  if ((d.central_equity || []).length) curves.push({ name: 'Existing Central', points: d.central_equity.map(([t, v]) => ({ t: new Date(t).toISOString(), v })) });
  return `${crumb(resp)}${banner()}
    <div class="rl-chips" role="group" aria-label="Comparison window">${chips}</div>
    ${info(`${humanize(String(w.conclusion || 'INSUFFICIENT_EVIDENCE').toLowerCase())}. ${d.note || ''}`)}
    ${sec('Equity curves', curves.length ? valueChart({ title: 'Account equity: Fusion primary, frozen baseline and existing Central', series: curves, unit: 'USD' }) : empty('No equity history yet', 'Curves start when the first marked-to-market point is recorded.'))}
    ${sec('Matched performance', table({ id: 'fu-rows', rows, emptyText: 'No resolved decisions in this window yet.', cols: [
    { key: 'id', label: 'Account', fmt: (r) => esc(r.id) }, { key: 'kind', label: 'Kind', fmt: (r) => esc(humanize(String(r.kind || '').toLowerCase())) },
    { key: 'resolved', label: 'Resolved', num: true, fmt: (r) => cnt(r.resolved) }, { key: 'trades', label: 'Trades', num: true, fmt: (r) => cnt(r.trades) },
    { key: 'net_pnl', label: 'Net P&L', num: true, fmt: (r) => pnlSpan(r.net_pnl), sort: (r) => r.net_pnl }, { key: 'roi', label: 'ROI', num: true, fmt: (r) => roiPct(r.roi), sort: (r) => r.roi },
    { key: 'hit_rate', label: 'Hit rate', num: true, fmt: (r) => pc(r.hit_rate) }, { key: 'profit_factor', label: 'Profit factor', num: true, fmt: (r) => p3(r.profit_factor) },
    { key: 'max_drawdown', label: 'Max drawdown', num: true, fmt: (r) => pc(r.max_drawdown) }, { key: 'liquidations', label: 'Liquidations', num: true, fmt: (r) => cnt(r.liquidations) },
    { key: 'fees_usd', label: 'Fees', num: true, fmt: (r) => esc(usd(r.fees_usd)) }, { key: 'avg_leverage', label: 'Avg leverage', num: true, fmt: (r) => (isNum(r.avg_leverage) ? esc(`${r.avg_leverage.toFixed(1)}×`) : esc(NA)) }] }),
    'Cash and passive buy-and-hold rows are unleveraged reference points. Fusion and Central are always compared on the same decision slots, never on different samples.')}
    ${sec('Paired comparisons', cmpTable(w.comparisons))}`;
}

// ------------------------------------------------------------------ 3. positions

export function fuPositions(ctx) {
  const resp = ctx.api.fuPositions;
  const g = gate(resp, 'Fusion paper positions');
  if (g) return g;
  const items = resp.data.items || [];
  return `${crumb(resp)}${banner()}
    ${sec('Open Fusion paper positions', table({ id: 'fu-pos', rows: items, emptyText: 'Fusion has no open paper position right now. No trade is a valid, measured decision.', cols: [
    { key: 'portfolio', label: 'Portfolio', fmt: (r) => `${esc(r.portfolio)} ${role(r.role)}` }, { key: 'asset', label: 'Asset' }, { key: 'side', label: 'Side', fmt: (r) => sideChip(r.side) },
    { key: 'leverage', label: 'Leverage', num: true, fmt: (r) => lev(r.leverage) }, { key: 'margin_usd', label: 'Margin', num: true, fmt: (r) => esc(usd(r.margin_usd)) },
    { key: 'notional_usd', label: 'Notional', num: true, fmt: (r) => esc(usd(r.notional_usd, 0)) }, { key: 'risk_budget_usd', label: 'Risk budget', num: true, fmt: (r) => esc(usd(r.risk_budget_usd)) },
    { key: 'entered', label: 'State', fmt: (r) => (r.entered ? pill('Entered', 'active') : pill('Entry pending', 'neutral', 'The entry plan has not filled yet; nothing is shown as profit or loss')) },
    { key: 'unrealized_gross_usd', label: 'Unrealized (gross)', num: true, fmt: (r) => (isNum(r.unrealized_gross_usd) ? pnlSpan(r.unrealized_gross_usd) : na(ABSENT.awaiting)), sort: (r) => r.unrealized_gross_usd },
    { key: 'horizon', label: 'Horizon (UTC)', fmt: (r) => esc(utc(r.horizon)), sort: (r) => r.horizon },
    { key: 'exit', label: 'Exit policy', fmt: (r) => esc(r.exit_policy?.kind ? humanize(String(r.exit_policy.kind).toLowerCase()) : NA) },
    { key: 'thesis', label: 'Thesis', fmt: (r) => esc(r.thesis?.summary || (r.thesis?.p_fused != null ? `p(up) ${Number(r.thesis.p_fused).toFixed(3)}` : NA)) }] }),
    'Every position keeps the thesis and exit policy it was opened with. These are virtual accounts: no exchange order, key or signature is involved.')}`;
}

// ------------------------------------------------------------------ 4. trade history and replay

export function fuTrades(ctx) {
  const resp = ctx.api.fuTrades;
  const g = gate(resp, 'Fusion trade history');
  if (g) return g;
  const items = resp.data.items || [];
  const sel = ctx.ui?.fuTrade;
  const tr = ctx.api.fuTrade;
  let detail = '';
  if (sel && tr && tr.state === 'ok' && tr.data) {
    const t = tr.data;
    const r = t.result || {};
    const a = t.attribution || {};
    detail = sec(`Replay — ${t.position_id}`, `
      <div class="rl-facts"><div><span class="rl-dim">Decision</span> ${esc(t.decision_id)}</div>
      <div><span class="rl-dim">Entry plan</span> ${esc(t.entry_plan?.kind ? humanize(String(t.entry_plan.kind).toLowerCase()) : NA)}</div>
      <div><span class="rl-dim">Exit policy</span> ${esc(t.exit_policy?.kind ? humanize(String(t.exit_policy.kind).toLowerCase()) : NA)}</div>
      <div><span class="rl-dim">Net result</span> ${isNum(r.net_pnl_usd) ? pnlSpan(r.net_pnl_usd) : na(ABSENT.unavailable, 'Unresolved results are never shown as zero')}</div>
      <div><span class="rl-dim">Fees / funding</span> ${esc(usd(r.fees_usd))} / ${pnlSpan(r.funding_usd, 5)}</div>
      <div><span class="rl-dim">Best / worst while open</span> ${pnlSpan(r.mfe_usd)} / ${pnlSpan(r.mae_usd)}</div></div>
      <div class="rl-sec-title rl-spaced">Counterfactuals</div>
      ${table({ id: 'fu-cf', rows: t.counterfactuals || [], emptyText: 'No counterfactual has been computed for this trade yet.', cols: [
    { key: 'kind', label: 'Alternative', fmt: (r2) => lbl(r2.kind) }, { key: 'leverage', label: 'Leverage', num: true, fmt: (r2) => lev(r2.leverage) },
    { key: 'net_pnl_usd', label: 'Net result', num: true, fmt: (r2) => (isNum(r2.net_pnl_usd) ? pnlSpan(r2.net_pnl_usd) : na(ABSENT.unavailable)), sort: (r2) => r2.net_pnl_usd },
    { key: 'evidence', label: 'Evidence', fmt: (r2) => lbl(r2.evidence) }] })}
      ${a && Object.keys(a).length ? `<div class="rl-sec-title rl-spaced">Attribution</div><div class="rl-facts">${Object.entries(a).filter(([, v]) => v === null || typeof v !== 'object').map(([k, v]) => `<div><span class="rl-dim">${lbl(k)}</span> ${esc(v ?? NA)}</div>`).join('')}</div>` : ''}`, t.replay_note);
  } else if (sel) {
    detail = empty('Loading trade replay…', tr?.__error || '');
  }
  return `${crumb(resp)}${banner()}
    ${detail}
    ${sec('Closed Fusion paper trades', table({ id: 'fu-trades', rows: items, emptyText: 'No Fusion paper trade has settled yet.', cols: [
    { key: 'target', label: 'Target slot (UTC)', fmt: (r) => esc(utc(r.target)), sort: (r) => r.target }, { key: 'portfolio', label: 'Portfolio', fmt: (r) => `${esc(r.portfolio)} ${role(r.role)}` },
    { key: 'asset', label: 'Asset' }, { key: 'side', label: 'Side', fmt: (r) => sideChip(r.side) }, { key: 'leverage', label: 'Leverage', num: true, fmt: (r) => lev(r.leverage) },
    { key: 'margin_usd', label: 'Margin', num: true, fmt: (r) => esc(usd(r.margin_usd)) },
    { key: 'net_pnl_usd', label: 'Net P&L', num: true, fmt: (r) => (isNum(r.net_pnl_usd) ? pnlSpan(r.net_pnl_usd) : na(ABSENT.unavailable)), sort: (r) => r.net_pnl_usd },
    { key: 'status', label: 'Result', fmt: (r) => (r.liquidated ? pill('Liquidated', 'bad') : pill(humanize(String(r.status || '').toLowerCase()), r.status === 'UNRESOLVED' ? 'warn' : 'neutral')) },
    { key: 'exit_reason', label: 'Exit', fmt: (r) => lbl(r.exit_reason) }, { key: 'regime', label: 'Regime', fmt: (r) => (r.regime ? lbl(r.regime) : na(ABSENT.notApplicable, 'No regime evidence at decision time')) },
    { key: 'position_id', label: 'Replay', fmt: (r) => `<button type="button" class="rl-chipbtn" data-rl-futrade="${esc(r.position_id)}" aria-label="Replay ${esc(r.position_id)}">Replay</button>` }] }),
    'Replays show the recorded decision, entry fills and exit from the frozen specification; nothing is re-chosen with hindsight.')}`;
}

// ------------------------------------------------------------------ 5. decision intelligence

export function fuDecisions(ctx) {
  const resp = ctx.api.fuDecisions;
  const g = gate(resp, 'Fusion decisions');
  if (g) return g;
  const items = resp.data.items || [];
  const sel = ctx.ui?.fuDecision;
  const dr = ctx.api.fuDecision;
  let detail = '';
  if (sel && dr && dr.state === 'ok' && dr.data) {
    const d = dr.data;
    detail = sec(`Decision record — ${d.id}`, `
      <div class="rl-facts"><div><span class="rl-dim">Decision</span> ${act(d.decision?.action)} ${sideChip(d.decision?.side)} ${d.decision?.action === 'TRADE' ? lev(d.decision?.leverage) : ''}</div>
      <div><span class="rl-dim">Fused probability of up</span> ${p3(d.decision?.p_fused)} <span class="rl-dim">uncertainty</span> ${p3(d.decision?.uncertainty)}</div>
      <div><span class="rl-dim">Reason</span> ${esc(d.decision?.reason ? humanize(String(d.decision.reason).toLowerCase()) : NA)}</div></div>
      <div class="rl-sec-title rl-spaced">The 22 pipeline stages</div>
      ${table({ id: 'fu-stages', rows: d.stages || [], emptyText: 'No stage record.', cols: [
    { key: 'n', label: '#', num: true }, { key: 'stage', label: 'Stage', fmt: (r) => lbl(r.stage) }, { key: 'status', label: 'Status', fmt: (r) => pill(humanize(String(r.status || '').toLowerCase()), r.status === 'NOT_REACHED' ? 'neutral' : r.status === 'FALLBACK' ? 'warn' : 'active') },
    { key: 'summary', label: 'Summary', fmt: (r) => esc(r.summary || '') }] })}
      <div class="rl-sec-title rl-spaced">Model inputs and weights</div>
      ${table({ id: 'fu-inputs', rows: d.inputs || [], emptyText: 'No model input recorded.', cols: [
    { key: 'member', label: 'Model', fmt: (r) => lbl(r.member) }, { key: 'p_original', label: 'Original p(up)', num: true, fmt: (r) => p3(r.p_original) },
    { key: 'rehab_level', label: 'Rehabilitation', fmt: (r) => lbl(r.rehab_level) }, { key: 'weight', label: 'Weight', num: true, fmt: (r) => p3(r.weight) },
    { key: 'eligible', label: 'Eligible', fmt: (r) => (r.eligible ? pill('Yes', 'active') : pill('Excluded', 'warn', r.exclusion_reason || '')) }, { key: 'exclusion_reason', label: 'Reason', fmt: (r) => esc(r.exclusion_reason ? humanize(String(r.exclusion_reason).toLowerCase()) : '') }] })}
      <div class="rl-sec-title rl-spaced">Leverage alternatives considered (0× to 20×)</div>
      ${table({ id: 'fu-alts', rows: d.alternatives || [], emptyText: 'No alternative recorded.', cols: [
    { key: 'leverage', label: 'Leverage', num: true, fmt: (r) => lev(r.leverage) }, { key: 'ev_usd', label: 'Expected value', num: true, fmt: (r) => pnlSpan(r.ev_usd) }, { key: 'risk_usd', label: 'Stop risk', num: true, fmt: (r) => esc(usd(r.risk_usd)) },
    { key: 'p_liquidation', label: 'P(liquidation)', num: true, fmt: (r) => pc(r.p_liquidation) }, { key: 'score_usd', label: 'Risk-adjusted score', num: true, fmt: (r) => pnlSpan(r.score_usd), sort: (r) => r.score_usd },
    { key: 'chosen', label: 'Chosen', fmt: (r) => (r.chosen ? pill('Chosen', 'good') : r.feasible ? '' : pill('Rejected', 'warn', r.rejection || '')) }, { key: 'rejection', label: 'Rejection', fmt: (r) => esc(r.rejection ? humanize(String(r.rejection).toLowerCase()) : '') }] })}`);
  } else if (sel) {
    detail = empty('Loading decision record…', dr?.__error || 'Detail is published for the most recent decisions only.');
  }
  return `${crumb(resp)}${banner()}
    ${detail}
    ${sec('Recent decisions', table({ id: 'fu-dec', rows: items, emptyText: 'No decision has been recorded yet.', cols: [
    { key: 'target', label: 'Target slot (UTC)', fmt: (r) => esc(utc(r.target)), sort: (r) => r.target }, { key: 'portfolio', label: 'Portfolio', fmt: (r) => `${esc(r.portfolio)} ${role(r.role)}` }, { key: 'asset', label: 'Asset' },
    { key: 'action', label: 'Decision', fmt: (r) => act(r.action) }, { key: 'side', label: 'Side', fmt: (r) => sideChip(r.side) }, { key: 'leverage', label: 'Leverage', num: true, fmt: (r) => (r.action === 'TRADE' ? lev(r.leverage) : esc(NA)) },
    { key: 'p_fused', label: 'Fused p(up)', num: true, fmt: (r) => p3(r.p_fused) }, { key: 'central_p', label: 'Central p(up)', num: true, fmt: (r) => p3(r.central_p) },
    { key: 'ev_usd', label: 'Expected value', num: true, fmt: (r) => pnlSpan(r.ev_usd) }, { key: 'regime', label: 'Regime', fmt: (r) => (r.regime ? lbl(r.regime) : na(ABSENT.notApplicable, 'Regime evidence unavailable; regime-free fallback used')) },
    { key: 'provenance', label: 'Evidence', fmt: (r) => (r.provenance === 'PROSPECTIVE_SHADOW' ? pill('Prospective', 'active') : pill('Late / reconstructed', 'neutral', 'Not counted as prospective evidence')) },
    { key: 'id', label: 'Record', fmt: (r) => `<button type="button" class="rl-chipbtn" data-rl-fudec="${esc(r.id)}" aria-label="Open decision ${esc(r.id)}">Open</button>` }] }),
    'Where the Fusion decision differs from Central, both are shown. A disagreement is a decision, not an error.')}`;
}

// ------------------------------------------------------------------ 6. five-engine contributions

const ENGINE_NAME = { regime: 'Market Regime', rehabilitation: 'Model Rehabilitation', weighting: 'Dynamic Weighting', risk: 'Risk & Capital', execution: 'Entry & Exit', knowledge: 'Knowledge layer' };

export function fuContrib(ctx) {
  const resp = ctx.api.fuContrib;
  const g = gate(resp, 'five-engine contributions');
  if (g) return g;
  const d = resp.data;
  const eng = Object.entries(d.engines || {}).map(([k, v]) => ({ k, ...v }));
  const mem = Object.entries(d.members || {}).map(([k, v]) => ({ k, ...v }));
  return `${crumb(resp)}${banner()}
    ${info(d.note || '')}
    ${sec('How each engine was used', table({ id: 'fu-eng', rows: eng, emptyText: 'No decision has been recorded yet.', cols: [
    { key: 'k', label: 'Engine', fmt: (r) => esc(ENGINE_NAME[r.k] || humanize(r.k)) }, { key: 'decisions', label: 'Decisions', num: true, fmt: (r) => cnt(r.decisions) }, { key: 'used', label: 'Genuinely used', num: true, fmt: (r) => cnt(r.used) },
    { key: 'fallbacks', label: 'Fallbacks', fmt: (r) => (Object.keys(r.fallbacks || {}).length ? esc(Object.entries(r.fallbacks).map(([f, n]) => `${humanize(String(f).toLowerCase())}: ${n}`).join(' · ')) : esc('none')) }] }),
    'An unavailable, stale or unknown input is never treated as a neutral value: the pipeline records a fallback and continues without it.')}
    ${sec('Ablation: what each component adds (net, matched decisions)', table({ id: 'fu-abl', rows: d.ablations || [], emptyText: 'No ablation portfolio has accumulated enough matched decisions yet.', cols: [
    { key: 'component', label: 'Component removed', fmt: (r) => lbl(r.component) }, { key: 'matched', label: 'Matched decisions', num: true, fmt: (r) => cnt(r.matched) },
    { key: 'mean_difference', label: 'Full system minus ablated, per decision', num: true, fmt: (r) => (isNum(r.mean_difference) ? pnlSpan(r.mean_difference, 4) : na(ABSENT.insufficient)), sort: (r) => r.mean_difference },
    { key: 'interval', label: '95% interval', fmt: (r) => (r.interval ? esc(`${r.interval[0].toFixed(3)} … ${r.interval[1].toFixed(3)}`) : na(ABSENT.insufficient)) }, { key: 'conclusion', label: 'Conclusion', fmt: (r) => concl(r.conclusion) }] }),
    'A positive difference means the full system earned more than the system without that component.')}
    ${sec('Forecast members', table({ id: 'fu-mem', rows: mem, emptyText: 'No member has been recorded yet.', cols: [
    { key: 'k', label: 'Model', fmt: (r) => lbl(r.k) }, { key: 'decisions', label: 'Decisions', num: true, fmt: (r) => cnt(r.decisions) }, { key: 'mean_weight', label: 'Mean weight', num: true, fmt: (r) => p3(r.mean_weight) },
    { key: 'excluded', label: 'Excluded', num: true, fmt: (r) => cnt(r.excluded) }] }))}`;
}

// ------------------------------------------------------------------ 7. leverage and capital

export function fuLeverage(ctx) {
  const resp = ctx.api.fuLeverage;
  const g = gate(resp, 'leverage and capital intelligence');
  if (g) return g;
  const d = resp.data;
  const hist = Object.entries(d.histogram || {}).map(([l, n]) => ({ l: Number(l), n })).sort((a, b) => a.l - b.l);
  const rej = Object.entries(d.rejections || {}).map(([k, n]) => ({ k, n }));
  const fx = d.fixed_1x_comparison;
  return `${crumb(resp)}${banner()}
    ${info(`${d.note || ''} Absolute ceiling ${d.ceiling ?? 20}×.`)}
    ${sec('Leverage chosen', table({ id: 'fu-lev', rows: hist, emptyText: 'No trade has been opened yet.', cols: [{ key: 'l', label: 'Leverage', num: true, fmt: (r) => lev(r.l) }, { key: 'n', label: 'Trades', num: true, fmt: (r) => cnt(r.n) }] }))}
    ${sec('Why leverage was rejected', table({ id: 'fu-rej', rows: rej, emptyText: 'No leverage alternative has been rejected yet.', cols: [{ key: 'k', label: 'Reason', fmt: (r) => lbl(r.k) }, { key: 'n', label: 'Alternatives', num: true, fmt: (r) => cnt(r.n) }] }))}
    ${sec('Fusion versus Fusion at fixed 1×', fx ? cmpTable([fx]) : empty('Not enough matched decisions yet', 'The fixed-1× portfolio isolates what intelligent leverage selection adds after accounting for risk.'))}
    ${sec('Latest decisions: all alternatives', (d.latest || []).length ? (d.latest || []).map((x) => `<div class="rl-sec-title rl-spaced">${esc(x.asset)} · ${esc(utc(x.target))} · chosen ${lev(x.chosen)}</div>${table({ id: `fu-alt-${esc(x.decision_id)}`, rows: x.alternatives || [], emptyText: 'No alternative.', cols: [
    { key: 'leverage', label: 'Leverage', num: true, fmt: (r) => lev(r.leverage) }, { key: 'ev_usd', label: 'Expected value', num: true, fmt: (r) => pnlSpan(r.ev_usd) }, { key: 'risk_usd', label: 'Stop risk', num: true, fmt: (r) => esc(usd(r.risk_usd)) },
    { key: 'p_liquidation', label: 'P(liquidation)', num: true, fmt: (r) => pc(r.p_liquidation) }, { key: 'score_usd', label: 'Score', num: true, fmt: (r) => pnlSpan(r.score_usd) }, { key: 'rejection', label: 'Rejection', fmt: (r) => esc(r.rejection ? humanize(String(r.rejection).toLowerCase()) : '') }] })}`).join('') : empty('No decision yet'))}`;
}

// ------------------------------------------------------------------ 8. missed opportunities

export function fuMissed(ctx) {
  const resp = ctx.api.fuMissed;
  const g = gate(resp, 'missed opportunities');
  if (g) return g;
  const d = resp.data;
  return `${crumb(resp)}${banner()}
    ${info(d.note || '')}
    ${tiles([tile('Missed profit (hypothetical)', esc(usd(d.missed_profit_usd)), 'No-trade decisions that would have won'), tile('Avoided loss (hypothetical)', esc(usd(d.avoided_loss_usd)), 'No-trade decisions that would have lost'),
    tile('No-trade decisions evaluated', cnt((d.items || []).length), 'Only resolved counterfactuals')])}
    ${sec('No-trade counterfactuals', table({ id: 'fu-missed', rows: d.items || [], emptyText: 'No no-trade decision has been resolved yet.', cols: [
    { key: 'target', label: 'Target slot (UTC)', fmt: (r) => esc(utc(r.target)), sort: (r) => r.target }, { key: 'asset', label: 'Asset' }, { key: 'reason', label: 'Why no trade', fmt: (r) => esc(r.reason ? humanize(String(r.reason).toLowerCase()) : NA) },
    { key: 'would_have_earned_usd', label: 'Would have earned', num: true, fmt: (r) => pnlSpan(r.would_have_earned_usd), sort: (r) => r.would_have_earned_usd },
    { key: 'verdict', label: 'Verdict', fmt: (r) => (r.verdict === 'MISSED_PROFIT' ? pill('Missed profit', 'warn') : pill('Avoided loss', 'good')) }, { key: 'evidence', label: 'Evidence', fmt: (r) => lbl(r.evidence) }] }))}`;
}

// ------------------------------------------------------------------ 9. mistakes

export function fuMistakes(ctx) {
  const resp = ctx.api.fuMistakes;
  const g = gate(resp, 'mistake intelligence');
  if (g) return g;
  const d = resp.data;
  const cats = Object.entries(d.by_category || {}).map(([k, n]) => ({ k, n }));
  return `${crumb(resp)}${banner()}
    ${info(d.note || '')}
    ${sec('By category', table({ id: 'fu-mcat', rows: cats, emptyText: 'No mistake has been recorded yet.', cols: [{ key: 'k', label: 'Category', fmt: (r) => lbl(r.k) }, { key: 'n', label: 'Occurrences', num: true, fmt: (r) => cnt(r.n) }] }))}
    ${sec('Recurring patterns', table({ id: 'fu-mpat', rows: d.patterns || [], emptyText: 'No recurring pattern yet.', cols: [
    { key: 'category', label: 'Category', fmt: (r) => lbl(r.category) }, { key: 'pattern', label: 'Pattern', fmt: (r) => lbl(r.pattern) }, { key: 'n', label: 'Occurrences', num: true, fmt: (r) => cnt(r.n) },
    { key: 'loss', label: 'Loss', num: true, fmt: (r) => pnlSpan(isNum(r.loss) ? -Math.abs(r.loss) : null), sort: (r) => r.loss }] }))}
    ${sec('Recent mistakes', table({ id: 'fu-mrec', rows: d.recent || [], emptyText: 'No mistake has been recorded yet.', cols: [
    { key: 'at', label: 'Recorded (UTC)', fmt: (r) => esc(utc(r.at)), sort: (r) => r.at }, { key: 'decision_id', label: 'Decision', fmt: (r) => esc(r.decision_id) }, { key: 'category', label: 'Category', fmt: (r) => lbl(r.category) },
    { key: 'pattern', label: 'Pattern', fmt: (r) => lbl(r.pattern) }, { key: 'loss_usd', label: 'Loss', num: true, fmt: (r) => (isNum(r.loss_usd) ? pnlSpan(-Math.abs(r.loss_usd)) : na(ABSENT.unavailable)) }] }))}`;
}

// ------------------------------------------------------------------ 10. autonomous learning

function correctionSection(ctx) {
  const resp = ctx.api.fuCorrections;
  if (!resp || !resp.data) return sec('Correction proposals received', empty('Not published yet', 'A Fusion release without the proposal consumer publishes nothing here; proposals then wait unread.'));
  const c = resp.data;
  const props = c.proposals || [];
  const tone = (s) => (s === 'ACCEPTED_FOR_EXPERIMENT' || s === 'PROMOTED' || s === 'PROMOTION_ELIGIBLE' ? 'good' : /REJECT|INCOMPATIBLE|DUPLICATE|EXPIRED|ROLLED/.test(String(s)) ? 'bad' : 'neutral');
  return `${sec('Correction proposals received', table({ id: 'fu-proposals', rows: props, emptyText: 'No correction proposal has been received. Nothing is assumed to have been consumed.', cols: [
    { key: 'proposal_id', label: 'Proposal', fmt: (r) => esc(r.proposal_id) }, { key: 'state', label: 'Latest state', fmt: (r) => pill(humanize(String(r.state || '').toLowerCase().replace(/_/g, ' ')), tone(r.state)) },
    { key: 'reason', label: 'Reason recorded by Fusion', fmt: (r) => esc(r.reason || '') }, { key: 'steps', label: 'Steps', num: true, fmt: (r) => cnt((r.history || []).length) }] }),
  `Proposals are data: only numeric changes to approved parameters, inside the protocol bounds, are ever read. Correction-derived challengers stay in shadow and promotion is ${c.promotion_authorised ? 'authorised separately' : 'not enabled'} in this release.`)}
    ${(c.learning_v2?.patterns || []).length ? sec(`Recurring patterns (${esc(c.learning_v2.version)})`, table({ id: 'fu-v2', rows: c.learning_v2.patterns, emptyText: '', cols: [{ key: 'category', label: 'Category', fmt: (r) => lbl(r.category) },
    { key: 'pattern', label: 'Pattern', fmt: (r) => esc(r.pattern) }, { key: 'n', label: 'Observations', num: true, fmt: (r) => cnt(r.n) }, { key: 'route', label: 'Routed to', fmt: (r) => lbl(r.route) }, { key: 'rationale', label: 'Why', fmt: (r) => esc(r.rationale) }] }),
    'A rejected opportunity that later profited is not automatically a mistake: when the stored expectation was negative, the abstention was correct at the time.') : ''}`;
}

export function fuLearning(ctx) {
  const resp = ctx.api.fuLearning;
  const g = gate(resp, 'autonomous learning');
  if (g) return g;
  const d = resp.data;
  const cands = d.candidates || [];
  const cov = d.current_vs_original;
  return `${crumb(resp)}${banner()}
    ${info(d.safety || '')}
    ${tiles([tile('Current primary', esc(d.primary || NA), d.previous_primary ? `Replaced ${d.previous_primary}` : 'Original policy still primary'), tile('Candidates', cnt(cands.length), 'Challengers ever proposed'),
    tile('Recurring patterns', cnt((d.patterns || []).length), `At least ${d.bounds?.min_recurring_mistakes ?? '—'} occurrences`),
    tile('Current vs original', cov ? concl(cov.conclusion) : na(ABSENT.insufficient), 'The permanent frozen baseline is the reference')])}
    ${sec('Current Fusion versus the frozen original', cov ? cmpTable([cov]) : empty('Not enough matched decisions yet', 'This is the comparison that shows whether autonomous learning adds value over the original Fusion.'))}
    ${sec('Candidate lifecycle', table({ id: 'fu-cand', rows: cands, emptyText: 'No challenger has been proposed yet. One is proposed only after a mistake pattern recurs.', cols: [
    { key: 'id', label: 'Candidate', fmt: (r) => esc(r.id) }, { key: 'created', label: 'Proposed (UTC)', fmt: (r) => esc(utc(r.created)), sort: (r) => r.created }, { key: 'hypothesis', label: 'Hypothesis', fmt: (r) => esc(r.hypothesis || '') },
    { key: 'mutation', label: 'Bounded change', fmt: (r) => esc(r.mutation ? JSON.stringify(r.mutation) : NA) }, { key: 'stage', label: 'Stage', fmt: (r) => lbl(r.stage) },
    { key: 'status', label: 'Status', fmt: (r) => pill(humanize(String(r.status || '').toLowerCase()), r.status === 'PROMOTED' ? 'good' : r.status === 'REJECTED' || r.status === 'ROLLED_BACK' ? 'bad' : 'neutral') },
    { key: 'events', label: 'Events', num: true, fmt: (r) => cnt((r.events || []).length) }] }))}
    ${sec('Independent reviews', table({ id: 'fu-rev', rows: d.reviews || [], emptyText: 'No review has been recorded yet.', cols: [
    { key: 'at', label: 'At (UTC)', fmt: (r) => esc(utc(r.at)), sort: (r) => r.at }, { key: 'subject', label: 'Subject' }, { key: 'versus', label: 'Versus' }, { key: 'conclusion', label: 'Conclusion', fmt: (r) => concl(r.conclusion) }] }))}
    ${correctionSection(ctx)}
    ${note('Backtest and walk-forward screens only select candidates to test prospectively; they never count as confirmation. Promotion and rollback happen only inside the Fusion paper portfolio.')}`;
}

// ------------------------------------------------------------------ 11. independent verification

export function fuVerify(ctx) {
  const resp = ctx.api.fuVerify;
  const g = gate(resp, 'independent improvement verification');
  if (g) return g;
  const d = resp.data;
  const rq = d.requirements || {};
  const weeks = Math.max(0, ...(d.comparisons || []).map((c) => (isNum(c.prospective_weeks) ? c.prospective_weeks : 0)));
  const matched = Math.max(0, ...(d.comparisons || []).map((c) => (isNum(c.matched) ? c.matched : 0)));
  return `${crumb(resp)}${banner()}
    ${info(`${d.independence || ''} Conclusion: ${humanize(String(d.conclusion || 'INSUFFICIENT_EVIDENCE').toLowerCase())}.`)}
    ${sec('Evidence progress', `${progress(Math.min(matched, rq.min_matched_for_conclusion || 0), rq.min_matched_for_conclusion || 0, 'Matched prospective decisions')}${progress(Math.min(Math.floor(weeks), rq.min_prospective_weeks_validated || 0), rq.min_prospective_weeks_validated || 0, 'Prospective weeks')}`,
    `The ${rq.min_prospective_weeks_validated ?? 16}-week requirement is frozen and is never reduced. ${rq.multiple_testing || ''}.`)}
    ${sec('Frozen requirements', `<div class="rl-facts">${Object.entries(rq).map(([k, v]) => `<div><span class="rl-dim">${lbl(k)}</span> ${esc(String(v))}</div>`).join('')}</div>`)}
    ${sec('Conclusion by window', table({ id: 'fu-vwin', rows: Object.entries(d.windows || {}).map(([w, c]) => ({ w, c })), emptyText: 'No window has been evaluated.', cols: [{ key: 'w', label: 'Window', fmt: (r) => lbl(r.w) }, { key: 'c', label: 'Conclusion', fmt: (r) => concl(r.c) }] }))}
    ${sec('All comparisons (Holm-corrected)', cmpTable(d.comparisons))}
    ${sec('Possible conclusions', `<div class="rl-chips">${(d.conclusions || []).map((c) => concl(c)).join(' ')}</div>`)}`;
}

// ------------------------------------------------------------------ 12. system health

export function fuHealth(ctx) {
  const resp = ctx.api.fuHealth;
  const g = gate(resp, 'Fusion system health');
  if (g) return g;
  const d = resp.data;
  const st = d.status || {};
  const eng = st.engine || {};
  const tasks = Object.entries(st.tasks || {}).map(([k, v]) => ({ k, ...v }));
  const inputs = Object.entries(st.inputs || {}).map(([k, v]) => ({ k, ...v }));
  const recon = Object.entries(d.reconciliation || {}).map(([k, v]) => ({ k, v }));
  return `${crumb(resp)}${banner()}
    ${eng.simulation_available === false ? warn(`The canonical simulator is unavailable (${eng.simulation_error || 'unknown reason'}). Fusion fails closed: it records nothing rather than guessing a result.`) : ''}
    ${tiles([tile('Software', esc(eng.software || NA), eng.protocol || ''), tile('Last run', eng.last_run ? esc(`${humanize(String(eng.last_run.mode))} · ${humanize(String(eng.last_run.status).toLowerCase())}`) : na(ABSENT.awaiting), eng.last_run ? utc(eng.last_run.at) : ''),
    tile('Decisions', cnt(st.counts?.decisions), `${fmtInt(st.counts?.settled ?? 0)} settled`), tile('Leverage ceiling', esc(`${st.absolute_leverage_ceiling ?? 20}×`), 'Enforced in config, decision, execution and database'),
    tile('Infrastructure incidents', cnt(d.unresolved_incidents), 'Kept apart from model-learning evidence', d.unresolved_incidents ? 'warn' : 'good'),
    tile('Real funds / control of Central', esc(st.real_funds === false && st.control_over_central === false ? 'None' : 'CHECK'), 'Fusion is paper only', 'good')])}
    ${sec('Scheduled tasks', table({ id: 'fu-task', rows: tasks, emptyText: 'No task has run yet.', cols: [{ key: 'k', label: 'Task', fmt: (r) => lbl(r.k) }, { key: 'status', label: 'Last status', fmt: (r) => lbl(r.status) },
    { key: 'last_run', label: 'Last run (UTC)', fmt: (r) => esc(utc(r.last_run)) }, { key: 'last_success', label: 'Last success (UTC)', fmt: (r) => esc(utc(r.last_success)) }, { key: 'completed', label: 'Completed', num: true, fmt: (r) => cnt(r.completed) }] }))}
    ${sec('Engine inputs', table({ id: 'fu-inp', rows: inputs, emptyText: 'No input has been read yet.', cols: [{ key: 'k', label: 'Engine', fmt: (r) => esc(ENGINE_NAME[r.k] || humanize(r.k)) },
    { key: 'status', label: 'Status', fmt: (r) => pill(humanize(String(r.status || '').toLowerCase()), r.status === 'AVAILABLE' ? 'good' : 'warn') }, { key: 'snapshot', label: 'Snapshot (UTC)', fmt: (r) => esc(utc(r.snapshot)) }, { key: 'detail', label: 'Detail', fmt: (r) => esc(r.detail || '') }] }),
    'A missing, stale or unknown input is recorded as such and the pipeline falls back explicitly; it is never replaced by a neutral value.')}
    ${sec('Ledger reconciliation', table({ id: 'fu-rec', rows: recon, emptyText: 'No portfolio to reconcile.', cols: [{ key: 'k', label: 'Portfolio' }, { key: 'v', label: 'Result', fmt: (r) => esc(typeof r.v === 'object' ? JSON.stringify(r.v) : String(r.v)) }] }))}
    ${sec('Incidents', table({ id: 'fu-inc', rows: d.incidents || [], emptyText: 'No incident recorded.', cols: [{ key: 'at', label: 'At (UTC)', fmt: (r) => esc(utc(r.at)), sort: (r) => r.at }, { key: 'kind', label: 'Kind', fmt: (r) => lbl(r.kind) },
    { key: 'klass', label: 'Class', fmt: (r) => lbl(r.klass) }, { key: 'ref', label: 'Reference' }, { key: 'detail', label: 'Detail', fmt: (r) => esc(r.detail || '') }] }), d.note || '')}
    ${(st.resources && Object.keys(st.resources).length) ? note(`Resources: ${Object.entries(st.resources).map(([k, v]) => `${humanize(k)} ${typeof v === 'number' ? v.toFixed(1) : v}`).join(' · ')}`) : ''}`;
}

// ------------------------------------------------------------------ paper trading integration (portfolio selector)

export const PT_VIEWS = [['fusion', 'JEV Central Brain'], ['central', 'Original Central \u2014 Benchmark'], ['champions', 'Champion & Challengers'], ['compare', 'Portfolio Comparison'], ['leverage', 'Leverage Research'], ['margin', 'Dynamic Margin Research'], ['joint', 'Joint Optimization Research'], ['risk', 'Risk Intelligence'], ['execution', 'Entry & Exit Intelligence'], ['economics', 'Trade Economics']];

/** Segmented control shown on the Paper Trading pages. "Existing Central" is the unchanged original page. */
export function ptSelector(view) {
  return `<div class="rl-chips" role="group" aria-label="Portfolio">${PT_VIEWS.map(([k, label]) => `<button type="button" class="rl-chipbtn${k === view ? ' active' : ''}" data-rl-ptview="${k}" aria-pressed="${k === view}">${esc(label)}</button>`).join('')}</div>`;
}

export function ptCompare(ctx) {
  const resp = ctx.api.fuComparison;
  const ov = ctx.api.fuOverview;
  const g = gate(ov, 'Fusion portfolio comparison');
  if (g) return g;
  const c = ov.data.central || {};
  const rows = [{ id: 'Existing Central', role: 'CENTRAL', roi: c.roi, net_pnl: c.net_pnl, trades: c.trades, max_drawdown: c.max_drawdown, liquidations: c.liquidations },
    ...(ov.data.portfolios || []).filter((p) => p.role === 'PRIMARY' || p.role === 'FROZEN').map((p) => ({ id: p.portfolio_id, role: p.role, roi: p.roi, net_pnl: p.realized_usd, trades: p.metrics?.trades, max_drawdown: p.metrics?.max_drawdown, liquidations: p.metrics?.liquidations }))];
  const w = resp?.data?.windows?.MATCHED_SINCE_START;
  return `${crumb(ov)}${banner()}${sec('Central versus Fusion (matched since Fusion started)', table({ id: 'fu-ptc', rows, emptyText: 'No portfolio data.', cols: [
    { key: 'id', label: 'Portfolio', fmt: (r) => `${esc(r.id)} ${r.role === 'CENTRAL' ? pill('Existing', 'neutral') : role(r.role)}` }, { key: 'roi', label: 'ROI', num: true, fmt: (r) => roiPct(r.roi), sort: (r) => r.roi },
    { key: 'net_pnl', label: 'Net P&L', num: true, fmt: (r) => pnlSpan(r.net_pnl), sort: (r) => r.net_pnl }, { key: 'trades', label: 'Trades', num: true, fmt: (r) => cnt(r.trades) },
    { key: 'max_drawdown', label: 'Max drawdown', num: true, fmt: (r) => pc(r.max_drawdown) }, { key: 'liquidations', label: 'Liquidations', num: true, fmt: (r) => cnt(r.liquidations) }] }),
    'Each account is separate and never summed. Central is the unchanged incumbent benchmark.')}
    ${w ? sec('Independent conclusion', `${concl(w.conclusion)}${cmpTable((w.comparisons || []).filter((x) => x.versus === 'Central'))}`) : ''}`;
}

// ------------------------------------------------------------------ paper trading: champion / previous champion / frozen / challengers

const ROLE_ORDER = { 'Current champion': 0, 'Previous champion': 1, 'Frozen Fusion (permanent benchmark)': 2, Challenger: 3, Ablation: 4 };

/** Which role each Fusion paper portfolio plays right now. Roles come from Fusion's own records (primary pointer, kind) and the promotion controller's champion history. Nothing is inferred. */
export function championRoles(ctx) {
  const ov = ctx.api.fuOverview?.data || {};
  const pm = ctx.api.pmChampions;
  const pmOk = pm && pm.state === 'ok' && pm.data && !pm.data.note;
  const previous = (pmOk && pm.data.previous?.portfolio) || ov.previous_primary || null;
  return (ov.portfolios || []).map((p) => {
    let label = 'Challenger';
    let tone = 'neutral';
    if (p.portfolio_id === ov.primary) { label = 'Current champion'; tone = 'good'; }
    else if (p.role === 'FROZEN') { label = 'Frozen Fusion (permanent benchmark)'; tone = 'active'; }
    else if (previous && p.portfolio_id === previous) { label = 'Previous champion'; tone = 'warn'; }
    else if (p.role === 'ABLATION') { label = 'Ablation'; tone = 'neutral'; }
    return { ...p, selection: label, tone };
  }).sort((x, y) => (ROLE_ORDER[x.selection] ?? 9) - (ROLE_ORDER[y.selection] ?? 9));
}

export function ptChampions(ctx) {
  const ov = ctx.api.fuOverview;
  const g = gate(ov, 'Fusion champions and challengers');
  if (g) return g;
  const pm = ctx.api.pmChampions;
  const pmOk = pm && pm.state === 'ok' && pm.data && !pm.data.note;
  const rows = championRoles(ctx);
  const c = ov.data.central || {};
  const cur = pmOk ? pm.data.current?.policy : null;
  const prev = pmOk ? pm.data.previous?.policy : null;
  const diff = cur && prev ? Object.keys({ ...(cur.params || {}), ...(prev.params || {}) }).filter((k) => JSON.stringify(cur.params?.[k]) !== JSON.stringify(prev.params?.[k]))
    .map((k) => ({ k, was: prev.params?.[k], now: cur.params?.[k] })) : [];
  const sorted = rows;
  const table1 = table({ id: 'fu-ptch', rows: sorted, emptyText: 'No Fusion portfolio exists yet.', cols: [
    { key: 'portfolio_id', label: 'Portfolio', fmt: (r) => esc(r.portfolio_id) },
    { key: 'selection', label: 'Role now', fmt: (r) => pill(r.selection, r.tone), sort: (r) => ROLE_ORDER[r.selection] ?? 9 },
    { key: 'policy_id', label: 'Policy version', fmt: (r) => esc(String(r.policy_id || NA)) },
    { key: 'roi', label: 'ROI', num: true, fmt: (r) => roiPct(r.roi), sort: (r) => r.roi },
    { key: 'realized_usd', label: 'Net P&L', num: true, fmt: (r) => pnlSpan(r.realized_usd), sort: (r) => r.realized_usd },
    { key: 'trades', label: 'Trades', num: true, fmt: (r) => cnt(r.metrics?.trades) },
    { key: 'max_drawdown', label: 'Max drawdown', num: true, fmt: (r) => pc(r.metrics?.max_drawdown) },
    { key: 'liquidations', label: 'Liquidations', num: true, fmt: (r) => cnt(r.metrics?.liquidations) }] });
  return `${crumb(ov)}${banner()}
    ${pmOk ? '' : info('The promotion controller is not publishing yet, so previous-champion labels and policy changes cannot be shown. Fusion\u2019s own roles are displayed.')}
    ${sec('Fusion portfolios by current role', table1, 'Each account is separate and never summed. The frozen portfolio is never overwritten and is the permanent comparison for Fusion\u2019s own learning.')}
    ${sec('Existing Central (unchanged benchmark)', tiles([tile('ROI', roiPct(c.roi), 'Central is not affected by any Fusion promotion'), tile('Trades', cnt(c.trades), 'Central paper trades'), tile('Max drawdown', pc(c.max_drawdown), 'Central')]))}
    ${prev && cur ? sec('What changed from the previous champion', table({ id: 'fu-ptd', rows: diff, emptyText: 'The two policies are identical.', cols: [{ key: 'k', label: 'Parameter', fmt: (r) => lbl(r.k) },
      { key: 'was', label: String(prev.policy_id), fmt: (r) => esc(String(r.was ?? NA)) }, { key: 'now', label: String(cur.policy_id), fmt: (r) => esc(String(r.now ?? NA)) }] }), 'Only bounded numeric parameters can change; the 20\u00d7 leverage ceiling cannot.')
      : sec('What changed from the previous champion', !pmOk ? empty('Parameter comparison unavailable', 'It needs the promotion controller\u2019s publication, which is not available right now.')
        : empty('No promotion has happened', 'Only one policy has been champion, so there is nothing to compare.'))}
    ${note('Every trade belongs to one portfolio and was made under that portfolio\u2019s policy version shown above. Trade-level before/after-promotion flags are not published yet, so none are shown.')}`;
}

/** Short strip shown above the positions and trades lists in the champions view so each portfolio's role and policy version are visible. */
export function ptPolicyStrip(ctx) {
  const ov = ctx.api.fuOverview;
  if (!ov || ov.state !== 'ok') return '';
  const rows = championRoles(ctx);
  if (!rows.length) return '';
  return sec('Policy version and role of each portfolio', table({ id: 'fu-ptps', rows, emptyText: '', cols: [
    { key: 'portfolio_id', label: 'Portfolio', fmt: (r) => esc(r.portfolio_id) }, { key: 'selection', label: 'Role now', fmt: (r) => pill(r.selection, r.tone) },
    { key: 'policy_id', label: 'Policy version', fmt: (r) => esc(String(r.policy_id || NA)) }] }));
}
