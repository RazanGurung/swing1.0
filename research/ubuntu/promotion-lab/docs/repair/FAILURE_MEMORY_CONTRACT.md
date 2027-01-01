# Failure-memory contract

`contract.failure_memory(db)` returns, per failure: identity, origin class, the change attempted, the stage and blocking condition it could reach, the evidence level, the screening result, the reason it failed, links to the follow-up (if any) and the directions now excluded. A field not recorded is the literal `UNAVAILABLE` with a reason; it is never inferred or defaulted.

Origin classes (8): HUMAN_REQUESTED, HUMAN_PROVIDED_HYPOTHESIS, HUMAN_PROVIDED_REGRESSION_CASE, AUTONOMOUS_PATTERN_DISCOVERY, AUTONOMOUS_FAILURE_FOLLOW_UP, AUTONOMOUS_MODEL_REVIEW, AUTONOMOUS_HISTORICAL_EXPERIMENT, AUTONOMOUS_REVALIDATION. Human-origin items can never count toward the independence measurements.

Consumers: `lineage.rejected_directions` (DE) and `followup` (promotion-lab). Duplicate prevention: the experiment registry keys on semantic identity, so a repeated failure is recognised rather than re-run.
