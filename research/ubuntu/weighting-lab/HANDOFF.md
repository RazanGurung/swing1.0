# Dynamic Model Weighting Engine: integration and deployment handoff (for Codex)

Branch `feature/dynamic-model-weighting`. Source: `research/ubuntu/weighting-lab/`. Nothing here has been deployed, merged or activated.
Software version `weighting-engine-1.1.0`. Shadow mode only: it never changes a Central weight, decision, order, leverage or position size.

## 1. What is being handed over

| Piece | Where |
|---|---|
| Engine (Python, stdlib only) | `research/ubuntu/weighting-lab/` (README.md explains the science and the isolation rules) |
| Frozen review protocol (unchanged) | `protocols/protocol_v1.json`, sha256 `63490620008c1b8d552befb9120a31bf6667b67817ae8753b6d97f52e115f639` (a test pins it; `.gitattributes` marks it `-text` so line endings cannot change the hash) |
| Frozen extension parameters (new) | `protocols/extensions_v1.json` (`weighting-extensions-v1`) |
| Deployment | `deploy/install-dynamic-weighting.sh`, `verify-dynamic-weighting.sh`, `rollback-dynamic-weighting.sh`, `deploy/systemd/weighting-{observer,analysis}.{service,timer}` |
| Read-only API | `internal/research/weighting.go`, 17 GET routes under `/api/research/weighting/*`, listed in `internal/middleware/api-route-policy.json` |
| Dashboard | group "Dynamic Model Weighting", 9 pages (`web/src/research-lab/pages-weighting.js`) |

## 2. The 16-week protocol is unchanged

The acceptance requirements were not reduced. Extension policies (2 stacking, 2 regime) join the same Bonferroni family and the same
16 x 42-slot block review, so the family is larger and the review is stricter, not looser. Diagnostics and net paper performance are
supplementary and cannot create or alter a verdict (tests: `test_extensions.py`, `test_scientific.py`).

## 3. Shared resource protection (what Codex must verify on Ubuntu)

Read from the live server, read-only: `jevlabs.slice` (CPUQuota 100%, MemoryHigh 1408M, MemoryMax 1664M, TasksMax 96) and
`/home/rajan/jev-capacity/guard <heavy|light> <cmd>`.

| Job | Unit | Guard | Schedule | Work |
|---|---|---|---|---|
| Observer | `weighting-observer` | `guard light` | `*:4/5` | observe (register shadow decisions), review, generate. Never waits on heavy work. |
| Analysis | `weighting-analysis` | `guard heavy` | hourly at `:17` | reliability, deterioration, replay, net paper settlement. Takes the shared heavy flock. |

Details that matter:

* The guard refuses to run outside `jevlabs.slice` (exit 70). Every unit has `Slice=jevlabs.slice`, and the inner `systemd-run` calls in
  `launch.sh` pass `--slice=jevlabs.slice` (units `weighting-light-tick`, `weighting-heavy-tick`).
* **fd 9 belongs to the guard** (it holds the heavy flock there). `launch.sh` therefore uses fd 8 for its own lock and must never reopen
  fd 9. If you change the locking, keep that.
* `DEFER` from the guard means the engine did not run. Check `engine_runs` (it has a `mode` column) rather than assuming a failure.
* Each lane has its own single-instance lock (`engine-light.lock`, `engine-heavy.lock`) and abandoned `RUNNING` rows are only
  closed within the same mode, so a heavy deferral can never block or mislabel the observer.
* Net paper settlement writes in short autocommit transactions, so a heavy run that is killed leaves no long transaction.
* Heavy mode adds Landlock read rules for `central-lab` code, `paper-feed/state/feed.db` and `market-archive/state`, each only if present.
* Do not run a second scheduler. Avoid deadlines near :00/:30 and :08/:38 (per the capacity README); the chosen minutes are :17 and `*:4/5`.

## 4. Track A and the persistent-install restriction

* The units are named `weighting-*`, not `jev-*` (Track A hashes `jev-*`).
* `install-dynamic-weighting.sh --activate persistent` is **refused** until `2026-12-31T17:24:00Z` (`WEIGHT_WINDOW_END`). Nothing in this
  branch performs `daemon-reload`, edits the crontab or touches an existing timer.
* `--activate transient` starts two transient user timers via `systemd-run --user` (no `daemon-reload`), the same pattern used for the
  rehabilitation engine before its persistent move.
* Install runs self-tests through the guard and fails on `DEFER`; `--skip-selftest` exists only for an identical, already-tested revision.
* Recommended order: `--dry-run`, install without activation, `verify-dynamic-weighting.sh`, then (after approval) transient activation.
  `rollback-dynamic-weighting.sh` switches the `current` link back and never touches runtime state.

## 5. Optional integrations (read-only snapshot contracts, schema_version 1)

No sibling worktree was modified. Where a sibling does not publish yet, the engine records `NOT_CONNECTED`/`unavailable` and falls back.

| Contract | File read | Used for | Status in this branch |
|---|---|---|---|
| `regime-v1` | `regime/labels.json`: `{taxonomy:{version,regimes}, assets:{BTC\|ETH:{labels:[{start_ms,available_ms,regime}]}}}` | regime-conditioned policy and the regime matrix. A label is usable only if `available_ms` is at or before the decision's freeze time; labels are copied into the immutable `observation_regimes` table with provenance PROSPECTIVE or HISTORICAL_BACKFILL. | **Contract defined here** (Market Regime Intelligence is not integrated). The Regime branch author must publish this shape, or add an adapter. |
| `rehabilitation-v1` | AMRE `models.json`, `candidates.json` (top-level `items`, ids like `ml-direction-btc:price`) | context attached to a member's explanation | Matches AMRE's real snapshot shape. Context only. |
| `attribution-v1` | `attribution/model_findings.json`: `data.findings[{member,asset,code,severity,n,detail}]` | context attached to a member's explanation | **Contract defined here.** Context only. |

Context never changes a weight (a test shows identical weights with and without it). If a contract version changes, the adapter rejects it
and reports the reason on `/api/research/weighting/integrations`.

## 6. Net paper performance

* Reuses Central's own mechanics: it loads `margin.py` and `execution.py` from Central's code and refuses to run (status `UNAVAILABLE`) unless their
  sha256 matches the pins in `extensions_v1.json` (`margin.py` b9120e4b...a75, `execution.py` d8d61130...5c5b, `bridge.py` b4d4ebfd...6e6; CRLF-normalised).
  **If Central's code is redeployed, the pins must be reviewed and updated deliberately; do not loosen the check.**
* It evaluates every strategy on the trades Central opened. Same side as Central: Central's recorded pnl. Opposite side: re-settled with
  Central's `margin.evaluate` and `execution.fill` from the exit quote (pnl floored at minus margin). Abstain: 0.
* Excluded: trades that ended at a risk stop or liquidation, and trades whose exit data stays incomplete after the 6-hour retry window.
* Not simulated: the intratrade budget stop for counterfactual positions. It is stated on the dashboard and in `netpaper.json`.
* No duplicate trading engine and no counterfactual portfolio infrastructure exists in this repository to reuse, so none was built beyond that re-settlement.

## 7. Tests and results (local, Windows, Python 3.13)

| Suite | Result |
|---|---|
| Python engine, full `python -IBS test.py` | 105 tests in about 15 minutes. The full run had 2 failures, both stale expectations from the extension lane (a challenger-count budget assertion and the financial status string). I corrected both tests and re-ran just those two, which pass. The full suite was not re-run end to end after that. |
| Go: `internal/research`, `internal/handlers/http`, `cmd/server` | pass (50 research routes counted) |
| Frontend, full vitest | 2195/2195 pass (215 files) |
| Shell: `sh -n` on every deploy script | pass |

## 8. The three baseline frontend failures (now fixed)

They failed on the base commit as well, on Windows only, and were unrelated to weighting:

1. `build-output` (`scripts/prune_dist.mjs`): on Windows `path.relative()` returns backslashes, so the "inside root" guard threw. Both the guard and the
   removal loop now normalise to `/`. A partial fix would have deleted live assets, so both places were changed; POSIX behaviour is identical.
2. and 3. `indicator-worker-bundle` (two tests): `new URL(...).pathname` gives `/C:/...`, which esbuild cannot resolve on Windows. Replaced with `fileURLToPath`.

Only `scripts/prune_dist.mjs` and `web/src/chart/__tests__/indicator-worker-bundle.test.js` were touched, and neither is used by the other feature branches' code.

## 9. Known limitations

* Evidence starts at zero: Central has only a handful of decisions and none scored on the real server, so every policy reports `INSUFFICIENT_EVIDENCE`
  for months. Infrastructure is complete; the scientific question is open.
* Dashboard screenshots and the fixtures use a **synthetic** ledger. They demonstrate rendering and logic, not real performance.
* Central acts on every decision, while shadow policies may abstain; net ROI comparisons therefore compare abstention against a trade.
* Opposite-side counterfactuals ignore the intratrade budget stop.
* Regime and attribution contracts are defined by this engine; the sibling branches have not published them yet.
* The Go endpoints need the staged server binary to be activated (the user's sudo `activate-analytical-registry.sh` is still pending) before they go live.
