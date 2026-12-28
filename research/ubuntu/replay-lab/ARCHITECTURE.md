# Architecture

```
canonical stores (read-only, never copied)           replay engine (own state only)                    publication
 jev-lab/history  hot snapshot + cold archive  ─┐
 hl-history-20261228 (recovered extension)     ─┤   sources.py / recovered.py   one pinned input generation
 market-archive/events.db  books, trades       ─┼─►  access.py  PointInTime  ──►  runner.py (VirtualClock events)  ──►  isolated Fusion DB per experiment
 paper-feed/feed.db  marks, funding            ─┘   leakage.py  poisoning         │  FORECAST → DECISION_CUTOFF → OUTCOME_MATURITY
                                                     members.py  six forecasts     │  decide() 22 stages, PF ledger, simulator / bounded.py
                                                     parity.py  Modes A/B/C        └► replay.db: rp_decisions, rp_outcomes, rp_incidents …
                                                     verify.py  paired bootstrap, holdout ledger          publish.py ─► runtime/replay/*.json ─► Go /api/research/replay/* ─► dashboard
```

* **One decision implementation.** `fusionkit.py` loads fusion-lab unmodified; the runner calls `pipeline.decide`, `Engine.record`, `portfolio.open_position/settle/reconcile`. A replay decision is
  therefore the same 22-stage record a live shadow decision is, marked `HISTORICAL_RECONSTRUCTION`, never `PROSPECTIVE_SHADOW`.
* **Two evidence levels are actually settled.** LEVEL_3 (marks + order books present): the shared `simulation.simulate` with Central's pinned fee, slippage, funding and liquidation, called with a
  historical provenance (class `POSITION_SPECIFIC_SIMULATION`, confirmable). LEVEL_1 (candles only): `bounded.py`, an interval (conservative … optimistic), class `CANDLE_BOUNDED_ESTIMATE`, never confirmable.
* **Isolation.** Each experiment has its own Fusion database under the lab's `state/experiments/<id>`; `replay.db` is append-only (triggers) except `rp_meta`. An experiment id is immutable: re-using it
  with a different configuration or input generation is refused.
* **Deterministic.** Same-instant events follow the protocol's order (a learning step can never see an outcome that matures at its own decision instant); the clock keeps a hash chain; re-running a
  finished range changes nothing (decisions and outcomes are written once).
* **Fail safe.** Missing data is reported and a decision takes Fusion's documented fallback; nothing is back-filled from today's state, no zero is invented, a changed input generation stops the run.
