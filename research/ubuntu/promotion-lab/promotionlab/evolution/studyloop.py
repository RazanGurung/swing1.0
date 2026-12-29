"""Failure-driven research over a registered historical study: diagnose -> hypotheses -> walk-forward evaluation of corrections -> follow-up experiment when a correction fails.

Boundaries that are enforced here, not just documented
  * a correction is judged on FINANCIAL evidence (trade P&L) and on CALIBRATION evidence (probabilities) separately; a better Brier score never makes a correction profitable (`findings.separate_verdicts`);
  * only corrections whose effect on recorded P&L is exactly knowable are evaluated: removing recorded trades. Adding trades or changing leverage needs a position-specific simulation of opportunities
    the study never traded, which its rows cannot supply, so those hypotheses end in REQUIRES_NEW_CAPABILITY and are never estimated by scaling;
  * a rule is selected from PAST weeks only (a two-week lag) and applied to the next week, but the hypotheses themselves were suggested by this same population, so no verdict here can exceed
    AWAITING_PROSPECTIVE_VALIDATION and nothing is ever published to Fusion's proposal inbox from study evidence;
  * a correction that fails is remembered by material identity, so an equivalent one is not tried again, and a bounded number of alternatives follow before the problem is parked with an explicit
    follow-up experiment (sample needed, current rate, projected weeks)."""
import math
import random
import statistics

from .. import db as DB
from ..config import dump, digest
from . import findings as FD
from . import store as ST
from . import studies as SU

LIMITS = dict(max_hypotheses_per_problem=3, lag_weeks=2, min_matured_trades=10, min_kept_trades=15, edge_grid=(0.06, 0.07, 0.08, 0.09, 0.10), power_z=2.8)
EVIDENCE = "HISTORICAL_WALK_FORWARD"
VERDICT_CEILING = "AWAITING_PROSPECTIVE_VALIDATION"


class _DryRun(Exception):
    pass


# ---- correction rules: each returns the set of (asset, slot) trades it would NOT have taken in a week, learning only from earlier weeks ---------------------------------------------------------
def _weeks(trades):
    return sorted({t["week"] for t in trades})


def _matured(trades, week, all_weeks):
    i = all_weeks.index(week)
    cut = all_weeks[i - LIMITS["lag_weeks"]] if i - LIMITS["lag_weeks"] >= 0 else None
    return [t for t in trades if cut is not None and t["week"] <= cut]


def rule_asset_abstain(trades, all_weeks):
    out = set()
    for w in all_weeks:
        past = _matured(trades, w, all_weeks)
        for a in {t["asset"] for t in trades}:
            xs = [t["pnl"] for t in past if t["asset"] == a]
            if len(xs) >= LIMITS["min_matured_trades"] and sum(xs) < 0:
                out |= {(t["asset"], t["slot"]) for t in trades if t["week"] == w and t["asset"] == a}
    return out


def rule_regime_abstain(trades, all_weeks):
    out = set()
    for w in all_weeks:
        past = _matured(trades, w, all_weeks)
        for g in {t["regime"] for t in trades}:
            xs = [t["pnl"] for t in past if t["regime"] == g]
            if len(xs) >= LIMITS["min_matured_trades"] and sum(xs) < 0:
                out |= {(t["asset"], t["slot"]) for t in trades if t["week"] == w and t["regime"] == g}
    return out


def rule_edge_floor(trades, all_weeks):
    out = set()
    for w in all_weeks:
        past = _matured(trades, w, all_weeks)
        best, best_net = 0.0, sum(t["pnl"] for t in past)
        for f in LIMITS["edge_grid"]:
            kept = [t for t in past if t["edge"] >= f]
            if len(kept) >= LIMITS["min_kept_trades"] and sum(t["pnl"] for t in kept) > best_net:
                best, best_net = f, sum(t["pnl"] for t in kept)
        if best:
            out |= {(t["asset"], t["slot"]) for t in trades if t["week"] == w and t["edge"] < best}
    return out


def rule_thin_evidence(trades, all_weeks):
    """Fixed rule, not learned: skip entries that carry an upstream evidence fallback (the uncertainty penalty the legacy arm applied, restricted to evidence that is actually thin)."""
    return {(t["asset"], t["slot"]) for t in trades if t["fallbacks"]}


class Hyp:
    def __init__(self, hid, mechanism, kind, rule=None, params=None, needs=None, target="FUSION", capability=None):
        self.id, self.mechanism, self.kind, self.rule, self.params, self.needs, self.target, self.capability = hid, mechanism, kind, rule, params or {}, needs, target, capability


SIM_NEEDS = ("position-specific simulation of opportunities the study did not trade: the rows record no entry or exit price path, so other leverage levels, exits or additional entries "
             "cannot be evaluated without scaling recorded results, which is not permitted")

HYPOTHESES = {
    "ETH_NEGATIVE_TRADE_VALUE": [
        Hyp("ABSTAIN_ON_ASSET_WITH_NEGATIVE_MATURED_RESULT", "stop entering an asset whose matured trades have lost money", "REMOVAL", rule_asset_abstain, dict(scope="asset"), capability=("per-asset eligibility", None)),
        Hyp("RAISE_ENTRY_EDGE_FLOOR", "require a larger edge before entry, chosen from matured weeks", "REMOVAL", rule_edge_floor, dict(min_edge=(0.0, 0.06)), capability=("min_edge", "min_edge")),
        Hyp("REGIME_ABSTENTION", "stop entering regimes whose matured trades have lost money", "REMOVAL", rule_regime_abstain, dict(scope="regime"), capability=("regime eligibility", None)),
        Hyp("LOWER_LEVERAGE_ON_ETH", "reduce leverage where results were negative", "SIMULATION", needs=SIM_NEEDS)],
    "WEIGHTING_NO_ACTION_EFFECT": [
        Hyp("RETAIN_WEIGHTING_MONITOR_CALIBRATION", "no action correction exists: the weights are near uniform and moved no decision; keep them and monitor calibration only", "NO_ACTION", target="DYNAMIC_WEIGHTING"),
        Hyp("SHARPER_WEIGHTS", "let the weighting engine express larger differences between models", "SIMULATION", target="DYNAMIC_WEIGHTING",
            needs="a weighting variant evaluated prospectively on decisions; sharper weights change probabilities in ways this study cannot price without new forecasts")],
    "RISK_CONSULTED_NO_ACTION_EFFECT": [
        Hyp("RETAIN_RISK_LIMITS_TEST_HIGHER_REQUEST", "keep the limits; the study never asked for leverage high enough to reach them", "NO_ACTION", target="RISK"),
        Hyp("EXERCISE_THE_LIMITS", "evaluate requested leverage above the observed range to see whether the limits bind", "SIMULATION", target="RISK", needs=SIM_NEEDS)],
    "MISSING_INPUT_PENALTY_REMOVAL": [
        Hyp("SKIP_ENTRIES_ON_THIN_EVIDENCE", "re-apply an uncertainty penalty only where upstream evidence is actually thin", "REMOVAL", rule_thin_evidence, dict(scope="fallbacks"), capability=("fallback-conditioned penalty", None)),
        Hyp("RAISE_ENTRY_EDGE_FLOOR", "require a larger edge before entry, chosen from matured weeks", "REMOVAL", rule_edge_floor, dict(min_edge=(0.0, 0.06)), capability=("min_edge", "min_edge")),
        Hyp("ISOLATE_THE_PENALTY", "an arm that changes only the uncertainty penalty", "SIMULATION", needs="a matched arm that holds probabilities fixed while varying the penalty; the legacy arm changes both")],
    "WINRATE_VS_NEGATIVE_RETURN": [
        Hyp("RAISE_ENTRY_EDGE_FLOOR", "require a larger edge before entry, chosen from matured weeks", "REMOVAL", rule_edge_floor, dict(min_edge=(0.0, 0.06)), capability=("min_edge", "min_edge")),
        Hyp("ASYMMETRIC_EXIT", "change the exit so losses are cut earlier than wins", "SIMULATION", needs=SIM_NEEDS),
        Hyp("ABSTAIN_ON_ASSET_WITH_NEGATIVE_MATURED_RESULT", "stop entering an asset whose matured trades have lost money", "REMOVAL", rule_asset_abstain, dict(scope="asset"), capability=("per-asset eligibility", None))],
}


# ---- evaluation -------------------------------------------------------------------------------------------------------------------------------------------------------------------
def evaluate(opps, hyp):
    trades = FD.trades_of(opps)
    weeks = sorted({r["week"] for r in opps})
    skipped = hyp.rule(trades, weeks)
    removed = [t for t in trades if (t["asset"], t["slot"]) in skipped]
    delta_by_week = {w: -sum(t["pnl"] for t in removed if t["week"] == w) for w in weeks}
    affected_ind = FD.independent(removed)
    ci = FD.boot_weeks(delta_by_week, lambda xs: sum(xs) / len(xs))
    net = sum(delta_by_week.values())
    sv = FD.separate_verdicts(0.0, net, len(removed), affected_ind)                      # a removal rule changes no probability: calibration delta is exactly zero
    if affected_ind < FD.MIN_INDEPENDENT:
        verdict = "INSUFFICIENT_EVIDENCE"
    elif ci["lo"] is not None and ci["lo"] > 0:
        verdict = "HISTORICAL_IMPROVEMENT"
    elif ci["hi"] is not None and ci["hi"] < 0:
        verdict = "HISTORICAL_DETERIORATION"
    else:
        verdict = "NO_MEASURABLE_IMPROVEMENT"
    kept = [t for t in trades if (t["asset"], t["slot"]) not in skipped]
    return dict(hypothesis=hyp.id, evidence_class=EVIDENCE, selection_exposed=True, rule="past-only walk-forward, two-week lag", trades_before=len(trades), trades_removed=len(removed),
                independent_removed=affected_ind, weeks_changed=sum(1 for v in delta_by_week.values() if v), net_before=sum(t["pnl"] for t in trades), net_after=sum(t["pnl"] for t in kept),
                financial_delta=net, financial_delta_ci95=[ci["lo"], ci["hi"]], p_delta_le_zero=ci["p_le_zero"], calibration_delta=0.0, financial_verdict=verdict, calibration_verdict=sv["calibration"],
                profitability_established=False, ceiling=VERDICT_CEILING, in_sample_note="the hypotheses were suggested by this population; even a walk-forward gain here is exploratory")


def capability(hyp, kit):
    """(deployable with existing parameters?, explanation). Fusion's own tunable list decides; nothing is assumed."""
    if hyp.capability is None:
        return None, ""
    name, param = hyp.capability
    try:
        bounds = kit.tunable_bounds() if kit else {}
    except Exception:                                                                    # noqa: BLE001 - an unreadable Fusion is reported, never guessed at
        return False, f"{name}: Fusion's tunable parameters could not be read"
    if param and param in bounds:
        return True, f"{param} is an approved tunable (bounds {bounds[param]})"
    return False, f"{name} is not an approved Fusion parameter"


def sample_plan(opps, removed_net_per_trade_sd, per_week_independent, target_effect):
    """Independent trades needed to detect `target_effect` of mean P&L per trade at the conventional 80% power, and how long that takes at the observed accrual rate."""
    if not target_effect or not removed_net_per_trade_sd:
        return None
    n = math.ceil(LIMITS["power_z"] ** 2 * removed_net_per_trade_sd ** 2 / target_effect ** 2)
    weeks = math.ceil(n / per_week_independent) if per_week_independent else None
    return dict(independent_trades_needed=n, observed_independent_per_week=per_week_independent, projected_weeks=weeks, feasible_by_waiting=bool(weeks and weeks <= 104),
                advice=None if weeks and weeks <= 104 else "waiting for more trades will not settle this: the effect is small against the noise. Use a source with far more observations per week (position-specific simulation of every "
                                                          "opportunity, not only the traded ones) or a correction with a larger expected effect",
                basis="normal approximation, two-sided 5%, 80% power; an estimate, not a guarantee")


# ---- orchestration ------------------------------------------------------------------------------------------------------------------------------------------------------------------
def run(db, now, study, kit=None, dry_run=False, mode="OBSERVE_ONLY"):
    """Idempotent. Everything is recorded in append-only tables; nothing is published and no study file is touched. dry_run rolls everything back and returns the same report."""
    opps = study.opportunities()
    for r in opps:
        r["study_id"] = study.study_id
    SU.one_study(opps)
    report = {}
    try:
        with DB.tx(db):
            sid, new = SU.register(db, now, study)
            report["study"] = dict(study.describe(), study_id=sid, newly_registered=new, same_population_as=SU.independence(db, sid), mode=mode, proposal_eligible=False,
                                   note="findings from this population cannot be confirmed by it; no proposal is published from study evidence")
            if study.kind != "INTELLIGENCE_V2":
                report["problems"] = {}
                report["note"] = "this study records forecasts and directional outcomes only: it is registered for calibration work and supports no financial finding"
                if dry_run:
                    raise _DryRun()
                return report
            diag = FD.diagnose_all(opps)
            report["problems"] = {}
            for key, f in diag.items():
                report["problems"][key] = _problem(db, now, sid, key, f, opps, kit)
            if dry_run:
                raise _DryRun()
    except _DryRun:
        report["dry_run"] = True
    return report


def _problem(db, now, sid, key, f, opps, kit):
    fid = "F-" + digest([sid, key])[:16]
    root = ST.research_id(fid, 0, None, digest([key]))
    db.execute("INSERT OR IGNORE INTO ev_study_findings VALUES(?,?,?,?,?,?,?,?,?)", (fid, sid, key, f["root_cause"], root, dump(f["calibration"]), dump(f["financial"]), dump(f), now))
    ST.add_lineage(db, now, research_id_=root, root=root, generation=0, hypothesis=key, source_engine="HISTORICAL_STUDY", target_engine="RESEARCH", failure_class=f["root_cause"], pdigest=digest([key]),
                   protocol="study-diagnosis@1", status="OBSERVATION_RECORDED", evidence_class="HISTORICAL_RECONSTRUCTION", origin="AUTONOMOUS", body=dict(study_id=sid, problem=key))
    for st in ("MISTAKE_OR_OPPORTUNITY_IDENTIFIED", "ROOT_CAUSE_ANALYSIS", "RESEARCH_QUESTION_CREATED"):
        ST.event(db, now, root, st, dict(root_cause=f["root_cause"], systematic=f["systematic"]))
    ST.provenance(db, now, root, "STUDY_EXECUTION", "MANUAL", sid)
    ST.provenance(db, now, root, "DIAGNOSIS", "AUTONOMOUS", fid)
    out = dict(finding=f, hypotheses=[], root_research_id=root)
    parent, gen, tried = root, 0, 0
    for h in HYPOTHESES.get(key, []):
        if h.kind == "REMOVAL" and tried >= LIMITS["max_hypotheses_per_problem"]:
            out["hypotheses"].append(dict(hypothesis=h.id, disposition="BUDGET_EXHAUSTED", reason="the per-problem hypothesis budget was used"))
            continue
        gen += 1
        pd = digest([key, h.id, h.params])[:16]
        rid = ST.research_id(root, gen, parent, pd)
        mkey = digest([h.id, h.params])[:16]
        prior = [m for m in ST.recall(db, "STUDY_HYPOTHESIS", mkey) if m["outcome"] == "FAILED" and m["ref"] != rid]
        res = dict(hypothesis=h.id, mechanism=h.mechanism, kind=h.kind, target_engine=h.target, research_id=rid, generation=gen)
        ST.add_lineage(db, now, research_id_=rid, root=root, parent_research=parent, generation=gen, hypothesis=h.id, source_engine="HISTORICAL_STUDY", target_engine=h.target, failure_class=f["root_cause"],
                       pdigest=pd, protocol="study-walk-forward@1", status="HYPOTHESIS_REGISTERED", evidence_class=EVIDENCE, origin="AUTONOMOUS", body=dict(mechanism=h.mechanism, kind=h.kind))
        ST.provenance(db, now, rid, "HYPOTHESIS", "AUTONOMOUS", fid)
        if prior and h.kind == "REMOVAL":
            res.update(disposition="DUPLICATE_PROPOSAL", reason="a materially equivalent hypothesis already failed and is remembered")
            ST.event(db, now, rid, "STOP_RESEARCH", res["reason"])
            out["hypotheses"].append(res)
            continue
        if h.kind == "REMOVAL":
            tried += 1                                                                   # only experiments consume the budget; a missing capability is not an experiment
        if h.kind == "NO_ACTION":
            res.update(disposition="RETAIN_INCUMBENT", reason=h.mechanism)
            ST.event(db, now, rid, "RETAIN_INCUMBENT", h.mechanism)
        elif h.kind == "SIMULATION":
            res.update(disposition="REQUIRES_NEW_CAPABILITY", reason=h.needs, missing_capability="position-specific simulation inputs for untraded opportunities")
            ST.event(db, now, rid, "REQUIRES_NEW_CAPABILITY", h.needs)
        else:
            ev = evaluate(opps, h)
            dep, why = capability(h, kit)
            ev["deployable_with_existing_parameters"], ev["capability_note"] = dep, why
            res["evaluation"] = ev
            ST.event(db, now, rid, "WALK_FORWARD_EVALUATION", ev)
            if ev["financial_verdict"] in ("HISTORICAL_IMPROVEMENT",):
                res.update(disposition="AWAITING_PROSPECTIVE_VALIDATION", reason="walk-forward improvement on the population that suggested it is exploratory; it needs unseen evidence")
                ST.event(db, now, rid, "WAIT_FOR_EVIDENCE", res["reason"])
            else:
                res.update(disposition="EXPERIMENT_FAILED", reason=f"financial verdict {ev['financial_verdict']}")
                ST.event(db, now, rid, "EXPERIMENT_FAILED", res["reason"])
                ST.remember(db, now, "STUDY_HYPOTHESIS", mkey, "FAILED", res["reason"], family=h.id, reconsider="when independent evidence beyond this population exists", ref=rid)
                ST.event(db, now, rid, "ALTERNATIVE_HYPOTHESIS_GENERATED", "the next listed alternative is evaluated")
        parent = rid
        out["hypotheses"].append(res)
    out["disposition"], out["follow_up"] = _final(db, now, root, key, out, opps)
    return out


def _final(db, now, root, key, out, opps):
    hs = out["hypotheses"]
    if any(h["disposition"] == "AWAITING_PROSPECTIVE_VALIDATION" for h in hs):
        d = "WAIT_FOR_EVIDENCE"
    elif all(h["disposition"] in ("RETAIN_INCUMBENT",) for h in hs if h["disposition"] not in ("REQUIRES_NEW_CAPABILITY", "BUDGET_EXHAUSTED")) and any(h["disposition"] == "RETAIN_INCUMBENT" for h in hs):
        d = "RETAIN_INCUMBENT"
    elif any(h["disposition"] == "REQUIRES_NEW_CAPABILITY" for h in hs):
        d = "REQUIRES_NEW_CAPABILITY"
    else:
        d = "WAIT_FOR_EVIDENCE"
    trades = FD.trades_of(opps)
    weeks = len({r["week"] for r in opps})
    sd = statistics.pstdev([t["pnl"] for t in trades]) if len(trades) > 1 else 0
    per_week = FD.independent(trades) / weeks if weeks else 0
    mean = abs(statistics.mean([t["pnl"] for t in trades])) if trades else 0
    fu = dict(kind="COLLECT_MORE_EVIDENCE", where="prospective shadow decisions or unseen historical weeks; never this population",
              missing_capabilities=sorted({h.get("missing_capability") for h in hs if h.get("missing_capability")}),
              sample=sample_plan(opps, sd, per_week, mean / 2) if d != "RETAIN_INCUMBENT" else None,
              review="reconsider when new independent evidence exists or the missing capability is delivered")
    ST.event(db, now, root, d, fu)
    return d, fu
