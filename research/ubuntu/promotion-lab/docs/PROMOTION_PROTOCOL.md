# Promotion protocol (frozen: `protocols/promotion_protocol_v1.json`)

Floors that can never be lowered (a weakened protocol is refused at load): 100 matched opportunities, 16 prospective weeks, evaluator conclusion VALIDATED_IMPROVEMENT, 20x ceiling, real trading off.

Gate requirements, all re-evaluated from records immediately before an authorisation: CANDIDATE_IDENTITY, FROZEN_BUNDLE, PROTOCOL_FROZEN, RECEIVER_AVAILABLE, MODE_PERMITS_AUTHORISATION, INDEPENDENT_VERDICT_PRESENT, INDEPENDENT_CONCLUSION, MIN_MATCHED, MIN_PROSPECTIVE_WEEKS, POSITIVE_NET_IMPROVEMENT (interval lower bound > 0), EVIDENCE_PERMITS_PROMOTION, CHAMPION_UNCHANGED, NO_CONFLICTING_PROMOTION, NOT_IN_COOLDOWN, RETRY_BUDGET, LEVERAGE_CEILING.

Policy bundles are immutable, typed parameter sets digest-bound to their evidence; only parameters inside Fusion's predeclared bounds (and its 25% step limit) may change; fixed_leverage and anything on the never-changeable list cannot; there is no executable content.

Modes: OBSERVE_ONLY (default), RECOMMEND_ONLY, SHADOW_ONLY, AUTOMATIC_PAPER_CANARY, AUTOMATIC_PAPER_PROMOTION, ROLLBACK_ONLY, PAUSED. A corrupt mode record means PAUSED. Automatic modes need the Track A window finished (after 2026-12-31T17:24Z), explicit Track A verification, explicit deployment verification and Fusion's receiver present; the date alone never authorises.
