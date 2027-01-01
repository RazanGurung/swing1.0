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
| Correction executor `claim` hook (paired replay) | Ubuntu paired workspace (`paired.handles`) | `autonomy.run` | none in this repository; the private workspace passes `limits={'claim': ...}` | promotion controller tick (when autonomy is on) | none | `claimed_elsewhere` in the autonomy result | autonomy enabled flag | HOOK ADDED, default None |
| Decision Evaluation version-1 inbox | `publish.legacy_inbox` | legacy consumers | `publish.inbox` | Decision Evaluation publish | `research-inbox/*.json` | none | `configuration/keep-inbox-v1` | PORTED, marker-gated |
| Leverage settlement recovery | `recovery.recover` | `settlement.py` | settlement loop | leverage settlement tick | scenario result flagged PARTIAL_EVIDENCE | leverage evidence | none (acts only on UNRESOLVED scenarios) | PORTED; not run |
| Regime historical reference | `warm.classify` | `engine.py` | regime engine classify | regime tick | classifications | regime publications | `reference.json` present | PORTED; dormant without the private file |
| Replay active-release discovery, history fallback | `fusionkit.py`, `sources.py` | replay runs | replay | replay tick | - | - | - | PORTED |
| Historical calendar exception | `history.coverage` | history collector | history tick | - | coverage notes | - | `MONTH_PRICES` restored privately | PORTED; dormant |


## Outstanding-item register (closed-loop integration, latest assignment)

Source-read and compile/syntax-checked only. Nothing here has been executed or tested: the testing freeze is in force. Every new behaviour is off unless its switch exists.

| # | Item | Actual caller | Consumer | Persistent output | Activation condition | Remaining blocker |
|---|---|---|---|---|---|---|
| 1 | Replay launcher compatibility | `replay-lab/launch.sh` (inventory, publish, run, parity, compare) | `check_live.py`, `compare_live.py`, `frozen_check.py`, `run.py` | replay-lab's own run records | Operator runs the launcher | Production slot/baseline constants (`124892`, `baseline-abe34a3-`) are hardcoded in `scheduled.sh`; Codex must confirm them |
| 2 | Private calendar reference | `history.load_calendar_reference` via `coverage` | Historical grid coverage | none; status only, prices never exposed | `$JEV_CALENDAR_REFERENCE` or a `calendar_reference.json` beside the module | The file is private and not in GitHub; Codex supplies it on Ubuntu. Absent means UNAVAILABLE, never zero |
| 3 | Paired-replay claim consumption | `autonomy.run` (`claim` hook, then `paired.run`) | Central-versus-Fusion diagnostics | `<state>/paired/*.json` and `ev_memory` kind PAIRED_REPLAY | `paired_replay.enabled`, OBSERVE_ONLY, autonomy on | Diagnostic only. Never prospective evidence or a promotion input |
| 4 | Replay-to-shadow challenger transfer | `autonomy._shadow_request` on a RETAINED close | Fusion's own inbox receiver and challenger lifecycle | inbox proposal plus `ev_memory` kind SHADOW_REQUEST | `shadow_transfer.enabled` and a mode that allows candidates | Historical replay confers no prospective credit; the receiver decides |
| 5 | Specialist feedback lifecycle | `engine._hypotheses`, `export.learning_doc`, `feedback.lifecycle_of` | Rehabilitation learning document and dashboard | `feedback_events` (migration m004, prepared not run) | `configuration/specialist_feedback.enabled` | Deployed rehabilitation `1.0.0-ea87b4f90820` lacks `feedback.py`; this is an undeployed upgrade |
| 6 | Knowledge consumption receipts | `controller._evolution` then `knowledge.sync_receipts` | `publish.knowledge` and the return-path page | `ev_memory` kind RECEIPT | `knowledge_receipts_enabled` | Reads the rehabilitation DB read-only; unrouted kinds are listed, not guessed |
| 7 | Validated leverage challenger | `intake.leverage` | Research-only finding | finding rows | `leverage_intake.enabled` | BLOCKED: Fusion exposes no changeable leverage rule (`routing.ROUTES`) |
| 8 | Economics parameters | none added | none | none | none | BLOCKED: needs promotion protocol v2; frozen v1 cannot change. Economics stays OBSERVE_ONLY |
| 9 | Sequential LLM modes with fallback | existing Central Brain reasoning modules | existing | existing | existing flags, off | COMPLETE_EXISTING, reused; live inference stays disabled |
| 10 | Feature-flag stages | `publish.flags` | `pmKnowledge.flags`, return-path page | none (derived) | always | Switches are operator actions; out-of-sequence is reported, not corrected |
| 11 | Promotion capability matrix | `publish.capability_matrix` | `pmCandidates.capability_matrix`, return-path page | none (derived) | always | Types without a receiver are explicit blockers |
| 12 | Helpers without callers | `advance` now called by `lifecycle_of`; `decision_effect` by `publish.handoff`; `consumption_stage`/`route_of` by `publish.knowledge` | as above | as above | as above | `identify`, `attribute`, `replacement_lineage` still have no caller: they need decision-level identity across databases that rehabilitation cannot read |
| 13 | Dashboard visibility | `returnPath` in `pages-lifecycle.js` | the return-path section | none | page load | The build passed; nothing was viewed in a browser against live data |
