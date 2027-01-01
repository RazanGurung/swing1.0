# PROJECT REQUIREMENTS (persistent; survives conversation compaction)

Branch `feature/jev-closed-loop-integration` (worktree `C:\Users\razan\Desktop\jev-closed-loop-integration`). Owner: the project owner. Codex: project manager, independent verifier, handles ALL Ubuntu work. Claude: local development only.

## Objective
Complete the **return path of learning**: an observation leads to an investigation, a correction, an independent experiment, a validated finding and eventually an improvement in future behaviour. Connect EXISTING components through EXISTING scheduled workflows. **A helper without an existing caller is incomplete. Documentation is not integration.**

## Hard constraints (standing)
- No deploy, no merge to master/main, no push without explicit approval each time. Do not contact or modify Ubuntu.
- **Testing freeze until the owner releases it:** do not run test suites, benchmarks, experiments, campaigns, simulations, LLM benchmarks, production jobs, migrations or deployment rehearsals. Allowed: read source, write code, write tests/fixtures, prepare (not execute) migrations, `py_compile`, `node build.mjs`, scratchpad render smokes.
- All new behaviour disabled by default, behind operator flag files. Never report new code as verified.
- Paper only. 20x leverage ceiling. Evidence floors: 100 matched opportunities, 16 weeks, 40 executed trades, 80 calibration observations, 30 abstention observations. Sealed holdout, Track A isolation, rehabilitation cooldowns. Unavailable data is never zero.
- Do NOT create a new engine, correction/learning/evaluation engine, scheduler, simulator, collector, portfolio, database, dashboard, `*-lab` directory or parallel knowledge system. Extend existing components.
- Preserve Ubuntu-specific work listed in UBUNTU_SOURCE_RECONCILIATION.md. Do not recreate it without its source.
- Production releases: Fusion `abe34a3-pre1`, rehabilitation `1.0.0-ea87b4f90820`, decision evaluator `493692d-lineage-inbox1`, correction shadow `f43e4ce`. Do not assume source-branch capabilities exist there.
- Keep the user's email private; never read credentials; never force-push; stop only processes I started. Commit trailer `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Requirements (from the owner's assignments)
1. Persistent requirements file and progress checklist (this file).
2. For every helper: producer, consumer, scheduled entry point, actual caller, contract, persistent evidence of consumption, failure/recovery, dashboard publication, feature flag.
3. **c31** feedback: generated automatically, reaches the intended specialist, consumed through the normal rehabilitation entry point, disposition recorded, may generate an eligible investigation, respects cooldown and duplicate-evidence rules, status published to the dashboard. Additive migrations prepared, not run.
4. **c25/c26** correction to shadow: research question, candidate, behavioural screen, historical experiment, independent assessment, shadow request, consumer acceptance, prospective observations, independent evaluation. Preserve Ubuntu paired replay; document source dependency.
5. **c30** knowledge receipts via existing stores: delivered, read, accepted/rejected, used in research, applied to challenger, behavioural effect, independently measured improvement. No duplicate processing. Research knowledge is not active trading knowledge.
6. **c16** leverage to Fusion challenger: never apply raw outcomes; reliable evidence, independent opportunity counts, existing validation gates, supported parameters, shadow challenger, risk limits, 20x max, explicit receipts, off by default.
7. Also: economics parameter integration, optional sequential LLM modes with deterministic fallback, flag activation stages 0-8, promotion capability matrix, cross-asset harm, missing consumer acknowledgements, dashboard labels, automatic reconsideration of failed corrections, recovery and idempotency.
8. `UBUNTU_SOURCE_RECONCILIATION.md` for the 15 Codex items (fields: Ubuntu path, Git equivalent, classification, integration, source dependency, regression risk, preservation requirement, verification scenario, completion). Not complete until the source has been compared.
9. Code-level traceability matrix: capability, producer, consumer, actual caller, scheduled entry point, persistent result, dashboard publication, status (`INTEGRATION_TRACEABILITY.md`).
10. Final report: connections through actual callers; implemented but disabled; blocked by missing production source; needing evidence; remaining disconnected helpers; components reused; outstanding verification.

## Progress checklist
- [x] Push three branches (verified remote hashes 06d6e75, a0dae39, da004b7)
- [x] Design classification of 40 connections; matrix; pure helpers (`06d6e75`)
- [x] This file, traceability matrix (INTEGRATION_TRACEABILITY.md), Ubuntu reconciliation document (UBUNTU_SOURCE_RECONCILIATION.md)
- [x] c31 outcome wiring into rehabilitation (flagged; migration m004 prepared, not executed)
- [x] c26 handoff reading wired into the candidate publication (effect classification and record count unknown)
- [x] c30 receipts via existing `ev_memory` store, wired into the controller tick (flagged off)
- [x] c16 leverage research as research-only findings (flagged off); transfer into Fusion BLOCKED (no receiver)
- [x] Fusion launcher: read-only promotion/requests rule added (not compared with deployed)
- [x] Dashboard: return-path section and observability labels
- [x] c25 paired replay: source compared; `claim` hook added; paired workspace not ported (it stays on Ubuntu)
- [ ] LLM sequential modes, flag stages 0-8, economics parameter integration: NOT IMPLEMENTED
- [ ] Caller for identify / attribute / decision_effect / consumption_stage: NOT IMPLEMENTED
- [ ] Verification: blocked by the testing freeze
