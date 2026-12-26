// Page registry: which data each page needs and which renderer draws it. Pages not listed here are the original views
// handled by the controller (activity, hypotheses, experiments, findings, analytical, mlengine, models, intelligence, ...).
import { commandCenter } from './command.js';
import { centralOverview, centralDecisions, centralContributions, knowledgeRegistry, knowledgeIntegration } from './pages-central.js';
import { portfolioOverview, positions, trades, risk, postmortems } from './pages-paper.js';
import { hypothesisImprovement, modelComparison, learningHistory, mistakeAnalysis } from './pages-learning.js';
import { coverage, workers, resources, verify } from './pages-infra.js';
import { rehabOverview, rehabModels, rehabCandidates, rehabComparison, rehabLearning, rehabVerify, rehabEngine } from './pages-rehab.js';
import { wtOverview, wtWeights, wtReliability, wtRegimes, wtCompare, wtDiagnostics, wtNetRoi, wtLearning, wtEngine } from './pages-weighting.js';
import { exOverview, exEntry, exExit, exReplay, exLeverage, exPolicies, exMissed, exLearning, exEngine } from './pages-execution.js';
import { rkOverview, rkCurrent, rkLeverage, rkAllocation, rkDrawdown, rkCompare, rkTrades, rkLearning, rkEngine } from './pages-risk.js';
import { mrOverview, mrTimeline, mrTransitions, mrModels, mrIntegration, mrRisk, mrTrades, mrLearning, mrEvaluation, mrHealth } from './pages-regime.js';
import { intelOverview } from './pages-intelligence.js';
import { renderImprovement } from './render-models.js';

export const PAGES = {
  command: { needs: ['summary', 'portfolios', 'central', 'hyp', 'learning', 'ops', 'validation'], render: commandCenter },
  intel_overview: { needs: ['rehabSummary', 'rehabStatus', 'wtSummary', 'wtStatus', 'rkSummary', 'rkStatus', 'exSummary', 'exStatus', 'rgSummary', 'rgHealth', 'central', 'wtNet', 'rehabLearning', 'wtLearning', 'rkLearning', 'exLearning', 'rgLearning'], render: intelOverview },
  health: { needs: ['ops', 'resources', 'sources'], render: (c) => workers(c) + resources(c) },
  knowledge: { needs: ['central'], render: knowledgeRegistry },
  central: { needs: ['central', 'learning'], render: centralOverview },
  central_decisions: { needs: ['central'], render: centralDecisions },
  central_contrib: { needs: ['central', 'learning'], render: centralContributions },
  knowledge_integration: { needs: ['central', 'learning'], render: knowledgeIntegration },
  pt_overview: { needs: ['portfolios', 'central'], render: portfolioOverview },
  pt_positions: { needs: ['portfolios'], render: positions },
  pt_trades: { needs: ['portfolios'], render: trades },
  pt_risk: { needs: ['portfolios', 'central'], render: risk },
  pt_post: { needs: ['portfolios'], render: postmortems },
  hyp_improve: { needs: ['hyp'], render: hypothesisImprovement },
  compare: { needs: ['learning', 'improvement'], render: (c) => modelComparison(c) + (c.api.improvement ? `<div class="rl-sec-title rl-spaced">Registry comparison and improvement analytics</div>${renderImprovement(c.api.improvement)}` : '') },
  history: { needs: ['learning', 'portfolios', 'central', 'hyp', 'hypotheses', 'models'], render: learningHistory },
  mistakes: { needs: ['learning', 'improvement'], render: mistakeAnalysis },
  coverage: { needs: ['ops'], render: coverage },
  workers: { needs: ['ops'], render: workers },
  resources: { needs: ['ops', 'resources', 'sources'], render: resources },
  rehab_overview: { needs: ['rehabSummary'], render: rehabOverview },
  rehab_models: { needs: ['rehabModels', 'rehabCandidates'], render: rehabModels },
  rehab_candidates: { needs: ['rehabCandidates'], render: rehabCandidates },
  rehab_compare: { needs: ['rehabCandidates'], render: rehabComparison },
  rehab_learning: { needs: ['rehabLearning'], render: rehabLearning },
  rehab_verify: { needs: ['rehabPerf'], render: rehabVerify },
  rehab_engine: { needs: ['rehabStatus', 'rehabIncidents'], render: rehabEngine },
  wt_overview: { needs: ['wtSummary', 'wtCurrent'], render: wtOverview },
  wt_weights: { needs: ['wtCurrent'], render: wtWeights },
  wt_reliability: { needs: ['wtReliability', 'wtCorr'], render: wtReliability },
  wt_regimes: { needs: ['wtRegimes'], render: wtRegimes },
  wt_compare: { needs: ['wtPolicies', 'wtComparisons'], render: wtCompare },
  wt_diagnostics: { needs: ['wtDiag'], render: wtDiagnostics },
  wt_netroi: { needs: ['wtNet'], render: wtNetRoi },
  wt_learning: { needs: ['wtLearning', 'wtPerf'], render: wtLearning },
  wt_engine: { needs: ['wtStatus', 'wtIncidents'], render: wtEngine },
  rk_overview: { needs: ['rkSummary', 'rkStatus'], render: rkOverview },
  rk_current: { needs: ['rkCurrent'], render: rkCurrent },
  rk_leverage: { needs: ['rkLeverage'], render: rkLeverage },
  rk_allocation: { needs: ['rkAllocation'], render: rkAllocation },
  rk_drawdown: { needs: ['rkDrawdown'], render: rkDrawdown },
  rk_compare: { needs: ['rkPortfolios', 'rkComparisons'], render: rkCompare },
  rk_trades: { needs: ['rkTrades'], render: rkTrades },
  rk_learning: { needs: ['rkLearning'], render: rkLearning },
  rk_engine: { needs: ['rkStatus', 'rkIncidents'], render: rkEngine },
  ex_overview: { needs: ['exSummary'], render: exOverview },
  ex_entry: { needs: ['exEntries', 'exOpportunities'], render: exEntry },
  ex_exit: { needs: ['exExits'], render: exExit },
  ex_replay: { needs: ['exTrades'], render: exReplay },
  ex_leverage: { needs: ['exSimulations'], render: exLeverage },
  ex_policies: { needs: ['exPolicies', 'exComparisons'], render: exPolicies },
  ex_missed: { needs: ['exLearning', 'exSimulations'], render: exMissed },
  ex_learning: { needs: ['exLearning'], render: exLearning },
  ex_engine: { needs: ['exStatus', 'exIncidents'], render: exEngine },
  mr_overview: { needs: ['rgSummary', 'rgCurrent'], render: mrOverview },
  mr_timeline: { needs: ['rgTimeline'], render: mrTimeline },
  mr_transitions: { needs: ['rgTransitions', 'rgForecasts'], render: mrTransitions },
  mr_models: { needs: ['rgModels'], render: mrModels },
  mr_integration: { needs: ['rgIntegrations'], render: mrIntegration },
  mr_risk: { needs: ['rgRisk'], render: mrRisk },
  mr_trades: { needs: ['rgTrades', 'rgExecution'], render: mrTrades },
  mr_learning: { needs: ['rgLearning', 'rgExperiments'], render: mrLearning },
  mr_eval: { needs: ['rgEvaluation'], render: mrEvaluation },
  mr_health: { needs: ['rgHealth'], render: mrHealth },
  verify: { needs: ['ops', 'validation', 'learning'], render: verify },
};

// Every page of an experimental engine states, in the same words, that it is shadow research and changes nothing in Central Intelligence.
// The risk pages already carry their own banner; the others get this one so the wording is identical everywhere.
const EXPERIMENTAL = /^(rehab|wt|rk)_/;
const SHADOW_BANNER = '<div class="rl-warnbox rl-sealed" role="note"><strong>SHADOW RESEARCH ONLY</strong> — Experimental policy. It records what it would have done and changes nothing in Central Intelligence, an order, a leverage or a position, and this dashboard has no control that could.</div>';
for (const [id, page] of Object.entries(PAGES)) {
  if (!EXPERIMENTAL.test(id)) continue;
  const render = page.render;
  page.render = (ctx) => {
    const html = render(ctx);
    return typeof html === 'string' && !html.includes('SHADOW RESEARCH ONLY') ? SHADOW_BANNER + html : html;
  };
}
