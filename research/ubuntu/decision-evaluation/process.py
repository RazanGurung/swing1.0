"""Self-review of the research process itself, from the engine's own lifecycle records. The question here is not 'what is wrong with a decision?' but 'is the way JEV investigates its decisions
working?': proposals that are all turned down, the same change proposed again and again, corrections that cannot reach what they target, questions that never reach an outcome, and challengers
that behave exactly like the policy they challenge.

Each finding states what was observed and the counts behind it; none concludes that anything should be changed. They are research questions about the method."""
import json

import lineage as L

VERSION = "de-process-v1"
POLICY = dict(min_judged=5, rejected_share=0.9, repeat_family=3, unreachable_family=3, stale_question_days=30, min_effect_decisions=20)


def _direction(change):
    a, b = change
    return 1 if b > a else -1


def findings(eng, now, fusion=None):
    out = []
    props = [dict(r) for r in eng.db.execute("SELECT proposal_id,question_id,changes,status,created_ms FROM correction_proposals").fetchall()]
    states = {p["proposal_id"]: L.current_state(eng.db, p["proposal_id"]) for p in props}
    judged = [p for p in props if states[p["proposal_id"]] in L.REJECTED_BY_CONSUMER | {"INCOMPATIBLE", "DUPLICATE", "ACCEPTED_FOR_EXPERIMENT", "BACKTESTING", "WALK_FORWARD", "SHADOW_TESTING",
                                                                                         "INDEPENDENT_REVIEW", "PROMOTION_ELIGIBLE", "PROMOTED"}]
    rejected = [p for p in judged if states[p["proposal_id"]] in L.REJECTED_BY_CONSUMER]
    if len(judged) >= POLICY["min_judged"] and len(rejected) / len(judged) >= POLICY["rejected_share"]:
        out.append(dict(key="ALL_PROPOSALS_REJECTED", observation=f"{len(rejected)} of {len(judged)} proposals the consumer has judged were rejected and none reached an experiment",
                        counts=dict(judged=len(judged), rejected=len(rejected)), refs=[p["proposal_id"] for p in rejected][:10], capability="screening proposals against the decision path before publishing (reach.screen) and generating hypotheses beyond threshold moves"))
    fam = {}
    for p in rejected:
        try:
            for k, ch in json.loads(p["changes"]).items():
                fam.setdefault((k, _direction(ch)), []).append(p["proposal_id"])
        except (ValueError, TypeError):
            continue
    for (param, d), ids in sorted(fam.items()):
        if len(ids) >= POLICY["repeat_family"]:
            out.append(dict(key=f"REPEATED_REJECTED_CHANGE|{param}|{d:+d}", observation=f"the same change ({param}, direction {d:+d}) was proposed {len(ids)} times and rejected every time",
                            counts=dict(proposals=len(ids)), refs=ids[:10], capability="a different hypothesis for the same observation, since this parameter has no demonstrated route to the target behaviour"))
    screened = {}
    for p in props:
        if states[p["proposal_id"]] == "SCREENED_OUT":
            try:
                for k in json.loads(p["changes"]):
                    screened.setdefault(k, []).append(p["proposal_id"])
            except (ValueError, TypeError):
                continue
    for param, ids in sorted(screened.items()):
        if len(ids) >= POLICY["unreachable_family"]:
            out.append(dict(key=f"UNREACHABLE_CORRECTION_FAMILY|{param}", observation=f"{len(ids)} proposals for {param} could not reach the condition that stopped the decisions they were meant to change",
                            counts=dict(proposals=len(ids)), refs=ids[:10], capability="an investigation of the binding condition itself (estimated movement, probability calibration, cost estimate, payoff asymmetry)"))
    day = 24 * 3600 * 1000
    stale = []
    for q in eng.db.execute("SELECT question_id,created_ms,body FROM research_questions WHERE status IN ('OPEN','TESTING')").fetchall():
        if now - q["created_ms"] > POLICY["stale_question_days"] * day and not eng.db.execute("SELECT 1 FROM question_resolutions WHERE question_id=?", (q["question_id"],)).fetchone():
            stale.append(q["question_id"])
    if stale:
        out.append(dict(key="QUESTIONS_WITHOUT_OUTCOME", observation=f"{len(stale)} research questions have been open for over {POLICY['stale_question_days']} days with no recorded outcome",
                        counts=dict(questions=len(stale)), refs=stale[:10], capability="a registered experiment or an explicit evidence wait for each open question"))
    if fusion and fusion.get("supported"):
        by = {}
        for e in fusion.get("effects", []):
            g = by.setdefault(e["change_digest"], [0, 0])
            g[0] += e["n"]
            g[1] += e["n"] if e["classification"] == "NO_DECISION_EFFECT" else 0
        for dg, (n, none) in sorted(by.items()):
            if n >= POLICY["min_effect_decisions"] and none == n:
                out.append(dict(key=f"NO_DECISION_EFFECT|{dg}", observation=f"a correction changed none of {n} recorded decisions when replayed against them",
                                counts=dict(decisions=n), refs=[dg], capability="a hypothesis whose parameter reaches the binding condition"))
    return out
