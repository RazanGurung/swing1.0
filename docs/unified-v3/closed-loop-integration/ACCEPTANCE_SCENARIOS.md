# Prepared acceptance scenarios (NOT RUN)

Each is a statement of what must hold. They are not yet executable tests; the two test files cover scenarios 1-8 and 13-16 in part. Production figures from earlier audits are not used.

| # | Scenario | Component | Covered by a written test |
|---|---|---|---|
| 1 | Unknown specialist name is not routed | feedback.identify | yes |
| 2 | Benchmark that is also another role is refused as ambiguous | feedback.identify | yes |
| 3 | Unknown version stays unknown | feedback.identify | yes |
| 4 | Registered model that is a Fusion member is one specialist | feedback.identify | yes |
| 5 | Right-but-ignored specialist is a Fusion finding | feedback.attribute | yes |
| 6 | Probability 0.5 is not counted | feedback.attribute | yes |
| 7 | Lifecycle never skips a step | feedback.advance | yes |
| 8 | Terminal state never moves | feedback.advance | yes |
| 9 | Replacement keeps lineage, never automatic | feedback.replacement_lineage | yes |
| 10 | Feedback intake works with zero Fusion trades | feedback.intake | no |
| 11 | Repeated intake of one item is idempotent | feedback.intake | existing test |
| 12 | Cooldown is respected across a restart | rehabilitation | no |
| 13 | Missing effect field is UNRESOLVED | contract.decision_effect | yes |
| 14 | Forecast-only change is not a decision change | contract.decision_effect | yes |
| 15 | Replay success alone stops at SHADOW_ELIGIBLE | contract.handoff_state | yes |
| 16 | COLLECTING/COMPLETE need prospective records | contract.handoff_state | yes |
| 17 | A later receipt without an earlier one is an inconsistency | knowledge.consumption_stage | no |
| 18 | Unlisted finding kind is not routed | knowledge.route_of | no |
| 19 | Near-duplicate alternative is skipped | autonomy | existing test |
| 20 | Bounded retry gives up | autonomy | existing test |
| 21 | Empty leverage example is quarantined | leverage challenger | not implemented |
| 22 | Missing leverage advice keeps fallback | leverage challenger | not implemented |
| 23 | 20x ceiling holds | leverage challenger | not implemented |
| 24 | Expected-value gate is not relaxed | economics | not implemented |
| 25 | LLM has no trade authority | reasoning | not implemented |
| 26 | One model loaded at a time | reasoning | not implemented |
| 27 | Promotion stays OBSERVE_ONLY | promotion-lab config | existing test |
| 28 | Rollback target preserved | promotion-lab | existing test |
| 29 | Harm in another asset blocks a correction | harm.py | existing test |
| 30 | Design class shown on every connection | dashboard | no |
