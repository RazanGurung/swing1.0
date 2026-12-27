# Exploration protocol (`leverage-protocol-v1`)

The protocol is frozen in `protocols/protocol_v1.json`; its SHA-256 is recorded in `leverage_protocols` on first start and checked on every start. A change is a new version, never an edit.

## Which opportunities

Every Fusion primary decision (TRADE or NO_TRADE) for a BTC or ETH 4-hour slot, plus any Central decision Fusion did not cover. The base side is the side of the model's own probability
(`p > 0.5` long, `p < 0.5` short). A decision with no side at all is recorded as an exclusion with its reason, not silently skipped.

Opportunity id: `O-` + the first 24 hex characters of a digest of (asset, slot, protocol). Registration is idempotent.

## Timing and provenance

Slot `i` covers `[B*i, B*(i+1))` with `B = 4h`. The decision is made during slot `i+1`; the target entry is the open of slot `i+2`; the settlement horizon is the target plus two bars.
An opportunity registered at or before its first entry tranche is `PROSPECTIVE_SHADOW`. One registered later (catching up after downtime, or reconstructing history) is
`HISTORICAL_RECONSTRUCTION`; it is labelled as such everywhere and **never** counts toward the 16-week prospective requirement.

## The scenario universe (about 363-368 per opportunity)

| Family | Count | Definition |
|---|---:|---|
| Grid | 220 (+ 20 for the directional experiment) | leverage 1..20 x margin {25, 50, 75, 100, 150, 200, 250, 300, 400, 500, 750, 1000} USD, base side |
| Fixed notional | 56 | notional {500, 1000, 2000, 5000} USD at each leverage 1..20; margin = notional / leverage (infeasible below the 10 USD minimum or above 1500 USD) |
| Equal risk | 52 | risk {0.5%, 1%, 2%} of reference equity, stop distance = 2 x realised sigma; margin = risk / (stop x leverage), clamped to 10..1500 USD |
| Directional | 20 | the **opposite** side at 250 USD margin, leverage 1..20, as a separate experiment |
| No trade | 1 | the zero-exposure benchmark (zero because nothing is placed, not because evidence is missing) |

Scenarios that coincide across families are stored once and reachable from each family's cell key (`G:lev:margin`, `N:notional:lev`, `R:risk:lev`).
A scenario whose leverage exceeds the venue's maximum for the asset is recorded `INFEASIBLE` with the reason. The directional experiment never uses the winning direction: it is always
the opposite of the model's own side, fixed at registration.

## Settlement

`settlement.settle_due` takes due queue entries in checkpointed batches (at most 800 scenarios or 200 s per run), calls the shared simulator with the plan's entry and exit rule, and
classifies each result:

| Evidence class | Meaning | Used for learning |
|---|---|---|
| `CONFIRMED_SIMULATION` | settled by the simulator on observed marks, funding and (where available) depth | yes |
| `POSITION_SPECIFIC_ESTIMATE` | settled, but a documented approximation was needed (flag recorded) | yes, never counted as confirmed |
| `PARTIAL_EVIDENCE` | some inputs missing; bounds recorded | no |
| `UNRESOLVED` | still open after `unresolved_after_ms` (48 h) | no |
| `INFEASIBLE` | cannot be placed | no |
| `MISSING_MARKET_DATA` | the price path needed does not exist | no |

Results that would lose more than the margin are clipped to the margin and flagged. Results are never linearly rescaled from another scenario.
