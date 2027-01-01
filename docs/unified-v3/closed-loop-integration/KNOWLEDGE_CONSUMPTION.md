# Knowledge consumption (c30)

**Status: IMPLEMENTED_NOT_EXECUTED (derived view).** `knowledge.consumption_stage(receipts)` reports the furthest of STORED, AVAILABLE, DELIVERED, READ, APPLIED, BEHAVIOUR_CHANGING, IMPROVING for which a record exists, and lists inconsistencies (a later stage without an earlier one). `route_of(kind)` names the intended consumer, or None; an unlisted kind is never routed by guess.

Lifecycle words: OBSERVATION, PATTERN, SUPPORTED_FINDING, RESEARCH_GUIDANCE, POLICY_CANDIDATE, SHADOW_VALIDATED, ACTIVE_PAPER_POLICY, RETIRED, ROLLED_BACK.

**Not done:** no receipts are written by any consumer, so every finding would report STORED at best. Persistence across a replaced LLM, specialist or policy is not implemented; findings are stored independently of those, but nothing tests it.
