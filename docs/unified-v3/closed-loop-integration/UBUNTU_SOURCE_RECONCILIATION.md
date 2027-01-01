# Ubuntu source reconciliation

From Codex's read-only audit. **No item is marked complete.** A production-specific item is complete only after its Ubuntu source has been compared with the repository, and Ubuntu was not accessed from this branch. Git equivalents below come from searching this repository's tracked files and history.

## Source files Codex must supply

- Paired replay: the nine files in item 1 and the launcher redirect.
- Decision Evaluation inbox: the deployed `publish.py` (item 3).
- Leverage recovery: `recovery.py` and the deployed `settlement.py`, `simlib.py`, `launch.sh` (item 4).
- Depth producers: `depth-paper-v1` and `depth-evidence-v1` worker, bridge and launchers (item 5).
- Regime initialisation: `warm.py`, `initialize.py`, `check_reference.py` (item 6).
- Replay compatibility: `check_live.py`, `compare_live.py`, `frozen_check.py` (item 7).
- Candle correction: the deployed `history.py` and its regression test (item 9).
- Original research infrastructure: the 14 modules in item 11.
- Paper-promotion preparation: the sanitised `paper-ready` source (item 15).
- The deployed Fusion launcher, for a line-by-line comparison (item 2).

## 1. Paired Central-Fusion replay and correction investigation

| Field | Requirement |
|---|---|
| Ubuntu source path | ~/correction-shadow-f43e4ce/ and ~/correction-shadow-efe62e8/: dispatch.py, paired_entry.py, paired_v1.py, pair_route.py, sensitivity.py, integrity_adapter.py, leverage_review.py, census_guard.py, extras.py; the active launcher redirects scheduled ticks from the earlier workspace to the newer one |
| Existing Git equivalent | None of the nine files exists anywhere in this repository's tracked files. The nearest GitHub code is the promotion-lab correction executor (`evolution/executor.py`, `autonomy.py`, `replaygate.py`), which is the generic path; it is not the paired implementation. |
| Classification | MISSING |
| Required integration | None in this branch. The existing executor must accept the paired contract once the source is compared; the contract (inputs, outputs, request and result shapes) is not knowable without the source. |
| Source dependency (Codex) | YES. All nine files and the launcher redirect. |
| Regression risk | Rebuilding paired replay independently would produce a second, divergent implementation and could invalidate the operational correction investigation. |
| Preservation requirement | Paired replay keeps running from its own workspace; the launcher redirect is preserved; no GitHub release may replace it. |
| Verification scenario | With the source supplied: the executor can dispatch a paired request and ingest its result without altering the existing paired runs. |
| Current completion | NOT STARTED: blocked by missing source. |

## 2. Fusion launcher permissions

| Field | Requirement |
|---|---|
| Ubuntu source path | Deployed `abe34a3-pre1` launcher: read-only access to promotion/requests |
| Existing Git equivalent | `research/ubuntu/fusion-lab/launch.sh`. It already granted economics; it did not grant promotion/requests. |
| Classification | PARTIAL, now reconciled in source |
| Required integration | Added one Landlock rule: read-only on `runtime/promotion/requests`, only when the directory exists. The economics rule and the pre-decision modules are unchanged. Nothing broader than the request directory is granted. |
| Source dependency (Codex) | Yes, to confirm: Codex should supply the deployed launcher so the two can be compared line by line. |
| Regression risk | Losing promotion-request read access would stop the receiver consuming authorisations; losing economics would stop the economics snapshot. |
| Preservation requirement | Keep Landlock, keep read-only, keep both rules, grant nothing else. |
| Verification scenario | Start the Fusion tick and confirm the receiver can read a request file and cannot write to the directory. |
| Current completion | SOURCE CHANGED (`bash -n` syntax check only). NOT COMPARED with the deployed launcher. |

## 3. Decision Evaluation inbox compatibility

| Field | Requirement |
|---|---|
| Ubuntu source path | decision-evaluation/releases/493692d-lineage-inbox1/publish.py with `legacy_inbox()`; marker configuration/keep-inbox-v1 (present) |
| Existing Git equivalent | `research/ubuntu/decision-evaluation/publish.py` writes `inbox_version=2` only. `legacy_inbox` and `keep-inbox-v1` appear nowhere in the repository history (searched all refs): this is an Ubuntu-only repair. |
| Classification | MISSING (compatibility) |
| Required integration | Port `legacy_inbox()` and the marker check from the deployed release into `publish.py` as an addition, keeping the version-2 inbox and the lineage publication. |
| Source dependency (Codex) | YES. The deployed publish.py of that release. |
| Regression risk | Removing the version-1 inbox before every consumer is reconciled would strand a consumer that still reads it. |
| Preservation requirement | Both inbox versions published while the marker exists; lineage publication untouched. |
| Verification scenario | With the marker present, both inbox shapes appear; with it absent, only version 2. |
| Current completion | NOT STARTED: blocked by missing source. |

## 4. Leverage settlement recovery

| Field | Requirement |
|---|---|
| Ubuntu source path | leverage-lab/current/recovery.py, settlement.py, simlib.py, launch.sh |
| Existing Git equivalent | `leverage-lab/settlement.py`, `simlib.py`, `launch.sh` exist but are the source-branch versions; `recovery.py` does not exist. The Ubuntu versions add supplemental marks, post-exit funding receipts, depth-based recovery, safe feed snapshots and provenance. |
| Classification | PARTIAL (three files differ or are unavailable; one missing) |
| Required integration | Compare and merge the deployed versions; do not overwrite the newer modules wholesale. Read-only access to the mark-recovery and depth-paper-v1 state must be kept in the launcher. |
| Source dependency (Codex) | YES. The deployed four files. |
| Regression risk | Overwriting would drop recovery provenance and could silently convert unrecoverable scenarios to zero; relaxing evidence requirements is forbidden. |
| Preservation requirement | Recovered scenarios carry provenance and classification; unrecoverable ones stay unavailable, never zero. |
| Verification scenario | A scenario with a missing mark is recovered only from the named supplemental source and is labelled as recovered. |
| Current completion | NOT STARTED: blocked by missing source. |

## 5. Depth execution and evidence producers

| Field | Requirement |
|---|---|
| Ubuntu source path | ~/depth-paper-v1/worker.py, launch.sh; ~/depth-evidence-v1/bridge.py, launch.sh |
| Existing Git equivalent | Consumers exist: `promotion-lab/promotionlab/intake.py` `depth_bridge` reads `bridge.sqlite`. The producers are not in the repository (the `bridge.py` in git belongs to central-lab and knowledge-lab). |
| Classification | MISSING (producers); consumer EQUIVALENT |
| Required integration | None until the producer is compared. The existing consumer already counts one opportunity per cohort and never counts scenarios. No depth engine is to be created. |
| Source dependency (Codex) | YES. The four producer files. |
| Regression risk | A reconstruction could change the snapshot shape the promotion intake and leverage evaluation read. |
| Preservation requirement | Depth evidence stays historical and confers no prospective credit; cohorts stay single opportunities. |
| Verification scenario | The bridge snapshot is read by intake and the audit matches the published counts. |
| Current completion | NOT STARTED: blocked by missing source. |

## 6. Historical regime initialisation

| Field | Requirement |
|---|---|
| Ubuntu source path | regime-lab/current/warm.py, initialize.py, check_reference.py, classify.py, engine.py, configuration.py, reference.json |
| Existing Git equivalent | `regime-lab/classify.py`, `engine.py`, `configuration.py` exist (possibly older). `warm.py`, `initialize.py`, `check_reference.py` and `reference.json` are absent. |
| Classification | PARTIAL |
| Required integration | Add the three scripts and the pinned-reference mechanism from the deployed source; keep generated `reference.json` out of source control unless a reproducible-artifact policy allows it. |
| Source dependency (Codex) | YES. The three scripts and the deployed versions of the three shared files; the reference file only if policy permits. |
| Regression risk | A release that re-derives the reference would change every historical classification. |
| Preservation requirement | The pinned reference and the feature-availability controls survive every release. |
| Verification scenario | check_reference confirms the pinned hash before the engine classifies. |
| Current completion | NOT STARTED: blocked by missing source. |

## 7. Replay compatibility

| Field | Requirement |
|---|---|
| Ubuntu source path | replay-lab/current/check_live.py, compare_live.py, frozen_check.py, run.py, scheduled.sh, launch.sh, replaylab/sources.py, replaylab/fusionkit.py |
| Existing Git equivalent | `replay-lab/launch.sh`, `replaylab/sources.py`, `replaylab/fusionkit.py` exist in git; `check_live.py`, `compare_live.py`, `frozen_check.py` are absent; `run.py` and `scheduled.sh` not confirmed. |
| Classification | PARTIAL |
| Required integration | Extend the newer replay with the operational checks: active release discovery through `current`, history-module resolution, live comparison, parity checks, frozen-reference safeguard and guarded scheduled entry points. |
| Source dependency (Codex) | YES. The three absent scripts and the deployed versions of the shared ones. |
| Regression risk | Losing the frozen-reference check would let a replay silently use a changed Fusion. |
| Preservation requirement | All existing parity and frozen safeguards retained. |
| Verification scenario | compare_live reports the historical-to-live difference for a known decision. |
| Current completion | NOT STARTED: blocked by missing source. |

## 8. Historical campaign and reporting

| Field | Requirement |
|---|---|
| Ubuntu source path | ~/historical-campaign-v1/, ~/historical-intelligence-v2/, ~/campaign-export-v2/ |
| Existing Git equivalent | Not in the repository. The correction engine already ingests the campaign outputs read-only as findings (`intake.py replay`). |
| Classification | DEPLOYMENT-ONLY |
| Required integration | Reuse the exporter's publications; do not duplicate campaigns, study data, evidence tables or the exporter. |
| Source dependency (Codex) | Only if a consumer needs the publication's exact shape. |
| Regression risk | Duplicating campaigns would break the sealed-holdout and evidence-class separation. |
| Preservation requirement | Sealed holdouts and evidence classes unchanged. |
| Verification scenario | Findings from the exporter appear with their original evidence class. |
| Current completion | NO WORK NEEDED BEYOND READ-ONLY REUSE; not verified. |

## 9. Historical candle correction (Hyperliquid monthly calendar exception)

| Field | Requirement |
|---|---|
| Ubuntu source path | ~/jev-lab/history/history.py |
| Existing Git equivalent | `research/ubuntu/jev-lab/history/history.py` exists. Whether it contains the monthly calendar exception handling is NOT established: no comparison with the deployed file was possible. |
| Classification | UNKNOWN (must be compared) |
| Required integration | Compare the exact function; port the exception handling and its regression test if absent. Never synthesise, shift or duplicate canonical candles. |
| Source dependency (Codex) | YES. The deployed history.py and its regression test. |
| Regression risk | Losing it would misplace candles around a calendar boundary. |
| Preservation requirement | Canonical candles are never created, moved or duplicated. |
| Verification scenario | A month-boundary fixture yields the same canonical candles as the deployed file. |
| Current completion | NOT STARTED: not compared. |

## 10. Database safety changes

| Field | Requirement |
|---|---|
| Ubuntu source path | Ubuntu economics and promotion readers |
| Existing Git equivalent | Equivalent portions exist in git: economics `safe_source()` (`economicslab/adapters.py`) and promotion `open_db(readonly, max_snapshot_bytes)` with `snapshot_limit` 32 MiB default and 128 MiB for leverage.db (asserted in `test_sync.py`). |
| Classification | PARTIALLY EQUIVALENT (not compared exactly) |
| Required integration | Compare the deployed implementations with these before porting anything. Preserve newer features and existing migrations; do not overwrite whole modules. |
| Source dependency (Codex) | YES, for an exact comparison. |
| Regression risk | An older reader overwriting the newer one would drop later safeguards. |
| Preservation requirement | Read-only fallback, bounded snapshots and the leverage-specific limit retained. |
| Verification scenario | Opening an oversized database read-only is refused; leverage.db is allowed its larger bound. |
| Current completion | NOT COMPARED. |

## 11. Original research infrastructure

| Field | Requirement |
|---|---|
| Ubuntu source path | ~/jev-lab/research/{agents,benchmarks,memory,orchestration,ingestion,experiments,quant}: adaptive_investigator.py, scientific_critic_v1.py, experiment_planner_v1.py, research_feedback.py, register_followups_v1.py, measure_outcomes_v1.py, worker_v1.py, retrieve.py, publish_dashboard.py, publish_registry_v1.py, reasoning_v1.py, structured_v1.py, evidence_v1.py, knowledge_v1.py |
| Existing Git equivalent | None of these 14 files is in the repository. |
| Classification | MISSING |
| Required integration | Before adding any equivalent investigation or feedback function, read these. Decide reuse versus overlap with promotion-lab autonomy, Decision Evaluation questions and the brain bridge. |
| Source dependency (Codex) | YES. All 14, at least `adaptive_investigator`, `experiment_planner_v1`, `research_feedback`, `register_followups_v1`, `measure_outcomes_v1` first. |
| Regression risk | Building a second investigator would duplicate and could contradict an existing one. |
| Preservation requirement | No capability is assumed absent because it is not in Git. |
| Verification scenario | A reuse table mapping each to the planned function. |
| Current completion | NOT STARTED. No equivalent functionality was added in this branch that depends on their absence. |

## 12. Shared capacity protection

| Field | Requirement |
|---|---|
| Ubuntu source path | ~/jev-capacity/guard, budget.conf, jevlabs.slice |
| Existing Git equivalent | `fusion-lab/launch.sh` already runs under `--slice=jevlabs.slice` and the other launchers follow the same pattern. The guard, budget and slice files are not in the repository. |
| Classification | DEPLOYMENT-ONLY |
| Required integration | Nothing to change. Any deployment tooling must keep admission, locking, quotas, job separation, deferral, reboot persistence and sandbox restrictions. |
| Source dependency (Codex) | Templates only, if Codex wants them in git. |
| Regression risk | Generic unguarded units would bypass the resource budget. |
| Preservation requirement | Every service stays inside jevlabs.slice. |
| Verification scenario | A unit's effective slice and quota match the deployed ones. |
| Current completion | NO CHANGE MADE. |

## 13. Dashboard V2 operational deployment

| Field | Requirement |
|---|---|
| Ubuntu source path | Release 493692d on port 5001; deploy-5001.sh; activate-after-review.sh |
| Existing Git equivalent | The release commit is in this branch's ancestry; the two wrappers are not in the repository. |
| Classification | DEPLOYMENT-ONLY |
| Required integration | None in source. Port 5002 remains retired; coordinated frontend and binary activation, rollback, authentication, LAN and Tailscale access are deployment concerns. |
| Source dependency (Codex) | The wrappers, if they are to be versioned. |
| Regression risk | Activating only the frontend or only the binary would mismatch the API. |
| Preservation requirement | Do not infer the deployed version from the original checkout's HEAD. |
| Verification scenario | Activation switches both artefacts and rolls back together. |
| Current completion | NO CHANGE MADE. |

## 14. LLM preparation

| Field | Requirement |
|---|---|
| Ubuntu source path | Isolated provider and resource-protection workspaces prepared by Codex |
| Existing Git equivalent | Not in the repository; the reasoning provider boundary in fusion-lab (`reasoning_*.py`) is unchanged. |
| Classification | DEPLOYMENT-ONLY |
| Required integration | Keep the provider boundary and the deterministic fallback. No inference service or guard was created. |
| Source dependency (Codex) | The input/output contract Codex attaches to, if not already supplied. |
| Regression risk | Enabling inference without independent verification. |
| Preservation requirement | Inference stays disabled; deterministic fallback stays the default. |
| Verification scenario | With inference off, every reasoning call returns the deterministic result. |
| Current completion | NO CHANGE MADE. |

## 15. Automatic paper-promotion preparation

| Field | Requirement |
|---|---|
| Ubuntu source path | ~/correction-shadow-f43e4ce/paper-ready/ (authorisation, paired paper research, readiness, rollback tooling) |
| Existing Git equivalent | Not in the repository. The GitHub promotion controller (`promotion-lab`) stays OBSERVE_ONLY and is the only controller. |
| Classification | MISSING |
| Required integration | No competing controller. When Codex supplies the sanitised source, review its interfaces against the existing receiver and gate. |
| Source dependency (Codex) | YES. The sanitised paper-ready source. |
| Regression risk | A second controller could double-authorise a promotion. |
| Preservation requirement | All automatic promotion stays disabled. |
| Verification scenario | An authorisation request is refused while the mode is OBSERVE_ONLY. |
| Current completion | NOT STARTED: blocked by missing source. |

## Source-management note

The working production implementation is split between GitHub and Ubuntu. A sanitised recovery package (source and deployment templates only; no databases, credentials, research evidence or runtime artefacts) would let these items be compared locally. This branch did not create one and did not contact Ubuntu.
