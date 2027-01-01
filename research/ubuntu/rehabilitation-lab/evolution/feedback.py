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


# ---------------------------------------------------------------------------------------------------------------------------------------------------
# Specialist identity, attribution and the feedback lifecycle (closed-loop integration). All of it is PURE: it reads values handed to it, writes nothing
# and is not called by `intake` or `prioritise`, so the behaviour above is unchanged until a caller opts in. Nothing here is verified by a run.
# ---------------------------------------------------------------------------------------------------------------------------------------------------
ROLES = ("REGISTERED_MODEL", "FORECAST_PRODUCER", "SELECTED_BASELINE", "FUSION_MEMBER", "SHADOW_SPECIALIST", "SUPPORTING_SPECIALIST", "BENCHMARK")
MAPPED, AMBIGUOUS, UNMAPPED = "MAPPED", "AMBIGUOUS", "UNMAPPED"

# The lifecycle of one piece of feedback. A state is only ever reached from a recorded event; none is inferred.
LIFECYCLE = ("CREATED", "ROUTED", "CONSUMED", "CORROBORATED", "DIAGNOSED", "CANDIDATE_PROPOSED", "EXPERIMENT_RUNNING", "SHADOW_TESTING", "RESOLVED")
TERMINAL = ("EXCLUDED", "EXPIRED", "SUPERSEDED", "RESOLVED")


def identify(reference, registered, members=(), baselines=(), benchmarks=()):
    """Resolve a specialist reference to an identity, or refuse.

    `reference` is what the feedback or the decision record names (a model id, optionally a version). `registered` maps model id -> the set of versions on
    record; `members` are the Fusion members; `baselines` and `benchmarks` are names known to be such. The answer is MAPPED only when exactly one role
    fits. A name that fits more than one registered model, or a model and a non-model, is AMBIGUOUS and is never routed. A version that is not on record
    stays None: an unknown version is reported as unknown, never guessed and never defaulted to the latest.
    """
    ref = (reference or {}) if isinstance(reference, dict) else {"id": reference}
    name, version = ref.get("id"), ref.get("version")
    if not name:
        return dict(status=UNMAPPED, reason="the feedback names no specialist", roles=(), model_id=None, version=None)
    roles = []
    if name in registered:
        roles.append("REGISTERED_MODEL")
    if name in members:
        roles.append("FUSION_MEMBER")
    if name in baselines:
        roles.append("SELECTED_BASELINE")
    if name in benchmarks:
        roles.append("BENCHMARK")
    if not roles:
        return dict(status=UNMAPPED, reason=f"'{name}' is not a registered model, member, baseline or benchmark", roles=(), model_id=None, version=None)
    # a registered model that is also a Fusion member is one specialist in two roles, not two specialists; a benchmark is never a routing target
    if "BENCHMARK" in roles and len(roles) > 1:
        return dict(status=AMBIGUOUS, reason=f"'{name}' is both a benchmark and another role", roles=tuple(roles), model_id=None, version=None)
    known = registered.get(name) or ()
    if version is not None and known and version not in known:
        return dict(status=MAPPED, reason=f"'{name}' is known but version '{version}' is not on record", roles=tuple(roles), model_id=name, version=None, version_known=False)
    return dict(status=MAPPED, reason=f"'{name}' resolves to {', '.join(roles).lower().replace('_', ' ')}", roles=tuple(roles), model_id=name,
                version=version if version in known else None, version_known=version in known if version is not None else None)


def attribute(specialist_p, outcome_positive, fusion_followed):
    """Who was right, and did Fusion act on it? Returns (specialist_was_right, attribution).

    A specialist that was right but ignored by Fusion is NOT evidence that the specialist is weak, and is not fed back as a specialist weakness; it is a
    Fusion-side finding. A specialist that was wrong and followed is a specialist finding. A probability of exactly 0.5 carries no direction and is
    reported as NO_DIRECTION rather than counted either way.
    """
    if specialist_p is None or outcome_positive is None:
        return None, "UNKNOWN"
    if specialist_p == 0.5:
        return None, "NO_DIRECTION"
    right = (specialist_p > 0.5) == bool(outcome_positive)
    if right and not fusion_followed:
        return True, "SPECIALIST_RIGHT_FUSION_IGNORED"
    if right:
        return True, "SPECIALIST_RIGHT_FUSION_FOLLOWED"
    return False, "SPECIALIST_WRONG_FUSION_FOLLOWED" if fusion_followed else "SPECIALIST_WRONG_FUSION_DID_NOT_FOLLOW"


def advance(state, event):
    """The next lifecycle state for a recorded event, or the current state unchanged. Terminal states never move; an unknown event is ignored, not guessed."""
    if state in TERMINAL:
        return state
    order = {s: i for i, s in enumerate(LIFECYCLE)}
    return event if event in order and order.get(event, -1) == order.get(state, -1) + 1 else (event if event in TERMINAL else state)


def replacement_lineage(old, new):
    """A replaced specialist keeps its history: the record names both and never deletes the old one. Nothing is replaced automatically; this only states the link."""
    return dict(predecessor=old, successor=new, inherits_feedback=True, replaced_automatically=False)


# ---- what became of corroborated feedback (closed-loop integration). Called by engine._hypotheses and reporting/export.py; only while the operator switch exists. ---------------------------------
PROPOSED, NOT_PROPOSED = "CANDIDATE_PROPOSED", "NOT_PROPOSED"


def record_outcome(db, now, cycle_id, model_id, planned_codes, note=None):
    """After this model's plan for a cycle is known, record once per (feedback, cycle) whether corroborated feedback led to a proposed candidate.
    Feedback never opens a cycle and never adds an intervention: a candidate is PROPOSED only when the model's OWN plan already contains the corroborated diagnosis.
    Returns the number of events written."""
    codes = set(planned_codes or ())
    rows = db.execute("SELECT feedback_key,diagnosis_code FROM feedback_consumption WHERE cycle_id=? AND model_id=? AND outcome=?", (cycle_id, model_id, CORROBORATED)).fetchall()
    n = 0
    for r in rows:
        if r["diagnosis_code"] in codes:
            state, reason, ref = PROPOSED, f"the model's own plan contains a candidate for '{r['diagnosis_code']}'", r["diagnosis_code"]
        else:
            state, reason, ref = NOT_PROPOSED, f"no candidate was planned for '{r['diagnosis_code']}': {note or 'the existing generator found nothing allowed or new'}", r["diagnosis_code"]
        n += db.execute("INSERT OR IGNORE INTO feedback_events(feedback_key,cycle_id,model_id,state,reason,reference,at_ms) VALUES(?,?,?,?,?,?,?)",
                        (r["feedback_key"], cycle_id, model_id, state, reason, ref, now)).rowcount
    return n


def lifecycle_of(db, key):
    """Where one piece of feedback stands, folded from the records through `advance`: ROUTED from intake, CONSUMED and CORROBORATED from consumption, DIAGNOSED because a corroboration
    names the model's OWN diagnosis, CANDIDATE_PROPOSED from the outcome event. A state is reached only from a recorded row; EXCLUDED and EXPIRED are terminal."""
    intake = db.execute("SELECT disposition FROM feedback_intake WHERE feedback_key=?", (key,)).fetchone()
    if not intake:
        return None
    if intake[0] in ("EXCLUDED", "EXPIRED"):
        return advance("CREATED", intake[0])
    state = advance("CREATED", "ROUTED")
    cons = [r[0] for r in db.execute("SELECT outcome FROM feedback_consumption WHERE feedback_key=?", (key,))]
    if cons:
        state = advance(state, "CONSUMED")
    if CORROBORATED in cons:
        state = advance(state, "CORROBORATED")
        state = advance(state, "DIAGNOSED")
        if db.execute("SELECT 1 FROM feedback_events WHERE feedback_key=? AND state=?", (key, PROPOSED)).fetchone():
            state = advance(state, "CANDIDATE_PROPOSED")
    return state


def status(db):
    """Counts for the dashboard. Every number is a count of recorded rows; an absent table is reported as not available, never as zero."""
    try:
        by = lambda sql: {r[0]: r[1] for r in db.execute(sql)}
        return dict(status="AVAILABLE", intake=by("SELECT disposition,count(*) FROM feedback_intake GROUP BY disposition"),
                    consumption=by("SELECT outcome,count(*) FROM feedback_consumption GROUP BY outcome"), events=by("SELECT state,count(*) FROM feedback_events GROUP BY state"),
                    lifecycle=_fold(db))
    except Exception as e:  # noqa: BLE001 - a missing table is a fact about the deployment, not an error to hide as zero
        return dict(status="NOT_AVAILABLE", reason=str(e)[:120])


def _fold(db):
    out = {}
    for r in db.execute("SELECT feedback_key FROM feedback_intake"):
        st = lifecycle_of(db, r[0])
        out[st] = out.get(st, 0) + 1
    return out
