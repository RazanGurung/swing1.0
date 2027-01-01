"""Why a correction failed, as evidence-supported causes (several allowed), and what the decision path says about whether it could ever have mattered.

Nothing here runs a simulation, reads market data or decides what to do next. It reads the structured summaries the follow-up already computes (Fusion's own decision-path analysis over its
recorded decisions, and the diagnosis of the failure group) and states, for each cause, what supports it. A failure is not forced into one category: the causes are independent claims, each with
its evidence, and a failure with no supported cause says so (`UNEXPLAINED`) instead of being labelled to fit.

The dependency analysis answers the question that decides whether an expensive financial simulation is worth running at all: could this change, in principle, alter any recorded action? A change
proven unable to (no recorded decision reaches the stage it acts on, or the condition it relaxes is not the binding one) is eliminated here, cheaply, and the reason is recorded."""
from . import taxonomy as TX

SUPPORT = ("SUPPORTED", "CONSISTENT", "NOT_TESTABLE")


def dependency_analysis(eff):
    """The decision-path structure of one change over the recorded decisions. `eff` is behavior.effect's summary."""
    n = eff.get("evaluated", 0)
    changed = eff.get("changed", 0)
    bc = eff.get("by_classification", {})
    original = eff.get("original_blockers", {})
    remaining = eff.get("remaining_blockers", {})
    cleared = eff.get("cleared_conditions", {})
    unreachable = eff.get("unreachable_stage_decisions", 0)
    could_alter = bool(changed)
    out = dict(decisions_examined=n, original_failed_conditions=original, conditions_cleared_by_the_change=cleared, remaining_blockers=remaining, decisions_at_an_unreachable_stage=unreachable,
               could_alter_any_recorded_action=could_alter, decisions_with_an_altered_action=changed, downstream_unevaluated=bc.get("DOWNSTREAM_CONSTRAINT_UNKNOWN", 0),
               insufficient_replay=eff.get("insufficient", 0))
    if n == 0:
        out.update(verdict="NO_DECISIONS_EXAMINED", simulate=False, reason="there are no recorded decisions to test the change against")
    elif could_alter:
        out.update(verdict="CAN_ALTER_ACTION", simulate=True,
                   reason=f"{changed} of {n} recorded decisions would change action; whether any is executable depends on conditions after the stopping stage")
    elif unreachable and unreachable >= n * 0.5:
        out.update(verdict="ACTS_ON_AN_UNREACHABLE_STAGE", simulate=False,
                   reason=f"{unreachable} of {n} recorded decisions never reached the stage this parameter acts on; changing it again cannot affect them")
    elif remaining:
        top = max(remaining.items(), key=lambda kv: (kv[1], kv[0]))
        out.update(verdict="BLOCKED_BY_ANOTHER_CONDITION", simulate=False, binding_condition=top[0],
                   reason=f"{top[1]} of {n} recorded decisions still fail {top[0]} after the change; relaxing the named threshold further does not reach it")
    else:
        out.update(verdict="NO_RECORDED_EFFECT", simulate=False, reason="the change leaves every recorded action as it was and names no other blocker")
    return out


def _cause(name, support, evidence, detail=None):
    assert TX.known(name) or name == "UNEXPLAINED", name
    return dict(cause=name, support=support, evidence=evidence, detail=detail or {})


def failure_causes(eff, diag, classification=None):
    """Independent, evidence-backed causes for one failed correction. `diag` is the group diagnosis (followup / diagnose.diagnose_group), `classification` the controller's own failure class."""
    dep = dependency_analysis(eff) if eff and "evaluated" in eff else None
    out = []
    if dep:
        if dep["verdict"] == "ACTS_ON_AN_UNREACHABLE_STAGE":
            out.append(_cause("UNREACHABLE_DECISION_STAGE", "SUPPORTED", dep["reason"], dict(decisions=dep["decisions_at_an_unreachable_stage"])))
            out.append(_cause("NONBINDING_PARAMETER", "SUPPORTED", "the parameter is not the condition that stopped these decisions"))
        if dep["verdict"] == "BLOCKED_BY_ANOTHER_CONDITION":
            out.append(_cause("REMAINING_DOWNSTREAM_BLOCKER", "SUPPORTED", dep["reason"], dict(binding=dep["binding_condition"])))
            if dep["conditions_cleared_by_the_change"]:
                out.append(_cause("NONBINDING_PARAMETER", "SUPPORTED", "the change cleared " + ", ".join(sorted(dep["conditions_cleared_by_the_change"])) + " yet nothing changed: that condition was not the binding one"))
        if dep["downstream_unevaluated"]:
            out.append(_cause("REMAINING_DOWNSTREAM_BLOCKER", "NOT_TESTABLE", f"{dep['downstream_unevaluated']} decisions would pass every stopping condition but risk, capital and leverage were never evaluated for them"))
    if diag:
        binding = diag.get("binding_condition")
        cal = diag.get("calibration", {})
        audit = diag.get("rejection_audit", {})
        if binding == "EXPECTED_VALUE_POSITIVE":
            if cal.get("status") == "CALIBRATION_SUPPORTED":
                out.append(_cause("EDGE_ESTIMATION_ERROR", "SUPPORTED", "the settled, confirmable outcomes support a calibration of the stated probability"))
            elif cal.get("status") == "INSUFFICIENT_EVIDENCE":
                out.append(_cause("EDGE_ESTIMATION_ERROR", "NOT_TESTABLE", cal.get("reason") or "calibration cannot yet be tested", dict(available=cal.get("n"), required=80)))
            else:
                out.append(_cause("EDGE_ESTIMATION_ERROR", "CONSISTENT", "calibration was tested and not supported; the stated probabilities are consistent with the realised moves"))
            out.append(_cause("PAYOFF_ESTIMATION_ERROR", "NOT_TESTABLE", "no payoff review has been run for this failure; payoff sensitivity is a hypothesis, not a finding"))
            out.append(_cause("COST_ESTIMATION_ERROR", "NOT_TESTABLE", "no settled execution-cost comparison has been run for this failure"))
        if audit.get("verdict") == "REJECTIONS_JUSTIFIED":
            out.append(_cause("NO_MATERIAL_FINANCIAL_BENEFIT", "SUPPORTED", audit.get("reason"), dict(would_have_lost=audit.get("would_have_lost"), settled=audit.get("settled_confirmed"))))
        if audit.get("verdict") == "INSUFFICIENT_EVIDENCE" or cal.get("status") == "INSUFFICIENT_EVIDENCE":
            out.append(_cause("INSUFFICIENT_EVIDENCE", "SUPPORTED", "; ".join(diag.get("needs") or ["the settled evidence is below the stated requirement"])))
        if diag.get("evidence_quality") == "NO_SETTLED_OUTCOMES":
            out.append(_cause("DATA_QUALITY_LIMITATION", "SUPPORTED", "no settled, confirmable outcome exists to test any explanation against"))
    if classification and TX.FROM_EXISTING.get(classification) and not any(c["support"] == "SUPPORTED" for c in out):
        out.append(_cause(TX.FROM_EXISTING[classification], "CONSISTENT", f"the controller classified the failure as {classification}"))
    if not any(c["support"] in ("SUPPORTED", "CONSISTENT") for c in out):
        out.append(dict(cause="UNEXPLAINED", support="NOT_TESTABLE", evidence="no available evidence supports any specific cause", detail={}))
    seen, uniq = set(), []
    for c in out:                                                                           # one claim per (cause, support): a cause may appear at two support levels, never twice at one
        k = (c["cause"], c["support"])
        if k not in seen:
            seen.add(k)
            uniq.append(c)
    return uniq
