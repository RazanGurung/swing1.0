"""Failure-driven evolution. When a correction is rejected or a promotion fails, the controller records WHY, from Fusion's own records, and decides what research follows. It never assumes that
undoing a failed change is a good next experiment, and it stops after the protocol's retry budget for one mutation family."""
import json

from . import fusionview as FV
from . import lifecycle as LC
from . import routing
from .config import digest, dump

FOLLOW_UPS = ("NEW_CANDIDATE", "MODIFIED_CANDIDATE", "REGIME_SPECIFIC_INVESTIGATION", "DATA_QUALITY_INVESTIGATION", "WAIT_FOR_MORE_EVIDENCE", "REJECT_PERMANENTLY_UNDER_CURRENT_ASSUMPTIONS", "STOP_RESEARCH")
CLASSES = ("NO_BEHAVIORAL_EFFECT", "INSUFFICIENT_EVIDENCE", "HISTORICAL_OVERFITTING", "FAILED_WALK_FORWARD", "FAILED_HOLDOUT", "FAILED_PROSPECTIVE_VALIDATION", "EXCESSIVE_DRAWDOWN", "WORSE_CALIBRATION",
           "REDUCED_COVERAGE", "REGIME_INSTABILITY", "EXCESSIVE_TRANSACTION_COSTS", "LEVERAGE_AMPLIFICATION", "INSUFFICIENT_LIQUIDITY", "MISSING_MARKET_DATA", "DOWNSTREAM_CONSTRAINT",
           "POST_PROMOTION_REGRESSION", "POLICY_INTERACTION", "UNEXPLAINED_FAILURE")


def _questions(**kw):
    return kw


def classify_proposal(p):
    """Fusion's judgement of a correction proposal -> (classification, analysis, follow-up)."""
    st, why, body = p["state"], p["reason"] or "", p["body"]
    eff = (body.get("evidence") or {}).get("effect") or {}
    if st == "REJECTED_WITH_REASON" and eff.get("verdict") == "INEFFECTIVE":
        by = eff.get("by_classification") or {}
        examples = eff.get("examples") or []
        blockers = sorted({str(x.get("first_blocker") or x.get("classification")) for x in examples})
        diag = _questions(original_hypothesis="the proposed threshold change would alter Fusion's decisions", did_it_change_behaviour=False, decisions_examined=eff.get("decisions"), by_classification=by,
                          where_the_benefit_disappeared="another blocking condition decided the outcome before the changed parameter mattered", still_blocking=blockers, noise_or_data_issue=False, underpowered=False)
        follow = ("MODIFIED_CANDIDATE", f"the diagnosis names the blocker that actually decided these decisions ({', '.join(blockers) or 'unknown'}); a different parameter is the only meaningful follow-up") if blockers else \
                 ("REJECT_PERMANENTLY_UNDER_CURRENT_ASSUMPTIONS", "no decision changed and no alternative blocker was identified")
        return "NO_BEHAVIORAL_EFFECT", diag, follow
    if st == "INCOMPATIBLE" and "different parent policy" in why:
        return "POLICY_INTERACTION", _questions(reason=why, note="the champion moved after the proposal was written; it must be rebased and revalidated, never promoted as is"), ("NEW_CANDIDATE", "rebase the same hypothesis on the current champion and revalidate")
    if st == "INCOMPATIBLE":
        return "INSUFFICIENT_EVIDENCE", _questions(reason=why), ("WAIT_FOR_MORE_EVIDENCE", "Fusion's own record does not yet show enough decisions that the change would alter")
    if st == "EXPIRED":
        return "INSUFFICIENT_EVIDENCE", _questions(reason=why), ("WAIT_FOR_MORE_EVIDENCE", "the proposal expired before it was reviewed")
    return "UNEXPLAINED_FAILURE", _questions(state=st, reason=why), ("DATA_QUALITY_INVESTIGATION", "the rejection reason is not one the controller can classify")


def classify_candidate(state, events, report_body):
    last = events[-1] if events else None
    if state == "ROLLED_BACK":
        return "POST_PROMOTION_REGRESSION", _questions(evidence=report_body or {}, note="the promoted policy was independently measured worse than its predecessor"), ("REGIME_SPECIFIC_INVESTIGATION", "check whether the regression is confined to one market condition before any retry")
    if state in ("HISTORICAL_REJECTED", "WALK_FORWARD_REJECTED"):
        nr = any(e["verdict"] == "NOT_REPLAYABLE" for e in events)
        if nr:
            return "INSUFFICIENT_EVIDENCE", _questions(note="too few stored trades to replay the change"), ("WAIT_FOR_MORE_EVIDENCE", "not enough recorded decisions yet")
        return "FAILED_WALK_FORWARD", _questions(events=[(e["stage"], e["verdict"]) for e in events]), ("REJECT_PERMANENTLY_UNDER_CURRENT_ASSUMPTIONS", "failed the historical screen and walk-forward; the same parameters are never retried")
    matched = (report_body or {}).get("matched") or 0
    if matched >= 100:
        return "FAILED_PROSPECTIVE_VALIDATION", _questions(evidence=report_body), ("REJECT_PERMANENTLY_UNDER_CURRENT_ASSUMPTIONS", f"independent prospective comparison on {matched} matched opportunities did not show improvement")
    return "INSUFFICIENT_EVIDENCE", _questions(evidence=report_body or {}), ("WAIT_FOR_MORE_EVIDENCE", "the comparison has fewer matched opportunities than the conclusion threshold")


def analyse(ctl, fs):
    out = dict(recorded=0)
    db, now, proto = ctl.db, ctl.now, ctl.proto
    # 1. correction proposals Fusion judged and rejected become explicit, diagnosed candidates (a diagnosed failure, not a silent drop)
    props = FV.proposals(ctl.paths)
    for r in db.execute("SELECT finding_id,source_record,body FROM pm_findings f WHERE producer IN ('decision-evaluation','evolution') AND NOT EXISTS(SELECT 1 FROM pm_finding_status s WHERE s.finding_id=f.finding_id AND s.status='SUPERSEDED')").fetchall():
        p = props.get(r["source_record"])
        if not p or p["state"] in ("DISCOVERED", "UNDER_REVIEW", "ACCEPTED_FOR_EXPERIMENT", "BACKTESTING", "SHADOW_TESTING", "DUPLICATE"):
            continue
        cid = "PC-" + r["source_record"]
        if not db.execute("SELECT 1 FROM pm_candidates WHERE candidate_id=?", (cid,)).fetchone():
            body = json.loads(r["body"])
            changes = body.get("changes") or {}
            rt = routing.route(routing.category_of(changes) or "MULTI_CATEGORY")
            db.execute("INSERT INTO pm_candidates VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (cid, r["finding_id"], rt["category"], rt["destination"] or "NONE", proto["bundle"]["scope"], dump(changes), None, None, "AUTONOMOUS",
                                                                                      digest(sorted(changes))[:16], None, now))
            LC.transition(db, now, cid, "DISCOVERED", "promotion-lab", "correction proposal from Decision Evaluation", "discover", None, proto["protocol"])
            LC.transition(db, now, cid, "EVIDENCE_SCREENING", "promotion-lab", "evidence eligibility screening", "screen", None, proto["protocol"])
            LC.transition(db, now, cid, "CANDIDATE_CREATED", "promotion-lab", "proposal routed to Fusion", "create", dict(route=rt), proto["protocol"])
            LC.transition(db, now, cid, "HISTORICAL_SCREENING", "fusion-lab", "Fusion's behavioural replay against its own recorded decisions", "screen2", None, proto["protocol"])
            LC.transition(db, now, cid, "HISTORICAL_REJECTED", "fusion-lab", (p["reason"] or p["state"])[:300], "reject", dict(state=p["state"]), proto["protocol"])
        klass, analysis, (follow, why) = classify_proposal(p)
        out["recorded"] += _record(db, now, proto, cid, klass, dict(analysis, justification=why, proposal_state=p["state"]), follow)
    # 2. Fusion-native candidates that were rejected or rolled back
    reports = FV.reports(ctl.paths)
    for c in db.execute("SELECT * FROM pm_candidates WHERE fusion_candidate_id IS NOT NULL").fetchall():
        st = LC.current(db, c["candidate_id"])
        if st not in ("HISTORICAL_REJECTED", "WALK_FORWARD_REJECTED", "REVIEW_REJECTED", "ROLLED_BACK"):
            continue
        ref = c["fusion_candidate_id"]
        events = FV.candidate_events(ctl.paths, ref)
        rb = next((v for k, v in reports.items() if k[1] == "fusion-challenger-" + ref.split("-")[1]), None)
        klass, analysis, (follow, why) = classify_candidate(st, events, rb["body"] if rb else None)
        out["recorded"] += _record(db, now, proto, c["candidate_id"], klass, dict(analysis, justification=why), follow, family=c["family"])
    return out


def _record(db, now, proto, cid, klass, analysis, follow, family=None):
    if db.execute("SELECT 1 FROM pm_failures WHERE candidate_id=? AND classification=?", (cid, klass)).fetchone():
        return 0
    if family:
        tries = db.execute("SELECT count(DISTINCT f.candidate_id) FROM pm_failures f JOIN pm_candidates c ON c.candidate_id=f.candidate_id WHERE c.family=?", (family,)).fetchone()[0]
        if tries + 1 > proto["promotion"]["max_attempts_per_mutation_family"] and follow in ("NEW_CANDIDATE", "MODIFIED_CANDIDATE"):
            analysis = dict(analysis, retry_budget=f"{tries + 1} failures in this mutation family exceed the budget of {proto['promotion']['max_attempts_per_mutation_family']}")
            follow = "STOP_RESEARCH"
    db.execute("INSERT INTO pm_failures(candidate_id,classification,analysis,follow_up,follow_up_ref,at_ms) VALUES(?,?,?,?,?,?)", (cid, klass, dump(analysis), follow, None, now))
    return 1
