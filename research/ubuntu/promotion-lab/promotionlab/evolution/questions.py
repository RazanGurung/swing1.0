"""Research-question accountability: where every question stands, who owns the next step, and why it is still open or why it was closed.

A failed correction does not answer the question that led to it. Decision Evaluation closes a question when its proposals are rejected; the promotion controller records the failure; the follow-up
records a disposition. Each of those words is true in its own component, and none of them says whether the question was answered. This module reads them (read-only, derived) and states the
question's lifecycle state in one vocabulary, with the fields a person needs to see that nothing is silently stuck.

Rules this module holds to
  * DERIVED, never copied: a state is a function of records other components own plus the clock. Only a change of state is appended (ev_question_events); nothing is edited and nothing upstream
    is written. Running it twice records nothing twice.
  * Links are labelled. A link is EXPLICIT when a record names the other (a proposal naming its question, a resolution naming its group, a lineage naming its parent). `INFERRED` is reserved for a
    relationship nothing names; this version records EXPLICIT links only, and a failure that no record links to any question is reported as unlinked, never attached to one by guesswork.
  * A failed correction never closes a question by itself. A question is closed only by a disposition that says so (incumbent retained, research stopped) or by exhaustion (below), and always with
    the reason and the condition that would reopen it.
  * A nonterminal question always says: status, responsible component, latest investigation, latest evidence, remaining uncertainty, next permitted action, required evidence (with the exact
    shortfall when one is recorded), what would make it reconsidered, and when it last progressed. A question with no executable next step is flagged, never left merely 'open'.
  * Exhaustion is explicit. A question that needs a capability nobody has provided for `exhaust_after_ms` is closed as STOPPED_WITH_REASON naming the missing capability and what would
    reopen it. New progress (a new failure, a new disposition, new evidence) reopens it, recorded as REOPENED. Evidence requirements are never weakened to close a question faster."""
import json

from .. import db as DB
from ..config import digest, dump
from . import reconsider as RC
from . import store as ST

DAY_MS = 86_400_000
VERSION = "question-lifecycle-v1"
LIMITS = dict(stall_after_ms=14 * DAY_MS, exhaust_after_ms=90 * DAY_MS)

STATES = ("OPEN", "INVESTIGATING", "HYPOTHESES_GENERATED", "EXPERIMENT_PLANNED", "EXPERIMENT_RUNNING", "AWAITING_EVIDENCE", "ALTERNATIVE_REQUIRED", "REQUIRES_NEW_CAPABILITY",
          "AWAITING_REPLICATION", "AWAITING_PROSPECTIVE_VALIDATION", "RESOLVED_WITH_IMPROVEMENT", "RESOLVED_WITHOUT_IMPROVEMENT", "INCUMBENT_RETAINED", "STOPPED_WITH_REASON", "REOPENED")
TERMINAL = ("RESOLVED_WITH_IMPROVEMENT", "RESOLVED_WITHOUT_IMPROVEMENT", "INCUMBENT_RETAINED", "STOPPED_WITH_REASON")

# the existing research dispositions (promotionlab.evolution.taxonomy.DISPOSITIONS) -> lifecycle state
DISPOSITION_STATE = {"GENERATED_CANDIDATE": "EXPERIMENT_PLANNED", "PLANNED_CANDIDATE": "EXPERIMENT_PLANNED", "AWAITING_RECEIVER": "EXPERIMENT_PLANNED", "COLLECT_MORE_EVIDENCE": "AWAITING_EVIDENCE",
                     "WAIT_FOR_DATA_RECOVERY": "AWAITING_EVIDENCE", "REQUIRES_NEW_CAPABILITY": "REQUIRES_NEW_CAPABILITY", "RETAIN_INCUMBENT": "INCUMBENT_RETAINED", "STOP_RESEARCH": "STOPPED_WITH_REASON",
                     "RETEST": "ALTERNATIVE_REQUIRED"}
# what a lineage status of a generated alternative means for the question that spawned it
RESEARCH_STATE = {"CANDIDATE_GENERATED": "EXPERIMENT_PLANNED", "BEHAVIORAL_EFFECT_VERIFIED": "EXPERIMENT_PLANNED", "AWAITING_RECEIVER": "EXPERIMENT_PLANNED", "HISTORICAL_SCREENING": "EXPERIMENT_RUNNING",
                  "PROSPECTIVE_SHADOW_TESTING": "AWAITING_PROSPECTIVE_VALIDATION", "EXPERIMENT_FAILED": "ALTERNATIVE_REQUIRED"}
ACTIVE_ORDER = ("AWAITING_PROSPECTIVE_VALIDATION", "EXPERIMENT_RUNNING", "AWAITING_REPLICATION", "EXPERIMENT_PLANNED", "ALTERNATIVE_REQUIRED", "INVESTIGATING", "HYPOTHESES_GENERATED",
                "AWAITING_EVIDENCE", "REQUIRES_NEW_CAPABILITY", "OPEN", "INCUMBENT_RETAINED", "STOPPED_WITH_REASON")
OWNER = {"OPEN": "decision-evaluation (question owner)", "INVESTIGATING": "promotion-lab follow-up (evolution)", "HYPOTHESES_GENERATED": "promotion-lab follow-up (evolution)",
         "EXPERIMENT_PLANNED": "promotion-lab -> Fusion receiver (shadow challenger lifecycle)", "EXPERIMENT_RUNNING": "promotion-lab executor / replay engine",
         "AWAITING_EVIDENCE": "the evidence source named in required_evidence (Fusion settlement, evaluator)", "ALTERNATIVE_REQUIRED": "promotion-lab follow-up (evolution)",
         "REQUIRES_NEW_CAPABILITY": "capability owner (deployment / Codex): the research cannot proceed without it", "AWAITING_REPLICATION": "promotion-lab executor / replay engine",
         "AWAITING_PROSPECTIVE_VALIDATION": "the independent evaluator (prospective shadow, frozen protocol)", "REOPENED": "promotion-lab follow-up (evolution)"}
NEXT_ACTION = {"OPEN": "investigate the failures and proposals that belong to this question", "INVESTIGATING": "run the follow-up diagnosis on the recorded failure",
               "HYPOTHESES_GENERATED": "select the experiment with the highest expected information value within budget", "EXPERIMENT_PLANNED": "publish or run the planned experiment",
               "EXPERIMENT_RUNNING": "finish the running experiment (resumes from its last finished chunk)", "AWAITING_EVIDENCE": "re-run the diagnosis automatically when qualifying evidence arrives",
               "ALTERNATIVE_REQUIRED": "develop a materially different alternative; an equivalent retry is refused", "REQUIRES_NEW_CAPABILITY": "provide the missing capability, or accept exhaustion",
               "AWAITING_REPLICATION": "replicate on a window the discovery never saw", "AWAITING_PROSPECTIVE_VALIDATION": "wait for the protocol's prospective evidence; nothing earlier can validate it",
               "REOPENED": "re-investigate in light of the new evidence"}
DEFAULT_RECONSIDER = {"INCUMBENT_RETAINED": "new settled evidence changes the rejection audit, or the incumbent's binding condition changes",
                      "STOPPED_WITH_REASON": "a new failure, new evidence or a corrected implementation is recorded for this question",
                      "RESOLVED_WITHOUT_IMPROVEMENT": "the same failure returns, or new evidence contradicts the conclusion",
                      "RESOLVED_WITH_IMPROVEMENT": "post-promotion monitoring reports deterioration"}


def _j(x):
    try:
        return json.loads(x) if isinstance(x, str) else (x or {})
    except ValueError:
        return {}


def _de(paths):
    """Decision Evaluation's questions and proposals, read-only. (questions, proposals, note). An unreadable source is reported, never treated as 'no questions'."""
    p = getattr(paths, "decision_evaluation_db", None)
    if p is None:
        return {}, {}, "no Decision Evaluation database is configured"
    try:
        from pathlib import Path
        if not Path(p).exists():
            return {}, {}, "the Decision Evaluation database does not exist"
        db = DB.open_db(p, readonly=True)
    except Exception as e:
        return {}, {}, f"the Decision Evaluation database cannot be read: {type(e).__name__}: {e}"[:240]
    try:
        try:                                                       # the independent-opportunity count behind each question, when Decision Evaluation publishes patterns
            qs = {r["question_id"]: dict(r) for r in db.execute("SELECT q.question_id,q.created_ms,q.status,q.closed_ms,p.independent_count FROM research_questions q "
                                                                 "LEFT JOIN patterns p ON p.pattern_id=q.pattern_id")}
        except Exception:
            qs = {r["question_id"]: dict(r) for r in db.execute("SELECT question_id,created_ms,status,closed_ms FROM research_questions")}
        ps = {r["proposal_id"]: dict(r) for r in db.execute("SELECT proposal_id,question_id,status,changes FROM correction_proposals")}
        return qs, ps, None
    except Exception as e:
        return {}, {}, f"the Decision Evaluation schema is not as expected: {type(e).__name__}: {e}"[:240]
    finally:
        db.close()


def collect(db, paths):
    """question_id -> dict(source, source_status, opened_ms, failures[], links[], notes). Links carry their basis."""
    qs, props, note = _de(paths)
    questions, unlinked = {}, []
    group_q = {}
    for f in db.execute("SELECT * FROM pm_failures ORDER BY failure_id"):
        f = dict(f)
        cid = f["candidate_id"]
        pid = cid[3:] if cid.startswith("PC-") else None
        qid, basis, via = None, None, None
        if pid and pid in props:
            qid, basis, via = props[pid]["question_id"], "EXPLICIT", ("PROPOSAL", pid)
        elif pid:
            lin = db.execute("SELECT l.group_id,l.root_research_id FROM ev_proposals p JOIN ev_lineage l ON l.research_id=p.research_id WHERE p.proposal_id=?", (pid,)).fetchone()
            if lin and lin["group_id"]:
                qid, basis, via = "RQ-" + lin["group_id"], "EXPLICIT", ("RESEARCH", lin["root_research_id"])
        if qid is None:
            r = ST.latest_resolution(db, f["failure_id"])
            if r and r["group_id"]:
                qid, basis, via = "RQ-" + r["group_id"], "EXPLICIT", ("GROUP", r["group_id"])
        if qid is None:
            unlinked.append(f["failure_id"])
            continue
        q = questions.setdefault(qid, dict(question_id=qid, source="DECISION_EVALUATION" if qid in qs else "RESEARCH_GROUP", source_status=(qs.get(qid) or {}).get("status"),
                                           opened_ms=(qs.get(qid) or {}).get("created_ms"), failures=[], links=[], notes=[],
                                           independent=(qs.get(qid) or {}).get("independent_count")))
        q["failures"].append(f)
        q["links"].append((via[0], via[1], basis))
        q["links"].append(("FAILURE", str(f["failure_id"]), basis))
    for qid, row in qs.items():                                        # a question with no recorded failure is still a question
        questions.setdefault(qid, dict(question_id=qid, source="DECISION_EVALUATION", source_status=row["status"], opened_ms=row["created_ms"], failures=[], links=[], notes=[],
                                              independent=row.get("independent_count")))
        questions[qid]["links"] += [("PROPOSAL", p["proposal_id"], "EXPLICIT") for p in props.values() if p["question_id"] == qid]
    return questions, unlinked, note


def _effective(db, f):
    """The latest disposition of a failure; a failure covered by a group or recognised as a duplicate follows the group's representative."""
    r = ST.latest_resolution(db, f["failure_id"])
    if r is None:
        return None
    if r["disposition"] in ("COVERED_BY_GROUP", "DUPLICATE_PROPOSAL") and r["group_id"]:
        rep = db.execute("SELECT * FROM ev_resolutions WHERE group_id=? AND disposition NOT IN ('COVERED_BY_GROUP','DUPLICATE_PROPOSAL') ORDER BY resolution_id DESC LIMIT 1", (r["group_id"],)).fetchone()
        if rep:
            return dict(rep)
    return r


def _chain_state(db, research_id):
    """The state a generated alternative implies, following its descendants: a failed alternative with a successor is not 'alternative required'."""
    seen = 0
    rid = research_id
    while rid and seen < 20:
        kids = ST.children(db, rid)
        if not kids:
            return ST.status_of(db, rid), rid
        rid = kids[-1]["research_id"]
        seen += 1
    return None, research_id


def derive(db, q, now, limits=None):
    """The lifecycle record of one question: a pure function of the records and `now`."""
    limits = dict(LIMITS, **(limits or {}))
    fs = q["failures"]
    cands, details, last = [], [], q.get("opened_ms") or 0
    shortfall, reason, rq, needs, resolution_ms = [], None, None, [], 0
    generated = 0
    for f in fs:
        last = max(last, f["at_ms"])
        r = _effective(db, f)
        if r is None:
            cands.append("ALTERNATIVE_REQUIRED" if f["follow_up"] in ("NEW_CANDIDATE", "MODIFIED_CANDIDATE") else "INVESTIGATING")
            continue
        last = max(last, r["at_ms"])
        resolution_ms = max(resolution_ms, r["at_ms"])
        d = _j(r["detail"])
        details.append(dict(failure_id=f["failure_id"], disposition=r["disposition"], at_ms=r["at_ms"], reason=d.get("reason")))
        reason = reason or d.get("reason")
        rq = rq or d.get("research_question")
        needs += d.get("needs") or []
        shortfall += d.get("shortfall") or []
        st = DISPOSITION_STATE.get(r["disposition"], "INVESTIGATING")
        if r["disposition"] == "GENERATED_CANDIDATE" and r["research_id"]:
            status, rid = _chain_state(db, r["research_id"])
            if status:
                st = RESEARCH_STATE.get(status, st)
                ev = db.execute("SELECT max(at_ms) FROM ev_events WHERE research_id=?", (rid,)).fetchone()[0]
                last = max(last, ev or 0)
            cand = db.execute("SELECT l.candidate_id FROM ev_lineage l WHERE l.research_id=?", (rid,)).fetchone()
            if cand and cand[0]:
                cs = db.execute("SELECT to_state FROM pm_transitions WHERE candidate_id=? ORDER BY event_id DESC LIMIT 1", (cand[0],)).fetchone()
                if cs and cs[0] in ("PAPER_CANARY", "PAPER_ACTIVE", "MONITORING"):
                    st = "RESOLVED_WITH_IMPROVEMENT"
        cands.append(st)
    if fs:                                                                 # attempts are counted from the whole record, so a later retention does not erase that an alternative was tried
        marks = ",".join("?" * len(fs))
        generated = db.execute(f"SELECT count(DISTINCT coalesce(research_id, resolution_id)) FROM ev_resolutions WHERE disposition='GENERATED_CANDIDATE' AND failure_id IN ({marks})",
                               [f["failure_id"] for f in fs]).fetchone()[0]
    if not fs:
        src = q.get("source_status")
        cands.append({"TESTING": "EXPERIMENT_RUNNING"}.get(src, "ALTERNATIVE_REQUIRED" if (src or "").startswith("CLOSED_PROPOSALS_REJECTED") else "OPEN"))
    state = next((s for s in ACTIVE_ORDER + ("RESOLVED_WITH_IMPROVEMENT",) if s in cands), cands[0])
    if "RESOLVED_WITH_IMPROVEMENT" in cands:
        state = "RESOLVED_WITH_IMPROVEMENT"
    if state == "INCUMBENT_RETAINED" and generated:
        state = "RESOLVED_WITHOUT_IMPROVEMENT"                          # an alternative was tried, did not hold, and the incumbent was retained on the evidence
    exhausted = False
    age = now - last if last else None
    if state == "REQUIRES_NEW_CAPABILITY" and age is not None and age >= limits["exhaust_after_ms"]:
        state, exhausted = "STOPPED_WITH_REASON", True
        reason = f"exhausted: the missing capability was not provided in {age // DAY_MS} days. " + (reason or "")
    reconsidered = RC.reopened_since(db, q["question_id"], last) if state in RC.ELIGIBLE else None
    if reconsidered:                                                       # material new independent evidence arrived after the question closed: it returns to investigation
        state, exhausted = "INVESTIGATING", False
        reason = f"reconsidered: {reconsidered['reason']}. Previous evidence {reconsidered['previous_digest']}, now {reconsidered['new_digest']}. " + (reason or "")
    nonterminal = state not in TERMINAL
    stalled = False
    stall_reason = None
    if nonterminal and age is not None:
        executable = state in ("EXPERIMENT_PLANNED", "EXPERIMENT_RUNNING", "ALTERNATIVE_REQUIRED", "INVESTIGATING", "AWAITING_PROSPECTIVE_VALIDATION", "HYPOTHESES_GENERATED", "AWAITING_REPLICATION") \
            or (state == "AWAITING_EVIDENCE" and bool(shortfall))
        if not executable:
            stalled, stall_reason = True, "no executable next step: " + (NEXT_ACTION.get(state) or "")
        elif age >= limits["stall_after_ms"] and state != "AWAITING_EVIDENCE" and state != "AWAITING_PROSPECTIVE_VALIDATION":
            stalled, stall_reason = True, f"no progress for {age // DAY_MS} days although a next step exists"
    memory = None
    for f in fs[:1]:
        c = db.execute("SELECT changes FROM pm_candidates WHERE candidate_id=?", (f["candidate_id"],)).fetchone()
        if c:
            try:
                ch = {k: [float(v[0]), float(v[1])] for k, v in _j(c[0]).items()}
                m = db.execute("SELECT reconsider FROM ev_memory WHERE kind='CANDIDATE' AND key=? AND reconsider IS NOT NULL ORDER BY memory_id DESC LIMIT 1", (ST.parameter_digest(ch),)).fetchone()
                memory = m[0] if m else None
            except (TypeError, ValueError, IndexError, KeyError):
                memory = None
    explanation = reason or NEXT_ACTION.get(state) or state
    rec = dict(version=VERSION, question_id=q["question_id"], state=state, terminal=not nonterminal, source=q["source"], source_status=q.get("source_status"),
               responsible_component=OWNER.get(state, "none: closed"), latest_investigation=dict(question=rq, dispositions=details[-3:]),
               latest_evidence=dict(failures=len(fs), shortfall=shortfall or None, needs=needs or None),
               remaining_uncertainty=(needs or [reason or "none recorded"])[:3] if nonterminal else [], next_permitted_action=NEXT_ACTION.get(state) if nonterminal else None,
               required_evidence=shortfall if shortfall else (["no evidence beyond the existing protocol is recorded as missing"] if nonterminal else []),
               reconsideration_condition=memory or DEFAULT_RECONSIDER.get(state) or "new qualifying evidence, a new failure, or a corrected implementation for this question",
               last_progress_ms=last or None, age_ms=age, stalled=stalled, stall_reason=stall_reason, exhausted=exhausted, explanation=explanation[:400],
               links=sorted({(k, r, b) for k, r, b in q["links"]}), failures=[f["failure_id"] for f in fs], generated_alternatives=generated)
    rec["digest"] = digest([rec["question_id"], state, [d["disposition"] for d in details], shortfall, exhausted])[:16]
    return rec


def run(ctl, mode=None, limits=None):
    """One idempotent pass: derive every question, append the links and any state change. Never writes upstream."""
    db, now = ctl.db, ctl.now
    questions, unlinked, note = collect(db, ctl.paths)
    out = dict(questions=len(questions), changed=0, reopened=0, closed=0, links=0, unlinked_failures=len(unlinked), decision_evaluation=note or "read")
    out["reconsideration"] = {}
    for qid in sorted(questions):
        rec = derive(db, questions[qid], now, limits)
        if rec["state"] in RC.ELIGIBLE:                                    # a closed question is judged against its independent evidence, once per change in that evidence
            with DB.tx(db):
                verdict = RC.evaluate(db, qid, rec["state"], questions[qid].get("independent"), now)
            if verdict:
                out["reconsideration"][verdict] = out["reconsideration"].get(verdict, 0) + 1
            if verdict == RC.REOPENED:
                rec = derive(db, questions[qid], now, limits)
        for kind, ref, basis in rec["links"]:
            out["links"] += db.execute("INSERT OR IGNORE INTO ev_question_links(question_id,kind,ref,basis,at_ms) VALUES(?,?,?,?,?)", (qid, kind, str(ref), basis, now)).rowcount
        prev = db.execute("SELECT state,at_ms FROM ev_question_events WHERE question_id=? AND state<>'REOPENED' ORDER BY event_id DESC LIMIT 1", (qid,)).fetchone()
        if prev and prev["state"] == rec["state"]:
            continue
        with DB.tx(db):
            if prev and prev["state"] in TERMINAL and rec["state"] not in TERMINAL:
                db.execute("INSERT OR IGNORE INTO ev_question_events(question_id,state,component,detail,at_ms,idem) VALUES(?,?,?,?,?,?)",
                           (qid, "REOPENED", OWNER["REOPENED"], dump(dict(from_state=prev["state"], because=rec["explanation"])), now, "REOPENED:" + rec["digest"]))
                out["reopened"] += 1
            if db.execute("INSERT OR IGNORE INTO ev_question_events(question_id,state,component,detail,at_ms,idem) VALUES(?,?,?,?,?,?)",
                          (qid, rec["state"], rec["responsible_component"], dump(dict(explanation=rec["explanation"], exhausted=rec["exhausted"], required_evidence=rec["required_evidence"])), now,
                           rec["state"] + ":" + rec["digest"])).rowcount:
                out["changed"] += 1
                out["closed"] += int(rec["state"] in TERMINAL)
    return out


def view(db, paths, now, limits=None):
    """Every question as the published accountability record, recomputed from the records (the event log supplies the history). Never zero-filled: counts come from the list itself."""
    questions, unlinked, note = collect(db, paths)
    recs = [derive(db, questions[q], now, limits) for q in sorted(questions)]
    for r in recs:
        r["history"] = [dict(state=e["state"], at_ms=e["at_ms"]) for e in db.execute("SELECT state,at_ms FROM ev_question_events WHERE question_id=? ORDER BY event_id", (r["question_id"],))]
        r["links"] = [dict(kind=k, ref=ref, basis=b) for k, ref, b in r["links"]]
    by = {}
    for r in recs:
        by[r["state"]] = by.get(r["state"], 0) + 1
    return dict(version=VERSION, questions=recs, total=len(recs), by_state=by, open=sum(1 for r in recs if not r["terminal"]), stalled=sum(1 for r in recs if r["stalled"]),
                unlinked_failures=unlinked, decision_evaluation=note or "read",
                note="a failed correction does not close a question; a state is derived from the records the owning components keep, and an INFERRED link is labelled as such")
