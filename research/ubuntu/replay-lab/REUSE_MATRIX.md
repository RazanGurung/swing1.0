# Reuse matrix

| Component | Classification | How it is used |
|---|---|---|
| Fusion `pipeline.decide` (22 stages), `Engine.record`, `portfolio` ledger, ablation portfolios | REUSE_UNCHANGED | loaded by `fusionkit.py`; per-experiment isolated DB. `fixed_1x`, `frozen_baseline` and the ablations are Fusion's own portfolios |
| Execution-lab `simulation.simulate`, exits, `Account`; Central's pinned `margin/execution/bridge` | REUSE_UNCHANGED | LEVEL_3 settlement via Fusion's `simlib.Sim`; provenance HISTORICAL |
| History lab `read/validate/step/schema/ranges` | REUSE_UNCHANGED | `sources.history_module` loads it privately |
| Track B ML engine (`ml/engine.py`) and structure engine (`structure.py`) | REUSE_WITH_ADAPTER | `members.py` ports only the worker glue (availability slots, refit after 42 rows / 12 when degraded, 84-outcome degradation rule); the model code runs unmodified |
| Fusion `correction.py` evidence gate | REQUIRES_ISOLATED_COMPATIBILITY_CHANGE (done, committed `ee99e21`) | incomplete counterfactuals no longer count as confirmed; replay outcomes obey the same rule |
| Fusion `Engine.observe` | UNSAFE_FOR_HISTORICAL_REPLAY | reads the live ledger, the wall clock and today's published inputs; the runner reproduces its per-slot logic over the point-in-time layer instead |
| `cv.market` | REUSE_UNCHANGED (LEVEL_3) | called with the virtual `now`; LEVEL_1 builds a labelled candle estimate instead |
| Rehabilitation, Weighting, Risk, Entry/Exit, Regime, Leverage-exploration engines | MISSING (point-in-time contract) | their decision-time recommendations for a historical slot do not exist; Fusion records `MISSING` and takes its fallbacks. Not fabricated |
| Hypothesis engine | MISSING | no point-in-time proposal feed for a historical slot |
| Frozen Central's historical decisions | UNAVAILABLE | not reproducible without Central's own state; reported unavailable, parity Mode B only when inputs were recorded |
| Decision Evaluation engine | MISSING (replay driver) | `rp_outcomes.decision_quality` is `NOT_EVALUATED` |
| Recovered Hyperliquid history (`hl-history-20261228`) | REUSE_WITH_ADAPTER | `recovered.py`, read-only, merged at read time |
| Go research service, route policy, inventory, snapshot envelope + manifest consistency | REUSE_UNCHANGED | new read-only `replay` section set |
| Research Lab UI kit and page registry | REUSE_UNCHANGED | `pages-replay.js` |
