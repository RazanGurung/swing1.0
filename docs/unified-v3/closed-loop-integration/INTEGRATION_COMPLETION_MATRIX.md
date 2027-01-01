# Integration completion matrix

Generated from `web/src/research-lab/closed-loop.js` and `architecture.js`. This is a **source-reading classification**. It does not say that any connection works in production and nothing here is verified by a run.

## Summary

| Class | Connections |
|---|---|
| COMPLETE_EXISTING | 25 |
| OBSERVABILITY_ONLY | 3 |
| CONFIGURED_AWAITING_EVIDENCE | 2 |
| IMPLEMENTED_DISABLED | 4 |
| NOT_REQUIRED_BY_DESIGN | 1 |
| MISSING_CONSUMER | 1 |
| PARTIALLY_CONNECTED | 2 |
| MISSING_CONTRACT | 2 |

## Connections

| id | producer | consumer | source | class | contract | missing capability | responsible component | minimum change | default activation | verification requirement |
|---|---|---|---|---|---|---|---|---|---|---|
| c01 | Live Market Data | Specialist Agents | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | market archive rows read by each forecaster | none | - | none | already active in source | runtime evidence in the publication |
| c02 | Live Market Data | Market Regime Intelligence | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | 4-hour candle store read by the regime engine | none | - | none | already active in source | runtime evidence in the publication |
| c03 | Historical & Derivatives Data | Historical Replay | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | canonical archive read by the replay engine | none | - | none | already active in source | runtime evidence in the publication |
| c04 | AI Research & Hypotheses | Knowledge Policy (Fusion veto) | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | hypothesis storage read by the knowledge policy builder | none | - | none | already active in source | runtime evidence in the publication |
| c05 | Specialist Agents | Model Rehabilitation | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | registered model records evaluated by rehabilitation | none | - | none | already active in source | runtime evidence in the publication |
| c06 | Model Rehabilitation | Dynamic Model Weighting | CONFIRMED_IN_SOURCE | OBSERVABILITY_ONLY | rehabilitation context attached to a weighting explanation | by design the context does not change a weight | weighting-lab | none; a weighting use of rehabilitation would be a separate, validated change | explanatory only | weighting integration report |
| c07 | Specialist Agents | JEV Central Brain (Fusion) | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | forecast members recorded per decision | none | - | none | already active in source | runtime evidence in the publication |
| c08 | Dynamic Model Weighting | JEV Central Brain (Fusion) | CONFIRMED_IN_SOURCE | CONFIGURED_AWAITING_EVIDENCE | champion weights read per decision | weights are used only when an eligible champion exists; otherwise a conservative baseline | weighting-lab | none; evidence-dependent | already active in source | per-decision usage rows (used vs fallback) |
| c09 | Market Regime Intelligence | JEV Central Brain (Fusion) | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | regime classification read per decision | none | - | none | already active in source | per-decision usage rows |
| c10 | Knowledge Policy (Fusion veto) | JEV Central Brain (Fusion) | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | knowledge policy veto read per decision (fail-open when missing or stale) | none | - | none | already active in source | per-decision usage rows |
| c11 | Model Rehabilitation | JEV Central Brain (Fusion) | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | rehabilitation factor read in the weighting stage | none | - | none | already active in source | per-decision usage rows |
| c12 | LLM Reasoning & Deliberation | JEV Central Brain (Fusion) | NOT_FOUND_IN_SOURCE | IMPLEMENTED_DISABLED | reasoning-layer research notes; advisory annotation only | no reference from the decision path, by design | fusion-lab/reasoning_*.py | document the modes and the no-authority boundary; do not connect to the decision path | DETERMINISTIC_ONLY unless an operator enables a model mode | reasoning accountability records |
| c13 | Trade Economics | JEV Central Brain (Fusion) | CONFIRMED_IN_SOURCE | IMPLEMENTED_DISABLED | expected-value parameters (is_economics_params) | default off; deployed Fusion may not contain it | fusion-lab/pipeline.py | none in source; deployment port is a Codex decision | off by default | economics integration consumer |
| c14 | Trade Economics | Risk & Capital Allocation | NOT_FOUND_IN_SOURCE | NOT_REQUIRED_BY_DESIGN | none | Fusion prices each alternative itself; risk has no economics reader | - | none; adding it would duplicate Fusion’s own pricing | - | - |
| c15 | Risk & Capital Allocation | JEV Central Brain (Fusion) | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | risk cap on leverage (may only lower the cap) | none | - | none | already active in source | per-decision usage rows |
| c16 | Leverage Exploration | JEV Central Brain (Fusion) | NOT_FOUND_IN_SOURCE | MISSING_CONSUMER | leverage-lab publishes scenario evidence; no Fusion reader | no module in fusion-lab reads leverage research | fusion-lab (challenger only) | a shadow-only challenger that reads a validated leverage policy, with the existing fallback on missing or stale advice | off by default; shadow only | matched-opportunity comparison against the unchanged baseline |
| c17 | Entry & Exit Intelligence | JEV Central Brain (Fusion) | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | entry and exit policy read before a decision | none | - | none | already active in source | per-decision usage rows |
| c18 | JEV Central Brain (Fusion) | JEV Paper Trading | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | trade written to the paper portfolio | none; whether it has run depends on evidence | - | none | already active in source | executed-trade records |
| c19 | JEV Central Brain (Fusion) | Rejected Opportunity Tracking | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | every no-trade decision recorded with its reason | none | - | none | already active in source | rejection records |
| c20 | JEV Paper Trading | Decision Evaluation | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | executed outcomes read by Decision Evaluation (read-only) | none | - | none | already active in source | runtime evidence in the publication |
| c21 | Rejected Opportunity Tracking | Decision Evaluation | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | rejected outcomes read by Decision Evaluation (read-only) | none | - | none | already active in source | runtime evidence in the publication |
| c22 | Original Central (benchmark) | Decision Evaluation | CONFIRMED_IN_SOURCE | OBSERVABILITY_ONLY | Central portfolio as a frozen benchmark | none; a benchmark, not an input | - | none | already active in source | benchmark comparison |
| c23 | Decision Evaluation | Investigation & Research Questions | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | patterns become research questions | none | - | none | already active in source | runtime evidence in the publication |
| c24 | Investigation & Research Questions | Correction Generation | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | questions become proposals with explicit lineage | none | - | none | already active in source | runtime evidence in the publication |
| c25 | Correction Generation | Historical Replay | NOT_TRACED | PARTIALLY_CONNECTED | experiment request (research-lifecycle-v1) routed to an existing capability | a request whose capability does not exist is closed as MISSING_CAPABILITY and the route is not reported back to the question | promotion-lab evolution/autonomy.py | report the routing outcome and the decision effect on the question; reuse the existing CAPABILITY map | off unless the autonomy flag exists | decision-effect records per experiment |
| c26 | Historical Replay | Prospective Shadow Testing | NOT_TRACED | MISSING_CONTRACT | no published hand-off between a completed replay and a shadow candidate | states between replay completed and shadow collecting are not defined as a contract | promotion-lab evolution/contract.py | a derived, read-only handoff state map over existing states; historical success is never prospective evidence | derived view; no activation | the handoff state appears on the candidate |
| c27 | Prospective Shadow Testing | Independent Validation | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | challenger and ablation portfolios compared by the evaluator | none | - | none | already active in source | runtime evidence in the publication |
| c28 | Independent Validation | Promotion & Rollback | CONFIRMED_IN_SOURCE | CONFIGURED_AWAITING_EVIDENCE | validated results read by the promotion controller | no candidate has yet met the evidence floors | - | none; evidence-dependent | observe-only | promotion decisions |
| c29 | Promotion & Rollback | JEV Central Brain (Fusion) | CONFIRMED_IN_SOURCE | IMPLEMENTED_DISABLED | promotion and rollback consumed by Fusion (receiver) | promotion mode is observe-only | promotion-lab / fusion-lab receiver | none; no automatic promotion is enabled | OBSERVE_ONLY | receiver consume and rollback records |
| c30 | Promotion & Rollback | Promotion Research Findings | CONFIRMED_IN_SOURCE | PARTIALLY_CONNECTED | retained findings stored by the promotion controller | stored is not delivered, read or applied: no consumer receipt is recorded | promotion-lab evolution/knowledge.py | route each finding to its intended consumer and record a receipt for each stage (stored, available, delivered, read, applied) | receipts are passive; nothing changes a decision | consumption receipts |
| c31 | Decision Evaluation | Model Rehabilitation | CONFIRMED_IN_SOURCE | IMPLEMENTED_DISABLED | SPECIALIST_FEEDBACK intake into rehabilitation | identity mapping and dispositions were incomplete; off unless the operator flag exists; deployed rehabilitation may not contain the module | rehabilitation-lab/evolution/feedback.py | explicit identity mapping with roles; refuse ambiguous routing; record a disposition per feedback item | configuration/specialist_feedback.enabled | feedback intake and consumption records |
| c32 | Market Regime Intelligence | Dynamic Model Weighting | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | regime classification consumed by weighting | none | - | none | already active in source | runtime evidence in the publication |
| c33 | Decision Evaluation | Promotion & Rollback | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | proposals read by the promotion controller | none | - | none | already active in source | runtime evidence in the publication |
| c34 | Historical Replay | Promotion & Rollback | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | replay evidence read by the promotion controller | none | - | none | already active in source | runtime evidence in the publication |
| c35 | Historical & Derivatives Data | Promotion & Rollback | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | depth evidence read by the promotion controller | none | - | none | already active in source | runtime evidence in the publication |
| c36 | JEV Central Brain (Fusion) | Promotion & Rollback | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | Fusion database and code read read-only by the promotion controller | none | - | none | already active in source | runtime evidence in the publication |
| c37 | Leverage Exploration | Decision Evaluation | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | leverage scenarios read by Decision Evaluation when Fusion replay is missing | none | - | none | already active in source | runtime evidence in the publication |
| c38 | Original Central (benchmark) | JEV Central Brain (Fusion) | CONFIRMED_IN_SOURCE | OBSERVABILITY_ONLY | Central decision and outcome as context | none; context and comparison only | - | none | already active in source | central view |
| c39 | Investigation & Research Questions | Historical Replay | CONFIRMED_IN_SOURCE | COMPLETE_EXISTING | paired replay records reference questions and experiment requests | none | - | none | already active in source | runtime evidence in the publication |
| c40 | Promotion Research Findings | Knowledge Policy (Fusion veto) | NOT_TRACED | MISSING_CONTRACT | no defined transfer from a retained finding to the active knowledge policy | the two knowledge systems are separate; transfer needs a validated, reviewed step | promotion-lab / knowledge-lab | a reviewed hand-off recorded as a receipt; nothing is transferred automatically | off | receipt of review and application |

Deployment, consumption, contribution and validation status are runtime facts. They are read from the publications by the dashboard (Live Workflow, connection inspector) and are deliberately not restated here.
