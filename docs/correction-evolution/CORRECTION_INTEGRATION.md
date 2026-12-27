# Correction integration (audit finding F)

A correction proposal is **data**. It names a target engine, up to three numeric changes `{parameter: [current, proposed]}` and context. Nothing in it is executed, interpolated or opened.

## Contract (inbox version 2, Fusion also accepts version 1)

Required: `proposal_id` (`C-` + 16 hex), `target_engine = fusion`, `changes` (approved parameters only, inside protocol bounds, each step within `max_step_fraction` of the current value), `max_leverage = 20`. Version 2 adds `source_engine`, `diagnosis`, `hypothesis`, `expected_mechanism`, `independent_opportunities`, `evidence_digest`, `acceptance_criteria`, `invalidation_criteria`, `risk_constraints`, `expires_ms`, `protocol`, `protocol_sha`, `provenance`. A test loads Fusion's validator and checks it accepts exactly what Decision Evaluation publishes.

## Lifecycle

`PROPOSED -> UNDER_REVIEW -> ACCEPTED_FOR_EXPERIMENT -> BACKTESTING -> WALK_FORWARD -> SHADOW_TESTING -> INDEPENDENT_REVIEW -> PROMOTION_ELIGIBLE -> PROMOTED -> ROLLED_BACK`, with terminal exits `REJECTED_WITH_REASON`, `INCOMPATIBLE`, `DUPLICATE`, `REJECTED`, `EXPIRED`, `SUPERSEDED` and the holding state `WAITING_FOR_EVIDENCE`. Legal transitions are an explicit table; an impossible step is recorded as an incident and never as a state. A lifecycle can only start at `PROPOSED`.

The consumer is the authority on what it did. Decision Evaluation mirrors Fusion's own events and does not infer acceptance.

## Review of a proposal in Fusion

1. Validate against the contract. Invalid -> `REJECTED_WITH_REASON` with the validation errors.
2. Expired -> `EXPIRED`. Parent policy changed since the proposal was written -> `INCOMPATIBLE`. Identical challenger exists -> `DUPLICATE`.
3. Universe screen over Fusion's own recorded decisions (see `FAILURE_DRIVEN_EVOLUTION.md`). A change that alters none of them -> `REJECTED_WITH_REASON`.
4. Cross-engine transfer: a diagnosis observed on Central transfers only if the change would alter at least 5 of Fusion's own decisions. Otherwise `INCOMPATIBLE` with the counts recorded.
5. Otherwise `ACCEPTED_FOR_EXPERIMENT`. One accepted proposal per run becomes a challenger in the existing candidate lifecycle.

Consumption is idempotent: every transition is an append-only event keyed by (proposal, state).

## The production proposal `C-76d7e23f35626886`

Central -> Fusion, `min_edge 0.020 -> 0.015`, 26 observations. Fusion's three audited missed opportunities (edges 0.015508, 0.017369, 0.018704) all also had a negative expected value per unit notional (about -0.001). The change clears one blocker, not the other: classification `PARTIAL_DECISION_EFFECT`, universe verdict `INEFFECTIVE`, state `REJECTED_WITH_REASON`. It is never auto-accepted and never changes Fusion's active threshold. Evidence: `tests/test_correction.py::ProductionShaped`.
