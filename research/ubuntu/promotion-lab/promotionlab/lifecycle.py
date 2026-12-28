"""One candidate lifecycle. A transition is idempotent (keyed by candidate + cause), recorded with who/why/what-evidence and refused when the move is not allowed from the current state."""
from .config import dump

STATES = ("DISCOVERED", "EVIDENCE_SCREENING", "INELIGIBLE", "DUPLICATE", "RESEARCH_ONLY", "CANDIDATE_CREATED", "HISTORICAL_SCREENING", "HISTORICAL_REJECTED", "WALK_FORWARD_TESTING",
          "WALK_FORWARD_REJECTED", "HOLDOUT_TESTING", "HOLDOUT_REJECTED", "AWAITING_PROSPECTIVE_SHADOW", "PROSPECTIVE_SHADOW_RUNNING", "INSUFFICIENT_EVIDENCE", "INDEPENDENT_REVIEW",
          "REVIEW_REJECTED", "PROMOTION_ELIGIBLE", "PAPER_CANARY", "PAPER_ACTIVE", "MONITORING", "DETERIORATION_DETECTED", "ROLLED_BACK", "RETIRED")
TERMINAL = ("INELIGIBLE", "DUPLICATE", "HISTORICAL_REJECTED", "WALK_FORWARD_REJECTED", "HOLDOUT_REJECTED", "REVIEW_REJECTED", "RETIRED")

ALLOWED = {
    None: ("DISCOVERED",),
    "DISCOVERED": ("EVIDENCE_SCREENING",),
    "EVIDENCE_SCREENING": ("INELIGIBLE", "DUPLICATE", "RESEARCH_ONLY", "CANDIDATE_CREATED"),
    "RESEARCH_ONLY": ("EVIDENCE_SCREENING", "RETIRED"),
    "CANDIDATE_CREATED": ("HISTORICAL_SCREENING", "AWAITING_PROSPECTIVE_SHADOW", "INELIGIBLE", "RETIRED"),
    "HISTORICAL_SCREENING": ("HISTORICAL_REJECTED", "WALK_FORWARD_TESTING", "AWAITING_PROSPECTIVE_SHADOW", "INSUFFICIENT_EVIDENCE"),
    "WALK_FORWARD_TESTING": ("WALK_FORWARD_REJECTED", "HOLDOUT_TESTING", "AWAITING_PROSPECTIVE_SHADOW", "INSUFFICIENT_EVIDENCE"),
    "HOLDOUT_TESTING": ("HOLDOUT_REJECTED", "AWAITING_PROSPECTIVE_SHADOW", "INSUFFICIENT_EVIDENCE"),
    "AWAITING_PROSPECTIVE_SHADOW": ("PROSPECTIVE_SHADOW_RUNNING", "RETIRED", "INSUFFICIENT_EVIDENCE"),
    "PROSPECTIVE_SHADOW_RUNNING": ("INSUFFICIENT_EVIDENCE", "INDEPENDENT_REVIEW", "REVIEW_REJECTED", "RETIRED"),
    "INSUFFICIENT_EVIDENCE": ("HISTORICAL_SCREENING", "WALK_FORWARD_TESTING", "HOLDOUT_TESTING", "AWAITING_PROSPECTIVE_SHADOW", "PROSPECTIVE_SHADOW_RUNNING", "INDEPENDENT_REVIEW", "RETIRED"),
    "INDEPENDENT_REVIEW": ("REVIEW_REJECTED", "PROMOTION_ELIGIBLE", "INSUFFICIENT_EVIDENCE", "PROSPECTIVE_SHADOW_RUNNING"),
    "PROMOTION_ELIGIBLE": ("PAPER_CANARY", "PAPER_ACTIVE", "INSUFFICIENT_EVIDENCE", "REVIEW_REJECTED"),
    "PAPER_CANARY": ("PAPER_ACTIVE", "MONITORING", "DETERIORATION_DETECTED", "ROLLED_BACK"),
    "PAPER_ACTIVE": ("MONITORING", "DETERIORATION_DETECTED", "ROLLED_BACK"),
    "MONITORING": ("DETERIORATION_DETECTED", "ROLLED_BACK", "RETIRED"),
    "DETERIORATION_DETECTED": ("ROLLED_BACK", "MONITORING"),
    "ROLLED_BACK": ("RETIRED",),
}
# Where a source engine's own status words land in the shared lifecycle.
FUSION_STATUS = {("HISTORICAL_SCREEN", "NOT_REPLAYABLE"): "HISTORICAL_SCREENING", ("HISTORICAL_SCREEN", "PASSED"): "HISTORICAL_SCREENING", ("HISTORICAL_SCREEN", "FAILED"): "HISTORICAL_REJECTED",
                 ("WALK_FORWARD", "PASSED"): "WALK_FORWARD_TESTING", ("WALK_FORWARD", "NOT_REPLAYABLE"): "WALK_FORWARD_TESTING", ("PROSPECTIVE_SHADOW", "STARTED"): "PROSPECTIVE_SHADOW_RUNNING"}


def current(db, candidate_id):
    r = db.execute("SELECT to_state FROM pm_transitions WHERE candidate_id=? ORDER BY event_id DESC LIMIT 1", (candidate_id,)).fetchone()
    return r[0] if r else None


def history(db, candidate_id):
    return [dict(r) for r in db.execute("SELECT * FROM pm_transitions WHERE candidate_id=? ORDER BY event_id", (candidate_id,))]


def transition(db, now, candidate_id, to_state, engine, reason, idem, evidence=None, protocol=None, blockers=None):
    """True when a new row was written. A repeated cause is a no-op; an impossible move raises, because it means a caller skipped a stage."""
    if to_state not in STATES:
        raise ValueError(f"unknown state {to_state}")
    cur = current(db, candidate_id)
    if db.execute("SELECT 1 FROM pm_transitions WHERE candidate_id=? AND idem=?", (candidate_id, idem)).fetchone():
        return False
    if cur == to_state:
        return False
    if to_state not in ALLOWED.get(cur, ()):
        raise ValueError(f"{candidate_id}: {cur} -> {to_state} is not an allowed move")
    db.execute("INSERT INTO pm_transitions(candidate_id,from_state,to_state,at_ms,engine,reason,evidence,protocol,blockers,idem) VALUES(?,?,?,?,?,?,?,?,?,?)",
               (candidate_id, cur, to_state, now, engine, reason[:500], dump(evidence) if evidence is not None else None, protocol, dump(blockers or []), idem))
    return True
