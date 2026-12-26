# Handoff for Codex: Central Decision Fusion

Local development only. Nothing here has been pushed, merged or deployed, and Ubuntu was not touched. Worktree `jev-decision-fusion`, branch
`feature/central-decision-fusion`, based on `release/jev-intelligence-dashboard-v1` (`85defb3`, five engines). The final commit id is in the implementation report
(a file cannot name the commit that contains it).

## 1. What ships

* Engine `research/ubuntu/fusion-lab/` (95 tests, synthetic data). Installed to `~/fusion-lab/releases/<version>-<hash>` with a `current` link.
* Read-only API: 16 GET routes under `/api/research/fusion/` (research routes 94 -> 110), token policy and `deploy/releases/route-inventory.json` updated.
* Dashboard: group "Central Decision Fusion" (12 pages), Paper Trading selector (Existing Central / Decision Fusion / Portfolio Comparison), Fusion entry in Intelligence Engines.
  Rebuilt `web/dist`; manifest `deploy/releases/intelligence-dashboard-v1.json` regenerated (110 routes, `fusion` reporting directory).
* Scripts: `deploy/install-fusion-engine.sh`, `verify-fusion-engine.sh`, `rollback-fusion-engine.sh`; units `deploy/systemd/fusion-engine-{observer,positions,analysis,evaluator}.{service,timer}`.

## 2. Order of deployment

1. Review the diff; deploy the approved revision to `~/jev-lab/jev` by the normal path.
2. `sh deploy/install-fusion-engine.sh --dry-run`, then `sh deploy/install-fusion-engine.sh` (installs and self-tests, no activation).
3. Run the dashboard release deployment (`deploy/build-intelligence-dashboard.sh`, then `activate-intelligence-dashboard.sh`) so the API and pages exist.
4. `sh deploy/install-fusion-engine.sh --activate transient` (four transient `systemd-run --user` timers, no daemon-reload).
5. `sh deploy/verify-fusion-engine.sh` after a few scheduled runs. Persistent units only after the Track A window ends **and** the operator has confirmed the final Track A verification (`--activate persistent --track-a-verified`).

The pending sudo step `sh /home/rajan/jev-lab/jev/deploy/activate-analytical-registry.sh` (analytical registry API) is independent and still outstanding.

## 3. Hard prerequisites (the installer checks them and fails closed)

* `~/execution-lab/current/simulation/settlement.py` and `exits/policies.py` (the execution engine must be deployed first).
* Central's `margin.py`, `execution.py`, `bridge.py` with the pinned sha256 values (LF-normalised); otherwise Fusion reports simulation unavailable and opens nothing.
* `~/jev-capacity/guard` and `jevlabs.slice` before any activation. Python 3.9+, SQLite JSON1, >= 2 GB disk, load below 75% of CPUs, >= 600 MB free memory.

## 4. Schedules (UTC) and resources

| Unit | Calendar | Guard | Budget |
|---|---|---|---|
| fusion-engine-observer | `00/4:12,20,27:30` (3 runs after each 4h close) | light | seconds |
| fusion-engine-positions | `*:05/10:45` (every 10 min) | light | seconds |
| fusion-engine-analysis | `02/4:11:30` (hours 02,06,...) | heavy | 300 s, CPUQuota 20%, MemoryMax 256 MB (see the unit files) |
| fusion-engine-evaluator | `01/2:27:30` (odd hours) | heavy | same as analysis |

**Verify against the schedules actually deployed before activating.** Known: existing observers at minutes 0-4 of each 5, weighting analysis :17, execution :21, risk :23, Track A
worker :00/:30 and verification :08/:38. The regime analysis is `00/4:47:30` in the repository but was reported deployed at minute 52; none of the Fusion calendars collide with
either value. Analysis never runs in the hours the observer uses, so the prospective window is not delayed.

Expected steady state (an estimate, not yet measured on the server; the engine samples its own resources into health.json): small per-job memory, a few MB of database growth per day (about 8 portfolios x 2 assets x 6 slots of decision records), snapshots under ~1 MB.

## 5. Isolation facts

* Writes only `~/fusion-lab/**` and `~/jev-lab/research/runtime/fusion/`. Reads Central's ledger, forecasts, feed and books databases with read-only connections and sibling engines only through their published snapshots.
* No `jev-*` unit names, no crontab change, no daemon-reload before 2026-12-31T17:24Z, no `/etc/jev/lan.env` access, no model or network download, no restart of `jev.service`.
* The dashboard route group needs no configuration (`PEZ_RESEARCH_FUSION_DIR` is an optional override; default `<parent of PEZ_RESEARCH_DIR>/fusion`).

## 6. Assumptions Codex should check on the server

1. Weighting `decision_identity` slot equals Central's decision index `i` (Fusion joins on it).
2. Rehabilitation model ids match Central's six members by token (`price`, `activity`, `combined`, `structure`, `levels`, `volume_reference`).
3. Central issues forecasts shortly after each 4h close (the observer runs at :12, :20 and :27:30 inside the 30-minute prospective window).
4. The first observer run sets the matched epoch; no historical trade is ever backfilled.

## 7. Verification, evidence and rollback

* `verify-fusion-engine.sh` (read-only) checks units, slice, guard, DB integrity, immutability triggers, leverage <= 20, no double settlement, frozen baseline present, evaluator output, snapshot generation consistency and ledger reconciliation.
* Rollback: `rollback-fusion-engine.sh` stops the four timers and unlinks `current`; research records are preserved. Dashboard rollback: `deploy/rollback-intelligence-dashboard.sh` (v1 five-engine assets remain in `web/dist`).
* An "UNKNOWN"/missing state is normal at first: with no regime or rehabilitation evidence Fusion trades with explicit fallbacks, and with no forecasts it decides nothing.

## 8. Test evidence (local, Windows host plus real Linux rehearsal)

* Fusion 95/95; regime 71/71; rehabilitation 76/76; weighting 105/105; risk 88/88; execution 62/62; Fusion also 95/95 on Ubuntu 22.04 (WSL) using the deployed-layout variables; installer rehearsal (dry run, install, idempotent re-install, persistent and unguarded activation refused, verify, rollback) in a throw-away HOME.
* Go: `cmd/server`, `internal/research`, `internal/handlers/http`, `internal/config`, `internal/middleware` pass; the six `TestProfile*` tests in `internal/handlers/websocket` fail on Windows (access denied syncing a temp directory), as before this work.
* Frontend: 222 files / 2308 tests pass; production build succeeds; browser check against the mock server renders all 12 pages and the selector.
* Not run: the Go race detector and the WSL rehearsal of systemd activation (no systemd in WSL).

## 9. Known limitations

* No real Fusion data exists yet: the dashboard shows "awaiting data" until the first scheduled runs. All figures in tests come from synthetic data.
* Historical screens are approximate and never count as confirmation; VALIDATED_IMPROVEMENT is impossible before 16 prospective weeks.
* The attribution is foundational (no full Trade Decision Attribution engine exists); regime evidence comes only from MRI snapshots and is optional.
* Detail files are published for the most recent records only; older records remain in the database.
