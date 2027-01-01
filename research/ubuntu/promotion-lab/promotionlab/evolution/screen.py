"""Behavioural screening of a challenger against RECORDED decisions, so that learning does not wait for executed trades.

The deadlock this removes. A challenger's historical screening needs a number of stored TRADES (40 in the audited release). A system that rejects every opportunity stores none, so it could never find
out whether a different rule would have behaved differently: it could not investigate its own abstention. Here the challenger is screened against the recorded DECISION OPPORTUNITIES instead, with
Fusion's own decision-path analysis, and the result is reported as what it is: behavioural evidence about the decisions, never execution evidence.

What this does NOT do (stated so it cannot be misread)
  * It never satisfies, lowers or replaces an execution-based minimum. `confirmed_execution_requirement` is reported beside the screen and stays unsatisfied when the trades do not exist.
  * It never counts overlapping or repeated scenarios as independent opportunities: the population is the recorded (asset, slot) decisions, once each.
  * It never values hypothetical exposure at hindsight-optimal leverage, direction, entry or exit: added exposure is valued only by the settled counterfactual the shared simulator already stored.
  * A challenger that changes no recorded decision is reported as having demonstrated no incremental decision value. That is a finding, not a failure to run.
  * A decision-level valuation is not a portfolio result: margin, concurrency and correlation are not applied, and it says so.

Evidence pathways are separate and each keeps its own eligibility; nothing here merges two of them to reach a threshold."""
import json

from ..config import digest, dump
from . import behavior as BH
from . import diagnose as DG
from . import store as ST

VERSION = "behavioural-screen-v1"
PATHWAYS = (
    ("EXECUTED_PAPER_POSITIONS", "confirmed execution performance", True),
    ("PROSPECTIVE_SHADOW_SIMULATION", "prospective alternative evaluation, subject to quality", True),
    ("REJECTED_OPPORTUNITY_COUNTERFACTUALS", "abstention investigation", False),
    ("HISTORICAL_POSITION_SIMULATION", "historical strategy development", False),
    ("CANDLE_BOUNDED_ESTIMATES", "preliminary hypothesis investigation", False),
    ("DIRECTIONAL_OUTCOMES", "forecast calibration and specialist evaluation", False),
    ("INCOMPLETE_EVIDENCE", "diagnosis and recovery only", False))
EXECUTION_REQUIRED = 40
PORTFOLIO_COMPARATORS = ("EXISTING_FUSION", "FROZEN_FUSION", "NO_TRADE_CASH", "ORIGINAL_CENTRAL", "SPECIALIST_PORTFOLIOS")


def pathways(used):
    return [dict(pathway=p, permitted_use=use, confirms_execution=conf, used=p in used) for p, use, conf in PATHWAYS]


def screen(kit, changes, decisions, outcomes=None, executed_trades=0, limit=2000):
    """One challenger's change set against the recorded decisions. Pure over its inputs; raises behavior.Unavailable when Fusion's own analysis cannot be loaded."""
    eff = BH.effect(kit, changes, decisions, limit=limit)
    ok, _ = DG.confirmed_outcomes(kit, outcomes or {}) if outcomes else ({}, {})
    added = [m for m in eff["changed_decisions"] if m["effect"] == "ADDS_EXPOSURE"]
    removed = [m for m in eff["changed_decisions"] if m["effect"] == "REMOVES_EXPOSURE"]
    executable = [m for m in eff["changed_decisions"] if m["classification"] == "DECISION_EFFECT_CONFIRMED"]
    unevaluated = [m for m in eff["changed_decisions"] if m["classification"] == "DOWNSTREAM_CONSTRAINT_UNKNOWN"]
    confirmed_ids = {m["decision_id"] for m in executable}
    # only a decision whose whole downstream path was evaluated AND whose settled outcome passes the evidence gate is a confirmed valuation; an added exposure whose risk, margin and execution were never
    # evaluated is valued DIAGNOSTICALLY (the settled result is real, but the trade is not known to be takeable), exactly as Fusion's own universe screen treats it
    resolved_add = [m for m in added if m["decision_id"] in ok and m["decision_id"] in confirmed_ids]
    resolved_rem = [m for m in removed if m["decision_id"] in ok and m["decision_id"] in confirmed_ids]
    diag_add = [m for m in added if m["decision_id"] in ok and m["decision_id"] not in confirmed_ids]
    gain_add = sum(ok[m["decision_id"]]["pnl"] for m in resolved_add)
    loss_rem = sum(ok[m["decision_id"]]["pnl"] for m in resolved_rem)
    diag_gain = sum(ok[m["decision_id"]]["pnl"] for m in diag_add)
    n = eff["evaluated"]
    used = {"CANDLE_BOUNDED_ESTIMATES"} if n else set()
    if resolved_add or resolved_rem or diag_add:
        used.add("REJECTED_OPPORTUNITY_COUNTERFACTUALS")
    n_res = len(resolved_add) + len(resolved_rem)
    if eff["changed"] == 0:
        verdict, why = "NO_INCREMENTAL_BEHAVIOR", "the challenger changes none of the recorded decisions, so it has demonstrated no incremental decision value"
    elif unevaluated and not n_res:
        verdict, why = "BEHAVIOR_CHANGED_DOWNSTREAM_UNEVALUATED", (f"{eff['changed']} decisions would change but risk, capital, exposure and leverage were never evaluated for them: "
                                                                     "a full replay through the real pipeline is needed before any of them is known to be executable")
    elif not n_res:
        verdict, why = "BEHAVIOR_CHANGED_FINANCIALLY_UNRESOLVED", f"{eff['changed']} decisions would change but none has a settled, confirmable alternative outcome yet"
    elif unevaluated:
        verdict, why = "BEHAVIOR_CHANGED_PARTIALLY_RESOLVED", f"{eff['changed']} decisions would change; {n_res} have confirmed valuations and {len(unevaluated)} still have unevaluated downstream conditions"
    else:
        verdict, why = "BEHAVIOR_CHANGED_FINANCIALLY_RESOLVED", "every changed decision has a confirmed valuation; this is still a decision-level estimate, not a portfolio result"
    return dict(version=VERSION, verdict=verdict, reason=why, changes={k: list(v) for k, v in changes.items()},
                population=dict(eligible_opportunities=n, population_digest=digest(sorted((m.get("decision_id") or "") for m in eff["changed_decisions"]) + [n])[:16]),
                altered_decisions=eff["changed"], unchanged_decisions=n - eff["changed"], executable_alternatives=len(executable), downstream_unevaluated=len(unevaluated),
                new_trades_introduced=len(added), existing_trades_removed=len(removed), by_classification=eff["by_classification"], remaining_blockers=eff["remaining_blockers"],
                financially_resolved=n_res, unresolved_alternatives=len(added) + len(removed) - n_res, needs_full_replay=bool(unevaluated),
                independent_opportunity_count=n,
                decision_level_comparison=dict(basis="independent per-decision valuation from settled counterfactuals; margin, concurrency and correlation are not applied",
                                               added_exposure_settled_net_usd=round(gain_add, 6) if resolved_add else None, removed_exposure_forgone_net_usd=round(loss_rem, 6) if resolved_rem else None,
                                               versus_no_trade_net_usd=round(gain_add - loss_rem, 6) if n_res else None,
                                               diagnostic_only=dict(added_exposure_settled_net_usd=round(diag_gain, 6) if diag_add else None, decisions=len(diag_add),
                                                                    status="NOT_CONFIRMED: downstream risk, margin and execution were never evaluated, so these trades are not known to be takeable")),
                comparators={c: ("COMPUTED_ABOVE" if c == "NO_TRADE_CASH" and n_res else "NOT_COMPUTED: needs the portfolio-level replay") for c in PORTFOLIO_COMPARATORS},
                confirmed_execution_requirement=dict(required=EXECUTION_REQUIRED, available=executed_trades, satisfied=executed_trades >= EXECUTION_REQUIRED,
                                                     note="behavioural screening never substitutes for confirmed execution evidence"),
                evidence_pathways=pathways(used), promotion_eligible=False, training_eligible=False, no_trade_can_be_optimal=True,
                note="no minimum trading frequency exists: with no reliable evidence of positive expected value, no trade is the supported decision")


def run(ctl, mode=None, kit=None):
    """Screen every challenger the controller knows whose historical screening was not replayable, over the recorded decisions. Idempotent (a screen is recorded once per change set and population)."""
    from .. import fusionview as FV
    from . import followup as FU
    db, now = ctl.db, ctl.now
    out = dict(screened=0, new=0, no_incremental_behavior=0, skipped=None)
    cands = db.execute("""SELECT c.candidate_id,c.changes FROM pm_candidates c WHERE c.fusion_candidate_id IS NOT NULL AND EXISTS
                          (SELECT 1 FROM pm_transitions t WHERE t.candidate_id=c.candidate_id AND t.to_state='HISTORICAL_SCREENING')""").fetchall()
    if not cands:
        return out
    try:
        kit = kit or FU.kit_for(ctl.paths)
        decisions = FV.decisions(ctl.paths)
        outcomes = FV.outcomes(ctl.paths)
    except Exception as e:
        return dict(out, skipped=f"{type(e).__name__}: {e}"[:200])
    executed = sum(1 for d in decisions if d["action"] == "TRADE")
    for c in cands:
        try:
            ch = {k: [float(v[0]), float(v[1])] for k, v in json.loads(c["changes"]).items()}
            rep = screen(kit, ch, decisions, outcomes, executed)
        except Exception as e:
            out["skipped"] = f"{type(e).__name__}: {e}"[:200]
            continue
        out["screened"] += 1
        key = ST.parameter_digest(ch)
        new = db.execute("INSERT OR IGNORE INTO ev_behavior_screens(candidate_key,population_digest,pathway,report,at_ms) VALUES(?,?,?,?,?)",
                         (key, rep["population"]["population_digest"], "REJECTED_OPPORTUNITY_COUNTERFACTUALS" if rep["financially_resolved"] else "CANDLE_BOUNDED_ESTIMATES", dump(rep), now)).rowcount
        out["new"] += new
        out["no_incremental_behavior"] += int(rep["verdict"] == "NO_INCREMENTAL_BEHAVIOR")
    return out
