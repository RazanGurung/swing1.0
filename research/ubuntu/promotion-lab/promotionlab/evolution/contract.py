"""The shared, versioned reading of research status, and the failure-memory contract, as DERIVED, read-only views over records each component already owns.

Nothing here stores a copy of another component's state and nothing writes to another component. Each producer keeps its own states (Decision Evaluation: proposal lifecycle; Fusion: proposal and
candidate events; this controller: candidate lifecycle and failures); this module only says, in one place, where each of those words sits on the common path

    OBSERVATION > PATTERN_DETECTED > RESEARCH_QUESTION_CREATED > HYPOTHESIS_GENERATED > PROPOSAL_CREATED > PROPOSAL_DELIVERED > PROPOSAL_REVIEWED > BEHAVIORAL_SCREEN > EXPERIMENT_REGISTERED
    > HISTORICAL_SCREEN > WALK_FORWARD > PROSPECTIVE_SHADOW > INDEPENDENT_REVIEW > VALIDATED_OR_REJECTED

and which closing outcome (if any) a state expresses, so that the same proposal can never be read as PROPOSED in one place and rejected in another. A state the map does not know is reported as
UNMAPPED, never guessed."""
import json

from ..config import digest
from . import store as ST

VERSION = "research-lifecycle-v1"

PHASES = ("OBSERVATION", "PATTERN_DETECTED", "RESEARCH_QUESTION_CREATED", "HYPOTHESIS_GENERATED", "PROPOSAL_CREATED", "PROPOSAL_DELIVERED", "PROPOSAL_REVIEWED", "BEHAVIORAL_SCREEN",
          "EXPERIMENT_REGISTERED", "HISTORICAL_SCREEN", "WALK_FORWARD", "PROSPECTIVE_SHADOW", "INDEPENDENT_REVIEW", "VALIDATED_OR_REJECTED")
OUTCOMES = ("NO_BEHAVIORAL_EFFECT", "PARTIAL_BEHAVIORAL_EFFECT", "INCOMPATIBLE", "MISSING_CAPABILITY", "MISSING_EVIDENCE", "DEFERRED", "REJECTED", "FAILED", "FOLLOW_UP_REQUIRED",
            "FOLLOW_UP_REGISTERED", "SUPERSEDED", "RETIRED", "EXPIRED", "ROLLED_BACK")

# (system, state) -> (phase, outcome-or-None). `system` is the component that owns the word.
MAP = {
    # Decision Evaluation: correction_proposals / proposal_events
    ("DE_PROPOSAL", "PROPOSED"): ("PROPOSAL_DELIVERED", None), ("DE_PROPOSAL", "RESEARCH_ONLY"): ("PROPOSAL_CREATED", "DEFERRED"),
    ("DE_PROPOSAL", "SCREENED_OUT"): ("PROPOSAL_CREATED", "NO_BEHAVIORAL_EFFECT"), ("DE_PROPOSAL", "WAITING_FOR_EVIDENCE"): ("PROPOSAL_REVIEWED", "MISSING_EVIDENCE"),
    ("DE_PROPOSAL", "UNDER_REVIEW"): ("PROPOSAL_REVIEWED", None), ("DE_PROPOSAL", "REJECTED_WITH_REASON"): ("BEHAVIORAL_SCREEN", "REJECTED"),
    ("DE_PROPOSAL", "INCOMPATIBLE"): ("PROPOSAL_REVIEWED", "INCOMPATIBLE"), ("DE_PROPOSAL", "DUPLICATE"): ("PROPOSAL_REVIEWED", "SUPERSEDED"),
    ("DE_PROPOSAL", "ACCEPTED_FOR_EXPERIMENT"): ("EXPERIMENT_REGISTERED", None), ("DE_PROPOSAL", "BACKTESTING"): ("HISTORICAL_SCREEN", None), ("DE_PROPOSAL", "WALK_FORWARD"): ("WALK_FORWARD", None),
    ("DE_PROPOSAL", "SHADOW_TESTING"): ("PROSPECTIVE_SHADOW", None), ("DE_PROPOSAL", "INDEPENDENT_REVIEW"): ("INDEPENDENT_REVIEW", None), ("DE_PROPOSAL", "PROMOTION_ELIGIBLE"): ("VALIDATED_OR_REJECTED", None),
    ("DE_PROPOSAL", "PROMOTED"): ("VALIDATED_OR_REJECTED", None), ("DE_PROPOSAL", "ROLLED_BACK"): ("VALIDATED_OR_REJECTED", "ROLLED_BACK"), ("DE_PROPOSAL", "REJECTED"): ("VALIDATED_OR_REJECTED", "REJECTED"),
    ("DE_PROPOSAL", "EXPIRED"): ("PROPOSAL_DELIVERED", "EXPIRED"), ("DE_PROPOSAL", "SUPERSEDED"): ("PROPOSAL_DELIVERED", "SUPERSEDED"),
    # Decision Evaluation: research_questions
    ("DE_QUESTION", "OPEN"): ("RESEARCH_QUESTION_CREATED", None), ("DE_QUESTION", "TESTING"): ("EXPERIMENT_REGISTERED", None), ("DE_QUESTION", "HELD_PREVIOUSLY_REJECTED"): ("RESEARCH_QUESTION_CREATED", "DEFERRED"),
    ("DE_QUESTION", "CLOSED_PROPOSALS_REJECTED"): ("BEHAVIORAL_SCREEN", "FOLLOW_UP_REQUIRED"), ("DE_QUESTION", "CLOSED_NO_REACHABLE_CORRECTION"): ("RESEARCH_QUESTION_CREATED", "FOLLOW_UP_REQUIRED"),
    ("DE_QUESTION", "CLOSED_EXPIRED"): ("RESEARCH_QUESTION_CREATED", "EXPIRED"), ("DE_QUESTION", "CLOSED_PROCEDURAL"): ("RESEARCH_QUESTION_CREATED", "INCOMPATIBLE"), ("DE_QUESTION", "EXPIRED"): ("RESEARCH_QUESTION_CREATED", "EXPIRED"),
    # promotion controller: pm_candidates / pm_transitions
    ("PM_CANDIDATE", "DISCOVERED"): ("HYPOTHESIS_GENERATED", None), ("PM_CANDIDATE", "EVIDENCE_SCREENING"): ("HYPOTHESIS_GENERATED", None), ("PM_CANDIDATE", "INELIGIBLE"): ("HYPOTHESIS_GENERATED", "MISSING_EVIDENCE"),
    ("PM_CANDIDATE", "DUPLICATE"): ("HYPOTHESIS_GENERATED", "SUPERSEDED"), ("PM_CANDIDATE", "RESEARCH_ONLY"): ("HYPOTHESIS_GENERATED", "MISSING_CAPABILITY"), ("PM_CANDIDATE", "CANDIDATE_CREATED"): ("EXPERIMENT_REGISTERED", None),
    ("PM_CANDIDATE", "HISTORICAL_SCREENING"): ("HISTORICAL_SCREEN", None), ("PM_CANDIDATE", "HISTORICAL_REJECTED"): ("HISTORICAL_SCREEN", "REJECTED"), ("PM_CANDIDATE", "WALK_FORWARD_TESTING"): ("WALK_FORWARD", None),
    ("PM_CANDIDATE", "WALK_FORWARD_REJECTED"): ("WALK_FORWARD", "REJECTED"), ("PM_CANDIDATE", "HOLDOUT_TESTING"): ("WALK_FORWARD", None), ("PM_CANDIDATE", "HOLDOUT_REJECTED"): ("WALK_FORWARD", "REJECTED"),
    ("PM_CANDIDATE", "AWAITING_PROSPECTIVE_SHADOW"): ("PROSPECTIVE_SHADOW", "DEFERRED"), ("PM_CANDIDATE", "PROSPECTIVE_SHADOW_RUNNING"): ("PROSPECTIVE_SHADOW", None),
    ("PM_CANDIDATE", "INSUFFICIENT_EVIDENCE"): ("HISTORICAL_SCREEN", "MISSING_EVIDENCE"), ("PM_CANDIDATE", "INDEPENDENT_REVIEW"): ("INDEPENDENT_REVIEW", None), ("PM_CANDIDATE", "REVIEW_REJECTED"): ("VALIDATED_OR_REJECTED", "REJECTED"),
    ("PM_CANDIDATE", "PROMOTION_ELIGIBLE"): ("VALIDATED_OR_REJECTED", None), ("PM_CANDIDATE", "PAPER_CANARY"): ("VALIDATED_OR_REJECTED", None), ("PM_CANDIDATE", "PAPER_ACTIVE"): ("VALIDATED_OR_REJECTED", None),
    ("PM_CANDIDATE", "MONITORING"): ("VALIDATED_OR_REJECTED", None), ("PM_CANDIDATE", "DETERIORATION_DETECTED"): ("VALIDATED_OR_REJECTED", "FAILED"), ("PM_CANDIDATE", "ROLLED_BACK"): ("VALIDATED_OR_REJECTED", "ROLLED_BACK"),
    ("PM_CANDIDATE", "RETIRED"): ("VALIDATED_OR_REJECTED", "RETIRED"),
    # Fusion: fusion_proposal_events (the consumer's own words)
    ("FUSION_PROPOSAL", "DISCOVERED"): ("PROPOSAL_DELIVERED", None), ("FUSION_PROPOSAL", "UNDER_REVIEW"): ("PROPOSAL_REVIEWED", None), ("FUSION_PROPOSAL", "ACCEPTED_FOR_EXPERIMENT"): ("EXPERIMENT_REGISTERED", None),
    ("FUSION_PROPOSAL", "REJECTED_WITH_REASON"): ("BEHAVIORAL_SCREEN", "REJECTED"), ("FUSION_PROPOSAL", "INCOMPATIBLE"): ("PROPOSAL_REVIEWED", "INCOMPATIBLE"), ("FUSION_PROPOSAL", "DUPLICATE"): ("PROPOSAL_REVIEWED", "SUPERSEDED"),
    ("FUSION_PROPOSAL", "EXPIRED"): ("PROPOSAL_DELIVERED", "EXPIRED"), ("FUSION_PROPOSAL", "BACKTESTING"): ("HISTORICAL_SCREEN", None), ("FUSION_PROPOSAL", "SHADOW_TESTING"): ("PROSPECTIVE_SHADOW", None),
    ("FUSION_PROPOSAL", "INDEPENDENT_REVIEW"): ("INDEPENDENT_REVIEW", None), ("FUSION_PROPOSAL", "REJECTED"): ("VALIDATED_OR_REJECTED", "REJECTED"), ("FUSION_PROPOSAL", "PROMOTION_ELIGIBLE"): ("VALIDATED_OR_REJECTED", None),
    ("FUSION_PROPOSAL", "PROMOTED"): ("VALIDATED_OR_REJECTED", None), ("FUSION_PROPOSAL", "ROLLED_BACK"): ("VALIDATED_OR_REJECTED", "ROLLED_BACK"),
    ("FUSION_PROPOSAL", "SUPERSEDED"): ("PROPOSAL_DELIVERED", "SUPERSEDED"),
    # this package's own research lineage (ev_lineage.status)
    ("EV_RESEARCH", "ROOT_CAUSE_ANALYSIS"): ("HYPOTHESIS_GENERATED", None), ("EV_RESEARCH", "CANDIDATE_GENERATED"): ("PROPOSAL_CREATED", "FOLLOW_UP_REGISTERED"),
    ("EV_RESEARCH", "BEHAVIORAL_EFFECT_VERIFIED"): ("BEHAVIORAL_SCREEN", None), ("EV_RESEARCH", "AWAITING_RECEIVER"): ("PROPOSAL_DELIVERED", "DEFERRED"),
    ("EV_RESEARCH", "HISTORICAL_SCREENING"): ("HISTORICAL_SCREEN", None), ("EV_RESEARCH", "PROSPECTIVE_SHADOW_TESTING"): ("PROSPECTIVE_SHADOW", None),
    ("EV_RESEARCH", "EXPERIMENT_FAILED"): ("VALIDATED_OR_REJECTED", "FAILED"),
    # dispositions this package records for a failure (ev_resolutions.disposition and the root's own events)
    ("EV_DISPOSITION", "GENERATED_CANDIDATE"): ("PROPOSAL_CREATED", "FOLLOW_UP_REGISTERED"), ("EV_DISPOSITION", "PLANNED_CANDIDATE"): ("HYPOTHESIS_GENERATED", "FOLLOW_UP_REGISTERED"),
    ("EV_DISPOSITION", "AWAITING_RECEIVER"): ("PROPOSAL_DELIVERED", "DEFERRED"), ("EV_DISPOSITION", "COLLECT_MORE_EVIDENCE"): ("HYPOTHESIS_GENERATED", "MISSING_EVIDENCE"),
    ("EV_DISPOSITION", "RETAIN_INCUMBENT"): ("VALIDATED_OR_REJECTED", "RETIRED"), ("EV_DISPOSITION", "REQUIRES_NEW_CAPABILITY"): ("HYPOTHESIS_GENERATED", "MISSING_CAPABILITY"),
    ("EV_DISPOSITION", "DUPLICATE_PROPOSAL"): ("HYPOTHESIS_GENERATED", "SUPERSEDED"), ("EV_DISPOSITION", "STOP_RESEARCH"): ("VALIDATED_OR_REJECTED", "RETIRED"),
    ("EV_DISPOSITION", "COVERED_BY_GROUP"): ("HYPOTHESIS_GENERATED", "SUPERSEDED"), ("EV_DISPOSITION", "WAIT_FOR_DATA_RECOVERY"): ("HYPOTHESIS_GENERATED", "MISSING_EVIDENCE"),
    ("EV_DISPOSITION", "RETEST"): ("HYPOTHESIS_GENERATED", "DEFERRED"),
}


def read(system, state):
    """The shared reading of one component's own state word. Unknown words are UNMAPPED, never guessed."""
    hit = MAP.get((system, state))
    if hit is None:
        return dict(system=system, state=state, phase="UNMAPPED", outcome=None, version=VERSION)
    return dict(system=system, state=state, phase=hit[0], outcome=hit[1], version=VERSION)


# ---- failure memory ------------------------------------------------------------------------------------------------------------------------------------------------------------
# the six kinds of failure that call for different research responses
KINDS = {
    "NO_BEHAVIORAL_EFFECT": "EXECUTED_BUT_CHANGED_NOTHING", "DOWNSTREAM_CONSTRAINT": "EXECUTED_BUT_CHANGED_NOTHING",
    "INSUFFICIENT_EVIDENCE": "INSUFFICIENT_EVIDENCE", "REDUCED_COVERAGE": "INSUFFICIENT_EVIDENCE",
    "MISSING_MARKET_DATA": "DATA_UNAVAILABLE", "INSUFFICIENT_LIQUIDITY": "DATA_UNAVAILABLE",
    "POLICY_INTERACTION": "NEVER_EXECUTABLE",
    "WORSE_CALIBRATION": "CHANGED_BEHAVIOUR_AND_WORSENED", "HISTORICAL_OVERFITTING": "CHANGED_BEHAVIOUR_AND_WORSENED", "FAILED_WALK_FORWARD": "CHANGED_BEHAVIOUR_AND_WORSENED",
    "FAILED_HOLDOUT": "CHANGED_BEHAVIOUR_AND_WORSENED", "FAILED_PROSPECTIVE_VALIDATION": "CHANGED_BEHAVIOUR_AND_WORSENED", "EXCESSIVE_DRAWDOWN": "CHANGED_BEHAVIOUR_AND_WORSENED",
    "EXCESSIVE_TRANSACTION_COSTS": "CHANGED_BEHAVIOUR_AND_WORSENED", "LEVERAGE_AMPLIFICATION": "CHANGED_BEHAVIOUR_AND_WORSENED", "REGIME_INSTABILITY": "CHANGED_BEHAVIOUR_AND_WORSENED",
    "POST_PROMOTION_REGRESSION": "CHANGED_BEHAVIOUR_AND_WORSENED", "UNEXPLAINED_FAILURE": "UNCLASSIFIED",
}
# a correction that improved a prediction metric but harmed the financial result is not a classification this controller can reach from a failure row alone: it needs an economics verdict
KIND_NOT_DERIVABLE = ("IMPROVED_PREDICTION_HARMED_ECONOMICS",)
UNAVAILABLE = "UNAVAILABLE"


def _u(reason):
    return dict(status=UNAVAILABLE, reason=reason)


def _jl(x):
    try:
        return json.loads(x) if isinstance(x, str) else (x or {})
    except ValueError:
        return {}


def failure_memory(db):
    """Every recorded failure with the contract's fields. A field the underlying records do not carry is reported UNAVAILABLE with the reason, never filled with a zero or a guess."""
    out = []
    for f in db.execute("SELECT * FROM pm_failures ORDER BY failure_id").fetchall():
        cand = db.execute("SELECT * FROM pm_candidates WHERE candidate_id=?", (f["candidate_id"],)).fetchone()
        finding = db.execute("SELECT * FROM pm_findings WHERE finding_id=?", (cand["finding_id"],)).fetchone() if cand and cand["finding_id"] else None
        body = _jl(finding["body"]) if finding else {}
        a = _jl(f["analysis"])
        changes = _jl(cand["changes"]) if cand else {}
        res = ST.latest_resolution(db, f["failure_id"])
        lineage = db.execute("SELECT * FROM ev_lineage WHERE candidate_id=? ORDER BY generation DESC LIMIT 1", (f["candidate_id"],)).fetchone()
        parent_failure = None
        if lineage and lineage["parent_candidate_id"]:
            pf = db.execute("SELECT failure_id FROM pm_failures WHERE candidate_id=? ORDER BY failure_id LIMIT 1", (lineage["parent_candidate_id"],)).fetchone()
            parent_failure = pf[0] if pf else None
        memory = db.execute("SELECT reconsider FROM ev_memory WHERE ref=? ORDER BY memory_id DESC LIMIT 1", (f["candidate_id"],)).fetchone()
        blockers = a.get("still_blocking") or []
        direction = {k: (1 if v[1] > v[0] else -1) for k, v in changes.items() if isinstance(v, list) and len(v) == 2} if changes else None
        ref = f["follow_up_ref"] or (res or {}).get("research_id")
        out.append(dict(
            contract=VERSION, failure_id=f["failure_id"], research_question_id=body.get("question_id") or (_u("the finding does not carry a research-question identifier") if finding else _u("no finding")),
            proposal_id=finding["source_record"] if finding else _u("no finding"), candidate_id_if_available=(cand["fusion_candidate_id"] if cand and cand["fusion_candidate_id"] else None) or f["candidate_id"],
            parent_failure_id=parent_failure, engine=(cand["destination"] if cand else None), policy_version=(cand["parent_policy"] if cand and cand["parent_policy"] else _u("no parent policy recorded")),
            experiment_family=cand["family"] if cand else None, parameter_changes=changes or _u("no parameter changes recorded"), direction_of_change=direction or _u("no parameter changes recorded"),
            target_behavior=body.get("hypothesis") or body.get("proposed_explanation") or _u("the originating finding states no target behaviour"),
            observed_behavior=a.get("by_classification") or _u("no behavioural replay recorded"), first_binding_blocker=(blockers[0] if blockers else _u("no blocker recorded")),
            remaining_blockers=blockers or _u("no blocker recorded"), failure_classification=f["classification"], failure_kind=KINDS.get(f["classification"], "UNCLASSIFIED"),
            evidence_digest=digest(a)[:16], independent_opportunity_count=a.get("decisions_examined") if a.get("decisions_examined") is not None else _u("not recorded for this failure"),
            market_context=_u("the failure row carries no market context; see the study findings for archive-resolved context"), economic_impact=_u("a behavioural failure has no settled economic result"),
            diagnosis=a.get("where_the_benefit_disappeared") or a.get("note") or a.get("reason") or _u("no diagnosis text"), alternative_explanations=a.get("alternative_explanations") or _u("none recorded at failure time"),
            follow_up_type=f["follow_up"], follow_up_reference=ref if ref else (_u("no follow-up registered yet: " + (res["disposition"] if res else "no disposition yet"))),
            follow_up_disposition=(res or {}).get("disposition"), retry_eligibility=("BLOCKED_BY_BUDGET" if f["follow_up"] == "STOP_RESEARCH" else "ELIGIBLE" if f["follow_up"] in ("NEW_CANDIDATE", "MODIFIED_CANDIDATE") else "WAITING"),
            evidence_required_to_reopen=(memory[0] if memory and memory[0] else _u("no reopening condition recorded"))))
    return out


# ---- origin of every experiment ---------------------------------------------------------------------------------------------------------------------------------------------
ORIGINS = ("HUMAN_REQUESTED", "HUMAN_PROVIDED_HYPOTHESIS", "HUMAN_PROVIDED_REGRESSION_CASE", "AUTONOMOUS_PATTERN_DISCOVERY", "AUTONOMOUS_FAILURE_FOLLOW_UP", "AUTONOMOUS_MODEL_REVIEW",
           "AUTONOMOUS_HISTORICAL_EXPERIMENT", "AUTONOMOUS_REVALIDATION")
# The stored provenance vocabulary is coarser than the eight classes. A stored word maps to the class it implies or to the set it could be; it is never narrowed by guesswork.
STORED_TO_CLASSES = {"AUTONOMOUS": ("AUTONOMOUS_PATTERN_DISCOVERY", "AUTONOMOUS_FAILURE_FOLLOW_UP", "AUTONOMOUS_MODEL_REVIEW", "AUTONOMOUS_REVALIDATION"),
                     "MANUAL": ("HUMAN_REQUESTED", "HUMAN_PROVIDED_HYPOTHESIS", "HUMAN_PROVIDED_REGRESSION_CASE"), "MANUALLY_ASSISTED": ("HUMAN_PROVIDED_HYPOTHESIS", "HUMAN_PROVIDED_REGRESSION_CASE"),
                     "HISTORICAL_RECONSTRUCTION": ("AUTONOMOUS_HISTORICAL_EXPERIMENT", "HUMAN_PROVIDED_REGRESSION_CASE"), "UNKNOWN": ORIGINS}


def origin_of(db, research_id):
    """Origin of one research record. `kind` is the narrowest class the stored words justify: a single class when the stored record and the lineage agree it is a failure follow-up, otherwise the
    candidate set. A manually assisted step anywhere in the chain means the chain is not reported as fully autonomous."""
    lin = db.execute("SELECT origin,parent_research_id,failure_class FROM ev_lineage WHERE research_id=?", (research_id,)).fetchone()
    if not lin:
        return dict(research_id=research_id, kind=None, candidates=list(ORIGINS), fully_autonomous=None, note="no lineage record")
    stages = ST.provenance_of(db, research_id)
    words = set(stages.values()) | {lin["origin"]}
    human = bool(words & {"MANUAL", "MANUALLY_ASSISTED"})
    if lin["origin"] == "AUTONOMOUS" and lin["parent_research_id"] and lin["failure_class"]:
        kind, cands = "AUTONOMOUS_FAILURE_FOLLOW_UP", ["AUTONOMOUS_FAILURE_FOLLOW_UP"]
    else:
        cands = sorted({c for w in words for c in STORED_TO_CLASSES.get(w, ORIGINS)}, key=ORIGINS.index)
        kind = cands[0] if len(cands) == 1 else None
    return dict(research_id=research_id, kind=kind, candidates=cands, fully_autonomous=not human and "UNKNOWN" not in words, stages=stages)


# ---- replay -> shadow hand-off and decision effect (closed-loop integration) ---------------------------------------------------------------------------------------------------
# DERIVED, read-only readings over states the components already own. They add no stored state, write nothing, and are not called by any run. Nothing here is verified by a run.
HANDOFF = ("EXPERIMENT_COMPLETED", "EFFECT_CLASSIFIED", "REPLAY_SCREEN_PASSED", "SHADOW_ELIGIBLE", "SHADOW_REQUESTED", "SHADOW_ACCEPTED", "SHADOW_COLLECTING", "SHADOW_COMPLETE")
# Only these contract phases are reached by a replay. Everything at or after PROSPECTIVE_SHADOW needs prospective records.
_REPLAY_PHASES = ("EXPERIMENT_REGISTERED", "BEHAVIORAL_SCREEN", "HISTORICAL_SCREEN", "WALK_FORWARD")

# the decision-effect vocabulary the correction engines already write (fusion-lab/correction.py) read against the classes the integration asks for
EFFECT_CLASSES = ("NO_DECISION_EFFECT", "PARTIAL_DECISION_EFFECT", "FORECAST_EFFECT_ONLY", "UNCERTAINTY_EFFECT_ONLY", "ACTION_CHANGED", "RISK_CHANGED", "EXECUTION_CHANGED", "UNRESOLVED")
_EFFECT_ALIAS = {"DECISION_EFFECT_CONFIRMED": "ACTION_CHANGED", "NO_DECISION_EFFECT": "NO_DECISION_EFFECT", "PARTIAL_DECISION_EFFECT": "PARTIAL_DECISION_EFFECT"}


def decision_effect(record):
    """Classify what a correction did to the decision it was meant to change. `record` may carry `effect` (an existing word) or the booleans
    forecast_changed / uncertainty_changed / action_changed / risk_changed / execution_changed. A missing field is UNRESOLVED, never 'no effect'.
    A changed forecast or uncertainty that did not reach the action is a forecast or uncertainty effect only: it is NOT a change in the decision."""
    r = record or {}
    if r.get("effect") in _EFFECT_ALIAS:
        return _EFFECT_ALIAS[r["effect"]]
    keys = ("forecast_changed", "uncertainty_changed", "action_changed", "risk_changed", "execution_changed")
    if any(r.get(k) is None for k in keys):
        return "UNRESOLVED"
    if r["action_changed"]:
        return "ACTION_CHANGED"
    if r["risk_changed"]:
        return "RISK_CHANGED"
    if r["execution_changed"]:
        return "EXECUTION_CHANGED"
    if r["forecast_changed"] and r["uncertainty_changed"]:
        return "PARTIAL_DECISION_EFFECT"
    if r["forecast_changed"]:
        return "FORECAST_EFFECT_ONLY"
    if r["uncertainty_changed"]:
        return "UNCERTAINTY_EFFECT_ONLY"
    return "NO_DECISION_EFFECT"


def handoff_state(candidate):
    """Where a replayed candidate stands on the way to prospective shadow. `candidate` is a dict of facts the caller read from existing records:
    experiment_done, effect (a decision_effect value), screen_passed, shadow_requested, shadow_accepted, shadow_records (int or None), shadow_floor (int or None).
    Historical success is never counted as prospective evidence: SHADOW_COLLECTING and SHADOW_COMPLETE need `shadow_records`, and nothing else can reach them."""
    c = candidate or {}
    if not c.get("experiment_done"):
        return dict(state=None, reason="no completed experiment")
    if c.get("effect") in (None, "UNRESOLVED"):
        return dict(state="EXPERIMENT_COMPLETED", reason="the decision effect is not yet classified")
    if c["effect"] in ("NO_DECISION_EFFECT", "FORECAST_EFFECT_ONLY", "UNCERTAINTY_EFFECT_ONLY"):
        return dict(state="EFFECT_CLASSIFIED", reason=f"{c['effect'].lower().replace('_', ' ')}: the decision did not change, so there is nothing to test prospectively", eligible=False)
    if not c.get("screen_passed"):
        return dict(state="EFFECT_CLASSIFIED", reason="the replay screen has not passed", eligible=False)
    if not c.get("shadow_requested"):
        return dict(state="SHADOW_ELIGIBLE", reason="the replay screen passed; no prospective shadow has been requested", eligible=True)
    if not c.get("shadow_accepted"):
        return dict(state="SHADOW_REQUESTED", reason="awaiting the receiver", eligible=True)
    n, floor = c.get("shadow_records"), c.get("shadow_floor")
    if n is None:
        return dict(state="SHADOW_ACCEPTED", reason="accepted; no prospective records exist yet", eligible=True)
    if floor is not None and n >= floor:
        return dict(state="SHADOW_COMPLETE", reason=f"{n} prospective records meet the floor of {floor}", eligible=True)
    return dict(state="SHADOW_COLLECTING", reason=f"{n} prospective record(s); floor {floor if floor is not None else 'not stated'}", eligible=True)
