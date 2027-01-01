# Research Lab

A read-only workspace inside the JEV web app for monitoring the autonomous
research system: hypotheses, experiments, model evaluations, findings,
quantitative performance, paper-trading research and system health.

Status: **first integration stage.** It displays what the Python research
workspace publishes. It does not run research, call models, execute trades or
collect market data itself.

## Architecture

```
Python research workspace ──writes──▶ publish dir (JSON snapshots + events.jsonl)
 (agents, quant, SQLite)                         │ bounded, cached reads
                                                 ▼
Browser ──GET /api/research/*──▶ Go server (internal/research, read-only)
   ▲                                             │ optional loopback probe
   └── lazy-loaded Research Lab UI               ▼
                                              Ollama (127.0.0.1)
```

| Component | Responsibility |
|-----------|----------------|
| Python research workspace | Produces research; publishes files. Runs as its own service, independent of the browser and of JEV. |
| `internal/research` | Reads published files with size limits, validates, normalizes, caches by mtime+size, serves filtered/paginated views. Imports no trading/exchange/signing code (enforced by a test). |
| `internal/handlers/http/research_handler.go` | GET-only HTTP layer. |
| `web/src/research-lab/` | UI. Loaded on first open via dynamic import; idle while closed or hidden. |

### Decision: published files, not a Python service or direct SQLite access

Chosen: versioned JSON snapshots plus an append-only JSONL event log, written
by Python with atomic renames.

- No extra always-on process or port on an 8 GB laptop; nothing to supervise.
- JEV starts and stays up whether or not Python exists; a missing directory is simply "unavailable".
- No new Go dependency (a SQLite driver would add cgo or a large pure-Go library) and no shared-database concerns: concurrent writer/reader locking, WAL checkpoints, schema migrations coupled to the web server, or a dashboard query blocking research writes.
- The Python side keeps full ownership of its schema; the contract below is the only coupling.
- Cost: data is as fresh as the last publish (seconds to a minute) and large histories need Python-side summarization. That is acceptable for slow-changing research state. A loopback Python service remains possible later behind the same API.

## Implemented

- Optional and **disabled by default** (`PEZ_RESEARCH_ENABLED`). Never blocks startup.
- Ten GET endpoints (below), token-protected when `PEZ_API_TOKEN` is set, `Cache-Control: no-store`.
- UI tabs: Overview, Activity, Hypotheses, Experiments, Models, Findings, Performance, Paper trading, System.
- Honest states: disabled / unavailable / invalid / empty / stale, and `—` for unavailable metrics (never `0`).
- Integrity rules enforced server-side: findings can only be `validated` with both `experiment_id` and `hypothesis_id` (else downgraded to `unverified`); model accuracy is computed among scored responses only; hypotheses are always labelled as hypotheses; unknown statuses show as `unknown`; the paper-trading execution flags are pinned to disabled and cannot be overridden by published data.
- Polling every 15 s while open and visible, one request round at a time, activity fetched incrementally (`after_seq`), DOM untouched when data is unchanged.
- No order, signing, account or exchange code is reachable from the Research Lab.

## Environment variables

| Variable | Default | Meaning |
|----------|---------|---------|
| `PEZ_RESEARCH_ENABLED` | `false` | Turns the feature on. |
| `PEZ_RESEARCH_DIR` | `research/runtime/publish` | Directory the research service publishes into (readable by the JEV user). |
| `PEZ_RESEARCH_STALE_SECONDS` | `300` | Age after which published data is reported stale. |
| `PEZ_RESEARCH_OLLAMA_URL` | empty | Optional, loopback only (e.g. `http://127.0.0.1:11434`). Enables a server-side `/api/ps` probe cached for 15 s. Non-loopback values are rejected as misconfigured. |

## HTTP API (version 1)

All endpoints: `GET`, JSON, UTC timestamps in RFC 3339. Every response carries `api_version` (1), `state`, optional `message`, and `freshness`.

`state`: `ok` | `empty` (valid, zero records) | `disabled` | `unavailable` (nothing published yet / unreadable) | `invalid` (malformed, oversized, bad schema, or bad timestamp). These are HTTP 200 so the UI can explain them. Client mistakes are HTTP 400 `{"error": "..."}`; missing/incorrect token is 401 `{"error":"unauthorized"}`.

`freshness`: `{generated_at, age_seconds, stale, stale_after_seconds}`. `age_seconds` is computed by the server at response time; future timestamps count as age 0. For `/activity`, freshness is the newest event's time, so `stale` there only means "no recent events".

| Endpoint | Source file | Notes |
|----------|-------------|-------|
| `/api/research/status` | `status.json` + registries + events | `service`: `online`/`stale`/`unavailable`/`invalid`/`disabled`; `published` (allowlisted fields); `counts` (derived from registries, `null` = unavailable); `latest_activity`; `ollama`; `execution` (always disabled). |
| `/api/research/activity` | `events.jsonl` | `limit` (1–200, default 50), `before_seq`, `after_seq`, `type`, `component`, `run_id`, `status`. Newest first. Response adds `latest_seq`, `next_before_seq`, `window_truncated`. |
| `/api/research/hypotheses` | `hypotheses.json` | `status` (comma list), `q`, `model`, `limit`, `offset`. |
| `/api/research/experiments` | `experiments.json` | `status`, `q`, `hypothesis_id`, `limit`, `offset`. |
| `/api/research/findings` | `findings.json` | `status` (= validation), `kind`, `hypothesis_id`, `experiment_id`, `q`, `limit`, `offset`. |
| `/api/research/model-evaluations` | `model_evaluations.json` | `model`, `benchmark`, `q`, `limit`, `offset`. Adds `scored`, `accuracy_scored`, `technical_error_rate`, plus `caveats`. |
| `/api/research/performance` | `performance.json` | Pass-through `data`. Nothing is computed or defaulted. |
| `/api/research/paper-trading` | `paper_trading.json` | Pass-through plus pinned `real_execution_enabled:false`, `mode:"research_only"`. |
| `/api/research/data-sources` | `data_sources.json` | Pass-through. A source is shown only if published. |
| `/api/research/resources` | `resources.json` + Ollama probe | Host metrics come from Python; Go does not sample the host. |

Collections return `{items, page:{limit,offset,total,next_offset}, skipped_invalid, caveats}`. Items are sorted newest first. Unknown enum values are returned as `"unknown"` with the original in `<field>_raw` and an `integrity_warnings` entry.

### Status enumerations

- Hypothesis `status`: `proposed`, `testing`, `supported`, `rejected`, `inconclusive`, `retired`
- Experiment `status`: `pending`, `running`, `completed`, `failed`, `inconclusive`, `cancelled`
- Finding `validation`: `validated`, `inconclusive`, `rejected`, `unverified`
- Finding `kind`: `supported_finding`, `rejected_finding`, `contradictory_evidence`, `limitation`, `unresolved_question`, `failed_method`, `historical_conclusion`, `recommendation`
- Event `type`/`status`: free-form strings owned by the publisher (suggested statuses: `started`, `succeeded`, `failed`, `warning`, `info`).

Derived counts: `research_failures` = experiments with status `failed`; `findings_validated` = findings still `validated` after the trace rule.

## Publisher contract (Python → published directory)

Helpers implementing this: `research/publisher/jev_publish.py`.

**Snapshot files** — a single JSON object, written to a temp file in the same directory, fsynced, then `os.replace`d (atomic). Max 8 MiB each.

```json
{ "schema_version": 1, "generated_at": "2026-12-24T12:00:00Z", "items": [ ... ] }   // collections
{ "schema_version": 1, "generated_at": "2026-12-24T12:00:00Z", "data":  { ... } }   // objects
```

Records in collections need a non-empty string `id`; records without one are skipped and counted. Any other fields pass through. Fields the UI understands:

- hypothesis: `title, claim, status, evidence_refs, methodology, falsification_criteria, required_data, originating_model, prompt_version, methodology_version, created_at, experiment_ids`
- experiment: `hypothesis_id, title, status, methodology, methodology_version, dataset_ref, created_at, started_at, completed_at, metrics, results, limitations, failure, reproducibility`
- finding: `kind, validation, title, summary, hypothesis_id, experiment_id, contradictions, limitations, recommendations, created_at`
- model evaluation (one row per model × benchmark): `model, benchmark, total, passed, failed, errors, unscored` (must satisfy `passed+failed+errors+unscored == total`, otherwise derived metrics are withheld), `latency_ms` (number or `{p50,p95}`), `model_digest, prompt_config, evaluated_at`
- `status.json` data: `active_model, stage, stage_detail, stage_started_at, run_id, last_data_collection_at, last_inference_at, queue:{running,pending}, research_version, producer`. **Heartbeat:** republish at least every 60 s so `stale` is meaningful.
- `performance.json` data: `metrics:{precision, recall, f1, accuracy, specificity, false_positive_rate, false_negative_rate, calibration, brier_score, net_expectancy, profit_factor, max_drawdown, risk_adjusted_return, sample_size}` each a number or `{value, ci_low, ci_high, n}`; `by_regime: [...]`. Omit what is not implemented.
- `paper_trading.json` data: `equity, open_positions[], closed_trades[], assumptions{}, abstentions[], postmortems[]`
- `resources.json` data: `cpu_percent, memory{used_bytes,total_bytes}, gpu{available,memory_used_bytes,memory_total_bytes}, storage{used_bytes,total_bytes}`
- `data_sources.json` data: `sources:[{id,name,kind,status,last_success_at,failed_requests,...}]`

**`events.jsonl`** — append-only, one JSON object per line, one `write()` per line ending in `\n`, single writer:

```json
{"seq":42,"ts":"2026-12-24T12:00:01Z","type":"hypothesis.generated","component":"agent","run_id":"r-7","status":"succeeded","message":"...","hypothesis_id":"H-0001","experiment_id":"","detail":{}}
```

`seq` is strictly increasing from 1; `ts`, `type`, `component` required. The server reads only the newest 2 MiB (rotate or archive older lines), ignores a partial final line, and counts malformed lines in `skipped_invalid`.

Rules for publishers: never publish simulated values to look active; publish only what the research database actually contains; time-stamp records with when the information became available.

## Expected runtime directories

```
/home/rajan/jev-lab/research/            Python workspace (deployment detail, configurable)
/home/rajan/jev-lab/research/runtime/publish/   ← PEZ_RESEARCH_DIR (suggested)
/home/rajan/jev-lab/research/storage/jev_research.db   never read by JEV
```

All of these stay out of git.

## Tests

```
go test ./internal/research/ ./cmd/server/ -run "Research|Architecture|Route"
cd web && npx vitest run src/research-lab src/bootstrap
python -I -m unittest discover -s research/tests
```

Preview with sample data (development only):

```
python research/dev-fixtures/make_fixtures.py /tmp/rl-fixture full     # or: empty
PEZ_RESEARCH_ENABLED=true PEZ_RESEARCH_DIR=/tmp/rl-fixture PORT=5001 ./hyperliquid-server
```

## Ubuntu deployment

```
cd /home/rajan/jev-lab/jev && git pull
make release                      # builds web/dist and the server binary
# add to the JEV systemd unit (e.g. systemctl edit jev):
#   [Service]
#   Environment=PEZ_RESEARCH_ENABLED=true
#   Environment=PEZ_RESEARCH_DIR=/home/rajan/jev-lab/research/runtime/publish
#   Environment=PEZ_RESEARCH_OLLAMA_URL=http://127.0.0.1:11434
sudo systemctl restart jev
```

The research database, candle snapshot and runtime directories are never touched by deployment. With the variables unset, JEV behaves exactly as before and the Research tab shows "disabled".

## Known limitations

- Nothing publishes yet: until the Python side writes the files, every view shows unavailable/empty states. That is intended.
- Host CPU/GPU/storage and collector/exchange health must be published by Python; Go only probes Ollama.
- Event history is limited to the newest 2 MiB window; registries are loaded whole (8 MiB cap), filtered in memory.
- The overlay is not routed (no deep links) and is read-only; there is no run control.
- The research API sits behind the same startup readiness gate as the rest of JEV.
- `web/dist` is tracked in git; run `make release` on the server to include the Research Lab in the served bundle.

## Remaining stages

1. Publisher in the Python workspace (read the SQLite DB, publish snapshots, event hooks around agent stages).
2. Resource and collector health publishing; multi-exchange spot/perp, news, macro and social collectors.
3. Experiment runner and statistical reporting feeding `performance.json`.
4. Paper-trading engine (separate from all order-execution code).
5. Optional: loopback Python service for large histories, event log rotation, deep links.
