// Navigation model. Page ids that already existed keep their ids so saved links and tests keep working.
// An item may carry a preset (a pre-filtered view of the same page) and a dot that reflects live/stale state.
const LEGACY_NAV = [
  { group: 'Overview', items: [
    { id: 'command', label: 'Research Command Center' }, { id: 'intel_overview', label: 'Intelligence Engines' }, { id: 'activity', label: 'Live Activity' }, { id: 'health', label: 'System Health' }] },
  { group: 'Research', items: [
    { id: 'hypotheses', label: 'Hypothesis Engine' }, { id: 'experiments', label: 'Experiments' }, { id: 'findings', label: 'Findings' }, { id: 'knowledge', label: 'Knowledge Registry' }] },
  { group: 'Analytical Models', items: [
    { id: 'analytical', label: 'Model Registry' },
    { id: 'analytical', label: 'Statistical Models', preset: 'statistical' }, { id: 'analytical', label: 'Machine Learning Models', preset: 'machine_learning' },
    { id: 'analytical', label: 'Market Structure', preset: 'structure' }, { id: 'analytical', label: 'Market Regime', preset: 'market_regime' },
    { id: 'analytical', label: 'Technical Analysis', preset: 'technical' }, { id: 'mlengine', label: 'ML Engine' }] },
  { group: 'Central Intelligence', items: [
    { id: 'central', label: 'Intelligence Overview' }, { id: 'central_decisions', label: 'Decision History' },
    { id: 'central_contrib', label: 'Model Contributions' }, { id: 'knowledge_integration', label: 'Knowledge Integration' }] },
  { group: 'Paper Trading', items: [
    { id: 'pt_overview', label: 'Portfolio Overview' }, { id: 'pt_positions', label: 'Open Positions' }, { id: 'pt_trades', label: 'Trade History' },
    { id: 'pt_risk', label: 'Risk and Leverage' }, { id: 'pt_post', label: 'Trade Postmortems' }] },
  { group: 'Performance & Learning', items: [
    { id: 'intelligence', label: 'Intelligence Performance' }, { id: 'mllearning', label: 'ML Improvement' }, { id: 'analearn', label: 'Analytical Improvement' },
    { id: 'hyp_improve', label: 'Hypothesis Improvement' }, { id: 'compare', label: 'Model Comparison' }, { id: 'history', label: 'Learning History' },
    { id: 'mistakes', label: 'Mistake Analysis' }, { id: 'performance', label: 'Quantitative Metrics' }] },
  { group: 'Model Rehabilitation', items: [
    { id: 'rehab_overview', label: 'Rehabilitation Overview' }, { id: 'rehab_models', label: 'Rehabilitation Models' }, { id: 'rehab_candidates', label: 'Candidate Models' },
    { id: 'rehab_compare', label: 'Before and After' }, { id: 'rehab_learning', label: 'What JEV Learned' }, { id: 'rehab_verify', label: 'Improvement Verification' },
    { id: 'rehab_engine', label: 'Engine Health' }] },
  { group: 'Dynamic Model Weighting', items: [
    { id: 'wt_overview', label: 'Weighting Overview' }, { id: 'wt_weights', label: 'Model Weights' }, { id: 'wt_reliability', label: 'Reliability and Redundancy' },
    { id: 'wt_regimes', label: 'Regime Weighting' }, { id: 'wt_compare', label: 'Policy Comparison' }, { id: 'wt_diagnostics', label: 'Preliminary Diagnostics' },
    { id: 'wt_netroi', label: 'Net ROI vs Central' }, { id: 'wt_learning', label: 'What JEV Learned' },
    { id: 'wt_engine', label: 'Engine Health' }] },
  { group: 'Risk & Capital Intelligence', items: [
    { id: 'rk_overview', label: 'Risk Overview' }, { id: 'rk_current', label: 'Current Risk Decisions' }, { id: 'rk_leverage', label: 'Leverage Evidence' },
    { id: 'rk_allocation', label: 'Capital Allocation' }, { id: 'rk_drawdown', label: 'Drawdown Protection' }, { id: 'rk_compare', label: 'Policy Comparison' },
    { id: 'rk_trades', label: 'Trade Review' }, { id: 'rk_learning', label: 'What JEV Learned' }, { id: 'rk_engine', label: 'Engine Health' }] },
  { group: 'Entry & Exit Intelligence', items: [
    { id: 'ex_overview', label: 'Execution Overview' }, { id: 'ex_entry', label: 'Entry Intelligence' }, { id: 'ex_exit', label: 'Exit Intelligence' },
    { id: 'ex_replay', label: 'Interactive Trade Replay' }, { id: 'ex_leverage', label: 'Leverage & Margin Simulation' }, { id: 'ex_policies', label: 'Policy Leaderboard' },
    { id: 'ex_missed', label: 'Missed and Avoided' }, { id: 'ex_learning', label: 'What JEV Learned' }, { id: 'ex_engine', label: 'Engine Health' }] },
  { group: 'Market Regime Intelligence', items: [
    { id: 'mr_overview', label: 'Regime Overview' }, { id: 'mr_timeline', label: 'Regime Timeline' }, { id: 'mr_transitions', label: 'Transition Intelligence' },
    { id: 'mr_models', label: 'Model Performance by Regime' }, { id: 'mr_integration', label: 'Four-Engine Integration' }, { id: 'mr_risk', label: 'Risk & Leverage by Regime' },
    { id: 'mr_trades', label: 'Trade Execution by Regime' }, { id: 'mr_learning', label: 'Autonomous Learning' }, { id: 'mr_eval', label: 'Improvement Evaluation' },
    { id: 'mr_health', label: 'Engine Health' }] },
  { group: 'Central Decision Fusion', items: [
    { id: 'fu_overview', label: 'Command Center' }, { id: 'fu_compare', label: 'Central vs Fusion' }, { id: 'fu_positions', label: 'Live Paper Positions' },
    { id: 'fu_trades', label: 'Trade History' }, { id: 'fu_decisions', label: 'Decision Intelligence' }, { id: 'fu_contrib', label: 'Five-Engine Contributions' },
    { id: 'fu_leverage', label: 'Leverage and Capital' }, { id: 'fu_missed', label: 'Missed Opportunities' }, { id: 'fu_mistakes', label: 'Mistake Intelligence' },
    { id: 'fu_learning', label: 'Autonomous Learning' }, { id: 'fu_verify', label: 'Independent Verification' }, { id: 'fu_health', label: 'System Health' }] },
  { group: 'Leverage & Margin Intelligence', items: [
    { id: 'lv_overview', label: 'Exploration Overview' }, { id: 'lv_leverage', label: 'Leverage Performance' }, { id: 'lv_heatmap', label: 'Leverage and Margin Heatmap' },
    { id: 'lv_margin', label: 'Dynamic Margin Intelligence' }, { id: 'lv_opps', label: 'Trade Opportunity Explorer' }, { id: 'lv_liq', label: 'Liquidation Intelligence' },
    { id: 'lv_portfolios', label: 'Portfolio Competition' }, { id: 'lv_regimes', label: 'Market Regime Performance' }, { id: 'lv_mistakes', label: 'Mistake Intelligence' },
    { id: 'lv_learning', label: 'Autonomous Learning' }, { id: 'lv_verify', label: 'Independent Improvement Verification' }, { id: 'lv_coverage', label: 'Exploration Coverage' },
    { id: 'lv_health', label: 'System Health' }] },
  { group: 'Decision Evaluation', items: [
    { id: 'de_overview', label: 'Decision Evaluation' }, { id: 'de_abstention', label: 'Opportunity & Abstention Intelligence' },
    { id: 'de_learning', label: 'Autonomous Learning & Evolution' }, { id: 'de_verify', label: 'Independent Improvement Verification' }] },
  { group: 'Historical Replay & Learning', items: [
    { id: 'rp_overview', label: 'Replay Overview' }, { id: 'rp_coverage', label: 'Historical Coverage & Evidence' }, { id: 'rp_experiments', label: 'Experiments & Portfolios' },
    { id: 'rp_parity', label: 'Historical-to-Live Parity' }, { id: 'rp_verify', label: 'Independent Improvement Verification' }, { id: 'rp_health', label: 'Replay Health & Incidents' }] },
  { group: 'Autonomous Evolution & Promotion', items: [
    { id: 'pm_overview', label: 'Autonomous Intelligence Overview' }, { id: 'pm_knowledge', label: 'Knowledge Transfer Center' }, { id: 'pm_pipeline', label: 'Candidate Pipeline' },
    { id: 'pm_champions', label: 'Fusion Champion History' }, { id: 'pm_evidence', label: 'Promotion Evidence' }, { id: 'pm_lineage', label: 'Learning & Correction Lineage' },
    { id: 'pm_rollback', label: 'Automatic Rollback Monitor' }, { id: 'pm_improvement', label: 'Autonomous Improvement Verification' }, { id: 'pm_health', label: 'Controller Health & Audit' }] },
  { group: 'Trade Economics Intelligence', items: [
    { id: 'ec_overview', label: 'Economics Overview' }, { id: 'ec_ev', label: 'Expected Value Explorer' }, { id: 'ec_rejected', label: 'Why Trades Were Rejected' },
    { id: 'ec_calibration', label: 'Probability Calibration' }, { id: 'ec_mistakes', label: 'Mistakes & Corrections' }, { id: 'ec_challengers', label: 'Challenger Comparison' },
    { id: 'ec_verify', label: 'Independent Verification' }] },
  { group: 'Validation & Infrastructure', items: [
    { id: 'verify', label: 'Independent Verification' }, { id: 'coverage', label: 'Data Coverage' }, { id: 'workers', label: 'Collectors & Workers' },
    { id: 'resources', label: 'Research Resources' }, { id: 'models', label: 'LLM Evaluations' }] },
];


// V3: the Research Lab is organised around how JEV operates -- one central brain, specialised agents, paper portfolios, research, learning, benchmarks and health.
// Presentation-layer only: page ids, API routes and data contracts are unchanged, so every V2 link and test keeps working. Every V2 page is still reachable.
const take = (name, skip = []) => LEGACY_NAV.find((g) => g.group === name).items.filter((it) => !skip.includes(it.id));
// A sub-list heading may be shown under its V3 name (the legacy engine name is kept in the title tooltip text of the page itself).
const headed = (name, shown, skip = []) => [{ heading: shown || name, engine: name }, ...take(name, skip)];
const only = (name, ids) => LEGACY_NAV.find((g) => g.group === name).items.filter((it) => ids.includes(it.id));
const relabel = (items, map) => items.map((it) => (map[it.id] ? { ...it, label: map[it.id] } : it));
// Alignment release: twelve sections that follow JEV's actual workflow. Every legacy page id appears exactly once, so every saved link, route and deep link still works.
// Presentation only: no page, route or data contract is removed or changed.
export const NAV = [
  { group: '01 Executive Overview', items: [{ id: 'ux_executive', label: 'Executive Intelligence' }, { id: 'wf_workflow', label: 'Live Intelligence Workflow' }, ...only('Overview', ['command', 'intel_overview'])] },
  { group: '02 Market Data', items: [...take('Validation & Infrastructure', ['verify', 'models'])] },
  { group: '03 AI Research', items: [...take('Research'), { id: 'ux_campaign', label: 'Historical Campaign' }, ...only('Performance & Learning', ['hyp_improve'])] },
  { group: '04 Specialist Agents', items: [{ id: 'ux_registry', label: 'Agent Directory' }, { id: 'ux_specialists', label: 'Specialist Profiles' }, { id: 'cb_agents', label: 'Specialist Accountability' }, ...headed('Analytical Models', 'Agent Performance'),
    ...only('Performance & Learning', ['mllearning', 'analearn']), ...headed('Market Regime Intelligence', 'Market Regime Specialist'), ...headed('Model Rehabilitation', 'Specialist Improvement')] },
  { group: '05 Central Brain', items: [{ id: 'ux_decisions', label: 'Decision Explorer' }, { id: 'cb_reasoning', label: 'Reasoning & Deliberation' },
    { heading: 'JEV Central Brain', engine: 'Central Decision Fusion' }, ...relabel(take('Central Decision Fusion'), { fu_overview: 'Brain Overview', fu_compare: 'Original Central vs JEV Brain', fu_positions: 'Main Portfolio Positions', fu_decisions: 'Decision Intelligence', fu_contrib: 'Specialist Recommendations & Contributions' }),
    ...headed('Dynamic Model Weighting', 'Dynamic Weighting')] },
  { group: '06 Trade Management', items: [...headed('Trade Economics Intelligence', 'Trade Economics'), ...headed('Risk & Capital Intelligence', 'Risk & Capital'), ...headed('Leverage & Margin Intelligence', 'Leverage & Margin'), ...headed('Entry & Exit Intelligence', 'Entry & Exit')] },
  { group: '07 Paper Trading', items: [...take('Paper Trading')] },
  { group: '08 Performance Evaluation', items: [...headed('Decision Evaluation', 'Decision Review & Evaluation'), ...only('Performance & Learning', ['intelligence', 'compare', 'mistakes', 'performance'])] },
  { group: '09 Autonomous Learning', items: [{ id: 'ux_lifecycle', label: 'Learning Lifecycle' }, { id: 'ux_correction_flow', label: 'Correction Pipeline' }, { id: 'cb_learning', label: 'Learning Loop' }, ...only('Performance & Learning', ['history']),
    ...headed('Historical Replay & Learning'), ...headed('Autonomous Evolution & Promotion', 'Validated Improvements', ['pm_knowledge'])] },
  { group: '10 Knowledge & Skills', items: [{ id: 'ux_research_flow', label: 'Research to Knowledge' }, ...only('Central Intelligence', ['knowledge_integration']), ...only('Autonomous Evolution & Promotion', ['pm_knowledge'])] },
  { group: '11 Independent Verification', items: [...only('Validation & Infrastructure', ['verify']), { heading: 'Original Central \u2014 Benchmark' }, ...take('Central Intelligence', ['knowledge_integration'])] },
  { group: '12 System Health', items: [{ id: 'ux_health', label: 'Data & Infrastructure Health' }, { id: 'ux_release', label: 'Installed Release' }, ...only('Overview', ['activity', 'health']), ...only('Validation & Infrastructure', ['models'])] },
];

export const keyOf = (it) => (it.preset ? `${it.id}:${it.preset}` : it.id);
export const FLAT = NAV.flatMap((g) => g.items.filter((it) => it.id).map((it) => ({ ...it, group: g.group, key: keyOf(it) })));
export const DEFAULT_PAGE = 'command';

/** Filters a nav preset applies to the model registry (server-side filter parameters). */
export const PRESETS = {
  statistical: { family: 'statistical' },
  machine_learning: { family: 'machine_learning' },
  structure: { q: 'struct-' },
  market_regime: { family: 'market_regime' },
  technical: { family: 'technical' },
};
export const PRESET_NOTE = {
  structure: 'Market-structure engine models (structure, support/resistance, volume reference and trend-state transition). Transition models also appear under Market Regime.',
  technical: 'Technical-analysis family: directional feature tests plus the market-structure, support/resistance and volume-reference models.',
};

// Endpoint for each data key a page can ask for.
export const API = {
  summary: '/api/research/analytical-models/summary', portfolios: '/api/research/portfolios', central: '/api/research/central', hyp: '/api/research/hypothesis-engine',
  learning: '/api/research/learning', ops: '/api/research/ops', validation: '/api/research/model-validation', improvement: '/api/research/model-improvement',
  mlengine: '/api/research/ml-engine', resources: '/api/research/resources', sources: '/api/research/data-sources',
  release: '/api/research/release/installed',
  rehabSummary: '/api/research/rehabilitation/summary', rehabStatus: '/api/research/rehabilitation/status', rehabModels: '/api/research/rehabilitation/models?limit=200',
  rehabCandidates: '/api/research/rehabilitation/candidates?limit=200', rehabLearning: '/api/research/rehabilitation/learning', rehabPerf: '/api/research/rehabilitation/performance',
  rehabIncidents: '/api/research/rehabilitation/incidents',
  wtSummary: '/api/research/weighting/summary', wtStatus: '/api/research/weighting/status', wtCurrent: '/api/research/weighting/current',
  wtReliability: '/api/research/weighting/reliability', wtCorr: '/api/research/weighting/correlations', wtRegimes: '/api/research/weighting/regimes',
  wtPolicies: '/api/research/weighting/policies?limit=200', wtComparisons: '/api/research/weighting/comparisons', wtLearning: '/api/research/weighting/learning',
  wtPerf: '/api/research/weighting/performance', wtDiag: '/api/research/weighting/diagnostics', wtNet: '/api/research/weighting/netpaper', wtIntegrations: '/api/research/weighting/integrations', wtIncidents: '/api/research/weighting/incidents',
  rkSummary: '/api/research/risk/summary', rkStatus: '/api/research/risk/status', rkCurrent: '/api/research/risk/current', rkLeverage: '/api/research/risk/leverage',
  rkAllocation: '/api/research/risk/allocation', rkPortfolios: '/api/research/risk/portfolios', rkDrawdown: '/api/research/risk/drawdown', rkComparisons: '/api/research/risk/comparisons',
  rkLearning: '/api/research/risk/learning', rkIncidents: '/api/research/risk/incidents', rkTrades: '/api/research/risk/trades',
  exSummary: '/api/research/execution/summary', exStatus: '/api/research/execution/status', exOpportunities: '/api/research/execution/opportunities',
  exEntries: '/api/research/execution/entries', exExits: '/api/research/execution/exits', exSimulations: '/api/research/execution/simulations',
  exPolicies: '/api/research/execution/policies', exComparisons: '/api/research/execution/comparisons', exLearning: '/api/research/execution/learning',
  exIncidents: '/api/research/execution/incidents', exTrades: '/api/research/execution/trades',
  rgSummary: '/api/research/regime/summary', rgCurrent: '/api/research/regime/current', rgTimeline: '/api/research/regime/timeline', rgTransitions: '/api/research/regime/transitions',
  rgForecasts: '/api/research/regime/forecasts', rgModels: '/api/research/regime/models', rgRisk: '/api/research/regime/risk', rgExecution: '/api/research/regime/execution',
  rgTrades: '/api/research/regime/trades', rgLearning: '/api/research/regime/learning', rgExperiments: '/api/research/regime/experiments', rgEvaluation: '/api/research/regime/evaluation',
  rgIntegrations: '/api/research/regime/integrations', rgHealth: '/api/research/regime/health',
  fuStatus: '/api/research/fusion/status', fuOverview: '/api/research/fusion/overview', fuPortfolios: '/api/research/fusion/portfolios', fuComparison: '/api/research/fusion/comparison',
  fuPositions: '/api/research/fusion/positions?limit=200', fuTrades: '/api/research/fusion/trades?limit=200', fuDecisions: '/api/research/fusion/decisions?limit=200',
  fuContrib: '/api/research/fusion/contributions', fuLeverage: '/api/research/fusion/leverage', fuMissed: '/api/research/fusion/missed', fuMistakes: '/api/research/fusion/mistakes',
  cbBrain: '/api/research/fusion/brain', cbReasoning: '/api/research/fusion/brain-reasoning', cbSpecialists: '/api/research/fusion/brain-specialists',
  fuLearning: '/api/research/fusion/learning', fuCorrections: '/api/research/fusion/corrections', fuVerify: '/api/research/fusion/verification', fuHealth: '/api/research/fusion/health',
  lvSummary: '/api/research/leverage/summary', lvCoverage: '/api/research/leverage/coverage', lvOpps: '/api/research/leverage/opportunities?limit=300',
  lvPerf: '/api/research/leverage/leverage-performance', lvMargin: '/api/research/leverage/margin-performance', lvHeat: '/api/research/leverage/heatmap',
  lvNotional: '/api/research/leverage/fixed-notional', lvEqual: '/api/research/leverage/equal-risk', lvLiq: '/api/research/leverage/liquidations', lvRegimes: '/api/research/leverage/regimes',
  lvPortfolios: '/api/research/leverage/portfolios', lvEquity: '/api/research/leverage/equity', lvLearning: '/api/research/leverage/learning', lvMistakes: '/api/research/leverage/mistakes',
  lvChallengers: '/api/research/leverage/challengers', lvExperiments: '/api/research/leverage/experiments', lvPromotions: '/api/research/leverage/promotions',
  lvRollbacks: '/api/research/leverage/rollbacks', lvEval: '/api/research/leverage/evaluation', lvVersions: '/api/research/leverage/versions', lvHealth: '/api/research/leverage/health',
  deSummary: '/api/research/decision-evaluation/summary', deDecisions: '/api/research/decision-evaluation/decisions?limit=300', deAbstentions: '/api/research/decision-evaluation/abstentions',
  deThresholds: '/api/research/decision-evaluation/thresholds', dePatterns: '/api/research/decision-evaluation/patterns', deQuestions: '/api/research/decision-evaluation/questions',
  deEvolution: '/api/research/decision-evaluation/evolution', deVerification: '/api/research/decision-evaluation/verification', deHealth: '/api/research/decision-evaluation/health', deLineage: '/api/research/decision-evaluation/lineage',
  rpSummary: '/api/research/replay/summary', rpCoverage: '/api/research/replay/coverage', rpExperiments: '/api/research/replay/experiments', rpParity: '/api/research/replay/parity',
  rpVerification: '/api/research/replay/verification', rpIncidents: '/api/research/replay/incidents',
  pmSummary: '/api/research/promotion/summary', pmHealth: '/api/research/promotion/health', pmKnowledge: '/api/research/promotion/knowledge', pmCandidates: '/api/research/promotion/candidates',
  pmEvidence: '/api/research/promotion/evidence', pmChampions: '/api/research/promotion/champions', pmRollbacks: '/api/research/promotion/rollbacks', pmLineage: '/api/research/promotion/lineage',
  pmImprovement: '/api/research/promotion/improvement', pmAudit: '/api/research/promotion/audit', pmIntegrity: '/api/research/promotion/integrity',
  ecSummary: '/api/research/economics/summary', ecHealth: '/api/research/economics/health', ecDecisions: '/api/research/economics/decisions', ecExpectedValue: '/api/research/economics/expected-value',
  ecCalibration: '/api/research/economics/calibration', ecAbstentions: '/api/research/economics/abstentions', ecMistakes: '/api/research/economics/mistakes',
  ecChallengers: '/api/research/economics/challengers', ecCosts: '/api/research/economics/costs', ecComparisons: '/api/research/economics/comparisons', ecActions: '/api/research/economics/actions', ecIntegration: '/api/research/economics/integration', ecProvenance: '/api/research/economics/provenance',
  hcSummary: '/api/research/campaign/summary', hcBatches: '/api/research/campaign/batches', hcAccuracy: '/api/research/campaign/accuracy', hcHoldout: '/api/research/campaign/holdout',
  hypotheses: '/api/research/hypotheses?limit=200', models: '/api/research/analytical-models?limit=200',
};
