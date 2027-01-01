# Integration traceability (authoritative summary)

The per-connection record (40 connections, source-read design classes) is `web/src/research-lab/closed-loop.js` with the table in `docs/unified-v3/closed-loop-integration/INTEGRATION_TRACEABILITY.md`, including the 13-item outstanding register. Statuses below use the release vocabulary. None is verified by execution.

| Capability | Status | Actual caller |
|---|---|---|
| `identify`, `attribute`, `replacement_lineage` (specialist identity) | IMPLEMENTED_NO_CALLER | none: they need decision-level identity across databases that rehabilitation cannot read |
| `advance` | IMPLEMENTED_AND_CALLED | `feedback.lifecycle_of`, reached from `status()` in the learning document (feedback switch off means no rows) |
| `decision_effect`, `handoff_state` | IMPLEMENTED_AND_CALLED | `publish.handoff` for candidates |
| `consumption_stage`, `route_of` | IMPLEMENTED_AND_CALLED | `knowledge.sync_receipts` and `publish.knowledge` (switch `knowledge_receipts_enabled`, default off) |
| Specialist feedback into rehabilitation | IMPLEMENTED_DISABLED | `engine._hypotheses` behind `specialist_feedback.enabled` |
| Paired replay claims | IMPLEMENTED_DISABLED | `autonomy.run` behind `paired_replay.enabled` |
| Replay-to-shadow transfer | IMPLEMENTED_DISABLED | `autonomy._shadow_request` behind `shadow_transfer.enabled` |
| Leverage research consumption | IMPLEMENTED_DISABLED (research-only) | `intake.leverage` behind `leverage_intake.enabled` |
| Leverage policy challenger | BLOCKED_BY_EXISTING_CONTRACT | no changeable leverage rule in `routing.ROUTES` |
| Economics parameters | BLOCKED_BY_EXISTING_CONTRACT | needs promotion protocol v2; frozen v1 unchanged |
| Failed-correction investigation and reconsideration | REQUIRES_RUNTIME_EVIDENCE | Fusion m008, promotion m008 |
| Replay launcher (parity, run, compare) | IMPLEMENTED_AND_CALLED (by the operator) | `replay-lab/launch.sh` |
| LLM research modes with deterministic fallback | IMPLEMENTED_DISABLED | Central Brain modules; live inference off |
| Cross-asset harm detection | PARTIALLY_IMPLEMENTED | where the existing harm checks already support it |
