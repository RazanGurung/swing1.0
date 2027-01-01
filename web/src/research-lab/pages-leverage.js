// Leverage & Margin Intelligence pages. ISOLATED RESEARCH ONLY / NO PRIMARY PORTFOLIO INFLUENCE / MAXIMUM LEVERAGE 20×.
// Everything comes from the leverage engine's published snapshots. Absent evidence is shown as such, never as zero. Descriptive statistics of settled
// alternatives are never presented as an improvement: only the independent evaluation, with its frozen evidence requirements, can say so.
import {
  esc, na, ABSENT, tile, tiles, sec, note, info, warn, empty, pill, table, staleNote, stateGate, usd, utc, progress,
} from './ui-kit.js';
import { humanize, isNum, fmtInt, NA } from './format.js';
import { valueChart } from './charts.js';

export const LEVERAGE_BANNER = 'ISOLATED RESEARCH ONLY / NO PRIMARY PORTFOLIO INFLUENCE / MAXIMUM LEVERAGE 20×';
const banner = () => `<div class="rl-warnbox rl-sealed" role="note"><strong>${esc(LEVERAGE_BANNER)}</strong> — Every alternative here was simulated, not traded. Nothing on this page can change Central Intelligence, the Fusion primary portfolio, an order, a leverage or a position, and this dashboard has no control that could.</div>`;

const CONCL_TONE = { VALIDATED_IMPROVEMENT: 'good', OUTPERFORMING: 'active', COLLECTING_EVIDENCE: 'active', COMPARABLE: 'neutral', INCONCLUSIVE: 'neutral', INSUFFICIENT_EVIDENCE: 'neutral', UNDERPERFORMING: 'bad' };
const concl = (c) => pill(humanize(String(c || 'INSUFFICIENT_EVIDENCE').toLowerCase()), CONCL_TONE[c] || 'neutral');
const EV_TONE = { CONFIRMED_SIMULATION: 'good', POSITION_SPECIFIC_ESTIMATE: 'active', PARTIAL_EVIDENCE: 'warn', UNRESOLVED: 'warn', INFEASIBLE: 'neutral', MISSING_MARKET_DATA: 'warn' };
const evPill = (e) => (e ? pill(humanize(String(e).toLowerCase()), EV_TONE[e] || 'neutral') : esc(NA));
const cnt = (v) => (isNum(v) ? esc(fmtInt(v)) : esc(NA));
const lev = (v) => (isNum(v) ? esc(`${v}×`) : esc(NA));
const roe = (v, d = 3) => (isNum(v) ? `<span class="${v > 0 ? 'rl-pos' : v < 0 ? 'rl-neg' : 'rl-flat'}">${esc(`${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v * 100).toFixed(d)}%`)}</span>` : na(ABSENT.insufficient));
const pc = (v, d = 1) => (isNum(v) ? esc(`${(v * 100).toFixed(d)}%`) : na(ABSENT.unavailable));
const dollars = (v, d = 2) => (isNum(v) ? `<span class="${v > 0 ? 'rl-pos' : v < 0 ? 'rl-neg' : 'rl-flat'}">${esc(`${v > 0 ? '+' : v < 0 ? '−' : ''}$${Math.abs(v).toFixed(d)}`)}</span>` : esc(NA));
const lbl = (k) => esc(humanize(String(k ?? '').toLowerCase().replace(/_/g, ' ')));
const gate = (resp, what) => stateGate(resp, what);
const crumb = (resp) => staleNote(resp, 'Leverage exploration data');
const LEVS = Array.from({ length: 20 }, (_, i) => i + 1);

// ------------------------------------------------------------------ 1. overview

export function lvOverview(ctx) {
  const resp = ctx.api.lvSummary;
  const g = gate(resp, 'leverage exploration overview');
  if (g) return g;
  const d = resp.data;
  const o = d.opportunities || {};
  const s = d.scenarios || {};
  const b = d.backlog || {};
  const cov = ctx.api.lvCoverage?.data;
  const seen = cov?.leverages_with_settled_evidence || [];
  const ev = ctx.api.lvEval?.data?.comparisons || [];
  const counts = {};
  for (const c of ev) counts[c.conclusion] = (counts[c.conclusion] || 0) + 1;
  const perf = ctx.api.lvPerf?.data?.contexts?.all || {};
  const ranked = LEVS.map((l) => ({ l, ...(perf[String(l)]?.pooled || {}) })).filter((r) => isNum(r.mean) && r.n >= 3);
  const best = ranked.length ? ranked.reduce((a, c) => (c.mean > a.mean ? c : a)) : null;
  return `${crumb(resp)}${banner()}
    ${info('Descriptive results below describe what happened to simulated alternatives. They are not evidence of improvement; the independent verification page is the only place that can say so.')}
    ${tiles([
    tile('Opportunities explored', cnt(o.total), `${fmtInt(o.prospective ?? 0)} prospective · ${fmtInt(o.reconstructed ?? 0)} reconstructed`),
    tile('Alternatives registered', cnt(s.registered), `${fmtInt(s.feasible ?? 0)} feasible · ${fmtInt(s.infeasible ?? 0)} infeasible`),
    tile('Alternatives settled', cnt(s.settled), 'Position-specific simulation, Central\'s own mechanics'),
    tile('Liquidated alternatives', cnt(s.liquidated), 'Counted, never hidden'),
    tile('Leverages with settled evidence', esc(`${seen.length} of 20`), seen.length === 20 ? 'Every leverage from 1× to 20×' : 'Coverage is stated, not assumed', seen.length === 20 ? 'good' : 'warn'),
    tile('Settlement backlog', cnt(b.due), b.due ? `Oldest due ${b.lag_hours ?? NA} h ago` : 'Nothing overdue', b.due ? 'warn' : 'good'),
    tile('Mistake patterns', cnt(d.mistakes), 'Regret is not a mistake until it recurs'),
    tile('Challengers', cnt(d.challengers), `Adaptive policy ${esc(d.adaptive_policy || NA)}`)])}
    ${sec('What the settled evidence shows so far', best
    ? `<p>Across all explored opportunities, the highest average outcome among settled alternatives is at <strong>${best.l}×</strong> (${roe(best.mean)} of reference equity per opportunity, ${esc(fmtInt(best.n))} observations). This is a description of the past sample, not a recommendation, and a small sample can point anywhere.</p>`
    : empty('Not enough settled evidence yet', 'A leverage is described only after at least three settled observations.'),
    'Reference equity is the account size every alternative is expressed against; see the margin protocol.')}
    ${sec('Independent conclusions so far', Object.keys(counts).length ? `<div class="rl-chips">${Object.entries(counts).map(([k, n]) => `${concl(k)} <span class="rl-dim">× ${n}</span>`).join(' ')}</div>` : empty('No comparison has been evaluated yet.'), 'Counted over the pre-registered comparison family.')}
    ${note(`Software ${d.software || ''} · protocol ${d.protocol || ''} · absolute leverage ceiling ${d.max_leverage ?? 20}× · latest opportunity ${utc(d.latest_opportunity)}`)}`;
}

// ------------------------------------------------------------------ 2. leverage performance

function ctxChips(api, ui, key = 'lvCtx') {
  const ctxs = Object.keys(api?.data?.contexts || { all: 1 });
  const cur = ui?.[key] || 'all';
  return `<div class="rl-chips" role="group" aria-label="Context">${ctxs.map((c) => `<button type="button" class="rl-chipbtn${c === cur ? ' active' : ''}" data-rl-lvctx="${esc(c)}" aria-pressed="${c === cur}">${esc(c === 'all' ? 'All contexts' : humanize(c.replace(':', ' ')))}</button>`).join('')}</div>`;
}

function leverageBars(rows) {
  const vals = rows.map((r) => r.mean).filter(isNum);
  if (!vals.length) return '';
  const max = Math.max(...vals.map(Math.abs), 1e-9);
  const W = 520;
  const H = 150;
  const bw = (W - 40) / rows.length;
  const mid = 70;
  const bars = rows.map((r, i) => {
    if (!isNum(r.mean)) return '';
    const h = (Math.abs(r.mean) / max) * 55;
    const y = r.mean >= 0 ? mid - h : mid;
    return `<rect x="${20 + i * bw + 2}" y="${y}" width="${bw - 4}" height="${Math.max(1, h)}" rx="2" class="${r.mean >= 0 ? 'rl-ch-bar' : 'rl-ch-bar rl-ch-neg'}"><title>${esc(`${r.l}×: ${(r.mean * 100).toFixed(3)}% (${r.n} observations)`)}</title></rect>`
      + `<text x="${20 + i * bw + bw / 2}" y="${H - 6}" text-anchor="middle" class="rl-ch-lbl">${r.l}</text>`;
  }).join('');
  return `<figure class="rl-fig"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Average outcome by leverage"><title>Average outcome by leverage</title><line x1="20" x2="${W - 20}" y1="${mid}" y2="${mid}" class="rl-ch-axis"/>${bars}</svg><figcaption>Average net outcome per opportunity by leverage, all margins pooled (fraction of reference equity) · bars show description, not a recommendation</figcaption></figure>`;
}

export function lvLeverage(ctx) {
  const resp = ctx.api.lvPerf;
  const g = gate(resp, 'leverage performance');
  if (g) return g;
  const c = ctx.ui?.lvCtx || 'all';
  const per = resp.data.contexts?.[c] || {};
  const rows = LEVS.map((l) => ({ l, ...(per[String(l)]?.pooled || {}), at500: per[String(l)]?.margin_500 || null }));
  return `${crumb(resp)}${banner()}
    ${ctxChips(resp, ctx.ui)}
    ${leverageBars(rows)}
    ${sec('Every leverage from 1× to 20×', table({ id: 'lv-perf', rows, emptyText: 'No settled alternative yet.', cols: [
    { key: 'l', label: 'Leverage', num: true, fmt: (r) => lev(r.l), sort: (r) => r.l }, { key: 'n', label: 'Observations', num: true, fmt: (r) => cnt(r.n), sort: (r) => r.n },
    { key: 'mean', label: 'Mean', num: true, fmt: (r) => roe(r.mean), sort: (r) => r.mean }, { key: 'median', label: 'Median', num: true, fmt: (r) => roe(r.median), sort: (r) => r.median },
    { key: 'win_rate', label: 'Win rate', num: true, fmt: (r) => pc(r.win_rate), sort: (r) => r.win_rate }, { key: 'liq_rate', label: 'Liquidation rate', num: true, fmt: (r) => pc(r.liq_rate), sort: (r) => r.liq_rate },
    { key: 'worst', label: 'Worst', num: true, fmt: (r) => roe(r.worst), sort: (r) => r.worst }, { key: 'sharpe', label: 'Mean ÷ stdev', num: true, fmt: (r) => (isNum(r.sharpe) ? esc(r.sharpe.toFixed(2)) : na(ABSENT.insufficient)), sort: (r) => r.sharpe },
    { key: 'at500', label: 'Mean at $500 margin', num: true, fmt: (r) => roe(r.at500?.mean), sort: (r) => r.at500?.mean }] }),
    `${esc(resp.data.unit || '')}. Observations count independent opportunities × margins pooled; they are not independent of each other. Strong averages in a small sample are weak evidence.`)}`;
}

// ------------------------------------------------------------------ 3. heatmap

const METRICS = [['mean', 'Mean'], ['median', 'Median'], ['win_rate', 'Win rate'], ['liq_rate', 'Liquidation rate'], ['total', 'Total'], ['worst', 'Worst case'], ['sharpe', 'Mean ÷ stdev'], ['max_drawdown', 'Max drawdown'], ['n', 'Observations']];
const SIGNED = new Set(['mean', 'median', 'total', 'worst', 'sharpe']);

function heatColor(metric, v, scale) {
  if (!isNum(v)) return '';
  if (SIGNED.has(metric)) {
    const a = Math.min(1, Math.abs(v) / (scale || 1));
    return v >= 0 ? `background:rgba(46,160,67,${(0.08 + 0.55 * a).toFixed(2)})` : `background:rgba(218,54,51,${(0.08 + 0.55 * a).toFixed(2)})`;
  }
  const a = Math.min(1, v / (scale || 1));
  return `background:rgba(210,153,34,${(0.05 + 0.55 * a).toFixed(2)})`;
}
const cellText = (metric, v) => {
  if (!isNum(v)) return NA;
  if (metric === 'n') return fmtInt(v);
  if (metric === 'sharpe') return v.toFixed(2);
  if (metric === 'win_rate' || metric === 'liq_rate') return `${(v * 100).toFixed(0)}%`;
  return `${(v * 100).toFixed(2)}%`;
};

export function lvHeatmap(ctx) {
  const resp = ctx.api.lvHeat;
  const g = gate(resp, 'leverage and margin heatmap');
  if (g) return g;
  const d = resp.data;
  const metric = ctx.ui?.lvMetric || 'mean';
  const c = ctx.ui?.lvCtx || 'all';
  const cells = d.contexts?.[c] || {};
  const margins = d.margins_usd || [];
  const vals = Object.values(cells).map((x) => x[metric]).filter(isNum);
  const scale = vals.length ? Math.max(...vals.map(Math.abs), 1e-9) : 1;
  const sel = ctx.ui?.lvCell || '';
  const head = `<tr><th scope="col">Leverage ↓ / Margin →</th>${margins.map((m) => `<th scope="col" class="n">$${esc(m)}</th>`).join('')}</tr>`;
  const body = LEVS.map((l) => `<tr><th scope="row" class="n">${l}×</th>${margins.map((m) => {
    const k = `${l}:${m}`;
    const x = cells[k];
    const v = x?.[metric];
    return `<td class="n lv-cell${sel === k ? ' lv-sel' : ''}" style="${esc(heatColor(metric, v, scale))}" ${x ? `tabindex="0" role="button" data-rl-lvcell="${esc(k)}" aria-label="${l}× at $${esc(m)} margin: ${esc(cellText(metric, v))} over ${x.n} observations"` : ''} title="${x ? esc(`${l}× · $${m} · n=${x.n}`) : 'No settled observation'}">${x ? esc(cellText(metric, v)) : '<span class="rl-absent">·</span>'}</td>`;
  }).join('')}</tr>`).join('');
  const drill = d.drilldown?.[sel] || [];
  const detail = sel && c === 'all'
    ? sec(`Cell ${esc(sel.split(':')[0])}× at $${esc(sel.split(':')[1])} margin`, `${cells[sel] ? `<div class="rl-facts">${['n', 'mean', 'median', 'win_rate', 'liq_rate', 'worst', 'best', 'total', 'sharpe', 'max_drawdown'].map((k) => `<div><span class="rl-dim">${lbl(k)}</span> ${esc(cellText(k === 'best' ? 'mean' : k, cells[sel][k]))}</div>`).join('')}</div>` : ''}
      ${drill.length ? table({ id: 'lv-drill', rows: drill.map(([id, pnl]) => ({ id, pnl })), emptyText: 'No opportunity.', cols: [{ key: 'id', label: 'Opportunity', fmt: (r) => `<button type="button" class="rl-linkbtn" data-rl-lvopp="${esc(r.id)}">${esc(r.id)}</button>` }, { key: 'pnl', label: 'Net P&L at this size', num: true, fmt: (r) => dollars(r.pnl), sort: (r) => r.pnl }] }) : empty('No opportunity list for this cell.')}`,
    'Select an opportunity to inspect every alternative and replay its price path.')
    : (sel ? note('Opportunity drill-down is published for the all-contexts view; switch to it to inspect individual opportunities.') : note('Select a cell to see its statistics and the opportunities behind it.'));
  return `${crumb(resp)}${banner()}
    ${ctxChips(resp, ctx.ui)}
    <div class="rl-chips" role="group" aria-label="Metric">${METRICS.map(([k, label]) => `<button type="button" class="rl-chipbtn${k === metric ? ' active' : ''}" data-rl-lvmetric="${k}" aria-pressed="${k === metric}">${esc(label)}</button>`).join('')}</div>
    ${sec(`Leverage × margin — ${esc(humanize(metric.replace(/_/g, ' ')))} (${c === 'all' ? 'all contexts' : esc(c)})`, `<div class="rl-table-wrap"><table class="rl-table lv-heat"><thead>${head}</thead><tbody>${body}</tbody></table></div>`,
    `${esc(d.unit || '')}. Colour is a visual aid; every value is also printed. A blank cell has no settled observation.`)}
    ${detail}`;
}

// ------------------------------------------------------------------ 4. margin intelligence

export function lvMargin(ctx) {
  const resp = ctx.api.lvMargin;
  const g = gate(resp, 'dynamic margin intelligence');
  if (g) return g;
  const d = resp.data;
  const c = ctx.ui?.lvCtx || 'all';
  const per = d.contexts?.[c] || {};
  const levs = d.leverages_shown || [1, 3, 5, 10, 20];
  const rows = (d.margins_usd || []).map((m) => ({ m, ...Object.fromEntries(levs.map((l) => [`l${l}`, per[String(m)]?.[String(l)]])) }));
  const nt = ctx.api.lvNotional?.data;
  const er = ctx.api.lvEqual?.data;
  const fam = (cells, keyLabel) => Object.entries(cells || {}).map(([k, byLev]) => ({ k, byLev }));
  return `${crumb(resp)}${banner()}
    ${ctxChips(resp, ctx.ui)}
    ${sec('Mean outcome by margin at selected leverages', table({ id: 'lv-margin', rows, emptyText: 'No settled alternative yet.', cols: [
    { key: 'm', label: 'Margin', num: true, fmt: (r) => esc(usd(r.m, 0)), sort: (r) => r.m },
    ...levs.map((l) => ({ key: `l${l}`, label: `${l}×`, num: true, fmt: (r) => (r[`l${l}`] ? `${roe(r[`l${l}`].mean)} <span class="rl-dim">n=${esc(r[`l${l}`].n)}</span>` : na(ABSENT.insufficient)), sort: (r) => r[`l${l}`]?.mean }))] }),
    'Margin alone does not change the percentage return of a position; it changes the dollar size. Interaction with leverage appears through liquidation and fees.')}
    ${sec('Dynamic margin and joint policies (isolated virtual portfolios)', table({ id: 'lv-dyn', rows: d.dynamic || [], emptyText: 'No dynamic policy has decided yet.', cols: [
    { key: 'portfolio_id', label: 'Portfolio' }, { key: 'kind', label: 'Kind', fmt: (r) => lbl(r.kind) }, { key: 'opportunities', label: 'Opportunities', num: true, fmt: (r) => cnt(r.opportunities) },
    { key: 'trades', label: 'Trades', num: true, fmt: (r) => cnt(r.trades) }, { key: 'roi', label: 'ROI', num: true, fmt: (r) => roe(r.roi, 2), sort: (r) => r.roi },
    { key: 'max_drawdown', label: 'Max drawdown', num: true, fmt: (r) => pc(r.max_drawdown) }] }), 'Descriptive; the independent verification page compares them with the benchmarks.')}
    ${sec('Fixed exposure (notional) alternatives', nt && Object.keys(nt.cells || {}).length ? table({ id: 'lv-nt', rows: fam(nt.cells), emptyText: 'None.', cols: [{ key: 'k', label: 'Notional', num: true, fmt: (r) => esc(usd(Number(r.k), 0)), sort: (r) => Number(r.k) },
      { key: 'best', label: 'Best leverage split (descriptive)', fmt: (r) => { const e = Object.entries(r.byLev).filter(([, s]) => s && isNum(s.mean)); if (!e.length) return na(ABSENT.insufficient); const [l, s] = e.reduce((a, b) => (b[1].mean > a[1].mean ? b : a)); return `${esc(l)}× ${roe(s.mean)} <span class="rl-dim">n=${esc(s.n)}</span>`; } },
      { key: 'splits', label: 'Splits explored', num: true, fmt: (r) => cnt(Object.keys(r.byLev).length) }] }) : empty('No fixed-notional result is available yet.'), 'The same exposure with margin = notional ÷ leverage. Splits outside the margin limits are not explored.')}
    ${sec('Equal-risk alternatives', er && Object.keys(er.cells || {}).length ? table({ id: 'lv-er', rows: fam(er.cells), emptyText: 'None.', cols: [{ key: 'k', label: 'Risk budget', num: true, fmt: (r) => esc(usd(Number(r.k), 0)), sort: (r) => Number(r.k) },
      { key: 'best', label: 'Best leverage (descriptive)', fmt: (r) => { const e = Object.entries(r.byLev).filter(([, s]) => s && isNum(s.mean)); if (!e.length) return na(ABSENT.insufficient); const [l, s] = e.reduce((a, b) => (b[1].mean > a[1].mean ? b : a)); return `${esc(l)}× ${roe(s.mean)} <span class="rl-dim">n=${esc(s.n)}</span>`; } },
      { key: 'splits', label: 'Leverages explored', num: true, fmt: (r) => cnt(Object.keys(r.byLev).length) }] }) : empty('No equal-risk result is available yet.', 'Equal-risk sizing needs a decision-time volatility estimate.'), `Margin = risk budget ÷ (leverage × a ${er?.stop_sigma ?? 2}-sigma stop distance).`)}`;
}

// ------------------------------------------------------------------ 5. opportunity explorer + replay

function replayChart(rep, step, pf) {
  const marks = rep?.marks || [];
  if (marks.length < 2) return empty('No price path is published for this opportunity.');
  const W = 560;
  const H = 190;
  const t0 = marks[0][0];
  const t1 = marks[marks.length - 1][0];
  const px = marks.map((m) => m[1]);
  const lo = Math.min(...px);
  const hi = Math.max(...px);
  const X = (t) => 40 + ((t - t0) / (t1 - t0 || 1)) * (W - 50);
  const Y = (p) => 12 + ((hi - p) / (hi - lo || 1)) * (H - 40);
  const shown = marks.slice(0, Math.max(2, Math.min(marks.length, step)));
  const d = shown.map((m, i) => `${i ? 'L' : 'M'}${X(m[0]).toFixed(1)},${Y(m[1]).toFixed(1)}`).join(' ');
  const cur = shown[shown.length - 1];
  const mk = (t, c, label) => (t != null && t >= t0 && t <= t1 ? `<line x1="${X(t)}" x2="${X(t)}" y1="8" y2="${H - 24}" class="rl-ch-ref"/><text x="${X(t) + 3}" y="16" class="rl-ch-lbl">${esc(label)}</text>` : '');
  const trade = (rep.trades || []).find((t) => t.portfolio_id === pf) || null;
  const pts = trade ? [[trade.entry_ms, trade.entry_px, 'Entry'], [trade.exit_ms, trade.exit_px, trade.liquidated ? 'Liquidated' : 'Exit']].filter((p) => p[0] != null && p[1] != null && p[0] >= t0 && p[0] <= t1)
    .map((p) => `<circle cx="${X(p[0])}" cy="${Y(p[1])}" r="5" class="rl-ch-dot ${p[2] === 'Liquidated' ? 'rl-c-b3' : 'rl-c-b2'}"><title>${esc(`${p[2]} at ${p[1]}`)}</title></circle>`).join('') : '';
  return `<figure class="rl-fig"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Price replay"><title>Price replay</title><line x1="40" x2="${W - 10}" y1="${H - 24}" y2="${H - 24}" class="rl-ch-axis"/>
    ${mk(rep.decided_ms, '', 'Decision')}${mk(rep.target_ms, '', 'Target open')}${mk(rep.horizon_ms, '', 'Horizon')}
    <text x="36" y="${Y(hi) + 3}" text-anchor="end" class="rl-ch-lbl">${esc(hi.toFixed(1))}</text><text x="36" y="${Y(lo) + 3}" text-anchor="end" class="rl-ch-lbl">${esc(lo.toFixed(1))}</text>
    <path d="${d}" class="rl-ch-line rl-c-b1" fill="none"/>${pts}<circle cx="${X(cur[0])}" cy="${Y(cur[1])}" r="3" class="rl-ch-dot rl-c-b1"/></svg>
    <figcaption>${esc(rep.asset)} mark path · replay position ${esc(String(shown.length))} of ${esc(String(marks.length))} · ${esc(utc(cur[0]))} · ${esc(cur[1].toFixed(2))}</figcaption></figure>`;
}

export function lvOpportunities(ctx) {
  const resp = ctx.api.lvOpps;
  const g = gate(resp, 'trade opportunity explorer');
  if (g) return g;
  const items = resp.data.items || [];
  const asset = ctx.ui?.lvAsset || '';
  const rows = items.filter((r) => !asset || r.asset === asset);
  const sel = ctx.ui?.lvOpp;
  const d = ctx.api.lvOpp;
  let detail = '';
  if (sel) {
    const gd = gate(d, 'this opportunity');
    if (gd) detail = gd;
    else {
      const x = d.data;
      const cols = x.columns || [];
      const col = (r, n) => r[cols.indexOf(n)];
      const orig = (x.scenarios || []).filter((r) => col(r, 'relation') === 'ORIGINAL');
      const byLev = LEVS.map((l) => {
        const rs = orig.filter((r) => col(r, 'leverage') === l && col(r, 'evidence') && ['CONFIRMED_SIMULATION', 'POSITION_SPECIFIC_ESTIMATE'].includes(col(r, 'evidence')));
        const best = rs.length ? rs.reduce((a, b) => (col(b, 'net_pnl_usd') > col(a, 'net_pnl_usd') ? b : a)) : null;
        const worst = rs.length ? rs.reduce((a, b) => (col(b, 'net_pnl_usd') < col(a, 'net_pnl_usd') ? b : a)) : null;
        return { l, n: rs.length, best, worst, liq: rs.filter((r) => col(r, 'liquidated')).length };
      });
      const pf = ctx.ui?.lvPf || (x.decisions || []).find((p) => p.action === 'TRADE')?.portfolio_id || '';
      const rep = ctx.api.lvReplay?.state === 'ok' ? ctx.api.lvReplay.data : null;
      const step = ctx.ui?.lvStep ?? (rep?.marks?.length || 0);
      detail = sec(`Opportunity ${esc(x.opportunity.id)}`, `
        <div class="rl-facts"><div><span class="rl-dim">Asset</span> ${esc(x.opportunity.asset)}</div><div><span class="rl-dim">Decided (UTC)</span> ${esc(x.opportunity.decided)}</div><div><span class="rl-dim">Target open (UTC)</span> ${esc(x.opportunity.target)}</div>
        <div><span class="rl-dim">Provenance</span> ${lbl(x.opportunity.provenance)}</div><div><span class="rl-dim">Original decision</span> ${esc(humanize(String(x.opportunity.original_action || '').toLowerCase()))}${x.opportunity.original_leverage ? ` at ${x.opportunity.original_leverage}×, $${esc(x.opportunity.original_margin_usd)} margin` : ''}</div>
        <div><span class="rl-dim">Volatility</span> ${esc(x.context?.vol || NA)}</div><div><span class="rl-dim">Regime</span> ${esc(x.context?.regime || NA)}</div></div>
        ${sec('Portfolio decisions for this opportunity', table({ id: 'lv-dec', rows: x.decisions || [], emptyText: 'No portfolio has decided this opportunity yet.', cols: [{ key: 'portfolio_id', label: 'Portfolio', fmt: (r) => `<button type="button" class="rl-linkbtn" data-rl-lvpf="${esc(r.portfolio_id)}">${esc(r.portfolio_id)}</button>` },
        { key: 'action', label: 'Decision', fmt: (r) => lbl(r.action) }, { key: 'leverage', label: 'Leverage', num: true, fmt: (r) => (r.action === 'TRADE' ? lev(r.leverage) : esc(NA)) }, { key: 'margin_usd', label: 'Margin', num: true, fmt: (r) => (r.margin_usd ? esc(usd(r.margin_usd, 0)) : esc(NA)) },
        { key: 'net_pnl_usd', label: 'Net P&L', num: true, fmt: (r) => dollars(r.net_pnl_usd), sort: (r) => r.net_pnl_usd }, { key: 'reason', label: 'Reason', fmt: (r) => esc(r.reason || '') }] }))}
        ${sec('Price replay', `${replayChart(rep, step, pf)}
          <div class="rl-chips" role="group" aria-label="Replay position"><button type="button" class="rl-chipbtn" data-rl-lvstep="-20">◀ Back</button><button type="button" class="rl-chipbtn" data-rl-lvstep="20">Forward ▶</button><button type="button" class="rl-chipbtn" data-rl-lvstep="end">Show all</button>
          <span class="rl-dim">Trades shown for ${esc(pf || 'no trading portfolio')}</span></div>`, 'A read-only replay of the observed market path with the simulated entry and exit; it executes nothing.')}
        ${sec('Every leverage, best and worst margin (original direction)', table({ id: 'lv-opp-lev', rows: byLev, emptyText: 'No settled alternative.', cols: [{ key: 'l', label: 'Leverage', num: true, fmt: (r) => lev(r.l), sort: (r) => r.l }, { key: 'n', label: 'Settled', num: true, fmt: (r) => cnt(r.n) },
        { key: 'best', label: 'Best net P&L', num: true, fmt: (r) => (r.best ? `${dollars(col(r.best, 'net_pnl_usd'))} <span class="rl-dim">$${esc(col(r.best, 'margin_usd'))}</span>` : na(ABSENT.insufficient)), sort: (r) => (r.best ? col(r.best, 'net_pnl_usd') : null) },
        { key: 'worst', label: 'Worst net P&L', num: true, fmt: (r) => (r.worst ? `${dollars(col(r.worst, 'net_pnl_usd'))} <span class="rl-dim">$${esc(col(r.worst, 'margin_usd'))}</span>` : na(ABSENT.insufficient)), sort: (r) => (r.worst ? col(r.worst, 'net_pnl_usd') : null) },
        { key: 'liq', label: 'Liquidated sizes', num: true, fmt: (r) => cnt(r.liq) }] }), `All ${esc(String((x.scenarios || []).length))} registered alternatives for this opportunity (both directions, every sizing family) are in the published record with their evidence class; those not yet settled are not counted above.`)}
        ${(x.mistakes || []).length ? sec('Mistakes recorded', table({ id: 'lv-opp-mis', rows: x.mistakes, emptyText: 'None.', cols: [{ key: 'kind', label: 'Kind', fmt: (r) => lbl(r.kind) }, { key: 'alternative_leverage', label: 'Better alternative', fmt: (r) => (r.alternative_leverage ? `${r.alternative_leverage}× · $${esc(r.alternative_margin_usd)}` : esc(NA)) },
        { key: 'estimated_regret', label: 'Regret', num: true, fmt: (r) => dollars(r.estimated_regret) }, { key: 'validation_status', label: 'Status', fmt: (r) => lbl(r.validation_status) }] })) : ''}`);
    }
  }
  return `${crumb(resp)}${banner()}
    <div class="rl-chips" role="group" aria-label="Asset">${[['', 'All assets'], ['BTC', 'BTC'], ['ETH', 'ETH']].map(([k, l]) => `<button type="button" class="rl-chipbtn${k === asset ? ' active' : ''}" data-rl-lvasset="${k}" aria-pressed="${k === asset}">${l}</button>`).join('')}</div>
    ${sec('Opportunities', table({ id: 'lv-opps', rows, emptyText: 'No opportunity has been registered yet.', rowAttrs: (r) => `data-rl-lvopp="${esc(r.id)}" tabindex="0"`, cols: [
    { key: 'decided', label: 'Decided (UTC)', fmt: (r) => esc(utc(r.decided)), sort: (r) => r.decided }, { key: 'asset', label: 'Asset' }, { key: 'provenance', label: 'Provenance', fmt: (r) => (r.provenance === 'PROSPECTIVE_SHADOW' ? pill('Prospective', 'good') : pill('Reconstructed', 'neutral', 'Registered after the planned entry; reported separately and never mixed into prospective conclusions')) },
    { key: 'original_action', label: 'Original', fmt: (r) => (r.original_action === 'TRADE' ? `${lev(r.original_leverage)}` : lbl(r.original_action)) }, { key: 'vol', label: 'Volatility' }, { key: 'regime', label: 'Regime', fmt: (r) => esc(r.regime || NA) },
    { key: 'settled', label: 'Settled', num: true, fmt: (r) => `${cnt(r.settled)} / ${cnt(r.feasible)}` }, { key: 'status', label: 'Status', fmt: (r) => lbl(r.status) },
    { key: 'best', label: 'Best alternative', fmt: (r) => (r.best ? `${lev(r.best.leverage)} · $${esc(r.best.margin_usd)} ${dollars(r.best.net_pnl_usd)}` : na(ABSENT.awaiting)) }] }), 'Select a row to inspect every alternative.')}
    ${detail}`;
}

// ------------------------------------------------------------------ 6. liquidation intelligence

export function lvLiquidations(ctx) {
  const resp = ctx.api.lvLiq;
  const g = gate(resp, 'liquidation intelligence');
  if (g) return g;
  const d = resp.data;
  const rows = LEVS.map((l) => ({ l, ...(d.by_leverage?.[String(l)] || {}) }));
  const total = rows.reduce((a, r) => a + (r.liquidated || 0), 0);
  const first = rows.find((r) => (r.liquidated || 0) > 0);
  return `${crumb(resp)}${banner()}
    ${tiles([tile('Liquidated alternatives', cnt(total), 'Original direction, all margins'), tile('Lowest leverage with a liquidation', first ? lev(first.l) : esc('None observed'), first ? 'In the settled sample' : 'No liquidation in the sample yet', first ? 'warn' : 'good')])}
    ${sec('Liquidation rate by leverage', table({ id: 'lv-liq', rows, emptyText: 'No data.', cols: [{ key: 'l', label: 'Leverage', num: true, fmt: (r) => lev(r.l), sort: (r) => r.l }, { key: 'scenarios', label: 'Settled alternatives', num: true, fmt: (r) => cnt(r.scenarios) },
    { key: 'liquidated', label: 'Liquidated', num: true, fmt: (r) => cnt(r.liquidated) }, { key: 'rate', label: 'Rate', num: true, fmt: (r) => pc(r.rate), sort: (r) => r.rate }] }),
    'Liquidation uses Central\'s own margin mechanics against the actual price path, not a distance estimate. The absence of liquidations in a short or calm sample says little about a volatile one.')}
    ${sec('Recent liquidated alternatives', table({ id: 'lv-liq-recent', rows: d.recent || [], emptyText: 'No alternative has been liquidated.', cols: [{ key: 'at_ms', label: 'At (UTC)', fmt: (r) => esc(utc(r.at_ms)), sort: (r) => r.at_ms }, { key: 'asset', label: 'Asset' },
    { key: 'leverage', label: 'Leverage', num: true, fmt: (r) => lev(r.leverage) }, { key: 'margin_usd', label: 'Margin', num: true, fmt: (r) => esc(usd(r.margin_usd, 0)) }, { key: 'loss_usd', label: 'Loss', num: true, fmt: (r) => dollars(r.loss_usd) },
    { key: 'opportunity_id', label: 'Opportunity', fmt: (r) => `<button type="button" class="rl-linkbtn" data-rl-lvopp="${esc(r.opportunity_id)}">${esc(r.opportunity_id)}</button>` }] }))}`;
}

// ------------------------------------------------------------------ 7. portfolio competition

export function lvPortfolios(ctx) {
  const resp = ctx.api.lvPortfolios;
  const g = gate(resp, 'portfolio competition');
  if (g) return g;
  const d = resp.data;
  const items = d.items || [];
  const curves = ctx.api.lvEquity?.data?.curves || {};
  const pick = ['lev-fixed-1x', 'lev-fixed-5x', 'lev-fixed-20x', 'lev-joint', 'lev-adaptive-champion'].filter((p) => curves[p]);
  const iso = (ms) => new Date(ms).toISOString();
  const chart = valueChart({ title: 'Equity of selected portfolios', series: pick.map((p) => ({ name: p, points: (curves[p] || []).map(([t, v]) => ({ t: iso(t), v })) })), unit: 'USD' });
  return `${crumb(resp)}${banner()}
    ${info('Each portfolio is separate, virtual and starts with the same $10,000. Margin is reserved while a position is open; capital is never replenished. Figures are descriptive until the independent verification says otherwise.')}
    ${chart}
    ${sec('Competition', table({ id: 'lv-pf', rows: items, emptyText: 'No portfolio exists yet.', cols: [
    { key: 'portfolio_id', label: 'Portfolio', fmt: (r) => `${esc(r.portfolio_id)} <span class="rl-dim">${lbl(r.kind)}</span>` }, { key: 'equity_usd', label: 'Equity', num: true, fmt: (r) => esc(usd(r.equity_usd)), sort: (r) => r.equity_usd },
    { key: 'roi', label: 'ROI (all)', num: true, fmt: (r) => roe(r.all?.roi, 2), sort: (r) => r.all?.roi }, { key: 'proi', label: 'ROI (prospective)', num: true, fmt: (r) => roe(r.prospective?.roi, 2), sort: (r) => r.prospective?.roi },
    { key: 'trades', label: 'Trades', num: true, fmt: (r) => cnt(r.all?.trades) }, { key: 'win', label: 'Win rate', num: true, fmt: (r) => pc(r.all?.win_rate, 0) }, { key: 'dd', label: 'Max drawdown', num: true, fmt: (r) => pc(r.all?.max_drawdown), sort: (r) => r.all?.max_drawdown },
    { key: 'liq', label: 'Liquidations', num: true, fmt: (r) => cnt(r.all?.liquidations) }, { key: 'acts', label: 'No trade / capital short / insolvent', fmt: (r) => esc(`${r.actions?.NO_TRADE || 0} / ${r.actions?.CAPITAL_UNAVAILABLE || 0} / ${r.actions?.INSOLVENT || 0}`) },
    { key: 'rec', label: 'Ledger', fmt: (r) => (r.reconciliation?.ok ? pill('Reconciled', 'good') : pill('Check', 'bad', (r.reconciliation?.problems || []).join('; '))) }] }), d.note || '')}`;
}

// ------------------------------------------------------------------ 8. regime performance

export function lvRegimes(ctx) {
  const resp = ctx.api.lvRegimes;
  const g = gate(resp, 'regime performance');
  if (g) return g;
  const rows = Object.entries(resp.data.contexts || {}).map(([name, byLev]) => {
    const e = Object.entries(byLev).filter(([, s]) => s && isNum(s.mean));
    const n = e.length ? Math.max(...e.map(([, s]) => s.n)) : 0;
    const best = e.length ? e.reduce((a, b) => (b[1].mean > a[1].mean ? b : a)) : null;
    const worst = e.length ? e.reduce((a, b) => (b[1].mean < a[1].mean ? b : a)) : null;
    const [asset, vol, regime] = name.split('|');
    return { name, asset, vol, regime, n, best, worst };
  });
  return `${crumb(resp)}${banner()}
    ${info('Market Regime Intelligence is an optional input. A regime that is unknown, stale or missing is shown as unknown and never replaced by a guess.')}
    ${sec('Best and worst leverage by market context (at the base margin)', table({ id: 'lv-reg', rows, emptyText: 'No context has enough settled evidence yet.', cols: [{ key: 'asset', label: 'Asset' }, { key: 'vol', label: 'Volatility' }, { key: 'regime', label: 'Regime', fmt: (r) => esc(r.regime || NA) },
    { key: 'n', label: 'Opportunities', num: true, fmt: (r) => cnt(r.n), sort: (r) => r.n },
    { key: 'best', label: 'Best leverage so far', fmt: (r) => (r.best ? `${esc(r.best[0])}× ${roe(r.best[1].mean)}` : na(ABSENT.insufficient)) }, { key: 'worst', label: 'Worst leverage so far', fmt: (r) => (r.worst ? `${esc(r.worst[0])}× ${roe(r.worst[1].mean)}` : na(ABSENT.insufficient)) },
    { key: 'conf', label: 'Reliability', fmt: (r) => (r.n >= 30 ? pill('Reasonable sample', 'good') : pill('Thin sample', 'warn', 'Fewer than 30 independent opportunities')) }] }), resp.data.note || '')}`;
}

// ------------------------------------------------------------------ 9. mistakes

export function lvMistakes(ctx) {
  const resp = ctx.api.lvMistakes;
  const g = gate(resp, 'mistake intelligence');
  if (g) return g;
  const d = resp.data;
  const kinds = Object.entries(d.by_kind || {}).map(([k, n]) => ({ k, n }));
  return `${crumb(resp)}${banner()}
    ${info(d.rule || 'One regret is not a mistake. A pattern is actionable only after repeated independent recurrence.')}
    ${tiles([tile('Recorded regrets', cnt(kinds.reduce((a, r) => a + r.n, 0)), 'Original decisions compared with settled alternatives'), tile('Recurring patterns', cnt((d.patterns || []).filter((p) => p.n >= (d.min_recurring || 5)).length), `At least ${d.min_recurring ?? 5} recurrences`)])}
    ${sec('By kind', table({ id: 'lv-mk', rows: kinds, emptyText: 'No mistake has been recorded.', cols: [{ key: 'k', label: 'Kind', fmt: (r) => lbl(r.k) }, { key: 'n', label: 'Count', num: true, fmt: (r) => cnt(r.n), sort: (r) => r.n }] }))}
    ${sec('Recurring patterns', table({ id: 'lv-mp', rows: d.patterns || [], emptyText: 'No pattern has recurred.', cols: [{ key: 'pattern', label: 'Pattern (kind | asset | volatility | regime)' }, { key: 'n', label: 'Recurrences', num: true, fmt: (r) => cnt(r.n), sort: (r) => r.n }, { key: 'regret', label: 'Total regret', num: true, fmt: (r) => dollars(r.regret), sort: (r) => r.regret }] }))}
    ${sec('Recent records', table({ id: 'lv-mr', rows: d.recent || [], emptyText: 'No record.', cols: [{ key: 'kind', label: 'Kind', fmt: (r) => lbl(r.kind) }, { key: 'original_leverage', label: 'Original', fmt: (r) => (r.original_leverage ? `${r.original_leverage}× · $${esc(r.original_margin_usd)}` : esc('No trade')) },
    { key: 'realized_net_pnl', label: 'Realized', num: true, fmt: (r) => dollars(r.realized_net_pnl) }, { key: 'alternative', label: 'Better alternative', fmt: (r) => (r.alternative_leverage ? `${r.alternative_leverage}× · $${esc(r.alternative_margin_usd)} ${dollars(r.alternative_net_pnl)}` : esc(NA)) },
    { key: 'estimated_regret', label: 'Regret', num: true, fmt: (r) => dollars(r.estimated_regret), sort: (r) => r.estimated_regret }, { key: 'recurrence_count', label: 'Recurrence', num: true, fmt: (r) => cnt(r.recurrence_count) },
    { key: 'validation_status', label: 'Status', fmt: (r) => lbl(r.validation_status) }, { key: 'evidence_quality', label: 'Evidence', fmt: (r) => esc(r.evidence_quality || NA) }] }))}`;
}

// ------------------------------------------------------------------ 10. autonomous learning

export function lvLearning(ctx) {
  const resp = ctx.api.lvLearning;
  const g = gate(resp, 'autonomous learning');
  if (g) return g;
  const d = resp.data;
  const ch = ctx.api.lvChallengers?.data || {};
  const pr = ctx.api.lvPromotions?.data?.items || [];
  const rb = ctx.api.lvRollbacks?.data?.items || [];
  const ex = ctx.api.lvExperiments?.data || {};
  const stage = (s) => pill(humanize(String(s || '').toLowerCase()), { PROMOTED: 'good', ACTIVE: 'active', REJECTED: 'bad', ROLLED_BACK: 'warn' }[s] || 'neutral');
  return `${crumb(resp)}${banner()}
    ${info(`${d.effective_note || ''} Research success never grants trading authority: promotion and rollback act only inside this engine's isolated portfolios.`)}
    ${tiles([tile('Active policy', esc(d.policy || NA), 'Adaptive champion'), tile('Independent examples', cnt(d.examples), 'One per settled opportunity'), tile('Challengers', cnt((ch.items || []).length), `${(ch.items || []).filter((c) => c.status === 'ACTIVE').length} active`),
    tile('Promotions / rollbacks', esc(`${pr.length} / ${rb.length}`), 'Only after validated evidence')])}
    ${sec('Policy parameters', `<div class="rl-facts">${Object.entries(d.params || {}).map(([k, v]) => `<div><span class="rl-dim">${lbl(k)}</span> ${esc(String(v))}</div>`).join('')}</div>`, 'Bounded: every parameter is clamped to the frozen range and no challenger may change the 20× ceiling.')}
    ${sec('What the policy would choose now, by context', table({ id: 'lv-cur', rows: d.current || [], emptyText: 'No context has been learned yet.', cols: [
    { key: 'context', label: 'Context', fmt: (r) => esc(`${r.context.asset} ${r.context.side > 0 ? 'long' : 'short'} · ${r.context.vol} vol · ${r.context.regime}`) },
    { key: 'would', label: 'Would trade', fmt: (r) => (r.would_trade ? pill('Yes', 'active') : pill('No trade', 'neutral')) },
    { key: 'top', label: 'Best alternative (shrunk estimate)', fmt: (r) => (r.top?.[0] ? `${esc(r.top[0].leverage)}× · $${esc(r.top[0].margin_usd)} · utility ${roe(r.top[0].utility)} <span class="rl-dim">n_eff ${esc(r.top[0].n_eff)}, ${esc(humanize(String(r.top[0].level || '')))}</span>` : na(ABSENT.insufficient, 'Too few independent opportunities')) }] }), 'Estimates are shrunk toward broader contexts and penalised for uncertainty. A context with too little evidence is not traded.')}
    ${sec('Challengers', table({ id: 'lv-ch', rows: ch.items || [], emptyText: 'No challenger has been proposed. A challenger needs a recurring, validated mistake pattern.', cols: [{ key: 'candidate_id', label: 'Candidate' }, { key: 'policy_id', label: 'Policy' }, { key: 'hypothesis', label: 'Hypothesis', fmt: (r) => esc(r.hypothesis || '') },
    { key: 'stage', label: 'Stage', fmt: (r) => lbl(r.stage) }, { key: 'status', label: 'Status', fmt: (r) => stage(r.status) }] }))}
    ${sec('Experiments', table({ id: 'lv-ex', rows: ex.items || [], emptyText: 'None.', cols: [{ key: 'experiment_id', label: 'Experiment', fmt: (r) => lbl(r.experiment_id) }, { key: 'hypothesis', label: 'Hypothesis' }, { key: 'n', label: 'Alternatives', num: true, fmt: (r) => cnt(ex.scenarios_by_family?.[{ margin_grid: 'FIXED_MARGIN', fixed_notional: 'FIXED_NOTIONAL', equal_risk: 'EQUAL_RISK', directional: 'DIRECTIONAL' }[r.experiment_id]]) }] }))}
    ${sec('Promotions and rollbacks', `${pr.length || rb.length ? table({ id: 'lv-pr', rows: [...pr.map((p) => ({ at: p.at_ms, kind: 'Promotion', from: p.from_policy, to: p.to_policy })), ...rb.map((p) => ({ at: p.at_ms, kind: 'Rollback', from: p.from_policy, to: p.to_policy }))], emptyText: 'None.', cols: [{ key: 'at', label: 'At (UTC)', fmt: (r) => esc(utc(r.at)) }, { key: 'kind', label: 'Event' }, { key: 'from', label: 'From' }, { key: 'to', label: 'To' }] }) : empty('No promotion or rollback has occurred.')}`)}
    ${sec('Policy versions', table({ id: 'lv-pol', rows: d.policies || [], emptyText: 'None.', cols: [{ key: 'policy_id', label: 'Policy' }, { key: 'parent', label: 'Parent', fmt: (r) => esc(r.parent || NA) }, { key: 'created_ms', label: 'Created (UTC)', fmt: (r) => esc(utc(r.created_ms)) }, { key: 'reason', label: 'Reason', fmt: (r) => esc(r.reason || '') }] }))}`;
}

// ------------------------------------------------------------------ 11. verification

export function lvVerify(ctx) {
  const resp = ctx.api.lvEval;
  const g = gate(resp, 'independent improvement verification');
  if (g) return g;
  const d = resp.data;
  const rq = d.requirements || {};
  const comps = d.comparisons || [];
  const matched = Math.max(0, ...comps.map((c) => (isNum(c.matched) ? c.matched : 0)));
  const weeks = Math.max(0, ...comps.map((c) => (isNum(c.weeks) ? c.weeks : 0)));
  const groups = Object.entries(d.questions || {});
  return `${crumb(resp)}${banner()}
    ${info('Only prospective opportunities count. Evidence is compared per independent opportunity (a BTC and an ETH decision of the same slot share one market path), with a block bootstrap and Holm correction across the whole question family. A preliminary difference is not an improvement.')}
    ${sec('Evidence progress', `${progress(Math.min(matched, rq.min_matched_for_conclusion || 0), rq.min_matched_for_conclusion || 0, 'Matched prospective opportunities')}${progress(Math.min(Math.floor(weeks), rq.min_prospective_weeks || 0), rq.min_prospective_weeks || 0, 'Prospective weeks')}`,
    `The ${rq.min_prospective_weeks ?? 16}-week requirement is frozen and is never reduced. ${rq.correction || ''}.`)}
    ${groups.length ? groups.map(([q, list]) => sec(`${esc(q)} — ${esc(list[0]?.text || '')}`, table({ id: `lv-q-${q}`, rows: list, emptyText: 'None.', cols: [{ key: 'subject', label: 'Subject' }, { key: 'versus', label: 'Versus' }, { key: 'matched', label: 'Matched', num: true, fmt: (r) => cnt(r.matched), sort: (r) => r.matched },
      { key: 'mean_diff_usd', label: 'Mean difference / slot', num: true, fmt: (r) => (isNum(r.mean_diff_usd) ? dollars(r.mean_diff_usd, 4) : na(ABSENT.insufficient)), sort: (r) => r.mean_diff_usd },
      { key: 'ci', label: '95% interval', fmt: (r) => (r.ci ? esc(`${r.ci[0].toFixed(3)} … ${r.ci[1].toFixed(3)}`) : na(ABSENT.insufficient, 'Needs the frozen minimum number of matched opportunities')) },
      { key: 'p_holm', label: 'Holm p', num: true, fmt: (r) => (isNum(r.p_holm) ? esc(r.p_holm.toFixed(3)) : na(ABSENT.unavailable)) }, { key: 'weeks', label: 'Weeks', num: true, fmt: (r) => (isNum(r.weeks) ? esc(r.weeks.toFixed(1)) : esc(NA)) },
      { key: 'conclusion', label: 'Conclusion', fmt: (r) => `${concl(r.conclusion)}${(r.validation_blockers || []).length ? `<div class="rl-dim">${esc(r.validation_blockers.join('; '))}</div>` : ''}` }] }))).join('') : empty('No comparison has been evaluated yet.')}
    ${sec('Possible conclusions', `<div class="rl-chips">${(d.conclusions || []).map((c) => concl(c)).join(' ')}</div>`)}`;
}

// ------------------------------------------------------------------ 12. coverage

export function lvCoverage(ctx) {
  const resp = ctx.api.lvCoverage;
  const g = gate(resp, 'exploration coverage');
  if (g) return g;
  const d = resp.data;
  const margins = d.margins_usd || [];
  const head = `<tr><th scope="col">Leverage ↓ / Margin →</th>${margins.map((m) => `<th scope="col" class="n">$${esc(m)}</th>`).join('')}</tr>`;
  const maxReg = Math.max(1, ...Object.values(d.grid || {}).map((x) => x.registered));
  const body = LEVS.map((l) => `<tr><th scope="row" class="n">${l}×</th>${margins.map((m) => {
    const x = d.grid?.[`${l}:${m}`];
    if (!x) return '<td class="n"><span class="rl-absent">·</span></td>';
    const frac = x.registered ? x.settled / x.registered : 0;
    return `<td class="n" style="background:rgba(46,160,67,${(0.05 + 0.5 * frac).toFixed(2)})" title="${esc(`${l}× $${m}: ${x.settled} settled of ${x.registered} registered; ${x.unresolved} unresolved; ${x.liquidated} liquidated; ${x.infeasible} infeasible`)}">${esc(`${x.settled}/${x.registered}`)}${x.liquidated ? ` <span class="rl-neg">✕${esc(x.liquidated)}</span>` : ''}</td>`;
  }).join('')}</tr>`).join('');
  const dim = (name, rows) => sec(humanize(name), table({ id: `lv-cov-${name}`, rows: Object.entries(rows || {}).map(([k, v]) => ({ k, ...v })), emptyText: 'None.', cols: [{ key: 'k', label: humanize(name), fmt: (r) => esc(humanize(String(r.k).toLowerCase())) }, { key: 'registered', label: 'Registered', num: true, fmt: (r) => cnt(r.registered) }, { key: 'settled', label: 'Settled', num: true, fmt: (r) => cnt(r.settled) }, { key: 'unresolved', label: 'Unresolved', num: true, fmt: (r) => cnt(r.unresolved) }] }));
  return `${crumb(resp)}${banner()}
    ${(d.leverages_with_settled_evidence || []).length === 20 ? info(`Coverage claim: ${d.coverage_claim}.`) : warn(`Coverage claim: ${d.coverage_claim}.`)}
    ${sec('Leverage × margin coverage (settled / registered)', `<div class="rl-table-wrap"><table class="rl-table lv-heat"><thead>${head}</thead><tbody>${body}</tbody></table></div>`, 'Original direction, margin family. Infeasible sizes (beyond the venue\'s leverage maximum) and unresolved outcomes are counted separately and are never treated as zero.')}
    ${['asset', 'provenance', 'relation', 'category', 'vol', 'regime'].map((n) => dim(n, d.dimensions?.[n])).join('')}`;
}

// ------------------------------------------------------------------ 13. health

export function lvHealth(ctx) {
  const resp = ctx.api.lvHealth;
  const g = gate(resp, 'leverage engine health');
  if (g) return g;
  const d = resp.data;
  const b = d.backlog || {};
  const tasks = d.tasks || [];
  return `${crumb(resp)}${banner()}
    ${d.simulation_available === false ? warn(`The shared simulator is unavailable (${d.simulation_error || 'unknown reason'}). The engine fails closed: it registers and settles nothing rather than guessing a result.`) : ''}
    ${tiles([tile('Software', esc(d.software || NA), `Protocol ${d.protocol_sha || ''}`), tile('Settlement backlog', cnt(b.due), b.due ? `Oldest due ${esc(b.oldest_due || NA)}` : 'Nothing overdue', b.due ? 'warn' : 'good'),
    tile('Not yet due', cnt(b.not_yet_due), 'Waiting for their horizon'), tile('Database', isNum(d.database_bytes) ? esc(`${(d.database_bytes / 1048576).toFixed(1)} MB`) : na(ABSENT.unavailable)),
    tile('Leverage ceiling', esc('20×'), 'Enforced in configuration, scenarios, results, portfolios and database', 'good'), tile('Real funds / control of Central', esc('None'), 'Isolated research only', 'good')])}
    ${sec('Scheduled tasks', table({ id: 'lv-task', rows: tasks, emptyText: 'No task has run yet.', cols: [{ key: 'task', label: 'Task', fmt: (r) => lbl(r.task) }, { key: 'last_status', label: 'Last status', fmt: (r) => lbl(r.last_status) },
    { key: 'last_finished_ms', label: 'Last run (UTC)', fmt: (r) => esc(utc(r.last_finished_ms)) }, { key: 'last_success_ms', label: 'Last success (UTC)', fmt: (r) => esc(utc(r.last_success_ms)) }, { key: 'completed_runs', label: 'Completed', num: true, fmt: (r) => cnt(r.completed_runs) }] }))}
    ${sec('Read-only sources', table({ id: 'lv-src', rows: Object.entries(d.sources || {}).map(([k, v]) => ({ k, ...v })), emptyText: 'None.', cols: [{ key: 'k', label: 'Source', fmt: (r) => lbl(r.k) }, { key: 'status', label: 'Status', fmt: (r) => pill(humanize(String(r.status || '').toLowerCase()), r.status === 'OK' ? 'good' : 'warn') },
    { key: 'latest_ms', label: 'Latest record (UTC)', fmt: (r) => esc(utc(r.latest_ms)) }, { key: 'detail', label: 'Detail', fmt: (r) => esc(r.detail || '') }] }), 'A missing optional source is recorded as such; nothing is substituted.')}
    ${sec('Recent runs', table({ id: 'lv-runs', rows: d.runs || [], emptyText: 'No run recorded.', cols: [{ key: 'started_ms', label: 'Started (UTC)', fmt: (r) => esc(utc(r.started_ms)), sort: (r) => r.started_ms }, { key: 'mode', label: 'Task', fmt: (r) => lbl(r.mode) }, { key: 'status', label: 'Status', fmt: (r) => lbl(r.status) }] }))}
    ${sec('Incidents', table({ id: 'lv-inc', rows: d.incidents || [], emptyText: 'No incident recorded.', cols: [{ key: 'at_ms', label: 'At (UTC)', fmt: (r) => esc(utc(r.at_ms)), sort: (r) => r.at_ms }, { key: 'kind', label: 'Kind', fmt: (r) => lbl(r.kind) }, { key: 'klass', label: 'Class', fmt: (r) => lbl(r.klass) }, { key: 'ref', label: 'Reference' }, { key: 'detail', label: 'Detail', fmt: (r) => esc(r.detail || '') }] }), 'Infrastructure incidents are kept apart from model-learning evidence.')}`;
}

// ------------------------------------------------------------------ Paper Trading integration (optional research sections)

export const PT_LEVERAGE_VIEWS = [['leverage', 'Leverage Research'], ['margin', 'Dynamic Margin Research'], ['joint', 'Joint Optimization Research']];
const PT_KINDS = { leverage: ['FIXED', 'DYNAMIC_LEVERAGE', 'CONSERVATIVE', 'NO_TRADE'], margin: ['DYNAMIC_MARGIN', 'EQUAL_RISK'], joint: ['JOINT', 'FROZEN_CHAMPION', 'ADAPTIVE_CHAMPION', 'CHALLENGER'] };
const PT_TEXT = {
  leverage: 'Fixed 1×–20× benchmarks and the dynamic-leverage policy. They book the settled outcome of the alternative they would have chosen.',
  margin: 'Dynamic-margin and equal-risk policies: how much margin the policy would have committed, at a fixed leverage or an equal risk budget.',
  joint: 'The joint leverage-and-margin policy, its frozen original and any challenger. Promotion needs the independent, frozen evidence requirements.',
};

export function lvPaper(ctx, view) {
  const resp = ctx.api.lvPortfolios;
  const g = gate(resp, 'leverage research portfolios');
  if (g) return g;
  const rows = (resp.data.items || []).filter((p) => PT_KINDS[view].includes(p.kind));
  return `${crumb(resp)}${banner()}${info(`${PT_TEXT[view]} These are virtual research portfolios, separate from Central and from Fusion, and never summed with them.`)}
    ${sec(PT_LEVERAGE_VIEWS.find(([k]) => k === view)[1], table({ id: `lv-pt-${view}`, rows, emptyText: 'No research portfolio exists yet.', cols: [
    { key: 'portfolio_id', label: 'Portfolio', fmt: (r) => `${esc(r.portfolio_id)} <span class="rl-dim">${lbl(r.kind)}</span>` }, { key: 'equity_usd', label: 'Equity', num: true, fmt: (r) => esc(usd(r.equity_usd)), sort: (r) => r.equity_usd },
    { key: 'roi', label: 'ROI', num: true, fmt: (r) => roe(r.all?.roi, 2), sort: (r) => r.all?.roi }, { key: 'trades', label: 'Trades', num: true, fmt: (r) => cnt(r.all?.trades) },
    { key: 'dd', label: 'Max drawdown', num: true, fmt: (r) => pc(r.all?.max_drawdown) }, { key: 'liq', label: 'Liquidations', num: true, fmt: (r) => cnt(r.all?.liquidations) }] }))}`;
}
