"""Independent rehabilitation performance report: is JEV actually improving itself without human intervention?

Everything is counted from the engine's own immutable records. More candidates or experiments is never reported as improvement;
the conclusion stays 'NO CONFIRMED IMPROVEMENT' until a candidate passes the frozen independent prospective review."""
import json

from configuration import DAY, V_SUCCESS, V_HIST_FAILED, V_WF_FAILED, V_DEGRADED, V_NO_IMPROVEMENT, V_INCONCLUSIVE, V_REJECTED

WINDOWS = (("last_24_hours", 1), ("last_7_days", 7), ("last_30_days", 30), ("lifetime", None))


def _one(db, sql, args=()):
    r = db.execute(sql, args).fetchone()
    return r[0] if r and r[0] is not None else 0


def window_report(db, now, days):
    lo = now - days * DAY if days else 0
    a = (lo, now)
    r = {}
    r["models_flagged_underperforming_or_rejected"] = _one(db, """SELECT count(DISTINCT model_id) FROM eligibility_assessments
        WHERE assessed_ms BETWEEN ? AND ? AND (classification IN ('UNDERPERFORMING','REJECTED','REHABILITATION_ELIGIBLE','REHABILITATION_IN_PROGRESS')
        OR json_extract(evidence,'$.base_classification') IN ('UNDERPERFORMING','REJECTED'))""", a)
    r["models_with_supported_diagnosis"] = _one(db, "SELECT count(DISTINCT model_id) FROM diagnoses WHERE evidence_status='SUPPORTED' "
                                                    "AND created_ms BETWEEN ? AND ?", a)
    r["models_with_any_diagnosis"] = _one(db, "SELECT count(DISTINCT model_id) FROM diagnoses WHERE created_ms BETWEEN ? AND ?", a)
    r["hypotheses_generated"] = _one(db, "SELECT count(*) FROM improvement_hypotheses WHERE created_ms BETWEEN ? AND ?", a)
    r["candidates_created"] = _one(db, "SELECT count(*) FROM candidates WHERE created_ms BETWEEN ? AND ?", a)
    r["failed_historical_validation"] = _one(db, "SELECT count(*) FROM candidates WHERE verdict=? AND created_ms BETWEEN ? AND ?", (V_HIST_FAILED, *a))
    r["failed_walk_forward"] = _one(db, "SELECT count(*) FROM candidates WHERE verdict=? AND created_ms BETWEEN ? AND ?", (V_WF_FAILED, *a))
    r["failed_prospective_validation"] = _one(db, "SELECT count(*) FROM candidates WHERE verdict IN (?,?,?,?) AND created_ms BETWEEN ? AND ?",
                                              (V_REJECTED, V_DEGRADED, V_NO_IMPROVEMENT, V_INCONCLUSIVE, *a))
    r["in_prospective_shadow_testing"] = _one(db, "SELECT count(*) FROM candidates WHERE status='SHADOW' AND created_ms BETWEEN ? AND ?", a)
    r["statistically_supported_improvements"] = _one(db, "SELECT count(*) FROM candidates WHERE verdict=? AND created_ms BETWEEN ? AND ?", (V_SUCCESS, *a))
    r["degraded_after_independent_review"] = _one(db, "SELECT count(*) FROM statistical_reviews WHERE verdict='DEGRADED' AND reviewed_ms BETWEEN ? AND ?", a)
    reviewed = _one(db, "SELECT count(*) FROM statistical_reviews WHERE reviewed_ms BETWEEN ? AND ?", a)
    r["independently_reviewed"] = reviewed
    r["share_of_reviewed_that_made_performance_worse"] = (r["degraded_after_independent_review"] / reviewed) if reviewed else None
    r["failures_avoided_through_research_memory"] = _one(db, "SELECT count(*) FROM audit_events WHERE kind='memory_blocked_intervention' "
                                                             "AND at_ms BETWEEN ? AND ?", a)
    r["strategies_reconsidered_with_new_evidence"] = _one(db, "SELECT count(*) FROM research_memory WHERE reconsidered_ms BETWEEN ? AND ?", a)
    rep = db.execute("""SELECT count(*) FROM (SELECT family,weakness,intervention,count(*) c FROM research_memory
        WHERE status='CONFIRMED_NO_BENEFIT' AND created_ms BETWEEN ? AND ? GROUP BY 1,2,3 HAVING c>1)""", a).fetchone()[0]
    r["failed_approaches_repeated"] = rep
    r["successes_by_provenance"] = {x["provenance"]: x["n"] for x in db.execute(
        "SELECT provenance,count(*) n FROM candidates WHERE verdict=? AND created_ms BETWEEN ? AND ? GROUP BY provenance", (V_SUCCESS, *a))}
    r["manual_interventions_recorded"] = _one(db, "SELECT count(*) FROM manual_actions WHERE at_ms BETWEEN ? AND ?", a)
    return r


def build(db, now):
    out = {name: window_report(db, now, d) for name, d in WINDOWS}
    life = out["lifetime"]
    accepted = db.execute("SELECT candidate_id,created_ms FROM candidates WHERE verdict=?", (V_SUCCESS,)).fetchall()
    out["conclusion"] = ("CONFIRMED IMPROVEMENT: %d candidate(s) passed the frozen independent prospective review" % life["statistically_supported_improvements"]
                         if life["statistically_supported_improvements"] else "NO CONFIRMED IMPROVEMENT")
    out["conclusion_note"] = ("Counts of candidates or experiments are activity, not evidence of improvement. A candidate counts only after the "
                              "fixed prospective review window passed with family-adjusted significance and no protected-metric deterioration.")
    out["persistence_after_acceptance"] = (
        "Not yet measurable: no accepted candidate has post-acceptance observations." if not accepted
        else f"{len(accepted)} accepted candidate(s); post-acceptance persistence is monitored through continued shadow observations when available")
    # Has the rate of successful rehabilitation improved over time? Only comparable once two 30-day cohorts have terminal results.
    cohorts = []
    for k in range(0, 6):
        lo, hi = now - (k + 1) * 30 * DAY, now - k * 30 * DAY
        t = _one(db, "SELECT count(*) FROM candidates WHERE created_ms BETWEEN ? AND ? AND verdict IN (?,?,?,?,?,?)",
                 (lo, hi, V_SUCCESS, V_REJECTED, V_DEGRADED, V_NO_IMPROVEMENT, V_HIST_FAILED, V_WF_FAILED))
        s = _one(db, "SELECT count(*) FROM candidates WHERE created_ms BETWEEN ? AND ? AND verdict=?", (lo, hi, V_SUCCESS))
        cohorts.append(dict(window_days_ago=[k * 30, (k + 1) * 30], terminal=t, successful=s, rate=(s / t) if t else None))
    comparable = [c for c in cohorts if c["terminal"] >= 5]
    out["success_rate_trend"] = dict(cohorts=cohorts, verdict=("Insufficient history: fewer than two 30-day cohorts with at least 5 terminal "
                                                              "candidates" if len(comparable) < 2 else "see cohorts"))
    out["questions"] = [dict(question=q, metric=k) for q, k in QUESTIONS]
    return out


QUESTIONS = [
    ("How many models were identified as underperforming?", "models_flagged_underperforming_or_rejected"),
    ("How many failures received evidence-supported diagnoses?", "models_with_supported_diagnosis"),
    ("How many improvement hypotheses were generated?", "hypotheses_generated"),
    ("How many candidate models were created?", "candidates_created"),
    ("How many candidates failed historical validation?", "failed_historical_validation"),
    ("How many candidates failed prospective validation?", "failed_prospective_validation"),
    ("How many candidates demonstrated statistically supported improvement?", "statistically_supported_improvements"),
    ("Which improvements survived new market conditions?", None),
    ("Which mistakes have been repeated?", "failed_approaches_repeated"),
    ("Which unsuccessful strategies were avoided because of previous research memory?", "failures_avoided_through_research_memory"),
    ("How much improvement occurred without manual intervention?", "successes_by_provenance"),
    ("Has the rate of successful rehabilitation improved over time?", None),
    ("Have improvements persisted after acceptance?", None),
    ("What proportion of attempted improvements made performance worse?", "share_of_reviewed_that_made_performance_worse"),
]
