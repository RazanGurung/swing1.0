# Dashboard Completeness Matrix

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written. Production observations are supplied by Codex (read-only) and are marked as such.

Reference counts from static text analysis, not acceptance thresholds: 12 navigation sections, 141 navigation ids, 130 page-registry entries, 11 legacy render handlers, 185 inventoried routes, 46 API keys.

## The 11 navigation ids (superseded: earlier text called them unregistered)
They are rendered by `LEGACY_RENDER_HANDLER`s in research-lab.js: activity (renderActivity, /api/research/activity), hypotheses (renderHypotheses), experiments (renderExperiments), findings (renderFindings), models (renderModels) through LIST_TABS with paging; analytical (model overview and detail with its own loaders); mlengine (renderMLEngine, REGISTRY_TABS); performance (renderPerformance, /api/research/performance); intelligence (evaluation), mllearning and analearn read /api/research/paper-trading. Each is registered in nav.js, passes the FLAT or LEGACY_PAGES selection check, loads data in fetchTab, and renders in the tab switch. Static tracing found no gap; browser behaviour is NOT_RUN_TESTING_FREEZE.

## Feature visibility (source level)
Every required area has at least one navigation destination: Executive Overview, Live Workflow, Specialists, AI Research (hypotheses), Fusion (fu_*), Central (central, central_decisions), Paper Trading (pt_*), Abstentions (de_abstention, ec_rejected), Risk (rk_*), Entry and Exit (ex_*), Leverage (lv_*, rk_leverage, ex_leverage), Trade Economics (ec_*), Market Regime (mr_*), Learning, Historical Research (rp_*, history), Independent Evaluation, Promotion (pm_*), LLM Reasoning (cb_reasoning), System Health (ux_health), Installed Release (ux_release). Source presence does not mean a capability is RUNNING, CONNECTED, CONTRIBUTING or IMPROVING; the pages keep those distinct.
