// Live Intelligence Workflow. A read-only, truthful map of JEV's architecture: every status comes from architecture.js, which reads only
// publications the dashboard already receives. Nothing is animated, because no publication carries a per-connection "last consumed" event.
import { esc, note, warn, pill, table, sec } from './ui-kit.js';
import { isNum, fmtInt, humanize } from './format.js';
import { DEPTS, deriveArchitecture, decisionPath, ALL_STATUS_TEXT, asArr, U } from './architecture.js';
import { lineageStage8, lineageStage9 } from './pages-lifecycle.js';
import { loopOf, labelOf } from './closed-loop.js';

export const WF_BANNER = 'READ-ONLY / PAPER RESEARCH / NO REAL FUNDS / THE WORKFLOW OBSERVES JEV; IT CANNOT TRIGGER, ENABLE OR CHANGE ANYTHING';

export const WF_NEEDS = ['fuStatus', 'fuOverview', 'fuHealth', 'fuContrib', 'fuVerify', 'fuDecisions', 'fuMissed', 'fuCorrections', 'fuComparison', 'deSummary', 'deDecisions', 'deQuestions', 'pmSummary', 'pmKnowledge',
  'ecSummary', 'ecIntegration', 'deLineage', 'deEvolution', 'pmImprovement', 'rgHealth', 'wtIntegrations', 'fuCorrections', 'pmSummary', 'rgSummary', 'rehabSummary', 'wtSummary', 'rkSummary', 'lvSummary', 'exSummary', 'rpSummary', 'rpCoverage', 'summary', 'central', 'hyp', 'sources', 'cbReasoning'];

const TONE = {
  running: { HEALTHY_IDLE: 'good', RUNNING: 'active', SCHEDULED: 'warn', DEFERRED: 'warn', STALE: 'orange', DEGRADED: 'orange', FAILED: 'bad', DISABLED: 'grey', UNKNOWN: 'grey' },
  connected: { CONSUMPTION_CONFIRMED: 'good', CONFIGURED: 'warn', AVAILABLE_UNCONFIRMED: 'warn', SHADOW_ONLY: 'shadow', DISCONNECTED: 'orange', STALE_INPUT: 'orange', INCOMPATIBLE: 'bad', UNKNOWN: 'grey' },
  contributing: { DECISION_CHANGED: 'good', FORECAST_CHANGED: 'good', UNCERTAINTY_CHANGED: 'warn', RISK_CHANGED: 'good', EXECUTION_CHANGED: 'good', RESEARCH_CHANGED: 'good', CONSULTED_NO_OBSERVED_EFFECT: 'warn', SHADOW_ONLY: 'shadow', IGNORED: 'orange', NOT_MEASURABLE: 'grey', INSUFFICIENT_EVIDENCE: 'warn' },
  improving: { VALIDATED_IMPROVEMENT: 'good', PRELIMINARY_IMPROVEMENT: 'warn', HISTORICAL_IMPROVEMENT: 'warn', INSUFFICIENT_EVIDENCE: 'warn', NO_MEASURABLE_IMPROVEMENT: 'grey', NOT_EVALUATED: 'grey', DETERIORATION: 'bad' },
};
const GLYPH = { good: '\u2713', active: '\u25B6', warn: '\u25CF', orange: '\u25B2', bad: '\u2715', grey: '\u25CB', shadow: '\u25C6' };
const DIM = [['running', 'R', 'Running'], ['connected', 'C', 'Connected'], ['contributing', 'K', 'Contributing'], ['improving', 'I', 'Improving']];
const tone = (dim, s) => TONE[dim][s] || 'grey';
const txt = (s) => ALL_STATUS_TEXT(s);

const W = 1200; const BAND_H = 112; const GAP = 10; const NW = 196; const NH = 66; const TOP = 8;
const DEFAULT = { view: 'actual', level: 'component', filter: 'all', sel: '', focus: '', zoom: 1, decision: '', spec: false };
export const wfState = (ctx) => ({ ...DEFAULT, ...(ctx.ui?.wf || {}) });

function layout(comps) {
  const pos = {};
  DEPTS.forEach((d, i) => {
    const list = comps.filter((c) => c.dept === d.id);
    const y = TOP + i * (BAND_H + GAP);
    const slot = (W - 40) / Math.max(list.length, 1);
    list.forEach((c, j) => { pos[c.id] = { x: 20 + slot * j + (slot - NW) / 2, y: y + 34, cx: 20 + slot * j + slot / 2, y0: y + 34, y1: y + 34 + NH }; });
  });
  return pos;
}
const lines2 = (name) => {
  if (name.length <= 24) return [name];
  const mid = name.lastIndexOf(' ', 24);
  return mid > 6 ? [name.slice(0, mid), name.slice(mid + 1)] : [name.slice(0, 24), name.slice(24)];
};

function neighbours(id, conns) {
  const up = new Set(); const down = new Set();
  const walk = (start, dir, set) => { const q = [start]; while (q.length) { const n = q.pop(); for (const c of conns) { const [a, b] = dir === 'up' ? [c.to, c.from] : [c.from, c.to]; if (a === n && !set.has(b) && b !== start) { set.add(b); q.push(b); } } } };
  walk(id, 'up', up); walk(id, 'down', down);
  return { up, down };
}

function visibleConns(arch, s) {
  return arch.connections.filter((c) => {
    const st = c.conn.status;
    if (s.view === 'actual' && (st === 'DISCONNECTED' || st === 'UNKNOWN')) return false;
    if (s.filter === 'feedback') return c.kind === 'feedback';
    if (s.filter === 'shadow') return st === 'SHADOW_ONLY';
    if (s.filter === 'disconnected') return st === 'DISCONNECTED' || st === 'UNKNOWN';
    return true;
  });
}
function compMatches(c, s) {
  if (s.filter === 'disconnected') return c.connected.status === 'DISCONNECTED' || c.connected.status === 'UNKNOWN';
  if (s.filter === 'degraded') return ['STALE', 'DEGRADED', 'FAILED'].includes(c.running.status);
  if (s.filter === 'shadow') return c.connected.status === 'SHADOW_ONLY' || c.contributing.status === 'SHADOW_ONLY';
  if (s.filter === 'brain') return c.dept === 'brain' || c.incoming.length > 0;
  return true;
}

function path(a, b) {
  const x1 = a.cx; const y1 = a.y1; const x2 = b.cx; const y2 = b.y0;
  if (Math.abs(y2 - y1) < 2 || a.y0 === b.y0) { const yy = a.y0 + NH / 2; return `M${a.cx + (b.cx > a.cx ? NW / 2 : -NW / 2)} ${yy} L${b.cx + (b.cx > a.cx ? -NW / 2 : NW / 2)} ${yy}`; }
  if (y2 < y1) { const mx = Math.max(a.cx, b.cx) + NW / 2 + 16; return `M${a.cx + NW / 2} ${a.y0 + NH / 2} C${mx} ${a.y0 + NH / 2} ${mx} ${b.y0 + NH / 2} ${b.cx + NW / 2} ${b.y0 + NH / 2}`; }
  const my = (y1 + y2) / 2;
  return `M${x1} ${y1} C${x1} ${my} ${x2} ${my} ${x2} ${y2}`;
}

function nodeSvg(c, pos, s, related, path_) {
  const p = pos[c.id];
  const dim = (s.focus || s.decision) && !related.has(c.id);
  const match = compMatches(c, s);
  const sel = s.sel === c.id;
  const cls = `wf-node wf-r-${tone('running', c.running.status)}${dim || !match ? ' wf-dim' : ''}${sel ? ' wf-sel' : ''}${path_?.used?.[c.engine] ? ' wf-used' : ''}${path_?.missing?.[c.engine] ? ' wf-unavail' : ''}`;
  const badges = DIM.map(([k, g, label], i) => {
    const t = tone(k, c[k].status);
    return `<g class="wf-b wf-t-${t}" transform="translate(${8 + i * 46} ${NH - 19})"><title>${esc(`${label}: ${txt(c[k].status)}`)}</title><rect width="42" height="15" rx="4"/><text x="5" y="11">${g}${GLYPH[t]}</text></g>`;
  }).join('');
  const ls = lines2(c.name);
  return `<g class="${cls}" data-rl-wf="select:${esc(c.id)}" tabindex="0" role="button" aria-label="${esc(`${c.name}. Running ${txt(c.running.status)}. Connected ${txt(c.connected.status)}. Contributing ${txt(c.contributing.status)}. Improving ${txt(c.improving.status)}.`)}" transform="translate(${p.x} ${p.y})">
    <rect class="wf-box" width="${NW}" height="${NH}" rx="8"/>
    <text class="wf-name" x="8" y="17">${ls.map((l, i) => `<tspan x="8" dy="${i ? 13 : 0}">${esc(l)}</tspan>`).join('')}</text>${badges}</g>`;
}

function lineCls(c) {
  const st = c.conn.status;
  const base = c.kind === 'feedback' ? 'wf-l-feedback' : c.kind === 'benchmark' ? 'wf-l-bench' : '';
  const k = st === 'CONSUMPTION_CONFIRMED' ? 'wf-l-ok' : st === 'SHADOW_ONLY' ? 'wf-l-shadow' : ['CONFIGURED', 'AVAILABLE_UNCONFIRMED'].includes(st) ? 'wf-l-conf' : st === 'DISCONNECTED' ? 'wf-l-missing' : ['STALE_INPUT', 'INCOMPATIBLE'].includes(st) ? 'wf-l-bad' : 'wf-l-unknown';
  return `${k} ${base}`;
}

function diagram(arch, s, path_) {
  const pos = layout(arch.components);
  const conns = visibleConns(arch, s);
  const focusSet = new Set();
  if (s.focus) { focusSet.add(s.focus); const n = neighbours(s.focus, arch.connections); n.up.forEach((x) => focusSet.add(x)); n.down.forEach((x) => focusSet.add(x)); }
  if (path_) { arch.components.forEach((c) => { if (c.id === 'fusion' || path_.used[c.engine] || path_.missing[c.engine]) focusSet.add(c.id); }); ['paper', 'rejected', 'evaluation'].forEach((x) => focusSet.add(x)); }
  const related = focusSet;
  const H = TOP + DEPTS.length * (BAND_H + GAP);
  const bands = DEPTS.map((d, i) => `<g class="wf-band"><rect x="6" y="${TOP + i * (BAND_H + GAP)}" width="${W - 12}" height="${BAND_H}" rx="10"/><text class="wf-bt" x="18" y="${TOP + i * (BAND_H + GAP) + 20}">${esc(d.title.toUpperCase())}</text><text class="wf-bs" x="${18 + d.title.length * 8 + 12}" y="${TOP + i * (BAND_H + GAP) + 20}">${esc(d.sub)}</text></g>`).join('');
  const lines = conns.map((c) => {
    const a = pos[c.from]; const b = pos[c.to];
    if (!a || !b) return '';
    const dim = (s.focus || s.decision) && !(related.has(c.from) && related.has(c.to));
    const hi = s.focus && related.has(c.from) && related.has(c.to);
    return `<path class="wf-line ${lineCls(c)}${dim ? ' wf-dim' : ''}${hi ? ' wf-hi' : ''}" d="${path(a, b)}" marker-end="url(#wfArrow)"><title>${esc(`${c.label} \u2014 ${txt(c.conn.status)}. ${c.conn.detail}`)}</title></path>`;
  }).join('');
  const nodes = arch.components.map((c) => nodeSvg(c, pos, s, related, path_)).join('');
  return `<div class="wf-scroll" id="wfScroll"><svg class="wf-svg" viewBox="0 0 ${W} ${H}" style="width:${Math.round(W * s.zoom)}px" role="group" aria-label="JEV live intelligence workflow">
    <defs><marker id="wfArrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0 L8 4 L0 8 z" class="wf-arrow"/></marker></defs>${bands}${lines}${nodes}</svg></div>`;
}

export function execView(arch, s) {
  const by = Object.fromEntries(DEPTS.map((d) => [d.id, arch.components.filter((c) => c.dept === d.id)]));
  return `<ol class="wf-exec">${DEPTS.map((d) => {
    const cs = by[d.id];
    const conf = cs.filter((c) => c.connected.status === 'CONSUMPTION_CONFIRMED').length;
    const pub = cs.filter((c) => c.running.status === 'HEALTHY_IDLE').length;
    return `<li><strong>${esc(d.title)}</strong><span class="rl-dim"> ${esc(d.sub)}</span><div>${cs.length} component(s) \u00b7 ${pub} publishing \u00b7 ${conf} with confirmed consumption</div></li>`;
  }).join('')}</ol>${note('Executive view: one line per department. Switch to the component view to see every component and connection.')}`;
}

function mobileCards(arch, s) {
  return `<div class="wf-mobile">${DEPTS.map((d) => `<details class="wf-m-dept" open><summary>${esc(d.title)}<span class="rl-dim"> ${esc(d.sub)}</span></summary>${arch.components.filter((c) => c.dept === d.id).map((c) => `<button type="button" class="wf-m-card" data-rl-wf="select:${esc(c.id)}"><strong>${esc(c.name)}</strong><span class="wf-m-b">${DIM.map(([k, g, label]) => `<span class="wf-pill wf-t-${tone(k, c[k].status)}" title="${esc(label)}">${g}${GLYPH[tone(k, c[k].status)]} ${esc(txt(c[k].status))}</span>`).join('')}</span></button>`).join('')}</details>`).join('')}</div>`;
}

const btn = (act, label, on, title = '') => `<button type="button" class="rl-chip${on ? ' active' : ''}" data-rl-wf="${esc(act)}" aria-pressed="${!!on}" ${title ? `title="${esc(title)}"` : ''}>${esc(label)}</button>`;

function controls(arch, s) {
  const find = `<label class="rl-field"><span>Find component</span><select data-rl-wf-find><option value="">\u2014 select \u2014</option>${arch.components.map((c) => `<option value="${esc(c.id)}"${s.sel === c.id ? ' selected' : ''}>${esc(c.name)}</option>`).join('')}</select></label>`;
  return `<div class="wf-controls">
    <div class="wf-grp" role="group" aria-label="Architecture view">${btn('view:actual', 'Actual system', s.view === 'actual', 'Only connections established by evidence')}${btn('view:intended', 'Intended architecture', s.view === 'intended', 'The full target, with missing or unverified connections shown')}</div>
    <div class="wf-grp" role="group" aria-label="Level of detail">${btn('level:exec', 'Executive', s.level === 'exec')}${btn('level:component', 'Components', s.level !== 'exec')}</div>
    <div class="wf-grp" role="group" aria-label="Filter">${[['all', 'All'], ['disconnected', 'Disconnected'], ['degraded', 'Degraded'], ['shadow', 'Shadow'], ['feedback', 'Learning feedback'], ['brain', 'Influencing Fusion']].map(([k, l]) => btn(`filter:${k}`, l, s.filter === k)).join('')}</div>
    <div class="wf-grp" role="group" aria-label="Zoom">${btn('zoom:out', '\u2212', false, 'Zoom out')}${btn('zoom:in', '+', false, 'Zoom in')}${btn('zoom:fit', 'Fit', s.zoom === 1, 'Fit to screen')}${btn('reset', 'Reset view', false)}</div>
    ${find}</div>`;
}

const KEY = `<div class="wf-key" role="note"><span class="wf-kt">Each box shows four separate badges:</span> <b>R</b> running \u00b7 <b>C</b> connected \u00b7 <b>K</b> contributing \u00b7 <b>I</b> improving. Green on R never implies profit. Lines: solid = consumption confirmed by a decision record; purple dashed = shadow only; grey dashed = configured, not confirmed; dotted = intended but no consumer found; teal = learning feedback. No line is animated because no publication records when a connection last carried data.</div>`;

function summaryTable(arch) {
  const m = arch.summary;
  const rows = [
    ['Components defined', m.components, 'all components in the architecture model'],
    ['Publishing on schedule', m.publishing, `of ${m.components}; a fresh publication is not proof of a run in progress`],
    ['Stale or unread publications', m.stale + m.unknown, `of ${m.components}`],
    ['Connections defined', m.connections, 'intended connections'],
    ['Consumption confirmed', m.confirmed, `of ${m.connections}; needs a consumer-side decision record`],
    ['Configured, unconfirmed', m.configured, `of ${m.connections}; the code reads it but no record proves use`],
    ['Shadow only', m.shadow, `of ${m.connections}`],
    ['No consumer found', m.disconnected, `of ${m.connections}; a genuine missing integration`],
    ['Not traced to a conclusion', m.untraced, `of ${m.connections}; the audit did not establish either way`],
    ['Components with validated improvement', m.validatedImprovement, `of ${m.components}`],
  ].map(([a, n, d]) => ({ a, n, d }));
  return table({ id: 'wf-sum', rows, cols: [{ key: 'a', label: 'Architecture alignment' }, { key: 'n', label: 'Count', num: true, fmt: (r) => esc(fmtInt(r.n)) }, { key: 'd', label: 'Denominator and meaning' }] });
}

function gapsTable(arch) {
  const nm = Object.fromEntries(arch.components.map((c) => [c.id, c.name]));
  return table({ id: 'wf-gaps', rows: arch.gaps, emptyText: 'Every connection has consumer-side confirmation.', cols: [
    { key: 'p', label: 'Expected producer', fmt: (r) => esc(nm[r.from]) }, { key: 'c', label: 'Expected consumer', fmt: (r) => esc(nm[r.to]) },
    { key: 's', label: 'Observed status', fmt: (r) => pill(humanize(txt(r.status)), r.status === 'DISCONNECTED' ? 'warn' : r.status === 'SHADOW_ONLY' ? 'active' : 'neutral') },
    { key: 'k', label: 'Gap type', fmt: (r) => esc(humanize(txt(r.kind))) }, { key: 'd', label: 'Missing evidence / detail', fmt: (r) => esc(r.detail) }, { key: 'q', label: 'Consequence', fmt: (r) => esc(r.consequence) }] });
}

function inspector(arch, s, ctx) {
  const c = arch.components.find((x) => x.id === s.sel);
  if (!c) return `<aside class="wf-insp" aria-live="polite"><div class="rl-empty"><div class="rl-empty-title">Select a component</div><div class="rl-empty-sub">Choose a box, or use \u201cFind component\u201d, to see its inputs, outputs and the evidence behind each status.</div></div></aside>`;
  const nm = Object.fromEntries(arch.components.map((x) => [x.id, x.name]));
  const conn = (id) => arch.connections.find((x) => x.id === id);
  const row = (id, dir) => { const x = conn(id); return `<li><strong>${esc(nm[dir === 'in' ? x.from : x.to])}</strong> \u2014 ${esc(x.label)}: ${pill(humanize(txt(x.conn.status)), tone('connected', x.conn.status) === 'good' ? 'good' : tone('connected', x.conn.status) === 'shadow' ? 'active' : 'warn')}<div class="rl-dim">${esc(x.conn.detail)}${x.source.state === 'NOT_TRACED' ? ' (not traced in this audit)' : ''}${loopOf(id) ? `<br>Reading: ${esc(humanize(labelOf(x.conn.status, loopOf(id).cls)))}. Design class (from source reading, not a run): ${esc(humanize(loopOf(id).cls))}${loopOf(id).missing && loopOf(id).missing !== 'none' ? ` \u2014 ${esc(loopOf(id).missing)}` : ''}` : ''}</div></li>`; };
  const fam = c.id === 'specialists' ? asArr(U(ctx.api.summary)?.families) : [];
  const dimRow = ([k, , label]) => `<tr><th scope="row">${esc(label)}</th><td>${pill(humanize(txt(c[k].status)), { good: 'good', warn: 'warn', orange: 'warn', bad: 'bad', shadow: 'active', active: 'active', grey: 'neutral' }[tone(k, c[k].status)])}</td><td>${esc(c[k].detail)}</td></tr>`;
  return `<aside class="wf-insp" aria-live="polite"><h3>${esc(c.name)}</h3><p>${esc(c.does)}</p>
    <table class="rl-table wf-dims"><tbody>${DIM.map(dimRow).join('')}</tbody></table>
    ${c.running.at ? `<p class="rl-dim">Latest publication: ${esc(c.running.at)}</p>` : ''}
    <h4>Inputs</h4>${c.incoming.length ? `<ul class="wf-ul">${c.incoming.map((id) => row(id, 'in')).join('')}</ul>` : '<p class="rl-dim">No upstream component is defined.</p>'}
    <h4>Outputs and consumers</h4>${c.outgoing.length ? `<ul class="wf-ul">${c.outgoing.map((id) => row(id, 'out')).join('')}</ul>` : '<p class="rl-dim">No downstream consumer is defined.</p>'}
    ${fam.length ? `<h4>Registered specialists</h4><ul class="wf-ul">${fam.map((f) => `<li><strong>${esc(f.name)}</strong> \u2014 ${esc(fmtInt(f.models))} model(s) ${f.status ? `(${esc(f.status)})` : ''}</li>`).join('')}</ul><p class="rl-dim">Read from the model registry; new families appear when published.</p>` : ''}
    <p class="rl-dim">Source: ${esc(c.src)}</p>
    <div class="wf-nav"><a href="#" data-rl-go="${esc(c.page)}">Open detailed page \u2192</a> <a href="#" data-rl-wf="focus:${esc(c.id)}">Highlight upstream and downstream</a> <a href="#" data-rl-wf="select:">Close</a></div></aside>`;
}

const lineageCell = (api, de, NR, f) => {
  if (!de) return `${NR} <span class="rl-dim">LINKAGE_UNVERIFIED: no Decision Evaluation review is linked to this decision, so no downstream record can be attached.</span>`;
  const r = f(api, de);
  return `${r.text || ''}${r.missing.length ? `${r.text ? '<br>' : ''}${NR} <span class="rl-dim">Missing: ${r.missing.map((m) => esc(m)).join(' ')}</span>` : ''}`;
};
const STAGES = ['Market conditions', 'Specialist recommendations', 'JEV Brain assessment', 'Trade management', 'Final decision', 'Outcome', 'Investigation', 'Correction', 'Learning'];
function journey(ctx, s) {
  const items = asArr(U(ctx.api.fuDecisions)?.items).filter((d) => d.role === 'PRIMARY');
  const listed = items.slice(0, 12);
  const pick = `<label class="rl-field"><span>Decision</span><select data-rl-wf-decision><option value="">Current system workflow</option>${listed.map((d) => `<option value="${esc(d.id)}"${s.decision === d.id ? ' selected' : ''}>${esc(`${d.asset} slot ${d.slot} \u2014 ${d.action === 'TRADE' ? `${d.leverage}\u00d7 trade` : 'no trade'} \u2014 ${d.target || ''}`)}</option>`).join('')}</select></label>`;
  if (!U(ctx.api.fuDecisions)) return `${pick}${note('No decision list is published, so no historical decision workflow can be shown.')}`;
  const d = items.find((x) => x.id === s.decision);
  if (!d) return `${pick}${note('Pick a recorded decision to highlight the components that supplied inputs to it, using the decision\u2019s own recorded engine-usage rows. Historical decisions use their recorded evidence; today\u2019s configuration is never assumed.')}`;
  const de = asArr(U(ctx.api.deDecisions)?.items).find((r) => r.source_engine === 'FUSION' && r.portfolio_id === d.portfolio && r.asset === d.asset && r.slot === d.slot);
  const NR = '<span class="rl-absent">NOT_RECORDED</span>';
  const eng = asArr(d.engines);
  const fact = (v, f = (x) => esc(String(x))) => (v === null || v === undefined || v === '' ? NR : f(v));
  const rows = [
    [STAGES[0], `${fact(d.asset)} at ${fact(d.target)}; regime ${fact(d.regime)}${d.regime_fallback ? ` (fallback: ${esc(d.regime_fallback)})` : ''}`],
    [STAGES[1], 'Specialist forecasts supplied to JEV Brain are in the decision drill-down. The Original CI is not a specialist and is not listed here.'],
    [STAGES[2], `Fused probability ${isNum(d.p_fused) ? esc(d.p_fused.toFixed(3)) : NR}; uncertainty ${isNum(d.uncertainty) ? esc(d.uncertainty.toFixed(3)) : NR}. Engines: ${eng.length ? eng.map((e) => `${esc(e.engine)} ${e.used ? 'used' : `not used (${esc(e.fallback || e.status)})`}`).join('; ') : NR}`],
    [STAGES[3], `Expected value ${isNum(d.ev_usd) ? esc(`$${d.ev_usd.toFixed(2)}`) : NR}; leverage ${fact(d.leverage)}\u00d7; margin ${isNum(d.margin_usd) ? esc(`$${d.margin_usd.toFixed(2)}`) : NR}`],
    [STAGES[4], d.action === 'TRADE' ? `Trade, side ${fact(d.side)}` : `No trade${d.reason ? `: ${esc(d.reason)}` : ''}`],
    [STAGES[5], de ? `${esc(humanize(txt(de.financial_outcome || 'unresolved')))}; realized ${isNum(de.realized_net_usd) ? esc(`$${de.realized_net_usd.toFixed(2)}`) : NR}; quality ${esc(humanize(txt(de.quality || 'not recorded')))}. Linked by portfolio, asset and slot.` : `${NR} <span class="rl-dim">LINKAGE_UNVERIFIED: no Decision Evaluation review matches this portfolio, asset and slot.</span>`],
    [STAGES[6], de ? `Review ${esc(de.review_id)}: ${esc(humanize(txt(de.learning_disposition || 'none')))}` : NR],
    [STAGES[7], lineageCell(ctx.api, de, NR, lineageStage8)],
    [STAGES[8], lineageCell(ctx.api, de, NR, lineageStage9)],
    ['Original CI \u2014 benchmark path', fact(d.central_p === null ? null : 1, () => `Comparison only: the benchmark\u2019s own probability was ${isNum(d.central_p) ? esc(d.central_p.toFixed(3)) : NR}. It is recorded beside this decision and did not enter it.`)],
  ];
  return `${pick}${table({ id: 'wf-journey', rows: rows.map(([a, b]) => ({ a, b })), cols: [{ key: 'a', label: 'Stage' }, { key: 'b', label: 'Recorded evidence', fmt: (r) => r.b }] })}${note('Stages 8 and 9 follow explicit identities only: decision review, the research question that cites it, and the correction proposal linked to that question. The matching rule is the canonical portfolio, asset and slot, never a nearby timestamp.')}`;
}

export function wfWorkflow(ctx) {
  const s = wfState(ctx);
  const arch = deriveArchitecture(ctx.api);
  const dec = s.decision ? asArr(U(ctx.api.fuDecisions)?.items).find((x) => x.id === s.decision) : null;
  const path_ = dec ? decisionPath(dec) : null;
  const view = s.level === 'exec' ? execView(arch, s) : `${diagram(arch, s, path_)}${mobileCards(arch, s)}`;
  const nmissing = arch.connections.filter((c) => c.conn.status === 'DISCONNECTED').length;
  return `<div class="rl-warnbox rl-sealed" role="note"><strong>${esc(WF_BANNER)}</strong></div>
    ${warn('This map shows what the evidence supports, not what the design intends. Where the code or the records cannot confirm a connection, it is drawn as unconfirmed. "Running" means its publication is fresh; it does not mean the component contributes or improves performance.')}
    ${controls(arch, s)}${KEY}
    <div class="wf-layout">${view}${inspector(arch, s, ctx)}</div>
    ${sec('Follow one decision', journey(ctx, s))}
    ${sec('Architecture alignment', summaryTable(arch), `${nmissing} intended connection(s) have no consumer in source.`)}
    ${sec('Gaps between the intended and the actual architecture', gapsTable(arch), 'Missing integration = no consumer was found. Missing observability = the code reads it but no publication proves use. Shadow by design = research that is deliberately not applied.')}`;
}

/** Controller helper: apply a data-rl-wf action to the workflow state. Pure, so it can be tested without a DOM. */
export function wfApply(cur, action) {
  const s = { ...DEFAULT, ...(cur || {}) };
  const i = action.indexOf(':'); const k = i < 0 ? action : action.slice(0, i); const v = i < 0 ? '' : action.slice(i + 1);
  if (k === 'view') s.view = v === 'intended' ? 'intended' : 'actual';
  else if (k === 'level') s.level = v === 'exec' ? 'exec' : 'component';
  else if (k === 'filter') s.filter = ['all', 'disconnected', 'degraded', 'shadow', 'feedback', 'brain'].includes(v) ? v : 'all';
  else if (k === 'select') { s.sel = v; if (!v) s.focus = ''; }
  else if (k === 'focus') s.focus = s.focus === v ? '' : v;
  else if (k === 'decision') s.decision = v;
  else if (k === 'zoom') s.zoom = v === 'in' ? Math.min(2, +(s.zoom + 0.25).toFixed(2)) : v === 'out' ? Math.max(0.5, +(s.zoom - 0.25).toFixed(2)) : 1;
  else if (k === 'reset') return { ...DEFAULT };
  return s;
}
