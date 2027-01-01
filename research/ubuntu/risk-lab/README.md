# JEV Autonomous Risk, Leverage and Capital Allocation Engine (ARLCA)

Shadow research only. This engine decides, for every opportunity Central Intelligence trades, what a better risk decision would have been:
whether to trade at all, how much margin, and which leverage from 1x to 20x. It records those decisions before the outcome is known, settles
them against Central's own recorded trial results, and independently measures whether they beat Central and fixed 1x. It never changes a
Central order, leverage, position size or paper account, and it can never exceed **20x leverage** (see "The ceiling").

Standard library only (Python 3.9+, SQLite). Runtime state lives in its own `risk.db`; every protected source is opened read-only.

## What it does

1. **Ingest** Central's ledger (read-only): each opportunity, the leverage Central chose, and Central's complete leverage trial (the simulated
   result at every leverage up to its cap). One opportunity is one observation, however many leverage levels were simulated for it.
2. **Assess** 21 candidates (no trade, then 1x to 20x). Each has margin, notional, fees, slippage, funding when known, a liquidation distance
   and machine-readable rejection codes (`INSUFFICIENT_MARGIN`, `RISK_BUDGET_EXCEEDED`, `EXCESSIVE_LIQUIDATION_RISK`, `HIGH_UNCERTAINTY`, ...).
3. **Learn** with hierarchical evidence pooling (context, coin and direction, coin, all). Evidence is similarity-weighted, shrunk toward zero
   edge, and a leverage above 1x needs a positive cautious estimate; with fewer than 12 comparable opportunities the answer is 1x or no trade.
4. **Size** margin by fixed, equity-fraction, risk-budget, volatility-scaled or quarter-Kelly rules; all clamped to hard limits.
5. **Allocate** BTC and ETH jointly: correlated same-direction positions are scaled so the pair carries no more risk than two independent ones,
   and capital is reserved atomically.
6. **Protect**: drawdown states (normal, caution, reduced risk, defensive, capital preservation, recovery) that only ever reduce exposure.
   No martingale, no loss chasing.
7. **Compare** up to 13 experimental portfolios (two need a sibling engine: market regime and model weighting) against Central's actual result and fixed 1x, with block-bootstrap intervals.
8. **Review** each challenger once, by a frozen protocol (12 complete prospective weekly blocks, Bonferroni-adjusted sign-flip test against
   Central and fixed 1x, a minimum effect, and drawdown and liquidation guards). Nothing else can create a verdict.
9. **Remember** mistakes (for example "a higher leverage reversed a profitable 1x trade") and unsuccessful challengers so they are not retried.
10. **Publish** atomic JSON snapshots for the dashboard.

## What is reused, not rebuilt

Central's `margin.py` (liquidation and maintenance margin), `execution.py` (fee, slippage, sizing, its adaptive-v1 `choose`) and `bridge.py`
are loaded unmodified from `~/central-lab` and only if their sha256 matches the pinned values in the protocol (line endings normalised). A
changed Central rule disables the evaluations that need it and records an incident; it never silently changes what a result means.
`existing_adaptive` replays Central's own `choose()` and is checked against what Central actually chose (`replica_checks`).

## The ceiling

20x is enforced independently in the protocol loader, the candidate generator, the decision validator, the database (CHECK constraints on
leverage, notional and the integration export), the publisher and the dashboard. An invalid value (over 20, negative, fractional, boolean,
NaN, a string) is rejected and recorded, never clamped to a valid one. A policy proposing 25x produces a no-trade and an incident.

## Evidence honesty

* A decision is **PROSPECTIVE** only if it was registered within 15 minutes of Central's entry, before any outcome existed, by a policy created
  before that entry. Everything else is **HISTORICAL_RECONSTRUCTION** and is kept in separate columns everywhere.
* Settlement uses Central's recorded trial vector: a decision at leverage L and margin M settles as `vector[L] * M/500` (flagged approximate
  when M is not 500). A leverage above Central's cap for that trial is unresolved, never zero. An explicit no-trade is an explicit zero.
* Hindsight ("the best leverage would have been 7x") is stored apart, labelled `HINDSIGHT_ONLY`, and no decision code reads it.
* Conclusions are one of `INSUFFICIENT_EVIDENCE`, `NO_CONFIRMED_IMPROVEMENT`, `FIXED_1X_CURRENTLY_SUPERIOR`, `EXISTING_POLICY_CURRENTLY_SUPERIOR`,
  `ADAPTIVE_LEVERAGE_UNDERPERFORMING`, `ADAPTIVE_RISK_IMPROVEMENT_CONFIRMED`. The live Central ledger held about two completed leverage
  trials when this was written, so expect `INSUFFICIENT_EVIDENCE` for a long time. That is the correct answer, not a fault.

## Promotion

Level 1 research acceptance and level 2 shadow champion are recorded by the frozen review. **Level 3, active paper integration, is disabled by
design**: `promotion_decisions` and `integration_exports` carry a `production_activation CHECK (= 0)`, and the published integration document
(`integration/central-risk-shadow.json`) states `SHADOW_ONLY`. Enabling it needs separate approval and new code. Real trading is out of scope.

## Layout

| Path | Purpose |
|---|---|
| `engine.py` | one bounded execution (`--mode light|heavy|cycle|status|...`), per-lane locks, resource deferral |
| `configuration.py`, `protocols/protocol_v1.json` | constants and the frozen protocol (sha256 pinned by a test; `-text` in `.gitattributes`) |
| `database.py` | schema (31 tables), immutability triggers, CHECKs |
| `adapters/` | read-only Central, market context, Central mechanics loader, optional regime and weighting contracts |
| `leverage/`, `risk_budget/`, `sizing/`, `allocation/`, `drawdown/` | the risk calculations |
| `learning/`, `policies/`, `evaluation/` | evidence pooling, the decision pipeline and policy catalogue, performance and the frozen review |
| `reporting/export.py` | atomic snapshot publication |
| `launch.sh` | sandboxed launcher (Landlock, no network syscalls, read-only protected sources) |
| `tests/`, `test.py` | 88 tests; `python3 -IBS test.py` runs all of them |

## Running locally

```
cd research/ubuntu/risk-lab
python -IBS test.py                  # full suite, temporary databases only
python -IBS engine.py --root /tmp/risk --home /tmp/home --mode status
```

Deployment is described in `HANDOFF.md` in this directory. Nothing in this directory starts itself.
