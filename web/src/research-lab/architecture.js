// Architecture model for the Live Intelligence Workflow. Pure data and derivation: no DOM, no network.
//
// Three kinds of evidence are kept apart and never merged:
//   SOURCE  -- what this repository's code does (audited by reading it). The deployed release may differ; a source-only relationship is never shown as runtime-confirmed.
//   RUNTIME -- what the publications the dashboard already receives say happened (Fusion's per-decision engine-usage rows, paired-comparison effects, health reports, lineage records).
//   ABSENT  -- neither exists. Absence is UNKNOWN / NOT_MEASURABLE / NOT_EVALUATED, never zero and never healthy.
//
// Mandatory distinctions: Registered != Deployed != Running != Connected != Consulted != Influential != Improving; Proposed != Tested != Validated != Activated != Proven profitable.
// A component has four independent statuses: running, connected, contributing, improving. None implies another.

export const RUNNING = ['RUNNING', 'HEALTHY_IDLE', 'SCHEDULED', 'DEFERRED', 'STALE', 'DEGRADED', 'FAILED', 'DISABLED', 'UNKNOWN'];
export const CONNECTION = ['CONSUMPTION_CONFIRMED', 'CONFIGURED', 'AVAILABLE_UNCONFIRMED', 'SHADOW_ONLY', 'DISCONNECTED', 'STALE_INPUT', 'INCOMPATIBLE', 'UNKNOWN'];
export const CONTRIBUTION = ['DECISION_CHANGED', 'FORECAST_CHANGED', 'UNCERTAINTY_CHANGED', 'RISK_CHANGED', 'EXECUTION_CHANGED', 'RESEARCH_CHANGED', 'CONSULTED_NO_OBSERVED_EFFECT', 'SHADOW_ONLY', 'IGNORED', 'NOT_MEASURABLE', 'INSUFFICIENT_EVIDENCE'];
export const IMPROVEMENT = ['NOT_EVALUATED', 'INSUFFICIENT_EVIDENCE', 'NO_MEASURABLE_IMPROVEMENT', 'HISTORICAL_IMPROVEMENT', 'PRELIMINARY_IMPROVEMENT', 'VALIDATED_IMPROVEMENT', 'DETERIORATION'];

export const DEPTS = [
  { id: 'market', title: 'Market Information', sub: 'Live data \u00b7 history \u00b7 funding \u00b7 order books' },
  { id: 'research', title: 'Research & Analysis', sub: 'Hypotheses \u00b7 specialists \u00b7 market regime' },
  { id: 'brain', title: 'JEV Central Brain', sub: 'Fusion \u00b7 weighting \u00b7 knowledge \u00b7 reasoning' },
  { id: 'trade', title: 'Trade Management', sub: 'Economics \u00b7 risk \u00b7 leverage \u00b7 entry & exit' },
  { id: 'decision', title: 'Final Decision', sub: 'Paper trade or no trade' },
  { id: 'evaluation', title: 'Independent Evaluation', sub: 'Wins \u00b7 losses \u00b7 missed trades \u00b7 avoided losses' },
  { id: 'improve', title: 'Self Improvement', sub: 'Investigation \u00b7 correction \u00b7 replay \u00b7 shadow' },
  { id: 'promote', title: 'Validation & Promotion', sub: 'Verification \u00b7 promotion \u00b7 findings \u00b7 rollback' },
];

// page: existing dashboard page that holds the detail (the workflow never duplicates it).
// pub: publication keys (existing `api` keys) that show whether the component is publishing. engine: key in Fusion's per-decision usage rows.
export const COMPONENTS = [
  { id: 'data_live', dept: 'market', name: 'Live Market Data', does: 'Collects current BTC and ETH market observations into the shared archive.', page: 'coverage', pub: ['sources'], src: 'research/ubuntu/market-archive' },
  { id: 'data_hist', dept: 'market', name: 'Historical & Derivatives Data', does: 'Archived history, funding, mark prices and order-book coverage, including recovered records.', page: 'rp_coverage', pub: ['rpCoverage'], src: 'research/ubuntu/market-archive, replay-lab' },
  { id: 'hypotheses', dept: 'research', name: 'AI Research & Hypotheses', does: 'Generates and tests hypotheses about market behaviour.', page: 'hypotheses', pub: ['hyp'], src: 'research/ubuntu/hypothesis-lab' },
  { id: 'specialists', dept: 'research', name: 'Specialist Agents', does: 'Independent analytical and machine-learning models, and the directional forecast members Fusion combines. The registry and the Fusion members are different populations.', page: 'ux_specialists', pub: ['summary'], src: 'research/ubuntu/central-lab, jev-lab, trackb-*', expandable: true },
  { id: 'regime', dept: 'research', name: 'Market Regime Intelligence', does: 'Classifies market conditions so other engines can learn what works in which regime.', page: 'mr_overview', pub: ['rgSummary'], engine: 'regime', src: 'research/ubuntu/regime-lab' },
  { id: 'rehab', dept: 'research', name: 'Model Rehabilitation', does: 'Investigates weak models, builds challengers and verifies whether they improve.', page: 'rehab_overview', pub: ['rehabSummary'], engine: 'rehabilitation', src: 'research/ubuntu/rehabilitation-lab' },
  { id: 'knowledge', dept: 'research', name: 'Knowledge Policy (Fusion veto)', does: 'The permission/veto policy Fusion reads: rules validated from studies. Separate from the findings the promotion controller retains.', page: 'knowledge_integration', pub: [], engine: 'knowledge', src: 'research/ubuntu/knowledge-lab/state/public/policy.json' },
  { id: 'weighting', dept: 'brain', name: 'Dynamic Model Weighting', does: 'Decides how much each specialist is trusted for a decision; needs an eligible champion to do so.', page: 'wt_overview', pub: ['wtSummary'], engine: 'weighting', src: 'research/ubuntu/weighting-lab' },
  { id: 'fusion', dept: 'brain', name: 'JEV Central Brain (Fusion)', does: 'The decision-maker: combines specialists, weighting, regime and knowledge into a trade or no-trade decision.', page: 'fu_overview', pub: ['fuStatus', 'fuOverview'], src: 'research/ubuntu/fusion-lab' },
  { id: 'reasoning', dept: 'brain', name: 'LLM Reasoning & Deliberation', does: 'Sequential model deliberation that assists investigation. Advisory; it does not decide.', page: 'cb_reasoning', pub: ['cbReasoning'], src: 'research/ubuntu/fusion-lab/reasoning_*' },
  { id: 'economics', dept: 'trade', name: 'Trade Economics', does: 'Estimates expected net value after fees, funding and slippage.', page: 'ec_overview', pub: ['ecSummary'], src: 'research/ubuntu/economics-lab, fusion-lab/economics_core.py' },
  { id: 'risk', dept: 'trade', name: 'Risk & Capital Allocation', does: 'Caps leverage and sizes risk; it can only lower Fusion\u2019s leverage cap, never raise it.', page: 'rk_overview', pub: ['rkSummary'], engine: 'risk', src: 'research/ubuntu/risk-lab' },
  { id: 'leverage', dept: 'trade', name: 'Leverage Exploration', does: 'Explores 1\u00d7\u201320\u00d7 outcomes on every opportunity, including ones never taken.', page: 'lv_overview', pub: ['lvSummary'], src: 'research/ubuntu/leverage-lab' },
  { id: 'execution', dept: 'trade', name: 'Entry & Exit Intelligence', does: 'Selects entry and exit behaviour and runs the canonical execution simulator.', page: 'ex_overview', pub: ['exSummary'], engine: 'execution', src: 'research/ubuntu/execution-lab' },
  { id: 'paper', dept: 'decision', name: 'JEV Paper Trading', does: 'Fusion\u2019s simulated portfolio. Paper only; no real funds.', page: 'pt_overview', pub: ['fuOverview'], src: 'research/ubuntu/fusion-lab/portfolio.py' },
  { id: 'rejected', dept: 'decision', name: 'Rejected Opportunity Tracking', does: 'Follows opportunities Fusion declined, so missed gains and avoided losses can be measured.', page: 'fu_missed', pub: ['fuMissed'], src: 'research/ubuntu/fusion-lab' },
  { id: 'central', dept: 'evaluation', name: 'Original Central (benchmark)', does: 'The original Central Intelligence portfolio, kept unchanged as an independent benchmark.', page: 'central', pub: ['central'], src: 'research/ubuntu/central-lab' },
  { id: 'evaluation', dept: 'evaluation', name: 'Decision Evaluation', does: 'Independently judges each decision and outcome, accepted and rejected alike.', page: 'de_overview', pub: ['deSummary'], health: 'deHealth', src: 'research/ubuntu/decision-evaluation' },
  { id: 'investigation', dept: 'improve', name: 'Investigation & Research Questions', does: 'Turns recurring wins, losses and rejections into research questions.', page: 'de_learning', pub: ['deQuestions'], src: 'research/ubuntu/promotion-lab/evolution/questions.py' },
  { id: 'corrections', dept: 'improve', name: 'Correction Generation', does: 'Proposes candidate corrections for discovered weaknesses.', page: 'ux_correction_flow', pub: ['fuCorrections'], src: 'research/ubuntu/fusion-lab/correction.py' },
  { id: 'replay', dept: 'improve', name: 'Historical Replay', does: 'Replays corrections against history to see whether they would have helped.', page: 'rp_overview', pub: ['rpSummary'], src: 'research/ubuntu/replay-lab' },
  { id: 'shadow', dept: 'improve', name: 'Prospective Shadow Testing', does: 'Runs challengers and ablations in parallel paper portfolios on live data.', page: 'pt_overview', pub: ['fuComparison'], src: 'research/ubuntu/fusion-lab' },
  { id: 'validation', dept: 'promote', name: 'Independent Validation', does: 'Statistical verification against the frozen protocol: matched sample, prospective weeks, multiple-testing control.', page: 'fu_verify', pub: ['fuVerify'], src: 'research/ubuntu/fusion-lab/evaluator.py' },
  { id: 'promotion', dept: 'promote', name: 'Promotion & Rollback', does: 'Promotes independently validated corrections to Fusion\u2019s paper portfolio and reverses unsuccessful ones.', page: 'pm_overview', pub: ['pmSummary'], src: 'research/ubuntu/promotion-lab, fusion-lab/receiver.py' },
  { id: 'findings', dept: 'promote', name: 'Promotion Research Findings', does: 'Findings the promotion controller retains. Not an active policy: Fusion reads the Knowledge Policy, not this.', page: 'pm_knowledge', pub: ['pmKnowledge'], src: 'research/ubuntu/promotion-lab (promotion/knowledge.json)' },
];

// source.state: CONFIRMED_IN_SOURCE (code reads/uses it) | NOT_FOUND_IN_SOURCE (no consumer found) | NOT_TRACED (not audited to a conclusion).
// runtime: usage = Fusion per-decision engine-usage key; integration = economics integration consumer; records = a kind of record evidence (see recordsRuntime).
export const CONNECTIONS = [
  { id: 'c01', from: 'data_live', to: 'specialists', label: 'market data \u2192 forecasts', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'central-lab/central.py, paper-lab/paper.py read the market archive; per-forecast source lineage is not published' } },
  { id: 'c02', from: 'data_live', to: 'regime', label: 'market data \u2192 regime', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'regime-lab reads the 4-hour candle store' }, runtime: { records: 'regime_sources' } },
  { id: 'c03', from: 'data_hist', to: 'replay', label: 'history \u2192 replay', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'replay-lab reads the canonical archive' } },
  { id: 'c04', from: 'hypotheses', to: 'knowledge', label: 'studies \u2192 knowledge policy', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'knowledge-lab/bridge.py, knowledge-lab/engine.py read hypothesis storage' } },
  { id: 'c05', from: 'specialists', to: 'rehab', label: 'model evaluation \u2192 rehabilitation', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'rehabilitation-lab evaluates registered model records' } },
  { id: 'c06', from: 'rehab', to: 'weighting', label: 'rehabilitation \u2192 weighting (explanatory context)', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'weighting-lab/engine.py adapters.rehabilitation.context_for; used for explanation, not to change weights' }, runtime: { records: 'weighting_integration', match: 'rehab', what: 'rehabilitation' } },
  { id: 'c07', from: 'specialists', to: 'fusion', label: 'specialist forecasts', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'fusion-lab/engine.py forecasts, central_view.py' }, runtime: { records: 'members' } },
  { id: 'c08', from: 'weighting', to: 'fusion', label: 'model weights', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'fusion-lab/pipeline.py inputs.get("weighting")' }, runtime: { usage: 'weighting' } },
  { id: 'c09', from: 'regime', to: 'fusion', label: 'market regime', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'fusion-lab/pipeline.py inputs.get("regime")' }, runtime: { usage: 'regime' } },
  { id: 'c10', from: 'knowledge', to: 'fusion', label: 'knowledge policy', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'fusion-lab/pipeline.py knowledge veto; reads knowledge-lab/state/public/policy.json' }, runtime: { usage: 'knowledge' } },
  { id: 'c11', from: 'rehab', to: 'fusion', label: 'rehabilitation factor', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'fusion-lab/pipeline.py rehab_factor in WEIGHTING stage' }, runtime: { usage: 'rehabilitation' } },
  { id: 'c12', from: 'reasoning', to: 'fusion', label: 'advisory reasoning', kind: 'assist', source: { state: 'NOT_FOUND_IN_SOURCE', ref: 'no reference to the reasoning layer in fusion-lab/pipeline.py or engine.py; brain_skills annotates and never changes a decision' } },
  { id: 'c13', from: 'economics', to: 'fusion', label: 'expected-value parameters', kind: 'actual_inbound', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'fusion-lab/pipeline.py EC.is_economics_params; default off. Whether the deployed Fusion contains it is not verified' }, runtime: { integration: 'fusion-lab' } },
  { id: 'c14', from: 'economics', to: 'risk', label: 'economics \u2192 risk', source: { state: 'NOT_FOUND_IN_SOURCE', ref: 'Fusion prices each alternative itself; no economics-lab reader was found in risk-lab' } },
  { id: 'c15', from: 'risk', to: 'fusion', label: 'risk cap on leverage', kind: 'actual_inbound', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'fusion-lab/pipeline.py inputs.get("risk"); cap = min(cap, maximum_feasible_leverage)' }, runtime: { usage: 'risk' } },
  { id: 'c16', from: 'leverage', to: 'fusion', label: 'leverage exploration', source: { state: 'NOT_FOUND_IN_SOURCE', ref: 'no reference to leverage-lab in any fusion-lab module; Fusion evaluates 1\u00d7\u201320\u00d7 with its own model' } },
  { id: 'c17', from: 'execution', to: 'fusion', label: 'entry and exit policy', kind: 'actual_inbound', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'fusion-lab/engine.py bridge.prepare reads execution-lab state' }, runtime: { usage: 'execution' } },
  { id: 'c18', from: 'fusion', to: 'paper', label: 'trade', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'fusion-lab/portfolio.py' }, runtime: { records: 'executed_trades' } },
  { id: 'c19', from: 'fusion', to: 'rejected', label: 'no trade', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'fusion-lab records every NO_TRADE decision with its reason' }, runtime: { records: 'rejections' } },
  { id: 'c20', from: 'paper', to: 'evaluation', label: 'executed outcomes', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'decision-evaluation/configuration.py reads fusion.db read-only' }, runtime: { records: 'executed_trades_eval' } },
  { id: 'c21', from: 'rejected', to: 'evaluation', label: 'rejected outcomes', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'decision-evaluation reads fusion.db read-only' }, runtime: { records: 'review_match' } },
  { id: 'c22', from: 'central', to: 'evaluation', label: 'benchmark comparison', kind: 'benchmark', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'fusion-lab/central_view.py; evaluator compares against Central' }, runtime: { records: 'central_reviews' } },
  { id: 'c23', from: 'evaluation', to: 'investigation', label: 'patterns \u2192 questions', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'promotion-lab/promotionlab/evolution/questions.py collect' }, runtime: { records: 'questions' } },
  { id: 'c24', from: 'investigation', to: 'corrections', label: 'questions \u2192 proposals', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'decision-evaluation lineage links proposals to questions explicitly' }, runtime: { records: 'proposals' } },
  { id: 'c25', from: 'corrections', to: 'replay', label: 'corrections \u2192 replay', source: { state: 'NOT_TRACED', ref: 'partially operating in production per the 2027-01-01 audit (paired replay runs; standard experiment requests are capability-blocked); not derivable from a dashboard publication' } },
  { id: 'c26', from: 'replay', to: 'shadow', label: 'replay \u2192 shadow', source: { state: 'NOT_TRACED', ref: 'a successful replay-to-shadow transfer is unproven' } },
  { id: 'c27', from: 'shadow', to: 'validation', label: 'shadow results', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'fusion-lab/evaluator.py compares challenger and ablation portfolios' }, runtime: { records: 'comparisons' } },
  { id: 'c28', from: 'validation', to: 'promotion', label: 'validated \u2192 promotion', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'promotion-lab controller reads fusion verification; no validated promotion has been observed' } },
  { id: 'c29', from: 'promotion', to: 'fusion', label: 'promotion / rollback', kind: 'feedback', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'fusion-lab/receiver.py consume, apply_rollbacks' }, runtime: { records: 'promotion' } },
  { id: 'c30', from: 'promotion', to: 'findings', label: 'retained findings', kind: 'feedback', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'promotion-lab retains research findings (promotion/knowledge.json)' }, runtime: { records: 'findings' } },
  { id: 'c31', from: 'evaluation', to: 'rehab', label: 'specialist feedback', kind: 'feedback', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'rehabilitation-lab/evolution/feedback.py in this branch; off unless the operator flag exists. The deployed rehabilitation release may not contain the module' }, runtime: { switch: 'specialist feedback intake' } },
  // Relationships found by the production reconciliation; each is recorded as SOURCE or RECORD evidence, never inferred from a shared database.
  { id: 'c32', from: 'regime', to: 'weighting', label: 'regime \u2192 weighting', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'weighting-lab reports consuming regime classifications' }, runtime: { records: 'weighting_integration', match: 'regime', what: 'regime' } },
  { id: 'c33', from: 'evaluation', to: 'promotion', label: 'proposals \u2192 promotion candidates', kind: 'feedback', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'promotion-lab/promotionlab/evolution/questions.py and bundles read Decision Evaluation' } },
  { id: 'c34', from: 'replay', to: 'promotion', label: 'replay evidence \u2192 promotion', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'promotion-lab consumes replay evidence; reported ineligible for promotion' } },
  { id: 'c35', from: 'data_hist', to: 'promotion', label: 'depth evidence \u2192 promotion', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'promotion-lab consumes depth evidence; reported ineligible for promotion' } },
  { id: 'c36', from: 'fusion', to: 'promotion', label: 'Fusion path \u2192 promotion', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'promotion-lab/promotionlab/config.py fusion_db, fusion_code (read-only)' } },
  { id: 'c37', from: 'leverage', to: 'evaluation', label: 'leverage scenarios \u2192 evaluation', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'decision-evaluation evaluates rejections from leverage scenarios when Fusion\u2019s own replay is missing' } },
  { id: 'c38', from: 'central', to: 'fusion', label: 'Benchmark context \u2014 comparison only', kind: 'benchmark', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'fusion-lab/central_view.py: Central decision and outcome used as context and comparison' } },
  { id: 'c39', from: 'investigation', to: 'replay', label: 'investigation \u2192 paired replay', source: { state: 'CONFIRMED_IN_SOURCE', ref: 'paired replay records reference research questions and experiment requests' } },
  { id: 'c40', from: 'findings', to: 'knowledge', label: 'findings \u2192 knowledge policy', kind: 'feedback', source: { state: 'NOT_TRACED', ref: 'transfer of a retained finding into Fusion\u2019s active knowledge policy is unconfirmed; the two systems are separate' } },
];

const isObj = (v) => v && typeof v === 'object';
const U = (r) => (r && r.state === 'ok' && !r.__error && isObj(r.data) ? r.data : null);
const asArr = (v) => (Array.isArray(v) ? v : []);
const ago = (iso) => { const t = Date.parse(iso || ''); return Number.isFinite(t) ? t : null; };
const isNum = (v) => typeof v === 'number' && Number.isFinite(v);
const has = (d, s) => { try { return JSON.stringify(d).toLowerCase().includes(s.toLowerCase()); } catch { return false; } };

const FALLBACK_TEXT = {
  CONSERVATIVE_BASELINE: 'no eligible champion; a conservative baseline was used', NOT_REACHED: 'the decision never reached this stage', KNOWLEDGE_FAIL_OPEN: 'policy missing, stale or empty; fail-open',
  ABLATED: 'disabled for this comparison portfolio', REGIME_EVIDENCE_THIN: 'too little regime-specific evidence', OWN_RISK_MODEL: 'Fusion\u2019s own risk model was used', MISMATCH: 'the input did not match the decision',
};
const fbText = (keys) => keys.map((k) => FALLBACK_TEXT[k] || String(k).toLowerCase().replace(/_/g, ' ')).join('; ');

/** Running status from the component's own publication, then overridden by application-level health. A successful timer is not a healthy application. */
export function runningOf(c, api, facts) {
  const reads = c.pub.map((k) => api[k]).filter(Boolean);
  const ok = reads.filter((r) => U(r));
  const release = (() => { for (const r of ok) { const d = r.data; const v = d.release || d.version || (isObj(d.software) ? d.software.release || d.software.version : d.software); if (typeof v === 'string' && v) return v; } return null; })();
  const base = (() => {
    if (!ok.length) return { status: 'UNKNOWN', detail: reads.some((r) => r.__error || r.state === 'error') ? 'Its publication could not be read.' : (c.pub.length ? 'No publication has been received.' : 'No publication exists for this component (its source file is not published to the dashboard).'), at: null };
    const stale = ok.some((r) => r.freshness?.stale);
    const at = ok.map((r) => r.data.generated_at || r.freshness?.generated_at || null).filter(Boolean).sort().pop() || null;
    if (c.id === 'reasoning' && U(api.cbReasoning)?.has_run === false) return { status: 'UNKNOWN', detail: 'No reasoning model has run. Whether it is switched off is not published.', at };
    if (stale) return { status: 'STALE', detail: 'Its latest publication is past its freshness window.', at };
    return { status: 'HEALTHY_IDLE', detail: 'Publishing on schedule. A run currently in progress is not observable from a publication.', at };
  })();
  const out = { ...base, release };
  if (c.id === 'fusion' && facts.incidents > 0) return { ...out, status: 'DEGRADED', detail: `${facts.incidents} unresolved incident(s).` };
  const h = c.health ? U(api[c.health])?.health : null;
  if (h && h.state && !/^(OK|HEALTHY|GOOD)$/i.test(String(h.state)) && out.status !== 'UNKNOWN') {
    const codes = asArr(h.findings).map((f) => f.code).filter(Boolean);
    return { ...out, status: /FAIL|CRIT/i.test(h.state) ? 'FAILED' : 'DEGRADED', detail: `Application health is ${String(h.state).toLowerCase()}${codes.length ? `: ${codes.join(', ').toLowerCase().replace(/_/g, ' ')}` : ''}. A successful scheduled run does not make the application healthy.` };
  }
  return out;
}

/** Fusion per-decision usage. Available, consulted and influential are three different things. */
function usageRuntime(conn, facts) {
  const u = conn.runtime?.usage;
  if (!u) return null;
  const e = facts.engines?.[u];
  if (e && isNum(e.decisions)) {
    const fbKeys = Object.keys(e.fallbacks || {});
    const fb = fbKeys.length ? `; fallback: ${fbText(fbKeys)}` : '';
    const stale = fbKeys.some((k) => /STALE/i.test(k));
    const ru = facts.rowUsage?.[u];
    const by = ru ? Object.entries(ru.by).map(([k, n]) => `${String(k).toLowerCase()} ${n}`).join(', ') : '';
    if (e.decisions > 0 && e.used > 0) return { status: 'CONSUMPTION_CONFIRMED', detail: `Consulted in ${e.used} of ${e.decisions} recorded decisions${fb}.`, used: e.used, decisions: e.decisions, fallbackKeys: fbKeys };
    if (e.decisions > 0 && ru && ru.available > 0 && !stale) return { status: 'AVAILABLE_UNCONFIRMED', detail: `Input status across ${ru.n} listed decisions: ${by}. Consulted in ${e.used || 0} of ${e.decisions}${fb}. Available is not consulted.`, used: e.used || 0, decisions: e.decisions, available: ru.available, fallbackKeys: fbKeys };
    if (e.decisions > 0) return { status: stale ? 'STALE_INPUT' : 'CONFIGURED', detail: `Read by Fusion but consulted in 0 of ${e.decisions} recorded decisions${by ? ` (input status: ${by})` : ''}${fb}.`, used: 0, decisions: e.decisions, fallbackKeys: fbKeys };
    return { status: 'CONFIGURED', detail: 'No primary decision has been recorded yet.', used: 0, decisions: 0, fallbackKeys: [] };
  }
  const f = facts.freshness?.[u];
  if (f) return { status: /AVAILABLE/.test(String(f.status)) ? 'AVAILABLE_UNCONFIRMED' : 'CONFIGURED', detail: `Fusion reports the input as ${String(f.status).toLowerCase()}; per-decision use is not published.` };
  return null;
}

/** Record-based runtime evidence: the consumer's or the recorder's own publication shows the relationship holding. Identity-matched, never time-proximity. */
function recordsRuntime(conn, api, facts) {
  const k = conn.runtime?.records;
  if (!k) return null;
  const dec = asArr(U(api.fuDecisions)?.items).filter((d) => d.role === 'PRIMARY');
  const reviews = asArr(U(api.deDecisions)?.items);
  const C = (detail) => ({ status: 'CONSUMPTION_CONFIRMED', detail });
  const G = (detail) => ({ status: 'CONFIGURED', detail });
  if (k === 'regime_sources') { const d = U(api.rgHealth); if (!d) return null; return has(d, 'candles_4h') ? C('The regime engine\u2019s own health report lists its 4-hour candle source.') : G('Regime health is published but lists no market-data source.'); }
  if (k === 'members') { const m = facts.members; const n = m ? Object.keys(m).length : 0; if (!n) return null; const mx = Math.max(...Object.values(m).map((x) => x.decisions || 0)); return mx > 0 ? C(`${n} forecast member(s) recorded across up to ${mx} decisions.`) : G('Forecast members are listed but no decision has been recorded.'); }
  if (k === 'weighting_integration') { const d = U(api.wtIntegrations); if (!d) return null; return has(d, conn.runtime.match) ? C(`The weighting engine\u2019s integration report lists ${conn.runtime.what || conn.runtime.match}.`) : null; }
  if (k === 'rejections') { if (!dec.length) return null; const n = dec.filter((d) => d.action !== 'TRADE').length; return n > 0 ? C(`${n} no-trade decision(s) recorded among ${dec.length} listed primary decisions.`) : G(`No no-trade decision among ${dec.length} listed primary decisions.`); }
  if (k === 'executed_trades') { const ov = U(api.fuOverview); const p = asArr(ov?.portfolios).find((x) => x.portfolio_id === ov.primary); const n = p?.metrics?.resolved ?? p?.metrics?.trades; if (!isNum(n)) return null; return n > 0 ? C(`${n} executed trade(s) recorded in the primary portfolio.`) : G('The paper portfolio is operational but reports no executed trade, so execution has not been exercised.'); }
  if (k === 'executed_trades_eval') { const ov = U(api.fuOverview); const p = asArr(ov?.portfolios).find((x) => x.portfolio_id === ov.primary); const n = p?.metrics?.resolved ?? p?.metrics?.trades; if (!isNum(n)) return null; return n > 0 ? null : G('No executed Fusion trade exists, so this path has nothing to evaluate.'); }
  if (k === 'review_match') { if (!dec.length || !U(api.deDecisions)) return null; const fr = reviews.filter((r) => r.source_engine === 'FUSION'); const m = dec.filter((d) => fr.some((r) => r.portfolio_id === d.portfolio && r.asset === d.asset && r.slot === d.slot)).length; return m > 0 ? C(`${m} of ${dec.length} listed primary decisions have a Decision Evaluation review (matched by portfolio, asset and slot).`) : G('No listed primary decision matches a Decision Evaluation review.'); }
  if (k === 'central_reviews') { if (!U(api.deDecisions)) return null; const n = reviews.filter((r) => r.source_engine === 'CENTRAL').length; return n > 0 ? C(`${n} Original Central decision review(s) recorded.`) : G('No Central review is listed.'); }
  if (k === 'questions') { const q = asArr(U(api.deQuestions)?.items); if (!U(api.deQuestions)) return null; const n = q.filter((x) => x.pattern_id).length; return n > 0 ? C(`${n} research question(s) carry an explicit pattern identity.`) : G('No question is linked to a pattern.'); }
  if (k === 'proposals') { const p = asArr(U(api.deLineage)?.items); if (!U(api.deLineage)) return null; const n = p.filter((x) => x.question_id).length; return n > 0 ? C(`${n} correction proposal(s) carry an explicit research-question identity.`) : G('No proposal is linked to a question.'); }
  if (k === 'comparisons') { const ab = asArr(facts.ablations); const ef = facts.effects ? Object.keys(facts.effects).length : 0; if (!ab.length && !ef) return null; return C(`${ab.length} matched ablation comparison(s)${ef ? ` and ${ef} paired-effect record(s)` : ''} recorded.`); }
  if (k === 'promotion') {
    const pm = U(api.pmSummary); const off = U(api.fuCorrections)?.promotion_authorised === false || /OBSERVE|DISABLED|OFF/.test(String(pm?.mode || ''));
    if (!pm && U(api.fuCorrections) === null) return null;
    return off ? { status: 'SHADOW_ONLY', detail: `Automatic promotion is not authorised${pm?.mode ? ` (mode ${String(pm.mode).toLowerCase().replace(/_/g, ' ')})` : ''}; the receiver cannot change Fusion.` } : G('Promotion is authorised but no request has been confirmed as consumed.');
  }
  if (k === 'findings') { const h = asArr(U(api.pmKnowledge)?.history); if (!U(api.pmKnowledge)) return null; return h.length > 0 ? C(`${h.length} finding(s) retained. These are research findings, not active policy.`) : G('No finding has been retained.'); }
  return null;
}

/** Connection status: consumer-side runtime evidence wins; otherwise the source audit; otherwise UNKNOWN. */
export function connectionOf(conn, api, facts) {
  const src = conn.source?.state;
  if (conn.runtime?.integration) {
    const row = asArr(facts.economics?.consumers).find((x) => x.engine === conn.runtime.integration);
    if (row) {
      const off = /DEFAULT_OFF|NOT_ACTIVATED|OBSERVE/.test(row.state);
      return { status: off ? 'SHADOW_ONLY' : 'CONFIGURED', detail: `${row.state.replace(/_/g, ' ').toLowerCase()}. ${row.note || ''}`.trim(), evidence: 'RUNTIME' };
    }
  }
  const rt = usageRuntime(conn, facts) || recordsRuntime(conn, api, facts);
  if (rt) return { ...rt, evidence: 'RUNTIME' };
  if (src === 'NOT_FOUND_IN_SOURCE') return { status: 'DISCONNECTED', detail: conn.source.ref, evidence: 'SOURCE' };
  if (src === 'CONFIRMED_IN_SOURCE') {
    const off = conn.runtime?.switch;
    return { status: 'CONFIGURED', detail: `Present in this source branch: ${conn.source.ref}.${off ? ` Operator switch: ${off}; its state is not published.` : ''} Runtime consumption is not confirmed by any publication, and the deployed release is not verified to contain it.`, evidence: 'SOURCE' };
  }
  return { status: 'UNKNOWN', detail: conn.source?.ref || 'Not audited.', evidence: 'NONE' };
}

const RANK = { CONSUMPTION_CONFIRMED: 0, AVAILABLE_UNCONFIRMED: 1, CONFIGURED: 2, SHADOW_ONLY: 3, STALE_INPUT: 4, INCOMPATIBLE: 5, DISCONNECTED: 6, UNKNOWN: 7 };
const ALIAS = { regime: ['regime'], weighting: ['weighting'], rehabilitation: ['rehabilitation', 'rehab'], risk: ['risk'], execution: ['execution', 'adaptive-execution', 'adaptive_execution'], knowledge: ['knowledge'] };
/** Paired-comparison effects for one engine: the comparison portfolio that removes it, matched decision for decision. */
export function effectFor(c, facts) {
  const key = c.engine || c.id; const al = ALIAS[key] || [key];
  const eff = facts.effects || {};
  const hit = Object.keys(eff).find((id) => al.some((a) => id === `fusion-ablation-no-${a}` || id.endsWith(`-no-${a}`)));
  return hit ? { id: hit, ...eff[hit] } : null;
}

/** Contribution. Consulted is not influential: only a recorded paired effect says more than NOT_MEASURABLE. Nothing here says an effect was good or bad. */
function contributionOf(c, outgoing, facts) {
  if (c.id === 'fusion') return { status: 'NOT_MEASURABLE', detail: 'Fusion decides; its contribution is the portfolio result, judged by independent verification.' };
  const conf = outgoing.find((x) => x.conn.status === 'CONSUMPTION_CONFIRMED');
  const ef = effectFor(c, facts);
  if (ef && ef.matched > 0) {
    const txt = `Compared with the portfolio that removes it, across ${ef.matched} matched decisions: forecast changed ${ef.forecast_changed}, uncertainty changed ${ef.uncertainty_changed}, final action changed ${ef.action_changed}, size changed ${ef.size_changed}. This counts differences, not financial results.`;
    const caveat = conf ? '' : ' It was not consulted with live evidence on this path, so any difference reflects the fallback path, not a working component.';
    const status = ef.action_changed > 0 ? 'DECISION_CHANGED' : ef.forecast_changed > 0 ? 'FORECAST_CHANGED' : ef.uncertainty_changed > 0 ? 'UNCERTAINTY_CHANGED' : ef.size_changed > 0 ? 'RISK_CHANGED' : null;
    if (status) return { status, detail: txt + caveat };
    return conf ? { status: 'CONSULTED_NO_OBSERVED_EFFECT', detail: txt } : { status: 'NOT_MEASURABLE', detail: `${txt} It was not consulted, so no effect is expected.` };
  }
  if (!outgoing.length) return { status: 'NOT_MEASURABLE', detail: 'No outgoing connection is defined for this component.' };
  if (outgoing.some((x) => x.conn.status === 'SHADOW_ONLY') && !conf) return { status: 'SHADOW_ONLY', detail: 'It runs, but its output is not applied to Fusion\u2019s decisions.' };
  if (outgoing.every((x) => x.conn.status === 'DISCONNECTED')) return { status: 'NOT_MEASURABLE', detail: 'No consumer was found in source, so it cannot be changing a decision. (Not IGNORED: nothing reads it to ignore it.)' };
  if (conf) {
    const emptyPolicy = asArr(conf.conn.fallbackKeys).some((k) => /EMPTY|NO_ACTIVE|ZERO|FAIL_OPEN/i.test(k));
    if (emptyPolicy) return { status: 'CONSULTED_NO_OBSERVED_EFFECT', detail: `Consulted, but the policy supplied nothing to apply: ${conf.conn.detail}` };
    return { status: 'NOT_MEASURABLE', detail: `Consulted: ${conf.conn.detail} No paired comparison for it is published, so whether it changed a decision is unknown.` };
  }
  return { status: 'NOT_MEASURABLE', detail: 'No consumer-side record shows its output being used.' };
}

const CONCLUSION = (s) => {
  const x = String(s || '').toUpperCase();
  if (!x) return null;
  if (/VALIDATED|VERIFIED/.test(x) && !/NOT_|UN/.test(x)) return 'VALIDATED_IMPROVEMENT';
  if (/DETERIOR|WORSE/.test(x)) return 'DETERIORATION';
  if (/NO_MEASURABLE|NOT_DISTINGUISHABLE|EQUIVALENT/.test(x)) return 'NO_MEASURABLE_IMPROVEMENT';
  if (/PRELIMINARY/.test(x)) return 'PRELIMINARY_IMPROVEMENT';
  if (/INSUFFICIENT|COLLECTING|AWAIT/.test(x)) return 'INSUFFICIENT_EVIDENCE';
  return null;
};

/** Improvement comes only from an independent evaluation conclusion. Uptime, activity counts and hypothesis counts are never used. */
function improvementOf(c, facts) {
  if (c.id === 'fusion' || c.id === 'validation') {
    const v = CONCLUSION(facts.verification?.conclusion);
    return { status: v || 'NOT_EVALUATED', detail: facts.verification ? `Independent verification: ${String(facts.verification.conclusion || 'no conclusion').replace(/_/g, ' ').toLowerCase()}. A conclusion needs ${facts.verification.requirements?.min_matched_for_conclusion ?? 'an unpublished number of'} matched opportunities and ${facts.verification.requirements?.min_prospective_weeks_validated ?? 'an unpublished number of'} prospective weeks.` : 'No verification has been published.' };
  }
  if (c.engine) {
    const ab = asArr(facts.ablations).find((a) => asArr(ALIAS[c.engine] || [c.engine]).some((x) => a.component === `no-${x}`));
    if (ab) return { status: CONCLUSION(ab.conclusion) || 'INSUFFICIENT_EVIDENCE', detail: `Matched ablation (Fusion without it): ${ab.matched} matched, ${String(ab.conclusion).replace(/_/g, ' ').toLowerCase()}.` };
  }
  if (c.id === 'promotion') {
    const v = CONCLUSION(facts.promotion?.overall_verdict);
    return { status: v || 'NOT_EVALUATED', detail: facts.promotion ? `Promotion verdict: ${String(facts.promotion.overall_verdict || 'none').replace(/_/g, ' ').toLowerCase()}.` : 'No promotion summary has been published.' };
  }
  return { status: 'NOT_EVALUATED', detail: 'No independent evaluation of this component is published.' };
}

/** Per-engine input status and consultation counted from the per-decision usage rows of the listed primary decisions. */
export function rowUsageOf(api) {
  const items = asArr(U(api.fuDecisions)?.items).filter((d) => d.role === 'PRIMARY');
  if (!items.length) return null;
  const out = {};
  for (const d of items) for (const e of asArr(d.engines)) {
    const r = out[e.engine] || (out[e.engine] = { n: 0, available: 0, used: 0, by: {} });
    r.n += 1; r.by[e.status] = (r.by[e.status] || 0) + 1; if (e.status === 'AVAILABLE') r.available += 1; if (e.used) r.used += 1;
  }
  return out;
}

/** Collect the runtime facts the derivation reads. Everything is optional. */
export function factsOf(api) {
  const contrib = U(api.fuContrib);
  const status = U(api.fuStatus);
  return {
    engines: contrib?.engines || null,
    members: contrib?.members || null,
    effects: contrib?.effects || null,
    ablations: contrib?.ablations || [],
    freshness: status?.source_freshness || null,
    incidents: U(api.fuHealth)?.unresolved_incidents ?? 0,
    verification: U(api.fuVerify),
    promotion: U(api.pmSummary),
    economics: U(api.ecIntegration),
    rowUsage: rowUsageOf(api),
  };
}

/** Derive every component and connection status from the publications. */
export function deriveArchitecture(api) {
  const facts = factsOf(api || {});
  const conns = CONNECTIONS.map((c) => ({ ...c, conn: connectionOf(c, api || {}, facts) }));
  const components = COMPONENTS.map((c) => {
    const out = conns.filter((x) => x.from === c.id).map((x) => ({ id: x.id, conn: x.conn }));
    const inn = conns.filter((x) => x.to === c.id);
    const run = runningOf(c, api || {}, facts);
    const best = out.slice().sort((a, b) => RANK[a.conn.status] - RANK[b.conn.status])[0];
    const contrib = contributionOf(c, out, facts);
    const imp = improvementOf(c, facts);
    return { ...c, running: run, connected: best ? { status: best.conn.status, detail: best.conn.detail } : { status: 'UNKNOWN', detail: 'No outgoing connection is defined.' }, contributing: contrib, improving: imp, outgoing: out.map((x) => x.id), incoming: inn.map((x) => x.id) };
  });
  const gaps = conns.filter((x) => x.conn.status !== 'CONSUMPTION_CONFIRMED').map((x) => ({
    id: x.id, from: x.from, to: x.to, label: x.label, status: x.conn.status, detail: x.conn.detail,
    kind: x.conn.status === 'DISCONNECTED' ? 'MISSING_INTEGRATION' : x.conn.status === 'SHADOW_ONLY' ? 'SHADOW_BY_DESIGN' : 'MISSING_OBSERVABILITY',
    consequence: x.conn.status === 'DISCONNECTED' ? `The output of ${x.from} cannot be changing ${x.to}\u2019s behaviour.` : x.conn.status === 'SHADOW_ONLY' ? 'Research is performed but is not applied to decisions.' : 'The connection may exist, but no publication proves that the consumer used it.',
  }));
  const count = (f) => components.filter(f).length;
  const summary = {
    components: components.length,
    publishing: count((c) => c.running.status === 'HEALTHY_IDLE'),
    degraded: count((c) => ['DEGRADED', 'FAILED'].includes(c.running.status)),
    stale: count((c) => c.running.status === 'STALE'),
    unknown: count((c) => c.running.status === 'UNKNOWN'),
    connections: conns.length,
    confirmed: conns.filter((x) => x.conn.status === 'CONSUMPTION_CONFIRMED').length,
    configured: conns.filter((x) => ['CONFIGURED', 'AVAILABLE_UNCONFIRMED', 'STALE_INPUT'].includes(x.conn.status)).length,
    shadow: conns.filter((x) => x.conn.status === 'SHADOW_ONLY').length,
    disconnected: conns.filter((x) => x.conn.status === 'DISCONNECTED').length,
    untraced: conns.filter((x) => x.conn.status === 'UNKNOWN').length,
    validatedImprovement: count((c) => c.improving.status === 'VALIDATED_IMPROVEMENT'),
  };
  return { components, connections: conns, gaps, summary, facts };
}

/** Components and connections that take part in one recorded decision, from its recorded engine-usage rows. */
export function decisionPath(decision) {
  const used = {}; const missing = {};
  for (const e of asArr(decision?.engines)) {
    if (e.used) used[e.engine] = e; else missing[e.engine] = e;
  }
  return { used, missing };
}

export const ALL_STATUS_TEXT = (s) => String(s || '').replace(/_/g, ' ').toLowerCase();
export { asArr, U, ago };
