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
