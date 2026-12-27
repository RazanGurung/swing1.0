# Architecture

```
 Fusion DB (read-only) ──┐
 leverage DB (read-only) ┼─►  register ─► evaluate ─► coverage/health ─► publish ─► Go API ─► dashboard (4 pages)
 Central ledger (RO)  ───┘        │            │
                                   └─ learn:  patterns ─► threshold replay ─► research questions ─► verification
                                                                     └─► research-inbox/<proposal>.json  (versioned, advisory)
```

State: one SQLite file (`~/decision-evaluation/state/evaluation.db`, WAL). Immutable tables (append-only triggers): protocols, decision reviews, abstention conditions, decision evaluations, outcome links, pattern events and members, improvement events. Mutable tables hold only workflow state (statuses, patterns, questions, proposals, coverage, runs, incidents). References, not copies: market data and scenario results stay in their owners.

## Reuse inventory

| Capability | Existing implementation | Missing functionality | Extension made |
|---|---|---|---|
| Position simulation, liquidation, costs | execution-lab simulator, used by Fusion and the leverage engine | none | none: this engine never simulates |
| Counterfactual alternatives (1x to 20x, margins, both directions) | leverage-lab `leverage_scenario_specs/results` (about 363 per opportunity) | not consumed for rejected Fusion decisions | read through a versioned lookup (see INTEGRATION_CONTRACT) |
| Fusion decision record with all 22 stages | fusion-lab `fusion_decisions.stages` | only the first stop is recorded | independent blocking conditions are re-derived from the stored stage data |
| Fusion rejection replay | fusion-lab `analysis.missed_opportunities` (1x only) | unsettled replays were silently skipped | attempts are now recorded with a reason, bounded to six, budget reserved (Fusion patch) |
| Mistake memory | fusion-lab `mistakes()`, leverage `mistakes` | profitable trades skipped; fixed $2 opportunity threshold | not changed (see limitations); this engine keeps success and weakness patterns separately |
| Candidate lifecycle (screen, walk-forward, shadow, review, promote/rollback) | fusion-lab and leverage-lab lifecycles | no input from rejected opportunities | proposals published to an isolated inbox; stages counted from the owners' own events |
| Independent evaluation and bootstrap statistics | `stats.py` (copied from leverage-lab), Fusion `evaluator.db` | no whole-decision-set evaluation | `skill.py`: per-independent-opportunity, time-block bootstrap, Holm, matched random test |
| Resource guard, slice, heavy lock | `~/jev-capacity/guard`, `jevlabs.slice`, `resources.py` | none | reused unchanged |
| Snapshot publication and Go API | leverage-lab `publish.py`, `internal/research/leverage.go` | none | same envelope, same consistency check, 10 routes |

## Learning loops: state before this work and now

| Loop | Before | Now |
|---|---|---|
| Fusion rejection replay at 1x | ran; silent when a replay could not settle | visible, bounded, diagnosed (Fusion patch) |
| Fusion rejection at other leverages | missing | taken from the leverage engine's settled scenarios |
| Profitable trades analysed | skipped by mistake classification | evaluated (quality dimension, success patterns) |
| Rejections in the improvement dataset | absent (screen used executed positions only) | threshold replay uses the whole eligible set |
| Correct abstentions | little analysis | avoided-loss accounting, conservatism signal |
| Opaque zero-throughput jobs | reported OK with 0 reviewed | degraded health with a diagnosis |
| Proposal to promotion | no link from evaluation findings | **disconnected by design**: advisory inbox, consumed by nothing yet |

## Data integrity

Every review stores ten timestamps (decision freeze, registration, forecast availability, information cutoff, market event, source observation, outcome, evaluation, publication, review). Evaluation reads only what existed at the freeze, except the alternatives' outcomes, which are by definition later. Reconstructed history keeps its provenance and is never counted as prospective. The 30-minute prospective eligibility rule is untouched.
