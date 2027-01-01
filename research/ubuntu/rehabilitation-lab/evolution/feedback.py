"""Specialist-feedback intake: how questions raised by failed corrections reach rehabilitation.

Promotion-lab records SPECIALIST_FEEDBACK when a failed correction is best explained by a specialist's own estimate (ev_knowledge). This module is
the consumer that was missing. It only ever READS that store.

What feedback is allowed to do, and what it is not:
  * It is recorded once (`feedback_intake`), with a disposition and the reason for it, including why a piece of feedback was EXCLUDED.
  * It can corroborate a model's OWN diagnoses: the matching diagnoses move to the front of that model's plan. Nothing else changes.
  * It never opens a cycle, never makes an ineligible model eligible, never lowers an evidence floor and never attributes a finding to a model that
    has not shown the matching weakness itself. Feedback carries no model identity, so attribution always rests on the model's own evidence.
  * Each piece of feedback is considered once per cycle (`feedback_consumption`), so it cannot be replayed into the same work repeatedly.
"""
import json

import database as D
from stats import digest

# specialist function (as named by promotion-lab) -> the rehabilitation diagnosis codes that would corroborate it. A function with no entry has no
# rehabilitation stream in this engine and is excluded with that reason, not silently dropped.
ROUTES = {"probability calibration": ("OVERCONFIDENCE", "CALIBRATION_BIAS")}
OWNERS = {"payoff estimation": "economics-lab payoff model", "execution-cost forecast": "economics-lab cost model", "regime classification": "regime-lab",
          "specialist consensus": "weighting-lab (correlation and diversity)"}

ROUTED, EXCLUDED, EXPIRED = "ROUTED", "EXCLUDED", "EXPIRED"
CORROBORATED, NOT_CORROBORATED = "CORROBORATED", "NOT_CORROBORATED"


def _source_rows(path):
    try:
        with D.read_only(path) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ev_knowledge'").fetchone():
                return None, "source has no ev_knowledge table"
            return [dict(r) for r in db.execute("SELECT knowledge_id,key,scope,statement,evidence,expires_ms,at_ms FROM ev_knowledge WHERE kind='SPECIALIST_FEEDBACK' "
                                                "ORDER BY knowledge_id")], None
    except FileNotFoundError:
        return None, "source database not found"


def classify(row, now):
    """Pure: (disposition, reason, codes) for one stored feedback row."""
    ev = json.loads(row["evidence"])
    fn = ev.get("specialist_function")
    if row["expires_ms"] and row["expires_ms"] <= now:
        return EXPIRED, "the finding passed its stated expiry and must be re-derived from new evidence", ()
    codes = ROUTES.get(fn)
    if codes:
        return ROUTED, f"'{fn}' is a quantity this engine diagnoses directly ({', '.join(codes)})", codes
    return EXCLUDED, f"no rehabilitation stream here evaluates '{fn}'; it belongs to {OWNERS.get(fn, 'its own engine')}", ()


def enabled(paths):
    """The operator switch. Absent means disabled: the engine then behaves exactly as it did before feedback existed."""
    flag = getattr(paths, "feedback_flag", None)
    return bool(flag) and flag.exists()


def intake(db, now, source_path):
    """Read new feedback from the promotion store and record a disposition for each piece once. Returns a summary; never raises on a missing source."""
    if not source_path:
        return dict(status="NOT_CONFIGURED", new=0)
    rows, err = _source_rows(source_path)
    if rows is None:
        return dict(status="SOURCE_UNAVAILABLE", reason=err, new=0)
    new, counts = 0, {}
    for r in rows:
        disposition, reason, codes = classify(r, now)
        ev = json.loads(r["evidence"])
        ed = digest([r["key"], ev.get("cause"), ev.get("specialist_function"), r["scope"]])
        new += db.execute("INSERT OR IGNORE INTO feedback_intake(feedback_key,knowledge_id,specialist_function,cause,disposition,reason,codes,scope,evidence_digest,expires_ms,at_ms) "
                          "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (r["key"], r["knowledge_id"], ev.get("specialist_function"), ev.get("cause"), disposition, reason,
                                                           json.dumps(list(codes)), r["scope"], ed, r["expires_ms"], now)).rowcount
        counts[disposition] = counts.get(disposition, 0) + 1
    return dict(status="OK", new=new, seen=len(rows), dispositions=counts)


def prioritise(db, now, cycle_id, model_id, diagnoses):
    """Reorder this model's own diagnoses so ones that routed feedback corroborates come first. Records every decision, once per (feedback, cycle).
    The returned list contains exactly the same diagnoses; only their order can differ."""
    live = db.execute("SELECT feedback_key,codes FROM feedback_intake WHERE disposition=? AND (expires_ms IS NULL OR expires_ms>?) ORDER BY feedback_key", (ROUTED, now)).fetchall()
    boost = {}
    for f in live:
        codes = json.loads(f["codes"])
        hit = next((d["code"] for d in diagnoses if d["code"] in codes), None)
        if hit:
            outcome, reason = CORROBORATED, f"this model's own diagnosis '{hit}' matches the feedback; its plan is examined first"
            boost[hit] = boost.get(hit, 0) + 1
        else:
            outcome, reason = NOT_CORROBORATED, "this model's own diagnoses do not show the weakness; the feedback is not attributed to it"
        db.execute("INSERT OR IGNORE INTO feedback_consumption(feedback_key,cycle_id,model_id,outcome,diagnosis_code,reason,at_ms) VALUES(?,?,?,?,?,?,?)",
                   (f["feedback_key"], cycle_id, model_id, outcome, hit, reason, now))
    return sorted(diagnoses, key=lambda d: -boost.get(d["code"], 0))


def report(db):
    rows = [dict(r) for r in db.execute("SELECT feedback_key,specialist_function,cause,disposition,reason FROM feedback_intake ORDER BY feedback_key")]
    cons = [dict(r) for r in db.execute("SELECT feedback_key,cycle_id,model_id,outcome,diagnosis_code FROM feedback_consumption ORDER BY consumption_id")]
    return dict(intake=rows, consumption=cons, changes_eligibility=False,
                note="feedback orders a model's own diagnoses; it never opens a cycle, lowers a floor or attributes a weakness the model has not shown")
