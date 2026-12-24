# Analytical Model Registry

A read-only registry and dashboard of every analytical model JEV develops, tests, rejects and improves.
It extends the [Research Lab](RESEARCH_LAB.md) with the tabs **Analytical Models**, **ML Engine**, **Validation**
and **Improvement**. The old **Models** tab (language-model benchmarks) is now labelled **LLM Evaluations**; its
id and its `/api/research/model-evaluations` endpoint are unchanged.

## Architecture

```
trackb-ml (SQLite+status)  ─┐
trackb-structure (registry ├─ read-only ─▶ export_registry.py ─ atomic JSON ─▶ research/runtime/registry/
 + SQLite)                  │   adapters     (separate process,                        │ bounded, cached reads
track-b-validation status ─┤                 never in a worker)                        ▼
historical_evidence.json ──┘                                              Go API /api/research/*  ─▶ Research Lab UI
```

* The exporter is a separate, stdlib-only Python program (`research/registry/`). It is **not** a research worker, never
  starts research or training, never writes into any source directory, and never touches Track A files.
* SQLite is opened `mode=ro` with `PRAGMA query_only`, in one short transaction, with bounded `LIMIT`s. No database file
  is copied. Failed exports leave the previous snapshot untouched and are visible as `exporter.state = error`.
* Go reads only the published JSON (size-capped, cached by mtime). It has no SQLite dependency and no code path to
  orders, signing or exchanges (enforced by `TestPackageHasNoTradingImports`).
* The browser never reads SQLite. A dashboard request never triggers computation: the API only reads files.

### Extensibility

* A model family is **data**: add it to `definitions/taxonomy.json`, add the model to `definitions/models.json`
  (`--definitions DIR` selects an alternate set), and give it an adapter. `test_new_family_needs_only_definition_data`
  proves that a model with no evidence is shown as *Awaiting data* and never invented.
* The frontend contains no model names. Families, lifecycle labels and filters come from the API.
* Adapters: `historical` (imported scorecards), `ml_engine` (trackb-ml), `structure_engine` (trackb-structure),
  `validation` (frozen holdout). A new engine needs one adapter function returning the same parts
  (`primary`, `versions`, `evaluations`, `mistakes`, `predictions`, ...). See `structure.py` (about 150 lines).

## What is registered (discovered, not invented)

| Group | Models | Source | Lifecycle |
|---|---|---|---|
| Statistical | Statistical response v1 / v1.1 (one model, two versions); Trailing volatility estimate (7d vs 30d) | Windows artifacts (`import_history.py`) | Rejected |
| Market regime | Volatility-state large-move probability; Market regime v1 | artifacts | Rejected / Inconclusive |
| Technical | Directional features (momentum, strength, reversal) | artifacts | Rejected |
| Machine learning | Directional ML engine BTC and ETH | `trackb-ml` | Experimental |
| Machine learning | Frozen seven-day volatility logistic regression | `track-b-validation` | Derived from the protocol clock |
| Technical / regime | Market structure, support/resistance, VWAP proxy, trend-state transition (each BTC and ETH, 8 models) | `trackb-structure` | Experimental |

Planned subfamilies (derivatives and order flow, fundamental/macro, most regime and technical subtypes) exist only in
the taxonomy and are shown separately as planned with no results.

**Counting rules.** *Models* are individual models. Versions, training runs and evaluation records are counted
separately (`reconciliation` in the summary). Identical reproductions of the same historical run are collapsed into
one evaluation (`reproductions: N`). Candidates inside an engine (price, activity, combined, adjusted, ...) are not
models.

## Three separate status dimensions

* **Lifecycle** (planned ... independently_validated ... retired): the scientific decision, with an explanation and the
  evidence source.
* **Operational health** (healthy, delayed, stale, failed, not applicable): is the producing system running? Derived
  from freshness, never from an old success.
* **Scientific evidence** (retrospective exploratory, walk-forward + live, independent sealed/final).

## Sealed independent validation

The frozen validation intentionally withholds interim performance. Enforced in three layers:

1. `sources.validation()` whitelists coverage fields, never opens `history.jsonl`, `first_observations.csv`, `first.csv` or
   `matched.jsonl`, returns performance only from `validation_local/final/report.json`, and rewrites any preliminary
   status that is not `waiting`/`insufficient coverage`/`error` to `sealed`.
2. The Go API removes `final` and result fields from any sealed object (`redactSealed`) and treats a document without a
   final report as sealed even if it claims otherwise.
3. The UI draws nothing but coverage while sealed.

Tests: `SealedValidationTests` (Python), `TestSealedRecordsAreRedactedEvenIfPublished` (Go), and render tests.

## Honesty rules

* No matured forecast means no error statistics (`no_matured_predictions`), never zero.
* A model is not said to have learned because it retrained. Corrections carry a stage from the ladder
  *observed → explained → proposed → implemented → evaluated → independently demonstrated*; every correction found so
  far stops at stage 5 and says why. Unknown explanations read "Explanation not recorded".
* Walk-forward and retrospective results are labelled *historical*; only live shadow or independent records are
  *future data*.
* Probability scores (Brier, log loss) and distribution scores (CRPS) are never described as profit. There is no combined
  or universal score; incompatible metrics are never aggregated.
* Derived values (next cron run, candidate criteria ticks, timeline events reconstructed from stored state) are labelled.

## HTTP API (all `GET`, token-protected when `PEZ_API_TOKEN` is set)

| Endpoint | Content |
|---|---|
| `/api/research/analytical-models` | Paged model rows. Filters `family, subfamily, lifecycle, asset, timeframe, version, evaluation_type, trend, validation_stage, data_available, q`; `sort` (`name, family, lifecycle, last_training_at, last_evaluation_at, evaluation_n, training_n, improvement, ...`), `dir`, `limit` (1-200), `offset`. |
| `/api/research/analytical-models/summary` | Counts, families (planned vs implemented), reconciliation, source freshness. |
| `/api/research/analytical-models/{id}` | Full profile: identity, methodology, status dimensions, performance, versions, evaluations, mistakes, relations. |
| `.../{id}/versions` `.../{id}/evaluations` | Paged sections (`kind` filter for evaluations). |
| `.../{id}/mistakes` | Failure patterns, corrections, observed live errors, the learning ladder. |
| `.../{id}/predictions` | Paged stored forecasts (`status`, `asset`, `error_type`, `call`), newest first; loaded on demand. |
| `/api/research/ml-engine` | Health, per-asset state, candidate comparison, champion/challenger, timeline, coverage, errors. |
| `/api/research/model-validation` | Frozen model, protocol, timing, coverage, pipeline health; sealed. |
| `/api/research/model-improvement` | Direct answers, activity vs evidence vs demonstrated improvement, charts data. |

Envelope: `{api_version, state, message?, freshness, data | items+page, exporter}`. `state` is `ok | empty | disabled |
unavailable | invalid`; `freshness` uses the manifest time (stale after `PEZ_RESEARCH_REGISTRY_STALE_SECONDS`, default
1200); `exporter` shows the last attempt, last success and any error. Unknown model id: 404; malformed id or parameter:
400. Model IDs must match `^[a-z0-9][a-z0-9_-]{0,63}$` **and** appear in the published index before any file is opened.

Environment: `PEZ_RESEARCH_REGISTRY_DIR` (default: `registry` next to `PEZ_RESEARCH_DIR`), plus the existing Research Lab
variables. No unit-file change is needed on the server.

## Exporter

```
python3 -I -B research/registry/export_registry.py \
  --ml-root ~/trackb-ml --validation-root ~/track-b-validation --structure-root ~/trackb-structure \
  --out ~/jev-lab/research/runtime/registry          # add --dry-run to compose without writing
```

Published files (envelope `{schema_version:1, generated_at, items|data}`): `summary.json`, `models.json`, `models/<id>.json`,
`predictions/<id>.json`, `ml_engine.json`, `validation.json`, `improvement.json`, `manifest.json` (written last, with SHA-256
of every file), `exporter_status.json`. Writes are temp-file + `os.replace`. Costs: three small SQLite reads, one
`crontab -l`, one bounded `journalctl --user` read, about 100 KB of JSON per run.

## Historical evidence import

`python -I research/registry/import_history.py <artifact-dir>` reads each run's `scores.json`, verifies it against the
hash recorded by the run itself (`result.json` / `ledger.json`), rejects mismatches, groups identical reproductions, and
writes `historical/historical_evidence.json` with source hashes. Not imported (documented): per-origin forecast ledgers
(`origins.jsonl.gz`), fitted parameters, environment records. Narrative decisions stay in the reports, referenced by hash.

## Limitations (stated, not hidden)

* Per-origin historical predictions are not imported, so historical models show no individual mistakes.
* Only report-stated observations are shown as historical failure patterns, labelled as report text.
* No per-regime results are stored for any model; the regime chart says so.
* Attempt history for the ML engine depends on the user journal's retention; the engine stores only successful cycles.
* With one version per engine model, no trend can be shown; version comparisons need at least two on identical observations.
* The market structure engine's `registry.json` is engine-authored and trusted as such; fields beyond those documented in
  `structure.py` are ignored.
* The validation pipeline's hash lock (`validation_lock.json`) does not currently match `regime.py`, `protocol.json` and
  `regime_protocol.json` in `track-b-validation/`. This predates the registry and is unrelated to it; it is reported, not changed.

## Tests

```
python -I -m unittest discover -s research/registry/tests        # 22 tests: isolation, sealing, reconciliation, failures
go test ./internal/research/ ./cmd/server/
cd web && npx vitest run src/research-lab
```

## Deployment on the Ubuntu host

Only files outside Track A's monitored set are added (`jev/research/registry/`, `research/runtime/registry/`). The exporter
runs from a transient user timer so no unit file is edited and no systemd manager is reloaded
(`deploy/analytical-registry-timer.sh`). Activating the new API and UI needs one restart of `jev.service`, which requires
sudo; use `deploy/activate-analytical-registry.sh`, which refuses to run near a 4-hour candle close because the JEV
candle snapshot is the sole observation source for Track A, the ML engine and the holdout.
