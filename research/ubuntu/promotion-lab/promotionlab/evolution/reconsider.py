"""Reconsideration of a closed question on MATERIAL new independent evidence.

A question that ended without an improvement (incumbent retained, stopped with a stated reason, resolved without improvement) is not reopened by the
passage of time, by another scheduled tick, or by the same evidence seen again. It is reconsidered only when the independent opportunities behind it
have grown enough to change what can be concluded. `independent` is Decision Evaluation's own count for the question's pattern; it is never inflated here.

Material means ALL of:
  * at least MIN_NEW new independent opportunities since the baseline (the count when the question was last seen closed or last reconsidered), and
  * at least MIN_RELATIVE of that baseline (so a large closed population is not reopened by a handful of new points), and
  * the budget is not spent (MAX_RECONSIDERATIONS per question) and MIN_GAP_MS has passed since the last reopening.

Every evaluation is recorded, append-only, with the previous and new evidence digest, the counts, the reason and the remaining budget. The same evidence yields one
row, so it can neither be reconsidered twice nor loop. Evidence floors and promotion thresholds are not touched: reopening only returns the question to investigation.
"""
from ..config import digest, dump

MIN_NEW = 20                   # the same floor knowledge.py uses for "a finding rather than an observation"
MIN_RELATIVE = 0.25
MAX_RECONSIDERATIONS = 3
MIN_GAP_MS = 7 * 86_400_000
ELIGIBLE = ("INCUMBENT_RETAINED", "STOPPED_WITH_REASON", "RESOLVED_WITHOUT_IMPROVEMENT")
ANCHOR, REOPENED, INSUFFICIENT, BUDGET, TOO_SOON = "ANCHOR", "REOPENED", "INSUFFICIENT_NEW_EVIDENCE", "BUDGET_EXHAUSTED", "TOO_SOON"


def criteria():
    return dict(min_new_independent=MIN_NEW, min_relative_growth=MIN_RELATIVE, max_reconsiderations=MAX_RECONSIDERATIONS, min_gap_days=MIN_GAP_MS // 86_400_000,
                evidence_measure="Decision Evaluation patterns.independent_count for the question's pattern")


def decide(baseline, current, used, last_reopen_ms, now):
    """Pure. (outcome, reason) for the current independent count against the baseline."""
    added = current - baseline
    if added < max(MIN_NEW, MIN_RELATIVE * baseline):
        need = max(MIN_NEW, int(MIN_RELATIVE * baseline + 0.999))
        return INSUFFICIENT, f"{max(added, 0)} new independent opportunities since the baseline of {baseline}; at least {need} are required"
    if used >= MAX_RECONSIDERATIONS:
        return BUDGET, f"{added} new independent opportunities, but all {MAX_RECONSIDERATIONS} reconsiderations for this question are spent"
    if last_reopen_ms is not None and now - last_reopen_ms < MIN_GAP_MS:
        return TOO_SOON, f"{added} new independent opportunities, but the last reopening was under {MIN_GAP_MS // 86_400_000} days ago"
    return REOPENED, f"{added} new independent opportunities (baseline {baseline}, now {current}) meet the reconsideration criteria"


def evaluate(db, question_id, state, independent, now):
    """Record one reconsideration decision for a closed question. Returns the outcome, or None when there is nothing to decide."""
    if state not in ELIGIBLE or independent is None:
        return None
    rows = db.execute("SELECT outcome,new_independent,at_ms,new_digest FROM ev_reconsiderations WHERE question_id=? ORDER BY reconsideration_id", (question_id,)).fetchall()
    base = next((r for r in reversed(rows) if r["outcome"] in (ANCHOR, REOPENED)), None)
    used = sum(1 for r in rows if r["outcome"] == REOPENED)
    new_digest = digest([question_id, state, int(independent)])[:16]
    if base is None:
        db.execute("INSERT OR IGNORE INTO ev_reconsiderations(question_id,outcome,previous_digest,new_digest,previous_independent,new_independent,added,reason,budget_remaining,criteria,at_ms) "
                   "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (question_id, ANCHOR, None, new_digest, None, int(independent), None,
                                                    "closed question first observed: its independent evidence is the baseline for any reconsideration", MAX_RECONSIDERATIONS - used,
                                                    dump(criteria()), now))
        return ANCHOR
    if int(independent) <= base["new_independent"]:
        return None                                                    # no growth: nothing to decide and nothing to record
    last_reopen = max((r["at_ms"] for r in rows if r["outcome"] == REOPENED), default=None)
    outcome, reason = decide(base["new_independent"], int(independent), used, last_reopen, now)
    db.execute("INSERT OR IGNORE INTO ev_reconsiderations(question_id,outcome,previous_digest,new_digest,previous_independent,new_independent,added,reason,budget_remaining,criteria,at_ms) "
               "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (question_id, outcome, base["new_digest"], new_digest, base["new_independent"], int(independent), int(independent) - base["new_independent"],
                                                reason, MAX_RECONSIDERATIONS - used - (1 if outcome == REOPENED else 0), dump(criteria()), now))
    return outcome


def reopened_since(db, question_id, since_ms):
    """The latest REOPENED row recorded after `since_ms` (the question's last recorded progress), else None. A later closure by new records supersedes it."""
    r = db.execute("SELECT * FROM ev_reconsiderations WHERE question_id=? AND outcome=? AND at_ms>? ORDER BY reconsideration_id DESC LIMIT 1", (question_id, REOPENED, since_ms or 0)).fetchone()
    return dict(r) if r else None
