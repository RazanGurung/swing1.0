# Replay to shadow (c26)

**Status: IMPLEMENTED_NOT_EXECUTED (derived view).** `contract.handoff_state(candidate)` reads facts the caller has already gathered and returns one of EXPERIMENT_COMPLETED, EFFECT_CLASSIFIED, SHADOW_ELIGIBLE, SHADOW_REQUESTED, SHADOW_ACCEPTED, SHADOW_COLLECTING, SHADOW_COMPLETE. (REPLAY_SCREEN_PASSED is in the tuple but is expressed through `screen_passed`.)

Rules: a decision that did not change (NO_DECISION_EFFECT, forecast-only, uncertainty-only) is not eligible. SHADOW_COLLECTING and SHADOW_COMPLETE require `shadow_records`, so **historical success alone can never reach them** and is never counted as prospective evidence.

It stores nothing and no run calls it. Wiring it into the publication a dashboard reads is not done.
