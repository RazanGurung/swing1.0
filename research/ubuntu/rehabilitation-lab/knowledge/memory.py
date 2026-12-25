"""Persistent research memory: what was tried, in which conditions, with how much evidence, and what happened.

Conclusions are generated from recorded numbers only. A failed approach is skipped for the same weakness/regime unless
materially new evidence justifies retesting; the justification is recorded when that happens."""
from configuration import DAY
from stats import digest

SUCCESS = "CONFIRMED_IMPROVEMENT"
FAIL = "CONFIRMED_NO_BENEFIT"
AWAIT = "AWAITING_CONFIRMATION"
INCONCL = "INCONCLUSIVE"

OUTCOME_STATUS = {
    "REHABILITATION_SUCCESSFUL": SUCCESS, "IMPROVED": SUCCESS,
    "REHABILITATION_REJECTED": FAIL, "NO_MEASURABLE_IMPROVEMENT": FAIL, "DEGRADED": FAIL,
    "HISTORICAL_SCREEN_FAILED": FAIL, "WALK_FORWARD_FAILED": FAIL,
    "INTEGRITY_FAILURE": INCONCL, "INCONCLUSIVE": INCONCL, "INSUFFICIENT_EVIDENCE": AWAIT, "SHADOW_TESTING": AWAIT}

RETEST_AFTER_DAYS = 90
RETEST_EVIDENCE_GROWTH = 1.5
RETEST_MIN_NEW_OPPS = 120


def conclusion_text(strategy, weakness, outcome, evidence_n, numbers):
    """Plain description built only from recorded figures."""
    bits = []
    if numbers.get("gain") is not None:
        bits.append(f"paired Brier gain {numbers['gain']:+.5f}")
    if numbers.get("interval"):
        lo, hi = numbers["interval"]
        bits.append(f"interval {lo:+.5f}..{hi:+.5f}")
    if numbers.get("failed_stage"):
        bits.append(f"stopped at {numbers['failed_stage']}")
    detail = "; ".join(bits) if bits else "no measured figures recorded"
    return f"{strategy} for {weakness}: {outcome} on {evidence_n} observations ({detail})."


def record(db, now, *, candidate_id, model_id, family, asset, weakness, intervention, regime, outcome, evidence_n, numbers):
    status = OUTCOME_STATUS.get(outcome, INCONCL)
    mid = digest([candidate_id, intervention])[:20]
    text = conclusion_text(intervention, weakness, outcome, evidence_n, numbers)
    db.execute("""INSERT INTO research_memory(memory_id,family,asset,weakness,intervention,regime,outcome,evidence_n,conclusion,status,
                  candidate_id,model_id,created_ms) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                  ON CONFLICT(memory_id) DO UPDATE SET outcome=excluded.outcome,evidence_n=excluded.evidence_n,
                  conclusion=excluded.conclusion,status=excluded.status""",
               (mid, family, asset, weakness, intervention, regime, outcome, evidence_n, text, status, candidate_id, model_id, now))
    return mid


def consult(db, now, family, asset, weakness, intervention, regime, evidence_n):
    """Return dict(allowed, score, reason, reconsidered). Higher score is tried first."""
    rows = db.execute("SELECT * FROM research_memory WHERE family=? AND weakness=? AND intervention=? ORDER BY created_ms",
                      (family, weakness, intervention)).fetchall()
    if not rows:
        return dict(allowed=True, score=0.0, reason="no prior evidence for this intervention", reconsidered=None)
    wins = [r for r in rows if r["status"] == SUCCESS]
    fails = [r for r in rows if r["status"] == FAIL]
    pend = [r for r in rows if r["status"] in (AWAIT, INCONCL)]
    if wins:
        return dict(allowed=True, score=2.0 + len(wins) - .5 * len(fails),
                    reason=f"previously confirmed to help in {len(wins)} case(s)", reconsidered=None)
    if fails and not pend:
        last = fails[-1]
        why = []
        if evidence_n >= RETEST_EVIDENCE_GROWTH * last["evidence_n"] and evidence_n - last["evidence_n"] >= RETEST_MIN_NEW_OPPS:
            why.append(f"evidence grew from {last['evidence_n']} to {evidence_n} observations")
        if now - last["created_ms"] >= RETEST_AFTER_DAYS * DAY:
            why.append(f"{RETEST_AFTER_DAYS}+ days elapsed since the last failure")
        if regime and last["regime"] != regime:
            why.append(f"different market condition ({last['regime']} -> {regime})")
        if last["asset"] != asset:
            why.append(f"different asset ({last['asset']} -> {asset})")
        if why:
            return dict(allowed=True, score=-1.0 + .1 * len(why), reason="retesting: " + "; ".join(why),
                        reconsidered="; ".join(why))
        return dict(allowed=False, score=-9.0, reason=f"already failed under the same conditions ({last['conclusion']})",
                    reconsidered=None)
    return dict(allowed=True, score=0.5 if pend else 0.0, reason="prior attempt still awaiting confirmation or inconclusive", reconsidered=None)


def mark_reconsidered(db, now, family, weakness, intervention, reason):
    db.execute("UPDATE research_memory SET reconsidered_reason=?, reconsidered_ms=? WHERE family=? AND weakness=? AND intervention=? "
               "AND status=?", (reason, now, family, weakness, intervention, FAIL))
