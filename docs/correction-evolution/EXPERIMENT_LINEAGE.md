# Experiment lineage (audit finding I)

`lineage_links` (append-only) in the Decision Evaluation database. Each link has a `basis`:

* **EXPLICIT** — both engines store the same identifier (Fusion stores `proposal_id` on the candidate it created in `fusion_candidate_origin`).
* **INFERRED_ASSOCIATION** — a plausibility match (same parameter and direction) for legacy candidates with no recorded origin. It is displayed, never counted as a verified autonomous correction. A candidate whose origin is recorded as `PATTERN` is not associated with any proposal.

Chain: decision review -> recurring pattern -> research question -> proposal -> consumer receipt -> candidate -> each candidate lifecycle event (historical screen, walk-forward, shadow, independent review, promotion or rejection, monitoring, rollback).

`verified_autonomous_corrections` lists proposals that reached `PROMOTION_ELIGIBLE`, `PROMOTED` or `ROLLED_BACK` **and** have an explicit candidate link. A rolled-back correction is on that list because it completed independent validation, but its standing is `ROLLED_BACK`, not an improvement.

Standing classes: `PROPOSAL_ONLY`, `UNDER_EXPERIMENT`, `SHADOW_TESTING`, `INDEPENDENTLY_VALIDATED_NOT_PROMOTED`, `PROMOTED_ISOLATED`, `ROLLED_BACK`, `CLOSED_WITHOUT_IMPROVEMENT`. There is no class that asserts profitability; human, infrastructure and deployment changes stay in `improvement_events` under their own provenance.

The previous verification matched proposals to candidates by parameter and direction and treated that as a chain. It now uses explicit links only; matches are listed under `inferred_associations`.
