# Failure and retry lifecycle (c25)

**Status: existing behaviour documented; one derived classifier added, not run.**

Already in source (`promotion-lab/promotionlab/evolution/autonomy.py`): bounded retry (`max_attempts`), a generation limit, skipping of near-duplicate alternatives (candidates at a stage that has not failed come first), closure of a request whose capability does not exist as `MISSING_CAPABILITY`, and `decision-evaluation/questions.py` `CAPABILITY` map for routing dimensions to existing experiments. Nothing was duplicated.

Added: `contract.decision_effect(record)` classifies what a correction did: NO_DECISION_EFFECT, PARTIAL_DECISION_EFFECT, FORECAST_EFFECT_ONLY, UNCERTAINTY_EFFECT_ONLY, ACTION_CHANGED, RISK_CHANGED, EXECUTION_CHANGED, UNRESOLVED. A missing field is UNRESOLVED, never "no effect". A forecast or uncertainty change that did not reach the action is **not** a change in the decision. The existing words DECISION_EFFECT_CONFIRMED maps to ACTION_CHANGED.

Not done: the routing outcome is not reported back onto the originating question; `fusion-lab/correction.py` does not emit the finer classes. Both are listed in KNOWN_LIMITATIONS.md.
