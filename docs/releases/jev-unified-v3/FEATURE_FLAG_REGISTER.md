# Feature flag register (source-read; defaults are from the code, production values are unknown)

Separate concepts, reported separately and never merged: installed, migrated, scheduled, running, connected, contributing, independently validated, authorised to influence paper trading. A flag only ever controls "scheduled/running"; none of them is evidence that a component contributes.

| Flag | Where | Default | Intended initial release value | Enables | Restart | Migration needed | Can influence Fusion | Can propose | Can promote |
|---|---|---|---|---|---|---|---|---|---|
| `evolution_enabled` (pm_meta) | promotion controller | **on** ("1") | unchanged: the existing correction process must keep running | intake, sync, follow-up, screening, questions | no | no | no | yes, only where the mode allows candidates | no |
| `autonomy_enabled` (pm_meta) | promotion autonomy | off | unchanged (keep current production value) | bounded historical research cycle | no | no | no | only via shadow transfer flag | no |
| `integrity_enabled` (pm_meta) | evidence integrity | see `integrity.LIMITS` | unchanged | integrity scan | no | m006 | no | no | no |
| `knowledge_receipts_enabled` (pm_meta) | promotion knowledge | off | off | receipts of what became of findings | no | m007 | no | no | no |
| `<state>/leverage_intake.enabled` | promotion intake | absent = off | off | leverage research as research-only findings | no | no | no | research-only | no |
| `<state>/paired_replay.enabled` | promotion paired | absent = off | off | Central-vs-Fusion recorded-decision diagnostics | no | no | no | no | no |
| `<state>/shadow_transfer.enabled` | promotion autonomy | absent = off | off | retained replay correction written to the Fusion inbox | no | no | inbox only; Fusion's receiver decides | yes | no |
| `configuration/specialist_feedback.enabled` | rehabilitation | absent = off | off pending verification | feedback intake, prioritisation, events | no | m003, m004 | no | no | no |
| `brain_learning_enabled` (fusion_meta) | fusion analysis | off | off | reflection, accountability, skills loop | no | m004-m008 | no | skill proposals | no |
| `brain_challenger_bridge_enabled` (fusion_meta) | fusion brain bridge | off | off | skills and abstention findings to the challenger receiver | no | m004-m008 | via receiver only | yes | no |
| `JEV_CALENDAR_REFERENCE` (env) | jev-lab history | unset; file beside module | private file installed by Codex | verified monthly candle correction | next run | no | no | no | no |
| `JEV_MODEL_RESIDENT` (env) | LLM infrastructure | unset | unset | resident-model behaviour for the isolated benchmark | service restart | no | no | no | no |
| Economics parameters | economics-lab | observe-only | observe-only | none | n/a | none | no | no | no |
| Promotion mode | protocol | OBSERVE_ONLY | OBSERVE_ONLY | candidate proposals only where permitted | no | no | no | mode-gated | **disabled** |
| LLM deliberation | Central Brain | disabled | disabled | live inference | n/a | m004 | no | no | no |
| Leverage ceiling | leverage/risk | 20x | 20x | cap | n/a | no | cap | no | no |

Stage order for later activation (each an operator action, none part of this release): leverage intake, specialist feedback, knowledge receipts, autonomy, paired replay, shadow transfer; `publish.flags` reports an out-of-sequence switch and does not correct it. Disabling a flag never requires a rollback of code or data.
