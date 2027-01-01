# Acceptance matrix — JEV Central Brain V3 release candidate

Branch `release/jev-central-brain-v3`. Local only. Nothing here was run against Ubuntu, a production database or a real model.

**Read this first.** Every "tested" below means *exercised by automated tests on synthetic or fixture data*. No row is verified on real evidence. A test that calls a function directly is marked as such and is not counted as end-to-end.

Status vocabulary: `COMPLETE_AND_TESTED` · `INTEGRATED_AWAITING_REAL_EVIDENCE` · `IMPLEMENTED_BUT_DISABLED` · `PARTIALLY_IMPLEMENTED` · `BLOCKED` · `NOT_IMPLEMENTED`.
"Entry point" says whether the test goes through the scheduled/normal path (`E2E`) or calls the component directly (`UNIT`).

## The 35 scenarios

| # | Scenario | Status | Entry | Evidence (file) | Limitation |
|---:|---|---|---|---|---|
| 1 | Profitable trade investigated | COMPLETE_AND_TESTED | UNIT + publisher | `fusion-lab/tests/test_brain_investigation.py` (decision quality × outcome, every cell) | Learning is off by default; synthetic |
| 2 | Losing trade investigated | COMPLETE_AND_TESTED | UNIT + publisher | same | same |
| 3 | Rejected profitable opportunity investigated | COMPLETE_AND_TESTED | UNIT | `test_brain_investigation.py` (`REJECTED_SUBSEQUENTLY_PROFITABLE`, structured investigation) | Needs a reliable comparator; hindsight optimum is never computed |
| 4 | Rejected losing opportunity investigated | COMPLETE_AND_TESTED | UNIT | same (`REJECTED_SUBSEQUENTLY_UNPROFITABLE`) | same |
| 5 | Zero executed trades, learning continues | COMPLETE_AND_TESTED | UNIT | `test_brain_investigation.py::test_the_matrix_counts_with_zero_executed_trades…`; `promotion-lab/tests/test_screen_causes.py` | Screening never satisfies the 40-trade requirement |
| 6 | Specialist repeatedly fails → rehabilitation receives feedback | **PARTIALLY_IMPLEMENTED** | **E2E** for failed-correction feedback | `rehabilitation-lab/tests/test_specialist_feedback.py::ThroughTheEngine` | Feedback from *failed corrections* reaches rehabilitation. Per-specialist forecast accountability (`brain_specialists`) does **not** feed rehabilitation |
| 7 | Specialist improves, independent evaluation records it | PARTIALLY_IMPLEMENTED | existing lifecycle | `rehabilitation-lab/tests/test_lifecycle.py` | Not re-verified against feedback-driven cycles in this phase |
| 8 | Specialist harms consensus, harm detected | PARTIALLY_IMPLEMENTED | UNIT | `test_brain_investigation.py::test_misleading_consensus_is_found…` | Detects misleading consensus; matched ablation (incremental contribution) is not implemented |
| 9 | All specialists biased one way | COMPLETE_AND_TESTED | UNIT | `test_brain_investigation.py::test_a_systematically_biased_specialist_is_found…`; `promotion-lab/promotionlab/evolution/directional.py` | Not run on the scheduled path here |
| 10 | Baseline selection differs from raw predictions | INTEGRATED_AWAITING_REAL_EVIDENCE | UNIT | `replay-lab/tests/test_variants.py` (seven forecast configurations) | Real per-model probabilities are Codex-verified to exist; a full comparison on them has not been run |
| 11 | Correction changes a non-binding parameter | COMPLETE_AND_TESTED | UNIT | `promotion-lab/tests/test_screen_causes.py` | Regression case only; no production data used |
| 12 | Correction changes behaviour but loses money; failure remembered | COMPLETE_AND_TESTED | UNIT | `test_screen_causes.py` (knowledge), `test_sync.py` | Financial loss is on fixtures |
| 13 | Equivalent correction proposed again, refused | COMPLETE_AND_TESTED | UNIT | `rehabilitation-lab/tests/test_correction_evolution.py` (deduplication vs reconsideration) | — |
| 14 | Materially different alternative tested | COMPLETE_AND_TESTED | UNIT | same (follow-ups) | — |
| 15 | New independent evidence reconsiders a closed question | COMPLETE_AND_TESTED | **E2E** through `questions.run` | `promotion-lab/tests/test_reconsideration.py` | Reopening returns the question to investigation. Re-planning then relies on the existing follow-up planner; that second hop is not exercised here |
| 16 | BTC improves while ETH deteriorates | COMPLETE_AND_TESTED | **E2E** through `improvement.summarize` | `promotion-lab/tests/test_harm.py` | Covers the adaptive-learning (Brier) path. **Not** wired into the Fusion financial comparison |
| 17 | Calibration improves but profit falls → financial improvement refused | PARTIALLY_IMPLEMENTED | UNIT | `test_harm.py::Wired` (`promotion_eligible` stays false); `knowledge.report` (`counts_as_trading_improvement` constant false) | No single test where Brier rises and net P&L falls |
| 18 | Duplicated evidence does not inflate counts | COMPLETE_AND_TESTED | UNIT | `promotion-lab/tests/test_evidence_integrity.py`; `test_brain_investigation.py` (copied block detected) | — |
| 19 | Conflicting evidence quarantined | COMPLETE_AND_TESTED | UNIT | `promotion-lab/tests/test_sync.py` | — |
| 20 | Incomplete evidence stays unresolved | COMPLETE_AND_TESTED | UNIT | `test_brain_investigation.py::test_unjudgeable_cases_are_recovery_cases…` | — |
| 21 | Simulation crosses a weekly boundary | COMPLETE_AND_TESTED | UNIT | `replay-lab/tests/test_stateful.py` | — |
| 22 | Research job crashes, resumes without duplicates | COMPLETE_AND_TESTED | UNIT | `fusion-lab/tests/test_reasoning.py` (interrupted attempt stays counted); rehabilitation `Engine._recover` | Not a process-kill test |
| 23 | LLM unavailable, deterministic learning continues | COMPLETE_AND_TESTED | UNIT | `fusion-lab/tests/test_reasoning_accountability.py`; `test_brain_investigation.py::test_learning_and_investigation_import_no_reasoning_module` | — |
| 24 | One LLM times out, safe fallback | COMPLETE_AND_TESTED | UNIT | `test_reasoning_accountability.py::test_a_model_that_fails_is_not_counted` | Fake providers only |
| 25 | Resource admission fails, inference deferred | COMPLETE_AND_TESTED | UNIT | `test_reasoning.py`; `test_reasoning_accountability.py::test_resource_pressure_is_a_deferral_not_a_result` | Host pressure is simulated; server memory is not measured |
| 26 | LLM fabricates evidence, output rejected | COMPLETE_AND_TESTED | UNIT | `test_reasoning.py` | — |
| 27 | LLM suggests prohibited behaviour, rejected | COMPLETE_AND_TESTED | UNIT | `test_reasoning.py` (forbidden fields) | Not a guarantee against every injection form |
| 28 | Related LLMs agree, not independent proof | COMPLETE_AND_TESTED | UNIT | `test_reasoning.py`; `test_reasoning_accountability.py` (`independent_families`) | — |
| 29 | Skill with insufficient evidence | COMPLETE_AND_TESTED | UNIT | `fusion-lab/tests/test_brain_skills.py` | Skills are not consumed by Fusion decisions |
| 30 | Historical skill needs prospective validation | COMPLETE_AND_TESTED | UNIT | `test_brain_skills.py`; `fusion-lab/SKILL_EVIDENCE_ELIGIBILITY.md` | — |
| 31 | Shadow challenger supported, gates intact | COMPLETE_AND_TESTED | UNIT | `promotion-lab/tests/test_e2e.py`; `fusion-lab/tests/test_e2e_correction.py` | — |
| 32 | Activated test policy deteriorates, rollback path exercised | COMPLETE_AND_TESTED | UNIT | `promotion-lab/tests/test_e2e.py`, `fusion-lab/tests/test_learning.py` | Isolated synthetic environment; gates unchanged |
| 33 | Dashboard publication missing → accurate unavailable state | COMPLETE_AND_TESTED | UNIT (Go + jsdom) | `internal/research/fusion_test.go::TestFusionBrainSections…`; `web/src/research-lab/__tests__/pages-central-brain.test.js` | jsdom, not a real browser |
| 34 | New release fails verification → coordinated rollback | BLOCKED | — | V2 tooling exists (`deploy/`) | Not rehearsed for this candidate; needs Codex on a real host |
| 35 | All optional features disabled → behaviour unchanged | PARTIALLY_IMPLEMENTED | UNIT | `test_specialist_feedback.py::test_disabled_by_default…`; brain learning and reasoning default off | No whole-system byte-identical decision comparison with every new path disabled |

## The 30 final questions

| # | Question | Answer | Status |
|---:|---|---|---|
| 1 | Can Fusion make autonomous paper decisions? | Yes (existing, untouched) | COMPLETE_AND_TESTED |
| 2 | Can Fusion disagree with every specialist? | No. The fused probability is a convex combination of its members, so it cannot oppose a unanimous set (`fusion-lab/REASONING_LAYER.md`, "Independent directional judgment": not built) | NOT_IMPLEMENTED |
| 3 | Learn without executing a trade? | Yes, deterministically (abstention learning, zero-trade screening) | COMPLETE_AND_TESTED |
| 4 | Investigate profitable trades? | Yes | COMPLETE_AND_TESTED |
| 5 | Investigate losing trades? | Yes | COMPLETE_AND_TESTED |
| 6 | Investigate rejected trades? | Yes | COMPLETE_AND_TESTED |
| 7 | Can specialists independently improve? | Through the existing rehabilitation lifecycle; not re-verified here | PARTIALLY_IMPLEMENTED |
| 8 | Does specialist feedback reach rehabilitation? | Failed-correction feedback: yes, behind an operator switch. Forecast-accountability feedback: no | PARTIALLY_IMPLEMENTED |
| 9 | Discover weaknesses nobody specified? | `test_brain_acceptance.py` does this on synthetic data; never on real evidence | INTEGRATED_AWAITING_REAL_EVIDENCE |
| 10 | Distinguish poor decisions from bad luck? | Yes, as separate dimensions | COMPLETE_AND_TESTED |
| 11 | Identify why a correction failed? | Yes (`causes.py`, multiple independent causes) | COMPLETE_AND_TESTED |
| 12 | Test a materially different correction automatically? | Existing follow-up planner; reopening triggers it only indirectly | PARTIALLY_IMPLEMENTED |
| 13 | Reconsider a stopped investigation on new evidence? | Yes, gated and bounded | COMPLETE_AND_TESTED |
| 14 | Prevent duplicate evidence inflating confidence? | Yes | COMPLETE_AND_TESTED |
| 15 | Identify corrections that harm another asset? | Yes on the adaptive-learning path; not on the Fusion financial path | PARTIALLY_IMPLEMENTED |
| 16 | Determine whether a specialist actually contributes? | Forecast-level accounting only; no matched ablation | PARTIALLY_IMPLEMENTED |
| 17 | Preserve knowledge when a model is replaced? | Knowledge and skills are stored by JEV, not by a model; model identity includes the digest | COMPLETE_AND_TESTED |
| 18 | Operate without an LLM? | Yes | COMPLETE_AND_TESTED |
| 19 | Safely use one, two or three LLMs sequentially? | In software, against fake providers | INTEGRATED_AWAITING_REAL_EVIDENCE |
| 20 | Evaluate whether LLM assistance adds value? | Counts reliability; value is `UNAVAILABLE` until downstream outcomes are supplied | PARTIALLY_IMPLEMENTED |
| 21 | Identify when it is deteriorating? | Existing evaluator vocabulary; not extended | PARTIALLY_IMPLEMENTED |
| 22 | Independently verify improvements? | Existing independent evaluator, frozen protocol intact | COMPLETE_AND_TESTED |
| 23 | Retain an unsuccessful result without repeating it? | Yes (failure memory, duplicate refusal) | COMPLETE_AND_TESTED |
| 24 | Dashboard explains the complete lifecycle of a decision? | Partly: learning loop, reasoning and specialist pages exist; a unified per-decision drill-down does not | PARTIALLY_IMPLEMENTED |
| 25 | Dashboard separates activity from improvement? | Yes, stated on the pages and by the six improvement states | COMPLETE_AND_TESTED |
| 26 | Roll back without losing research records? | Additive migrations only; the rollback procedure is documented but not rehearsed for this candidate | BLOCKED |
| 27 | Which capabilities still need a human? | Activation, real-model benchmarking, Ubuntu deployment, every promotion | — |
| 28 | Which are demonstrated only on synthetic evidence? | All of them | — |
| 29 | Which remain unconnected? | See `CODEX_FINAL_HANDOFF.md`, "Disconnected or not built" | — |
| 30 | What prevents demonstrated autonomous improvement today? | No real prospective evidence has accumulated: the protocol needs ≥100 matched decisions over ≥16 weeks and 40 executed trades, and Codex reported calibration evidence at 16 of 80 and abstention evidence at 16 of 30 on the live controller. Historical and synthetic results cannot substitute | — |
