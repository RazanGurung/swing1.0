# Autonomous Model Rehabilitation Engine (AMRE)

Finds models that are weak or were rejected, diagnoses *why* from measured evidence, proposes testable improvement hypotheses,
generates a small number of candidate models from an **approved library**, validates them historically and prospectively, and
remembers what failed. It only ever produces **research evidence**. It never replaces a model, changes a weight, touches Central
Intelligence, a paper portfolio or leverage, and it cannot trade (promotion level 3 is disabled by protocol and by a database CHECK).

Standard library only. One bounded execution per timer tick, resumable from its own database. Runtime data lives outside Git.

## Isolation

| Protected system | How it is protected |
| --- | --- |
| ml-evaluation `models.db`, trackb-ml `research.sqlite`, analytical-evaluation `audit.db`, evaluation-lab | opened only through `database.read_only()` (`mode=ro`, `query_only`, 250 ms wait, no long transaction). The launcher's Landlock rules grant read access to exactly those files. Only `database.open_engine_db()` can open a writable connection and it refuses protected paths. A test forbids `sqlite3.connect` anywhere else. |
| Models, weights, forecasts, evaluation records | never written. Candidates are configurations plus fitted parameters stored in the engine's own database. |
| Track A, Track B validation (sealed holdout), Central Intelligence, paper trading | not read, not imported (static test), not restarted. New units are **not** named `jev-*` (Track A hashes those) and the persistent install is refused before the verification window ends. |
| Exchange / trading | no exchange code, credentials, network or process-spawning capability (static test + `SystemCallFilter` blocks network syscalls). |
| Schedules | the crontab and existing timers are never edited. Activation is a new transient (or, after the window, persistent) user timer. |

## Layout

```
engine.py            lifecycle state machine, task scheduling, CLI (python3 -IBS engine.py --mode cycle --trigger timer)
configuration.py     classifications, verdicts, stages, approved strategy names, resource floors, path layout
protocols/protocol_v1.json   FROZEN thresholds; stored with its sha256 in validation_protocols and never silently replaced
database.py          migrations, immutability triggers, read-only connections
stats.py             deterministic statistics (sign-flip test, block bootstrap, Platt fit, calibration)
source_adapters/     ml.py, ml_model.py (pinned mirror of the production model), analytical.py, base.py
diagnostics/         regimes.py (leak-free tags), metrics.py, eligibility.py (classification), diagnose.py
candidates/          library.py (approved modifications), hypotheses.py, generator.py (budget + research memory)
backtesting/         splits.py (purge/embargo, holdout-exposure ledger), historical.py (screening)
validation/          walk_forward.py
shadow/              shadow.py (prospective registration + settlement)
evaluation/          pairs.py, review.py (independent frozen review)
knowledge/           memory.py (research memory)
reporting/           export.py (atomic versioned snapshots), performance.py (improvement verification)
resources.py         pressure detection, single-instance lock, run-time budget
tests/  test.py      70+ tests, temporary databases only
launch.sh            sandboxed tick (Landlock, CPU/memory/IO limits)
```

## Lifecycle (persistent, resumable)

`MONITORING → UNDERPERFORMANCE_DETECTED → ELIGIBILITY_CHECK → FAILURE_DIAGNOSIS → IMPROVEMENT_HYPOTHESIS → CANDIDATE_GENERATION →
HISTORICAL_BACKTEST → WALK_FORWARD → SHADOW_TEST → INDEPENDENT_COMPARISON → PROMOTION_OR_REJECTION → KNOWLEDGE_RETENTION → CLOSED`

Every stage is a row in `cycle_stages` (status, timestamps, inputs, result, failure reason, protocol and software version). A restart
resumes at the stored stage; completed experiments are never repeated (primary keys + `INSERT OR IGNORE`); stages found `RUNNING`
after a crash are re-queued; abandoned runs are marked `ABANDONED`.

## Classification

`HEALTHY, INSUFFICIENT_EVIDENCE, DECLINING, UNDERPERFORMING, REJECTED, REHABILITATION_ELIGIBLE, REHABILITATION_IN_PROGRESS,
WAITING_FOR_DATA, BLOCKED, UNSUPPORTED`. Insufficient evidence is never failure. An existing engine rejection (training-frequency
baseline kept because the challenger was flagged) is preserved as `REJECTED`; with fewer than 200 forward labels such a model is
diagnosed on a **verified historical replay** (the pinned model mirror must first reproduce the parent's stored coefficients).

## Evidence discipline

* Diagnoses are associations (`claim_type = ASSOCIATION`), `SUPPORTED` only when the 95 % block-bootstrap interval excludes the null.
* Hypotheses freeze their success criteria (digest + database trigger); the protocol decides the margin, window and thresholds.
* Candidates are configurations from the approved library only (`candidates/library.py` validates strategy and parameter names).
  Abstention falls back to the parent's training-frequency baseline so selective coverage cannot inflate a score. A candidate is
  blinded to `y` and `pay` of the row it predicts.
* Historical screening uses chronological purged/embargoed splits. Every use of data is written to `holdout_exposures`; a range exposed by
  diagnosis, monitoring, selection or another cycle is never called an untouched holdout. When no independent historical holdout exists the
  result says so and prospective shadow testing is required.
* Shadow predictions are registered **before the target candle opens**, are immutable, and are scored against the parent on matched
  opportunities. Opportunities missed during downtime are recorded as missed and are never reconstructed.
* The review is run **once per fixed window** (12 UTC-week blocks, ≥ 40 matched labels each, ≥ 84 changed predictions): exact sign-flip test
  on weekly paired Brier gains around a 0.001 margin, Bonferroni over the candidates of that cycle, block-bootstrap interval, effect size,
  protected metrics (log loss, calibration bias, per-regime Brier, paper net result, drawdown, coverage ≥ 0.8). Interim looks never give a verdict.
* Promotion: level 1 research registry and level 2 integration eligibility are recorded automatically; level 3 production activation is `NOT_ENABLED`.

## Database (`~/rehabilitation-lab/state/rehabilitation.db`)

Versioned migrations (`PRAGMA user_version`), foreign keys, WAL. Immutable (trigger-protected): shadow predictions and outcomes,
statistical reviews, historical/walk-forward results, lineage, artifacts, diagnoses, hypotheses' success criteria, candidate configuration,
terminal candidate verdicts, audit events, holdout exposures. 27 tables; see `database.py`.

## Scheduling and resources

One timer tick every 5 minutes (offset `:03`), no daemon of its own. Inside a tick: source monitoring (every tick, recorded every 15 min),
shadow registration (5 min), settlement (15 min), eligibility assessment (6 h), diagnosis and generation (daily gate), historical / walk-forward
validation as resources allow, reviews at the fixed boundary, snapshot export. Limits: `Nice=19`, idle I/O, `CPUQuota=20%`, `MemoryMax=256M`,
`RuntimeMaxSec=270`, one instance (flock), heavy stages deferred when load ≥ 0.75 × CPUs, available memory < 400 MB, or disk < 1 GB.
Budgets: ≤ 3 candidates per parent per cycle, ≤ 10 per day, one heavy job at a time, 14-day cooldown after failure, pause after 3 failed cycles.

## Published snapshots (`~/jev-lab/research/runtime/rehabilitation/`)

`status.json summary.json models.json candidates.json learning.json incidents.json performance.json models/<id>.json manifest.json`
Schema version 1, snapshot id, generated time, source freshness, atomic writes, last good snapshot kept on failure, no paths or credentials.
The Go API serves these files read-only (`/api/research/rehabilitation/*`).

## Tests

`python3 -IBS test.py` — unit, integration, safety, recovery and controlled scientific scenarios (better / worse / random / overfitted /
leaky / insufficient / selective-coverage / worse-risk candidates). Uses temporary databases and synthetic data that never reach a report.

## Deployment

`deploy/install-rehabilitation.sh`, `verify-rehabilitation.sh`, `rollback-rehabilitation.sh`, `deploy/systemd/rehabilitation-engine.{service,timer}`.
Install is idempotent and versioned; rollback stops only this engine and keeps all records. Autonomous operation is claimed only after
`verify-rehabilitation.sh` sees a **timer-triggered** run (`engine_runs.trigger_source = 'timer'`).

## Known limitations

* Only the directional ML streams can use refit-type interventions (they need the feature vector and the verified model mirror); analytical
  streams are limited to post-hoc probability interventions. Central Intelligence has no adapter yet (extension point: `source_adapters/`).
* Historical replay of a parent re-fits at fold origins rather than replaying its actual retraining cadence.
* Prospective evidence takes time: the first fixed review needs 12 full weeks of matched observations per candidate.
