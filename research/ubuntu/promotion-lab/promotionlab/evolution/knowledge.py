"""What a failed correction taught, kept as scoped, expiring research knowledge that is explicitly NOT a trading improvement.

Three things are kept apart, always:
  RESEARCH_KNOWLEDGE      understanding why an intervention failed (this module records only this);
  CANDIDATE_DECISION_SKILL a behavioural change awaiting validation (owned by Fusion's skill lifecycle; referenced, never created here);
  ADOPTED_TRADING_SKILL   an independently validated, authorised policy improvement (this module can never produce one).
A growing store of research knowledge says nothing about profitability, and every report built from it says so (`counts_as_trading_improvement` is a constant False).

Rules for a finding
  * It states its SCOPE (parameter, assets, binding condition, the evidence population), its CONFIDENCE, its LIMITATIONS, and when it EXPIRES or what would reopen it.
  * It is built from a causal analysis (causes.failure_causes), never from a single observation: fewer than `min_observations` recorded decisions makes it OBSERVATION_ONLY with a short expiry, and it
    is never phrased as a rule.
  * It is append-only and keyed (kind, key): the same lesson is recorded once; a revised understanding is a new key, not an edit.
  * Where a failure is attributable to a specialist (payoff, probability, cost or regime estimation) a structured SPECIALIST_FEEDBACK record names the specialist-side question for that component to
    investigate against its own frozen version. This module only RECORDS that feedback; whether the specialist's rehabilitation cycle consumes it is that engine's own contract."""
import json

from ..config import digest, dump
from . import causes as CA

VERSION = "research-knowledge-v1"
MIN_OBSERVATIONS = 20
DAY_MS = 86_400_000
EXPIRY = dict(OBSERVATION_ONLY=14 * DAY_MS, SUPPORTED=90 * DAY_MS)
SPECIALIST_OF = {"EDGE_ESTIMATION_ERROR": ("probability calibration", "Is the stated probability mis-calibrated for the realised moves?"),
                 "PAYOFF_ESTIMATION_ERROR": ("payoff estimation", "Are the winning and losing payoffs estimated without bias for the context where these opportunities were rejected?"),
                 "COST_ESTIMATION_ERROR": ("execution-cost forecast", "Are the estimated trading costs larger than the costs that settled outcomes show?"),
                 "REGIME_SPECIFIC_BIAS": ("regime classification", "Does the regime label separate these decisions' realised behaviour?"),
                 "CORRELATED_SPECIALIST_CONSENSUS": ("specialist consensus", "Is agreement among the specialists independent information or one signal counted several times?")}
STATEMENT = {
    "UNREACHABLE_DECISION_STAGE": "A change to {param} cannot affect decisions that never reach the stage it acts on; repeating it is not an experiment.",
    "NONBINDING_PARAMETER": "{param} was not the condition that stopped these decisions; clearing it left the action unchanged.",
    "REMAINING_DOWNSTREAM_BLOCKER": "Relaxing {param} does not change the action because {binding} still fails for the examined decisions.",
    "NO_MATERIAL_FINANCIAL_BENEFIT": "On settled counterfactuals the rejected decisions would not have earned money: the rejections look justified in this scope.",
    "INSUFFICIENT_EVIDENCE": "An explanation here cannot be tested yet: the settled evidence is below the stated requirement ({detail}).",
    "EDGE_ESTIMATION_ERROR": "Whether the stated probability is mis-calibrated is {support_word} by the settled evidence in this scope.",
}


def _scope(changes, diag, eff):
    return dict(parameters=sorted(changes) if changes else [], assets=(diag or {}).get("assets"), regimes=(diag or {}).get("regimes"), binding_condition=(diag or {}).get("binding_condition"),
                decisions_examined=(eff or {}).get("evaluated"), population_period=(diag or {}).get("period"))


def findings_for(changes, eff, diag, classification=None):
    """The research-knowledge findings a failure supports. Pure; the caller stores them."""
    out = []
    n = (eff or {}).get("evaluated", 0)
    status = "SUPPORTED" if n >= MIN_OBSERVATIONS else "OBSERVATION_ONLY"
    scope = _scope(changes, diag, eff)
    param = ", ".join(sorted(changes)) if changes else "the changed parameter"
    for c in CA.failure_causes(eff, diag, classification):
        if c["support"] not in ("SUPPORTED", "CONSISTENT") or c["cause"] not in STATEMENT and c["cause"] not in SPECIALIST_OF:
            continue
        if c["cause"] in STATEMENT:
            text = STATEMENT[c["cause"]].format(param=param, binding=(diag or {}).get("binding_condition") or "another condition", detail=c["evidence"][:120],
                                                support_word="supported" if c["support"] == "SUPPORTED" else "not distinguishable from correct")
            out.append(dict(kind="RESEARCH_KNOWLEDGE", cause=c["cause"], statement=text, scope=scope, status=status, support=c["support"], evidence=c["evidence"]))
    return out, status


def specialist_findings(eff, diag, classification=None):
    """Structured specialist-side questions for failures a specialist's own estimate may explain. Only causes the analysis actually supports are routed."""
    out = []
    for c in CA.failure_causes(eff, diag, classification):
        if c["cause"] in SPECIALIST_OF and c["support"] == "SUPPORTED":
            what, question = SPECIALIST_OF[c["cause"]]
            out.append(dict(kind="SPECIALIST_FEEDBACK", cause=c["cause"], specialist_function=what, question=question, evidence=c["evidence"],
                            contract="the specialist investigates its own contribution and demonstrates improvement against its frozen version; Fusion independently verifies the combined portfolio"))
    return out


def record(db, now, changes, eff, diag, classification=None, reference=None):
    """Store the findings (append-only, once each). Returns how many new records were written."""
    new = 0
    found, status = findings_for(changes, eff, diag, classification)
    for f in found:
        key = digest([f["cause"], sorted(changes or {}), (diag or {}).get("binding_condition"), (diag or {}).get("assets")])[:16]
        exp = now + EXPIRY[status]
        lim = ["a single study population: the finding is scoped to it and says nothing outside it", "knowledge about why a change failed, not evidence that any change would improve returns"]
        if status == "OBSERVATION_ONLY":
            lim.insert(0, f"only {f['scope']['decisions_examined']} recorded decisions (< {MIN_OBSERVATIONS}): an observation, never a rule")
        new += db.execute("INSERT OR IGNORE INTO ev_knowledge(kind,key,scope,statement,confidence,limitations,evidence,expires_ms,reconsider,at_ms) VALUES(?,?,?,?,?,?,?,?,?,?)",
                          ("RESEARCH_KNOWLEDGE", key, dump(f["scope"]), f["statement"], "MODERATE" if status == "SUPPORTED" and f["support"] == "SUPPORTED" else "LOW", dump(lim),
                           dump(dict(cause=f["cause"], support=f["support"], evidence=f["evidence"], reference=reference)), exp,
                           "the binding condition changes, a new Fusion release moves the parameter, or new settled evidence contradicts this", now)).rowcount
    for s in specialist_findings(eff, diag, classification):
        key = digest([s["cause"], (diag or {}).get("assets"), (diag or {}).get("binding_condition")])[:16]
        new += db.execute("INSERT OR IGNORE INTO ev_knowledge(kind,key,scope,statement,confidence,limitations,evidence,expires_ms,reconsider,at_ms) VALUES(?,?,?,?,?,?,?,?,?,?)",
                          ("SPECIALIST_FEEDBACK", key, dump(_scope(changes, diag, eff)), s["question"], "LOW", dump(["a question for the specialist, not a conclusion about it"]),
                           dump(dict(cause=s["cause"], specialist_function=s["specialist_function"], evidence=s["evidence"], contract=s["contract"], reference=reference)), now + EXPIRY["SUPPORTED"],
                           "the specialist's own frozen-versus-improved comparison, verified independently by Fusion", now)).rowcount
    return new


def report(db, now):
    """The knowledge store as published: counts by kind, what has expired, and the constant statement that none of it is trading improvement."""
    rows = [dict(r) for r in db.execute("SELECT * FROM ev_knowledge ORDER BY knowledge_id")]
    by = {}
    for r in rows:
        by[r["kind"]] = by.get(r["kind"], 0) + 1
    items = []
    for r in rows:
        items.append(dict(kind=r["kind"], statement=r["statement"], scope=json.loads(r["scope"]), confidence=r["confidence"], limitations=json.loads(r["limitations"]),
                          expires_ms=r["expires_ms"], expired=bool(r["expires_ms"] and r["expires_ms"] <= now), reconsider=r["reconsider"], at_ms=r["at_ms"]))
    return dict(version=VERSION, total=len(rows), by_kind=by, items=items, expired=sum(1 for i in items if i["expired"]), counts_as_trading_improvement=False,
                adopted_trading_skills=None, note="research knowledge is understanding of why interventions failed; it is not a candidate skill and not an adopted skill, and it is not profit")


# ---- knowledge consumption receipts (closed-loop integration) ---------------------------------------------------------------------------------------------------------------------
# A retained finding reaching a consumer is a chain of distinct events, and each needs its own persistent receipt. Receipts are rows of the EXISTING `ev_memory` store
# (kind KNOWLEDGE_RECEIPT, key = the finding's key, outcome = the stage), so a repeat is a no-op by the table's own UNIQUE(kind, key, outcome); no table was added.
# Stored is not delivered, delivered is not read, read is not accepted, accepted is not used, used is not applied, applied is not behaviour-changing and behaviour-changing is not improving.
# Research knowledge (this store) is never active trading knowledge: nothing here writes to any Fusion or knowledge-lab policy.
STAGES = ("STORED", "DELIVERED", "READ", "ACCEPTED", "USED_IN_RESEARCH", "APPLIED_TO_CHALLENGER", "BEHAVIOUR_CHANGING", "IMPROVING")
REJECTED = "REJECTED"   # the consumer read the finding and declined it; the chain stops here and that is a real outcome, not a gap
LIFECYCLE = ("OBSERVATION", "PATTERN", "SUPPORTED_FINDING", "RESEARCH_GUIDANCE", "POLICY_CANDIDATE", "SHADOW_VALIDATED", "ACTIVE_PAPER_POLICY", "RETIRED", "ROLLED_BACK")
RECEIPT = "KNOWLEDGE_RECEIPT"
SWITCH = "knowledge_receipts_enabled"   # pm_meta; absent or anything but "1" means off

# finding kind -> the consumer it is meant for. An unlisted kind has no stated consumer and is reported as such; it is never routed by guess.
CONSUMER_OF = {"SPECIALIST_FEEDBACK": "rehabilitation-lab", "LEVERAGE": "fusion-lab (challenger only)", "REGIME": "regime-lab", "EXECUTION": "execution-lab", "ECONOMICS": "economics-lab",
               "CALIBRATION": "rehabilitation-lab", "RESEARCH_GUIDANCE": "decision-evaluation (question generation)"}


def route_of(kind):
    """The intended consumer for a finding kind, or None. None is reported honestly; a finding is never sent to a guessed consumer."""
    return CONSUMER_OF.get(kind)


def consumption_stage(receipts):
    """The furthest stage a finding has verifiably reached, from the set of stage names that have a receipt. The chain is contiguous: a later receipt without an earlier one is reported as an
    inconsistency, not as progress. REJECTED ends the chain. Returns (stage or None, gaps)."""
    have = set(receipts or ())
    reached, gaps = None, []
    for i, s in enumerate(STAGES):
        if s in have:
            reached = s
        elif any(t in have for t in STAGES[i + 1:]) and not (s == "ACCEPTED" and REJECTED in have):
            gaps.append(f"{s} has no receipt but a later stage does")
    if REJECTED in have:
        return REJECTED, gaps
    return reached, gaps


def receipt(db, now, key, stage, consumer, reason, ref=None):
    """Record one receipt once. Returns True when it was new."""
    if stage not in STAGES and stage != REJECTED:
        raise ValueError(f"unknown stage {stage!r}")
    cur = db.execute("INSERT OR IGNORE INTO ev_memory(kind,key,family,outcome,reason,reconsider,ref,at_ms) VALUES(?,?,?,?,?,?,?,?)",
                     (RECEIPT, key, consumer, stage, reason[:400], None, ref, now))
    return cur.rowcount > 0


def receipts_of(db, key):
    return [dict(r) for r in db.execute("SELECT outcome,family AS consumer,reason,ref,at_ms FROM ev_memory WHERE kind=? AND key=? ORDER BY memory_id", (RECEIPT, key))]


def enabled(db):
    r = db.execute("SELECT v FROM pm_meta WHERE k=?", (SWITCH,)).fetchone()
    return bool(r) and r[0] == "1"


def sync_receipts(ctl, mode=None):
    """Read what the rehabilitation engine recorded about specialist feedback, READ-ONLY, and write one receipt per stage that its own records prove. Only the rehabilitation engine's
    intake, consumption and event rows are read; a stage with no such row gets no receipt. Off unless pm_meta knowledge_receipts_enabled = '1'. Idempotent. Never raises on a missing source."""
    from .. import db as DB
    if not enabled(ctl.db):
        return dict(enabled=False)
    path = getattr(ctl.paths, "rehabilitation_db", None)
    rows = [dict(r) for r in ctl.db.execute("SELECT key FROM ev_knowledge WHERE kind='SPECIALIST_FEEDBACK' ORDER BY knowledge_id")]
    out = dict(enabled=True, findings=len(rows), new=0, source="AVAILABLE")
    try:
        up = DB.open_db(path, readonly=True)
    except Exception as e:  # noqa: BLE001 - an unreadable consumer is a fact to report, never a reason to write a receipt
        return dict(out, source="UNAVAILABLE", reason=f"{type(e).__name__}: {str(e)[:120]}")
    try:
        have = lambda t: up.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone()
        for r in rows:
            k = r["key"]
            out["new"] += receipt(ctl.db, ctl.now, k, "STORED", "promotion-lab", "retained in ev_knowledge")
            if not have("feedback_intake"):
                continue
            intake = up.execute("SELECT disposition,reason FROM feedback_intake WHERE feedback_key=?", (k,)).fetchone()
            if not intake:
                continue
            out["new"] += receipt(ctl.db, ctl.now, k, "DELIVERED", "rehabilitation-lab", "a feedback_intake row exists for this finding")
            out["new"] += receipt(ctl.db, ctl.now, k, "READ", "rehabilitation-lab", f"intake recorded disposition {intake['disposition']}")
            if intake["disposition"] == "ROUTED":
                out["new"] += receipt(ctl.db, ctl.now, k, "ACCEPTED", "rehabilitation-lab", intake["reason"])
            elif intake["disposition"] in ("EXCLUDED", "EXPIRED"):
                out["new"] += receipt(ctl.db, ctl.now, k, REJECTED, "rehabilitation-lab", intake["reason"])
                continue
            if have("feedback_consumption") and up.execute("SELECT 1 FROM feedback_consumption WHERE feedback_key=? AND outcome='CORROBORATED'", (k,)).fetchone():
                out["new"] += receipt(ctl.db, ctl.now, k, "USED_IN_RESEARCH", "rehabilitation-lab", "it corroborated a model's own diagnosis and ordered its plan")
            # APPLIED_TO_CHALLENGER, BEHAVIOUR_CHANGING and IMPROVING need a candidate run and an independent comparison; nothing in these records proves them, so no receipt is written
    finally:
        up.close()
    return out
