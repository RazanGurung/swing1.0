# Integration traceability (code level)

A capability is **integrated** only when something that already runs calls it. Every row is from reading source; **nothing was run**. "Flag" is the switch that keeps new behaviour off.

| Capability | Producer | Consumer | Actual caller | Scheduled entry point | Persistent result | Dashboard publication | Flag | Status |
|---|---|---|---|---|---|---|---|---|
| c31 feedback intake | `promotionlab/evolution/knowledge.py` `record` (SPECIALIST_FEEDBACK) | `rehabilitation-lab/evolution/feedback.py` `intake` | `rehabilitation-lab/engine.py` assess step | rehabilitation engine timer | `feedback_intake` (m003) | `learning.json` `specialist_feedback`; Correction Flow "Closed-loop return path" | `configuration/specialist_feedback.enabled` | CALLED, DISABLED (pre-existing) |
| c31 corroboration of a model's own diagnosis | same | `feedback.prioritise` | `engine.py` `_hypotheses` | same | `feedback_consumption` (m003) | same | same | CALLED, DISABLED (pre-existing) |
| c31 outcome (candidate proposed or not, with reason) | `feedback.record_outcome` | dashboard, audit | `engine.py` `_hypotheses`, after the plan is known | same | `feedback_events` (**m004, new**) | same | same | CALLED, DISABLED (new) |
| Specialist identity (`identify`), attribution (`attribute`), lifecycle (`advance`), replacement (`replacement_lineage`) | `feedback.py` | none | **none** | none | none | none | none | DISCONNECTED HELPER |
| c26 replay-to-shadow reading | `contract.handoff_state` | dashboard | `promotionlab/publish.py` `handoff` from `candidates()` | promotion controller publish | none (derived each publish) | `candidates.json` per candidate; Correction Flow return path | none; read-only | CALLED (derived; effect classification and record count are passed as unknown) |
| Decision-effect classes (`decision_effect`) | `contract.py` | none | **none** (publish passes only a behavioural no-effect failure or unresolved) | none | none | none | none | DISCONNECTED HELPER |
| c30 knowledge receipts | `knowledge.sync_receipts` reading rehabilitation's own intake, consumption and event rows read-only | dashboard | `controller.py` `_evolution` | promotion controller tick | `ev_memory` rows (`KNOWLEDGE_RECEIPT`); no new table | `knowledge.json` `receipts`; return path | `pm_meta knowledge_receipts_enabled = 1` | CALLED, DISABLED (new). Stages after USED_IN_RESEARCH get no receipt because no record proves them |
| Receipt chain reading (`consumption_stage`), routing (`route_of`) | `knowledge.py` | none | **none** | none | none | none | none | DISCONNECTED HELPER |
| c16 leverage research as findings | `leverage-lab` `leverage_evaluations`, `leverage_learning_examples` | promotion intake | `intake.py` `gather` via `ADAPTERS` | promotion controller intake | `pm_findings` | promotion `knowledge` producers | `promotion-lab/state/leverage_intake.enabled` | CALLED, DISABLED (new). **Research only**: `LEVERAGE_SELECTION` has no Fusion receiver, so no candidate and no leverage rule changes |
| c16 leverage transfer into a Fusion shadow challenger | none | none | none | none | none | none | none | BLOCKED: Fusion exposes no changeable leverage rule (`routing.ROUTES`), so there is nothing to receive |
| Design class and observability label on each connection | `closed-loop.js` | Live Workflow inspector | `pages-workflow.js` `inspector` | browser | none | Live Workflow | none | CALLED |
| Fusion launcher: read-only promotion/requests rule | `fusion-lab/launch.sh` | receiver | systemd units | Fusion ticks | none | none | directory must exist | SOURCE CHANGED; not compared with the deployed launcher |
| c25 paired replay | Ubuntu `correction-shadow-*` | existing executor | none in this repository | Ubuntu launcher | Ubuntu | Ubuntu | - | BLOCKED: source not supplied |
| c12 LLM research modes | - | - | - | - | - | - | - | NOT IMPLEMENTED |
| c13 economics to Fusion | `economics-lab` | `fusion-lab/pipeline.py` | pipeline | Fusion tick | economics integration record | economics integration | `is_economics_params` default off | PRE-EXISTING, DISABLED; unchanged |
| Promotion capability matrix | `routing.ROUTES` | promotion controller, dashboard | `publish.candidates` (`supported_types`, `unsupported_types`) | promotion publish | none | `candidates.json` | - | PRE-EXISTING; not extended |
| Cross-asset harm | `promotionlab/evolution/harm.py` (Central Brain V3) | reconsideration and verification | existing callers on that branch | promotion tick | existing | existing | existing | PRE-EXISTING |
| Reconsideration of failed corrections | `promotionlab/evolution/reconsider.py` (Central Brain V3, m008) | promotion tick | existing caller on that branch | promotion tick | `ev_reconsiderations` | existing | existing | PRE-EXISTING |
