# Specialist feedback (c31)

**Status: IMPLEMENTED_NOT_EXECUTED.** Pure helpers were added to `rehabilitation-lab/evolution/feedback.py`. They are not called by `intake` or `prioritise`, so nothing changes until a caller opts in. Nothing here has been run.

## Identity mapping
`identify(reference, registered, members, baselines, benchmarks)` resolves a specialist reference to one of the roles REGISTERED_MODEL, FORECAST_PRODUCER, SELECTED_BASELINE, FUSION_MEMBER, SHADOW_SPECIALIST, SUPPORTING_SPECIALIST, BENCHMARK.
- A name that fits no role is UNMAPPED and is not routed.
- A benchmark that also fits another role is AMBIGUOUS and is not routed.
- A registered model that is also a Fusion member is one specialist in two roles.
- A version that is not on record stays unknown (`version = None`). It is never defaulted to the latest.

`FORECAST_PRODUCER`, `SHADOW_SPECIALIST` and `SUPPORTING_SPECIALIST` are named but not resolved by `identify` today: the inputs that would distinguish them (which shadow portfolio used a model, which members only supported a decision) are not passed in. Resolving them needs a caller that reads those records. This is a known gap.

## Attribution
`attribute(p, outcome_positive, fusion_followed)` separates a specialist that was wrong from one that was right and ignored. A right-but-ignored specialist is a Fusion-side finding, not a specialist weakness. A probability of 0.5 has no direction and is not counted either way.

## Lifecycle
CREATED, ROUTED, CONSUMED, CORROBORATED, DIAGNOSED, CANDIDATE_PROPOSED, EXPERIMENT_RUNNING, SHADOW_TESTING, RESOLVED; terminal: EXCLUDED, EXPIRED, SUPERSEDED, RESOLVED. `advance` only moves one step forward, never skips, and never leaves a terminal state. **No table stores this lifecycle yet.** `feedback_intake.disposition` holds ROUTED / EXCLUDED / EXPIRED and `feedback_consumption.outcome` holds CORROBORATED / NOT_CORROBORATED; the remaining states need a prepared, not executed, migration (see MIGRATION_PLAN.md).

## Works with zero Fusion trades
Intake reads `ev_knowledge` and does not depend on a completed trade. Whether feedback is *produced* with zero trades depends on promotion-lab having a failed correction, which the source does not require a trade for. Not verified.

## Replacement
`replacement_lineage` states the predecessor/successor link and `replaced_automatically = False`. Nothing is replaced automatically.
