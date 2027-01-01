# Verification plan

Tests written, **never run** (testing freeze): `rehabilitation-lab/tests/test_specialist_identity.py`, `promotion-lab/tests/test_replay_shadow_handoff.py`. They cover identity refusal, unknown versions, right-but-ignored attribution, lifecycle ordering, decision-effect classification, and that replay success cannot reach SHADOW_COLLECTING.

Not written: tests for `consumption_stage` / `route_of`, for the dashboard class display, and the 30 scenarios as executable tests (see ACCEPTANCE_SCENARIOS.md). After the freeze is released, an independent party should run these, then the wider suites, then decide.
