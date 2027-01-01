# Known limitations

1. **Nothing was run.** The testing freeze was in force. All new code is compile-checked only (`py_compile`, `node build.mjs`).
2. **Some helpers are still unwired.** `identify`, `attribute`, `advance`, `replacement_lineage`, `decision_effect`, `consumption_stage` and `route_of` have no caller. `handoff_state` (via `publish.handoff`), feedback outcomes, receipts and the leverage adapter are now called from existing scheduled code, all off by default. See INTEGRATION_TRACEABILITY.md.
3. **Feedback lifecycle is only partly stored.** ROUTED / EXCLUDED / EXPIRED, CORROBORATED / NOT_CORROBORATED and CANDIDATE_PROPOSED / NOT_PROPOSED are recorded; the later states are not. Migration m004 is prepared, not executed.
4. FORECAST_PRODUCER, SHADOW_SPECIALIST and SUPPORTING_SPECIALIST roles are named but not resolved by `identify`.
5. The routing outcome of an experiment is not reported back to its question; `fusion-lab/correction.py` does not emit the finer decision-effect classes.
6. Receipts are written from the rehabilitation engine's records for specialist feedback only; stages after USED_IN_RESEARCH get no receipt. Persistence across LLM, specialist or policy replacement is untested.
7. **c16 transfer into Fusion is impossible as designed:** Fusion exposes no changeable leverage rule, so leverage research reaches promotion as research-only findings. c25 (paired replay) is blocked on Ubuntu source; c40 is unbuilt.
8. Feature-flag stages 0-8, the extended observability labels, the promotion capability matrix per candidate type, the LLM mode switch and cross-asset harm safeguards were not implemented in this branch. (Cross-asset harm detection exists from the Central Brain V3 branch.)
9. The design classes describe source, not production. `fusion-lab/publish.py` `contributions.effects` (from the alignment branch) still needs a deliberate port onto the deployed Fusion.
10. The deployed releases (Fusion `abe34a3-pre1`, rehabilitation `1.0.0-ea87b4f90820`, evaluator `493692d-lineage-inbox1`, correction shadow `f43e4ce`) may not contain any capability described here.

11. The replay-to-shadow reading passes the decision-effect class as unknown and the prospective record count as unknown, because neither is stored by the controller.
12. Migration m004 runs automatically when the deployed rehabilitation engine next starts; that is a deployment decision for Codex.
13. The UBUNTU_SOURCE_RECONCILIATION.md classifications come from a repository search, not from a comparison with Ubuntu.
