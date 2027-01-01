// Unified intelligence pages. Aggregation only: every figure is read from a published engine report and shown with its own source, time and sample size. Nothing here computes a new performance
// score, ranks engines against each other, or adds independent simulated portfolios together. A missing publication is shown as unavailable, never as zero.
import { esc, na, ABSENT, tile, tiles, sec, note, warn, empty, pill, table, pnlSpan, usd, utc } from './ui-kit.js';
import { humanize, isNum, fmtInt, NA } from './format.js';
import { summarizeAccuracy, verdictOf, progressOf } from './campaign-stats.js';
import { brainHome } from './pages-brain.js';

export const UNIFIED_BANNER = 'READ-ONLY / PAPER RESEARCH / NO REAL FUNDS / MAXIMUM LEVERAGE 20× / SEPARATE SIMULATED PORTFOLIOS ARE NEVER ADDED TOGETHER';
const go = (page, label) => `<a href="#" data-rl-go="${esc(page)}">${esc(label)}</a>`;
const U = (r) => (r && r.state === 'ok' && !r.__error && r.data ? r.data : null);
const arr = (v) => (Array.isArray(v) ? v : []);
const cnt = (v) => (isNum(v) ? esc(fmtInt(v)) : na(ABSENT.unavailable));
// Sum of a published per-month count; null (shown as unavailable) when no month publishes it, never 0 by default.
const sumKnown = (months, key) => { const v = months.map((x) => x.counts?.[key]).filter(isNum); return v.length ? v.reduce((a, b) => a + b, 0) : null; };
const cntTxt = (v) => (isNum(v) ? fmtInt(v) : 'an unpublished number of');
const lbl = (k) => esc(humanize(String(k ?? '').toLowerCase().replace(/_/g, ' ')));
const txt = (v) => (v === null || v === undefined || v === '' ? na(ABSENT.notPublished) : esc(String(v)));
const pc = (v, d = 2) => (isNum(v) ? esc(`${(v * 100).toFixed(d)}%`) : na(ABSENT.notPublished));
const when = (v) => (v ? esc(utc(v)) : na(ABSENT.awaiting));
const stateOf = (r) => (!r ? 'loading' : r.__error ? 'unavailable' : r.state);
const fresh = (r) => {
  const f = r?.freshness;
  if (!f || !f.generated_at) return na(ABSENT.unavailable);
  const a = isNum(f.age_seconds) ? (f.age_seconds < 5400 ? `${Math.round(f.age_seconds / 60)} min ago` : f.age_seconds < 172800 ? `${(f.age_seconds / 3600).toFixed(1)} h ago` : `${Math.round(f.age_seconds / 86400)} d ago`) : '';
  return `${esc(utc(f.generated_at))}${a ? ` <span class="rl-dim">(${esc(a)})</span>` : ''}`;
};
const isStale = (r) => !!(r?.freshness?.stale);
const banner = () => `<div class="rl-warnbox rl-sealed" role="note"><strong>${UNIFIED_BANNER}</strong></div>`;
const gateAll = (ctx, keys, what) => {
  const missing = keys.filter((k) => !U(ctx.api[k]));
  if (missing.length === keys.length) return empty(`${what} is not published`, `None of these reports is available yet: ${keys.join(', ')}. Nothing is estimated in their place.`);
  return '';
};
const tone = (s) => (/VALIDATED|ACTIVE|OK|CONNECTED_AND_CONSUMED/.test(s) ? 'active' : /FAIL|DETERIORATION|REJECTED|DISCONNECTED|NOT_DEPLOYED/.test(s) ? 'bad' : /INSUFFICIENT|AWAIT|SHADOW|OBSERVE|RESEARCH|STALE|DEGRADED|NOT_ESTABLISHED/.test(s) ? 'warn' : 'neutral');
const ans = (s) => pill(humanize(String(s).toLowerCase().replace(/_/g, ' ')), tone(String(s)));

// ------------------------------------------------------------------ 1. executive
function operating(ctx) {
  const st = ctx.api.fuStatus;
  const d = U(st);
  if (!d) return [ans('UNAVAILABLE'), `Fusion has not published a status (${stateOf(st)}).`, go('fu_health', 'Fusion health')];
  const inc = U(ctx.api.fuHealth)?.unresolved_incidents;
  const word = isStale(st) ? 'STALE' : 'ACTIVE';
  return [ans(word), `${esc(d.operating_mode || '')}; last published ${fresh(st)}; ${isNum(inc) ? `${fmtInt(inc)} unresolved incident(s)` : 'incident count unavailable'}. Real funds: ${d.real_funds === false ? 'no' : NA}.`, go('fu_health', 'Fusion health')];
}
function profitability(ctx) {
  const ov = U(ctx.api.fuOverview);
  const ver = U(ctx.api.fuVerify);
  if (!ov) return [ans('UNAVAILABLE'), 'No Fusion portfolio has been published.', go('pt_overview', 'Paper Trading')];
  const p = arr(ov.portfolios).find((x) => x.portfolio_id === ov.primary);
  const m = p?.metrics || {};
  const need = ver?.requirements?.min_matched_for_conclusion;
  const early = isNum(need) && isNum(m.resolved) && m.resolved < need;
  return [ans(early || !isNum(m.resolved) ? 'INSUFFICIENT_EVIDENCE' : 'REPORTED'),
    `${esc(ov.primary)}: net ${isNum(m.net_pnl) ? esc(usd(m.net_pnl)) : NA} after costs, ROI ${pc(m.roi)}, ${cnt(m.resolved)} resolved trades${isNum(need) ? ` (a conclusion needs ${fmtInt(need)} matched opportunities)` : ''}. Separate portfolios are listed below, never summed.`,
    go('pt_overview', 'Paper Trading')];
}
function improving(ctx) {
  const items = [];
  const cv = U(ctx.api.fuLearning)?.current_vs_original;
  if (cv) items.push(['Fusion current vs original', cv.conclusion, `${isNum(cv.matched) ? fmtInt(cv.matched) : NA} matched, ${isNum(cv.prospective_weeks) ? cv.prospective_weeks.toFixed(1) : NA} prospective weeks`]);
  const fv = U(ctx.api.fuVerify);
  if (fv) items.push(['Fusion vs Central', fv.conclusion, '16-week requirement frozen']);
  const pm = U(ctx.api.pmSummary);
  if (pm) items.push(['Autonomous promotion', pm.overall_verdict, `mode ${pm.mode}`]);
  const ec = U(ctx.api.ecSummary);
  if (ec) items.push(['Trade economics', ec.claims?.self_improvement_claimed ? 'CLAIMED' : 'NO_CLAIM_MADE', 'no claim without validated prospective evidence']);
  const validated = items.some(([, c]) => /VALIDATED|VERIFIED_AUTONOMOUS/.test(String(c)));
  return [ans(validated ? 'VALIDATED_IMPROVEMENT' : 'NOT_ESTABLISHED'),
    items.length ? items.map(([n, c, e]) => `${esc(n)}: ${lbl(c)} (${esc(e)})`).join('<br>') : 'No independent verification has been published.', go('ux_lifecycle', 'Learning lifecycle')];
}
function learned(ctx) {
  const parts = [];
  const de = U(ctx.api.dePatterns)?.items;
  if (de) parts.push(`${fmtInt(de.length)} Decision Evaluation pattern(s)`);
  const fm = U(ctx.api.fuMistakes)?.patterns;
  if (fm) parts.push(`${fmtInt(fm.length)} Fusion mistake pattern(s)`);
  const em = U(ctx.api.ecMistakes)?.patterns;
  if (em) parts.push(`${fmtInt(em.length)} economics pattern(s)`);
  const pk = U(ctx.api.pmKnowledge)?.history;
  if (pk) parts.push(`${fmtInt(pk.length)} promotion finding(s)`);
  return [ans(parts.length ? 'RECORDED' : 'UNAVAILABLE'), parts.length ? `${esc(parts.join('; '))}. These are recorded findings, not proof of improvement.` : 'No engine has published a recorded finding.', go('ux_lifecycle', 'Learning lifecycle')];
}
function repeating(ctx) {
  const rows = [];
  for (const p of arr(U(ctx.api.fuMistakes)?.patterns)) rows.push(`${lbl(p.pattern || p.kind)} (Fusion, ${cnt(p.count ?? p.n)})`);
  for (const p of arr(U(ctx.api.dePatterns)?.items).filter((x) => (x.independent_count ?? 0) >= 2)) rows.push(`${lbl(p.kind)} (${esc(p.engine || 'Decision Evaluation')}, ${cnt(p.independent_count)} independent)`);
  for (const p of arr(U(ctx.api.ecMistakes)?.patterns)) rows.push(`${lbl(p.pattern)} (economics, ${cnt(p.events)} observations)`);
  const known = U(ctx.api.fuMistakes) || U(ctx.api.dePatterns) || U(ctx.api.ecMistakes);
  return [ans(!known ? 'UNAVAILABLE' : rows.length ? 'RECURRING_PATTERNS_RECORDED' : 'NONE_RECORDED'), rows.length ? rows.slice(0, 8).join('<br>') : known ? 'No recurring pattern has enough independent evidence yet.' : 'No mistake report is published.', go('fu_mistakes', 'Mistakes')];
}
function contributing(ctx) {
  const c = U(ctx.api.fuContrib);
  if (!c) return [ans('UNAVAILABLE'), 'Fusion has not published component contributions.', go('fu_contrib', 'Contributions')];
  const abl = arr(c.ablations);
  const pos = abl.filter((a) => isNum(a.mean_difference) && a.mean_difference > 0);
  const settled = abl.filter((a) => /VALIDATED|BETTER/.test(String(a.conclusion)));
  return [ans(settled.length ? 'VALIDATED_IMPROVEMENT' : 'INSUFFICIENT_EVIDENCE'),
    `${fmtInt(pos.length)} of ${fmtInt(abl.length)} ablation comparisons show a positive mean difference, but ${fmtInt(settled.length)} meet the independent standard. ${abl.map((a) => `${esc(a.component)}: ${lbl(a.conclusion)} (${cnt(a.matched)} matched)`).slice(0, 8).join('; ')}`, go('fu_contrib', 'Contributions')];
}
function disconnected(ctx) {
  const rows = [];
  for (const p of arr(U(ctx.api.pmKnowledge)?.producers).filter((x) => /DISCONNECTED|UNAVAILABLE/.test(x.connection))) rows.push(`${esc(p.name || p.producer)} → promotion: ${lbl(p.connection)}`);
  for (const c of arr(U(ctx.api.ecIntegration)?.consumers).filter((x) => /NO_|NOT_/.test(x.state))) rows.push(`${esc(c.engine)}: ${lbl(c.state)}`);
  const known = U(ctx.api.pmKnowledge) || U(ctx.api.ecIntegration);
  return [ans(!known ? 'UNAVAILABLE' : rows.length ? 'DISCONNECTED' : 'NONE_REPORTED'), rows.length ? rows.slice(0, 10).join('<br>') : known ? 'No disconnected connection is reported.' : 'No integration report is published.', go('ux_registry', 'Engine registry')];
}
function blockers(ctx) {
  const rows = [];
  for (const x of arr(U(ctx.api.pmSummary)?.limitations)) rows.push(esc(x));
  const ver = U(ctx.api.fuVerify);
  const st = U(ctx.api.fuStatus);
  if (ver?.requirements && st?.counts) rows.push(`Independent conclusion needs ${fmtInt(ver.requirements.min_matched_for_conclusion)} matched opportunities and ${fmtInt(ver.requirements.min_prospective_weeks_validated)} prospective weeks; Fusion has ${fmtInt(st.counts.prospective ?? 0)} prospective decision(s).`);
  const ec = U(ctx.api.ecSummary);
  if (ec?.calibration?.status === 'INSUFFICIENT_EVIDENCE') rows.push(`Economics calibration: insufficient evidence (${fmtInt(ec.calibration.n)} samples).`);
  return [ans(rows.length ? 'BLOCKED_BY_EVIDENCE' : 'UNAVAILABLE'), rows.length ? rows.slice(0, 8).join('<br>') : 'No limitation report is published.', go('ec_verify', 'Verification')];
}
function whyTrade(ctx) {
  const dec = U(ctx.api.fuDecisions);
  const lev = U(ctx.api.fuLeverage);
  if (!dec) return [ans('UNAVAILABLE'), 'No decision list is published.', go('ux_decisions', 'Decision explorer')];
  const prim = arr(dec.items).filter((d) => d.role === 'PRIMARY');
  const by = {};
  for (const d of prim) { const k = d.action === 'TRADE' ? 'TRADE' : `NO_TRADE: ${d.reason || 'reason not published'}`; by[k] = (by[k] || 0) + 1; }
  const rej = lev?.rejections ? Object.entries(lev.rejections).map(([k, n]) => `${lbl(k)} ×${fmtInt(n)}`).join(', ') : '';
  return [ans('REPORTED'), `${Object.entries(by).map(([k, n]) => `${esc(k.replace(/_/g, ' ').toLowerCase())} ×${fmtInt(n)}`).join('; ') || 'no primary decisions'} (${fmtInt(prim.length)} listed primary decisions).${rej ? ` Leverage alternatives rejected: ${rej}.` : ''}`, go('ux_decisions', 'Decision explorer')];
}

function portfolioTable(ctx) {
  const ov = U(ctx.api.fuOverview);
  if (!ov) return empty('No portfolio data published', 'Fusion and Central portfolios appear here once published. Nothing is estimated.');
  const c = ov.central || {};
  const rows = [{ id: 'Existing Central Intelligence', role: 'CENTRAL', start: null, equity: null, realized: c.net_pnl, roi: c.roi, m: c }, ...arr(ov.portfolios).map((p) => ({ id: p.portfolio_id, role: p.role, start: p.initial_equity_usd, equity: p.equity_usd, realized: p.realized_usd, reserved: p.reserved_usd, roi: p.roi, m: p.metrics || {}, since: p.started }))];
  return `${warn('Each row is a separate simulated account with its own capital and period. They are listed side by side and never summed into a total balance.')}${table({
    id: 'ux-pf', rows, cols: [
      { key: 'id', label: 'Portfolio', fmt: (r) => `${esc(r.id)} ${lbl(r.role)}` }, { key: 'since', label: 'Started', fmt: (r) => when(r.since) },
      { key: 'start', label: 'Starting capital', num: true, fmt: (r) => (isNum(r.start) ? esc(usd(r.start)) : na(ABSENT.notPublished)) },
      { key: 'equity', label: 'Equity', num: true, fmt: (r) => (isNum(r.equity) ? esc(usd(r.equity)) : na(ABSENT.notPublished)), sort: (r) => r.equity },
      { key: 'realized', label: 'Realized net P&L', num: true, fmt: (r) => pnlSpan(r.realized), sort: (r) => r.realized },
      { key: 'unreal', label: 'Unrealized', num: true, fmt: () => na(ABSENT.notPublished, 'not published by the engine') },
      { key: 'roi', label: 'Net ROI', num: true, fmt: (r) => pc(r.roi), sort: (r) => r.roi }, { key: 'dd', label: 'Max drawdown', num: true, fmt: (r) => pc(r.m.max_drawdown), sort: (r) => r.m.max_drawdown },
      { key: 'hit', label: 'Win rate', num: true, fmt: (r) => pc(r.m.hit_rate, 1) }, { key: 'exp', label: 'Expectancy', num: true, fmt: (r) => (isNum(r.m.expectancy) ? pnlSpan(r.m.expectancy) : na(ABSENT.notPublished)) },
      { key: 'tr', label: 'Trades', num: true, fmt: (r) => cnt(r.m.trades ?? r.m.decisions) }, { key: 'lev', label: 'Leverage avg / max', num: true, fmt: (r) => (isNum(r.m.avg_leverage) ? esc(`${r.m.avg_leverage.toFixed(1)}× / ${r.m.max_leverage ?? NA}×`) : na(ABSENT.notPublished)) },
      { key: 'res', label: 'Margin reserved', num: true, fmt: (r) => (isNum(r.reserved) ? esc(usd(r.reserved)) : na(ABSENT.notPublished)) },
      { key: 'fees', label: 'Fees / funding', num: true, fmt: (r) => (isNum(r.m.fees_usd) ? esc(`${usd(r.m.fees_usd)} / ${isNum(r.m.funding_usd) ? usd(r.m.funding_usd) : NA}`) : na(ABSENT.notPublished)) }] })}`;
}

const FRESH_KEYS = [['Central / Research', 'summary'], ['Fusion', 'fuStatus'], ['Model Rehabilitation', 'rehabSummary'], ['Dynamic Weighting', 'wtSummary'], ['Risk & Capital', 'rkSummary'], ['Entry & Exit', 'exSummary'], ['Market Regime', 'rgSummary'],
  ['Leverage', 'lvSummary'], ['Decision Evaluation', 'deSummary'], ['Historical Replay', 'rpSummary'], ['Promotion', 'pmSummary'], ['Trade Economics', 'ecSummary']];

export function uxExecutive(ctx) {
  const Q = [['Is JEV currently operating?', operating], ['Is JEV profitable?', profitability], ['Is JEV improving?', improving], ['What has it learned?', learned], ['What mistakes is it repeating?', repeating],
    ['Which models contribute positively?', contributing], ['Which models are disconnected?', disconnected], ['What is preventing further improvement?', blockers], ['Why is JEV trading or abstaining?', whyTrade]];
  const rows = Q.map(([q, f]) => { const [a, e, l] = f(ctx); return { q, a, e, l }; });
  const pm = U(ctx.api.pmSummary);
  const ec = U(ctx.api.ecSummary);
  const lc = U(ctx.api.fuLearning);
  return `${banner()}
    <p class="rl-note">See how every part of JEV connects, and what is and is not confirmed: ${go('wf_workflow', 'Live Intelligence Workflow')}.</p>
    ${brainHome(ctx)}
    ${sec('Nine questions, answered only from published evidence', table({ id: 'ux-q', rows, cols: [{ key: 'q', label: 'Question' }, { key: 'a', label: 'Assessment', fmt: (r) => r.a, sort: () => '' }, { key: 'e', label: 'Evidence (source, sample size, period)', fmt: (r) => r.e, sort: () => '' }, { key: 'l', label: 'Details', fmt: (r) => r.l, sort: () => '' }] }),
    'An assessment is one of the engines’ own conclusions. "Not established" means no independent verification has met its frozen floors; it does not mean JEV is failing.')}
    ${sec('Paper portfolios', portfolioTable(ctx))}
    ${sec('Learning progress', tiles([
    tile('Active challengers (Fusion)', cnt(arr(lc?.candidates).length), lc ? 'bounded policy candidates' : 'not published', 'neutral'),
    tile('Promotion candidates', cnt(pm ? Object.values(pm.candidates_by_state || {}).reduce((a, b) => a + (isNum(b) ? b : 0), 0) : null), pm ? `mode ${humanize(String(pm.mode || '').toLowerCase())}` : 'not published', 'neutral'),
    tile('Economics challengers', cnt(ec?.challengers), ec ? `mode ${humanize(String(ec.mode || '').toLowerCase())}` : 'not published', 'neutral'),
    tile('Recent corrections', cnt(arr(U(ctx.api.fuCorrections)?.proposals).length), 'Fusion inbox proposals', 'neutral'),
    tile('Validated improvements', cnt(arr(U(ctx.api.pmImprovement)?.history).filter((h) => /VERIFIED/.test(String(h.verdict))).length), 'independently verified only', 'neutral'),
    tile('Rejected corrections', cnt(arr(U(ctx.api.fuCorrections)?.proposals).filter((p) => /REJECT/.test(String(p.state))).length), 'with recorded reasons', 'neutral')]))}
    ${sec('Data and engine health (publication freshness)', table({ id: 'ux-fresh', rows: FRESH_KEYS.map(([n, k]) => ({ n, k, r: ctx.api[k] })), cols: [{ key: 'n', label: 'Engine' }, { key: 's', label: 'Publication', fmt: (x) => pill(U(x.r) ? (isStale(x.r) ? 'Stale' : 'Fresh') : humanize(stateOf(x.r)), U(x.r) ? (isStale(x.r) ? 'warn' : 'active') : 'neutral') }, { key: 'f', label: 'Last published (UTC)', fmt: (x) => fresh(x.r) }] }))}`;
}

// ------------------------------------------------------------------ 2. decision explorer
const FIN = { PROFIT: ['Trade taken and profitable', 'Successful execution'], LOSS: ['Trade taken and unprofitable', 'Loss investigation'], AVOIDED_LOSS: ['Trade rejected and would have lost', 'Correct abstention'],
  MISSED_PROFIT: ['Trade rejected and would have profited', 'Missed opportunity'], BREAK_EVEN: ['Break-even', 'No material result'], UNRESOLVED: ['Outcome not yet resolvable', 'Awaiting evidence'] };

export function uxDecisions(ctx) {
  const g = gateAll(ctx, ['deSummary', 'deDecisions', 'fuDecisions'], 'The decision explorer');
  if (g) return `${banner()}${g}`;
  const sum = U(ctx.api.deSummary);
  const mat = sum?.outcome_matrix || {};
  const byFin = {};
  const byQual = {};
  for (const [k, n] of Object.entries(mat)) { const [f, q] = k.split('|'); byFin[f] = (byFin[f] || 0) + n; (byQual[f] ||= {})[q] = n; }
  const matrix = Object.entries(FIN).map(([f, [what, call]]) => ({ f, what, call, n: byFin[f], q: byQual[f] || {} }));
  const fu = new Map(arr(U(ctx.api.fuDecisions)?.items).map((d) => [`${d.portfolio}|${d.asset}|${Date.parse(d.target)}`, d]));
  const ex = new Map(arr(U(ctx.api.ecExpectedValue)?.rows).map((r) => [`${r.asset}|${r.target_ms}`, r]));
  const rows = arr(U(ctx.api.deDecisions)?.items).map((r) => {
    const f = fu.get(`${r.portfolio_id}|${r.asset}|${r.target_ms}`);
    const e = ex.get(`${r.asset}|${r.target_ms}`)?.incumbent;
    return { ...r, f, e };
  });
  return `${banner()}
    ${sec('Outcome matrix (financial result)', table({ id: 'ux-mx', rows: matrix, cols: [{ key: 'what', label: 'Decision and outcome' }, { key: 'call', label: 'Meaning', fmt: (r) => pill(r.call, /Successful|Correct/.test(r.call) ? 'active' : /Loss|Missed/.test(r.call) ? 'warn' : 'neutral') }, { key: 'n', label: 'Reviewed decisions', num: true, fmt: (r) => cnt(r.n) },
      { key: 'q', label: 'Decision quality (separate judgement)', fmt: (r) => (Object.keys(r.q).length ? Object.entries(r.q).map(([q, n]) => `${lbl(q)} ×${fmtInt(n)}`).join('<br>') : na(ABSENT.notPublished)) }] }),
    'Decision quality is judged on what was knowable at the time and is shown separately from the financial result: a profitable trade can still be a poor decision, and a loss can be a justified one.')}
    ${sec('Reviewed decisions', table({ id: 'ux-dec', rows, emptyText: 'No reviewed decisions published.', cols: [
      { key: 'asset', label: 'Asset' }, { key: 'target_ms', label: 'Forecast bar (UTC)', fmt: (r) => when(r.target_ms), sort: (r) => r.target_ms },
      { key: 'source_engine', label: 'Portfolio', fmt: (r) => `${esc(r.portfolio_id)}` },
      { key: 'action', label: 'Decision', fmt: (r) => `${lbl(r.action)}${r.action === 'TRADE' ? ` ${r.side > 0 ? 'long' : 'short'} ${esc(r.leverage ?? NA)}× / ${isNum(r.margin_usd) ? esc(usd(r.margin_usd, 0)) : NA}` : ''}` },
      { key: 'p', label: 'Fused probability', num: true, fmt: (r) => (r.f ? pc(r.f.p_fused, 1) : na(ABSENT.notPublished)), sort: (r) => r.f?.p_fused },
      { key: 'regime', label: 'Regime', fmt: (r) => (r.regime ? lbl(r.regime) : na(ABSENT.notPublished)) },
      { key: 'gross', label: 'Gross edge', num: true, fmt: (r) => (r.e ? pc(r.e.gross, 3) : na(ABSENT.notPublished, 'economics publication has no matching opportunity')) },
      { key: 'cost', label: 'Est. cost', num: true, fmt: (r) => (r.e ? pc(r.e.cost_used, 3) : na(ABSENT.notPublished)) }, { key: 'net', label: 'Expected net', num: true, fmt: (r) => (r.e ? pc(r.e.ev_unit, 3) : na(ABSENT.notPublished)), sort: (r) => r.e?.ev_unit },
      { key: 'be', label: 'Break-even probability', num: true, fmt: (r) => (r.e ? pc(r.e.break_even_p, 2) : na(ABSENT.notPublished)) },
      { key: 'reason', label: 'Why', fmt: (r) => (r.reason || r.first_reason ? lbl(r.reason || r.first_reason) : na(ABSENT.notPublished)) },
      { key: 'fin', label: 'Outcome', fmt: (r) => (r.financial_outcome ? lbl(r.financial_outcome) : na(ABSENT.awaiting)) }, { key: 'alt', label: 'Counterfactual', fmt: (r) => (r.alt_outcome ? lbl(r.alt_outcome) : na(ABSENT.notApplicable)) },
      { key: 'q', label: 'Decision quality', fmt: (r) => (r.quality ? pill(humanize(String(r.quality).toLowerCase().replace(/_/g, ' ')), /QUESTION|POOR/.test(r.quality) ? 'warn' : 'neutral') : na(ABSENT.awaiting)) },
      { key: 'ld', label: 'Learning', fmt: (r) => (r.learning_disposition ? lbl(r.learning_disposition) : na(ABSENT.notPublished)) }] }),
    `Fields come from three publications joined on portfolio, asset and forecast bar: Decision Evaluation (outcome, quality), Fusion (probability) and Trade Economics (gross, cost, break-even). A blank means that publication has no matching record. Full stage-by-stage and leverage-alternative drill-down is on the Fusion decision page.`)}
    <div class="rl-note">${go('fu_decisions', 'Open Fusion decision drill-down')} · ${go('ec_ev', 'Expected value explorer')} · ${go('de_abstention', 'Abstention intelligence')}</div>`;
}

// ------------------------------------------------------------------ 3. learning lifecycle
const STAGES = [['Decision', (c) => U(c.api.fuStatus)?.counts?.decisions, 'fuStatus'], ['Outcome (settled)', (c) => U(c.api.fuStatus)?.counts?.settled, 'fuStatus'],
  ['Mistake identification', (c) => { const n = arr(U(c.api.dePatterns)?.items).length + arr(U(c.api.fuMistakes)?.patterns).length + arr(U(c.api.ecMistakes)?.patterns).length; return U(c.api.dePatterns) || U(c.api.fuMistakes) || U(c.api.ecMistakes) ? n : null; }, 'dePatterns'],
  ['Root-cause analysis', (c) => (U(c.api.deQuestions) ? arr(U(c.api.deQuestions).items || U(c.api.deQuestions).questions).length : null), 'deQuestions'],
  ['Correction proposal', (c) => (U(c.api.fuCorrections) ? arr(U(c.api.fuCorrections).proposals).length + arr(U(c.api.ecChallengers)?.challengers).length : null), 'fuCorrections'],
  ['Historical testing', (c) => (U(c.api.rpExperiments) ? arr(U(c.api.rpExperiments).experiments).length : null), 'rpExperiments'],
  ['Walk-forward / shadow testing', (c) => (U(c.api.fuLearning) ? arr(U(c.api.fuLearning).candidates).length : null), 'fuLearning'],
  ['Independent validation', (c) => (U(c.api.pmSummary) ? arr(U(c.api.pmEvidence)?.findings).length : null), 'pmEvidence'],
  ['Promotion', (c) => (U(c.api.pmChampions) ? arr(U(c.api.pmChampions).bundles).length : null), 'pmChampions'],
  ['Post-promotion monitoring', (c) => (U(c.api.pmRollbacks) ? arr(U(c.api.pmRollbacks).checks).length : null), 'pmRollbacks'],
  ['Rollback', (c) => (U(c.api.pmRollbacks) ? arr(U(c.api.pmRollbacks).requests).length : null), 'pmRollbacks']];

export function uxLifecycle(ctx) {
  const stages = STAGES.map(([name, f, key]) => ({ name, n: f(ctx), key }));
  const links = [];
  for (const p of arr(U(ctx.api.pmKnowledge)?.producers)) links.push({ from: p.name || p.producer, to: 'Promotion controller', state: p.connection, note: arr(p.blockers).join('; ') || (p.destination || '') });
  for (const c of arr(U(ctx.api.ecIntegration)?.consumers)) links.push({ from: 'Trade Economics', to: c.engine, state: c.state, note: c.note });
  const ev = arr(U(ctx.api.deEvolution)?.stages);
  const props = arr(U(ctx.api.fuCorrections)?.proposals);
  const cands = arr(U(ctx.api.pmCandidates)?.candidates);
  const chal = arr(U(ctx.api.ecChallengers)?.challengers);
  const insp = [
    ...props.map((p) => ({ src: 'Fusion proposal', id: p.proposal_id, state: p.state, change: Object.entries(p.changes || {}).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(' → ') : v}`).join(', '), reason: p.reason || p.rejection || '' })),
    ...cands.map((c) => ({ src: 'Promotion candidate', id: c.candidate_id, state: c.state, change: Object.entries(c.changes || {}).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(' → ') : v}`).join(', '), reason: arr(c.failures).map((f) => f.classification).join(', ') || (c.gate?.verdict || ''), eligible: c.gate?.verdict })),
    ...chal.map((c) => ({ src: 'Economics challenger', id: c.challenger_id, state: c.state, change: Object.entries(c.spec?.changes || {}).map(([k, v]) => `${k}: ${v.join(' → ')}`).join(', '), reason: arr(c.events).slice(-1)[0]?.reason || '', attempts: arr(c.experiments).length })),
  ];
  return `${banner()}${gateAll(ctx, ['fuStatus', 'pmSummary', 'ecSummary', 'dePatterns'], 'The learning lifecycle')}
    ${sec('The lifecycle with actual counts', table({ id: 'ux-lc', rows: stages, cols: [{ key: 'name', label: 'Stage' }, { key: 'n', label: 'Recorded items', num: true, fmt: (r) => cnt(r.n) }, { key: 'k', label: 'Source', fmt: (r) => (isNum(r.n) ? esc(r.key) : na(ABSENT.notPublished, 'the source publication is unavailable')) }] }),
    'A count is the number of records an engine published at that stage. A stage is not "complete" because an engine for it exists, and a count of zero is shown as zero only when the engine actually published zero.')}
    ${ev.length ? sec('Decision Evaluation validation stages', table({ id: 'ux-ev', rows: ev, cols: [{ key: 'stage', label: 'Stage', fmt: (r) => lbl(r.stage) }, { key: 'count', label: 'Count', num: true, fmt: (r) => cnt(r.count) }] })) : ''}
    ${sec('Connections between stages (what is and is not automated)', table({ id: 'ux-links', rows: links, emptyText: 'No connection report is published.', cols: [{ key: 'from', label: 'From' }, { key: 'to', label: 'To' }, { key: 'state', label: 'State', fmt: (r) => ans(r.state) }, { key: 'note', label: 'Detail', fmt: (r) => txt(r.note) }] }),
    'DISCONNECTED and NO_ states mean no automated path exists today. An engine being implemented does not imply it feeds the next stage.')}
    ${sec('Corrections', table({ id: 'ux-corr', rows: insp, emptyText: 'No correction has been proposed.', cols: [{ key: 'src', label: 'Origin' }, { key: 'id', label: 'Correction' }, { key: 'state', label: 'Current status', fmt: (r) => ans(r.state || 'UNKNOWN') },
      { key: 'change', label: 'Previous → proposed', fmt: (r) => txt(r.change) }, { key: 'reason', label: 'Rejection / failure reason', fmt: (r) => txt(r.reason) }, { key: 'eligible', label: 'Promotion eligibility', fmt: (r) => (r.eligible ? lbl(r.eligible) : na(ABSENT.notApplicable)) },
      { key: 'attempts', label: 'Experiments', num: true, fmt: (r) => (isNum(r.attempts) ? cnt(r.attempts) : na(ABSENT.notApplicable)) }] }))}
    <div class="rl-note">${go('pm_pipeline', 'Candidate pipeline')} · ${go('de_learning', 'Autonomous learning')} · ${go('fu_learning', 'Fusion learning')} · ${go('ec_challengers', 'Economics challengers')}</div>`;
}

// ------------------------------------------------------------------ 4. engine registry
const ENGINES = [
  ['Central Intelligence', 'central', 'The original paper-trading intelligence and benchmark.', 'central', 'ACTIVE_BASELINE', null],
  ['Model Rehabilitation', 'rehabSummary', 'Diagnoses and rehabilitates weak ML models in shadow.', 'rehabilitation', null, 'rehab_overview'],
  ['Dynamic Model Weighting', 'wtSummary', 'Learns how much to trust each model per decision (shadow).', 'weighting', null, 'wt_overview'],
  ['Risk & Capital Intelligence', 'rkSummary', 'Capital, leverage and exposure policy evaluation (shadow).', 'risk', null, 'rk_overview'],
  ['Entry & Exit Intelligence', 'exSummary', 'Entry timing and exit policy simulation (shadow).', 'execution', null, 'ex_overview'],
  ['Market Regime Intelligence', 'rgSummary', 'Shared market-condition classification (shadow).', 'regime', null, 'mr_overview'],
  ['Central Decision Fusion', 'fuStatus', 'Unified autonomous paper trading agent with its own portfolios.', 'fusion', 'ACTIVE_PAPER', 'fu_overview'],
  ['Leverage & Margin Intelligence', 'lvSummary', 'Explores leverage and margin alternatives on every opportunity.', 'leverage', null, 'lv_overview'],
  ['Decision Evaluation', 'deSummary', 'Judges decisions and abstentions; proposes corrections.', null, null, 'de_overview'],
  ['Historical Replay', 'rpSummary', 'Historical research only; never prospective evidence.', null, 'RESEARCH_ONLY', 'rp_overview'],
  ['Promotion controller', 'pmSummary', 'Knowledge transfer, promotion and rollback.', null, 'OBSERVE_ONLY', 'pm_overview'],
  ['Trade Economics', 'ecSummary', 'Calibrated expected value, costs and abstention economics.', null, 'OBSERVE_ONLY', 'ec_overview'],
];
function engineStatus(ctx, [, key, , , fixed]) {
  const r = ctx.api[key];
  const d = U(r);
  if (!d) return stateOf(r) === 'disabled' ? 'NOT_DEPLOYED' : stateOf(r) === 'degraded' ? 'DEGRADED' : stateOf(r) === 'invalid' ? 'FAILED' : stateOf(r) === 'loading' ? 'AWAITING_DATA' : 'NOT_DEPLOYED';
  if (isStale(r)) return 'DEGRADED';
  const mode = String(d.mode || d.operating_mode || d.state || '');
  if (/OBSERVE_ONLY/.test(mode)) return 'OBSERVE_ONLY';
  if (/HISTORICAL_RESEARCH/.test(mode)) return 'RESEARCH_ONLY';
  if (fixed === 'ACTIVE_BASELINE' || fixed === 'ACTIVE_PAPER') return 'ACTIVE';
  return fixed || 'SHADOW_ONLY';
}
export function uxRegistry(ctx) {
  const pk = new Map(arr(U(ctx.api.pmKnowledge)?.producers).map((p) => [String(p.producer), p]));
  const used = U(ctx.api.fuContrib)?.engines || {};
  const usedKey = { 'Market Regime Intelligence': 'regime', 'Model Rehabilitation': 'rehabilitation', 'Dynamic Model Weighting': 'weighting', 'Risk & Capital Intelligence': 'risk', 'Entry & Exit Intelligence': 'execution' };
  const rows = ENGINES.map((e) => {
    const st = engineStatus(ctx, e);
    const r = ctx.api[e[1]];
    const u = used[usedKey[e[0]]];
    const prod = pk.get(e[3]);
    return { name: e[0], purpose: e[2], status: st, page: e[5], fresh: r, influence: u ? `${fmtInt(u.used)} of ${fmtInt(u.decisions)} Fusion decisions` : null, link: prod?.connection };
  });
  const present = rows.filter((r) => r.status !== 'NOT_DEPLOYED').length;
  return `${banner()}
    ${sec('Engine registry', table({ id: 'ux-reg', rows, cols: [{ key: 'name', label: 'Engine', fmt: (r) => (r.page ? go(r.page, r.name) : esc(r.name)) }, { key: 'purpose', label: 'Purpose' }, { key: 'status', label: 'Status', fmt: (r) => ans(r.status) },
      { key: 'last', label: 'Last published (UTC)', fmt: (r) => fresh(r.fresh) }, { key: 'infl', label: 'Used in Fusion decisions', num: true, fmt: (r) => (r.influence ? esc(r.influence) : na(ABSENT.notPublished)) },
      { key: 'link', label: 'Link to promotion', fmt: (r) => (r.link ? ans(r.link) : na(ABSENT.notApplicable)) }, { key: 'next', label: 'Next expected run', fmt: () => na(ABSENT.unavailable, 'no engine publishes its schedule') }] }),
    `${fmtInt(present)} of ${fmtInt(rows.length)} engines are publishing to this server. NOT_DEPLOYED means no publication is available, which cannot distinguish "never installed" from "installed but not publishing".`)}
    ${sec('Statuses', `<div class="rl-chips">${['ACTIVE', 'SHADOW_ONLY', 'OBSERVE_ONLY', 'RESEARCH_ONLY', 'AWAITING_DATA', 'INSUFFICIENT_EVIDENCE', 'DISCONNECTED', 'DEGRADED', 'FAILED', 'NOT_DEPLOYED'].map((s) => ans(s)).join(' ')}</div>`,
    'Per-model versions, forecast accuracy over time and training status are on the analytical and ML pages; they are not duplicated here.')}
    <div class="rl-note">${go('analytical', 'Analytical model registry')} · ${go('mlengine', 'ML engine')} · ${go('intel_overview', 'Intelligence engines')}</div>`;
}

// ------------------------------------------------------------------ 5. historical campaign
export function uxCampaign(ctx) {
  const hc = U(ctx.api.hcSummary);
  const rp = U(ctx.api.rpSummary);
  const cov = U(ctx.api.rpCoverage);
  const exps = arr(U(ctx.api.rpExperiments)?.experiments);
  const par = U(ctx.api.rpParity);
  const batches = arr(U(ctx.api.hcBatches)?.batches);
  const ho = U(ctx.api.hcHoldout);
  const acc = U(ctx.api.hcAccuracy);
  const p = progressOf(hc);
  const lastDone = [...batches].filter((b) => String(b.status).toUpperCase() === 'COMPLETE' && isNum(b.to)).sort((a, b) => b.to - a.to)[0];
  const latestMs = isNum(hc?.latest_batch_ms) ? hc.latest_batch_ms : lastDone?.to;
  const day = (v) => (v ? esc(String(v).slice(0, 10)) : na(ABSENT.notPublished));
  const dayMs = (v) => (isNum(v) ? esc(new Date(v).toISOString().slice(0, 10)) : na(ABSENT.notPublished));
  const holdoutFrom = ho?.holdout_from ?? hc?.holdout_from;
  const campaign = hc ? `${tiles([
    tile('Batches complete', cnt(p.done), `of ${p.total !== null ? fmtInt(p.total) : NA} planned`, 'neutral'),
    tile('Pending', cnt(p.pending), p.pending === null ? 'needs both totals to be published' : 'planned minus complete', 'neutral'),
    tile('Completion', p.pct === null ? na(ABSENT.unavailable) : esc(`${p.pct.toFixed(1)}%`), 'of planned batches', 'neutral'),
    tile('Failed attempts', cnt(p.failed), p.failed === null ? 'not reported by the exporter' : 'recorded job attempts', 'neutral'),
    tile('Deferred attempts', cnt(p.deferred), p.deferred === null ? 'not reported by the exporter' : 'recorded job attempts', 'neutral'),
    tile('Failed + deferred', cnt(p.failedOrDeferred), p.failedOrDeferred === null ? 'incomplete: one or both counts are not published' : 'sum of the two published counts', 'neutral'),
    tile('Latest completed period ends', dayMs(latestMs), 'end of the newest completed batch', 'neutral'),
    tile('Estimated completion', hc.eta_utc ? esc(utc(hc.eta_utc)) : na(ABSENT.notPublished), hc.eta_utc ? 'estimate published by the campaign' : 'no estimate is published and none is invented', 'neutral'),
    tile('Protected holdout starts', day(holdoutFrom), 'never used to train or tune', 'neutral')])}
    <div class="rl-note">Exporter published ${fresh(ctx.api.hcSummary)}${isStale(ctx.api.hcSummary) ? ' — <strong>stale</strong>' : ''}. A healthy exporter does not prove the campaign is moving: it reports recorded progress, and this publication carries no last-job-attempt time, so a stalled campaign would show here as an unchanged completed count, not as a warning. ${hc.progress_source ? `Progress source: ${esc(hc.progress_source)}.` : ''} Evidence class: ${hc.evidence ? lbl(hc.evidence) : na(ABSENT.notPublished)}.</div>
    ${ho ? `<div class="rl-note">Historical evaluation window: ${day(ho.evaluation_from)} to ${dayMs(ho.evaluation_stop_exclusive_ms)} (exclusive); training from ${day(ho.training_from)}; embargo ${cnt(ho.embargo_bars)} bars; ${esc(ho.scope || '')}</div>` : ''}${table({
    id: 'ux-bt', rows: batches, emptyText: 'No batch list published.', cols: [{ key: 'batch', label: 'Batch' }, { key: 'status', label: 'Status', fmt: (r) => ans(r.status) }, { key: 'from', label: 'From', fmt: (r) => when(r.from) }, { key: 'to', label: 'To', fmt: (r) => when(r.to) }] })}`
    : empty('The historical campaign is not publishing to this dashboard', `The campaign exporter has not published (${stateOf(ctx.api.hcSummary)}). Batch progress, protected holdout dates, weekly Brier comparisons and the completion estimate are therefore unavailable, not zero. See docs/HISTORICAL_CAMPAIGN_EXPORT_CONTRACT.md.`);
  const A = acc ? summarizeAccuracy(acc.rows) : null;
  const verdictCell = (d) => { const v = verdictOf(d); return v === 'unavailable' ? na(ABSENT.insufficient) : pill(humanize(v), v === 'improved' ? 'active' : v === 'deteriorated' ? 'bad' : 'neutral'); };
  const sgn = (d) => (isNum(d) ? esc(`${d > 0 ? '+' : ''}${d.toFixed(4)}`) : na(ABSENT.insufficient));
  const b4 = (v) => (isNum(v) ? esc(v.toFixed(4)) : na(ABSENT.insufficient));
  const scopeRows = A ? [A.all, ...A.perAsset] : [];
  const accuracy = A ? `${table({ id: 'ux-brier-sum', rows: scopeRows, emptyText: 'No usable accuracy rows.', cols: [{ key: 'label', label: 'Scope' }, { key: 'weeks', label: 'Weeks', num: true, fmt: (r) => cnt(r.weeks) }, { key: 'matched', label: 'Matched forecasts', num: true, fmt: (r) => cnt(r.matched) },
      { key: 'o', label: 'Original Brier', num: true, fmt: (r) => b4(r.original) }, { key: 'c', label: 'Corrected Brier', num: true, fmt: (r) => b4(r.corrected) }, { key: 'd', label: 'Paired difference', num: true, fmt: (r) => sgn(r.diff) },
      { key: 'i', label: 'Weeks improved', num: true, fmt: (r) => (r.weeks ? esc(`${r.improved} of ${r.weeks} (${((r.improved / r.weeks) * 100).toFixed(0)}%)`) : na(ABSENT.insufficient)) },
      { key: 'x', label: 'Weeks deteriorated', num: true, fmt: (r) => (r.weeks ? esc(`${r.deteriorated} of ${r.weeks} (${((r.deteriorated / r.weeks) * 100).toFixed(0)}%)`) : na(ABSENT.insufficient)) }, { key: 'v', label: 'Result', fmt: (r) => verdictCell(r.diff) }] })}
    ${table({ id: 'ux-brier', rows: A.rows, emptyText: 'No weekly rows.', cols: [{ key: 'week', label: 'Week', fmt: (r) => when(r.week_start_ms) }, { key: 'asset', label: 'Asset' }, { key: 'n', label: 'Forecasts', num: true, fmt: (r) => cnt(r.n) }, { key: 'o', label: 'Original Brier', num: true, fmt: (r) => b4(r.brier_original) }, { key: 'c', label: 'Corrected Brier', num: true, fmt: (r) => b4(r.brier_corrected) },
      { key: 'd', label: 'Difference', num: true, fmt: (r) => sgn(r.brier_corrected - r.brier_original), sort: (r) => r.brier_corrected - r.brier_original }, { key: 'v', label: 'Result', fmt: (r) => verdictCell(r.brier_corrected - r.brier_original) }] })}`
    : empty('Weekly Brier comparison is not published', `The campaign exporter has not published accuracy rows (${stateOf(ctx.api.hcAccuracy)}).`);
  const capRows = [];
  for (const [asset, months] of Object.entries(cov?.capability_matrix || {})) {
    const m = Object.values(months);
    capRows.push({ asset, months: m.length, l1: m.filter((x) => x.level === 'LEVEL_1_CANDLE').length, l3: m.filter((x) => x.level === 'LEVEL_3_EXECUTION').length, books: sumKnown(m, 'books'), marks: sumKnown(m, 'marks'), funding: sumKnown(m, 'funding') });
  }
  return `${banner()}
    <div class="rl-warnbox rl-sealed" role="note"><strong>Evidence classes are never mixed.</strong> Historical reconstruction, candle estimates (Level 1), execution-grade simulation (Level 3), prospective shadow evidence and validated improvement are separate. Overlapping hypothetical trades are never portfolio returns, and historical replay never creates prospective weeks.</div>
    ${sec('Campaign progress (read-only publication from the campaign)', campaign)}
    ${sec('Historical coverage by asset', table({ id: 'ux-cov', rows: capRows, emptyText: 'No coverage published by the replay engine.', cols: [{ key: 'asset', label: 'Asset' }, { key: 'months', label: 'Months with data', num: true, fmt: (r) => cnt(r.months) }, { key: 'l1', label: 'Candle-only months', num: true, fmt: (r) => cnt(r.l1) },
      { key: 'l3', label: 'Execution-grade months', num: true, fmt: (r) => cnt(r.l3) }, { key: 'books', label: 'Book snapshots', num: true, fmt: (r) => cnt(r.books) }, { key: 'marks', label: 'Mark prices', num: true, fmt: (r) => cnt(r.marks) }, { key: 'funding', label: 'Funding records', num: true, fmt: (r) => cnt(r.funding) }] }),
    cov ? `${cntTxt(cov.totals?.missing)} missing, ${cntTxt(cov.totals?.unrecoverable_gaps)} unrecoverable gap(s), ${cntTxt(cov.totals?.conflicts)} conflict(s).` : '')}
    ${sec('Replay experiments (each a separate simulated run)', table({ id: 'ux-exp', rows: exps, emptyText: 'No replay experiment published.', cols: [{ key: 'experiment_id', label: 'Experiment' }, { key: 'kind', label: 'Kind', fmt: (r) => lbl(r.kind) }, { key: 'decisions', label: 'Decisions', num: true, fmt: (r) => cnt(r.decisions) },
      { key: 'ev', label: 'Evidence levels', fmt: (r) => arr(r.outcomes).map((o) => `${lbl(o.evidence_level)} n=${fmtInt(o.n)}`).join('<br>') || na(ABSENT.notPublished) }, { key: 'inv', label: 'Valid', fmt: (r) => (r.invalidated ? pill('Invalidated', 'bad') : pill('Valid', 'active')) }] }))}
    ${sec('Historical-to-live parity', par ? table({ id: 'ux-par', rows: arr(par.latest_gates), cols: [{ key: 'gate', label: 'Gate', fmt: (r) => lbl(r.gate) }, { key: 'status', label: 'Status', fmt: (r) => ans(r.status) }, { key: 'comparable', label: 'Comparable cases', num: true, fmt: (r) => cnt(r.comparable) }] }) : empty('No parity report published'), par?.note || '')}
    ${sec('Original versus corrected forecast accuracy (Brier score)', accuracy, 'Brier score measures probability accuracy and lower is better, so a negative paired difference (corrected minus original) is an improvement and a positive one is a deterioration. Combined figures weight each week by its matched forecasts. These are historical reconstructions only: a better Brier score does not show that trading would have been more profitable, and no historical profit figures are published by the campaign.' + (A && A.excluded ? ` ${A.excluded} row(s) with missing values were excluded.` : '') + (acc?.pilot_excluded ? ' The first (pilot) week is excluded by the campaign.' : ''))}
    ${rp ? '' : warn('The replay engine is not publishing; every historical figure above is unavailable.')}
    <div class="rl-note">${go('rp_overview', 'Replay overview')} · ${go('rp_verify', 'Independent verification')} · ${go('rp_health', 'Replay health')}</div>`;
}

// ------------------------------------------------------------------ 6. data and infrastructure health
export function uxHealth(ctx) {
  const cov = U(ctx.api.rpCoverage);
  const fh = U(ctx.api.fuHealth);
  const lc = U(ctx.api.lvCoverage);
  const unavailable = [['Mark price coverage (live)', 'No live mark-price coverage report is published.'], ['Funding coverage (live)', 'No live funding coverage report is published.'], ['Order-book coverage (live)', 'No live order-book coverage report is published.'],
    ['Settlement queues', fh ? '' : 'Fusion health is not published.'], ['Collector freshness', 'Collector telemetry is on the Collectors & Workers page when the research service publishes it.'], ['Track A integrity', 'Shown on the Independent Verification page; this page does not read Track A.']];
  return `${banner()}
    ${sec('Publication freshness per engine', table({ id: 'ux-hf', rows: FRESH_KEYS.map(([n, k]) => ({ n, r: ctx.api[k] })), cols: [{ key: 'n', label: 'Engine' }, { key: 's', label: 'State', fmt: (x) => pill(U(x.r) ? (isStale(x.r) ? 'Stale' : 'Fresh') : humanize(stateOf(x.r)), U(x.r) ? (isStale(x.r) ? 'warn' : 'active') : 'bad') }, { key: 'f', label: 'Last published (UTC)', fmt: (x) => fresh(x.r) }] }))}
    ${sec('Historical data coverage (replay engine)', cov ? tiles([tile('Missing records', cnt(cov.totals?.missing), 'in the canonical stores', 'neutral'), tile('Unrecoverable gaps', cnt(cov.totals?.unrecoverable_gaps), 'cannot be reconstructed', cov.totals?.unrecoverable_gaps ? 'warn' : 'neutral'), tile('Conflicts', cnt(cov.totals?.conflicts), 'between sources', 'neutral')]) : empty('No coverage report published'))}
    ${sec('Fusion inputs and settlement', fh ? `${tiles([tile('Unresolved incidents', cnt(fh.unresolved_incidents), 'infrastructure, kept apart from decision mistakes', 'neutral')])}${table({ id: 'ux-fin', rows: Object.entries(fh.status?.inputs || {}).map(([k, v]) => ({ k, ...v })), emptyText: 'No input status published.', cols: [{ key: 'k', label: 'Input', fmt: (r) => lbl(r.k) }, { key: 'status', label: 'Status', fmt: (r) => ans(r.status) }, { key: 'read_at', label: 'Read at', fmt: (r) => when(r.read_at) }] })}` : empty('Fusion health is not published'))}
    ${sec('Leverage evidence coverage', lc ? `<div class="rl-note">Leverage coverage is published; see ${go('lv_coverage', 'Leverage coverage')} for scenario counts (scenarios are never independent observations).</div>` : empty('No leverage coverage published'))}
    ${sec('Telemetry that does not exist', table({ id: 'ux-un', rows: unavailable.filter((u) => u[1]).map(([a, b]) => ({ a, b })), cols: [{ key: 'a', label: 'Item' }, { key: 'b', label: 'Why it is unavailable', fmt: (r) => `${na(ABSENT.unavailable)} ${esc(r.b)}` }] }), 'Unavailable information is shown as such; no value is inferred.')}
    <div class="rl-note">${go('coverage', 'Data coverage')} · ${go('workers', 'Collectors & workers')} · ${go('verify', 'Independent verification')} · ${go('resources', 'Research resources')}</div>`;
}

// ------------------------------------------------------------------ paper trading: shadow-engine views
const SHADOW = {
  risk: { label: 'Risk Intelligence', key: 'rkPortfolios', list: (d) => arr(d.policies), why: 'Risk policies re-evaluate Central’s opportunities with different sizing and leverage. They are shadow policy evaluations, not an independent trading account.' },
  execution: { label: 'Entry & Exit Intelligence', key: 'exPolicies', list: (d) => arr(d.policies), why: 'Entry and exit policies are simulated on Central’s decisions. They are shadow evaluations, not an independent trading account.' },
  economics: { label: 'Trade Economics', key: 'ecActions', list: (d) => arr(d.rows), why: 'Trade Economics scores what it would prefer for each decision. These are hypothetical recommendations; nothing is executed and there is no ledger.' },
};
export const SHADOW_VIEWS = new Set(Object.keys(SHADOW));
export function ptShadow(ctx, view) {
  const s = SHADOW[view];
  const resp = ctx.api[s.key];
  const d = U(resp);
  const head = `<div class="rl-warnbox rl-sealed" role="note"><strong>HYPOTHETICAL — NOT EXECUTED PAPER POSITIONS.</strong> ${esc(s.why)} Compare with executed paper trades under Decision Fusion and Existing Central.</div>`;
  if (!d) return `${head}${empty(`${s.label} has not published`, resp?.message || 'Nothing is estimated in its place.')}`;
  const rows = s.list(d);
  if (view === 'economics') {
    const trade = rows.filter((r) => r.best?.action && r.best.action !== 'NO_TRADE').length;
    return `${head}${tiles([tile('Decisions scored', cnt(rows.length), 'joint action evaluation', 'neutral'), tile('Preferred a trade', cnt(trade), 'of those scored', 'neutral'), tile('Preferred no trade', cnt(rows.length - trade), 'including every rejected opportunity with non-positive expected value', 'neutral')])}<div class="rl-note">${go('ec_ev', 'Open the economics explorer')}</div>`;
  }
  return `${head}${table({ id: `ux-pt-${view}`, rows, emptyText: 'No policy published.', cols: [{ key: 'policy_id', label: 'Policy' }, { key: 'role', label: 'Role', fmt: (r) => lbl(r.role) }, { key: 'kind', label: 'Kind', fmt: (r) => lbl(r.kind) },
    { key: 'decisions', label: 'Decisions', num: true, fmt: (r) => cnt(r.decisions) }, { key: 'trades', label: 'Simulated trades', num: true, fmt: (r) => cnt(r.trades ?? r.resolved) }, { key: 'prospective', label: 'Prospective', num: true, fmt: (r) => cnt(r.prospective_decisions ?? r.prospective) },
    { key: 'evidence_label', label: 'Evidence', fmt: (r) => (r.evidence_label ? lbl(r.evidence_label) : na(ABSENT.notPublished)) }, { key: 'verdict', label: 'Verdict', fmt: (r) => (r.verdict ? ans(r.verdict) : na(ABSENT.notPublished)) }] })}
    <div class="rl-note">${go(view === 'risk' ? 'rk_overview' : 'ex_overview', 'Open the engine pages')}</div>`;
}
