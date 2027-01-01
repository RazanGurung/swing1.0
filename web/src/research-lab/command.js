// Research Command Center: the whole system on one page, with an architecture view whose node statuses are derived
// from live data (never hardcoded as healthy).
import { esc, na, ABSENT, tile, tiles, sec, note, info, pill, healthPill, staleNote, pnlSpan, usd, utc } from './ui-kit.js';
import { humanize, isNum, fmtInt, fmtAge, fmtDuration, NA } from './format.js';

const NODE_TONE = { connected: 'active', experimental: 'active', stale: 'warn', disconnected: 'bad', planned: 'neutral', unavailable: 'neutral' };
const NODE_LABEL = { connected: 'Connected', experimental: 'Experimental', stale: 'Stale', disconnected: 'Disconnected', planned: 'Planned', unavailable: 'Unavailable' };

const ok = (r) => r && !r.__error && (r.state === 'ok' || r.state === 'empty');
const freshOf = (r, limit = 900) => (!r?.freshness?.stale && !(isNum(r?.freshness?.age_seconds) && r.freshness.age_seconds > limit));

export function systemNodes(ctx) {
  const { ops, portfolios, central, hyp, learning, summary, validation } = ctx.api;
  const o = ops?.data;
  const workers = o?.workers?.items || [];
  const heartbeat = o?.market_archive?.heartbeat?.age_seconds;
  const dataBad = workers.some((w) => w.name === 'market-archive' && !['running', 'healthy'].includes(w.state)) || (isNum(heartbeat) && heartbeat > 300);
  const nodes = [];
  nodes.push({ id: 'market', label: 'Market Data', page: 'coverage', status: !ok(ops) ? 'unavailable' : dataBad ? 'stale' : 'connected',
    facts: [o ? `Archive heartbeat ${isNum(heartbeat) ? fmtAge(heartbeat) : NA} ago` : 'Operations data not available', o?.candles?.candles?.length ? `${o.candles.candles.length} candle series observed` : null] });
  const models = summary?.data;
  nodes.push({ id: 'models', label: 'Analytical Models & Hypothesis Research', page: 'analytical', status: ok(summary) ? 'experimental' : 'unavailable',
    facts: [models ? `${models.total_registered} registered models · ${models.rejected} rejected · ${models.experimental} experimental` : null, hyp?.data?.progress ? `${hyp.data.progress.tests} independent studies running` : null] });
  const vstat = validation?.data;
  nodes.push({ id: 'validation', label: 'Independent Validation', page: 'verify', status: ok(validation) ? (freshOf(validation, 7200) ? 'connected' : 'stale') : 'unavailable',
    facts: [vstat ? `Holdout: ${humanize(vstat.timing?.phase)} · ${vstat.coverage?.matched_pairs ?? 0} of ${vstat.coverage?.expected_pairs ?? NA} pairs (sealed)` : null, o?.track_a?.state === 'ok' ? `Track A: ${o.track_a.status}${o.track_a.compromised ? ' (COMPROMISED)' : ''}` : null] });
  const k = central?.data?.knowledge;
  nodes.push({ id: 'knowledge', label: 'Validated Knowledge', page: 'knowledge', status: !ok(central) || !k ? 'unavailable' : 'connected',
    facts: [k ? `${(k.rules || []).length} entries · ${k.studies} studies considered · policy ${k.status}` : null, k ? 'Veto-only authority' : null] });
  const c = central?.data?.central;
  nodes.push({ id: 'central', label: 'Central Intelligence', page: 'central', status: !ok(central) ? 'unavailable' : freshOf(central, 300) ? 'experimental' : 'stale',
    facts: [c ? `Equity ${usd(c.equity_usd)} · ${c.scored} decisions scored` : null, (central?.data?.decisions || []).map((d) => `${d.coin} ${d.decision}`).join(' · ') || null] });
  nodes.push({ id: 'risk', label: 'Risk & Leverage Selection', page: 'pt_risk', status: !ok(central) ? 'unavailable' : 'experimental',
    facts: ['Hard maximum 20×', `${fmtInt(central?.data?.leverage_comparisons)} comparable trials completed (12 needed for learned selection)`] });
  nodes.push({ id: 'paper', label: 'Paper Trading', page: 'pt_overview', status: !ok(portfolios) ? 'unavailable' : freshOf(portfolios, 300) ? 'experimental' : 'stale',
    facts: [portfolios ? `${(portfolios.data.open_positions || []).length} open · ${(portfolios.data.closed_trades || []).length} closed · simulation only` : null, 'No exchange orders possible'] });
  const ev = learning?.data?.evaluation;
  nodes.push({ id: 'perf', label: 'Performance Evaluation', page: 'intelligence', status: !ok(learning) ? 'unavailable' : freshOf(learning, 600) ? 'experimental' : 'stale',
    facts: [ev ? `Verdict: ${ev.assessment?.verdict || NA}` : null, ev ? `${ev.count} matched opportunities · ${ev.scored} scored` : null] });
  nodes.push({ id: 'learn', label: 'Learning & Feedback', page: 'history', status: !ok(learning) ? 'unavailable' : 'experimental',
    facts: [ev ? `${ev.learning?.changes ?? 0} weight updates recorded` : null, learning?.data?.ml?.versions ? `${learning.data.ml.versions.length} ML versions fitted` : null] });
  nodes.push({ id: 'engine', label: 'Autonomous Model Improvement Engine', page: 'mistakes', status: 'planned', facts: ['Not implemented. No failure analysis or challenger versions exist.'] });
  return nodes.map((n) => ({ ...n, facts: n.facts.filter(Boolean) }));
}

function flow(nodes) {
  const main = nodes.filter((n) => n.id !== 'engine');
  const engine = nodes.find((n) => n.id === 'engine');
  const cell = (n, i) => `<li class="rl-node rl-node-${esc(n.status)}"><button type="button" data-rl-go="${esc(n.page)}" aria-label="Open ${esc(n.label)}">
    <span class="rl-node-h"><span class="rl-node-n">${i + 1}</span>${esc(n.label)}</span>${pill(NODE_LABEL[n.status], NODE_TONE[n.status])}
    ${n.facts.map((f) => `<span class="rl-node-f">${esc(f)}</span>`).join('')}</button>${i < main.length - 1 ? '<span class="rl-arrow" aria-hidden="true">↓</span>' : ''}</li>`;
  return `<ol class="rl-flow">${main.map(cell).join('')}</ol><div class="rl-flow-side"><div class="rl-node rl-node-planned"><button type="button" data-rl-go="${esc(engine.page)}"><span class="rl-node-h">${esc(engine.label)}</span>${pill('Planned', 'neutral')}<span class="rl-node-f">${esc(engine.facts[0])}</span></button></div>
    <div class="rl-note">Feedback arrows are shown as a step list: results flow top to bottom, and learning feeds weights and retraining back to the models.</div></div>`;
}

export function commandCenter(ctx) {
  const { status, summary, portfolios, central, hyp, ops, learning } = ctx.api;
  const st = status;
  const o = ops?.data;
  const w = o?.workers?.items || [];
  const sm = summary?.data;
  const cn = status?.counts || {};
  const hp = hyp?.data?.progress;
  const pnl = portfolios?.data?.pnl?.Central;
  const c = central?.data?.central;
  const decisions = central?.data?.decisions || [];
  const nextCycle = w.filter((x) => x.next_execution).map((x) => x.next_execution).sort()[0];
  const healthy = w.filter((x) => ['healthy', 'running'].includes(x.state)).length;
  const bad = w.filter((x) => ['failed', 'stale', 'delayed'].includes(x.state));
  const candles = o?.candles?.candles || [];
  const studies = hp ? Object.values(hp.items || {}) : [];
  const stat = (v, sub = '', tone = 'neutral', title = '') => ({ v, sub, tone, title });
  const T = (label, s) => tile(label, s.v, s.sub, s.tone, s.title);
  const unavailable = (what) => na(ABSENT.unavailable, `${what} is not available from this server build or has not been published.`);
  const imp = sm?.improvement;
  return `${staleNote(st, 'Research status')}
    ${tiles([
    T('Research system', stat(st ? healthPill(st.service) : unavailable('Status'), st?.published?.stage ? `Stage: ${st.published.stage}` : '')),
    T('Last research cycle', stat(st?.published?.last_inference_at ? esc(utc(st.published.last_inference_at)) : na(ABSENT.notPublished), 'Last inference')),
    T('Next scheduled cycle', stat(nextCycle ? esc(utc(nextCycle)) : unavailable('Schedule'), 'Soonest scheduled worker (derived from cron)')),
    T('Worker health', stat(ops && o ? esc(`${healthy} of ${w.length} healthy`) : unavailable('Worker health'), bad.length ? `${bad.map((x) => x.name).join(', ')} need attention` : 'No failed, stale or delayed worker', bad.length ? 'warn' : 'neutral')),
    T('Analytical models', stat(sm ? esc(String(sm.total_registered)) : unavailable('Registry'), sm ? `${sm.experimental} experimental · ${sm.rejected} rejected · ${sm.inconclusive} inconclusive` : '')),
    T('Hypotheses', stat(cn.hypotheses_registered != null ? esc(String(cn.hypotheses_registered)) : na(ABSENT.notPublished), hp ? `${studies.filter((x) => x.state === 'collecting').length} under forward testing · ${cn.hypotheses_supported ?? 0} supported · ${cn.hypotheses_rejected ?? 0} rejected` : '')),
    T('Experiments', stat(cn.experiments_completed != null ? esc(String(cn.experiments_completed)) : na(ABSENT.notPublished), `${cn.experiments_pending ?? 0} waiting · ${cn.experiments_running ?? 0} running`)),
    T('Models improving / deteriorating', stat(imp ? esc(`${sm.improving.length} / ${sm.deteriorated.length}`) : unavailable('Registry'), 'Versus previous version on identical observations')),
    T('Models awaiting evidence', stat(sm ? esc(String(sm.experimental + sm.awaiting_data)) : unavailable('Registry'), 'Experimental or awaiting data')),
    T('Models retraining now', stat(sm ? esc(String(sm.training)) : unavailable('Registry'), '')),
    T('BTC / ETH data freshness', stat(candles.length ? esc(candles.map((x) => `${x.symbol} ${fmtAge(x.age_seconds)}`).join(' · ')) : unavailable('Candle coverage'), '4h candles, time since last observation')),
    T('Data collection', stat(o?.market_archive?.heartbeat ? healthPill(isNum(o.market_archive.heartbeat.age_seconds) && o.market_archive.heartbeat.age_seconds < 300 ? 'healthy' : 'stale') : unavailable('Archive heartbeat'), 'Market archive heartbeat')),
    T('Central Intelligence', stat(central && !central.__error ? healthPill(freshOf(central, 300) ? 'healthy' : 'stale') : unavailable('Central'), decisions.map((d) => `${d.coin}: ${d.decision}`).join(' · ') || 'No current decision', 'neutral')),
    T('Central equity', stat(c ? esc(usd(c.equity_usd)) : unavailable('Central'), 'Virtual capital · simulation only')),
    T('Central P&L', stat(pnl ? `${pnlSpan(pnl.realized)} <span class="rl-dim">realized</span> ${pnlSpan(pnl.unrealized)} <span class="rl-dim">unrealized</span>` : unavailable('Central P&L'), '')),
    T('Active paper positions', stat(portfolios ? esc(String((portfolios.data.open_positions || []).length)) : unavailable('Portfolios'), 'All portfolios · Central has ' + ((portfolios?.data?.open_positions || []).filter((p) => p.model === 'Central').length))),
    T('Knowledge integration', stat(central?.data?.knowledge ? healthPill(central.data.knowledge.status === 'current' ? 'fresh' : 'stale') : unavailable('Knowledge'), central?.data?.knowledge ? `${(central.data.knowledge.rules || []).length} rules · veto-only` : '')),
    T('Independent verification', stat(o?.track_a?.state === 'ok' ? esc(humanize(o.track_a.status)) : unavailable('Verification'), o?.track_a?.state === 'ok' ? `${isNum(o.track_a.elapsed_fraction) ? (o.track_a.elapsed_fraction * 100).toFixed(0) : NA}% of Track A window · ${o.track_a.compromised ? 'COMPROMISED' : 'not compromised'}` : '', o?.track_a?.compromised ? 'bad' : 'neutral')),
  ])}
    ${sec('System architecture · what is actually connected', flow(systemNodes(ctx)),
    'Statuses come from live data: a node is Connected only when its source is publishing fresh data, Stale when it stopped, Unavailable when this server cannot read it, Experimental for research-only components. Click a node to open its monitoring page.')}
    ${info('JEV is a research and simulation system. No live trading exists, no exchange orders can originate here, and nothing on this dashboard has been validated for real-money use.')}`;
}
