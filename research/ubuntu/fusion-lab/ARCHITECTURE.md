# Architecture

```
 Central ledger / forecasts (read-only)         five engine snapshots (read-only, atomic)
        |                                          regime | rehabilitation | weighting | risk | execution  + knowledge policy
        v                                                   v
   central_view.py ----------------> adapters.py (status per input: AVAILABLE, MISSING, STALE, INVALID, FUTURE_DATED,
                                                   MISMATCH, FALLBACK_REQUIRED, UNKNOWN_REGIME; never raises)
                                                           v
                                  pipeline.decide()  22 stages, pure and reproducible, hash-sealed record
                                                           v
        engine.observe -> fusion_decisions (immutable) -> portfolio.open_position (reserves margin)
        engine.positions -> simulation.simulate (shared library, Central's pinned mechanics) -> settle -> ledger events
        analysis.run -> attribution, counterfactuals, mistakes, challengers      evaluator.run -> evaluator.db (read-only on Fusion)
                                                           v
                                  publish.run -> atomic snapshots -> read-only Go API -> dashboard
```

**Isolation.** Dedicated databases `~/fusion-lab/state/fusion.db` and `evaluator.db`. Fusion reads sibling engines only through their published snapshots and
Central only through read-only connections. It writes nothing outside `~/fusion-lab` and `~/jev-lab/research/runtime/fusion/`. Append-only triggers make
decisions, inputs, alternatives, positions, results, ledger events, equity points, attributions, counterfactuals, mistakes, candidate events, reviews and input
snapshots immutable. Only the candidate status row can change.

**Shared simulator.** `execution-lab/simulation` and `execution-lab/exits` are the canonical position-specific settlement. Central's `margin.py`,
`execution.py`, `bridge.py` are loaded unmodified and sha256-pinned; a mismatch makes simulation unavailable and Fusion opens nothing (it never falls back to a private
implementation).

**Portfolios.** `fusion-primary`, `fusion-frozen-baseline` (permanent, never changes), six ablations (no regime, no weighting, no rehabilitation, no risk engine,
fixed 1x, no adaptive entry/exit) and bounded challengers. Each has the same starting capital as Central (10,000 USD, 500 USD base margin).

**Concurrency.** Light jobs (observer, positions) never wait for heavy jobs (analysis, evaluator); heavy jobs take the shared guard lock.
