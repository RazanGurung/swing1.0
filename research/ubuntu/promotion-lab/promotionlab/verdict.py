"""Independent self-improvement verification. A verdict is derived from recorded evidence only, and 'verified autonomous improvement' needs post-promotion evidence from the independent evaluator
plus an autonomous origin with no human intervention recorded against the change. Passing tests, a promotion, or a profitable trade never produces it."""
import json

from . import fusionview as FV
from . import lifecycle as LC
from .config import dump

ORIGINS = ("AUTONOMOUS", "USER_DIRECTED", "CLAUDE_IMPLEMENTED", "CODEX_OPERATIONAL", "MANUAL_CONFIGURATION", "INFRASTRUCTURE_REPAIR", "EXTERNAL_CHANGE", "UNKNOWN_ORIGIN")
VERDICTS = ("NO_AUTONOMOUS_CHANGE", "LEARNING_IN_PROGRESS", "CORRECTION_PROPOSED", "CORRECTION_TESTED", "CORRECTION_REJECTED", "CHALLENGER_VALIDATED", "AUTOMATIC_PROMOTION_COMPLETED",
            "POST_PROMOTION_EVIDENCE_PENDING", "VERIFIED_AUTONOMOUS_IMPROVEMENT", "NO_MEASURABLE_IMPROVEMENT", "AUTONOMOUS_REGRESSION", "AUTOMATIC_ROLLBACK_COMPLETED", "INSUFFICIENT_EVIDENCE")
PRECEDENCE = ("VERIFIED_AUTONOMOUS_IMPROVEMENT", "AUTONOMOUS_REGRESSION", "AUTOMATIC_ROLLBACK_COMPLETED", "NO_MEASURABLE_IMPROVEMENT", "AUTOMATIC_PROMOTION_COMPLETED", "POST_PROMOTION_EVIDENCE_PENDING",
              "CHALLENGER_VALIDATED", "LEARNING_IN_PROGRESS", "INSUFFICIENT_EVIDENCE", "CORRECTION_TESTED", "CORRECTION_REJECTED", "CORRECTION_PROPOSED", "NO_AUTONOMOUS_CHANGE")
PLAIN = {
    "NO_AUTONOMOUS_CHANGE": "JEV has not changed any policy on its own yet.",
    "CORRECTION_PROPOSED": "JEV has proposed corrections, none has been tested enough to matter yet.",
    "CORRECTION_REJECTED": "JEV tried corrections and its own tests rejected them. Nothing changed.",
    "CORRECTION_TESTED": "JEV is testing corrections.",
    "LEARNING_IN_PROGRESS": "JEV is testing corrections in shadow and collecting prospective evidence. No improvement is established.",
    "INSUFFICIENT_EVIDENCE": "A correction is waiting for more independent evidence.",
    "CHALLENGER_VALIDATED": "A correction passed independent validation and is eligible for paper promotion.",
    "AUTOMATIC_PROMOTION_COMPLETED": "A validated correction became Fusion's paper policy. Its effect is not measured yet.",
    "POST_PROMOTION_EVIDENCE_PENDING": "A promoted policy is running. There is not yet enough independent post-promotion evidence to say whether it helped.",
    "VERIFIED_AUTONOMOUS_IMPROVEMENT": "A policy JEV adopted on its own measurably beat its predecessor in independent post-promotion evidence.",
    "NO_MEASURABLE_IMPROVEMENT": "A promoted policy shows no measurable improvement over its predecessor.",
    "AUTONOMOUS_REGRESSION": "A promoted policy is performing worse than its predecessor.",
    "AUTOMATIC_ROLLBACK_COMPLETED": "A promoted policy deteriorated and JEV restored the previous one.",
}


def candidate_verdict(ctl, cid, fs, reports):
    st = LC.current(ctl.db, cid)
    if st is None:
        return "NO_AUTONOMOUS_CHANGE", {}
    if st == "ROLLED_BACK":
        return "AUTOMATIC_ROLLBACK_COMPLETED", {}
    if st in ("HISTORICAL_REJECTED", "WALK_FORWARD_REJECTED", "HOLDOUT_REJECTED", "REVIEW_REJECTED", "INELIGIBLE", "DUPLICATE", "RETIRED"):
        return "CORRECTION_REJECTED", {}
    if st in ("RESEARCH_ONLY", "DISCOVERED", "EVIDENCE_SCREENING", "CANDIDATE_CREATED"):
        return "CORRECTION_PROPOSED", {}
    if st == "INSUFFICIENT_EVIDENCE":
        return "INSUFFICIENT_EVIDENCE", {}
    if st in ("HISTORICAL_SCREENING", "WALK_FORWARD_TESTING", "HOLDOUT_TESTING", "AWAITING_PROSPECTIVE_SHADOW", "PROSPECTIVE_SHADOW_RUNNING"):
        return "LEARNING_IN_PROGRESS", {}
    if st in ("INDEPENDENT_REVIEW", "PROMOTION_ELIGIBLE"):
        return "CHALLENGER_VALIDATED" if st == "PROMOTION_ELIGIBLE" else "LEARNING_IN_PROGRESS", {}
    # promoted: needs the evaluator's post-promotion comparison of this champion against its predecessor
    c = ctl.db.execute("SELECT origin,fusion_candidate_id FROM pm_candidates WHERE candidate_id=?", (cid,)).fetchone()
    human = ctl.db.execute("SELECT count(*) FROM pm_interventions WHERE ref=? AND origin<>'AUTONOMOUS'", (cid,)).fetchone()[0]
    if st == "DETERIORATION_DETECTED":
        return "AUTONOMOUS_REGRESSION", {}
    pf = "fusion-challenger-" + c["fusion_candidate_id"].split("-")[1] if c["fusion_candidate_id"] else None
    rep = next((v for k, v in reports.items() if k[0] == "MATCHED_SINCE_START" and k[1] == pf and k[2] == fs.get("previous")), None) if pf and fs.get("previous") else None
    m = ctl.proto["monitoring"]
    base = FV.promotion_baseline(ctl.paths, pf) if pf else None
    post = ((rep["body"].get("matched") or 0) - base["matched"]) if (rep and base is not None) else 0
    info = dict(origin=c["origin"], human_interventions=human, report=rep, post_promotion_matched=post, matched_at_promotion=base["matched"] if base else None)
    if not rep or base is None or post < m["min_post_promotion_matched_for_verified"]:
        return ("AUTOMATIC_PROMOTION_COMPLETED" if st in ("PAPER_ACTIVE", "PAPER_CANARY") else "POST_PROMOTION_EVIDENCE_PENDING"), info
    concl = rep["conclusion"]
    if concl == m["improvement_conclusion"]:
        autonomous = c["origin"] == "AUTONOMOUS" and human == 0
        receipt = bool(ctl.db.execute("SELECT 1 FROM pm_receipts r JOIN pm_requests q ON q.request_id=r.request_id WHERE q.candidate_id=? AND r.verified=1", (cid,)).fetchone())
        native = not ctl.db.execute("SELECT 1 FROM pm_requests WHERE candidate_id=?", (cid,)).fetchone()          # promoted by Fusion's own lifecycle, never by this controller
        if autonomous and (receipt or native):
            return "VERIFIED_AUTONOMOUS_IMPROVEMENT", info
        return "POST_PROMOTION_EVIDENCE_PENDING", dict(info, note="improvement measured, but origin or intervention record prevents an autonomous claim")
    if concl == m["rollback_conclusion"]:
        return "AUTONOMOUS_REGRESSION", info
    return "NO_MEASURABLE_IMPROVEMENT", info


def compute(ctl, fs, reports):
    per = {}
    for r in ctl.db.execute("SELECT candidate_id FROM pm_candidates ORDER BY created_ms").fetchall():
        v, info = candidate_verdict(ctl, r["candidate_id"], fs, reports)
        per[r["candidate_id"]] = v
        last = ctl.db.execute("SELECT verdict FROM pm_verdicts WHERE scope=? ORDER BY verdict_id DESC LIMIT 1", (r["candidate_id"],)).fetchone()
        if not last or last[0] != v:
            ctl.db.execute("INSERT OR IGNORE INTO pm_verdicts(at_ms,scope,verdict,body) VALUES(?,?,?,?)", (ctl.now, r["candidate_id"], v, dump(info)))
    overall = next((p for p in PRECEDENCE if p in per.values()), "NO_AUTONOMOUS_CHANGE")
    last = ctl.db.execute("SELECT verdict FROM pm_verdicts WHERE scope='OVERALL' ORDER BY verdict_id DESC LIMIT 1").fetchone()
    if not last or last[0] != overall:
        ctl.db.execute("INSERT OR IGNORE INTO pm_verdicts(at_ms,scope,verdict,body) VALUES(?,?,?,?)", (ctl.now, "OVERALL", overall, dump(dict(candidates=len(per)))))
    return dict(overall=overall, candidates=len(per))
