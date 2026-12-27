# Research memory

* **Rehabilitation** `research_memory` stays keyed by (family, weakness, intervention). `memory_context` adds, once per record: config hash, labeled total, last slot, regime context, evidence digest, policy. Consultation is config-keyed; legacy records (no context) keep their old behaviour.
* A non-integrity `INCONCLUSIVE` result is treated like a failure when config-keyed, so it is not retried without new evidence.
* `research_pauses` hold a model back only with a measurable condition (evidence growth, elapsed days, comparable regime change, new approved intervention). `eligibility.gate` reports that condition.
* **Fusion** `fusion_proposal_events`, `fusion_decision_effects`, `fusion_mistakes_v2`, `fusion_candidate_origin`.
* **Decision Evaluation** `proposal_events`, `lineage_links`, `root_cause_analyses`, `improvement_classifications`.

All of these are append-only (UPDATE and DELETE abort). Reconsideration creates a new record; it never rewrites an old outcome.
