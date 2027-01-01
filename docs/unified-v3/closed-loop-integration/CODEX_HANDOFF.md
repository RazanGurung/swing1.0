# Codex handoff: closed-loop integration

Branch `feature/jev-closed-loop-integration`, built from `feature/jev-architecture-alignment` (`a0dae39`). **Local only. Not pushed, merged or deployed. Nothing was run.**

## What this branch actually contains
1. `closed-loop.js`: a design classification of all 40 connections (25 COMPLETE_EXISTING, 3 OBSERVABILITY_ONLY, 2 CONFIGURED_AWAITING_EVIDENCE, 4 IMPLEMENTED_DISABLED, 2 PARTIALLY_CONNECTED, 2 MISSING_CONTRACT, 1 MISSING_CONSUMER, 1 NOT_REQUIRED_BY_DESIGN), shown on each connection in the Live Workflow inspector, and `INTEGRATION_COMPLETION_MATRIX.md` generated from it.
2. Pure, unwired helpers: `rehabilitation-lab/evolution/feedback.py` (identity, attribution, lifecycle), `promotion-lab/.../contract.py` (`decision_effect`, `handoff_state`), `promotion-lab/.../knowledge.py` (`consumption_stage`, `route_of`).
3. Two written, unrun test files and sixteen documents (the 15 requested plus ACCEPTANCE_SCENARIOS).

It does **not** close any learning loop by itself. The helpers define the contracts that a later, flag-guarded caller must use.

## Deployment dependencies
- Nothing needs deploying for the dashboard class display to be harmless; the Python helpers are unreferenced.
- The `contributions.effects` extension in `fusion-lab/publish.py` (alignment branch) must be ported deliberately onto the deployed Fusion.
- Do not assume the deployed releases contain any of this. Preserve `fusion_predecision.py` and `pre/`.

## 30 acceptance questions
The original list of 30 was not preserved verbatim after context compaction, so these are grouped by the assignment's phases. No item is EXISTING_AND_VERIFIED because nothing was run.

| Topic | Classification |
|---|---|
| Connection inventory and classification (phase 1) | IMPLEMENTED_NOT_EXECUTED |
| c31 identity mapping and refusal | IMPLEMENTED_NOT_EXECUTED |
| c31 right-but-ignored attribution | IMPLEMENTED_NOT_EXECUTED |
| c31 lifecycle states in storage | PARTIALLY_IMPLEMENTED |
| c31 works with zero Fusion trades | EXISTING_AWAITING_REAL_EVIDENCE |
| c31 on the deployed rehabilitation | BLOCKED_BY_PRODUCTION_DIFFERENCE |
| Specialist replacement lineage | IMPLEMENTED_NOT_EXECUTED |
| c25 experiment routing to existing capabilities | EXISTING_AND_VERIFIED is **not** claimed; classified PARTIALLY_IMPLEMENTED |
| Decision-effect classes | IMPLEMENTED_NOT_EXECUTED |
| Materially different alternatives | PARTIALLY_IMPLEMENTED (existing autonomy; not re-examined) |
| c26 replay-to-shadow states | IMPLEMENTED_NOT_EXECUTED |
| Historical success never counts as prospective | IMPLEMENTED_NOT_EXECUTED |
| c30 consumption stages | IMPLEMENTED_NOT_EXECUTED |
| c30 consumer receipts written | NOT_IMPLEMENTED |
| Knowledge persistence across replacements | NOT_IMPLEMENTED |
| c16 leverage to Fusion challenger | NOT_IMPLEMENTED |
| Leverage evidence counting and quarantine | NOT_IMPLEMENTED |
| c13 economics consumption | IMPLEMENTED_DISABLED |
| c14 economics to risk | BLOCKED_BY_MISSING_CONTRACT (recommended NOT_REQUIRED_BY_DESIGN; owner to decide) |
| Expected-value gate unchanged | EXISTING_AND_VERIFIED is **not** claimed; unchanged in source |
| Pre-decision timing modules preserved | unchanged in source |
| c12 LLM research modes | NOT_IMPLEMENTED |
| LLM has no authority | EXISTING_AWAITING_REAL_EVIDENCE (no path from the reasoning layer to the decision in source) |
| c27-c29 promotion OBSERVE_ONLY | EXISTING_AWAITING_REAL_EVIDENCE |
| Promotion capability matrix per candidate type | NOT_IMPLEMENTED |
| Cross-asset harm safeguards | PARTIALLY_IMPLEMENTED (from Central Brain V3) |
| Extended observability labels | NOT_IMPLEMENTED |
| Feature-flag stages 0-8 | NOT_IMPLEMENTED |
| 30 scenarios | IMPLEMENTED_NOT_EXECUTED (16 covered by written tests; rest listed) |
| Improvement demonstrated against a frozen baseline | EXISTING_AWAITING_REAL_EVIDENCE |

## Recommended next steps
Release the testing freeze, run the two new test files and the existing suites independently, then decide which helpers to wire first (suggested order: c31 caller, c26 publication, c30 receipts). Ask the owner about c14.

---

## Update after the runtime-wiring pass (supersedes the "unwired" statements above where they conflict)

Pushed: `06d6e75` (the contract layer). Later commits on the same branch are local. **Still nothing was run.**

**Through actual callers, all disabled by default:** c31 outcome recording (`engine._hypotheses`, new migration **m004 `feedback_events`**, prepared not executed, applied automatically by the rehabilitation engine at its next start once deployed); c26 replay-to-shadow reading (`publish.candidates`, read-only); c30 receipts (`controller._evolution`, `pm_meta knowledge_receipts_enabled`, `ev_memory`, no new table); c16 leverage research as research-only findings (`intake.ADAPTERS`, `leverage_intake.enabled`); dashboard return-path section and labels.

**Implemented but disabled:** the three flagged paths above and c31 intake/corroboration (pre-existing).

**Blocked by missing production source:** paired replay (c25), Decision Evaluation legacy inbox, leverage recovery, depth producers, regime initialisation, replay compatibility checks, the candle-correction comparison, the 14 research-infrastructure modules, paper-ready preparation, and a line-by-line check of the Fusion launcher. See `UBUNTU_SOURCE_RECONCILIATION.md`.

**Requiring evidence:** any claim that feedback improved a model, that a candidate reached prospective shadow, or that a finding changed behaviour.

**Remaining disconnected helpers (no caller):** `identify`, `attribute`, `advance`, `replacement_lineage`, `decision_effect`, `consumption_stage`, `route_of`.

**Not implemented:** c16 transfer into a Fusion challenger (Fusion has no changeable leverage rule), sequential LLM modes, flag ladder stages 0-8, economics parameter integration beyond what exists.

**Existing components reused:** rehabilitation `engine.py`, `feedback.py`, migrations; promotion `controller._evolution`, `intake.ADAPTERS`, `publish.py`, `ev_memory`, `routing.ROUTES`; leverage-lab tables (read-only); the dashboard `architecture.js` and Live Workflow.

**Deployment notes for Codex:** `fusion-lab/launch.sh` gained a read-only rule for `runtime/promotion/requests` (compare with the deployed launcher). Preserve `fusion_predecision.py` and `pre/`. The migration m004 test expectations in `test_feedback_migration.py` were updated, not run.

---

## Update after the Ubuntu source recovery (`recovery/ubuntu-source-20270101`, `8d41d25`)

The recovered files were extracted outside the repository and compared with `diff`; `UBUNTU_SOURCE_RECONCILIATION.md` holds the per-item results. **Nothing was run.**

Ported as reviewed, minimal changes: Decision Evaluation `legacy_inbox` (marker-gated), leverage settlement recovery, regime historical reference (presence-gated), replay resolution fixes, the historical calendar exception structure, and a `claim` hook in the correction executor. Not ported: the paired replay workspace itself, the replay operational scripts, depth producers, research queue, paper-ready, capacity and dashboard deployment files.

Things only you can provide or decide:
1. `regime-lab/reference.json` (SHA must equal the one pinned in `warm.py`) and the `MONTH_PRICES` verified OHLC reference, from private storage. Until then both are dormant.
2. Whether the two pinned depth-worker digests in `recovery.py` match the deployed depth worker.
3. Whether the replay operational scripts (`check_live`, `compare_live`, `frozen_check`, `scheduled.sh`) should be reconciled against this branch's `replaylab` API. That needs an API comparison before porting.
4. The rehabilitation release was not in the recovery, so whether the deployed rehabilitation contains `feedback.py` is still unknown.
5. Keep economics OBSERVE_ONLY at deployment; the recovered economics restrictions are a deployment policy and were not ported.
6. The marker `keep-inbox-v1` yields version 1 only; it does not publish both versions.


**Manifest update (`62d0b94`)**: 14 deployment-tooling paths were added and nothing else changed, so the ports and the open items above are unchanged. See the addendum in `UBUNTU_SOURCE_RECONCILIATION.md`.


## Latest assignment: what Codex must verify

Commits after `2dc9008`: `b32b4fa` (calendar loader), `8cd591a` (replay launcher), `77a29d7` (paired claim, shadow transfer, flag stages, capability matrix), `ade6727` (tests written, not run). See the outstanding-item register in INTEGRATION_TRACEABILITY.md. Implementation is complete for items 1-6, 10-13; items 7 and 8 are blocked by design; item 9 reuses existing code. Nothing was executed. Please run the new tests and migration m004 on a copy, supply the private calendar reference, and confirm the hardcoded replay constants.
