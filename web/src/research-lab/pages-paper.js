// Paper-trading pages. Simulation only: nothing here can place, sign or cancel an order.
// Every figure is read from /api/research/portfolios or derived from those records; derived values are labelled.
import {
  esc, na, ABSENT, tile, tiles, sec, note, warn, info, empty, pill, table, staleNote, stateGate, pnlSpan, cash, usd, pct, prob, num, utc, isoOf,
} from './ui-kit.js';
import { humanize, isNum, fmtInt, NA } from './format.js';
import { valueChart, histogram } from './charts.js';

export const PORTFOLIOS = [
  ['Central', 'Central Intelligence', true], ['price', 'Price ML', false], ['activity', 'Activity ML', false], ['combined', 'Combined ML', false], ['frequency', 'Frequency benchmark', false],
];
const NAME = Object.fromEntries(PORTFOLIOS.map(([k, n]) => [k, n]));
export const nameOf = (k) => NAME[k] || humanize(k);
const SIM = info('Simulation only. These are virtual accounts with simulated fills. No exchange order, key or signature is involved, and this dashboard has no order controls.');

export const RANGES = [['1d', 'Today', 1], ['7d', '7 days', 7], ['30d', '30 days', 30], ['90d', '90 days', 90], ['all', 'All time', null], ['custom', 'Custom', null]];

export function rangeBar(ui) {
  const r = ui.range || { preset: 'all' };
  const chips = RANGES.map(([k, label]) => `<button type="button" class="rl-chipbtn ${r.preset === k ? 'active' : ''}" data-rl-range="${k}">${esc(label)}</button>`).join('');
  const custom = r.preset === 'custom' ? `<label class="rl-field"><span>From</span><input type="date" data-rl-from value="${esc(r.from || '')}"></label><label class="rl-field"><span>To</span><input type="date" data-rl-to value="${esc(r.to || '')}"></label>` : '';
  return `<div class="rl-chips" role="group" aria-label="Time range">${chips}${custom}</div>`;
}

export function inRange(t, ui, nowMs) {
  const r = ui.range || { preset: 'all' };
  const ms = Date.parse(isoOf(t) || '');
  if (!Number.isFinite(ms)) return true;
  if (r.preset === 'custom') {
    const a = r.from ? Date.parse(`${r.from}T00:00:00Z`) : -Infinity;
    const b = r.to ? Date.parse(`${r.to}T23:59:59Z`) : Infinity;
    return ms >= a && ms <= b;
  }
  const days = RANGES.find(([k]) => k === r.preset)?.[2];
  return days == null ? true : ms >= nowMs - days * 86400000;
}

/** Statistics from closed trades only (derived, labelled where shown). */
export function tradeStats(trades) {
  const done = trades.filter((t) => isNum(t.pnl));
  const wins = done.filter((t) => t.pnl > 0);
  const losses = done.filter((t) => t.pnl < 0);
  const gross = wins.reduce((a, t) => a + t.pnl, 0);
  const loss = -losses.reduce((a, t) => a + t.pnl, 0);
  const sorted = [...done].sort((a, b) => Date.parse(isoOf(a.target_utc)) - Date.parse(isoOf(b.target_utc)));
  let cum = 0;
  let peak = 0;
  let dd = 0;
  const curve = sorted.map((t) => { cum += t.pnl; peak = Math.max(peak, cum); dd = Math.min(dd, cum - peak); return { t: isoOf(t.target_utc), v: cum, trade: t }; });
  return {
    n: done.length, wins: wins.length, losses: losses.length, net: done.reduce((a, t) => a + t.pnl, 0),
    winRate: done.length ? wins.length / done.length : null, factor: loss > 0 ? gross / loss : null, avgWin: wins.length ? gross / wins.length : null,
    avgLoss: losses.length ? -loss / losses.length : null, maxDrawdown: done.length ? dd : null, curve,
  };
}

const startOf = (d, key) => (key === 'Central' ? d.central?.initial_usd : isNum(d.equity_usd?.[key]) && isNum(d.pnl?.[key]?.total) ? d.equity_usd[key] - d.pnl[key].total : null);

function fundingCell(d, key) {
  const f = d.funding_total_usd || {};
  return key in f ? pnlSpan(f[key], 5) : na(ABSENT.awaiting, 'No funding has settled for this account yet');
}

export function portfolioOverview(ctx) {
  const resp = ctx.api.portfolios;
  const gate = stateGate(resp, 'paper-trading data');
  if (gate) return gate;
  const d = resp.data;
  const cen = d.central || {};
  const cp = d.pnl?.Central;
  const closed = (d.closed_trades || []).filter((t) => inRange(t.target_utc, ctx.ui, ctx.now));
  const byModel = (k) => closed.filter((t) => t.model === k);
  const rows = PORTFOLIOS.map(([k, label, primary]) => ({
    k, label, primary, equity: k === 'Central' ? cen.equity_usd : d.equity_usd?.[k], start: startOf(d, k), pnl: d.pnl?.[k] || {},
    open: (d.open_positions || []).filter((p) => p.model === k).length, st: tradeStats(byModel(k)), liq: (d.liquidations || []).filter((l) => l.model === k).length,
  }));
  const central = rows[0];
  const curves = rows.filter((r) => r.st.curve.length).map((r) => ({ name: r.label, points: [{ t: r.st.curve[0].t, v: 0 }, ...r.st.curve.map((c) => ({ t: c.t, v: c.v }))] }));
  const byCoin = ['BTC', 'ETH'].map((c) => ({ coin: c, ...tradeStats(closed.filter((t) => t.coin === c)) }));
  return `${staleNote(resp)}${SIM}
    ${sec('Central Intelligence portfolio (primary)', tiles([
      tile('Equity', esc(usd(central.equity)), `Started with ${usd(central.start, 0)}`, 'neutral'),
      tile('Total P&L', pnlSpan(cp?.total), cp ? `${pct(cp.return_percent)} return` : ''), tile('Realized P&L', pnlSpan(cp?.realized)), tile('Unrealized P&L', pnlSpan(cp?.unrealized)),
      tile('Open positions', esc(String(central.open)), 'Central only'), tile('Closed trades', esc(String(central.st.n)), range(ctx)),
      tile('Funding (net)', fundingCell(d.central_settlement || {}, 'Central'), 'Settled funding only'), tile('Liquidations', esc(String(central.liq)), 'Modelled isolated-margin events'),
    ]), d.headline || '')}
    ${rangeBar(ctx.ui)}
    ${sec('Portfolio comparison (separate accounts, never summed)', table({ id: 'ports', rows, cols: [
      { key: 'label', label: 'Portfolio', fmt: (r) => `${r.primary ? '<strong>' : ''}${esc(r.label)}${r.primary ? '</strong>' : ''} ${r.primary ? pill('Primary', 'active') : pill('Benchmark', 'neutral')}` },
      { key: 'equity', label: 'Equity', num: true, fmt: (r) => esc(usd(r.equity)), sort: (r) => r.equity },
      { key: 'total', label: 'Total P&L', num: true, fmt: (r) => pnlSpan(r.pnl.total), sort: (r) => r.pnl.total }, { key: 'realized', label: 'Realized', num: true, fmt: (r) => pnlSpan(r.pnl.realized), sort: (r) => r.pnl.realized },
      { key: 'unrealized', label: 'Unrealized', num: true, fmt: (r) => pnlSpan(r.pnl.unrealized), sort: (r) => r.pnl.unrealized },
      { key: 'ret', label: 'Return', num: true, fmt: (r) => (isNum(r.start) && isNum(r.pnl.total) ? esc(pct((r.pnl.total / r.start) * 100)) : esc(NA)), sort: (r) => (isNum(r.start) ? r.pnl.total / r.start : null) },
      { key: 'funding', label: 'Funding', num: true, fmt: (r) => fundingCell(d, r.k) }, { key: 'open', label: 'Open', num: true },
      { key: 'n', label: 'Closed', num: true, fmt: (r) => esc(String(r.st.n)), sort: (r) => r.st.n },
      { key: 'win', label: 'Win rate', num: true, fmt: (r) => (r.st.n ? esc(`${(r.st.winRate * 100).toFixed(0)}%`) : na(ABSENT.insufficient)), sort: (r) => r.st.winRate },
      { key: 'pf', label: 'Profit factor', num: true, fmt: (r) => (isNum(r.st.factor) ? esc(r.st.factor.toFixed(2)) : na(ABSENT.insufficient, 'Needs at least one winning and one losing trade')), sort: (r) => r.st.factor },
      { key: 'dd', label: 'Max drawdown*', num: true, fmt: (r) => (isNum(r.st.maxDrawdown) ? pnlSpan(r.st.maxDrawdown) : na(ABSENT.insufficient)), sort: (r) => r.st.maxDrawdown },
      { key: 'liq', label: 'Liquidations', num: true }] }),
      '* Derived from closed trades only (peak-to-trough of cumulative realized P&L). Each account started with $10,000 of virtual capital. Fees, spread and slippage are included in every trade’s P&L (5 bp fee + 1 bp slippage each side plus spread) and are not itemized in the published data.')}
    ${sec('Cumulative realized P&L by portfolio', curves.length ? valueChart({ title: 'Cumulative realized P&L (derived from closed trades)', series: curves, unit: 'USD' }) : empty('No closed trades in this range', 'The curve starts at the first closed trade.'),
      'Published data carries current equity only, not an equity time series, so this curve is built from closed trades and omits unrealized P&L. It is not the account equity curve.')}
    ${sec('BTC versus ETH contribution', table({ id: 'coins', rows: byCoin, cols: [{ key: 'coin', label: 'Asset' }, { key: 'n', label: 'Closed trades', num: true },
      { key: 'net', label: 'Realized P&L (all portfolios)', num: true, fmt: (r) => pnlSpan(r.net) }, { key: 'winRate', label: 'Win rate', num: true, fmt: (r) => (r.n ? esc(`${(r.winRate * 100).toFixed(0)}%`) : na(ABSENT.insufficient)) }] }),
      'Long versus short performance, daily P&L and drawdown by direction are not available: closed trades are published without direction or exit time.')}`;
}
const range = (ctx) => RANGES.find(([k]) => k === (ctx.ui.range?.preset || 'all'))?.[1] || 'All time';

export function positions(ctx) {
  const resp = ctx.api.portfolios;
  const gate = stateGate(resp, 'open positions');
  if (gate) return gate;
  const d = resp.data;
  const mon = d.margin_monitor || [];
  const rows = (d.open_positions || []).map((p) => {
    const m = mon.find((x) => x.model === p.model && x.coin === p.coin) || {};
    const dist = isNum(m.liquidation_px) && isNum(m.mark) && m.mark ? (Math.abs(m.liquidation_px - m.mark) / m.mark) * 100 : null;
    return { ...p, mark: m.mark, liq: m.liquidation_px, funding: m.funding, gap: m.gap, mstatus: m.status, dist, notional: 500 * (p.leverage_x || 1), ret: isNum(p.unrealized_pnl) ? (p.unrealized_pnl / 500) * 100 : null };
  });
  const central = rows.filter((r) => r.model === 'Central');
  return `${staleNote(resp)}${SIM}
    ${central.length ? '' : info('Central Intelligence has no open position right now. The rows below belong to the benchmark portfolios.')}
    ${sec('Open simulated positions', table({ id: 'open', rows, emptyText: 'No open positions.', cols: [
      { key: 'model', label: 'Portfolio', fmt: (r) => esc(nameOf(r.model)) }, { key: 'coin', label: 'Asset' },
      { key: 'direction', label: 'Direction', fmt: (r) => pill(humanize(r.direction), 'active') }, { key: 'entry', label: 'Entry', num: true, fmt: (r) => esc(num(r.entry, 2)) },
      { key: 'mark', label: 'Mark', num: true, fmt: (r) => esc(num(r.mark, 2)) },
      { key: 'notional', label: 'Notional*', num: true, fmt: (r) => esc(usd(r.notional, 0)), title: 'Derived: $500 isolated margin × leverage' },
      { key: 'margin', label: 'Margin', num: true, fmt: () => esc('$500') }, { key: 'leverage_x', label: 'Leverage', num: true, fmt: (r) => esc(`${r.leverage_x}×`) },
      { key: 'liq', label: 'Liquidation px', num: true, fmt: (r) => esc(num(r.liq, 2)) },
      { key: 'dist', label: 'Distance to liq.*', num: true, fmt: (r) => (isNum(r.dist) ? esc(`${r.dist.toFixed(1)}%`) : esc(NA)), sort: (r) => r.dist },
      { key: 'unrealized_pnl', label: 'Unrealized P&L', num: true, fmt: (r) => pnlSpan(r.unrealized_pnl) }, { key: 'ret', label: 'Return on margin*', num: true, fmt: (r) => esc(pct(r.ret)) },
      { key: 'funding', label: 'Funding accrued', num: true, fmt: (r) => (isNum(r.funding) ? pnlSpan(r.funding, 5) : na(ABSENT.awaiting)) },
      { key: 'due', label: 'Expected exit (UTC)', fmt: (r) => esc(utc(r.due)) },
      { key: 'mstatus', label: 'Margin monitor', fmt: (r) => pill(humanize(r.mstatus || 'unknown'), r.gap === false ? 'warn' : 'neutral', r.gap ? 'Mark coverage is flagged as incomplete' : '') }] }),
      '* Derived from published values (margin and notional follow the stated $500-per-position rule). Quantity, risk stop, holding start time and entry reasoning are not published per position; time in the trade is at most 8 hours by rule.')}
    ${sec('Quote freshness', tiles(Object.entries(d.quotes || {}).map(([k, v]) => tile(`${k} quote`, esc(utc(v)), 'Latest sampled mark'))))}`;
}

export function trades(ctx) {
  const resp = ctx.api.portfolios;
  const gate = stateGate(resp, 'trade history');
  if (gate) return gate;
  const d = resp.data;
  const closed = (d.closed_trades || []).filter((t) => inRange(t.target_utc, ctx.ui, ctx.now)).map((t, i) => ({ ...t, i }));
  const abst = (d.abstentions || []).filter((t) => inRange(t.target_utc, ctx.ui, ctx.now));
  return `${staleNote(resp)}${SIM}${rangeBar(ctx.ui)}
    ${sec('Closed trades', table({ id: 'closed', rows: closed, emptyText: 'No closed trades in this range.', cols: [
      { key: 'target_utc', label: 'Exit target (UTC)', fmt: (r) => esc(utc(r.target_utc)) }, { key: 'model', label: 'Portfolio / model', fmt: (r) => esc(nameOf(r.model)) }, { key: 'coin', label: 'Asset' },
      { key: 'leverage_x', label: 'Leverage', num: true, fmt: (r) => esc(`${r.leverage_x}×`) }, { key: 'probability_up', label: 'Confidence at entry (P up)', num: true, fmt: (r) => esc(prob(r.probability_up)) },
      { key: 'pnl', label: 'Net P&L', num: true, fmt: (r) => pnlSpan(r.pnl) }, { key: 'status', label: 'Exit reason / status', fmt: (r) => pill(humanize(r.status), 'neutral') }] }),
      'Each trade shows the evidence the engine published: the model, the probability at entry and the net result after costs. Entry and exit prices, gross P&L, fees, funding, slippage, holding duration and the decision reference are not published per trade.')}
    ${sec('Abstentions (no trade taken)', table({ id: 'abst', rows: abst, emptyText: 'No abstentions in this range.', cols: [
      { key: 'target_utc', label: 'Target (UTC)', fmt: (r) => esc(utc(r.target_utc)) }, { key: 'model', label: 'Portfolio / model', fmt: (r) => esc(nameOf(r.model)) }, { key: 'coin', label: 'Asset' },
      { key: 'probability_up', label: 'P(up)', num: true, fmt: (r) => esc(prob(r.probability_up)) }, { key: 'status', label: 'Reason', fmt: (r) => esc(humanize(r.status)) }] }),
      'Whether an abstention was “correct” is only knowable after the outcome; the published data does not score abstentions yet.')}
    ${sec('Upcoming and pending', table({ id: 'pend', rows: d.pending || [], emptyText: 'Nothing pending.', cols: [
      { key: 'target_utc', label: 'Target (UTC)', fmt: (r) => esc(utc(r.target_utc)) }, { key: 'model', label: 'Portfolio / model', fmt: (r) => esc(nameOf(r.model)) }, { key: 'coin', label: 'Asset' },
      { key: 'probability_up', label: 'P(up)', num: true, fmt: (r) => esc(prob(r.probability_up)) }, { key: 'status', label: 'Status' }] }))}
    ${sec('Funding settled', table({ id: 'fund', rows: d.funding_history || [], emptyText: 'No funding has settled yet.', cols: [
      { key: 'utc', label: 'Settlement (UTC)', fmt: (r) => esc(utc(r.utc)) }, { key: 'model', label: 'Portfolio', fmt: (r) => esc(nameOf(r.model)) }, { key: 'coin', label: 'Asset' },
      { key: 'rate', label: 'Hourly rate', num: true, fmt: (r) => esc(isNum(r.rate) ? r.rate.toExponential(2) : NA) }, { key: 'usd', label: 'USD', num: true, fmt: (r) => pnlSpan(r.usd, 5) }, { key: 'method', label: 'Method' }] }),
      d.margin_accounting || '')}`;
}

export function risk(ctx) {
  const resp = ctx.api.portfolios;
  const gate = stateGate(resp, 'risk and leverage data');
  if (gate) return gate;
  const d = resp.data;
  const all = [...(d.open_positions || []), ...(d.closed_trades || [])].filter((t) => isNum(t.leverage_x));
  const bins = [...new Set(all.map((t) => t.leverage_x))].sort((a, b) => a - b).map((x) => ({ label: `${x}×`, n: all.filter((t) => t.leverage_x === x).length }));
  const cmp = ctx.api.central?.data?.leverage_comparisons;
  const liqs = d.liquidations || [];
  return `${staleNote(resp)}${SIM}
    ${tiles([tile('Hard maximum leverage', esc('20×'), 'Central’s ceiling'), tile('Positions recorded', esc(String(all.length)), 'Open + closed, all portfolios'),
      tile('Liquidation events', esc(String(liqs.length)), 'Modelled isolated-margin liquidations'), tile('Completed leverage comparisons', esc(fmtInt(cmp)), 'Needed: 12 comparable trials before learned selection')])}
    ${sec('How Central selects leverage', `<ol class="rl-list">
      <li><strong>Risk budget</strong> = USD 10 + USD 1,000 × |P(up) − 0.5|, capped at USD 100.</li>
      <li><strong>Stressed loss</strong> = twice the recent range (floor 80 bp) + spread + 12 bp costs.</li>
      <li><strong>Cap</strong> = integer leverage ≤ budget ÷ stressed loss at 1×, ≤ top-of-book capacity, ≤ 20×.</li>
      <li><strong>Cold start</strong> (fewer than 12 completed comparable trials): confidence distance ÷ stress, rounded down, clipped to 1–3× within the cap.</li>
      <li><strong>Learned selection</strong>: after 12 comparable trials (same asset, direction, confidence band and volatility band; at most 100), choose the highest utility among all feasible sizes including 0× (abstain). Utility = (cumulative net P&L − 1.5 × aggregate loss magnitude − USD 2 per leverage multiple) ÷ (count + 12).</li></ol>`,
      'Source: central-lab design notes. These are experimental assumptions. Per-decision risk budget, stressed loss, spread, liquidity and the method actually used are not yet published with each position.')}
    ${sec('Selected leverage versus alternatives (counterfactual)', cmp > 0 ? note(`${cmp} comparisons completed.`) : empty('Awaiting the first completed comparison',
      'When a leverage trial settles, this table will show every feasible leverage with its simulated P&L, drawdown, risk, liquidation and utility, next to the selected size, the 0× abstention benchmark and — clearly separated — the hindsight-best result, which was never known at entry.'))}
    ${sec('Leverage in use', bins.length ? histogram({ title: 'Positions by leverage', bins }) : empty('No positions recorded'), 'Benchmark portfolios always trade at 1×. Fixed-1× comparison of automatic selection will appear once comparisons settle.')}
    ${sec('Margin monitor', table({ id: 'mm', rows: d.margin_monitor || [], emptyText: 'No open margin to monitor.', cols: [
      { key: 'model', label: 'Portfolio', fmt: (r) => esc(nameOf(r.model)) }, { key: 'coin', label: 'Asset' }, { key: 'mark', label: 'Mark', num: true, fmt: (r) => esc(num(r.mark, 2)) },
      { key: 'liquidation_px', label: 'Liquidation px', num: true, fmt: (r) => esc(num(r.liquidation_px, 2)) }, { key: 'funding', label: 'Funding', num: true, fmt: (r) => pnlSpan(r.funding, 5) },
      { key: 'status', label: 'Status' }] }), d.central_sizing || '')}
    ${sec('Liquidations', liqs.length ? table({ id: 'liq', rows: liqs, cols: Object.keys(liqs[0]).slice(0, 7).map((k) => ({ key: k, label: humanize(k) })) }) : empty('No modelled liquidations', 'Deep breaches without prompt liquidity would model loss of the isolated margin.'))}`;
}

export function postmortems() {
  return `${SIM}${empty('Awaiting trade postmortem engine', 'No postmortem records are published. Per-trade reviews (what was predicted, what happened, whether the abstention or trade was right, lucky or unlucky) will appear here when an engine records them. Nothing is generated by the dashboard.')}
    ${note('Until then, see Trade History for each closed trade’s recorded probability and net result, and Mistake Analysis for repeated direction errors by model.')}`;
}
