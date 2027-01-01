"""Correction lineage: the explicit, auditable path from an observed decision to a proposal, an experiment and its fate, plus competing root-cause explanations.

Nothing here decides that anything improved and nothing writes outside this engine's own database. It
  * gives every correction proposal a lifecycle with explicit legal transitions (an impossible transition is an incident, never a record),
  * mirrors the consuming engine's own, append-only proposal events (the consumer is the authority on what it did),
  * records every link as EXPLICIT (an identifier that both sides store) or INFERRED_ASSOCIATION (a plausibility match). Inferred links are shown but never counted as a verified
    autonomous correction,
  * classifies each proposal's current standing without ever calling an idea 'improved' on its own authority,
  * writes a root-cause analysis that keeps the competing explanations side by side with what would tell them apart."""
import json

import database as D
import sources as S
from configuration import B, canonical, digest

POLICY = dict(version="de-lineage-v1", consumer_expected_within_ms=3 * 24 * 3600 * 1000, max_pattern_refs=10, min_reviews_for_root_cause=5, edge_only_share_for_threshold=0.6, negative_ev_share_for_correct=0.6)

TERMINAL = {"INCOMPATIBLE", "DUPLICATE", "REJECTED_WITH_REASON", "REJECTED", "ROLLED_BACK", "EXPIRED", "SUPERSEDED", "SCREENED_OUT"}
TRANSITIONS = {
    "PROPOSED": {"UNDER_REVIEW", "WAITING_FOR_EVIDENCE", "EXPIRED", "SUPERSEDED", "SCREENED_OUT"},
    "WAITING_FOR_EVIDENCE": {"UNDER_REVIEW", "EXPIRED", "SUPERSEDED"},
    "UNDER_REVIEW": {"INCOMPATIBLE", "DUPLICATE", "REJECTED_WITH_REASON", "ACCEPTED_FOR_EXPERIMENT", "WAITING_FOR_EVIDENCE", "EXPIRED"},
    "ACCEPTED_FOR_EXPERIMENT": {"BACKTESTING", "INCOMPATIBLE", "DUPLICATE", "EXPIRED"},
    "BACKTESTING": {"WALK_FORWARD", "SHADOW_TESTING", "REJECTED"},
    "WALK_FORWARD": {"SHADOW_TESTING", "REJECTED"},
    "SHADOW_TESTING": {"INDEPENDENT_REVIEW", "REJECTED"},
    "INDEPENDENT_REVIEW": {"PROMOTION_ELIGIBLE", "PROMOTED", "REJECTED", "SHADOW_TESTING"},
    "PROMOTION_ELIGIBLE": {"PROMOTED", "REJECTED"},
    "PROMOTED": {"ROLLED_BACK", "SUPERSEDED"},
}
STATES = sorted(set(TRANSITIONS) | {t for v in TRANSITIONS.values() for t in v})
CONSUMER_STATE = {"DISCOVERED": None, "UNDER_REVIEW": "UNDER_REVIEW"}      # the consumer's own DISCOVERED receipt is kept as a link, not a state


# ---- lifecycle -------------------------------------------------------------------------------------------------------------------
def current_state(db, pid):
    r = db.execute("SELECT state FROM proposal_events WHERE proposal_id=? ORDER BY event_id DESC LIMIT 1", (pid,)).fetchone()
    return r[0] if r else None


def apply_state(eng, pid, state, at, reason, ref):
    """Append `state` if it is a legal next step. Returns True when recorded. An illegal step is an incident, not a record."""
    cur = current_state(eng.db, pid)
    if cur == state or eng.db.execute("SELECT 1 FROM proposal_events WHERE proposal_id=? AND state=?", (pid, state)).fetchone():
        return False
    if cur is None and state != "PROPOSED":
        raise ValueError("a proposal's lifecycle starts with PROPOSED")
    if cur is not None and state not in TRANSITIONS.get(cur, set()):
        D.incident(eng.db, at, "lineage_illegal_transition", pid, f"{cur} -> {state} is not a legal step (source {ref})", klass="DATA")
        return False
    eng.db.execute("INSERT INTO proposal_events(proposal_id,state,at_ms,reason,source_ref) VALUES(?,?,?,?,?)", (pid, state, int(at), (reason or "")[:500] or None, ref))
    return True


def link(eng, now, pid, stage, kind, ref, basis, source_ref, body=None):
    return eng.db.execute("INSERT OR IGNORE INTO lineage_links(proposal_id,stage,ref_kind,ref_id,basis,source_ref,at_ms,body) VALUES(?,?,?,?,?,?,?,?)",
                          (pid, stage, kind, str(ref), basis, source_ref, int(now), canonical(body) if body is not None else None)).rowcount


def _direction(change):
    a, b = change
    return 1 if b > a else -1


def sync(eng, now):
    """Idempotent. Mirrors consumer events, records explicit and inferred links and classifies every proposal."""
    out = dict(proposals=0, states_added=0, explicit_links=0, inferred_links=0, illegal=0, consumer_supported=None)
    fc = S.fusion_correction(eng.paths.fusion_db)
    out["consumer_supported"] = fc["supported"] if fc["available"] else None
    inc_before = eng.db.execute("SELECT count(*) FROM de_incidents WHERE kind='lineage_illegal_transition'").fetchone()[0]
    with D.tx(eng.db):
        for p in eng.db.execute("SELECT * FROM correction_proposals ORDER BY created_ms,proposal_id").fetchall():
            pid = p["proposal_id"]
            out["proposals"] += 1
            if current_state(eng.db, pid) is None:
                apply_state(eng, pid, "PROPOSED", p["created_ms"], "published to the research inbox" if p["status"] == "PROPOSED" else "recorded; screened before publication" if p["status"] == "SCREENED_OUT"
                            else "published as research-only (outside the authorised bounds)", f"correction_proposals:{pid}")
                out["states_added"] += 1
            q = eng.db.execute("SELECT q.question_id,q.pattern_id,q.created_ms FROM research_questions q WHERE q.question_id=?", (p["question_id"],)).fetchone()
            if q:
                out["explicit_links"] += link(eng, now, pid, "RESEARCH_QUESTION", "research_question", q["question_id"], "EXPLICIT", f"research_questions:{q['question_id']}")
                members = [r[0] for r in eng.db.execute("SELECT review_id FROM pattern_members WHERE pattern_id=? ORDER BY review_id", (q["pattern_id"],))]
                out["explicit_links"] += link(eng, now, pid, "RECURRING_PATTERN", "pattern", q["pattern_id"], "EXPLICIT", f"patterns:{q['pattern_id']}",
                                              dict(member_decisions=len(members), first_decisions=members[:POLICY["max_pattern_refs"]]))
            if p["status"] == "SCREENED_OUT":
                out["states_added"] += apply_state(eng, pid, "SCREENED_OUT", p["created_ms"], "no recorded blocking condition of the pattern's decisions can be influenced by this parameter (causal-order screen); it was never published", f"correction_proposals:{pid}")
            if p["status"] == "EXPIRED":
                out["states_added"] += apply_state(eng, pid, "EXPIRED", now, "the proposal's validity window ended", f"correction_proposals:{pid}")
            if not fc["supported"]:
                continue
            for e in [e for e in fc["proposal_events"] if e["proposal_id"] == pid]:
                ref = f"fusion_proposal_events:{e['event_id']}"
                out["explicit_links"] += link(eng, now, pid, "CONSUMER_RECEIPT", "fusion_proposal_event", e["event_id"], "EXPLICIT", ref, dict(state=e["state"], at_ms=e["at_ms"]))
                st = CONSUMER_STATE.get(e["state"], e["state"])
                if st is not None and st in STATES:
                    out["states_added"] += apply_state(eng, pid, st, e["at_ms"], e["reason"], ref)
            for o in [o for o in fc["origins"] if o["proposal_id"] == pid]:
                cid = o["candidate_id"]
                out["explicit_links"] += link(eng, now, pid, "CANDIDATE", "fusion_candidate", cid, "EXPLICIT", f"fusion_candidate_origin:{cid}", dict(origin=o["origin"]))
                for ev in fc["candidate_events"].get(cid, []):
                    out["explicit_links"] += link(eng, now, pid, ev["stage"], "fusion_candidate_event", ev["event_id"], "EXPLICIT", f"fusion_candidate_events:{ev['event_id']}",
                                                  dict(verdict=ev["verdict"], evidence_class=ev["evidence_class"], at_ms=ev["at_ms"]))
            # plausibility-only matches: an existing candidate with the same parameter and direction but no recorded origin. Shown, never counted.
            try:
                changes = json.loads(p["changes"])
            except ValueError:
                changes = {}
            linked = {o["candidate_id"] for o in fc["origins"]}      # any recorded origin settles where a candidate came from: only legacy candidates without one can be inferred
            for cid, c in fc["candidates"].items():
                if cid in linked:
                    continue
                try:
                    mut = json.loads(c["mutation"])
                except ValueError:
                    continue
                if any(k in mut and _direction(changes[k]) == _direction(mut[k]) for k in changes):
                    out["inferred_links"] += link(eng, now, pid, "CANDIDATE", "fusion_candidate", cid, "INFERRED_ASSOCIATION", f"fusion_candidates:{cid}",
                                                  dict(note="same parameter and direction; the candidate carries no proposal identifier, so a causal link is not established"))
        out["illegal"] = eng.db.execute("SELECT count(*) FROM de_incidents WHERE kind='lineage_illegal_transition'").fetchone()[0] - inc_before
        classify_all(eng, now)
        out["statuses"] = reconcile_statuses(eng, now)
    return out


# ---- one current status everywhere ------------------------------------------------------------------------------------------------
# The consumer's events are the authority on what happened to a proposal. correction_proposals.status and research_questions.status are this engine's OWN derived columns; they are
# advanced from those events so that no representation still says PROPOSED / OPEN after the consumer has rejected the proposal. The original rows are never deleted and the
# append-only proposal_events keep the whole history.
REJECTED_BY_CONSUMER = {"REJECTED_WITH_REASON", "REJECTED", "ROLLED_BACK"}      # an experiment the consumer tried (or screened) and turned down on its merits
PROCEDURAL_CLOSE = {"INCOMPATIBLE", "DUPLICATE", "SUPERSEDED", "EXPIRED"}       # closed for a reason that says nothing about the idea itself
IN_PROGRESS = {"ACCEPTED_FOR_EXPERIMENT", "BACKTESTING", "WALK_FORWARD", "SHADOW_TESTING", "INDEPENDENT_REVIEW", "PROMOTION_ELIGIBLE", "PROMOTED"}


def proposal_status(eng, pid, original):
    cur = current_state(eng.db, pid)
    if cur is None or cur in ("PROPOSED",):
        return original if original in ("PROPOSED", "RESEARCH_ONLY", "SCREENED_OUT") else "PROPOSED"
    return cur


def rejected_directions(eng):
    """{(parameter, direction)} for every proposal the consumer has rejected, whether or not a formal candidate was ever created. This is what keeps a screened-out proposal from being
    proposed again and again from the same unchanged evidence."""
    out = set()
    for p in eng.db.execute("SELECT proposal_id,changes FROM correction_proposals").fetchall():
        if current_state(eng.db, p["proposal_id"]) not in REJECTED_BY_CONSUMER:
            continue
        try:
            for k, (a, b) in json.loads(p["changes"]).items():
                out.add((k, 1 if b > a else -1))
        except (ValueError, TypeError):
            continue
    return out


def reconcile_statuses(eng, now):
    """Idempotent. Advances the derived status columns and closes a research question only through an explicit append-only resolution."""
    out = dict(proposals_updated=0, questions_resolved=0)
    for p in eng.db.execute("SELECT proposal_id,status FROM correction_proposals").fetchall():
        want = proposal_status(eng, p["proposal_id"], p["status"])
        if want != p["status"]:
            eng.db.execute("UPDATE correction_proposals SET status=? WHERE proposal_id=?", (want, p["proposal_id"]))
            out["proposals_updated"] += 1
    for q in eng.db.execute("SELECT question_id,status FROM research_questions WHERE status IN ('OPEN','TESTING')").fetchall():
        props = eng.db.execute("SELECT proposal_id FROM correction_proposals WHERE question_id=? ORDER BY proposal_id", (q["question_id"],)).fetchall()
        states = {r[0]: current_state(eng.db, r[0]) for r in props}
        if not states or any(s is None or s in IN_PROGRESS or s in ("PROPOSED", "UNDER_REVIEW", "WAITING_FOR_EVIDENCE") for s in states.values()):
            if any(s in IN_PROGRESS for s in states.values()) and q["status"] == "OPEN":
                eng.db.execute("UPDATE research_questions SET status='TESTING' WHERE question_id=?", (q["question_id"],))
            continue
        rejected = [k for k, s in states.items() if s in REJECTED_BY_CONSUMER]
        if states and all(s == "SCREENED_OUT" for s in states.values()):
            disposition, nxt, status = "NO_REACHABLE_CORRECTION", "INVESTIGATE_BINDING_BLOCKER", "CLOSED_NO_REACHABLE_CORRECTION"
        elif rejected:
            disposition, nxt, status = "PROPOSALS_REJECTED", "FOLLOW_UP_REQUIRED", "CLOSED_PROPOSALS_REJECTED"
        elif any(s == "EXPIRED" for s in states.values()):
            disposition, nxt, status = "PROPOSALS_EXPIRED", "WAIT_FOR_NEW_EVIDENCE", "CLOSED_EXPIRED"
        else:
            disposition, nxt, status = "PROPOSALS_PROCEDURALLY_CLOSED", "WAIT_FOR_NEW_EVIDENCE", "CLOSED_PROCEDURAL"
        refs = [r[0] for r in eng.db.execute("SELECT source_ref FROM proposal_events WHERE proposal_id IN (%s) ORDER BY event_id" % ",".join("?" * len(states)), list(states))]
        detail = dict(proposal_states=states, note=("the consumer rejected every proposal; the follow-up is registered by the promotion controller from the same consumer events, and this question may be reopened only with new independent evidence"
                                                    if nxt == "FOLLOW_UP_REQUIRED" else "no proposal of this question is still under consideration"))
        eng.db.execute("INSERT OR IGNORE INTO question_resolutions(question_id,at_ms,disposition,next_action,detail,source_refs) VALUES(?,?,?,?,?,?)",
                       (q["question_id"], int(now), disposition, nxt, canonical(detail), canonical(refs)))
        eng.db.execute("UPDATE research_questions SET status=?,closed_ms=? WHERE question_id=?", (status, int(now), q["question_id"]))
        out["questions_resolved"] += 1
    return out


# ---- classification ---------------------------------------------------------------------------------------------------------------
STANDING = {"PROPOSED": "PROPOSAL_ONLY", "WAITING_FOR_EVIDENCE": "PROPOSAL_ONLY", "UNDER_REVIEW": "PROPOSAL_ONLY",
            "ACCEPTED_FOR_EXPERIMENT": "UNDER_EXPERIMENT", "BACKTESTING": "UNDER_EXPERIMENT", "WALK_FORWARD": "UNDER_EXPERIMENT",
            "SHADOW_TESTING": "SHADOW_TESTING", "INDEPENDENT_REVIEW": "SHADOW_TESTING",
            "PROMOTION_ELIGIBLE": "INDEPENDENTLY_VALIDATED_NOT_PROMOTED", "PROMOTED": "PROMOTED_ISOLATED", "ROLLED_BACK": "ROLLED_BACK"}


def standing(state):
    if state in TERMINAL and state != "ROLLED_BACK":
        return "CLOSED_WITHOUT_IMPROVEMENT"
    return STANDING.get(state, "UNKNOWN")


def classify_all(eng, now):
    for r in eng.db.execute("SELECT proposal_id FROM correction_proposals").fetchall():
        st = current_state(eng.db, r[0])
        if st:
            eng.db.execute("INSERT OR IGNORE INTO improvement_classifications(subject_kind,subject_id,classification,at_ms,basis,body) VALUES('PROPOSAL',?,?,?,?,?)",
                           (r[0], standing(st), int(now), "EXPLICIT_LIFECYCLE", canonical(dict(state=st))))


def ledger(eng, pid):
    """The complete, ordered record for one proposal, each entry marked EXPLICIT or INFERRED_ASSOCIATION."""
    return dict(proposal_id=pid, states=[dict(r) for r in eng.db.execute("SELECT state,at_ms,reason,source_ref FROM proposal_events WHERE proposal_id=? ORDER BY event_id", (pid,))],
                links=[dict(r, body=json.loads(r["body"]) if r["body"] else None) for r in eng.db.execute("SELECT stage,ref_kind,ref_id,basis,source_ref,at_ms,body FROM lineage_links WHERE proposal_id=? ORDER BY link_id", (pid,))])


CHAIN_STAGES = ["OPPORTUNITY", "DECISION", "FINANCIAL_OUTCOME", "DECISION_QUALITY", "MISTAKE", "ROOT_CAUSE", "CORRECTION_PROPOSAL", "CHALLENGER_EXPERIMENT", "HISTORICAL_TESTING",
                "WALK_FORWARD", "PROSPECTIVE_SHADOW", "INDEPENDENT_VALIDATION", "PROMOTION_OR_REJECTION", "POST_PROMOTION", "ROLLBACK_OR_CORRECTION"]
# which published stage a consumer-side stage or lifecycle state evidences. Matching is by the identifier-bearing record, never by timing.
_EVIDENCE_STAGE = (("HISTORIC", "HISTORICAL_TESTING"), ("SCREEN", "HISTORICAL_TESTING"), ("BACKTEST", "HISTORICAL_TESTING"), ("WALK", "WALK_FORWARD"), ("SHADOW", "PROSPECTIVE_SHADOW"),
                   ("PROSPECT", "PROSPECTIVE_SHADOW"), ("INDEPENDENT", "INDEPENDENT_VALIDATION"), ("ROLLBACK", "ROLLBACK_OR_CORRECTION"), ("ROLLED", "ROLLBACK_OR_CORRECTION"),
                   ("PROMOT", "PROMOTION_OR_REJECTION"), ("REJECT", "PROMOTION_OR_REJECTION"))
MAX_CHAIN_DECISIONS = 10


def _stage_of(text):
    t = str(text or "").upper()
    for needle, stage in _EVIDENCE_STAGE:
        if needle in t:
            return stage
    return None


def chain(eng, pid):
    """The end-to-end chain for one proposal, built only from records that carry the identifiers of both neighbours (pattern membership, research question, proposal events,
    explicit consumer links). A stage with no supporting record is reported as NOT_RECORDED with the dependency that is missing; nothing is inferred from timing or similarity."""
    p = eng.db.execute("SELECT proposal_id,question_id,experiment_id,created_ms,status FROM correction_proposals WHERE proposal_id=?", (pid,)).fetchone()
    if not p:
        return None
    q = eng.db.execute("SELECT question_id,pattern_id FROM research_questions WHERE question_id=?", (p["question_id"],)).fetchone()
    pat = eng.db.execute("SELECT pattern_id,kind,state,evidence_class,occurrence_count,independent_count FROM patterns WHERE pattern_id=?", (q["pattern_id"],)).fetchone() if q else None
    members = [r[0] for r in eng.db.execute("SELECT review_id FROM pattern_members WHERE pattern_id=? ORDER BY review_id", (q["pattern_id"],))] if q else []
    reviews = []
    for rid in members[:MAX_CHAIN_DECISIONS]:
        r = eng.db.execute("SELECT review_id,source_engine,portfolio_id,source_decision_id,policy_id,asset,slot,target_ms,decided_ms,action FROM decision_reviews WHERE review_id=?", (rid,)).fetchone()
        e = eng.db.execute("SELECT financial_outcome,quality,realized_net_usd,evaluated_ms,evidence_provenance FROM decision_evaluations WHERE review_id=? ORDER BY rev DESC LIMIT 1", (rid,)).fetchone()
        o = eng.db.execute("SELECT opportunity_id FROM outcome_links WHERE review_id=? AND opportunity_id IS NOT NULL ORDER BY rev DESC LIMIT 1", (rid,)).fetchone()
        if r:
            reviews.append(dict(r, opportunity_id=o[0] if o else None, financial_outcome=e["financial_outcome"] if e else None, quality=e["quality"] if e else None,
                                realized_net_usd=e["realized_net_usd"] if e else None, evaluated_ms=e["evaluated_ms"] if e else None, evidence_provenance=e["evidence_provenance"] if e else None))
    rcs = [dict(analysis_id=r["analysis_id"], at_ms=r["at_ms"]) for r in eng.db.execute("SELECT analysis_id,at_ms FROM root_cause_analyses WHERE question_id=? ORDER BY analysis_id", (p["question_id"],))]
    events = [dict(r) for r in eng.db.execute("SELECT state,at_ms,reason,source_ref FROM proposal_events WHERE proposal_id=? ORDER BY event_id", (pid,))]
    links = [dict(r) for r in eng.db.execute("SELECT stage,ref_kind,ref_id,basis,source_ref,at_ms FROM lineage_links WHERE proposal_id=? ORDER BY link_id", (pid,))]
    explicit = [l for l in links if l["basis"] == "EXPLICIT"]
    stages = {s: dict(stage=s, status="NOT_RECORDED", evidence=[], missing=None) for s in CHAIN_STAGES}

    def hit(stage, **ev):
        stages[stage]["status"] = "RECORDED"
        stages[stage]["evidence"].append(ev)

    for r in reviews:
        if r["opportunity_id"] or r["slot"] is not None:
            hit("OPPORTUNITY", review_id=r["review_id"], opportunity_id=r["opportunity_id"], asset=r["asset"], slot=r["slot"], target_ms=r["target_ms"])
        hit("DECISION", review_id=r["review_id"], decision_id=r["source_decision_id"], engine=r["source_engine"], portfolio_id=r["portfolio_id"], policy_id=r["policy_id"], decided_ms=r["decided_ms"], action=r["action"])
        if r["financial_outcome"]:
            hit("FINANCIAL_OUTCOME", review_id=r["review_id"], outcome=r["financial_outcome"], realized_net_usd=r["realized_net_usd"], at_ms=r["evaluated_ms"], evidence_class=r["evidence_provenance"])
            hit("DECISION_QUALITY", review_id=r["review_id"], quality=r["quality"], at_ms=r["evaluated_ms"])
    if pat:
        hit("MISTAKE", pattern_id=pat["pattern_id"], kind=pat["kind"], state=pat["state"], independent=pat["independent_count"], occurrences=pat["occurrence_count"], evidence_class=pat["evidence_class"])
    for rc in rcs:
        hit("ROOT_CAUSE", **rc)
    hit("CORRECTION_PROPOSAL", proposal_id=pid, question_id=p["question_id"], created_ms=p["created_ms"], status=p["status"])
    for l in explicit:
        if l["ref_kind"] == "fusion_candidate":
            hit("CHALLENGER_EXPERIMENT", challenger_id=l["ref_id"], source_ref=l["source_ref"], at_ms=l["at_ms"])
        elif l["ref_kind"] == "fusion_candidate_event":
            st = _stage_of(l["stage"])
            if st:
                hit(st, event_id=l["ref_id"], source_ref=l["source_ref"], at_ms=l["at_ms"], source_stage=l["stage"])
    for e in events:
        st = _stage_of(e["state"])
        if st and e["state"] not in ("PROPOSED",):
            hit(st, state=e["state"], at_ms=e["at_ms"], source_ref=e["source_ref"], reason=e["reason"])
    if p["experiment_id"]:
        hit("CHALLENGER_EXPERIMENT", experiment_id=p["experiment_id"], source_ref=f"correction_proposals:{pid}")
    needs = {"OPPORTUNITY": "no reviewed decision is attached to this pattern", "DECISION": "no reviewed decision is attached to this pattern", "FINANCIAL_OUTCOME": "no matured outcome has been evaluated",
             "DECISION_QUALITY": "no matured outcome has been evaluated", "MISTAKE": "the research question has no recurring pattern", "ROOT_CAUSE": "root-cause analysis needs at least %d reviewed decisions" % POLICY["min_reviews_for_root_cause"],
             "CHALLENGER_EXPERIMENT": "the consuming engine has recorded no challenger carrying this proposal's identifier", "HISTORICAL_TESTING": "no explicit historical-test record", "WALK_FORWARD": "no explicit walk-forward record",
             "PROSPECTIVE_SHADOW": "no explicit prospective-shadow record", "INDEPENDENT_VALIDATION": "no explicit independent-review record", "PROMOTION_OR_REJECTION": "not reached",
             "POST_PROMOTION": "no promoted champion carries this proposal's identifier (promotion records live in the promotion controller and are linked only by an explicit identifier)", "ROLLBACK_OR_CORRECTION": "no rollback or follow-on correction recorded"}
    for s in CHAIN_STAGES:
        if stages[s]["status"] == "NOT_RECORDED":
            stages[s]["missing"] = needs.get(s)
    state = current_state(eng.db, pid)
    rejected = [e for e in events if e["state"] in TERMINAL and e["state"] != "ROLLED_BACK"]
    return dict(proposal_id=pid, current_state=state, standing=standing(state) if state else None, stages=[stages[s] for s in CHAIN_STAGES], decisions_attached=len(members), decisions_listed=len(reviews),
                last_successful_transition=(dict(state=events[-1]["state"], at_ms=events[-1]["at_ms"]) if events else None),
                rejection_reason=(rejected[-1]["reason"] if rejected else None), retry_count=max(0, sum(1 for e in events if e["state"] == "UNDER_REVIEW") - 1),
                parent_proposal_id=None, parent_note="the engine does not record a parent proposal, so none is shown",
                missing_dependencies=[dict(stage=s, reason=stages[s]["missing"]) for s in CHAIN_STAGES if stages[s]["status"] == "NOT_RECORDED"],
                basis="Every recorded stage is supported by a record carrying the identifiers of both neighbours; nothing is inferred from timing or similarity.")


def verified_autonomous_corrections(eng):
    """Proposals whose chain is established only by explicit links AND that reached independent validation. Inferred links never count."""
    out = []
    for r in eng.db.execute("SELECT proposal_id FROM correction_proposals").fetchall():
        st = current_state(eng.db, r[0])
        if st in ("PROMOTION_ELIGIBLE", "PROMOTED", "ROLLED_BACK"):
            explicit = eng.db.execute("SELECT count(*) FROM lineage_links WHERE proposal_id=? AND basis='EXPLICIT' AND ref_kind='fusion_candidate'", (r[0],)).fetchone()[0]
            if explicit:
                out.append(r[0])
    return out


# ---- findings ---------------------------------------------------------------------------------------------------------------------
def findings(eng, now):
    out = []
    fc = S.fusion_correction(eng.paths.fusion_db)
    open_props = [r for r in eng.db.execute("SELECT proposal_id,created_ms,status FROM correction_proposals WHERE status IN ('PROPOSED')").fetchall() if current_state(eng.db, r["proposal_id"]) == "PROPOSED"]
    if fc["available"] and not fc["supported"] and open_props:
        out.append(dict(code="PROPOSAL_CONSUMER_NOT_DEPLOYED", severity="WATCH", detail=f"{len(open_props)} proposal(s) are waiting, but the deployed Fusion release has no proposal consumer. The correction loop is open until Fusion is upgraded."))
    elif fc["supported"]:
        late = [r["proposal_id"] for r in open_props if now - r["created_ms"] > POLICY["consumer_expected_within_ms"]]
        if late:
            out.append(dict(code="PROPOSAL_NOT_CONSUMED", severity="WATCH", detail=f"{len(late)} proposal(s) were published more than {POLICY['consumer_expected_within_ms'] // 3_600_000} h ago and the consumer has not recorded them: {', '.join(late[:3])}"))
    return out


# ---- root cause analysis ------------------------------------------------------------------------------------------------------------
def root_causes(eng, now):
    """Competing explanations for each abstention-type research question, each with what supports it, what contradicts it and the test that would discriminate. The leading
    explanation is named only when the stored evidence separates it clearly; otherwise the answer is UNRESOLVED."""
    made = 0
    with D.tx(eng.db):
        for q in eng.db.execute("SELECT question_id,pattern_id,body,independent_at_creation FROM research_questions").fetchall():
            body = json.loads(q["body"])
            if body.get("kind") not in ("EXCESSIVE_RESTRICTION", "CONSERVATISM_SIGNAL", "THRESHOLD_CANDIDATE"):
                continue
            key = (body.get("recurring_pattern") or {}).get("key", "")
            eng_name = key.split("|")[-1] if key.startswith("conservatism|") else None
            if eng_name:
                reviews = eng.db.execute("SELECT review_id FROM decision_reviews WHERE source_engine=? AND action='NO_TRADE'", (eng_name,)).fetchall()
            else:
                reviews = eng.db.execute("SELECT review_id FROM pattern_members WHERE pattern_id=?", (q["pattern_id"],)).fetchall()
            ids = [r[0] for r in reviews]
            if len(ids) < POLICY["min_reviews_for_root_cause"]:
                continue
            ev_digest = digest((q["question_id"], len(ids)))
            if eng.db.execute("SELECT 1 FROM root_cause_analyses WHERE question_id=? AND evidence_digest=?", (q["question_id"], ev_digest)).fetchone():
                continue
            a = _analyse(eng, ids)
            eng.db.execute("INSERT INTO root_cause_analyses(question_id,evidence_digest,at_ms,body) VALUES(?,?,?,?)", (q["question_id"], ev_digest, int(now), canonical(a)))
            made += 1
    return made


def _analyse(eng, ids):
    edge_only = neg_ev = both = 0
    alts = []
    for rid in ids:
        blocking = {r[0] for r in eng.db.execute("SELECT condition FROM abstention_conditions WHERE review_id=? AND blocking=1", (rid,))}
        has_neg = bool(blocking & {"NEGATIVE_EXPECTED_VALUE", "EDGE_DOES_NOT_COVER_COSTS"})
        has_edge = "EDGE_BELOW_MINIMUM" in blocking
        edge_only += has_edge and not has_neg
        neg_ev += has_neg and not has_edge
        both += has_edge and has_neg
        r = eng.db.execute("SELECT alt_net_usd FROM decision_evaluations WHERE review_id=? AND alt_net_usd IS NOT NULL ORDER BY rev DESC LIMIT 1", (rid,)).fetchone()
        if r:
            alts.append(r[0])
    n = len(ids)
    pos = sum(1 for x in alts if x > 0)
    mean_alt = sum(alts) / len(alts) if alts else None
    share_edge, share_neg = (edge_only / n), ((neg_ev + both) / n)
    h = []
    h.append(dict(id="THRESHOLD_TOO_STRICT", statement="The minimum-edge threshold rejects opportunities whose net expectation is positive.",
                  supporting=dict(edge_only_blockers=edge_only, settled_alternatives_positive=pos, of_settled=len(alts)),
                  contradicting=dict(blocked_by_negative_expected_value=neg_ev + both),
                  test="replay a lower threshold over the whole eligible opportunity set; it matters only if the expectation is positive when the edge condition clears"))
    h.append(dict(id="ABSTENTION_CORRECT_EX_ANTE", statement="The stored expectation was negative, so abstaining was right at decision time and favourable outcomes are chance unless forecasts are biased.",
                  supporting=dict(blocked_by_negative_expected_value=neg_ev + both, share=round(share_neg, 3)),
                  contradicting=dict(edge_only_blockers=edge_only),
                  test="a calibration test of the forecast probabilities on these opportunities: a systematic under-statement of confidence would contradict this"))
    ca = None
    try:
        import publish
        ca = publish.cost_accuracy(eng)
    except Exception:
        ca = None
    h.append(dict(id="COST_ESTIMATE_TOO_HIGH", statement="Estimated costs exceed realised costs, so expectation is understated.",
                  supporting=dict(cost_accuracy=ca), contradicting={}, test="compare estimated and realised costs on executed trades; a persistent positive bias supports this",
                  status="TESTED" if ca and ca.get("n") else "NOT_TESTABLE_WITH_STORED_EVIDENCE"))
    h.append(dict(id="FAVOURABLE_MARKET_COINCIDENCE", statement="The profitable alternatives reflect a market phase rather than a mispriced rule.", supporting=dict(settled_alternatives=len(alts)), contradicting={},
                  test="the profit pattern must hold across independent regimes and time windows, which requires the Market Regime engine's labels on these opportunities", status="NOT_TESTABLE_WITH_STORED_EVIDENCE"))
    leading = "UNRESOLVED"
    if share_edge >= POLICY["edge_only_share_for_threshold"] and mean_alt is not None and mean_alt > 0:
        leading = "THRESHOLD_TOO_STRICT"
    elif share_neg >= POLICY["negative_ev_share_for_correct"]:
        leading = "ABSTENTION_CORRECT_EX_ANTE"
    return dict(version=POLICY["version"], reviews=n, settled_alternatives=len(alts), mean_settled_alternative_usd=None if mean_alt is None else round(mean_alt, 4), explanations=h, leading_explanation=leading,
                note="a leading explanation is a working hypothesis for the next experiment, never a finding; 'UNRESOLVED' means the stored evidence does not separate the competing explanations")
