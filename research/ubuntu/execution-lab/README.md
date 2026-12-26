# Autonomous Entry and Exit Intelligence Engine (AEEI) and position-specific simulator

Shadow research only. This engine asks: *given a trade opportunity Central has already decided to take, would a different entry, a different exit or a
different leverage and margin have produced a better net result, and can that be proven rather than assumed?*

It never changes a Central order, leverage, position size, paper account or forecast, never touches an exchange or credentials, and can never
produce a leverage above 20x (an invalid value is rejected, never clamped). Protected databases are only ever opened read-only.

## Layout

| Directory | Purpose |
|---|---|
| `simulation/` | **The canonical position-specific financial simulator.** Independently importable, standard library only. Other engines (risk, weighting, a future trade-attribution engine, central-intelligence evolution, strategy discovery) must consume it instead of building competing simulators. |
| `entry/`, `exits/` | Entry policies (immediate, delayed, confirmation, pullback, breakout, retest, volatility stabilisation, better liquidity, reduced, staged, skip) and exit policies (Central's own, fixed hold, stops, targets, trailing, structure, prediction deterioration, regime transition, time decay, partial profit, risk budget, hybrid). |
| `policies/` | The policy library (48 policies) and the point-in-time selector used by the adaptive policies. |
| `attribution/` | Foundational trade attribution: decision reconstruction, prediction correctness, entry and exit quality, leverage, margin, fees, funding and liquidation attribution, excursions, counterfactuals, missed and avoided opportunities, persistent mistake memory. Modular so a future full Trade Decision Attribution engine can extend it. |
| `evaluation/` | Paired comparisons, windows (24h, 7d, 30d, 60d, 90d, lifetime) and evidence labels. |
| `adapters/` | Read-only access to Central's ledger and optional contracts for risk (`risk-v1`) and regime (`regime-v1`) intelligence. |
| `reporting/` | Atomic publication of the dashboard snapshots. |
| `database.py`, `engine.py`, `protocols/protocol_v1.json` | The engine's own SQLite database, scheduler and the frozen review protocol (pinned by a test). |

## The simulator

`simulation.simulate(...)` settles one proposed position (asset, side, leverage 1x to 20x, margin, entry plan, exit rule) against public marks,
funding rates and archived order books:

* **Central's own mechanics are reused, unmodified.** `margin.py`, `execution.py` and `bridge.py` are loaded from `~/central-lab` only if their sha256 equals
  the pins in the protocol (the engine fails closed otherwise). Fees (5 bp per side), slippage, funding and liquidation are Central's.
* **Position-specific, not scaled.** Fills walk the archived book for that position's own size, so a larger position can fill partially and at
  worse prices. The old approximation (Central's result multiplied by a margin ratio) survives only as a labelled diagnostic and can never confirm anything.
* **Leverage above Central's own trial cap** (up to 20x) is simulated directly, including its liquidation.
* **Honest gaps.** A missing quote or funding rate gives `UNRESOLVED` with no net result (never zero). A path gap over 35 seconds gives
  `INCOMPLETE_EVIDENCE`. When a stop and a target are both touched inside one mark interval the result is a `CONSERVATIVE_BOUNDED_ESTIMATE`.
  A real, known zero exposure (an expired or skipped entry) is `NOT_FILLED`.
* **No look-ahead.** Exit rules see marks at or before the current time; exits execute at a later quote (5 s latency, retried for up to 120 s).
* **Known approximation.** A multi-tranche (staged) position is liquidation-tested per tranche with isolated margin, and a liquidation of any tranche
  conservatively loses all open slices. Mark resolution is about 30 s.

## Evidence rules

The unit of evidence is the **opportunity**: many alternatives built from one Central opportunity are one observation. Results are classified as
`ACTUAL_CENTRAL_EXECUTION`, `POSITION_SPECIFIC_SIMULATION`, `HISTORICAL_POSITION_REPLAY`, `PROSPECTIVE_SHADOW_EXECUTION` (confirmable) or
`SCALED_MARGIN_ESTIMATE`, `CONSERVATIVE_BOUNDED_ESTIMATE`, `INCOMPLETE_EVIDENCE`, `UNRESOLVED` (never confirmable).
An opportunity is PROSPECTIVE only if it was ingested within 15 minutes of Central's entry with no outcome known; anything else is a historical
reconstruction, and a late discovery is written to `audit_events`. Adaptive policies choose among library policies using only results settled before
the opportunity's entry (a point-in-time selector).

The frozen review runs once per policy and needs at least 12 complete prospective weekly blocks versus both `central_original@1` and
`immediate_entry@1`, with Bonferroni correction, a sign-flip test on weekly means, a minimum effect of USD 0.5 per opportunity and drawdown and
liquidation guards. Level 1 (research accepted) and level 2 (shadow champion) are written only from a completed review. Level 3 (active paper
integration) cannot be written: `production_activation` is a `CHECK (= 0)`.

## Running

```
python -IBS test.py                       # 62 tests, standard library only, temporary databases
python -IBS engine.py --root ~/execution-lab --home ~ --mode light|heavy|cycle|status
```

On Ubuntu it is started by `launch.sh` through `~/jev-capacity/guard` in `jevlabs.slice` (see `HANDOFF.md`). Never run it against production
data from a development machine.
