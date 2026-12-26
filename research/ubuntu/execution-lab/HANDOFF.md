# Entry and Exit Intelligence Engine and position-specific simulator: integration and deployment handoff (for Codex)

Branch `feature/autonomous-execution-intelligence` (created from `feature/autonomous-risk-intelligence` at `1de05ec`). Source: `research/ubuntu/execution-lab/`.
Software version `execution-engine-0.1.0`. At the time of writing **nothing here has been pushed, merged, deployed or activated**; the branch exists only on the
Windows development machine until the user approves a push.
Shadow mode only: it never changes a Central order, leverage, position size or paper account, and it can never exceed 20x leverage.

## 1. What is being handed over

| Piece | Where |
|---|---|
| Position-specific simulator (canonical, independently importable, stdlib only) | `research/ubuntu/execution-lab/simulation/` (`LIBRARY_VERSION 1.0.0`) |
| Engine (Python, stdlib only) | `research/ubuntu/execution-lab/` (README.md explains the method and the isolation rules) |
| Frozen review protocol | `protocols/protocol_v1.json`, sha256 `a2dccb3da7d707745500b4e79c22d278f2e4a6787c4705e77ba94137b117d3c3` (a test pins it; `.gitattributes` marks it `-text` so it stays byte-identical) |
| Deployment | `deploy/install-execution-engine.sh`, `verify-execution-engine.sh`, `rollback-execution-engine.sh`, `deploy/systemd/execution-engine-{observer,analysis}.{service,timer}`, `research/ubuntu/execution-lab/launch.sh` |
| Read-only API | `internal/research/execution.go`, 16 GET routes under `/api/research/execution/*` (15 sections plus `trade/:key`), listed in `internal/middleware/api-route-policy.json` |
| Dashboard | group "Entry & Exit Intelligence", 9 pages (`web/src/research-lab/pages-execution.js`), `web/dist` rebuilt without pruning |

## 2. Central mechanics are reused, pinned, never copied

`margin.py`, `execution.py` and `bridge.py` are loaded from `~/central-lab` only if their sha256 (line endings normalised) equals the pins in the protocol:

| File | sha256 |
|---|---|
| `margin.py` | `b9120e4bffe218d287058a4800488bd4d0fb18894f99ffff1e6f7dc009fa6a75` |
| `execution.py` | `d8d61130106bfa7085c6c561f728f1e1f2271084fbf00e6ba939c3e62af85c5b` |
| `bridge.py` | `b4d4ebfdd4f39279f28e60d6a3b78a348d1ca6e49dcc6362566dd8a1afa46ae6` |

These are the same pins the weighting and risk engines use. If they do not match, the engine records an incident, simulates nothing and keeps running
everything else. **If a Central deploy changes those files, update the pins deliberately; do not loosen the check.** Central's ledger, the paper feed
and the market archive are opened read-only (`mode=ro`, `query_only`), never in immutable mode.

## 3. Shared resource protection (what Codex must verify on Ubuntu)

| Job | Unit | Guard | Schedule | Work |
|---|---|---|---|---|
| Observer | `execution-engine-observer` | `guard light` | `*:2/5` (:02, :07, ...) | ingest, decide, evaluate, review, learn, generate, publish. Never waits on heavy work. |
| Analysis | `execution-engine-analysis` | `guard heavy` | hourly at `:21` | position-specific simulation, reconciliation, attribution, monitoring (reads public marks, funding and archived books). Takes the shared heavy flock. At most 60 simulations per run; a backlog drains over later runs. |

Existing schedules this avoids: rehabilitation `:3/5`, weighting observer `:4/5`, risk observer `:1/5`, weighting analysis `:17`, risk analysis `:25`, Track A worker `:00/:30`,
verification `:08/:38`. Unit names start with `execution-engine-`, never `jev-`. Both units use `Slice=jevlabs.slice`; `launch.sh` passes `--slice=jevlabs.slice` to its inner
`systemd-run`. Per-unit limits (CPU 20%, MemoryMax 256M, TasksMax 8) are no higher than the other labs, so the aggregate budget on `jevlabs.slice` (CPU 1, MemoryHigh 1408M,
MemoryMax 1664M, MemorySwapMax 128M, TasksMax 96) must not be raised for this engine.

* **fd 9 belongs to the guard**; `launch.sh` uses fd 8 for its own lock. Keep that.
* `DEFER` from the guard means the engine did not run. Check `engine_runs` (it has a `mode` column) before assuming a fault.
* Each lane has its own lock (`engine-light.lock`, `engine-heavy.lock`) and only abandons its own interrupted `RUNNING` rows. A finished cycle is published as `IDLE`, never `RUNNING`.
* Landlock: read access to `~/central-lab` for both lanes; the heavy lane additionally reads `paper-feed/state/feed.db` and `market-archive/state`. Optional sibling directories
  (`regime`, `risk-intelligence`, `weighting`, `rehabilitation`, `attribution` under `jev-lab/research/runtime/`) are added only if they exist (Landlock fails on rules for missing paths).
  Only the heavy tasks (`simulate`, `reconcile`, `attribute`, `monitor`) open the public feeds (checked in `engine.py`); the light lane reads Central's ledger and code only. This has not been run under a real Landlock sandbox, so if the first light tick logs an access error, that is the place to look.

## 4. Track A and the persistent-install restriction

Unchanged. `install-execution-engine.sh` refuses `--activate persistent` before `2026-12-31T17:24:00Z` (`daemon-reload` is not allowed in the verification window). Use
`--activate transient` (two `systemd-run --user` timers, no `daemon-reload`) until then. The installer never touches the crontab, existing timers, models, databases or Track A files,
records an integrity baseline (crontab, user units, other timers, window file) and the verify script compares against it. It is idempotent, versioned (`releases/<version>-<hash>`,
atomic `current` link) and keeps the previous release for `rollback-execution-engine.sh`, which stops only this engine and preserves `state/`.

**Release self-tests (the problem the weighting deploy hit).** A release directory has no sibling Central code, so the installer copies exactly the three pinned modules into
`~/execution-lab/artifacts/selftest-central` (read-only copy, removed afterwards) and exports `EXECUTION_TEST_CENTRAL` to the tests. The tests re-verify every hash and use temporary
databases only; production data is never read. This was exercised locally from an isolated copy of the lab with only those three files supplied (62 tests pass).

Suggested order: `sh install-execution-engine.sh --dry-run`, then `sh install-execution-engine.sh` (installs, runs the self-tests behind the guard, no activation), then
`--activate transient`, then `sh verify-execution-engine.sh`. Runtime root `~/execution-lab`, database `~/execution-lab/state/execution.db`, snapshots
`~/jev-lab/research/runtime/execution-intelligence/`.

The Go server serves the snapshots from `<parent of PEZ_RESEARCH_DIR>/execution-intelligence` (override with `PEZ_RESEARCH_EXECUTION_DIR`). As with the other engines, the new routes only
appear on Ubuntu after a server binary containing them is deployed, and restarting `jev.service` needs the user's sudo and must stay outside the window around a 4h candle close
(+35 minutes to -10 minutes).

## 5. What the engine does and does not claim

* **Simulation fidelity is measured, not asserted.** `immediate_entry@1` replays Central's own rule through the simulator and is reconciled against Central's recorded result
  (`EXACT_REPLAY`, `WITHIN_ROUNDING_TOLERANCE` at 1e-4, or a named mismatch class). On the synthetic ledger the difference is under USD 0.25 per USD 1500 notional. On real data
  the first reconciliation results are the evidence; read `reconciliations`.
* **Real evidence is tiny.** When the earlier engines were written the live ledger held about two completed leverage trials. Expect `INSUFFICIENT_EVIDENCE` for a long time; that is correct.
  Do not read the synthetic fixture results as findings.
* The frozen review needs 12 complete prospective weekly blocks (roughly three months of operation) and runs once per policy. Level 1 (research accepted) and level 2 (shadow champion) are written
  only from a completed review. Level 3 (active paper integration) cannot be written: `production_activation` is a `CHECK (= 0)`.
* Counterfactual leverage above Central's own trial cap (up to 20x) is simulated directly rather than scaled. The scaled estimate is retained only as a labelled diagnostic and is never confirmable.
* **Dormant inputs.** Prediction-deterioration exits use Central's later forecasts (its own later `orders` rows, available at their `registered` time). Regime-transition exits and regime-conditioned
  context need Market Regime Intelligence, **which does not exist** (confirmed by Codex). Those policies are dormant and are shown as such; no regime evidence is invented. The contract is `regime-v1`
  (read-only `labels.json`); the risk contract is `risk-v1` (`integration/central-risk-shadow.json`, treated as a ceiling and re-validated 0..20).
* **Trade attribution is foundational only.** A full Trade Decision Attribution engine does not exist; `attribution/` covers one trade at a time and mistake memory, and is built to be extended.
  Exit-quality and excursion figures are hindsight and labelled `HINDSIGHT_ONLY`; they are never decision inputs.
* The scheduled analysis lane has never run on Ubuntu, so resource use under the real guard is unmeasured. Synthetic smoke test: 60 simulations in about 2 seconds, 18 snapshot files.

## 6. Tests and results (local, Windows, Python 3.13)

| Suite | Result |
|---|---|
| Python, `python -IBS test.py` (execution-lab) | 62 tests, all pass (27 simulator, 35 engine); about 75 s |
| Frontend, `web/src/research-lab` | 211 tests, all pass (12 new in `pages-execution.test.js`) |
| Frontend, whole suite | 217 files, 2235 tests, all pass |
| Go, `internal/research`, `internal/handlers/http`, `internal/middleware`, `internal/config`, `cmd/server` | pass (route count 62 to 78) |
| Go, `internal/handlers/websocket` | 6 `TestProfile*` tests fail **on the unmodified base too**; unrelated and not touched |
| Shell | `sh -n` on install, verify, rollback and launch passes; **the scripts have not been run on Ubuntu** |

Covered by the Python tests: the 20x ceiling in every layer and in database CHECK constraints, immutability triggers, Central and public sources unchanged by a cycle (sha), a changed Central hash blocking
simulation, simulator fidelity against Central's actual result, waiting policies that expire, no look-ahead, point-in-time selection, provenance, unresolved never zero, dormant policies never evidence,
review confirm and not-confirm paths, mistakes learned only with proof, idempotent refresh and restart, interrupted-run recovery, resource deferral, atomic publication that preserves the last good snapshot,
and a bounded backlog.

What was not tested: a real systemd or Landlock run, the live Central ledger through the engine, and the dashboard in a real browser (it is covered by render tests against real engine output from a synthetic
ledger). Run `verify-execution-engine.sh` after activation and treat its output, not this document, as the evidence.

## 7. Merge notes

* Two lines in shared test files were edited because each feature adds a sidebar group: `web/src/research-lab/__tests__/pages.test.js` and `nav-controller.test.js` (group list). Expect a trivial conflict
  with the weighting and rehabilitation branches; keep every group.
* `web/src/research-lab/nav.js`, `pages.js`, `research-lab.js` (a per-trade fetch and two click handlers for the replay page), `internal/research/service.go`, `internal/config/config.go`, `cmd/server/main.go`,
  `internal/handlers/http/research_handler.go`, `internal/middleware/api-route-policy.json` and `cmd/server/research_routes_test.go` were extended additively.
* This branch contains the risk branch (it is the base), so merge order is: rehabilitation, weighting, risk, then this branch.
* `web/dist` was rebuilt without pruning old chunks, so the diff stays small. The `.gitattributes` rules for `execution-lab/**` and the deploy files force LF.

## 8. Known limitations

* Multi-tranche (staged) positions are liquidation-tested per tranche with isolated margin and a liquidation of any tranche conservatively loses all open slices; this is an approximation and is flagged.
* Mark resolution is about 30 s; a stop and a target touched within one interval give a conservative bounded estimate that is never confirmable.
* The risk adapter sees only the latest per-asset recommendation from the published risk snapshot.
* Challenger generation is a bounded grid, not open-ended search.
* The dashboard's replay chart shows the downsampled public mark path (about every 4 minutes), not the full resolution used for settlement.
