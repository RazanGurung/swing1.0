# Acceptance and capability status

Status vocabulary: COMPLETE_AND_TESTED, IMPLEMENTED_AWAITING_EVIDENCE, IMPLEMENTED_NOT_INTEGRATION_TESTED, PARTIALLY_IMPLEMENTED, DISCONNECTED, BLOCKED, NOT_IMPLEMENTED.

| Capability | Status | Note |
|---|---|---|
| Reproduce Fusion's incumbent EV exactly | COMPLETE_AND_TESTED | default parameters equal the incumbent; Fusion's 143 tests unchanged |
| Rejection explanation / break-even probability | COMPLETE_AND_TESTED | regression scenario A |
| Probability calibration | IMPLEMENTED_AWAITING_EVIDENCE | needs matured opportunities; identity kept otherwise |
| Conditional payoff estimation | IMPLEMENTED_AWAITING_EVIDENCE | hierarchical shrinkage; falls back to the incumbent |
| Execution-cost calibration (predicted vs realised) | NOT_IMPLEMENTED | `cost_scale` parameter exists; no estimator feeds it |
| Joint action evaluation (no-trade/long/short/leverage/margin, 20x ceiling) | IMPLEMENTED_NOT_INTEGRATION_TESTED | unit-tested; the engine tick does not call it yet (DISCONNECTED from the tick) |
| Abstention economics | PARTIALLY_IMPLEMENTED | rejected opportunities, estimates and outcomes published; no regret/missed-value accounting |
| Error attribution and mistake memory | IMPLEMENTED_AWAITING_EVIDENCE | patterns need independent evidence |
| Selection-bias protection | COMPLETE_AND_TESTED | scenario D, scenario E |
| Dependency check before shadow | COMPLETE_AND_TESTED | scenario B |
| Bounded challengers and proposals into Fusion's review | COMPLETE_AND_TESTED | real Fusion `consume` reviews an economics proposal |
| Historical / walk-forward evaluation | PARTIALLY_IMPLEMENTED | Level-1 candle evidence only |
| Independent matched prospective verification | PARTIALLY_IMPLEMENTED | `evaluate.compare` exists; the tick does not run a prospective matched comparison |
| Decision-time evidence snapshots | IMPLEMENTED_NOT_INTEGRATION_TESTED | exercised against a synthetic Fusion DB only |
| Mode controller; Track A and date-is-not-authorisation guard | COMPLETE_AND_TESTED | |
| Fusion hook (economics_core, inbox scan) | COMPLETE_AND_TESTED | default-off |
| Canary / promotion / rollback of economics parameters | BLOCKED | promotion protocol v1 is frozen and refuses new rules; needs v2 |
| Paper Trading selector entries for economics | NOT_IMPLEMENTED | |
| Research Lab pages and read-only API | IMPLEMENTED_NOT_INTEGRATION_TESTED | unit tests with synthetic documents; no browser verification this session |
| Deployment tooling | IMPLEMENTED_NOT_INTEGRATION_TESTED | dry-run and refusals exercised locally; never run on Ubuntu |
| Read-only comparison of deployed Ubuntu labs against git | NOT_IMPLEMENTED | not performed this session |
| Any profitability or self-improvement claim | NOT_IMPLEMENTED (by design) | requires validated prospective evidence |
