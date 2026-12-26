# Research Lab dashboard (grouped navigation)

The Research Lab is a read-only monitoring dashboard for every research system on the Ubuntu host. It adds no research
logic: it displays what the independent labs publish, and says plainly when something is not published. Builds on
[RESEARCH_LAB.md](RESEARCH_LAB.md) (API and publisher contract) and [ANALYTICAL_MODELS.md](ANALYTICAL_MODELS.md) (registry).

## Navigation

| Group | Pages |
|---|---|
| Overview | Research Command Center · Live Activity · System Health |
| Research | Hypothesis Engine · Experiments · Findings · Knowledge Registry |
| Analytical Models | Model Registry · Statistical · Machine Learning · Market Structure · Market Regime · Technical Analysis · ML Engine |
| Central Intelligence | Intelligence Overview · Decision History · Model Contributions · Knowledge Integration |
| Paper Trading | Portfolio Overview · Open Positions · Trade History · Risk and Leverage · Trade Postmortems |
| Performance & Learning | Intelligence Performance · ML Improvement · Analytical Improvement · Hypothesis Improvement · Model Comparison · Learning History · Mistake Analysis · Quantitative Metrics |
| Validation & Infrastructure | Independent Verification · Data Coverage · Collectors & Workers · Research Resources · LLM Evaluations |

Pre-existing pages keep their ids and behaviour (the previous Models tab is *LLM Evaluations*; Overview, Validation, Improvement and
Paper trading remain routable). Preset entries under Analytical Models are the same registry pre-filtered (Market Structure = engine
models `struct-*`; they overlap with Market Regime/Technical by design). On narrow screens the sidebar becomes a drawer.

## Data-source to dashboard mapping

| Page(s) | Endpoint | Produced by | Underlying source |
|---|---|---|---|
| Command Center | status, analytical-models/summary, portfolios, central, hypothesis-engine, learning, ops, model-validation | all below | all below |
| Hypothesis Engine, Hypothesis Improvement | `/hypotheses`, `/hypothesis-engine` | publisher; paper-trading projection | `hypotheses.json`; `paper_trading.json: hypothesis_progress` (hypothesis-lab) |
| Central Intelligence (4 pages), Knowledge Registry | `/central`, `/learning` | projection of `paper_trading.json` | central-lab, knowledge-lab, evaluation-lab |
| Paper Trading (5 pages) | `/portfolios`, `/central` | projection of `paper_trading.json` | paper-lab, central-lab, paper-feed |
| Intelligence Performance, ML/Analytical Improvement, Model Comparison, Learning History, Mistake Analysis | `/learning`, `/model-improvement` | projection; registry exporter | evaluation-lab, ml-evaluation, analytical-evaluation; model registry |
| Model Registry, ML Engine | `/analytical-models*`, `/ml-engine` | registry exporter | trackb-ml, trackb-structure, historical artifacts |
| Independent Verification | `/ops` (Track A), `/model-validation` | registry exporter | `verification/report.json` (read-only allowlist); sealed holdout coverage |
| Data Coverage, Collectors & Workers, Research Resources | `/ops`, `/resources`, `/data-sources` | registry exporter (`ops.py`) | market-archive `events.db` aggregates, `jev_market.db`, `history/state/status.json`, `crontab`, systemd user journal, `/proc` |

`/portfolios`, `/central`, `/hypothesis-engine`, `/learning` are strict allowlist projections of the already-published paper-trading
payload (`internal/research/sections.go`); the browser never receives other keys or any file path. A web bundle served by a backend
build that predates these endpoints builds the same sections client-side from `/paper-trading`; a test proves the two are identical.

## What is real, derived, or not published

* **Real**: Central decisions and probabilities, weights, P&L by portfolio, open positions and margin monitor, closed trades,
  abstentions, funding events, hypothesis studies (history, corrections, forward counts), knowledge gate settings, ML/analytical
  version histories, worker journal activity, archive coverage, Track A report counters.
* **Derived (labelled on the page)**: cumulative realized P&L, closed-trade drawdown/win rate/profit factor, liquidation distance,
  notional (= $500 margin × leverage), next worker execution (from cron), weight contribution (weight × (P−0.5)).
* **Not published yet (shown as "Not published" / "Awaiting …", never as zero)**: equity time series; direction and exit time of closed
  trades; per-trade entry/exit price, fees, funding and slippage; position quantity, risk stop and entry reasoning; per-decision
  selected leverage and risk budget; completed leverage counterfactuals (none settled); per-knowledge applicable conditions;
  trade postmortems; per-stream gap counts; worker runtime/CPU/memory.
* **Not implemented**: the Autonomous Model Improvement Engine. Rejected-model timelines show the recorded first two stages and
  "Awaiting model improvement engine" for the rest, so a future engine can fill them without another redesign.

## Integrity rules enforced in code

No simulated activity or progress; progress bars use real numerators and denominators; unavailable is never zero; estimated
completion dates are never produced; incompatible targets are never compared (trend-state transition vs direction, volatility vs
probability); balances are never summed across portfolios; sealed validation results stay sealed (server redaction and exporter
allowlist); green is used only for positive recorded numbers, never for model success; untrusted text is escaped; the front end can
only issue `GET` requests under `/api/research` (asserted by test).

## Operations exporter (`research/registry/ops.py`)

Read-only and bounded. It parses the user crontab (inside the exporter's `NoNewPrivileges` sandbox `crontab -l` cannot run, so it falls back to the newest installed-crontab snapshot kept by the labs, labelled in `schedule_source`) and each launcher's `--unit=`, reads the user journal for start/finish/failure
events, and judges each worker from observed activity only: *healthy/running* (recent start or an active persistent service),
*delayed/stale* (older than the cadence), *failed* (latest journal run failed) or *unknown* (no observable heartbeat). Coverage uses
the archive's own per-minute `coverage` and `polls` tables (aggregates, never a scan of the 500k-row tables). The Track A report is
read through an allowlist (counters and window dates only). It never writes to a source directory and never starts, stops or
reloads a unit. Published as `ops.json` next to the registry files every 5 minutes by the existing exporter timer.

## Tests

```
cd web && npx vitest run src/research-lab src/bootstrap         # 136+ tests incl. real-payload fixtures and Go parity
go test ./internal/research ./cmd/server ./internal/middleware
python -I -m unittest discover -s research/registry/tests       # 36 tests: isolation, sealing, ops, reconciliation
```

## Known limitations

* Several pages are thin today because the producers have not scored anything yet (first targets 2026-12-25T20:00Z): scores,
  calibration, repeat-error rates and review verdicts fill in as outcomes mature.
* Closed-trade P&L curves are built from closed trades only, not account equity.
* Hourly coverage proves arrival, not completeness (expected counts per hour are not published).
* The Command Center's architecture view shows data flow top to bottom; feedback from learning to models is described in text.
* Hypothesis stage `Knowledge eligibility → Central eligibility` is shown as unknown/not reached because per-hypothesis knowledge status is not published.

## Model Rehabilitation (AMRE)

A separate "Model Rehabilitation" sidebar group (7 pages) displays the isolated rehabilitation engine's published snapshots
(`research/ubuntu/rehabilitation-lab/`, see its README). The browser never reaches the engine or its database.

| Endpoint (GET only, token-protected like all research routes) | Snapshot file |
|---|---|
| `/api/research/rehabilitation/summary`, `/status`, `/learning`, `/incidents`, `/performance` | `<parent of PEZ_RESEARCH_DIR>/rehabilitation/<name>.json` |
| `/api/research/rehabilitation/models` and `/candidates` (paged; filters asset, family, classification, stage, verdict, parent, status, q) | `models.json`, `candidates.json` |
| `/api/research/rehabilitation/models/:id` | `models/<id with unsafe characters replaced by _>.json`, opened only when the id exists in `models.json` |

`PEZ_RESEARCH_REHABILITATION_DIR` overrides the directory. Missing, stale, invalid or unpublished data is reported as such; historical and
walk-forward results are labelled as not prospective, and the before/after page stays empty until a prospective review exists.

## Dynamic Model Weighting (DMWE)

A "Dynamic Model Weighting" sidebar group (9 pages, including Preliminary Diagnostics and Net ROI vs Central) displays the isolated weighting engine's published snapshots
(`research/ubuntu/weighting-lab/`, see its README). The engine runs in shadow mode only: it records what it would have weighted
before each Central decision's target opens and never changes Central's weights, decisions, orders, leverage or sizing.

| Endpoint (GET only, token-protected like all research routes) | Snapshot file |
|---|---|
| `/api/research/weighting/summary`, `/status`, `/current`, `/reliability`, `/correlations`, `/regimes`, `/comparisons`, `/diagnostics`, `/netpaper`, `/integrations`, `/learning`, `/performance`, `/incidents` | `<parent of PEZ_RESEARCH_DIR>/weighting/<name>.json` |
| `/api/research/weighting/models` and `/policies` (paged; filters asset, family, role, verdict, q) | `models.json`, `policies.json` |
| `/api/research/weighting/history/BTC` and `/history/ETH` | `history/<asset>.json` (only these two assets are accepted) |

`PEZ_RESEARCH_WEIGHTING_DIR` overrides the directory. Missing, stale, invalid or unpublished data is reported as such. Regime weighting
shows "not connected" until Market Regime Intelligence labels exist, and net paper performance until Central has a usable closed trade; diagnostics are always labelled preliminary; historical reconstruction is always
labelled and never mixed with prospective shadow evidence.

## Risk & Capital Intelligence (ARLCA)

A "Risk & Capital Intelligence" sidebar group (9 pages) displays the isolated risk engine's published snapshots
(`research/ubuntu/risk-lab/`, see its README). The engine is shadow research only: it records the leverage, margin and no-trade decision it
would have made for each opportunity Central trades, before the outcome is known, and measures them against Central and fixed 1x. It never changes
Central's orders, leverage or sizing, and no leverage above 20x can be produced. Every page carries a "SHADOW RESEARCH ONLY" indicator.

| Endpoint (GET only, token-protected like all research routes) | Snapshot file |
|---|---|
| `/api/research/risk/summary`, `/status`, `/leverage`, `/allocation`, `/portfolios`, `/drawdown`, `/comparisons`, `/learning`, `/incidents`, `/trades`, `/integration` | `<parent of PEZ_RESEARCH_DIR>/risk-intelligence/<name>.json` |
| `/api/research/risk/current` | `current-risk.json` |

`PEZ_RESEARCH_RISK_DIR` overrides the directory. Missing, stale, invalid or unpublished data is reported as such; an unmeasured value is shown as
unavailable, never zero; prospective and reconstructed results are always in separate columns, and a result is never described as an improvement
unless a completed frozen review says so.

## Entry & Exit Intelligence (AEEI)

An "Entry & Exit Intelligence" sidebar group (9 pages) displays the isolated execution engine's published snapshots
(`research/ubuntu/execution-lab/`, see its README). The engine is shadow research only: for each opportunity Central trades it simulates alternative
entries, exits, leverages and margins through Central's own hash-pinned mechanics and measures them against Central's recorded outcome and an
immediate-entry replay. It never changes an order, a leverage or a position, and no leverage above 20x can be produced. Every page carries a
"SHADOW RESEARCH ONLY" indicator.

Pages: Execution Overview, Entry Intelligence (BTC and ETH panels), Exit Intelligence, Interactive Trade Replay (public mark path with simulated
fills, lifecycle, attribution), Leverage & Margin Simulation, Policy Leaderboard (24h, 7d, 30d, 60d, 90d, lifetime), Missed and Avoided, What JEV
Learned, Engine Health.

| Endpoint (GET only, token-protected like all research routes) | Snapshot file |
|---|---|
| `/api/research/execution/summary`, `/status`, `/opportunities`, `/entries`, `/exits`, `/positions`, `/simulations`, `/policies`, `/portfolios`, `/comparisons`, `/learning`, `/incidents` | `<parent of PEZ_RESEARCH_DIR>/execution-intelligence/<name>.json` |
| `/api/research/execution/trades`, `/integration`, `/risk-outcomes` | `trades/index.json`, `integration/central-execution-shadow.json`, `integration/risk-outcomes.json` |
| `/api/research/execution/trade/:key` (`BTC-<ms>` or `ETH-<ms>` only) | `trades/<key>.json` |

`PEZ_RESEARCH_EXECUTION_DIR` overrides the directory. Missing, stale, invalid or unpublished data is reported as such; an unmeasured or unresolved
value is shown as unavailable, never zero; estimates and incomplete results are labelled as never confirmable; and a result is never described as
an improvement unless a completed frozen review says so.
