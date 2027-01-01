# Reuse matrix

| Need | Reused | New |
|---|---|---|
| EV arithmetic, costs, regime/weighting fallbacks | Fusion `pipeline.py` stages (reproduced exactly; test asserts equality) | `economics_core` optional parameters, default off |
| Challenger lifecycle, proposal review | Fusion `correction.py` inbox contract (v2), challenger portfolios | economics inbox directory scan |
| Candles | replay engine's pinned `CandleSource` | none |
| Execution-equivalent outcomes | Fusion counterfactuals / position results with the same evidence gate | none |
| Promotion, canary, rollback | promotion-lab | economics route recorded as an explicit blocker (needs protocol v2) |
| Dashboard / API | Research Lab shell, Go research service, route policy/inventory | seven pages, ten read-only routes |
| Calibration, payoff, selection-bias, action scoring, mistake memory | none existed | `calibration`, `payoff`, `bias`, `actions`, `errors` |
