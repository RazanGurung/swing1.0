// Individual specialist profiles. Two different populations are kept apart and never merged by name or position:
//   FUSION FORECAST MEMBERS -- the directional forecasters Fusion actually combines (from Fusion's contributions, the weighting snapshot and the specialist-accountability report).
//   REGISTERED MODELS       -- entries in the analytical model registry.
// A registry model is shown as "the same thing" as a Fusion member only when its id equals the member's name exactly. Otherwise no relationship is asserted.
import { esc, na, ABSENT, note, warn, sec, table, pill, empty } from './ui-kit.js';
import { fmtInt, humanize, isNum } from './format.js';

const U = (r) => (r && r.state === 'ok' && !r.__error && r.data && typeof r.data === 'object' ? r.data : null);
const obj = (v) => (v && typeof v === 'object' && !Array.isArray(v) ? v : {});
const arr = (v) => (Array.isArray(v) ? v : []);
const NP = (why = '') => na(ABSENT.notPublished, why);
const f3 = (v) => (isNum(v) ? esc(v.toFixed(3)) : NP());
const f1p = (v) => (isNum(v) ? esc(`${(v * 100).toFixed(1)}%`) : NP());
const cnt = (v) => (isNum(v) ? esc(fmtInt(v)) : NP());
const go = (page, label) => `<a href="#" data-rl-go="${esc(page)}">${esc(label)}</a>`;
const pick = (k) => `data-rl-ui="sp:${esc(k)}"`;

/** The Fusion forecast members, gathered from every publication that names them. Nothing is assumed about how many there are. */
export function fusionMembers(api) {
  const s = new Map();
  const add = (name, key, val) => { if (!name) return; const m = s.get(name) || { name }; m[key] = val; s.set(name, m); };
  for (const [k, v] of Object.entries(obj(U(api.fuContrib)?.members))) add(k, 'usage', v);
  for (const [asset, a] of Object.entries(obj(U(api.wtCurrent)?.assets))) {
    for (const [k, v] of Object.entries(obj(a?.incumbent?.inputs))) { const m = s.get(k) || { name: k }; m.current = { ...(m.current || {}), [asset]: v }; s.set(k, m); }
  }
  for (const [k, v] of Object.entries(obj(U(api.cbSpecialists)?.specialists))) add(k, 'accountability', v);
  for (const [asset, rows] of Object.entries(obj(U(api.wtReliability)?.assets))) {
    for (const r of arr(rows)) { const m = s.get(r.member) || { name: r.member }; m.reliability = { ...(m.reliability || {}), [asset]: r }; s.set(r.member, m); }
  }
  return [...s.values()].sort((a, b) => a.name.localeCompare(b.name));
}
export const registeredModels = (api) => arr(U(api.models)?.items);
/** Explicit link only: registry id === member name. Returns the registry row or null. */
export const explicitRegistryLink = (member, api) => registeredModels(api).find((m) => m.id === member) || null;

function rehabOf(modelId, api) { return arr(api.rehabModels?.items).find((r) => r.model_id === modelId || r.id === modelId) || null; }

function profile(m, api) {
  const reg = explicitRegistryLink(m.name, api);
  const u = m.usage; const a = m.accountability;
  const row = (k, v) => `<tr><th scope="row">${esc(k)}</th><td>${v}</td></tr>`;
  const cur = Object.entries(obj(m.current)).map(([asset, v]) => `${esc(asset)}: p(up) ${isNum(v?.p) ? esc(v.p.toFixed(3)) : NP()}${v?.issued ? `, issued ${esc(new Date(v.issued).toISOString().slice(0, 16).replace('T', ' '))}Z` : ''}`).join('<br>');
  const rel = Object.entries(obj(m.reliability)).map(([asset, r]) => `${esc(asset)}: n ${cnt(r.n)}, Brier ${f3(r.brier)}, balanced accuracy ${f1p(r.balanced_accuracy)}, skill vs coin ${f3(r.skill_vs_coin)} (${esc(humanize(String(r.status || '').toLowerCase()))})`).join('<br>');
  const weak = Object.entries(obj(m.reliability)).flatMap(([asset, r]) => [r.overconfident ? `${asset}: overconfident` : null, isNum(r.skill_vs_coin) && r.skill_vs_coin < 0 ? `${asset}: worse than a coin flip` : null]).filter(Boolean);
  const relFus = Object.entries(obj(a?.relation_to_fusion)).map(([k, v]) => `${esc(humanize(String(k).toLowerCase().replace(/_/g, ' ')))}: ${cnt(v.n)} decisions, specialist hit rate ${f1p(v.hit_rate)}`).join('<br>');
  const rh = reg ? rehabOf(reg.id, api) : null;
  const regLine = reg ? `Explicitly linked to registry model <strong>${esc(reg.id)}</strong> (${esc(reg.family_name || reg.family || '')}, version ${esc(reg.version || NA)})` : `<span class="rl-dim">No explicit link to a registry model is published. The registry has ${cnt(registeredModels(api).length)} model(s); a match by similar name is not assumed.</span>`;
  return `<div class="rl-card-plain"><h3>${esc(m.name)} <span class="rl-dim">Fusion forecast member</span></h3>
    <table class="rl-table wf-dims"><tbody>
    ${row('Identity and responsibility', `Directional forecast member combined by Fusion. Responsibility text is ${NP('no member description is published')}.`)}
    ${row('Registry relationship', regLine)}
    ${row('Model family and version', reg ? `${esc(reg.family_name || reg.family || '')}; ${esc(reg.version || '')}` : NP('no explicit registry link'))}
    ${row('Current recommendation', cur || NP('the weighting snapshot does not list this member'))}
    ${row('Inputs and outputs', `Output: probability that the next horizon closes up. Inputs: ${NP('member inputs are not published')}.`)}
    ${row('Eligibility', u ? `${cnt(u.excluded)} of ${cnt(u.decisions)} recorded decisions excluded this member` : NP('no Fusion usage publication'))}
    ${row('Actual weight in Fusion', u ? `mean ${f3(u.mean_weight)} across all ${cnt(u.decisions)} decisions${isNum(u.mean_weight_eligible) ? `; ${f3(u.mean_weight_eligible)} when eligible` : (isNum(u.excluded) && isNum(u.decisions) && u.excluded > 0 && u.excluded < u.decisions && isNum(u.mean_weight) ? `; about ${f3(u.mean_weight * u.decisions / (u.decisions - u.excluded))} when eligible (derived: assumes excluded decisions carry zero weight)` : '')}; excluded in ${cnt(u.excluded)}` : NP())}
    ${row('Recommendation history', `${NP('only the latest forecast is published in aggregate')} Per-decision forecasts are in ${go('ux_decisions', 'the Decision Explorer')}.`)}
    ${row('Independent forecast performance', a?.status === 'MEASURED' ? `n ${cnt(a.n)}, Brier ${f3(a.brier)}, skill vs coin ${f3(a.brier_skill_vs_coin)}, hit rate ${f1p(a.hit_rate)}${a.brier_minus_ensemble !== undefined ? `, vs fused forecast ${f3(a.brier_minus_ensemble)}` : ''}` : (a ? `Not yet scored: ${cnt(a.n)} of ${cnt(a.min_n)} outcomes needed` : NP('no specialist-accountability report')) + (rel ? `<br>${rel}` : ''))}
    ${row('Agreement with Fusion', relFus || NP('the accountability report has no Fusion-relation breakdown for this member'))}
    ${row('Actual influence', u ? `Its mean weight is ${f3(u.mean_weight)}. Whether it changed a decision is ${NP('not published in aggregate')}; a weight is not an effect.` : NP())}
    ${row('Rehabilitation history', rh ? `Rehabilitation state: ${esc(humanize(String(rh.state || rh.level || '').toLowerCase()))}` : (reg ? NP('the registry model has no rehabilitation record') : `${NP('not mapped')} <span class="rl-dim">No explicit link to a rehabilitation-tracked model.</span>`))}
    ${row('Known weaknesses', weak.length ? esc(weak.join('; ')) + ' <span class="rl-dim">(published diagnostic flags, not conclusions)</span>' : (rel ? 'No published diagnostic flag.' : NP()))}
    ${row('Feedback received', `${NP('no per-specialist feedback publication')}. Specialist feedback into rehabilitation is off unless an operator switch exists.`)}
    ${row('Improvement status', `${pill('Not evaluated', 'neutral')} <span class="rl-dim">No independent evaluation of this member's change over time is published.</span>`)}
    </tbody></table></div>`;
}
const NA = 'unpublished';

export function uxSpecialists(ctx) {
  const members = fusionMembers(ctx.api);
  const reg = registeredModels(ctx.api);
  const linked = members.filter((m) => explicitRegistryLink(m.name, ctx.api)).length;
  const sel = ctx.ui?.sp ? members.find((m) => m.name === ctx.ui.sp) : null;
  const regSel = ctx.ui?.sp && !sel ? reg.find((m) => m.id === ctx.ui.sp) : null;
  const mt = table({ id: 'sp-members', rows: members, emptyText: 'No Fusion forecast member has been published.', cols: [
    { key: 'n', label: 'Fusion forecast member', fmt: (m) => `<a href="#" ${pick(m.name)}>${esc(m.name)}</a>` },
    { key: 'w', label: 'Mean weight', num: true, fmt: (m) => f3(m.usage?.mean_weight), sort: (m) => m.usage?.mean_weight },
    { key: 'd', label: 'Decisions', num: true, fmt: (m) => cnt(m.usage?.decisions) },
    { key: 'x', label: 'Excluded', num: true, fmt: (m) => cnt(m.usage?.excluded) },
    { key: 'b', label: 'Independent accuracy', fmt: (m) => (m.accountability?.status === 'MEASURED' ? `Brier ${f3(m.accountability.brier)} (n ${cnt(m.accountability.n)})` : m.accountability ? 'Not yet scored' : NP()) },
    { key: 'r', label: 'Registry link', fmt: (m) => (explicitRegistryLink(m.name, ctx.api) ? 'Explicit' : '<span class="rl-dim">None published</span>') }] });
  const rt = table({ id: 'sp-registry', rows: reg, emptyText: 'The model registry is not published.', cols: [
    { key: 'i', label: 'Registered model', fmt: (m) => `<a href="#" ${pick(m.id)}>${esc(m.id)}</a>` }, { key: 'f', label: 'Family', fmt: (m) => esc(m.family_name || m.family || '') },
    { key: 'v', label: 'Version', fmt: (m) => esc(m.version || '') }, { key: 'l', label: 'Lifecycle', fmt: (m) => esc(humanize(String(m.lifecycle || '').toLowerCase())) },
    { key: 'o', label: 'Operational', fmt: (m) => esc(humanize(String(m.operational || '').toLowerCase().replace(/_/g, ' '))) },
    { key: 'fm', label: 'Fusion forecast member', fmt: (m) => (members.some((x) => x.name === m.id) ? 'Yes (same id)' : '<span class="rl-dim">No explicit link</span>') }] });
  return `${warn('Registered models and Fusion forecast members are different populations. They are linked only where the registry id equals the member name. A registered model is not a deployed model, a deployed model is not a running one, and a running one is not necessarily consulted by Fusion.')}
    ${note(`${members.length} Fusion forecast member(s) and ${reg.length} registered model(s) are published; ${linked} explicit link(s). Counts are read from the publications, not assumed.`)}
    ${sec('Fusion forecast members', mt, 'These are the forecasters Fusion actually combines.')}
    ${sel ? sec(`Profile: ${sel.name}`, profile(sel, ctx.api)) : ''}
    ${regSel ? sec(`Registered model: ${regSel.id}`, `<p>${esc(regSel.name || '')}</p><p class="rl-dim">Family ${esc(regSel.family_name || regSel.family || '')}, version ${esc(regSel.version || '')}, evidence level ${esc(regSel.evidence_level || NA)}. It is not a Fusion forecast member unless listed above. ${go('analytical', 'Open in the model registry')}</p>`) : ''}
    ${!sel && !regSel && members.length ? note('Select a member or a registered model to open its profile.') : ''}
    ${(() => { const ef = Object.entries(obj(U(ctx.api.fuContrib)?.effects)); if (!ef.length) return sec('What removing each component changed', note('No paired-effect record is published. Required: per comparison portfolio, matched decisions and counts of changed forecasts, uncertainty, final actions and sizes.')); return sec('What removing each component changed', table({ id: 'sp-effects', rows: ef.map(([id, v]) => ({ id, ...v })), cols: [{ key: 'id', label: 'Comparison portfolio', fmt: (r) => esc(r.id) }, { key: 'kind', label: 'Kind', fmt: (r) => esc(humanize(String(r.kind || '').toLowerCase())) }, { key: 'matched', label: 'Matched decisions', num: true, fmt: (r) => cnt(r.matched) }, { key: 'f', label: 'Forecast changed', num: true, fmt: (r) => cnt(r.forecast_changed) }, { key: 'u', label: 'Uncertainty changed', num: true, fmt: (r) => cnt(r.uncertainty_changed) }, { key: 'a', label: 'Final action changed', num: true, fmt: (r) => cnt(r.action_changed) }, { key: 's', label: 'Size changed', num: true, fmt: (r) => cnt(r.size_changed) }] }), 'Differences between the primary portfolio and a comparison portfolio on the same asset and slot. They count changes, not profit. An uncertainty change on a path that used a fallback is not evidence of a working component.'); })()}
    ${sec('Registered models', rt, 'Registry entries. Lifecycle and operational status come from the registry; neither implies use by Fusion.')}
    ${!members.length && !reg.length ? empty('No specialist publication', 'Nothing is estimated.') : ''}`;
}

export const SP_NEEDS = ['fuContrib', 'wtCurrent', 'wtReliability', 'cbSpecialists', 'models', 'rehabModels', 'fuDecisions'];
