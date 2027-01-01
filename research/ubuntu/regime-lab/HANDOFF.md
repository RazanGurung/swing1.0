# Market Regime Intelligence: integration and deployment handoff (for Codex)

Branch `feature/market-regime-intelligence`. Source: `research/ubuntu/regime-lab/`. Software `regime-engine-0.1.0`.
**Nothing here has been pushed, merged, deployed or activated.** It exists only on the Windows development machine until the user approves a push.
Shadow research only. No trading influence. The engine issues no leverage; the 20x ceiling is enforced in the protocol loader (a changed ceiling or `production_activation: true` refuses to start).

## 1. Required commits and dependencies
Base is the Entry and Exit tip `90c722c` (contains rehabilitation, weighting and risk) merged with the consolidated dashboard release `81c207f`.
Branch commits: `b5a7302` merge, `31dfefc` engine core, `ddd70b6` rehabilitation optional reader, `00c9b92` deploy files, `477a39d` Go API, `a6a18d6` dashboard, `ced6ed4` docs, `24c4dcb` end-to-end consumer tests and five-engine overview.
Python: standard library only, `python3` already on the server. No new package, no new data provider.

## 2. Files to transfer
`research/ubuntu/regime-lab/` (engine, launch.sh, test.py, protocols, tests, docs); `deploy/install-regime-engine.sh`, `verify-regime-engine.sh`, `rollback-regime-engine.sh`,
`deploy/systemd/regime-engine-{observer,analysis}.{service,timer}`; for the dashboard/API the consolidated Go + `web/dist` release (new Go routes need the sudo-gated
`activate-analytical-registry.sh` style restart of `jev.service`; see section 12 and the intelligence-dashboard release handoff). The rehabilitation reader (`research/ubuntu/rehabilitation-lab/diagnostics/mri.py` and 6 edited files) is a **separate consumer upgrade**.

## 3. Directories
Created by the installer/launcher: `~/regime-lab/{releases,current,state,locks,logs,artifacts,reports}` and `~/jev-lab/research/runtime/regime/`. Nothing else is created or modified.

## 4. Existing engine compatibility
Weighting, risk and execution already contain `adapters/regime.py` implementing `regime-v1`; **they need no code change**. Real adapter integration is tested (`tests/test_consumers_integration.py`).
MRI adds an explicit tenth taxonomy name `unknown` because the consumer contract has no other representation of abstention. Rehabilitation's reader is optional: absent or stale labels give `UNKNOWN`, never an error.

## 5. Read-only permissions (Landlock in `launch.sh`)
Read: the single file `~/jev-lab/research/storage/jev_market.db` (as the Track B worker does); heavy lane also reads `~/central-lab/state`, `~/weighting-lab/state` and the sibling `runtime/{risk-intelligence,weighting,rehabilitation,execution-intelligence}` snapshot directories.
Write: `~/regime-lab` and `~/jev-lab/research/runtime/regime` only. Optional rules are added only when the path exists.

## 6. Temporary shadow installation (the only activation allowed before the Track A window ends 2026-12-31T17:24:00Z)
```
sh deploy/install-regime-engine.sh --dry-run
sh deploy/install-regime-engine.sh --activate transient     # transient systemd-run --user timers; NO daemon-reload; unit files are not installed
sh deploy/verify-regime-engine.sh
```
Units are named `regime-engine-*` (not `jev-*`). Transient timers do not survive a reboot.

## 7. Schedules (UTC)
Observer `00/4:06,16,26:30` (three tries after each 4h close), analysis `00/4:47:30`. All five-minute offsets of the other engines are untouched. Risk analysis runs at :23, weighting :17, execution :21, Track A worker :00/:30 and verification :08/:38; none coincide.

## 8. Shared resource guard
Both services run `~/jev-capacity/guard heavy|light` with `Slice=jevlabs.slice`. The heavy analysis participates in the shared lock; the observer does not wait on it. fd 9 belongs to the guard and must not be reopened.

## 9. Database initialisation
`launch.sh manual` / the installer runs `engine.py --mode status`, which creates `~/regime-lab/state/regime.db` (migration m001, append-only triggers on 14 tables). The DB is never committed.

## 10. Historical reconstruction
The first heavy tick reconstructs labels from the existing candle history (marked `HISTORICAL_RECONSTRUCTION`, never counted as prospective). Only candles classified within 30 min of their close and observation are `PROSPECTIVE`. Re-running is idempotent (no duplicate rows).

## 11. Four-engine integration activation
Nothing to activate for weighting/risk/execution beyond MRI publishing a fresh `labels.json`; each consumer picks it up on its next run. Confirm on `/api/research/regime/integrations`: a stage is shown as reached only when the **consumer's own** snapshot says so. Policy evaluation and "improvement validated" stay false until each consumer's own frozen review reports them.
End-to-end behaviour is covered by `tests/test_e2e_consumers.py` (`python -B test.py --e2e`, about 6 minutes, excluded from the installer self-test): the real weighting, risk, entry/exit and rehabilitation engines run against labels the real MRI engine published, for labels available, missing and stale. They verify that each engine records exactly the label that was causally available at decision time (re-derived from the published file), registers regime policies only once labels exist, falls back (`REGIME_UNAVAILABLE` / dormant exit policy / regime-free diagnostics) when labels are stale or missing, never alters a recorded decision, and never exceeds 20x.

## 12. Automated verification
`deploy/verify-regime-engine.sh` checks the contract (schema, <= 8 MiB, <= 50,000 labels, no retroactive label, shadow only), manifest consistency, protected-file baselines and unit/timer state.
Go: `go test ./cmd/server ./internal/research ./internal/middleware` (token policy, read-only routes, 94 research routes). Frontend: `npm test` (220 files, 2280 tests). Engine: `python -B test.py` (66 tests) and `python -B test.py --e2e` (19 end-to-end tests).

## 13. Track A integrity
MRI does not read, import or write any Track A file. Before activation record the Track A hashes, after activation confirm they are unchanged. No `daemon-reload` before the window ends; restart `jev.service` only from +35 min to -10 min of a 4h candle close.

## 14. Failure recovery
Bad/missing candles -> `unknown` plus a source-health row. A failed tick leaves the previous manifest; the next tick recovers. A divergent recomputation or changed source bar becomes an incident, never an overwrite. Resource deferrals are recorded.

## 15. Rollback
`sh deploy/rollback-regime-engine.sh` stops the transient/persistent timers, repoints `current` to the previous release, and leaves state and the DB untouched. Consumers fall back to "no regime data" (their documented behaviour).

## 16. Eventual persistent installation
`sh deploy/install-regime-engine.sh --activate persistent --track-a-verified` is refused (a) inside the Track A window, because it needs `daemon-reload`, and (b) without `--track-a-verified`.
The date alone is deliberately not enough: the operator must first confirm in the Track A verification report that the protected observation and final verification completed successfully and were not compromised.

## Resource estimate
Light tick: milliseconds of CPU, <50 MB RSS. Heavy analysis: tens of seconds CPU on ~2,000 bars per asset; SQLite under 50 MB in the first months. Four-hourly cadence keeps this well inside the guard limits.

## Known limitations
Confidence is uncalibrated by design. Liquidity is not classified (no source). The Go race detector and real systemd/Landlock could not be run on the Windows host (installer rehearsed under WSL Ubuntu 22.04).
