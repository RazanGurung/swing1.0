# Codex handoff — JEV Central Brain V3 release candidate

Branch `release/jev-central-brain-v3`. **Local only: not pushed, not merged, not deployed.** Nothing was run against Ubuntu, a production database, Track A or a real model. Every test ran on synthetic or fixture data.

## 1. What this is

One integration branch that joins the autonomous Central Brain work and the Dashboard V3 frontend, then closes several gaps found in the audit. It adds no engine, lab, scheduler, simulator, archive or dashboard. Every new module extends an existing component.

### Ancestry

| Step | Commit |
|---|---|
| Dashboard V3 (frontend only), from V2 | `782f5f1` (`release/jev-unified-intelligence-v3`) |
| Autonomous Central Brain | `6fd0f49` (`feature/jev-autonomous-central-brain`, contains `f43e4ce` closed-loop evolution and `9769c56` trade economics) |
| Merge of the two (no conflicts) | `d0b503f` |
| This phase | `d0b503f..HEAD` (see `git log`) |

Note: the branch names in the task listed V2 as `493692d` and the remote V2 as `6630600`. `6630600` and `493692d` are both ancestors of V3.

**`deploy/releases/route-inventory-v2.json` on this branch is not the deployed V2 record.** It differs from V2's released copy by one route (`promotion/integrity`), inherited from `f43e4ce`. Use `493692d`'s copy as the deployed baseline. The new inventory is `route-inventory-v3.json`.

## 2. What was added in this phase

| # | Change | Where | Status |
|---|---|---|---|
| 1 | Rehabilitation reads specialist feedback from failed corrections (read-only), records a disposition and reason for each, and uses routed feedback only to order a model's own diagnoses | `rehabilitation-lab/evolution/feedback.py`, migration 3, `engine.py` hooks | Tested on synthetic data through `Engine.run`; **off unless `configuration/specialist_feedback.enabled` exists** |
| 2 | Closed questions are reconsidered only on material new *independent* evidence (floor 20, ≥25 % growth, budget 3, gap 7 days), with previous and new evidence digests recorded | `promotion-lab/.../evolution/reconsider.py`, migration 8, `questions.py` | Tested through `questions.run` |
| 3 | A correction that helps one asset and harms another is not carried forward; untested subgroups are reported as untested; scoped-only benefit is `SUPPORTED_BUT_NOT_DEPLOYABLE` | `promotion-lab/.../evolution/harm.py`, wired into `improvement.summarize` | Tested on the adaptive-learning (Brier) path only |
| 4 | Reasoning operation mode derived from what ran (three / two / single model, deferred, unavailable, deterministic only); per-model reliability; usefulness reported unavailable | `fusion-lab/reasoning_accountability.py`, `publish.py` (`brain_reasoning.json`) | Tested with fake providers |
| 5 | Four read-only API sections, token-protected, optional in the compatibility check | `internal/research/fusion.go`, `compat.go`, `cmd/server/main.go`, `internal/middleware/api-route-policy.json`, `deploy/releases/route-inventory-v3.json` | Go tests pass |
| 6 | Three dashboard pages under *02 Central Brain* | `web/src/research-lab/pages-central-brain.js` | jsdom tests + build; **no real-browser check** |
| 7 | Migration rehearsals (upgrade from the previous schema, repeat, interrupted) | `promotion-lab/tests/test_migration_upgrade.py`, `rehabilitation-lab/tests/test_feedback_migration.py` | Pass |

A correction made during the phase: `brain_reasoning.json` publishes `has_run`, not `enabled`, because whether the layer is switched on is not recorded in the database.

## 3. Exact test results

Run on Windows unless stated. Same Python 3.10 on Ubuntu 22.04 (WSL) for the changed code.

| Suite | Command | Result |
|---|---|---|
| promotion-lab | `cd research/ubuntu/promotion-lab && python -B -m unittest discover -s tests` | **333 OK** (307 before this phase) |
| fusion-lab | `cd research/ubuntu/fusion-lab && python -B test.py` | **430 OK** (416 before the central-brain work) |
| rehabilitation-lab | `cd research/ubuntu/rehabilitation-lab && python -B test.py` | **134 OK** |
| replay-lab | `cd research/ubuntu/replay-lab && python -B -m unittest discover -s tests` | **142 OK** |
| decision-evaluation | `cd research/ubuntu/decision-evaluation && python -B -m unittest discover -s tests` | **98 OK** |
| Frontend | `cd web && npx vitest run --testTimeout=15000` | **237 files / 2,495 tests OK** |
| Frontend build | `cd web && node build.mjs` | OK. `web/dist` is tracked; the build rewrites it and **build output was deliberately not committed** |
| Go (changed packages) | `go test ./internal/research/... ./internal/middleware/... ./cmd/server/...` | OK |
| Linux Python 3.10 (WSL) | changed rehabilitation, reconsideration, harm, migration, adaptive and reasoning tests | All OK (rehabilitation 133 at that point, before the operator-switch test) |

**Go failures reproduced on the unchanged baseline (`782f5f1`), so not introduced here:** `internal/services`, `internal/handlers/websocket`, `internal/infrastructure/domprofile`, `internal/preferences`. The cause is established only for `services` (an atomic file replace returns "Access is denied" on this Windows host). I did not establish it for the other three. They should be run on Linux.

Not run: Go tests on Linux (no Go in WSL), a real browser, mobile viewports, deployment rehearsal, the 35-scenario suite as one run (see `ACCEPTANCE_MATRIX.md`).

## 4. Database migrations and backups

Back up before anything else: `promotion.db`, `rehabilitation.db`, `fusion.db`, `evaluation.db`.

| Store | Migration | Creates | Notes |
|---|---|---|---|
| promotion.db | m007 (earlier in this branch) | sync, question, knowledge, screen tables | Not yet deployed |
| promotion.db | **m008** | `ev_reconsiderations` | Append-only (triggers). Additive |
| rehabilitation.db | **m003** | `feedback_intake`, `feedback_consumption` | Append-only. Additive |
| fusion.db | m004, m005 (earlier in this branch) | reasoning and learning tables | Not yet deployed. **No new fusion migration this phase** |

Order: promotion m007→m008, rehabilitation m003, fusion m004→m005. Each applies in its own transaction; an interrupted upgrade leaves the previous version (tested). Rollback is restoring the previous release; nothing is dropped. New append-only rows written after an upgrade would be lost by restoring an older database backup, so prefer restoring the *release* and keeping the database.

## 5. Feature flags and staged activation

| Capability | Switch | Default |
|---|---|---|
| Specialist feedback into rehabilitation | file `rehabilitation-lab/configuration/specialist_feedback.enabled` (must exist) | off |
| Brain learning and reflection | fusion meta `brain_learning_enabled` | off |
| Brain challenger bridge | fusion meta `brain_challenger_bridge_enabled` | off |
| Reasoning layer | `reasoning-config-v1` `enabled` (mode `SHADOW_ONLY` only) | off |
| Autonomous correction executor | promotion meta `autonomy_enabled` | off |
| Failure-memory sync source | promotion meta `sync_upstream_db` | unset (reports `SAME_SOURCE`) |
| Reconsideration and harm detection | **no separate switch**: they run inside the existing evolution tick. Both only move toward caution (reopen a question for investigation; retain the incumbent) | with the tick |
| Dashboard pages and four API sections | shipped with the binary and frontend; sections are *optional* | on, show "unavailable" until published |

| Stage | Behaviour | Needs |
|---|---|---|
| 0 | Existing behaviour unchanged | deploy with every default above |
| 1 | Read-only publications and Dashboard V3 | coordinated binary + frontend activation (V2 tooling), run `research-compat` with `-inventory deploy/releases/route-inventory-v3.json` |
| 2 | Deterministic specialist feedback and investigations | create the rehabilitation switch file; set `brain_learning_enabled` |
| 3 | Autonomous correction experiments in shadow | `autonomy_enabled`, `sync_upstream_db` |
| 4 | Controlled LLM-assisted post-decision investigation | enable reasoning config; **needs Codex's resource-limited runner and a real benchmark** |
| 5 | Validated shadow skills and challenger evaluation | existing lifecycle |
| 6 | Automatic paper promotion and rollback | **separate owner authorisation; not prepared here** |

A failed optional component does not stop Fusion decisions or publication: brain and reasoning publication run in their own guarded blocks, and an intake failure is recorded as an incident.

## 6. What Codex must compare before deploying

The prompt warned that Git may not contain every production fix. These existing files were **modified** by this candidate relative to V2 (`493692d`). Some changes come from earlier branches in this lineage, not from this phase. Compare each against Ubuntu's copy by hash before overwriting.

- decision-evaluation: `database.py engine.py evaluate.py lineage.py publish.py questions.py`
- fusion-lab: `analysis.py central_view.py configuration.py correction.py database.py engine.py pipeline.py publish.py`
- leverage-lab: `analysis.py database.py evaluator.py learn.py portfolios.py publish.py`
- promotion-lab: `cli.py config.py controller.py db.py failure.py fusionview.py gate.py intake.py publish.py`
- rehabilitation-lab: `configuration.py database.py engine.py`
- replay-lab: `members.py runner.py`
- Go and frontend: `cmd/server/main.go`, `internal/middleware/api-route-policy.json`, `internal/research/{compat,fusion,promotion}.go`, `web/src/research-lab/{nav,pages,pages-fusion,pages-promotion,pages-unified}.js`, `web/styles.css`

Production-specific items that must be preserved and that I could not see: the deployed Fusion pre-decision risk and execution integration (`fusion-lab/fusion_predecision.py` is in the tree, but `engine.py` and `pipeline.py` differ from V2), the 128 MiB leverage snapshot adapter, `correction-shadow-efe62e8`, `correction-shadow-f43e4ce`, `493692d-lineage-inbox1`, the as-of quote patch, and the shared resource guard. I did not recreate or overwrite any of them.

Activation sequence: follow the V2 coordinated activation with automatic rollback, using the v3 inventory. Rollback is the V2 procedure (`docs/unified-release/ROLLBACK.md`) plus restoring the previous binary and frontend. It was **not rehearsed for this candidate**.

## 7. Disconnected or not built

- **Specialist forecast accountability does not feed rehabilitation.** Only failed-correction feedback does.
- **Specialist model version is not recorded** in Fusion's decision inputs, so history is partitioned by specialist name. Not invented retroactively. Extending the publication is a change in the producing engine and was not made.
- **No independent specialist paper portfolios and no matched ablation** (incremental contribution).
- **Harm detection is not on the Fusion financial comparison**, only the adaptive-learning Brier path.
- **Reconsideration reopens a question; it does not itself plan a new experiment.** The existing follow-up planner does that, and that second hop is not exercised by a test.
- **Independent directional judgment** (Fusion disagreeing with a unanimous set) is not implemented.
- **LLM roles** exist as prompt briefs (`analyst`, `critic`, `investigator`) plus deterministic synthesis, not the named Investigator / Challenger / Synthesizer flow with distinct contracts. Model-to-role assignment is configuration, not learned.
- **LLM value comparison** (deterministic vs one, two, three models) needs downstream experiment outcomes; reported as unavailable.
- **Peak memory of the model server is not measured**; only client-side timing is.
- **Skills are not consumed by Fusion decisions.** Nothing is adopted by the brain layer.
- **Dashboard:** no unified per-decision drill-down, no equity comparison chart, no performance report, no learning-activity feed, no Knowledge & Memory or Active Skills pages; no real-browser or mobile verification; the selected portfolio is remembered only within a session.
- **Backend publications still missing:** equity series for the frozen brain, challengers and a no-trade benchmark; unrealized P&L; skill publications; LLM resource usage.
- **Rollback rehearsal and the 35-scenario single-run suite** were not done.

## 8. Unverified assumptions

- Ubuntu's Python matches 3.10 closely enough; only Python 3.10 on WSL was tried.
- Ubuntu's promotion database can be read read-only by the rehabilitation engine's account.
- Decision Evaluation publishes `patterns.independent_count` for each question's pattern. Where it does not, reconsideration does nothing (tested).
- The `research-compat` tool's default inventory path still says v2.

## 9. Remaining human dependencies

Real-model benchmarking, the resource-limited runner, Ubuntu deployment and monitoring, every promotion decision, and a real-browser review. Until real prospective evidence accumulates (≥100 matched decisions over ≥16 weeks, 40 executed trades; Codex reported calibration at 16 of 80 and abstention at 16 of 30), nothing here can demonstrate autonomous improvement.
