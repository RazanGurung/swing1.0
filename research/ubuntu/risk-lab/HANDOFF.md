# Risk, Leverage and Capital Allocation Engine: integration and deployment handoff (for Codex)

Branch `feature/autonomous-risk-intelligence` (created from `feature/dynamic-model-weighting` at `5e0f052`). Source: `research/ubuntu/risk-lab/`.
Nothing here has been pushed, merged, deployed or activated. Software version `risk-engine-0.1.0`.
Shadow mode only: it never changes a Central order, leverage, position size or paper account, and it can never exceed 20x leverage.

## 1. What is being handed over

| Piece | Where |
|---|---|
| Engine (Python, stdlib only) | `research/ubuntu/risk-lab/` (README.md explains the method and the isolation rules) |
| Frozen review protocol | `protocols/protocol_v1.json`, sha256 `ea21928b4baf5973122cb45a004bd032bfae1eba5e62206e2f498cd6f6888e6b` (a test pins it; `.gitattributes` marks it `-text`) |
| Deployment | `deploy/install-risk-engine.sh`, `verify-risk-engine.sh`, `rollback-risk-engine.sh`, `deploy/systemd/risk-engine-{observer,analysis}.{service,timer}`, `research/ubuntu/risk-lab/launch.sh` |
| Read-only API | `internal/research/risk.go`, 12 GET routes under `/api/research/risk/*`, listed in `internal/middleware/api-route-policy.json` |
| Dashboard | group "Risk & Capital Intelligence", 9 pages (`web/src/research-lab/pages-risk.js`), `web/dist` rebuilt |

## 2. Central mechanics are reused, pinned, never copied

`margin.py`, `execution.py` and `bridge.py` are loaded from `~/central-lab` and only if their sha256 (line endings normalised) equals the values
in the protocol. These are the same pins as the weighting engine. If Central's code ever changes, the engine records `mechanics_unavailable`,
stops deciding for the policies that need it (`fixed_margin`, `existing_adaptive`) and keeps everything else running. **If a Central deploy changes
those files, update the pins deliberately; do not loosen the check.**

## 3. Shared resource protection (what Codex must verify on Ubuntu)

| Job | Unit | Guard | Schedule | Work |
|---|---|---|---|---|
| Observer | `risk-engine-observer` | `guard light` | `*:1/5` | ingest, decide, settle, evaluate, review, generate, publish. Never waits on heavy work. |
| Analysis | `risk-engine-analysis` | `guard heavy` | hourly at `:23` | market context: venue maximum leverage, funding rate, BTC/ETH correlation from the public paper feed. Takes the shared heavy flock. |

Unit names start with `risk-engine-`, never `jev-` (Track A hashes `jev-*` units). Both units use `Slice=jevlabs.slice`, and the inner
`systemd-run` in `launch.sh` passes `--slice=jevlabs.slice`.

* **fd 9 belongs to the guard**; `launch.sh` uses fd 8 for its own lock. Keep that.
* `DEFER` from the guard means the engine did not run. Check `engine_runs` (it has a `mode` column) before assuming a fault.
* Each lane has its own lock (`engine-light.lock`, `engine-heavy.lock`) and only abandons its own interrupted `RUNNING` rows.
* The light lane needs Landlock read access to `~/central-lab` (code and ledger); `launch.sh` adds it. The heavy lane additionally reads
  `paper-feed/state/feed.db` and `market-archive/state`. Optional sibling directories (`regime`, `weighting`, `rehabilitation`, `attribution`
  under `jev-lab/research/runtime/`) are added only if they exist (Landlock fails on rules for missing paths).
* The offsets avoid :00/:30 (worker), :08/:38 (verification) and the other labs' ticks (`*:4/5` weighting).

## 4. Track A and the persistent-install restriction

Unchanged. `install-risk-engine.sh` refuses `--activate persistent` before `2026-12-31T17:24:00Z` (daemon-reload is not allowed in the
verification window). Use `--activate transient` (two `systemd-run --user` timers, no daemon-reload) until then. The installer never touches the
crontab, existing timers, models, databases or Track A files, records an integrity baseline (crontab, user units, other timers, window file) and the
verify script compares against it. The installer is idempotent, versioned (`releases/<version>-<hash>`, atomic `current` link) and keeps the
previous release for `rollback-risk-engine.sh`, which stops only this engine and preserves `state/`.

Suggested order: `sh install-risk-engine.sh --dry-run`, then `sh install-risk-engine.sh` (installs, runs the self-tests behind the guard, no
activation), then `--activate transient`, then `sh verify-risk-engine.sh`. Runtime root `~/risk-lab`, database `~/risk-lab/state/risk.db`,
snapshots `~/jev-lab/research/runtime/risk-intelligence/`.

The Go server serves the snapshots from `<parent of PEZ_RESEARCH_DIR>/risk-intelligence` (override with `PEZ_RESEARCH_RISK_DIR`). As with the
weighting API, the new routes only appear on Ubuntu after the server binary containing them is deployed (the pending sudo step for the analytical
registry covers the same binary).

## 5. What the engine does and does not claim

* Counterfactuals come from Central's own recorded leverage trial (the result at every leverage up to its cap). A decision at leverage L and
  margin M settles as `vector[L] * M/500`, flagged approximate when M is not 500. Leverage above Central's cap for that trial is rejected up front
  (`OUTSIDE_COUNTERFACTUAL_TRIAL`) so nothing is chosen that cannot be settled honestly.
* **Real evidence is tiny.** When this was written the live ledger held two completed leverage trials. The engine will say
  `INSUFFICIENT_EVIDENCE` for a long time; that is correct. Do not read the synthetic fixture results as findings.
* The frozen review needs 12 complete prospective weekly blocks (so roughly three months of operation) and runs once per policy.
  Level 1 (research accepted) and level 2 (shadow champion) are written only from a completed review. Level 3 (active paper integration) cannot be
  written: `production_activation` is a `CHECK (= 0)` in `promotion_decisions` and `integration_exports`.
* Funding is unknown (shown as unavailable, never zero) until the heavy lane has read a rate. Maximum adverse/favourable excursion and itemised
  fees are not recorded by Central's trial; the dashboard says so.
* Optional adapters: `weighting-v1` and `regime-v1` are read when published (reduce-only), `rehabilitation-v1` and `attribution-v1` are context
  only. None of them can raise exposure.

## 6. Tests and results (local, Windows, Python 3.13)

| Suite | Result |
|---|---|
| Python, `python -IBS test.py` (risk-lab) | 88 tests, all pass (safety 14, financial 19, scientific 31, operational 24) |
| Frontend, `web/src/research-lab` | 190 tests, all pass (10 new in `pages-risk.test.js`) |
| Frontend, whole suite | all pass apart from the two group-list tests that were updated for the new group |
| Go, `internal/research`, `internal/handlers/http`, `internal/middleware`, `internal/config`, `cmd/server` | pass |
| Go, `internal/handlers/websocket` | 6 tests fail **on the unmodified base too** (`TestProfile*`); unrelated to this work and not touched |
| Shell | `sh -n` on install, verify, rollback and launch passes; **the scripts have not been run on Ubuntu** |

What was not tested: a real systemd or Landlock run, the live Central ledger through the engine, and the dashboard in a real browser
(it is covered by render tests against real engine output from a synthetic ledger). Run `verify-risk-engine.sh` after activation and treat its
output, not this document, as the evidence.

## 7. Merge notes

* Two lines in shared test files were edited because each feature adds a sidebar group: `web/src/research-lab/__tests__/pages.test.js` and
  `nav-controller.test.js` (group list). Expect a trivial conflict with the other feature branches; keep every group.
* `web/src/research-lab/nav.js`, `pages.js`, `internal/research/service.go`, `internal/config/config.go`, `cmd/server/main.go`,
  `internal/handlers/http/research_handler.go`, `internal/middleware/api-route-policy.json` and `cmd/server/research_routes_test.go` (route count 50 to 62)
  were extended additively, in the same style as the weighting engine.
* `web/dist` was rebuilt without pruning old chunks, so the diff stays small.

## 8. Known limitations

* No recency weighting: a model that deteriorates slowly is not down-weighted faster than one that does not.
* Margin-scaled results are a linear approximation of Central's fixed-$500 trial and are flagged.
* The correlation prior (0.8) is used until the heavy lane has read 24+ hourly pairs; the source is stated on every allocation row.
* Challenger generation is a bounded grid (at most 3 new per cycle, 30 active), not open-ended search.
