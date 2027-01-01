# Knowledge transfer

Producers and what the controller does with them:

| Producer | Adapter source | Origin | Becomes |
|---|---|---|---|
| fusion | evaluator reports + challenger records | AUTONOMOUS | candidates (already running in Fusion) |
| decision-evaluation | `C-*.json` proposals | AUTONOMOUS | candidates when the type is supported, otherwise a recorded blocker |
| depth-evidence | `bridge.sqlite` snapshots | CODEX_OPERATIONAL | evidence only; ETH depth scenarios are ONE opportunity (see EVIDENCE_ELIGIBILITY) |
| historical-replay | replay publication | CLAUDE_IMPLEMENTED | diagnostic/challenger-generation evidence only |

Intake is idempotent: the same record digest is a duplicate, a changed record is a revision (new evidence row, old row preserved), an unreadable or malformed record is quarantined with a reason. A producer that is missing is reported DISCONNECTED/UNAVAILABLE; nothing is fabricated.

Routing: supported types are MINIMUM_EDGE, TRANSACTION_COST, UNCERTAINTY, RISK_AVERSION, CAPITAL_ALLOCATION, TRADE_REJECTION (Fusion parameters with a receiver). Unsupported (explicit blocker): dynamic weighting, regime policy, entry/exit timing, leverage selection, liquidity execution, model calibration.
