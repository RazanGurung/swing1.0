// Trade Economics Intelligence pages. PAPER RESEARCH ONLY / READ-ONLY / NO CONTROLS: nothing here can change a policy, a mode, a portfolio or a decision.
// Everything comes from the economics engine's published snapshots. Absent evidence is shown as absent, never as zero; an expected value is always labelled as an estimate, never as a result.
import { esc, na, ABSENT, tile, tiles, sec, empty, pill, table, staleNote, stateGate, utc } from './ui-kit.js';
import { humanize, isNum, fmtInt, NA } from './format.js';

export const ECONOMICS_BANNER = 'ECONOMICS RESEARCH / PAPER ONLY / READ-ONLY VIEW / NO REAL FUNDS / MAXIMUM LEVERAGE 20×';
const arr = (v) => (Array.isArray(v) ? v : []);
const pct = (v, d = 3) => (isNum(v) ? `${(v * 100).toFixed(d)}%` : na(ABSENT.notPublished));
const num = (v, d = 4) => (isNum(v) ? esc(v.toFixed(d)) : na(ABSENT.notPublished));
const cnt = (v) => (isNum(v) ? esc(fmtInt(v)) : na(ABSENT.notPublished));
const lbl = (k) => esc(humanize(String(k ?? '').toLowerCase().replace(/_/g, ' ')));
const gate = (resp, what) => stateGate(resp, what);
const okData = (r) => (r && r.state === 'ok' && !r.__error && r.data ? r.data : null);

// What the engine has actually observed, by evidence class. Each row is a different kind of evidence and the rows are never added together.
// A figure the publication does not carry is shown as unavailable; a published 0 is shown as 0.
export function evidenceLedger(ctx) {
  const d = okData(ctx.api.ecSummary);
  if (!d) return '';
  const cmp = okData(ctx.api.ecComparisons);
  const cost = okData(ctx.api.ecCosts);
  const hlth = okData(ctx.api.ecHealth);
  const rows = arr(cmp?.rows);
  const matched = (pred) => (cmp ? rows.filter((r) => pred(String(r.evidence_class || ''))).reduce((a, r) => Math.max(a, isNum(r.matched) ? r.matched : 0), 0) : null);
  const est = arr(cost?.estimates).slice().sort((a, b) => (b.at_ms || 0) - (a.at_ms || 0))[0];
  const ledger = [
    { what: 'Opportunities observed', n: isNum(d.opportunities) ? d.opportunities : null, cls: 'Observation', note: 'independent decision opportunities seen since the engine started, or imported when it started' },
    { what: 'Matured (outcome known)', n: isNum(d.matured) ? d.matured : null, cls: 'Observation', note: 'the forecast bar has closed; includes opportunities that had already matured when first imported' },
    { what: 'Matured historical comparisons', n: matched((c) => c.startsWith('HISTORICAL')), cls: 'Historical reconstruction', note: 'opportunities that had matured before the engine could estimate them; they stay historical and can never become prospective' },
    { what: 'Prospective economics comparisons', n: matched((c) => c.startsWith('PROSPECTIVE')), cls: 'Prospective shadow', note: 'an estimate recorded before the entry opportunity, then compared with the outcome; the only evidence that can support promotion' },
    { what: 'Qualifying execution-cost pairs', n: est && isNum(est.n) ? est.n : null, cls: 'Execution evidence', note: est && isNum(est.body?.needed) ? `${fmtInt(est.body.needed)} are needed before the cost estimate is calibrated` : 'predicted cost paired with a recorded fill' },
    { what: 'Challenger proposals', n: isNum(d.challengers) ? d.challengers : null, cls: 'Research', note: 'observe-only mode writes no proposals to the promotion controller' },
    { what: 'Incidents', n: hlth && Array.isArray(hlth.incidents) ? hlth.incidents.length : null, cls: 'Operations', note: 'recorded engine incidents' }];
  return sec('Evidence ledger (each row is a different class of evidence; they are never summed)', table({ id: 'ec-ledger', rows: ledger, cols: [{ key: 'what', label: 'Measure' }, { key: 'n', label: 'Count', num: true, fmt: (r) => cnt(r.n) }, { key: 'cls', label: 'Evidence class' }, { key: 'note', label: 'Meaning' }] }),
    'An estimate made after the outcome could be known is never counted as prospective, and an existing estimate is never replaced retroactively.');
}

// ------------------------------------------------------------------ 1. overview
export function ecOverview(ctx) {
  const resp = ctx.api.ecSummary;
  const g = gate(resp, 'trade economics overview');
  if (g) return g;
  const d = resp.data;
  const integ = ctx.api.ecIntegration?.data;
  const cal = d.calibration;
  return `${staleNote(resp, 'Economics data')}
    ${sec('What does JEV believe a trade is worth, and is it right?', `<p class="rl-lead">${esc(d.claims?.note || 'No profitability or improvement claim is made from observation.')}</p>`,
    'An expected value is an estimate made before the outcome. It is compared with what actually happened, never presented as a result.')}
    ${tiles([
    tile('Mode', lbl(d.mode), d.mode === 'OBSERVE_ONLY' ? 'observing only: nothing can be activated' : 'set by a person, never by the engine', d.mode === 'OBSERVE_ONLY' ? 'neutral' : 'warn'),
    tile('Opportunities', cnt(d.opportunities), 'independent decision opportunities', 'neutral'),
    tile('Matured', cnt(d.matured), `${fmtInt(d.complete ?? 0)} with complete execution evidence`, 'neutral'),
    tile('Calibration', cal ? lbl(cal.status) : na(ABSENT.notPublished), cal ? `${fmtInt(cal.n)} samples · ${humanize(String(cal.method || '').toLowerCase())}` : 'not enough matured opportunities', cal?.status === 'CALIBRATION_SUPPORTED' ? 'active' : 'warn'),
    tile('Mistake patterns', cnt(d.patterns), 'recurring, with enough independent evidence', 'neutral'),
    tile('Challengers', cnt(d.challengers), 'bounded parameter hypotheses', 'neutral'),
    tile('Promotion floor', `${esc(d.floors?.promotion_min_matched ?? NA)} matched · ${esc(d.floors?.promotion_min_weeks ?? NA)} weeks`, 'prospective evidence required; cannot be lowered', 'neutral'),
    tile('Leverage ceiling', '20×', 'never changed by learning', 'neutral')])}
    ${evidenceLedger(ctx)}
    ${sec('Where the engine is connected', integ ? table({ id: 'ec-integ', cols: [{ key: 'engine', label: 'Engine' }, { key: 'state', label: 'State', fmt: (r) => pill(humanize(String(r.state).toLowerCase().replace(/_/g, ' ')), /NO_|NOT_/.test(r.state) ? 'warn' : 'active') }, { key: 'note', label: 'Detail' }], rows: arr(integ.consumers) }) : empty('Integration state not published'))}`;
}

const actionsSection = (ctx) => {
  const r = ctx.api.ecActions;
  const g = r && gate(r, 'joint action evaluation');
  if (g) return sec('Preferred action under the economics layer', g);
  const rows = arr(r?.data?.rows);
  return sec('Preferred action under the economics layer (research only, never executed)', table({ id: 'ec-act', emptyText: 'No joint action evaluation recorded yet.', rows,
    cols: [{ key: 'asset', label: 'Asset' }, { key: 'target_ms', label: 'Forecast bar', fmt: (x) => esc(utc(x.target_ms)), sort: (x) => x.target_ms },
      { key: 'fusion_action', label: 'Fusion chose', fmt: (x) => lbl(x.fusion_action) }, { key: 'best', label: 'Economics prefers', fmt: (x) => (x.best?.action === 'NO_TRADE' ? 'No trade' : `${lbl(x.best?.action)} ${esc(x.best?.leverage ?? NA)}×`) },
      { key: 'considered', label: 'Candidates', num: true, fmt: (x) => cnt(x.considered) }, { key: 'pos', label: 'Any positive EV', fmt: (x) => (x.any_positive_ev ? 'Yes' : 'No'), sort: (x) => (x.any_positive_ev ? 1 : 0) }] }),
  'Leverage and margin change exposure, not the sign of an expectation: when no candidate has positive expected value, no leverage or margin choice makes the trade worthwhile. Maximum 20×.');
};

// ------------------------------------------------------------------ 2. expected value explorer
const waterfall = (e) => {
  if (!e) return '';
  const rows = [['Gross expected return', e.gross], ['Execution cost used', isNum(e.cost_used) ? -e.cost_used : null], ['Net expected value', e.ev_unit]];
  return `<div class="rl-waterfall" role="list">${rows.map(([k, v]) => `<div role="listitem"><span>${esc(k)}</span><span class="n">${pct(v)}</span></div>`).join('')}</div>`;
};
export function ecExpectedValue(ctx) {
  const resp = ctx.api.ecExpectedValue;
  const g = gate(resp, 'expected value explorer');
  if (g) return g;
  const rows = arr(resp.data.rows);
  const first = rows.find((r) => r.incumbent);
  return `${staleNote(resp, 'Economics data')}
    ${sec('Expected value per opportunity (estimate before the outcome)', table({ id: 'ec-ev', emptyText: 'No expected values recorded yet.', rows,
    cols: [{ key: 'asset', label: 'Asset' }, { key: 'target_ms', label: 'Forecast bar', fmt: (r) => esc(utc(r.target_ms)), sort: (r) => r.target_ms },
      { key: 'inc', label: 'Incumbent EV', num: true, fmt: (r) => pct(r.incumbent?.ev_unit), sort: (r) => r.incumbent?.ev_unit },
      { key: 'eco', label: 'Economics EV', num: true, fmt: (r) => pct(r.economics?.ev_unit), sort: (r) => r.economics?.ev_unit },
      { key: 'be', label: 'Break-even probability', num: true, fmt: (r) => pct(r.incumbent?.break_even_p, 2), sort: (r) => r.incumbent?.break_even_p },
      { key: 'p', label: 'Stated probability', num: true, fmt: (r) => pct(r.incumbent?.p_dir, 2), sort: (r) => r.incumbent?.p_dir },
      { key: 'real', label: 'Realised direction return', num: true, fmt: (r) => (isNum(r.realised_r_dir) ? pct(r.realised_r_dir) : na('not matured')), sort: (r) => r.realised_r_dir }] }))}
    ${actionsSection(ctx)}
    ${sec('How the first decision breaks down', first ? waterfall(first.incumbent) : empty('No decision to break down yet'), 'Gross return minus the full round-trip cost the incumbent charges (fees, slippage, spread, funding).')}`;
}

// ------------------------------------------------------------------ 3. why rejected / abstentions
export function ecRejected(ctx) {
  const resp = ctx.api.ecAbstentions;
  const g = gate(resp, 'abstention economics');
  if (g) return g;
  const rows = arr(resp.data.rows);
  const matured = rows.filter((r) => r.outcome);
  return `${staleNote(resp, 'Economics data')}
    ${tiles([tile('Opportunities with non-positive expected value', cnt(rows.length), 'rejected because the edge does not cover costs', 'neutral'), tile('Of those, matured', cnt(matured.length), 'outcome observed afterwards', 'neutral')])}
    ${sec('What abstaining was worth (accounting, not a recommendation)', (() => { const a = resp.data.accounting; return a ? `<div>${pill(lbl(a.verdict), a.verdict === 'ABSTAINING_AVOIDED_NET_LOSS' ? 'active' : 'warn')}</div>${tiles([
      tile('Would have gained', cnt(a.would_have_gained), `missed value ${isNum(a.missed_value_usd) ? '$' + a.missed_value_usd.toFixed(2) : NA}`, 'neutral'),
      tile('Would have lost', cnt(a.would_have_lost), `avoided loss ${isNum(a.avoided_loss_usd) ? '$' + a.avoided_loss_usd.toFixed(2) : NA}`, 'neutral'),
      tile('Net value of abstaining', isNum(a.net_value_of_abstaining_usd) ? `$${a.net_value_of_abstaining_usd.toFixed(2)}` : na(ABSENT.notPublished), `${fmtInt(a.rejected_matured ?? 0)} matured rejections`, 'neutral')])}<div class="rl-note">${esc(a.basis || '')}. ${esc(a.caveat || '')}</div>` : empty('No accounting published'); })())}
    ${sec('Why each was rejected', table({ id: 'ec-rej', emptyText: 'No rejected opportunities recorded yet.', rows,
    cols: [{ key: 'asset', label: 'Asset' }, { key: 'target_ms', label: 'Forecast bar', fmt: (r) => esc(utc(r.target_ms)), sort: (r) => r.target_ms },
      { key: 'gross', label: 'Gross edge', num: true, fmt: (r) => pct(r.estimate?.gross), sort: (r) => r.estimate?.gross },
      { key: 'cost', label: 'Cost', num: true, fmt: (r) => pct(r.estimate?.cost_used), sort: (r) => r.estimate?.cost_used },
      { key: 'ev', label: 'Net expected value', num: true, fmt: (r) => pct(r.estimate?.ev_unit), sort: (r) => r.estimate?.ev_unit },
      { key: 'be', label: 'Break-even probability', num: true, fmt: (r) => pct(r.estimate?.break_even_p, 2), sort: (r) => r.estimate?.break_even_p },
      { key: 'gap', label: 'Probability needed beyond stated', num: true, fmt: (r) => (isNum(r.estimate?.break_even_p) && isNum(r.estimate?.p_dir) ? esc(`${((r.estimate.break_even_p - r.estimate.p_dir) * 100).toFixed(2)} pp`) : na(ABSENT.notPublished)), sort: (r) => (r.estimate?.break_even_p ?? 0) - (r.estimate?.p_dir ?? 0) },
      { key: 'cut', label: 'Cost would need to fall to', num: true, fmt: (r) => (isNum(r.estimate?.gross) && isNum(r.estimate?.cost_used) ? esc(`${(Math.max(r.estimate.gross, 0) * 100).toFixed(3)}% (now ${(r.estimate.cost_used * 100).toFixed(3)}%)`) : na(ABSENT.notPublished)) }] }),
    'Each rejection ends at the first stage whose test fails. Two things would have changed the net expected value: a stated probability at least as high as the break-even probability, or an execution cost no larger than the gross edge. Relaxing a threshold alone cannot create value when the net expected value is negative before any threshold applies.')}`;
}

const costSection = (ctx) => {
  const r = ctx.api.ecCosts;
  const g = r && gate(r, 'execution-cost calibration');
  if (g) return sec('Execution-cost calibration', g);
  const e = arr(r?.data?.estimates)[0]?.body;
  return sec('Execution-cost calibration', e ? `${tiles([tile('Status', lbl(e.status), 'predicted vs realised explicit cost', e.status === 'COST_BIAS_DETECTED' ? 'warn' : 'neutral'), tile('Executed observations', cnt(e.n), `at least ${esc(e.needed ?? NA)} needed`, 'neutral'),
      tile('Cost scale', num(e.scale, 3), e.interval ? `95% interval ${e.interval.map((x) => x.toFixed(3)).join(' – ')}` : 'no interval yet', 'neutral')])}<div class="rl-note">${esc(e.excluded || '')}</div>` : empty('No cost estimate yet', 'Needs executed positions with complete evidence; counterfactual and candle outcomes carry no realised cost.'));
};

// ------------------------------------------------------------------ 4. calibration
export function ecCalibration(ctx) {
  const resp = ctx.api.ecCalibration;
  const g = gate(resp, 'probability calibration');
  if (g) return g;
  const models = arr(resp.data.models);
  return `${staleNote(resp, 'Economics data')}
    ${sec('Is JEV\'s stated confidence honest?', models.length ? table({ id: 'ec-cal', rows: models,
    cols: [{ key: 'created_ms', label: 'Fitted', fmt: (r) => esc(utc(r.created_ms)), sort: (r) => r.created_ms }, { key: 'method', label: 'Method', fmt: (r) => lbl(r.method) }, { key: 'status', label: 'Status', fmt: (r) => pill(humanize(String(r.status).toLowerCase().replace(/_/g, ' ')), r.status === 'CALIBRATION_SUPPORTED' ? 'active' : 'warn') },
      { key: 'n', label: 'Samples', num: true, fmt: (r) => cnt(r.n) }, { key: 'brier', label: 'Out-of-sample log loss', num: true, fmt: (r) => num(r.evidence?.log_loss ?? r.evidence?.pooled_log_loss) }] })
    : empty('No calibration fitted yet', 'Calibration needs matured opportunities. With too few, the identity mapping is kept and no correction is proposed.'), 'Calibration is fitted only on outcomes that had matured before the forecast being scored.')}
    ${costSection(ctx)}`;
}

// ------------------------------------------------------------------ 5. mistakes
export function ecMistakes(ctx) {
  const resp = ctx.api.ecMistakes;
  const g = gate(resp, 'mistakes and corrections');
  if (g) return g;
  const p = arr(resp.data.patterns);
  return `${staleNote(resp, 'Economics data')}
    ${sec('Recurring economic mistakes', table({ id: 'ec-mist', emptyText: 'No recurring pattern has enough independent evidence yet.', rows: p,
    cols: [{ key: 'pattern', label: 'Pattern', fmt: (r) => lbl(r.pattern) }, { key: 'events', label: 'Observations', num: true, fmt: (r) => cnt(r.events) }, { key: 'first_ms', label: 'First seen', fmt: (r) => esc(utc(r.first_ms)), sort: (r) => r.first_ms }, { key: 'latest_ms', label: 'Latest', fmt: (r) => esc(utc(r.latest_ms)), sort: (r) => r.latest_ms }] }),
    'A pattern is recorded only when it is recurring and statistically distinguishable from noise. Corrections already tried are remembered and not repeated.')}`;
}

// ------------------------------------------------------------------ 6. challengers
export function ecChallengers(ctx) {
  const resp = ctx.api.ecChallengers;
  const g = gate(resp, 'economics challengers');
  if (g) return g;
  const c = arr(resp.data.challengers);
  return `${staleNote(resp, 'Economics data')}
    ${sec('Bounded policy challengers', table({ id: 'ec-chal', emptyText: 'No challenger has been proposed yet.', rows: c,
    cols: [{ key: 'challenger_id', label: 'Challenger' }, { key: 'family', label: 'Family', fmt: (r) => lbl(r.family) }, { key: 'state', label: 'State', fmt: (r) => pill(humanize(String(r.state || 'unknown').toLowerCase().replace(/_/g, ' ')), /REJECTED|FAILED/.test(r.state || '') ? 'bad' : /PASSED/.test(r.state || '') ? 'active' : 'warn') },
      { key: 'spec', label: 'Change', fmt: (r) => esc(Object.entries(r.spec?.changes || {}).map(([k, v]) => `${k}: ${v[0]} → ${v[1]}`).join(', ')) || na(NA) }, { key: 'created_ms', label: 'Created', fmt: (r) => esc(utc(r.created_ms)), sort: (r) => r.created_ms }] }),
    'A challenger is a handful of bounded numbers, never code. One that cannot change a recorded rejection is stopped before it reaches shadow testing.')}
    ${sec('Matched comparison against the unchanged incumbent', table({ id: 'ec-cmp', emptyText: 'No comparison recorded yet.', rows: arr(ctx.api.ecComparisons?.data?.rows),
    cols: [{ key: 'subject', label: 'Subject' }, { key: 'evidence_class', label: 'Evidence', fmt: (r) => lbl(r.evidence_class) }, { key: 'matched', label: 'Matched', num: true, fmt: (r) => cnt(r.matched) },
      { key: 'verdict', label: 'Verdict', fmt: (r) => pill(humanize(String(r.verdict).toLowerCase().replace(/_/g, ' ')), /DETERIORATION/.test(r.verdict) ? 'bad' : /IMPROVEMENT/.test(r.verdict) ? 'active' : 'warn') },
      { key: 'reason', label: 'Reason', fmt: (r) => esc(r.body?.reason || '') }] }),
    'Candle evidence at a fixed unit notional, net of the predicted cost. This can reach at most a preliminary verdict; validation needs prospective execution evidence above the promotion floors.')}`;
}

// ------------------------------------------------------------------ 7. independent verification
export function ecVerify(ctx) {
  const h = ctx.api.ecHealth;
  const p = ctx.api.ecProvenance;
  const g = gate(h, 'engine health') || gate(p, 'provenance');
  if (g) return g;
  const hd = h.data;
  return `${staleNote(h, 'Economics data')}
    ${sec('No improvement is claimed here', `<p class="rl-lead">Validated improvement requires prospective matched evidence above the promotion floors, a multiplicity-adjusted interval above zero and an acceptable risk profile. Backtests and historical replays never count as prospective weeks.</p>`)}
    ${sec('Recent runs', table({ id: 'ec-runs', emptyText: 'No run recorded yet.', rows: arr(hd.runs), cols: [{ key: 'started_ms', label: 'Started', fmt: (r) => esc(utc(r.started_ms)), sort: (r) => r.started_ms }, { key: 'mode', label: 'Mode', fmt: (r) => lbl(r.mode) }, { key: 'status', label: 'Status', fmt: (r) => pill(r.status, r.status === 'OK' ? 'active' : 'bad') }] }))}
    ${sec('Incidents', table({ id: 'ec-inc', emptyText: 'No incidents.', rows: arr(hd.incidents), cols: [{ key: 'at_ms', label: 'When', fmt: (r) => esc(utc(r.at_ms)), sort: (r) => r.at_ms }, { key: 'kind', label: 'Kind', fmt: (r) => lbl(r.kind) }, { key: 'detail', label: 'Detail' }] }))}
    ${sec('Provenance', `<div class="rl-note">Protocol ${esc(p.data.protocol_version)} · sha256 ${esc(String(p.data.protocol_sha256 || '').slice(0, 16))}… · expected-value model ${esc(p.data.ev_version)}</div>`)}`;
}
