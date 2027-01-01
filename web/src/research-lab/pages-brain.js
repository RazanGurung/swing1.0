// V3 homepage sections for the JEV Central Brain. Presentation only: every figure is read from an existing published engine report and shown with its source and time.
// Unknown is never zero, the main portfolio is never replaced by Original Central, and no new score is invented.
import { esc, na, ABSENT, tile, tiles, sec, note, warn, empty, pill, table, pnlSpan, usd, utc } from './ui-kit.js';
import { humanize, isNum, fmtInt, NA } from './format.js';

const U = (r) => (r && r.state === 'ok' && !r.__error && r.data ? r.data : null);
const arr = (v) => (Array.isArray(v) ? v : []);
const pc = (v, d = 2) => (isNum(v) ? esc(`${(v * 100).toFixed(d)}%`) : na(ABSENT.notPublished));
const cnt = (v) => (isNum(v) ? esc(fmtInt(v)) : na(ABSENT.unavailable));
const money = (v) => (isNum(v) ? esc(usd(v)) : na(ABSENT.notPublished));
const word = (s) => esc(humanize(String(s ?? '').toLowerCase().replace(/_/g, ' ')));
const go = (page, label) => `<a href="#" data-rl-go="${esc(page)}">${esc(label)}</a>`;
const primaryOf = (ctx) => { const ov = U(ctx.api.fuOverview); return ov ? { ov, p: arr(ov.portfolios).find((x) => x.portfolio_id === ov.primary) || null } : { ov: null, p: null }; };

/** The six improvement states, mapped from whatever verdict an engine published. Unmapped text is shown as INSUFFICIENT EVIDENCE, never as improvement. */
export const IMPROVEMENT_STATES = ['INSUFFICIENT EVIDENCE', 'NO MEASURABLE IMPROVEMENT', 'PRELIMINARY IMPROVEMENT', 'VALIDATED IMPROVEMENT', 'DETERIORATION', 'UNDER INVESTIGATION'];
export function improvementState(verdict) {
  const v = String(verdict ?? '').toUpperCase();
  if (!v) return 'INSUFFICIENT EVIDENCE';
  if (/DETERIORAT|REGRESS|WORSE/.test(v)) return 'DETERIORATION';
  if (/VALIDATED|VERIFIED_AUTONOMOUS|VERIFIED_IMPROVEMENT/.test(v)) return 'VALIDATED IMPROVEMENT';
  if (/PRELIMINARY|EARLY_IMPROVEMENT/.test(v)) return 'PRELIMINARY IMPROVEMENT';
  if (/NO_MEASURABLE|NO_IMPROVEMENT|NOT_ESTABLISHED|NO_AUTONOMOUS|NO_CLAIM|NO_BEHAVIORAL/.test(v)) return 'NO MEASURABLE IMPROVEMENT';
  if (/INVESTIGAT|LEARNING_IN_PROGRESS|OBSERV/.test(v)) return 'UNDER INVESTIGATION';
  return 'INSUFFICIENT EVIDENCE';
}
const stateTone = (s) => (s === 'VALIDATED IMPROVEMENT' ? 'active' : s === 'DETERIORATION' ? 'bad' : s === 'PRELIMINARY IMPROVEMENT' || s === 'UNDER INVESTIGATION' ? 'warn' : 'neutral');

export function brainStatusStrip(ctx) {
  const st = U(ctx.api.fuStatus);
  const pm = U(ctx.api.pmSummary);
  const hl = U(ctx.api.fuHealth);
  const { ov, p } = primaryOf(ctx);
  const latest = ov ? arr(ov.latest_decisions).filter((d) => d.portfolio === ov.primary).sort((a, b) => String(b.decided || '').localeCompare(String(a.decided || '')))[0] : null;
  return `${tiles([
    tile('JEV status', st ? esc(st.operating_mode || NA) : na(ABSENT.unavailable), st ? `real funds: ${st.real_funds === false ? 'no' : NA}` : 'no Brain status is published', 'neutral'),
    tile('Brain version', st?.engine ? esc(`${st.engine.software || NA}`) : na(ABSENT.notPublished), st?.engine?.protocol ? esc(st.engine.protocol) : '', 'neutral'),
    tile('Primary portfolio', p ? esc(p.portfolio_id) : na(ABSENT.notPublished), 'JEV Central Brain \u2014 Main Portfolio', 'neutral'),
    tile('Promotion', pm ? word(pm.mode) : na(ABSENT.notPublished), 'automatic promotion is not enabled by the dashboard', 'neutral'),
    tile('Reasoning & Deliberation', na(ABSENT.notPublished), 'no reasoning-layer status is published; shown as unavailable, not as active', 'neutral'),
    tile('Last recorded decision', latest ? esc(utc(latest.decided)) : na(ABSENT.notPublished), latest ? `${esc(latest.asset)} ${word(latest.action)}` : 'none recorded', 'neutral'),
    tile('Unresolved incidents', cnt(hl?.unresolved_incidents), hl ? '' : 'not published', hl && hl.unresolved_incidents > 0 ? 'warn' : 'neutral')])}
    <p class="rl-dim">${go('fu_overview', 'Brain overview')} · ${go('fu_health', 'Brain health')} · ${go('pm_overview', 'Validated improvements')}</p>`;
}

export function brainFinancial(ctx) {
  const { ov, p } = primaryOf(ctx);
  if (!p) return empty('The main portfolio has not been published', 'Nothing is substituted: Original Central figures are never shown in its place.');
  const m = p.metrics || {};
  const open = arr(ov.open_positions).filter((x) => x.portfolio === ov.primary || x.portfolio_id === ov.primary);
  const util = isNum(p.reserved_usd) && isNum(p.equity_usd) && p.equity_usd > 0 ? p.reserved_usd / p.equity_usd : null;
  const zero = isNum(m.resolved) && m.resolved === 0 && open.length === 0;
  return `${zero ? note('The main portfolio has made zero executed trades so far. That is shown as it is; Original Central\u2019s trades are not substituted.') : ''}${tiles([
    tile('Initial capital', money(p.initial_equity_usd), 'USD, simulated', 'neutral'),
    tile('Current equity', money(p.equity_usd), 'USD, simulated', 'neutral'),
    tile('Available capital', money(p.cash_usd), 'not reserved as margin', 'neutral'),
    tile('Realized P&L', isNum(p.realized_usd) ? pnlSpan(p.realized_usd) : na(ABSENT.notPublished), 'closed trades, after costs', 'neutral'),
    tile('Unrealized P&L', na(ABSENT.notPublished), 'the engine does not publish it', 'neutral'),
    tile('Net ROI', pc(p.roi), `since ${p.started ? esc(utc(p.started)) : NA}`, 'neutral'),
    tile('Max drawdown', pc(m.max_drawdown), '', 'neutral'),
    tile('Open positions', cnt(open.length), 'main portfolio only', 'neutral'),
    tile('Capital utilization', isNum(util) ? pc(util, 1) : na(ABSENT.notPublished), 'margin reserved \u00f7 equity (derived)', 'neutral'),
    tile('Fees', money(m.fees_usd), '', 'neutral'),
    tile('Funding', isNum(m.funding_usd) ? pnlSpan(m.funding_usd) : na(ABSENT.notPublished), '', 'neutral'),
    tile('Executed trades', cnt(m.resolved), 'settled', 'neutral')])}`;
}

function assetPanel(ctx, asset) {
  const { ov } = primaryOf(ctx);
  const d = ov ? arr(ov.latest_decisions).filter((x) => x.portfolio === ov.primary && x.asset === asset).sort((a, b) => String(b.decided || '').localeCompare(String(a.decided || '')))[0] : null;
  if (!d) return `<div class="rl-card rl-asset"><h4>${esc(asset)}</h4>${empty('No decision recorded for this asset by the main portfolio', 'This is the last recorded assessment, not a live recommendation.')}</div>`;
  const engines = arr(d.engines);
  const used = engines.filter((e) => e.used).length;
  const dir = d.action === 'TRADE' ? (d.side > 0 ? 'LONG' : d.side < 0 ? 'SHORT' : 'TRADE') : 'NO TRADE';
  return `<div class="rl-card rl-asset"><h4>${esc(asset)}</h4>
    <dl class="rl-dl"><dt>Market regime</dt><dd>${d.regime ? word(d.regime) : na(ABSENT.notPublished)}</dd>
    <dt>Forecast probability</dt><dd>${pc(d.p_fused, 1)}</dd>
    <dt>Expected net value</dt><dd>${isNum(d.ev_usd) ? pnlSpan(d.ev_usd) : na(ABSENT.notPublished)}</dd>
    <dt>Engines used</dt><dd>${engines.length ? esc(`${used} of ${engines.length}`) : na(ABSENT.notPublished)}</dd>
    <dt>Uncertainty</dt><dd>${isNum(d.uncertainty) ? esc(d.uncertainty.toFixed(3)) : na(ABSENT.notPublished)}</dd></dl>
    <p><strong>Central Brain decision: ${esc(dir)}</strong>${d.action === 'TRADE' && isNum(d.leverage) ? ` at ${esc(String(d.leverage))}\u00d7` : ''}</p>
    <p>${d.reason ? `Recorded reason: ${word(d.reason)}` : d.action === 'TRADE' ? 'A trade was taken.' : 'No reason recorded.'}</p>
    <p class="rl-dim">Decided ${esc(utc(d.decided))} · target slot ${esc(utc(d.target))} · ${word(d.provenance)} · last recorded assessment, not a live recommendation · ${go('ux_decisions', 'Open the decision explorer')}</p></div>`;
}
export const brainAssetPanels = (ctx) => `<div class="rl-grid2">${assetPanel(ctx, 'BTC')}${assetPanel(ctx, 'ETH')}</div>`;

export function improvementPanel(ctx) {
  const fl = U(ctx.api.fuLearning);
  const fv = U(ctx.api.fuVerify);
  const ec = U(ctx.api.ecSummary);
  const hl = U(ctx.api.fuHealth);
  const rows = [
    ['Forecast improvement', ec?.calibration?.status, ec ? `calibration observations: ${isNum(ec.calibration?.n) ? fmtInt(ec.calibration.n) : NA}` : 'trade-economics calibration is not published', 'ec_calibration'],
    ['Decision improvement', fl?.current_vs_original?.conclusion, fl?.current_vs_original ? `${isNum(fl.current_vs_original.matched) ? fmtInt(fl.current_vs_original.matched) : NA} matched decisions` : 'not published', 'fu_learning'],
    ['Specialist improvement', U(ctx.api.rehabSummary)?.overall_verdict ?? U(ctx.api.rehabSummary)?.verdict, 'specialist rehabilitation verdict', 'rehab_verify'],
    ['Execution improvement', U(ctx.api.exSummary)?.overall_verdict ?? U(ctx.api.exSummary)?.verdict, 'entry and exit verdict', 'ex_overview'],
    ['Risk-adjusted financial improvement', fv?.conclusion, '16-week requirement is frozen and unchanged', 'fu_verify'],
    ['Operational improvement', hl && isNum(hl.unresolved_incidents) ? (hl.unresolved_incidents ? 'UNDER_INVESTIGATION' : '') : '', hl ? `${fmtInt(hl.unresolved_incidents ?? 0)} unresolved incident(s)` : 'not published', 'fu_health'],
  ].map(([dim, verdict, ev, page]) => ({ dim, state: improvementState(verdict), published: verdict ? String(verdict) : null, ev, page }));
  return `${table({ id: 'v3-improve', rows, cols: [
    { key: 'dim', label: 'Dimension' }, { key: 'state', label: 'Assessment', fmt: (r) => pill(r.state, stateTone(r.state)), sort: (r) => r.state },
    { key: 'published', label: 'Published verdict', fmt: (r) => (r.published ? word(r.published) : na(ABSENT.notPublished)) }, { key: 'ev', label: 'Evidence', fmt: (r) => esc(r.ev) },
    { key: 'page', label: 'Details', fmt: (r) => go(r.page, 'Open'), sort: () => '' }] })}${note('No composite score or completion percentage is shown. A directional or calibration result is never presented as profitability.')}`;
}

export function brainHome(ctx) {
  return `${sec('JEV Central Brain \u2014 status', brainStatusStrip(ctx))}
    ${sec('Main portfolio (JEV Central Brain) \u2014 financial overview', brainFinancial(ctx), 'Simulated paper account, USD. Original Central is a separate benchmark and is never added or substituted.')}
    ${sec('Current BTC and ETH assessments', brainAssetPanels(ctx))}
    ${sec('Is JEV improving?', improvementPanel(ctx))}`;
}
