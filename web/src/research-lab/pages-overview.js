// Executive Overview: six sections that answer "what is JEV doing right now, and what should I look at?". Aggregation of existing publications only.
// Nothing is estimated. A missing figure is "Not published", a zero is shown only when the publication reports zero.
import { esc, na, ABSENT, tile, tiles, sec, note, warn, pill, table, usd, utc } from './ui-kit.js';
import { fmtInt, humanize, isNum } from './format.js';
import { deriveArchitecture } from './architecture.js';
import { wfState, execView } from './pages-workflow.js';
import { decisionLineage } from './pages-lifecycle.js';
import { uxExecutive } from './pages-unified.js';

const U = (r) => (r && r.state === 'ok' && !r.__error && r.data && typeof r.data === 'object' ? r.data : null);
const arr = (v) => (Array.isArray(v) ? v : []);
const obj = (v) => (v && typeof v === 'object' && !Array.isArray(v) ? v : {});
const go = (page, label) => `<a href="#" data-rl-go="${esc(page)}">${esc(label)}</a>`;
const NP = na(ABSENT.notPublished);
const n0 = (v) => (isNum(v) ? fmtInt(v) : 'Not published');
const pc = (v) => (isNum(v) ? `${(v * 100).toFixed(2)}%` : 'Not published');
const money = (v) => (isNum(v) ? usd(v) : 'Not published');
const ageOf = (iso) => { const t = Date.parse(iso || ''); if (!Number.isFinite(t)) return null; const m = Math.max(0, Math.round((Date.now() - t) / 60000)); return m < 90 ? `${m} min ago` : m < 2880 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`; };

// ---- A. system operational status
function sectionA(ctx, arch) {
  const m = arch.summary; const st = U(ctx.api.fuStatus);
  const stamps = Object.values(ctx.api).map((r) => U(r)?.generated_at || r?.freshness?.generated_at).filter(Boolean).sort();
  const last = stamps.pop();
  const disabled = [];
  if (U(ctx.api.fuCorrections)?.promotion_authorised === false) disabled.push('Automatic promotion is not authorised');
  if (U(ctx.api.cbReasoning)?.has_run === false) disabled.push('No reasoning model has run');
  const shadow = arch.connections.filter((c) => c.conn.status === 'SHADOW_ONLY').map((c) => c.label);
  const crit = arch.components.filter((c) => ['FAILED', 'DEGRADED'].includes(c.running.status)).map((c) => `${c.name}: ${humanize(c.running.status.toLowerCase())}`);
  return `${tiles([
    tile('Components publishing', `${n0(m.publishing)} of ${n0(m.components)}`, 'a fresh publication; not proof a run is in progress', m.publishing ? 'good' : 'neutral'),
    tile('Degraded by application health', n0(m.degraded), 'a successful timer does not make an application healthy', m.degraded ? 'warn' : 'neutral'),
    tile('Stale or unread publications', n0(m.stale + m.unknown), `of ${m.components}; unread is unknown, not healthy`, m.stale ? 'warn' : 'neutral'),
    tile('Consumption confirmed', `${n0(m.confirmed)} of ${n0(m.connections)}`, 'connections with a decision record', 'neutral'),
    tile('No consumer found', n0(m.disconnected), 'genuine missing integrations', m.disconnected ? 'warn' : 'neutral'),
    tile('Shadow only', n0(m.shadow), shadow.join(', ') || 'none', 'neutral'),
    tile('Mode', st?.operating_mode ? humanize(String(st.operating_mode).toLowerCase().replace(/_/g, ' ')) : 'Not published', st ? `real funds: ${st.real_funds === false ? 'no' : 'not stated'}` : '', 'neutral')])}
    ${disabled.length ? note(`Switched off or not yet run: ${disabled.join('; ')}.`) : ''}
    ${crit.length ? warn(`Needs attention: ${crit.join('; ')}.`) : ''}
    <p class="rl-dim">Last verified publication: ${last ? esc(`${utc(last)} (${ageOf(last) || ''})`) : 'Not published'}. ${go('ux_health', 'Health detail')}</p>`;
}

// ---- B. workflow (compact)
function sectionB(ctx, arch) {
  return `${execView(arch, wfState(ctx))}<p>${go('wf_workflow', 'Open the interactive Live Intelligence Workflow')} \u00b7 ${go('ux_correction_flow', 'Correction pipeline')} \u00b7 ${go('ux_research_flow', 'Research to knowledge')}</p>`;
}

// ---- C. Central Brain portfolio
function sectionC(ctx) {
  const ov = U(ctx.api.fuOverview);
  if (!ov) return note('No Fusion portfolio has been published.');
  const p = arr(ov.portfolios).find((x) => x.portfolio_id === ov.primary);
  if (!p) return note('The primary portfolio is not listed in the publication.');
  const m = p.metrics || {};
  const open = arr(U(ctx.api.fuPositions)?.items).filter((x) => x.portfolio === ov.primary || x.portfolio_id === ov.primary);
  const primaryDecisions = arr(U(ctx.api.fuDecisions)?.items).filter((d) => d.role === 'PRIMARY');
  const vs = arr(U(ctx.api.fuComparison)?.windows?.MATCHED_SINCE_START?.comparisons).find((c) => c.subject === ov.primary && c.versus === 'Central');
  const rej = primaryDecisions.filter((d) => d.action !== 'TRADE').length;
  return `${tiles([
    tile('Equity', money(p.equity_usd), `initial ${money(p.initial_equity_usd)}`, 'neutral'),
    tile('Net P&L after costs', money(m.net_pnl), `ROI ${pc(m.roi ?? p.roi)}`, isNum(m.net_pnl) ? (m.net_pnl > 0 ? 'good' : m.net_pnl < 0 ? 'bad' : 'neutral') : 'neutral'),
    tile('Realized P&L', money(p.realized_usd), 'unrealized P&L is not published', 'neutral'),
    tile('Max drawdown', pc(m.max_drawdown), '', 'neutral'),
    tile('Closed trades', n0(m.resolved ?? m.trades), isNum(m.resolved ?? m.trades) ? 'as reported by the portfolio' : '', 'neutral'),
    tile('Open positions', U(ctx.api.fuPositions) ? n0(open.length) : 'Not published', '', 'neutral'),
    tile('Primary decisions that were no-trade', U(ctx.api.fuDecisions) ? `${n0(rej)} of ${n0(primaryDecisions.length)}` : 'Not published', 'among the listed recent decisions', 'neutral'),
    tile('Independently matched vs Central', vs ? n0(vs.matched) : 'Not published', vs ? `evaluated opportunities; ${isNum(vs.prospective_weeks) ? vs.prospective_weeks.toFixed(2) : '?'} prospective weeks. Not the same population as the ${n0(primaryDecisions.length)} listed decisions` : 'the independent comparison population differs from the recorded decisions', 'neutral'),
    tile('Average leverage', isNum(m.avg_leverage) ? `${m.avg_leverage.toFixed(1)}\u00d7` : 'Not published', `ceiling ${isNum(m.max_leverage) ? `${m.max_leverage}\u00d7 used` : '20\u00d7'}`, 'neutral')])}
    ${note('Paper portfolio, simulated funds. Separate portfolios are compared on the Paper Trading and Verification pages and are never added together.')}`;
}

// ---- D. BTC and ETH
function latestPrimary(ctx, asset) {
  return arr(U(ctx.api.fuDecisions)?.items).filter((d) => d.role === 'PRIMARY' && d.asset === asset).sort((a, b) => String(b.target).localeCompare(String(a.target)))[0] || null;
}
function assetBlock(ctx, asset) {
  const d = latestPrimary(ctx, asset);
  const reg = obj(U(ctx.api.rgCurrent)?.assets)[asset];
  const inputs = obj(obj(U(ctx.api.wtCurrent)?.assets)[asset]?.incumbent?.inputs);
  const ps = Object.entries(inputs).filter(([, v]) => isNum(v?.p));
  const up = ps.filter(([, v]) => v.p > 0.5).map(([k]) => k); const down = ps.filter(([, v]) => v.p < 0.5).map(([k]) => k);
  const line = (k, v) => `<tr><th scope="row">${esc(k)}</th><td>${v}</td></tr>`;
  if (!d && !reg) return `<div class="rl-card-plain"><h3>${esc(asset)}</h3>${note('No assessment is published for this asset.')}</div>`;
  return `<div class="rl-card-plain"><h3>${esc(asset)}</h3><table class="rl-table wf-dims"><tbody>
    ${line('Fusion decision', d ? `${d.action === 'TRADE' ? `${d.side === 1 ? 'Long' : d.side === -1 ? 'Short' : 'Trade'} at ${esc(String(d.leverage))}\u00d7, margin ${esc(money(d.margin_usd))}` : 'No trade'} <span class="rl-dim">(${esc(d.target || '')}, decided ${esc(ageOf(d.decided) || '')})</span>` : NP)}
    ${line('Reason for no trade', d ? (d.action === 'TRADE' ? '\u2014' : esc(d.reason ? humanize(String(d.reason).toLowerCase().replace(/_/g, ' ')) : 'Not recorded')) : NP)}
    ${line('Forecast probability (up)', d && isNum(d.p_fused) ? `${esc(d.p_fused.toFixed(3))} \u00b1 ${isNum(d.uncertainty) ? esc(d.uncertainty.toFixed(3)) : 'unpublished'}` : NP)}
    ${line('Expected value', d && isNum(d.ev_usd) ? esc(usd(d.ev_usd)) : NP)}
    ${line('Market regime', reg?.available ? `${esc(humanize(String(reg.confirmed_regime || '').replace(/_/g, ' ')))} <span class="rl-dim">(confidence ${isNum(reg.confidence) ? esc(reg.confidence.toFixed(2)) : 'unpublished'}, ${reg.confidence_kind ? esc(String(reg.confidence_kind).replace(/_/g, ' ')) : ''})</span>` : (d?.regime ? `${esc(humanize(String(d.regime).replace(/_/g, ' ')))} <span class="rl-dim">(from the decision record)</span>` : NP))}
    ${line('Specialist consensus', ps.length ? `${up.length} of ${ps.length} members above 0.5 (${esc(up.join(', ') || 'none')}); ${down.length} below (${esc(down.join(', ') || 'none')})` : NP)}
    ${line('Supporting / conflicting', ps.length ? `Supporting an up view: ${esc(up.join(', ') || 'none')}. Conflicting: ${esc(down.join(', ') || 'none')}.` : NP)}
  </tbody></table>${d ? `<p>${go('ux_decisions', 'Open in the Decision Explorer')}</p>` : ''}</div>`;
}
const sectionD = (ctx) => `${warn('These are the most recent recorded assessments, not live recommendations. The age of each decision is shown.')}<div class="rl-grid-2">${assetBlock(ctx, 'BTC')}${assetBlock(ctx, 'ETH')}</div>`;

// ---- E. learning activity
function sectionE(ctx) {
  const qs = arr(U(ctx.api.deQuestions)?.items); const lin = arr(U(ctx.api.deLineage)?.items);
  const ev = U(ctx.api.deEvolution); const stage = (n) => arr(ev?.stages).find((s) => s.stage === n)?.count;
  const hist = arr(U(ctx.api.pmKnowledge)?.history);
  const verified = arr(U(ctx.api.pmImprovement)?.history).filter((h) => /VERIFIED/.test(String(h.verdict))).length;
  const st = (re) => lin.filter((i) => re.test(String(i.state || arr(i.states).slice(-1)[0]?.state))).length;
  const open = qs.filter((q) => q.status === 'OPEN').length;
  return `${tiles([
    tile('Research questions', U(ctx.api.deQuestions) ? n0(qs.length) : 'Not published', U(ctx.api.deQuestions) ? `${n0(open)} open` : '', 'neutral'),
    tile('Recurring patterns', isNum(stage('RECURRING_PATTERN')) ? n0(stage('RECURRING_PATTERN')) : 'Not published', 'weaknesses with independent evidence', 'neutral'),
    tile('Correction proposals', U(ctx.api.deLineage) ? n0(lin.length) : 'Not published', U(ctx.api.deLineage) ? `${n0(st(/REJECT/))} rejected, ${n0(st(/PROMOT/))} promoted` : '', 'neutral'),
    tile('Historical replay', isNum(stage('HISTORICAL_SCREENING')) ? n0(stage('HISTORICAL_SCREENING')) : 'Not published', 'stage count as published', 'neutral'),
    tile('Shadow experiments', isNum(stage('PROSPECTIVE_SHADOW_TEST')) ? n0(stage('PROSPECTIVE_SHADOW_TEST')) : 'Not published', 'stage count as published', 'neutral'),
    tile('Knowledge retained', U(ctx.api.pmKnowledge) ? n0(hist.length) : 'Not published', 'recorded findings', 'neutral'),
    tile('Independently verified improvements', U(ctx.api.pmImprovement) ? n0(verified) : 'Not published', 'the only figure that counts as improvement', verified ? 'good' : 'neutral')])}
    <p>${go('ux_correction_flow', 'Correction pipeline: which steps are confirmed, waiting, disabled or unsupported')} \u00b7 ${go('ux_research_flow', 'Research to knowledge')} \u00b7 ${go('ux_lifecycle', 'Learning lifecycle')}</p>
    ${note('Activity is not learning and learning is not improvement. A proposal is not a test; a tested correction is not a validated one.')}`;
}

// ---- F. attention
function sectionF(ctx, arch) {
  const items = [];
  const push = (sev, what, why, page) => items.push({ sev, what, why, page });
  for (const g of arch.gaps.filter((x) => x.kind === 'MISSING_INTEGRATION')) push('ACTION', `${arch.components.find((c) => c.id === g.from).name} has no consumer`, g.consequence, 'wf_workflow');
  for (const c of arch.components.filter((x) => x.running.status === 'STALE')) push('ACTION', `${c.name}: stale publication`, c.running.detail, c.page);
  const inc = U(ctx.api.fuHealth)?.unresolved_incidents; if (isNum(inc) && inc > 0) push('ACTION', `${fmtInt(inc)} unresolved Fusion incident(s)`, 'Reported by Fusion health.', 'fu_health');
  for (const f of arr(U(ctx.api.deHealth)?.health?.findings)) push(/WATCH|WARN/.test(f.severity) ? 'WATCH' : 'ACTION', humanize(String(f.code).toLowerCase().replace(/_/g, ' ')), `${f.detail}${arr(f.diagnosis).length ? ` ${arr(f.diagnosis).map((x) => x.detail).filter(Boolean).join(' ')}` : ''}`, 'de_overview');
  const inputs = arch.connections.filter((c) => c.conn.status === 'AVAILABLE_UNCONFIRMED' && c.runtime?.usage);
  for (const c of inputs) push('WATCH', `${arch.components.find((x) => x.id === c.from).name}: available but not consulted`, c.conn.detail, 'wf_workflow');
  if (U(ctx.api.fuCorrections)?.promotion_authorised === false) push('WAITING', 'Automatic promotion is not authorised', 'By design until independent validation; not a fault.', 'pm_overview');
  const ver = U(ctx.api.fuVerify);
  if (ver?.conclusion && /INSUFFICIENT/.test(ver.conclusion)) push('WAITING', 'Independent verification is waiting for evidence', `A conclusion needs ${ver.requirements?.min_matched_for_conclusion ?? 'an unpublished number of'} matched opportunities and ${ver.requirements?.min_prospective_weeks_validated ?? 'an unpublished number of'} prospective weeks.`, 'fu_verify');
  const order = { ACTION: 0, WATCH: 1, WAITING: 2 };
  items.sort((a, b) => order[a.sev] - order[b.sev]);
  return table({ id: 'ov-attn', rows: items, emptyText: 'Nothing needs attention according to the published evidence.', cols: [
    { key: 's', label: 'Kind', fmt: (r) => pill(r.sev === 'ACTION' ? 'Action' : r.sev === 'WATCH' ? 'Watch' : 'Waiting for evidence', r.sev === 'ACTION' ? 'warn' : 'neutral') }, { key: 'w', label: 'Item', fmt: (r) => esc(r.what) },
    { key: 'y', label: 'Detail', fmt: (r) => esc(r.why) }, { key: 'p', label: '', fmt: (r) => go(r.page, 'open') }] }) + note('Waiting for evidence is shown separately and is not counted as a problem.');
}

export function uxOverview(ctx) {
  const arch = deriveArchitecture(ctx.api);
  const S = (n, t, b) => sec(`${n}. ${t}`, b);
  return `<div class="rl-warnbox rl-sealed" role="note"><strong>READ-ONLY / PAPER RESEARCH / NO REAL FUNDS / MAXIMUM LEVERAGE 20\u00d7</strong></div>
    ${S('A', 'System operational status', sectionA(ctx, arch))}${S('B', 'Interactive intelligence workflow', sectionB(ctx, arch))}${S('C', 'Central Brain financial performance', sectionC(ctx))}
    ${S('D', 'BTC and ETH assessments', sectionD(ctx))}${S('E', 'What JEV is learning', sectionE(ctx))}${S('F', 'What requires attention', sectionF(ctx, arch))}
    <details class="rl-more"><summary>Nine-question summary, portfolios and engine freshness</summary>${uxExecutive(ctx)}</details>`;
}

export { decisionLineage };
export const OV_NEEDS = ['fuStatus', 'fuOverview', 'fuHealth', 'fuContrib', 'fuVerify', 'fuDecisions', 'fuPositions', 'fuMissed', 'fuCorrections', 'fuComparison', 'fuLearning', 'fuMistakes', 'fuLeverage', 'deSummary', 'deHealth', 'deQuestions', 'deLineage',
  'deEvolution', 'dePatterns', 'deDecisions', 'rgHealth', 'wtIntegrations', 'pmSummary', 'pmKnowledge', 'pmImprovement', 'ecSummary', 'ecMistakes', 'ecIntegration', 'rgCurrent', 'wtCurrent', 'cbReasoning', 'rgSummary', 'rehabSummary', 'wtSummary', 'rkSummary', 'lvSummary', 'exSummary', 'rpSummary', 'rpCoverage', 'summary', 'central', 'hyp', 'sources'];
