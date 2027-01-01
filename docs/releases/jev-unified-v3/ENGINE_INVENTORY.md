# Engine inventory (source-read)

Every engine is launched through its own `launch.sh` under `research/ubuntu/<dir>` with the shared capacity guard (`jevlabs.slice`), locks and Landlock where present. Schedules are the timers under `deploy/systemd`; units absent from that directory (promotion, replay, economics, campaign exporter) are recorded in the recovered archive and are REQUIRES_UBUNTU_VERIFICATION. Class: CORE, BENCHMARK, SPECIALIST, RESEARCH, EVALUATION, CORRECTION, PROMOTION, INFRASTRUCTURE, OPTIONAL.

| Engine | Directory | Class | Database | Schema | Publishes to (dashboard page) | Timers in repo |
|---|---|---|---|---|---|---|
| Market archive, paper feed, hypothesis, knowledge, ML and analytical evaluation, Track B | market-archive, paper-feed, hypothesis-lab, knowledge-lab, ml-evaluation, analytical-evaluation, trackb-* | CORE / RESEARCH | original stores | unchanged | research-lab | original |
| Central Intelligence (benchmark), paper-lab, evaluation-lab | central-lab, paper-lab, evaluation-lab | BENCHMARK | original | unchanged | paper trading | original |
| Analytical registry | deploy scripts | INFRASTRUCTURE | none | none | registry | analytical-registry-export |
| Rehabilitation | rehabilitation-lab | SPECIALIST | rehabilitation.db | 4 | rehabilitation | rehabilitation-engine |
| Weighting | weighting-lab | SPECIALIST | weighting.db | 2 | weighting | weighting-analysis, observer |
| Risk | risk-lab | SPECIALIST | risk.db | 1 | risk | risk-engine-analysis, observer |
| Execution | execution-lab | SPECIALIST | execution.db | 1 | execution | execution-engine-analysis, observer |
| Regime | regime-lab | SPECIALIST | regime.db | 1 | regime | regime-engine-analysis, observer |
| Leverage | leverage-lab | RESEARCH | leverage.db | 2 | leverage | evaluator, learning, observer, settlement |
| Fusion (Central Brain) | fusion-lab | CORE | fusion.db, evaluator.db | 8 | fusion, paper trading | analysis, evaluator, observer, positions |
| Decision Evaluation | decision-evaluation | EVALUATION | evaluation.db | 4 | decision-evaluation | evaluate, learn |
| Historical replay | replay-lab | RESEARCH | replay.db | 1 | replay | REQUIRES_UBUNTU_VERIFICATION |
| Economics | economics-lab | RESEARCH (observe-only) | economics.db | unverified | economics | REQUIRES_UBUNTU_VERIFICATION |
| Promotion controller | promotion-lab | PROMOTION / CORRECTION | promotion.db | 8 | promotion | REQUIRES_UBUNTU_VERIFICATION |
| Campaign exporter | outside the repo | OPTIONAL | none | none | campaign | external dependency |

Required inputs, outputs, consumers and fallbacks per engine are in PUBLICATION_CONTRACTS.md and INTEGRATION_TRACEABILITY.md; for every engine the failure fallback is the same: the dashboard shows "not published" or "awaiting evidence", and Fusion's own pre-decision integration degrades to its recorded fallback rather than guessing. Rollback dependency: see ROLLBACK_PLAN.md (engine code rolls back independently of the dashboard; databases do not).
