"""Connects the Central Brain's persistent skills and abstention findings to the machinery that already exists. It builds nothing new that decides anything.

  * A VALIDATED_SHADOW skill version (a revision is a new version) is translated, once, into an ordinary bounded correction proposal and handed to `correction.ingest`, the same receiver the inbox
    files go through. From there the existing path applies unchanged: the decision-path universe check, duplicate and staleness checks, the historical screen, walk-forward evaluation, a shadow
    challenger portfolio and the independent evaluator. Nothing here edits a policy, grants promotion or shortcuts a gate. A skill that cannot honestly be expressed as a bounded change to an
    approved tunable is recorded as such and goes no further.
  * A supported skill, and a reason for which Fusion abstains too much, also publish a research QUESTION (append-only `brain_questions`). The historical experiment executor reads those read-only
    and asks the replay archive an independent question on data the live evidence never covered.

Disabled unless `brain_challenger_bridge_enabled` is set in fusion_meta. Pure with respect to files and the network: it writes only append-only rows through the engine's own connection."""
import hashlib
import json

import analysis as A
import brain_experience as BX
import brain_skills as BS
import correction as CR
from configuration import dump

VERSION = "brain-bridge-v1"
TTL_MS = 14 * 86_400_000
FEATURES = ("HISTORICAL_FORECASTS", "DECISION_TRACES", "CANDLE_OUTCOMES")
MAX_PER_TICK = 3


def categorise(spec):
    """Which family of approved tunables could honestly express this skill, or None with the reason. The skill never names a parameter or a value; it only says where the pattern lives."""
    pop, kind, when = spec.get("population", "EXECUTED"), spec["kind"], spec["when"]
    if pop == "ABSTAINED":
        if kind == "STRENGTH":
            return "OPPORTUNITY", "rejected opportunities matching this pattern earned reliably more than the policy forwent"
        return None, "abstention was justified here: the evidence supports the current thresholds, so there is nothing to change"
    if kind == "STRENGTH":
        return None, "a strength shows the current policy works in this condition; there is nothing to correct"
    keys = set(when) | set(spec.get("within") or {})
    if "leverage_band" in keys:
        return "RISK", "losses concentrate in a leverage band"
    if keys <= {"side", "asset"}:
        return "DIRECTIONAL", "losses concentrate in one side or asset"
    return "MARKET_CONDITION", "losses concentrate under a market, disagreement or uncertainty condition"


def _hex(*parts):
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:16]


def _evidence(db, skill_id, version):
    r = db.execute("SELECT evidence FROM brain_skill_events WHERE skill_id=? AND version=? AND state='VALIDATED_SHADOW' ORDER BY event_id LIMIT 1", (skill_id, version)).fetchone()
    return json.loads(r[0]) if r else {}


def _assets(db, spec):
    a = (spec["when"].get("asset") or (spec.get("within") or {}).get("asset"))
    return [a] if a else sorted({r[0] for r in db.execute("SELECT DISTINCT asset FROM fusion_decisions")}) or ["BTC", "ETH"]


def build_proposal(eng, base, spec_digest, spec, category, evidence, now):
    """One bounded change from the existing mutation table, in the existing inbox format. Returns (doc, changes) or (None, None)."""
    _, changes = A.propose(eng, base, dict(category=category))
    if not changes:
        return None, None
    n = evidence.get("n_match") or 0
    doc = dict(inbox_version=2, proposal_id="C-" + _hex(spec_digest, dump(changes)), target_engine="fusion", source_engine="FUSION", changes=changes, created_ms=int(now), expires_ms=int(now) + TTL_MS,
               diagnosis=f"brain skill {spec['kind']} ({spec.get('population', 'EXECUTED')}) {dump(spec['when'])}",
               question=dict(kind="BRAIN_SKILL", recurring_pattern=dict(key=f"{spec_digest[:12]}|FUSION", independent=n)),
               expected_mechanism=f"{spec['statement']} [{category}]; derived from a validated shadow skill, bounded by the protocol's step and bounds, reviewed by the same receiver as every proposal")
    return doc, changes


def bridge_skills(eng, now, limit=MAX_PER_TICK):
    db = eng.db
    out = dict(offered=0, accepted=0, rejected=0, no_change=0)
    pid, base = CR.current_params(eng)
    for sk in BS.active(db):
        if out["offered"] + out["no_change"] >= limit:
            break
        if db.execute("SELECT 1 FROM brain_skill_proposals WHERE skill_id=? AND version=?", (sk["skill_id"], sk["version"])).fetchone():
            continue
        spec = sk["spec"]
        digest = db.execute("SELECT spec_digest FROM brain_skill_versions WHERE skill_id=? AND version=?", (sk["skill_id"], sk["version"])).fetchone()[0]
        cat, why = categorise(spec)
        if cat is None:
            db.execute("INSERT INTO brain_skill_proposals VALUES(?,?,?,?,?,?,?)", (sk["skill_id"], sk["version"], None, "NO_CHANGE_APPLICABLE", why, None, int(now)))
            out["no_change"] += 1
            continue
        doc, changes = build_proposal(eng, base, digest, spec, cat, _evidence(db, sk["skill_id"], sk["version"]), now)
        if doc is None:
            db.execute("INSERT INTO brain_skill_proposals VALUES(?,?,?,?,?,?,?)", (sk["skill_id"], sk["version"], None, "AT_PROTOCOL_BOUND", f"{cat}: every approved tunable for this category is already at its bound", cat, int(now)))
            out["no_change"] += 1
            continue
        outcome, proposal_id, state = CR.ingest(eng, doc, now, f"brain-skill:{sk['skill_id']}@{sk['version']}")
        db.execute("INSERT INTO brain_skill_proposals VALUES(?,?,?,?,?,?,?)", (sk["skill_id"], sk["version"], proposal_id, state or "INVALID", why, cat, int(now)))
        out["offered"] += 1
        out["accepted"] += outcome == "accepted"
        out["rejected"] += outcome in ("rejected", "rejected_invalid")
        if changes:
            publish_question(eng, now, kind="SKILL_MECHANISM", subject=f"{sk['skill_id']}@{sk['version']}", hypothesis=f"{spec['statement']} -> {dump(changes)}", assets=_assets(db, spec), changes=changes,
                             base=base, policy_id=pid, evidence=dict(skill=sk["skill_id"], version=sk["version"], category=cat, live_validation=_evidence(db, sk["skill_id"], sk["version"])), ref=proposal_id)
    return out


def publish_question(eng, now, *, kind, subject, hypothesis, assets, changes, base, policy_id, evidence, ref=None):
    """Append one research question. The challenger is the incumbent's parameters with the bounded change, never anything the question invented."""
    challenger = dict(base)
    for k, (_, new) in changes.items():
        challenger[k] = new
    inc = dict(policy=policy_id, params=base)
    cha = dict(policy="brain-question", params=challenger, changes=changes)
    qid = "Q-" + _hex(kind, subject, dump(changes))
    eng.db.execute("INSERT OR IGNORE INTO brain_questions VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (qid, kind, subject, hypothesis[:400], "AUTONOMOUS_PATTERN_DISCOVERY", json.dumps(sorted(assets)), dump(inc), dump(cha),
                                                                                         json.dumps(list(FEATURES)), dump(evidence), ref, int(now)))
    return qid


def abstention_questions(eng, now):
    """For every rejection reason the abstention report calls an EXCESSIVE_ABSTENTION_CANDIDATE: a question, never a change. Works with zero completed trades."""
    pid, base = CR.current_params(eng)
    rep = BX.abstention_report(eng.db, eng.meta("primary_portfolio_id", "fusion-primary"))
    out = []
    for reason, row in rep["by_reason"].items():
        if row["verdict"] != "EXCESSIVE_ABSTENTION_CANDIDATE":
            continue
        _, changes = A.propose(eng, base, dict(category="OPPORTUNITY"))
        if not changes:
            continue
        out.append(publish_question(eng, now, kind="ABSTENTION_COST", subject=reason, hypothesis=f"Rejections for {reason} forgo return: would a bounded relaxation have earned more net of costs on independent history?",
                                    assets=sorted({r[0] for r in eng.db.execute("SELECT DISTINCT asset FROM fusion_decisions WHERE no_trade_reason=?", (reason,))}) or ["BTC", "ETH"], changes=changes, base=base,
                                    policy_id=pid, evidence=dict(report=row, abstention_rate=rep["abstention_rate"], completed_trades=rep["completed_trades"], evidence_gap=rep["evidence_gap"]), ref=None))
    return out


def run(eng, now):
    """The scheduled entry (called from the existing analysis task inside its transaction). Bounded: at most MAX_PER_TICK skills per call; the abstention report only when new rejections were reflected."""
    out = dict(skills=bridge_skills(eng, now), failures=investigate_failures(eng, now))
    n = eng.db.execute("SELECT count(*) FROM brain_reflections f JOIN fusion_decisions d ON d.decision_id=f.decision_id WHERE d.action='NO_TRADE'").fetchone()[0]
    if n - eng.meta("brain_bridge_last_rejections", 0) >= 50:
        out["abstention_questions"] = abstention_questions(eng, now)
        eng.set_meta("brain_bridge_last_rejections", n)
    return out


# ---- investigating a correction that failed ------------------------------------------------------------------------------------------------------------------------------------
FAILED_STATES = ("REJECTED_WITH_REASON", "INCOMPATIBLE", "DUPLICATE", "EXPIRED")
MAX_DEPTH = 2                      # a skill's correction may be followed by at most this many materially different alternatives before the incumbent is retained
CAUSE_RULES = (
    ("would not alter any", "NO_DECISION_EFFECT", "the change acts on a stage Fusion's recorded decisions never reached: incorrect scope for this pattern, not evidence that the pattern is false"),
    ("different parent policy", "INTERACTION_WITH_ANOTHER_POLICY", "the active policy changed after the proposal was made; the correction was judged against a policy that no longer exists"),
    ("identical challenger", "EQUIVALENT_CORRECTION_ALREADY_TRIED", "the same change is already, or was already, a challenger"),
    ("transfer", "INCOMPATIBLE_EVIDENCE", "the diagnosis came from another engine and too few of Fusion's own decisions would change"),
    ("outside the protocol bound", "EXCESSIVE_COMPLEXITY_OR_SCOPE", "the proposed value left the protocol's bounds"),
    ("exceeds", "EXCESSIVE_COMPLEXITY_OR_SCOPE", "the step exceeded the protocol's maximum"),
    ("validity window", "STALE_PROPOSAL", "the review did not happen before the proposal expired"),
)
UNDETERMINABLE = dict(DATA_LEAKAGE="needs the information-availability audit of the proposal's training window", OVERFITTING="needs the walk-forward result, which does not exist for a proposal refused before the experiment",
                      REGIME_CHANGE="needs matched performance by regime after the change", UNREALISTIC_TRADING_ECONOMICS="needs executed-cost evidence for the changed behaviour",
                      IMPLEMENTATION_FAILURE="needs a replay of the change through the real decision path")


def materially_different(a, b):
    """Two proposed changes are equivalent unless they touch a different set of parameters, or move a shared parameter in the opposite direction, or by more than a factor of two. A small
    numerical difference in the same direction on the same parameters is the same hypothesis again."""
    if set(a) != set(b):
        return True
    for k in a:
        da, db_ = a[k][1] - a[k][0], b[k][1] - b[k][0]
        if da * db_ < 0:
            return True
        if da and db_ and not (0.5 <= abs(da / db_) <= 2.0):
            return True
    return False


def _failure_state(db, proposal_id):
    st = CR.proposal_state(db, proposal_id)
    return st if st in FAILED_STATES else None


def _causes(db, proposal_id):
    r = db.execute("SELECT reason FROM fusion_proposal_events WHERE proposal_id=? ORDER BY event_id DESC LIMIT 1", (proposal_id,)).fetchone()
    text = (r["reason"] or "").lower() if r else ""
    found = [dict(cause=c, status="INDICATED", because=why, from_recorded_reason=text[:200]) for needle, c, why in CAUSE_RULES if needle in text]
    return found or [dict(cause="UNEXPLAINED_FAILURE", status="INDICATED", because="the recorded reason matches no known pattern", from_recorded_reason=text[:200])]


def _tried(db, skill_id):
    """Every set of changes already offered for this skill's lineage, from the stored proposal events."""
    out = []
    for r in db.execute("""SELECT p.proposal_id FROM brain_skill_proposals p WHERE p.skill_id=? AND p.proposal_id IS NOT NULL
                           UNION SELECT alternative_proposal_id FROM brain_failure_investigations WHERE skill_id=? AND alternative_proposal_id IS NOT NULL""", (skill_id, skill_id)):
        ev = db.execute("SELECT body FROM fusion_proposal_events WHERE proposal_id=? AND state='DISCOVERED' ORDER BY event_id LIMIT 1", (r[0],)).fetchone()
        if ev and ev["body"]:
            out.append(json.loads(ev["body"])["canonical"]["changes"])
    return out


def investigate_failures(eng, now, limit=2):
    """For each failed proposal that came from one of the brain's skills: record what the recorded events do and do not establish, then offer ONE materially different alternative through the same
    receiver (isolating one parameter of a multi-parameter change; or the same family's other approved parameters), or conclude that the incumbent stays. Bounded by depth and by `limit` per tick;
    equivalent corrections are never retried. A decision to retain the incumbent is a valid, recorded research outcome."""
    db = eng.db
    out = dict(investigated=0, alternatives=0, retained=0)
    pid, base = CR.current_params(eng)
    todo = []
    for r in db.execute("""SELECT proposal_id, skill_id, version, 1 depth FROM brain_skill_proposals WHERE proposal_id IS NOT NULL
                           UNION ALL SELECT alternative_proposal_id, skill_id, version, depth + 1 FROM brain_failure_investigations WHERE alternative_proposal_id IS NOT NULL"""):
        if db.execute("SELECT 1 FROM brain_failure_investigations WHERE proposal_id=?", (r["proposal_id"],)).fetchone():
            continue
        st = _failure_state(db, r["proposal_id"])
        if st:
            todo.append((r["proposal_id"], r["skill_id"], r["version"], r["depth"], st))
    for proposal_id, skill_id, version, depth, st in todo[:limit]:
        failed = json.loads(db.execute("SELECT body FROM fusion_proposal_events WHERE proposal_id=? AND state='DISCOVERED' ORDER BY event_id LIMIT 1", (proposal_id,)).fetchone()["body"])["canonical"]["changes"]
        tried = _tried(db, skill_id)
        cands = []
        if len(failed) > 1:
            cands += [{k: v} for k, v in failed.items()]                 # isolate each parameter: which one, if any, carries the hypothesis
        spec = json.loads(db.execute("SELECT spec FROM brain_skill_versions WHERE skill_id=? AND version=?", (skill_id, version)).fetchone()["spec"])
        cat, _ = categorise(spec)
        for name, direction in A.MUTATIONS.get(cat or "", []):
            if name not in failed:
                v = base[name]
                new = A.clamp(eng.proto, name, v * (1 + direction * eng.proto["learning"]["max_step_fraction"]))
                if abs(new - v) > 1e-12:
                    cands.append({name: [v, round(new, 6)]})
        alt = next((c for c in cands if all(materially_different(c, t) for t in tried + [failed])), None)
        causes = _causes(db, proposal_id)
        if alt is None or depth > MAX_DEPTH:
            outcome = "RETAIN_INCUMBENT" if alt is None and depth <= MAX_DEPTH else "NO_FURTHER_ALTERNATIVE_WITHIN_BUDGET"
            db.execute("INSERT INTO brain_failure_investigations VALUES(?,?,?,?,?,?,?,?,?,?,?)", (proposal_id, skill_id, version, depth, st, dump(causes), dump(UNDETERMINABLE), outcome, None, None, int(now)))
            out["retained"] += 1
        else:
            digest = db.execute("SELECT spec_digest FROM brain_skill_versions WHERE skill_id=? AND version=?", (skill_id, version)).fetchone()[0]
            doc = dict(inbox_version=2, proposal_id="C-" + _hex(digest, dump(alt), "alt", depth), target_engine="fusion", source_engine="FUSION", changes=alt, created_ms=int(now), expires_ms=int(now) + TTL_MS,
                       diagnosis=f"alternative to failed {proposal_id} ({causes[0]['cause']})", question=dict(kind="BRAIN_SKILL_ALTERNATIVE", recurring_pattern=dict(key=f"{digest[:12]}|FUSION", independent=0)),
                       expected_mechanism=f"the failed correction was [{', '.join(c['cause'] for c in causes)}]; this isolates {', '.join(alt)} as a materially different hypothesis; same receiver, same gates")
            outcome_, new_id, _s = CR.ingest(eng, doc, now, f"brain-alt:{proposal_id}")
            db.execute("INSERT INTO brain_failure_investigations VALUES(?,?,?,?,?,?,?,?,?,?,?)", (proposal_id, skill_id, version, depth, st, dump(causes), dump(UNDETERMINABLE), "ALTERNATIVE_OFFERED", new_id, dump(alt), int(now)))
            out["alternatives"] += 1
        out["investigated"] += 1
    return out


def linkage(db):
    """Skill version -> proposal -> candidate, read-only, for display and audit."""
    out = []
    for r in db.execute("SELECT * FROM brain_skill_proposals ORDER BY skill_id,version"):
        cand = db.execute("SELECT candidate_id FROM fusion_candidate_origin WHERE proposal_id=?", (r["proposal_id"],)).fetchone() if r["proposal_id"] else None
        out.append(dict(skill_id=r["skill_id"], version=r["version"], status=r["status"], proposal_id=r["proposal_id"], proposal_state=CR.proposal_state(db, r["proposal_id"]) if r["proposal_id"] else None,
                        candidate_id=cand[0] if cand else None, category=r["category"], reason=r["reason"]))
    return out
