# Evaluation protocol (decision-evaluation-protocol-v1, frozen)

Lifecycle: REGISTERED, AWAITING_OUTCOME, AWAITING_EXECUTION_EVIDENCE, READY_FOR_EVALUATION, UNDER_EVALUATION, then EVALUATED, PARTIALLY_EVALUATED, UNRESOLVED or EXCLUDED_WITH_REASON. Nothing disappears: every review has exactly one status row and unresolved or excluded reviews state a reason (verified by `verify-decision-evaluation.sh`).

Two independent dimensions per decision.
- Financial outcome: PROFIT, LOSS, BREAK_EVEN (inside 0.2% of margin), MISSED_PROFIT, AVOIDED_LOSS, UNRESOLVED.
- Decision quality: SUPPORTED_BY_AVAILABLE_EVIDENCE, QUESTIONABLE, PROCESS_VIOLATION, RECURRING_WEAKNESS, INSUFFICIENT_EVIDENCE. Each carries its evidence and limitations. A loss alone is never a process violation.

Alternatives are predeclared, never chosen after the fact: ORIGINAL_1X (primary; original direction, 1x, margin 500), ORIGINAL_3X, OPPOSITE_1X, NO_TRADE. The best settled cell in hindsight is stored and shown **separately** and is never the estimate of missed profit. Alternatives are the leverage engine's own settled results (CONFIRMED_SIMULATION or POSITION_SPECIFIC_ESTIMATE only); a result is never rescaled by a leverage factor.

Abstentions record the first-stop condition and every independently blocking condition (so "relax the first stop" can be seen to change nothing when another condition also blocks). Outcomes: AVOIDED_LOSS, MISSED_PROFIT, FINANCIALLY_NEUTRAL, INFEASIBLE_ALTERNATIVE, INSUFFICIENT_EVIDENCE, UNRESOLVED. Maturity: settle grace 10 minutes after the horizon; unresolved after 48 hours.

Skill versus luck: counted per independent opportunity (one per engine, asset and slot); time-block bootstrap; Holm correction over the comparison family; matched random-selection test; at least 100 independent opportunities and 16 prospective weeks before INDEPENDENTLY_VALIDATED; deterioration over the latest window. Conclusions: INSUFFICIENT_EVIDENCE, NO_DEMONSTRATED_ADVANTAGE, INCONCLUSIVE, POTENTIAL_REPEATABLE_ADVANTAGE, INDEPENDENTLY_VALIDATED, DETERIORATING. The 16-week prospective requirement is not reduced.

Health: HEALTHY, INSUFFICIENT_EVIDENCE_HEALTHY (nothing matured, nothing wrong), WATCH, DEGRADED, FAILED. A run that completes with zero evaluated while eligible overdue decisions exist for three consecutive runs is DEGRADED with a diagnosis (leverage engine not publishing, broken opportunity join, settlement stalled, stale source, missing comparable scenario, pending evidence). Other findings: stale backlog, inconsistent totals, timestamp misalignment, permanent unresolved queue, integrity mismatch.
