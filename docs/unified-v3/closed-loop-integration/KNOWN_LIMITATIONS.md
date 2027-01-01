# Known limitations

1. **Nothing was run.** The testing freeze was in force. All new code is compile-checked only (`py_compile`, `node build.mjs`).
2. **The new helpers are unwired.** No run, publication or dashboard reads `identify`, `attribute`, `advance`, `handoff_state`, `decision_effect`, `consumption_stage` or `route_of`. They define contracts; they do not yet close a loop.
3. **Feedback lifecycle is not stored.** Only ROUTED / EXCLUDED / EXPIRED and CORROBORATED / NOT_CORROBORATED exist in tables.
4. FORECAST_PRODUCER, SHADOW_SPECIALIST and SUPPORTING_SPECIALIST roles are named but not resolved by `identify`.
5. The routing outcome of an experiment is not reported back to its question; `fusion-lab/correction.py` does not emit the finer decision-effect classes.
6. No consumer writes knowledge receipts. Persistence across LLM, specialist or policy replacement is untested.
7. **c16 leverage to Fusion, c26 publication and c40 are still unbuilt.** Leverage transfer needs the deployed Fusion as its base.
8. Feature-flag stages 0-8, the extended observability labels, the promotion capability matrix per candidate type, the LLM mode switch and cross-asset harm safeguards were not implemented in this branch. (Cross-asset harm detection exists from the Central Brain V3 branch.)
9. The design classes describe source, not production. `fusion-lab/publish.py` `contributions.effects` (from the alignment branch) still needs a deliberate port onto the deployed Fusion.
10. The deployed releases (Fusion `abe34a3-pre1`, rehabilitation `1.0.0-ea87b4f90820`, evaluator `493692d-lineage-inbox1`, correction shadow `f43e4ce`) may not contain any capability described here.
