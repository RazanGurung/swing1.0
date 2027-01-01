# Independent verification of self-improvement

Every change is classified by origin: AUTONOMOUS, USER_DIRECTED, CLAUDE_IMPLEMENTED, CODEX_OPERATIONAL, MANUAL_CONFIGURATION, INFRASTRUCTURE_REPAIR, EXTERNAL_CHANGE, UNKNOWN_ORIGIN. Infrastructure repairs and human changes are never counted as autonomous improvement.

Verdicts (precedence order in `verdict.PRECEDENCE`): VERIFIED_AUTONOMOUS_IMPROVEMENT, AUTONOMOUS_REGRESSION, AUTOMATIC_ROLLBACK_COMPLETED, NO_MEASURABLE_IMPROVEMENT, AUTOMATIC_PROMOTION_COMPLETED, POST_PROMOTION_EVIDENCE_PENDING, CHALLENGER_VALIDATED, LEARNING_IN_PROGRESS, INSUFFICIENT_EVIDENCE, CORRECTION_TESTED, CORRECTION_REJECTED, CORRECTION_PROPOSED, NO_AUTONOMOUS_CHANGE.

Verified improvement requires: AUTONOMOUS origin, no human intervention recorded against the candidate, a verified activation receipt (or Fusion-native promotion), and at least 100 matched decisions made AFTER promotion (baseline = matched count at Fusion's PROMOTED review) with the independent evaluator still favouring the new champion. No such evidence exists today; the published verdict reflects that.
