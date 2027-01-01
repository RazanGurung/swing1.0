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


# ---- knowledge consumption stages (closed-loop integration) ----------------------------------------------------------------------------------------------------------------------
# DERIVED and read-only. A retained finding going from stored to behaviour-changing is a chain of distinct events; each one needs its own record, and the
# chain stops at the first stage that has none. Stored is not available, available is not delivered, delivered is not read, read is not applied, applied is
# not behaviour-changing and behaviour-changing is not improving. Nothing here writes, routes or applies anything.
STAGES = ("STORED", "AVAILABLE", "DELIVERED", "READ", "APPLIED", "BEHAVIOUR_CHANGING", "IMPROVING")
LIFECYCLE = ("OBSERVATION", "PATTERN", "SUPPORTED_FINDING", "RESEARCH_GUIDANCE", "POLICY_CANDIDATE", "SHADOW_VALIDATED", "ACTIVE_PAPER_POLICY", "RETIRED", "ROLLED_BACK")

# finding kind -> the consumer it is meant for. An unlisted kind has no stated consumer and is reported as such; it is never routed by guess.
CONSUMER_OF = {"SPECIALIST_FEEDBACK": "rehabilitation-lab", "LEVERAGE": "fusion-lab (challenger only)", "REGIME": "regime-lab", "EXECUTION": "execution-lab", "ECONOMICS": "economics-lab",
               "CALIBRATION": "rehabilitation-lab", "RESEARCH_GUIDANCE": "decision-evaluation (question generation)"}


def consumption_stage(receipts):
    """The furthest stage a finding has verifiably reached. `receipts` is the set of stage names for which a record exists. The chain is contiguous: a
    later receipt without the earlier ones is reported as an inconsistency, not as progress. Returns (stage or None, gaps)."""
    have = set(receipts or ())
    reached, gaps = None, []
    for s in STAGES:
        if s in have:
            if reached is None and s != STAGES[0]:
                gaps.append(f"{s} recorded without {STAGES[0]}")
            reached = s
        elif reached is not None and any(t in have for t in STAGES[STAGES.index(s) + 1:]):
            gaps.append(f"{s} has no record but a later stage does")
    return reached, gaps


def route_of(kind):
    """The intended consumer for a finding kind, or None. None is reported honestly; a finding is never sent to a guessed consumer."""
    return CONSUMER_OF.get(kind)
