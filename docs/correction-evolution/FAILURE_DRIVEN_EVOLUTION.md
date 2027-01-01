# Failure-driven evolution (audit findings B, C, D, E, G, H)

## Rehabilitation (findings A–E)

* **A.** Six failed corrections remain valid and preserved. Failure analyses are written once, from stored screen / walk-forward / prospective evidence.
* **B. Deduplication versus reconsideration.** The old filter dropped any configuration whose hash had run before and ran before the memory consult, so no weakness could ever be revisited. Now only an *active* or already-*successful* identical configuration is a hard duplicate; everything else goes to memory, which decides on evidence (growth x1.5 and +120 labels, or 90 days, or a changed comparable regime context, or a new approved intervention). The comparison uses the recorded labeled total, not the selection-slice count.
* **C. Candidate exhaustion.** Failure classes are distinct: `SCIENTIFIC_FAILURE`, `INSUFFICIENT_EVIDENCE`, `NO_NEW_INFORMATION`, `NO_ALLOWED_INTERVENTION`, `DATA_QUALITY_FAILURE`, `INFRASTRUCTURE_FAILURE`, `RESOURCE_DEFERRED`. Only a scientific failure counts toward the repeated-failure pause. Follow-ups are bounded (depth 2, two per cycle) and stop when the effect is economically insignificant (|gain| < 1e-4): the BTC ridge case (+0.000031) correctly stops instead of being forced.
* **D. Failure memory.** `memory_context`, `failure_analyses`, `experiment_registry` (hypothesis key, config hash, epoch), `followup_links`, `research_pauses` with a measurable reconsideration condition. All append-only.
* **E. Regime context.** Recorded at creation. The local vocabulary (`rehab-local-v1`) and the Market Regime engine's (`mri-v1`) are never mapped onto each other; contexts in different vocabularies compare as `NOT_COMPARABLE`.

## Fusion (findings G, H)

* **G. Causal decision-path analysis.** For a recorded NO_TRADE the stored stage data names every independent blocker. A change is classified `NO_DECISION_EFFECT`, `PARTIAL_DECISION_EFFECT`, `DECISION_EFFECT_CONFIRMED`, `DOWNSTREAM_CONSTRAINT_UNKNOWN` or `INSUFFICIENT_REPLAY_EVIDENCE`. Missing inputs are reported, never guessed. The three audited opportunities: PARTIAL, because expected value stayed negative.
* **H. Universe screening.** The change is replayed over the whole eligible set of the primary portfolio. Added exposure is valued only by settled shared-simulator results (`NO_TRADE_ALT`); removed exposure by the executed result forgone; unresolved items are counted and disclosed. No recorded PnL is proportionally scaled. The screen does not model concurrent positions or margin; the prospective shadow portfolio is the only evidence that can confirm a change.
* **Learning v2** (`fusion-learning-v2`, v1 retained). Judges by return on committed margin; separates `MISSED_NEGATIVE_EV` (the abstention was correct ex ante) from `MISSED_THRESHOLD_CONSTRAINED`; reviews profitable trades for near-liquidation and give-back. Routes each pattern to an owner without implying a fix.

## Decision Evaluation

`root_cause_analyses`: competing explanations (threshold too strict, abstention correct ex ante, cost estimate too high, favourable market coincidence) with supporting and contradicting counts and the test that would separate them. A leading explanation is named only when the stored evidence separates it; otherwise `UNRESOLVED`. Explanations that need evidence not stored (regime labels on rejected opportunities) are marked `NOT_TESTABLE_WITH_STORED_EVIDENCE`.
