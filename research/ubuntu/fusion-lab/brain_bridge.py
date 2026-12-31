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
    out = dict(skills=bridge_skills(eng, now))
    n = eng.db.execute("SELECT count(*) FROM brain_reflections f JOIN fusion_decisions d ON d.decision_id=f.decision_id WHERE d.action='NO_TRADE'").fetchone()[0]
    if n - eng.meta("brain_bridge_last_rejections", 0) >= 50:
        out["abstention_questions"] = abstention_questions(eng, now)
        eng.set_meta("brain_bridge_last_rejections", n)
    return out


def linkage(db):
    """Skill version -> proposal -> candidate, read-only, for display and audit."""
    out = []
    for r in db.execute("SELECT * FROM brain_skill_proposals ORDER BY skill_id,version"):
        cand = db.execute("SELECT candidate_id FROM fusion_candidate_origin WHERE proposal_id=?", (r["proposal_id"],)).fetchone() if r["proposal_id"] else None
        out.append(dict(skill_id=r["skill_id"], version=r["version"], status=r["status"], proposal_id=r["proposal_id"], proposal_state=CR.proposal_state(db, r["proposal_id"]) if r["proposal_id"] else None,
                        candidate_id=cand[0] if cand else None, category=r["category"], reason=r["reason"]))
    return out
