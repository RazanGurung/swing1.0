# Handoff for Codex — Historical Replay & Learning

Branch `feature/autonomous-historical-replay`, worktree `C:\Users\razan\Desktop\jev-historical-replay`, based on `feature/autonomous-correction-evolution` (`37604da`, which already contains every other feature branch).
Nothing has been pushed, merged or deployed. Nothing was run against Ubuntu or any production database; the recovered archive was only read through its confirmed schema in tests on synthetic files.

## What is built, with the tests that cover it
Python (`research/ubuntu/replay-lab`, 124 tests, also passing on Linux Python 3.10 under WSL): protocol and calendar, read-only sources, calendar-aware coverage, virtual clock, point-in-time access,
poisoning harness, parity library, six-member forecast provider, bounded Level-1 outcomes, recovered-history adapter, native weekly/monthly grids, derived Monday weeks, pinned input generation, runner with
isolated Fusion ledgers (Level 1 and Level 3), benchmarks, improvement verification and holdout ledger, publication, command line, deployment scripts.
Go: `/api/research/replay/*` (6 read-only routes), route policy, route inventory, service tests. Frontend: six pages in a new group, 2,379 frontend tests pass, production build done (`web/dist` rebuilt).
Also: a P0 fix in `fusion-lab/correction.py` (incomplete counterfactuals no longer count as confirmed evidence; commit `ee99e21`; Fusion 137 tests pass).

## Acceptance status (no claim rests on mock data alone; "synthetic" means the real engines ran on generated data)
| Capability | Status |
|---|---|
| Read historical data without duplicating it | COMPLETE_AND_TESTED |
| Detect gaps and unknown coverage | COMPLETE_AND_TESTED (native monthly grid reported, not assessed) |
| Process history at accelerated speed | COMPLETE_AND_TESTED (≈10 slots/s on the dev machine, see BENCHMARKS) |
| Prevent access to future information | COMPLETE_AND_TESTED for candle-driven decisions; the Level-3 market read has no poisoning test yet |
| Reproduce deterministic decisions | COMPLETE_AND_TESTED |
| Compare replay with recorded live behaviour; explain mismatches | IMPLEMENTED_AWAITING_REAL_DATA (no recorded live cases fed in; no daily parity job) |
| Reuse analytical and ML engines | PARTIALLY_IMPLEMENTED (Track B ML and structure yes; analytical models and hypothesis engine no) |
| Reuse Central and Fusion decision implementations | PARTIALLY_IMPLEMENTED (Fusion yes; Central's historical decisions BLOCKED_BY_EXTERNAL_DEPENDENCY: need Central's own state) |
| Reuse the position-specific simulator | IMPLEMENTED_AWAITING_REAL_DATA (ran on Fusion's synthetic marks/books world; real coverage unknown) |
| Evaluate leverage without exceeding 20× | COMPLETE_AND_TESTED |
| Evaluate accepted and rejected trades | PARTIALLY_IMPLEMENTED (accepted settle; rejected opportunities' counterfactual outcomes are not evaluated) |
| Learn incrementally from matured outcomes | PARTIALLY_IMPLEMENTED (members refit incrementally; Fusion's learned correlations/skill, rehabilitation, weighting are not fed) |
| Generate and test corrections | NOT_IMPLEMENTED |
| Preserve failed experiments and explanations | PARTIALLY_IMPLEMENTED (immutable experiments and incidents; no explanations) |
| Compare frozen, adaptive and evolving portfolios | PARTIALLY_IMPLEMENTED (frozen baseline, primary, fixed 1× and ablations are real Fusion portfolios; Evolution Fusion NOT_IMPLEMENTED; Frozen Central UNAVAILABLE; benchmarks computed but not yet in the run summary) |
| Independently evaluate improvement | PARTIALLY_IMPLEMENTED (library tested; no driver that pairs two experiments' outcomes) |
| Separate historical from prospective evidence | COMPLETE_AND_TESTED |
| Resume interrupted experiments | PARTIALLY_IMPLEMENTED (re-running is idempotent and tested; clock checkpoints are not persisted by the runner) |
| Bounded resources | PARTIALLY_IMPLEMENTED (event budget and yield hook; shared guard not wired, so no `run` timer) |
| Preserve existing production infrastructure | COMPLETE_AND_TESTED (read-only; no Ubuntu changes) |
| Read-only dashboard integration | COMPLETE_AND_TESTED (Go and render tests; no browser pass) |
| Actionable Ubuntu deployment handoff | PARTIALLY_IMPLEMENTED (staged/transient/dry-run scripts; inventory and publish timers are Codex's to install; no worker/parity/evaluator timers) |
| Regime warm-up adapter, point-in-time proposal contract, knowledge-transfer inbox export, walk-forward driver, stress suite, Decision Evaluation in replay | NOT_IMPLEMENTED |

## Consequences and limitations you should know
* With no point-in-time Regime, Weighting, Risk, Entry/Exit or Rehabilitation records for a historical slot, Fusion records `MISSING` and uses its fallbacks. The P0 evidence gate also means cross-engine
  proposals whose effect stops at an upstream stage are now INCOMPATIBLE until downstream stages are evaluated.
* Level-1 results are intervals; funding is not observed and the adaptive exit policy is not replayed there. Recovered history can only ever be Level 1.
* The venue of the canonical candle store is not recorded (`UNRECORDED`); recovered rows say `HYPERLIQUID`. Mixed-venue series are reported, and parity never compares across venues.
* Level 1 uses `maximum leverage = 20` (the protocol ceiling) because the venue's historical maximum is not recorded.
* Pre-existing Go failures (websocket package) exist on the base commit and are unchanged.

## Dependencies on Ubuntu
`~/trackb-ml` and `~/trackb-structure` (source, unmodified), `~/fusion-lab` (code), `~/execution-lab/current` (shared simulator), `~/central-lab` (pinned mechanics), `~/jev-lab/history`, the market archive and
paper feed (read-only), optionally `~/hl-history-20261228/history.sqlite`. Writes only to `~/replay-lab/{state,locks,logs,releases}` and `~/jev-lab/research/runtime/replay`.

## Verification commands
`sh deploy/verify-replay-engine.sh <dir>`; `python3 -I -m replaylab inventory --root ~/replay-lab --home ~`; expected first health state: coverage run recorded, summary `state: NO_DATA` for experiments, every gate absent.
Track A is not affected by any step (no timer, no service, no file under protected paths).
