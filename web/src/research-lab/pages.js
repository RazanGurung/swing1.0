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
import { cbLearning, cbReasoning, cbAgents } from './pages-central-brain.js';
import { wfWorkflow, WF_NEEDS } from './pages-workflow.js';
import { uxRelease, RELEASE_NEEDS } from './pages-release.js';
import { uxOverview, OV_NEEDS } from './pages-overview.js';
import { uxSpecialists, SP_NEEDS } from './pages-specialists.js';
import { uxCorrectionFlow, uxResearchFlow, LC_NEEDS } from './pages-lifecycle.js';
import {
  fuOverview, fuCompare, fuPositions, fuTrades, fuDecisions, fuContrib, fuLeverage, fuMissed, fuMistakes, fuLearning, fuVerify, fuHealth, ptSelector, ptCompare, ptChampions, ptPolicyStrip, FUSION_BANNER,
} from './pages-fusion.js';
import {
  lvOverview, lvLeverage, lvHeatmap, lvMargin, lvOpportunities, lvLiquidations, lvPortfolios, lvRegimes, lvMistakes, lvLearning, lvVerify, lvCoverage, lvHealth, lvPaper, LEVERAGE_BANNER,
} from './pages-leverage.js';
import { deOverview, deAbstention, deLearning, deVerify, EVALUATION_BANNER } from './pages-decision-evaluation.js';
import { uxExecutive, uxDecisions, uxLifecycle, uxRegistry, uxCampaign, uxHealth, ptShadow, SHADOW_VIEWS, UNIFIED_BANNER } from './pages-unified.js';
import { ecOverview, ecExpectedValue, ecRejected, ecCalibration, ecMistakes, ecChallengers, ecVerify, ECONOMICS_BANNER } from './pages-economics.js';
import { pmOverview, pmKnowledge, pmPipeline, pmChampions, pmEvidence, pmLineage, pmRollback, pmImprovement, pmHealth, PROMOTION_BANNER } from './pages-promotion.js';
import { rpOverview, rpCoverage, rpExperiments, rpParity, rpVerify, rpHealth, REPLAY_BANNER } from './pages-replay.js';
import { intelOverview } from './pages-intelligence.js';
import { renderImprovement } from './render-models.js';

const PT_NEEDS = { pt_overview: ['fuOverview', 'fuStatus', 'fuComparison'], pt_positions: ['fuOverview', 'fuPositions', 'fuComparison'], pt_trades: ['fuOverview', 'fuTrades', 'fuComparison'] };

/** Extra endpoints a page needs for the selected view. Only the Paper Trading pages have any, and only when Fusion or the comparison is selected. */
const LV_VIEWS = new Set(['leverage', 'margin', 'joint']);
const SHADOW_NEEDS = { risk: ['rkPortfolios'], execution: ['exPolicies'], economics: ['ecActions'] };
export function extraNeeds(tab, ui) {
  const v = ui?.ptView || 'fusion';
  if (SHADOW_VIEWS.has(v)) return PT_NEEDS[tab] ? SHADOW_NEEDS[v] : [];
  if (LV_VIEWS.has(v)) return PT_NEEDS[tab] ? ['lvPortfolios'] : [];
  if (v === 'champions') return PT_NEEDS[tab] ? [...PT_NEEDS[tab], 'pmChampions'] : [];
  return v === 'central' ? [] : (PT_NEEDS[tab] || []);
}

export const PAGES = {
  command: { needs: ['summary', 'portfolios', 'central', 'hyp', 'learning', 'ops', 'validation'], render: commandCenter },
  intel_overview: { needs: ['rehabSummary', 'rehabStatus', 'wtSummary', 'wtStatus', 'rkSummary', 'rkStatus', 'exSummary', 'exStatus', 'rgSummary', 'rgHealth', 'central', 'wtNet', 'rehabLearning', 'wtLearning', 'rkLearning', 'exLearning', 'rgLearning', 'fuOverview'], render: intelOverview },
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
  fu_overview: { needs: ['fuOverview', 'fuStatus'], render: fuOverview },
  fu_compare: { needs: ['fuComparison', 'fuPortfolios'], render: fuCompare },
  fu_positions: { needs: ['fuPositions'], render: fuPositions },
  fu_trades: { needs: ['fuTrades'], render: fuTrades },
  fu_decisions: { needs: ['fuDecisions'], render: fuDecisions },
  fu_contrib: { needs: ['fuContrib'], render: fuContrib },
  fu_leverage: { needs: ['fuLeverage'], render: fuLeverage },
  fu_missed: { needs: ['fuMissed'], render: fuMissed },
  fu_mistakes: { needs: ['fuMistakes'], render: fuMistakes },
  fu_learning: { needs: ['fuLearning', 'fuCorrections'], render: fuLearning },
  cb_learning: { needs: ['cbBrain'], render: cbLearning },
  cb_reasoning: { needs: ['cbReasoning'], render: cbReasoning },
  cb_agents: { needs: ['cbSpecialists'], render: cbAgents },
  fu_verify: { needs: ['fuVerify'], render: fuVerify },
  fu_health: { needs: ['fuHealth', 'fuStatus'], render: fuHealth },
  lv_overview: { needs: ['lvSummary', 'lvCoverage', 'lvEval', 'lvPerf'], render: lvOverview },
  lv_leverage: { needs: ['lvPerf'], render: lvLeverage },
  lv_heatmap: { needs: ['lvHeat'], render: lvHeatmap },
  lv_margin: { needs: ['lvMargin', 'lvNotional', 'lvEqual'], render: lvMargin },
  lv_opps: { needs: ['lvOpps'], render: lvOpportunities },
  lv_liq: { needs: ['lvLiq'], render: lvLiquidations },
  lv_portfolios: { needs: ['lvPortfolios', 'lvEquity'], render: lvPortfolios },
  lv_regimes: { needs: ['lvRegimes'], render: lvRegimes },
  lv_mistakes: { needs: ['lvMistakes'], render: lvMistakes },
  lv_learning: { needs: ['lvLearning', 'lvChallengers', 'lvPromotions', 'lvRollbacks', 'lvExperiments'], render: lvLearning },
  lv_verify: { needs: ['lvEval'], render: lvVerify },
  lv_coverage: { needs: ['lvCoverage'], render: lvCoverage },
  lv_health: { needs: ['lvHealth'], render: lvHealth },
  de_overview: { needs: ['deSummary', 'deDecisions'], render: deOverview },
  de_abstention: { needs: ['deAbstentions', 'deThresholds'], render: deAbstention },
  de_learning: { needs: ['dePatterns', 'deQuestions', 'deEvolution', 'deLineage'], render: deLearning },
  de_verify: { needs: ['deVerification', 'deHealth'], render: deVerify },
  rp_overview: { needs: ['rpSummary', 'rpExperiments'], render: rpOverview },
  rp_coverage: { needs: ['rpCoverage'], render: rpCoverage },
  rp_experiments: { needs: ['rpExperiments'], render: rpExperiments },
  rp_parity: { needs: ['rpParity'], render: rpParity },
  rp_verify: { needs: ['rpVerification'], render: rpVerify },
  rp_health: { needs: ['rpIncidents'], render: rpHealth },
  pm_overview: { needs: ['pmSummary'], render: pmOverview },
  pm_knowledge: { needs: ['pmKnowledge'], render: pmKnowledge },
  pm_pipeline: { needs: ['pmCandidates'], render: pmPipeline },
  pm_champions: { needs: ['pmChampions'], render: pmChampions },
  pm_evidence: { needs: ['pmCandidates', 'pmEvidence'], render: pmEvidence },
  pm_lineage: { needs: ['pmLineage'], render: pmLineage },
  pm_rollback: { needs: ['pmRollbacks', 'pmHealth'], render: pmRollback },
  pm_improvement: { needs: ['pmImprovement', 'pmIntegrity'], render: pmImprovement },
  pm_health: { needs: ['pmHealth', 'pmAudit'], render: pmHealth },
  ec_overview: { needs: ['ecSummary', 'ecIntegration', 'ecComparisons', 'ecCosts', 'ecHealth'], render: ecOverview },
  ec_ev: { needs: ['ecExpectedValue', 'ecActions'], render: ecExpectedValue },
  ec_rejected: { needs: ['ecAbstentions'], render: ecRejected },
  ec_calibration: { needs: ['ecCalibration', 'ecCosts'], render: ecCalibration },
  ec_mistakes: { needs: ['ecMistakes'], render: ecMistakes },
  ec_challengers: { needs: ['ecChallengers', 'ecComparisons'], render: ecChallengers },
  ec_verify: { needs: ['ecHealth', 'ecProvenance'], render: ecVerify },
  ux_executive: { needs: [...new Set(['fuStatus', 'fuHealth', 'fuOverview', 'fuVerify', 'fuLearning', 'fuMistakes', 'fuContrib', 'fuDecisions', 'fuLeverage', 'fuCorrections', 'dePatterns', 'pmSummary', 'pmKnowledge', 'pmImprovement', 'ecSummary', 'ecMistakes', 'ecIntegration',
    'summary', 'rehabSummary', 'wtSummary', 'rkSummary', 'exSummary', 'rgSummary', 'lvSummary', 'deSummary', 'rpSummary', ...OV_NEEDS])], render: uxOverview },
  ux_specialists: { needs: SP_NEEDS, render: uxSpecialists },
  ux_correction_flow: { needs: LC_NEEDS, render: uxCorrectionFlow },
  ux_research_flow: { needs: LC_NEEDS, render: uxResearchFlow },
  wf_workflow: { needs: WF_NEEDS, render: wfWorkflow },
  ux_decisions: { needs: ['deSummary', 'deDecisions', 'fuDecisions', 'ecExpectedValue'], render: uxDecisions },
  ux_lifecycle: { needs: ['fuStatus', 'fuCorrections', 'fuLearning', 'fuMistakes', 'dePatterns', 'deQuestions', 'deEvolution', 'rpExperiments', 'pmSummary', 'pmEvidence', 'pmChampions', 'pmRollbacks', 'pmCandidates', 'pmKnowledge', 'ecSummary', 'ecMistakes', 'ecChallengers', 'ecIntegration'], render: uxLifecycle },
  ux_registry: { needs: ['fuStatus', 'fuContrib', 'pmKnowledge', 'summary', 'rehabSummary', 'wtSummary', 'rkSummary', 'exSummary', 'rgSummary', 'lvSummary', 'deSummary', 'rpSummary', 'pmSummary', 'ecSummary'], render: uxRegistry },
  ux_campaign: { needs: ['hcSummary', 'hcBatches', 'hcAccuracy', 'rpSummary', 'rpCoverage', 'rpExperiments', 'rpParity'], render: uxCampaign },
  ux_health: { needs: ['fuStatus', 'fuHealth', 'lvCoverage', 'rpCoverage', 'summary', 'rehabSummary', 'wtSummary', 'rkSummary', 'exSummary', 'rgSummary', 'lvSummary', 'deSummary', 'rpSummary', 'pmSummary', 'ecSummary'], render: uxHealth },
  ux_release: { needs: RELEASE_NEEDS, render: uxRelease },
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

// Every Fusion page carries the same paper-only statement (the renderers already include it; this guards a page that returns an empty or gated view).
for (const [id, page] of Object.entries(PAGES)) {
  if (!id.startsWith('fu_')) continue;
  const render = page.render;
  page.render = (ctx) => {
    const html = render(ctx);
    return typeof html === 'string' && !html.includes(FUSION_BANNER) ? `<div class="rl-warnbox rl-sealed" role="note"><strong>${FUSION_BANNER}</strong></div>${html}` : html;
  };
}

// Every leverage page carries the same isolation statement (the renderers already include it; this guards a page that returns an empty or gated view).
for (const [id, page] of Object.entries(PAGES)) {
  if (!id.startsWith('lv_')) continue;
  const render = page.render;
  page.render = (ctx) => {
    const html = render(ctx);
    return typeof html === 'string' && !html.includes(LEVERAGE_BANNER) ? `<div class="rl-warnbox rl-sealed" role="note"><strong>${LEVERAGE_BANNER}</strong></div>${html}` : html;
  };
}

// Every decision-evaluation page states, in the same words, that it is read-only and changes nothing.
for (const [id, page] of Object.entries(PAGES)) {
  if (!id.startsWith('de_')) continue;
  const render = page.render;
  page.render = (ctx) => {
    const html = render(ctx);
    return typeof html === 'string' && !html.includes(EVALUATION_BANNER) ? `<div class="rl-warnbox rl-sealed" role="note"><strong>${EVALUATION_BANNER}</strong></div>${html}` : html;
  };
}

// Every historical replay page states, in the same words, that it is historical research with no live influence.
for (const [id, page] of Object.entries(PAGES)) {
  if (!id.startsWith('rp_')) continue;
  const render = page.render;
  page.render = (ctx) => {
    const html = render(ctx);
    return typeof html === 'string' && !html.includes(REPLAY_BANNER) ? `<div class="rl-warnbox rl-sealed" role="note"><strong>${REPLAY_BANNER}</strong></div>${html}` : html;
  };
}

// Every promotion page states, in the same words, that it is read-only paper research with no controls.
for (const [id, page] of Object.entries(PAGES)) {
  if (!id.startsWith('pm_')) continue;
  const render = page.render;
  page.render = (ctx) => {
    const html = render(ctx);
    return typeof html === 'string' && !html.includes(PROMOTION_BANNER) ? `<div class="rl-warnbox rl-sealed" role="note"><strong>${PROMOTION_BANNER}</strong></div>${html}` : html;
  };
}

// Every economics page states, in the same words, that it is read-only paper research with no controls.
for (const [id, page] of Object.entries(PAGES)) {
  if (!id.startsWith('ec_')) continue;
  const render = page.render;
  page.render = (ctx) => {
    const html = render(ctx);
    return typeof html === 'string' && !html.includes(ECONOMICS_BANNER) ? `<div class="rl-warnbox rl-sealed" role="note"><strong>${ECONOMICS_BANNER}</strong></div>${html}` : html;
  };
}

// Every unified page states, in the same words, that it is read-only and never adds separate portfolios together.
for (const [id, page] of Object.entries(PAGES)) {
  if (!id.startsWith('ux_')) continue;
  const render = page.render;
  page.render = (ctx) => {
    const html = render(ctx);
    return typeof html === 'string' && !html.includes(UNIFIED_BANNER) ? `<div class="rl-warnbox rl-sealed" role="note"><strong>${UNIFIED_BANNER}</strong></div>${html}` : html;
  };
}

// Paper Trading integration: a portfolio selector on the three account pages. "Existing Central" renders the original, unchanged page.
const PT_FUSION = { pt_overview: fuOverview, pt_positions: fuPositions, pt_trades: fuTrades };
for (const [id, fusionRender] of Object.entries(PT_FUSION)) {
  const page = PAGES[id];
  const original = page.render;
  const view = (ctx) => ctx.ui?.ptView || 'fusion';
  page.render = (ctx) => {
    const v = view(ctx);
    const body = v === 'champions' ? (id === 'pt_overview' ? ptChampions(ctx) : `${ptPolicyStrip(ctx)}${fusionRender(ctx)}`) : v === 'fusion' ? fusionRender(ctx) : v === 'compare' ? ptCompare(ctx) : LV_VIEWS.has(v) ? lvPaper(ctx, v) : SHADOW_VIEWS.has(v) ? ptShadow(ctx, v) : original(ctx);
    return `${ptSelector(v)}${body}`;
  };
}
