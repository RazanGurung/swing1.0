# Protocols (all in `protocols/replay_protocol_v1.json`, frozen; `load_protocol` refuses weakened limits)

**Virtual clock.** Event order at one instant: MARKET_PUBLICATION, OBSERVATION_AVAILABLE, FORECAST, DECISION_CUTOFF, ORDER_SUBMISSION, FILL_ELIGIBILITY, FUNDING, LIQUIDATION_CHECK, POSITION_EXIT,
OUTCOME_MATURITY, MODEL_LEARNING, CORRECTION_EVALUATION. Duplicate events are suppressed, past events refused, state is checkpointable with a digest.

**No look-ahead.** Every read goes through `PointInTime` (availability-filtered; an explicit future request raises `FutureAccessError` and records an incident that invalidates the experiment). The
poisoning harness (`leakage.py`) replaces every observation not yet available with a distorted copy; the member provider and the whole runner are tested to give identical decisions on clean and poisoned data.

**Parity.** Mode A market-data parity, Mode B recorded-input parity (same inputs ⇒ same probability/decision), Mode C source-replay fidelity. Classifications are those of the prompt; there is **no aggregate score**;
each gate stands alone; fewer than 20 comparable cases is `INSUFFICIENT_EVIDENCE`; different venues are `SOURCE_MISMATCH` and never numerically compared. No daily parity job is scheduled yet and no recorded
live cases have been fed in, so parity is implemented but awaiting real data.

**Evidence and outcomes.** LEVEL_3: `POSITION_SPECIFIC_SIMULATION` (confirmable). LEVEL_1: `CANDLE_BOUNDED_ESTIMATE` — conservative = a candle whose range reaches the liquidation price liquidates; optimistic = not
liquidated by a wick; funding not observed and exit policy not replayed (both flagged); never confirmable.

**Improvement verification.** Paired by opportunity (a skipped opportunity is no exposure = 0); seeded circular time-block bootstrap (2000 resamples, block 6); multiple-comparison adjustment; classes
INSUFFICIENT_EVIDENCE < NO_MEASURABLE_IMPROVEMENT / HISTORICAL_REGRESSION < HISTORICAL_IMPROVEMENT < WALK_FORWARD_IMPROVEMENT < AWAITING_PROSPECTIVE_VALIDATION. The ladder cannot assign PROSPECTIVE_IMPROVEMENT or
VALIDATED_IMPROVEMENT; improvements on candle-bounded outcomes are `diagnostic_only`. The 100-opportunity and 16-prospective-week minimums cannot be lowered.

**Sealed holdout.** The final 20 % of usable slots, after a 12-bar embargo; opening it for anything but FINAL_EVALUATION/AUDIT is refused; every opening is recorded permanently and reported as exposure.
