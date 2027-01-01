# Ubuntu source reconciliation

Comparison of the recovered Ubuntu source (branch `recovery/ubuntu-source-20270101`, now at commit `62d0b94`; the first pass used `8d41d25`; inert `.source` files) with this branch. The recovery tree was extracted outside the repository and compared with `diff`; nothing was copied into it. **Nothing was run.** A port is a reviewed, minimal change; no older module overwrote a newer one.

## Ported (reviewed, minimal)
- Decision Evaluation `legacy_inbox` behind `keep-inbox-v1`.
- Leverage settlement recovery: `settlement.py` hook, `recovery.py`, its test, depth-paper-v1 read rule in settlement mode.
- Regime historical reference: `reference` keyword, `warm.py` (presence-gated), version string, `reference.json` gitignored.
- Replay: history-module fallback and `fusion-lab/current` discovery.
- Historical calendar exception structure (dormant without the private reference).
- Correction executor `claim` hook for the paired replay.
- Fusion launcher: read-only `promotion/requests` rule (already done; now confirmed by diff).

## Not ported (reference only)
The paired replay workspace, the depth producers, the replay operational scripts (`check_live`, `compare_live`, `frozen_check`, `scheduled.sh`), `initialize.py`/`check_reference.py`, the original research queue, paper-ready preparation, capacity and dashboard deployment files, and the older promotion/economics modules.

## Still required from private storage
`regime-lab/reference.json` and the `MONTH_PRICES` verified OHLC reference. Both are excluded from the recovery by design.

## Specialist feedback
The recovered tree contains no rehabilitation-lab source, so there was nothing to compare for c31: the deployed rehabilitation release (`1.0.0-ea87b4f90820`) was not recovered. Whether it contains `feedback.py` remains unknown. The only `*feedback*` module recovered is `jev-lab/research/orchestration/research_feedback.py`, which belongs to the market-hypothesis queue and is unrelated.

## 1. Paired Central-Fusion replay and correction investigation

| Field | Result |
|---|---|
| Ubuntu source path | `correction-shadow-f43e4ce/` (dispatch, paired_entry, paired_v1, pair_route, sensitivity, census_guard, integrity_adapter, leverage_review, extras, audit, regression, test_paired, run, unit) and `correction-shadow-efe62e8/`; the launcher redirect is `efe62e8/run` to `f43e4ce/run` |
| Existing Git equivalent | No Git equivalent of any of these files. The GitHub correction executor (`promotion-lab/.../evolution/autonomy.py`, `executor.py`) is the generic path. Compared by reading: the paired workspace monkey-patches `autonomy.published_questions` so that PARTICIPATION questions whose cell is engine CENTRAL/FUSION or policy central/primary@1 are handled by `paired_v1.run` instead; everything else keeps the original executor. The question shape it relies on (`scan`, `cell`, `question_id`) is the shape `published_questions` returns. |
| Classification | MISSING as source; CONTRACT COMPATIBLE. It is a private operational workspace (it copies the two databases into a `sandbox`, runs under its own Landlock launcher and writes JSON files, not database rows). |
| Required integration | DONE: `autonomy.run` accepts an optional `claim` callable in its limits. A claimed question is left open (not closed, not failed, not counted as an attempt) and is reported as `claimed_elsewhere`. Default is None, so behaviour is unchanged. This is the supported replacement for the monkey-patch. `paired_v1` itself was NOT ported: the production workspace keeps running it, and a port would duplicate it. |
| Source dependency | No more files needed to keep it running. To move it into the repository Codex would need to decide whether to publish its JSON outputs into a database table; nothing here requires it. |
| Regression risk | Its outputs are JSON under the sandbox and are not visible to the dashboard. Its evidence label is RECORDED_DECISION_REPLAY_ONLY with promotion_eligible false, training_eligible false and profit null; it must stay separate from prospective evidence. |
| Preservation requirement | Keep the launcher redirect, the sandbox copy of the databases and the diagnostic-only labels. Never feed its result into the training population or a promotion gate. |
| Verification scenario | Pass `limits={'claim': paired.handles}` and confirm a claimed question is neither closed nor attempted by the generic executor. |
| Current completion | SOURCE COMPARED; HOOK ADDED (not run). Paired implementation deliberately not ported. |

## 2. Fusion launcher permissions

| Field | Result |
|---|---|
| Ubuntu source path | deployed `fusion-lab/current/launch.sh` |
| Existing Git equivalent | `research/ubuntu/fusion-lab/launch.sh`. Line-by-line diff: the deployed loop lists `promotion/requests` where this branch lists `economics`; the home default differs only because the recovered copy is sanitised. |
| Classification | EQUIVALENT after reconciliation |
| Required integration | DONE earlier and now confirmed: both the economics snapshot and a read-only rule for `runtime/promotion/requests` are granted, only when the directories exist. The sandbox, slice and pre-decision timing are untouched. |
| Source dependency | None. |
| Regression risk | Dropping the promotion rule would stop the receiver reading authorisations; dropping economics would stop the economics snapshot. |
| Preservation requirement | Landlock kept; read-only; nothing broader than the request directory. |
| Verification scenario | Receiver reads a request file and cannot write to the directory. |
| Current completion | COMPARED AND RECONCILED (`bash -n` only). |

## 3. Decision Evaluation inbox compatibility

| Field | Result |
|---|---|
| Ubuntu source path | `decision-evaluation/current/publish.py` (release `493692d-lineage-inbox1`) |
| Existing Git equivalent | `research/ubuntu/decision-evaluation/publish.py`. Diff: the deployed file is OLDER (it lacks `revision_counts`/`evaluation_records`, which this branch adds) and adds `legacy_inbox()` plus a `keep-inbox-v1` check that returns version 1 only. `legacy_inbox` never existed in Git history. |
| Classification | PARTIAL: newer in Git, with one Ubuntu-only repair missing |
| Required integration | DONE: `legacy_inbox()` and the marker check were added to `inbox()` unchanged in behaviour (version-1 documents only while `configuration/keep-inbox-v1` exists). The version-2 inbox and the lineage publication are untouched. |
| Source dependency | None. |
| Regression risk | Removing version 1 before consumers migrate would strand a reader; overwriting the file would lose `revision_counts`. |
| Preservation requirement | Marker present: version 1 only, as deployed. Marker absent: version 2. |
| Verification scenario | Create the marker on a copy and confirm only version-1 files are written and the lineage publication is unchanged. |
| Current completion | COMPARED AND PORTED (`py_compile` only). Note the marker yields version 1 ONLY, not both; the deployed Fusion accepting both versions is a separate fact. |

## 4. Leverage settlement recovery

| Field | Result |
|---|---|
| Ubuntu source path | `leverage-lab/current/{recovery,settlement,simlib}.py`, `launch.sh`, `tests/test_recovery.py` |
| Existing Git equivalent | `research/ubuntu/leverage-lab/settlement.py`, `simlib.py`, `launch.sh`. Diff: `settlement.py` differs only by the recovery hook (three hunks); `simlib.py` differs only by import order; `recovery.py` and its test were absent; `launch.sh` lacked the depth-paper-v1 read rule (the mark-recovery rule was already present). |
| Classification | PARTIAL, now ported |
| Required integration | DONE: `settlement.py` hook (an UNRESOLVED scenario may be recovered; a recovered result is forced to PARTIAL_EVIDENCE and flagged with its method), `recovery.py` (actual post-exit funding receipts, or an isolated historical depth outcome accepted only under pinned worker versions and exact scenario match, never prospective), its test, and the settlement-mode read-only rule for `depth-paper-v1/state`. `simlib.py` not changed (cosmetic). |
| Source dependency | None for this item. The two pinned worker digests in `recovery.py` must match the deployed depth worker. |
| Regression risk | Overwriting settlement.py wholesale would be harmless here (only the hook differs) but an unrecovered scenario must stay unavailable, never zero. |
| Preservation requirement | Recovered outcomes are diagnostic and PARTIAL_EVIDENCE; evidence requirements are not relaxed. |
| Verification scenario | A scenario with a post-exit funding receipt is recovered and labelled; one without stays unresolved. |
| Current completion | COMPARED AND PORTED (`py_compile` and `bash -n` only; its test was copied, not run). |

## 5. Depth execution and evidence producers

| Field | Result |
|---|---|
| Ubuntu source path | `depth-paper-v1/{worker.py,launch.sh}`, `depth-evidence-v1/{bridge.py,launch.sh}` |
| Existing Git equivalent | Producers: no Git equivalent. Consumer: `promotion-lab/promotionlab/intake.py depth_bridge`. Compared by reading: the bridge writes `snapshots(id,at,summary,stats)` and `ticks(at,snapshot_id,...)` and its summary carries `audit[]` with asset, target, eligible, original, reason; this is exactly what `depth_bridge` reads. Mode is HISTORICAL_SHADOW_ONLY with prospective 0 and promotion false. |
| Classification | PRODUCERS MISSING; CONSUMER EQUIVALENT AND COMPATIBLE |
| Required integration | None needed for the contract. The producers stay on Ubuntu; no depth engine was created. |
| Source dependency | Only if Codex wants the producers versioned. |
| Regression risk | Changing the snapshot shape would break the promotion intake and the leverage evaluation. |
| Preservation requirement | Depth evidence stays historical, single-opportunity per cohort, no prospective credit. |
| Verification scenario | A bridge snapshot is read by intake and the audit counts match. |
| Current completion | CONTRACT COMPARED BY READING; not run. |

## 6. Historical regime initialisation

| Field | Result |
|---|---|
| Ubuntu source path | `regime-lab/current/{warm,initialize,check_reference,classify,engine,configuration}.py`, `reference.json` (omitted) |
| Existing Git equivalent | `research/ubuntu/regime-lab/{classify,engine,configuration}.py`. Diff: `classify_series` gains an optional `reference` keyword; `engine.py` calls `warm.classify`; `SOFTWARE_VERSION` becomes `regime-engine-0.1.0-vol1`. |
| Classification | PARTIAL, now ported with one deliberate change |
| Required integration | DONE: the `reference` keyword (default None, no effect), `engine.py` using `warm.classify`, the version string, and `warm.py`. DEVIATION: the deployed `warm.py` switched the reference on by comparing the engine root with a fixed production path (a sanitised host path in the recovered copy). The port switches it on only when `reference.json` sits beside the module, and checks it against the pinned SHA-256 before use. `initialize.py` and `check_reference.py` are one-off operator tools and were not ported. `reference.json` is gitignored. |
| Source dependency | YES: the generated `reference.json` (restore from authorised private storage). The SHA pinned in `warm.py` is the deployed one. |
| Regression risk | A release that re-derived the reference would change every historical classification; a present-but-wrong file is refused, never trusted. |
| Preservation requirement | Pinned historical reference and feature-availability control survive every release. |
| Verification scenario | With no reference file the output equals the previous release; with the correct file `check_reference` (server tool) equality holds. |
| Current completion | COMPARED AND PORTED (`py_compile` only); dormant until the reference is restored. |

## 7. Replay compatibility

| Field | Result |
|---|---|
| Ubuntu source path | `replay-lab/current/{check_live,compare_live,frozen_check,run}.py`, `scheduled.sh`, `launch.sh`, `replaylab/{sources,fusionkit}.py` |
| Existing Git equivalent | `replay-lab/launch.sh`, `replaylab/sources.py`, `replaylab/fusionkit.py` (newer package with `__main__`, `cli`, `parity`, `recovered`). Diff: `sources.py` one line (history-module resolution `lab_dir or self.dir`), `fusionkit.py` one line (`fusion-lab/current` discovery first), `launch.sh` adds the tasks run/parity/compare, a lock and a `run.py` wrapper. |
| Classification | PARTIAL |
| Required integration | DONE: the two one-line fixes. NOT PORTED: `check_live.py`, `compare_live.py`, `frozen_check.py`, `scheduled.sh` and the extended `launch.sh`, because they call `replaylab` APIs (`C.Paths(*argv)`, `P.market_data_parity`, `P.record_run`, `P.recorded_input_parity`) whose signatures in this branch were not compared, and a port could not be checked without running it. They stay reference copies. |
| Source dependency | None further; an API comparison is the next step. |
| Regression risk | Porting the scripts against a changed API would silently break the frozen-reference safeguard and the scheduled parity check. |
| Preservation requirement | Active release discovery, history resolution, parity checks, frozen-reference safeguard and guarded scheduled entry points. |
| Verification scenario | Parity and comparison tasks run against a known decision. |
| Current completion | PARTIALLY PORTED (`py_compile` only); the operational scripts remain to be reconciled. |

## 8. Historical campaign and reporting

| Field | Result |
|---|---|
| Ubuntu source path | `historical-campaign-v1`, `historical-intelligence-v1/v2`, `campaign-export-v2` |
| Existing Git equivalent | Recovered; GIT_MATCHES lists the already-tracked parts. `intake.py replay` already consumes campaign publications read-only. |
| Classification | DEPLOYMENT-ONLY / consumer equivalent |
| Required integration | None: reuse the exporter's publications; study outputs are intentionally omitted. |
| Source dependency | None. |
| Regression risk | Duplicating a campaign would break sealed-holdout and evidence-class separation. |
| Preservation requirement | Sealed holdouts and evidence classes unchanged. |
| Verification scenario | Exporter findings appear with their original evidence class. |
| Current completion | NO CODE CHANGE; source not diffed in detail. |

## 9. Historical candle correction

| Field | Result |
|---|---|
| Ubuntu source path | `jev-lab/history/history.py`, `test_grid.py` |
| Existing Git equivalent | `research/ubuntu/jev-lab/history/history.py`. Diff: the deployed file adds `MONTH_GRID_SKIP`, `MONTH_ANCHORS`, `MONTH_PRICES`, `verified_calendar`, `calendar_evidence`, `monthly_snapshot` and a `notes` branch in `coverage`. `MONTH_PRICES` is EMPTY in the recovered copy by design. |
| Classification | PARTIAL, now ported structurally |
| Required integration | DONE: the file and the grid test were ported. With `MONTH_PRICES` empty the exception cannot activate and `coverage` behaves as before; the test loops over `MONTH_PRICES` and is therefore vacuous until the reference is restored. No candle is created, shifted or duplicated; raw timestamps are preserved and revisions, holes or different assets fail closed. |
| Source dependency | YES: the verified OHLC reference for three anchor months per market (private storage). |
| Regression risk | Activating with a wrong reference would hide a real gap. |
| Preservation requirement | Canonical candles are never synthesised. |
| Verification scenario | With the private reference restored, the grid test runs and a month-boundary fixture reports `source_grid_discontinuity`. |
| Current completion | COMPARED AND PORTED (`py_compile` only); dormant until the reference is restored. |

## 10. Database safety changes

| Field | Result |
|---|---|
| Ubuntu source path | `promotion-lab/current/promotionlab/db.py`, the correction workspace's `src/promotion-lab/.../db.py`, `economics-lab/current/economicslab/{adapters,cli,engine}.py` |
| Existing Git equivalent | Promotion: the recovered files are OLDER than the repository (only migration 1, a fixed 32 MiB snapshot limit, no `max_snapshot_bytes`, no evolution migrations). Economics: the repository `adapters.py` is newer (it adds an `is_file` check); the recovered `cli.py` and `engine.py` add deployment-only restrictions (`observe-only release`, proposals disabled). |
| Classification | GIT NEWER / EQUIVALENT; Ubuntu adds deployment-only restrictions |
| Required integration | Nothing ported. The observe-only restrictions are a deployment policy: keep the economics mode OBSERVE_ONLY at deployment rather than porting code that disables functionality. |
| Source dependency | None. |
| Regression risk | Overwriting the newer promotion `db.py` would drop migrations and the 128 MiB leverage limit; overwriting economics would remove the proposal path. |
| Preservation requirement | Newer schemas, `safe_source` and snapshot limits retained. |
| Verification scenario | Open an oversized database read-only is refused; leverage.db gets its larger bound. |
| Current completion | COMPARED; NO CHANGE NEEDED. |

## 11. Original research infrastructure

| Field | Result |
|---|---|
| Ubuntu source path | `jev-lab/research/{agents,benchmarks,memory,orchestration,ingestion,experiments,quant,tests}` (about 50 modules) |
| Existing Git equivalent | No Git equivalent. Compared by reading the headers of the six named in the request: `adaptive_investigator` (one bounded market investigation per worker pass), `scientific_critic_v1`, `experiment_planner_v1`, `register_followups_v1`, `measure_outcomes_v1`, `research_feedback` ("Feedback is diagnostic or exploratory. It never changes execution permissions"). These belong to the original market-hypothesis research queue (`orchestration.queue_v1`), which is a different subject from specialist-model feedback to rehabilitation. |
| Classification | MISSING as source; NO OVERLAP FOUND with the specialist-feedback path |
| Required integration | None. The specialist feedback (c31), promotion-lab autonomy and Decision Evaluation questions do not duplicate this queue. Reuse opportunities (not acted on): its adaptive investigator and outcome measurement for analytical hypotheses. |
| Source dependency | None. |
| Regression risk | Building a second investigator for market hypotheses would duplicate `adaptive_investigator`. |
| Preservation requirement | No capability is assumed absent because it is not in Git. |
| Verification scenario | A reuse table (recommended) before adding any market-hypothesis investigator. |
| Current completion | SOURCE PRESENT FOR REFERENCE; headers read only. |

## 12. Shared capacity protection

| Field | Result |
|---|---|
| Ubuntu source path | `jev-capacity/{guard,budget.conf,jevlabs.slice}`, systemd units |
| Existing Git equivalent | Recovered under `source/jev-capacity` and `source/systemd`; existing repository launchers already use `--slice=jevlabs.slice`. |
| Classification | DEPLOYMENT-ONLY |
| Required integration | None. |
| Source dependency | None. |
| Regression risk | Generic unguarded units would bypass the budget. |
| Preservation requirement | Every service stays in the slice with its quota and lock. |
| Verification scenario | A unit's effective slice matches. |
| Current completion | NO CHANGE. |

## 13. Dashboard V2 operational deployment

| Field | Result |
|---|---|
| Ubuntu source path | `dashboard-green-493692d`, `private-dashboard`, `deploy-5001.sh`, `activate-after-review.sh` |
| Existing Git equivalent | Recovered (wrappers included); the release commit is in branch ancestry. |
| Classification | DEPLOYMENT-ONLY |
| Required integration | None in source. Port 5002 stays retired. |
| Source dependency | None. |
| Regression risk | Activating only one of frontend and binary would mismatch the API. |
| Preservation requirement | Coordinated activation, rollback, authentication, LAN and Tailscale access. |
| Verification scenario | Activation and rollback move together. |
| Current completion | NO CHANGE. |

## 14. LLM preparation

| Field | Result |
|---|---|
| Ubuntu source path | `ollama-benchmark-prep`, `ollama-trial-1231`, `brain-prep-402e711`, `brain-check-*` |
| Existing Git equivalent | Recovered as reference; the repository's reasoning boundary is unchanged. |
| Classification | DEPLOYMENT-ONLY |
| Required integration | None; inference stays disabled, deterministic fallback remains. |
| Source dependency | None. |
| Regression risk | Enabling inference without independent verification. |
| Preservation requirement | Provider boundary and fallback preserved. |
| Verification scenario | With inference off every reasoning call is deterministic. |
| Current completion | NO CHANGE. |

## 15. Automatic paper-promotion preparation

| Field | Result |
|---|---|
| Ubuntu source path | `correction-shadow-f43e4ce/paper-ready/` (authorize, readiness, release, rollback_only, paired_paper, paper_tick, rehearse, check) |
| Existing Git equivalent | No Git equivalent. Read: `authorize.py` is a manual cutover that requires `--approve-fusion-paper-only`, a clean Track A and a reviewed manifest; the directory is documented as inactive preparation. |
| Classification | MISSING as source; INACTIVE |
| Required integration | No competing controller was created. Its receiver and gate interfaces should be reviewed against `fusion-lab/receiver.py` and `promotion-lab/gate.py` before any future activation. |
| Source dependency | None. |
| Regression risk | A second controller could double-authorise. |
| Preservation requirement | All automatic promotion stays disabled. |
| Verification scenario | An authorisation is refused while the mode is OBSERVE_ONLY. |
| Current completion | SOURCE PRESENT FOR REFERENCE; interfaces not yet reviewed. |


## Addendum: manifest update to `62d0b94` (378 mapped paths, 305 unique source files)

The new manifest was compared with the one used for the first pass, by path and hash. **14 paths were added; no existing path changed its hash, and `GIT_MATCHES.tsv` is unchanged.** Every conclusion above therefore stands.

All 14 additions are deployment and connectivity tooling, not application source:
- `dashboard-green-493692d/` `fallback`, `route`, `run`, `start`, `switch`, `lanv2/{main.go,start.sh,tunnel.go,tunnel.sh}`: the blue/green routing and LAN/tunnel helpers for the port 5001 dashboard. `switch` refuses to activate unless the original service PID is unchanged, routes green, probes, and routes back to blue on any failure. This is the coordinated activation and automatic rollback that must be preserved.
- `dashboard-stage-v2/6630600/{audit.go,verify.py}`: a staging audit (calls twelve research sections through `research.NewService`) and an artefact check that the rollback binary and `web/dist` match what is installed.
- `private-dashboard/{client,connect,start}`: private connectivity scripts.

Compatibility check by reading: the twelve section methods `audit.go` calls (`CampaignSection`, `DecisionEvaluationSection`, `EconomicsSection`, `ExecutionSection`, `FusionSection`, `LeverageSection`, `PromotionSection`, `RegimeSection`, `RehabilitationSection`, `ReplaySection`, `RiskSection`, `WeightingSection`) all exist in `internal/research` in this branch. The closed-loop additions are extra keys inside existing publications, so that audit's section list is not affected.

| Field | Result |
|---|---|
| Classification | DEPLOYMENT-ONLY |
| Required integration | None in source. Do not replace the active wrappers with generic templates. |
| Source dependency | None further. |
| Regression risk | Activating the frontend and binary separately, or skipping the PID check and the automatic return to blue. |
| Preservation requirement | Coordinated activation, automatic rollback, port 5002 stays retired, authentication, LAN and Tailscale access. Do not infer the deployed version from a checkout's HEAD. |
| Current completion | COMPARED BY READING; no code change. |
