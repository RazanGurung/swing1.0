"""Root-cause diagnosis. A diagnosis is a structured claim with its evidence, its contradictions, its sample size, the competing explanations and the reasons it may be wrong.
A single losing trade never establishes a systematic mistake, and a single winning trade never establishes good decision quality."""
import json
import math

from . import behavior as BH
from . import taxonomy as TX
from .reuse import Unavailable

MIN_SETTLED = 30                      # settled, confirmable counterfactual outcomes before a rejection audit says anything
MIN_SYSTEMATIC = 20                   # decisions before a pattern can be called systematic
ALPHA = 0.05


def poisson_binomial_tail(ps, k_obs, upper=True):
    """Exact P(wins >= k_obs) (upper) or P(wins <= k_obs) (lower) for independent Bernoulli(p_i)."""
    dist = [1.0]
    for p in ps:
        nxt = [0.0] * (len(dist) + 1)
        for k, m in enumerate(dist):
            nxt[k] += m * (1 - p)
            nxt[k + 1] += m * p
        dist = nxt
    return sum(dist[k_obs:]) if upper else sum(dist[:k_obs + 1])


# ---- confirmable settled outcomes ---------------------------------------------------------------------------------------------------------------------------------------
def confirmed_outcomes(kit, outcomes):
    """Outcomes that pass Fusion's own evidence gate (confirmable class, no missing/stale/approximate flag). The rest stay diagnostic and are counted, never used as proof."""
    gate = kit.correction.evidence_gate
    ok, rest = {}, {}
    for did, o in outcomes.items():
        confirmed, reasons = gate(o.get("pnl"), o.get("evidence"), o.get("flags"))
        (ok if confirmed else rest)[did] = dict(o, reasons=reasons)
    return ok, rest


def samples_from(decisions, outcomes):
    """(time, p_dir, y): p_dir is the stated probability of the direction Fusion leaned, y is 1 when the settled result in that direction was positive."""
    rows = []
    for d in decisions:
        o = outcomes.get(d["decision_id"])
        pf = d.get("p_fused")
        if o is None or pf is None or o.get("pnl") is None:
            continue
        p_dir = pf if pf >= 0.5 else 1 - pf
        rows.append((d.get("target_ms") or d.get("decided_ms") or 0, p_dir, 1 if o["pnl"] > 0 else 0))
    return rows


def calibration_evidence(kit, samples):
    """Reuses the economics engine's calibration selection: identity unless a calibration beats it out of sample. With little data the answer is INSUFFICIENT_EVIDENCE."""
    cal = kit.calibration
    proto = json.loads((kit.economics_dir / "protocols" / "economics_protocol_v1.json").read_text(encoding="utf-8"))["calibration"]
    sel = cal.select(samples, proto)
    rep = cal.report(samples, None, proto)
    return dict(status=sel["status"], n=len(samples), slope=rep["slope"], intercept=rep["intercept"], ece=rep["ece"], brier=rep["brier"], reason=sel["evidence"].get("reason"),
                chosen=sel["model"]["method"], model=sel["model"])


# ---- rejection audit (is the abstention justified?) ----------------------------------------------------------------------------------------------------------------------
def rejection_audit(kit, decisions, outcomes):
    """Among rejected decisions with a confirmable settled counterfactual: how many would have lost, how many would have won, and whether the mean is distinguishable from <= 0.
    The counterfactual is the shared simulator's predeclared alternative; hindsight-best leverage or exit is never used."""
    ok, rest = confirmed_outcomes(kit, {k: v for k, v in outcomes.items() if str(v.get("kind", "")).startswith("NO_TRADE")})
    rej = [d for d in decisions if d["action"] == "NO_TRADE"]
    vals = [(d["target_ms"], ok[d["decision_id"]]["pnl"]) for d in rej if d["decision_id"] in ok]
    vals.sort()
    pnl = [v for _, v in vals]
    out = dict(rejected=len(rej), settled_confirmed=len(pnl), diagnostic_only=len([d for d in rej if d["decision_id"] in rest]), unresolved=len(rej) - len(pnl) - len([d for d in rej if d["decision_id"] in rest]),
               would_have_lost=sum(1 for v in pnl if v <= 0), would_have_won=sum(1 for v in pnl if v > 0), mean_pnl=(sum(pnl) / len(pnl) if pnl else None))
    if len(pnl) < MIN_SETTLED:
        return dict(out, verdict="INSUFFICIENT_EVIDENCE", reason=f"{len(pnl)} confirmable settled counterfactuals; {MIN_SETTLED} are needed before an abstention audit can conclude anything")
    block = max(2, len(pnl) // 10)
    ci = kit.stats.block_bootstrap_mean(pnl, block, 400, 0.95, f"reject|{len(pnl)}|{round(sum(pnl), 6)}")
    out["interval"] = list(ci) if ci else None
    if ci and ci[0] > 0:
        return dict(out, verdict="SYSTEMATIC_MISSED_OPPORTUNITY", reason="the interval for the mean settled counterfactual result of rejected decisions lies above zero")
    if ci and ci[1] <= 0 or (out["mean_pnl"] is not None and out["mean_pnl"] <= 0):
        return dict(out, verdict="REJECTIONS_JUSTIFIED", reason="rejected decisions would not have earned money on the shared simulator's predeclared alternative")
    return dict(out, verdict="NOT_DISTINGUISHABLE", reason="the interval for the mean settled counterfactual result includes zero")


# ---- decision quality versus financial outcome (profit is not proof, loss is not proof) -----------------------------------------------------------------------------------------
def decision_quality(d, outcome):
    """Separates the financial result from the quality of the decision as recorded at decision time. A trade taken with non-positive recorded expectation is UNSUPPORTED even when it
    won; a trade taken with positive expectation and adequate edge is SUPPORTED even when it lost."""
    if d["action"] != "TRADE":
        return dict(quality="NOT_A_TRADE", financial=None)
    stages = json.loads(d["stages"]) if isinstance(d.get("stages"), str) else (d.get("stages") or [])
    by = {s["stage"]: (s.get("data") or {}) for s in stages}
    asm, ev = by.get("NO_TRADE_ASSESSMENT", {}), by.get("EXPECTED_VALUE", {})
    ev_unit = asm.get("ev_unit", ev.get("ev_unit"))
    edge, min_edge = asm.get("edge"), asm.get("min_edge")
    if ev_unit is None or edge is None or min_edge is None:
        quality = "INDETERMINATE"
    elif ev_unit > 0 and edge >= min_edge:
        quality = "SUPPORTED"
    else:
        quality = "UNSUPPORTED"
    pnl = (outcome or {}).get("pnl")
    fin = None if pnl is None else ("PROFIT" if pnl > 0 else "LOSS")
    return dict(quality=quality, financial=fin, ev_unit=ev_unit, edge=edge, min_edge=min_edge)


def trade_review(decisions, outcomes):
    """Per-trade review plus the only statement about luck that a sample can support: whether the number of wins is surprising given the probabilities Fusion stated."""
    reviews, ps, wins = [], [], 0
    for d in decisions:
        if d["action"] != "TRADE":
            continue
        o = outcomes.get(d["decision_id"])
        q = decision_quality(d, o)
        reviews.append(dict(decision_id=d["decision_id"], **q))
        if o and o.get("pnl") is not None and d.get("p_fused") is not None:
            ps.append(d["p_fused"] if (d.get("side") or 1) > 0 else 1 - d["p_fused"])
            wins += 1 if o["pnl"] > 0 else 0
    out = dict(trades=len(reviews), settled=len(ps), wins=wins, reviews=reviews)
    if len(ps) < MIN_SYSTEMATIC:
        out.update(verdict="INSUFFICIENT_EVIDENCE", reason=f"{len(ps)} settled trades; a systematic claim about skill or error needs {MIN_SYSTEMATIC}")
        return out
    lo = poisson_binomial_tail(ps, wins, upper=False)
    hi = poisson_binomial_tail(ps, wins, upper=True)
    out.update(expected_wins=sum(ps), p_fewer=lo, p_more=hi)
    if lo < ALPHA:
        out.update(verdict="SYSTEMATIC_OVERCONFIDENCE", reason="fewer wins than the stated probabilities imply, beyond what chance explains")
    elif hi < ALPHA:
        out.update(verdict="SYSTEMATIC_UNDERCONFIDENCE", reason="more wins than the stated probabilities imply, beyond what chance explains")
    else:
        out.update(verdict="WITHIN_EXPECTED_VARIANCE", reason="the win count is consistent with the probabilities Fusion stated")
    return out


# ---- group diagnosis ----------------------------------------------------------------------------------------------------------------------------------------------------------
def diagnose_group(kit, effects, decisions, outcomes):
    """effects: behavioural-effect summaries of every distinct change in the group. Combines them with the calibration and rejection evidence into one diagnosis."""
    blockers = {}
    evaluated = 0
    for e in effects:
        evaluated = max(evaluated, e["evaluated"])
        for k, v in e["remaining_blockers"].items():
            blockers[k] = max(blockers.get(k, 0), v)
    binding = max(blockers.items(), key=lambda kv: (kv[1], kv[0]))[0] if blockers else None
    ok, _ = confirmed_outcomes(kit, outcomes)
    samples = samples_from(decisions, ok)
    cal = calibration_evidence(kit, samples) if samples else dict(status="INSUFFICIENT_EVIDENCE", n=0, reason="no settled confirmable outcomes")
    audit = rejection_audit(kit, decisions, outcomes)
    root = TX.BLOCKER_TO_CLASS.get(binding, "NO_BEHAVIORAL_EFFECT")
    assets = sorted({d["asset"] for d in decisions})
    regimes = sorted({str(d.get("regime") or "UNKNOWN") for d in decisions})
    supporting = [f"{blockers.get(binding, 0)} of {evaluated} recorded decisions still fail {binding} after every change in this group"] if binding else []
    contradicting = []
    competing = []
    if binding == "EXPECTED_VALUE_POSITIVE":
        competing = ["EDGE_ESTIMATION_ERROR: stated probabilities are too close to 0.5 for the realised moves", "PAYOFF_ESTIMATION_ERROR: the expected move per unit of volatility is understated",
                     "COST_ESTIMATION_ERROR: the cost estimate is larger than what execution actually costs", "REJECTION_JUSTIFIED: the expected net return really is non-positive"]
    if audit["verdict"] == "REJECTIONS_JUSTIFIED":
        contradicting.append(f"{audit['would_have_lost']} of {audit['settled_confirmed']} settled rejected decisions would have lost money: the rejections look right")
    if audit["verdict"] == "SYSTEMATIC_MISSED_OPPORTUNITY":
        supporting.append("rejected decisions would on average have earned money on the predeclared alternative")
    needs = []
    if cal["status"] == "INSUFFICIENT_EVIDENCE":
        needs.append(f"at least {80 - cal.get('n', 0)} more settled, confirmable outcomes before a calibration change can be justified")
    if audit["verdict"] == "INSUFFICIENT_EVIDENCE":
        needs.append(audit["reason"])
    # the same shortfalls as data, so a waiting question can say exactly how far it is from its requirement and what would close the gap (the thresholds themselves are unchanged)
    shortfall = []
    if cal["status"] == "INSUFFICIENT_EVIDENCE":
        shortfall.append(dict(requirement="INDEPENDENT_CALIBRATION_OBSERVATIONS", available=cal.get("n", 0), required=80, missing=max(0, 80 - cal.get("n", 0)),
                              resolved_by="settled, confirmable outcomes of recorded decisions (one per independent opportunity)"))
    if audit["verdict"] == "INSUFFICIENT_EVIDENCE":
        shortfall.append(dict(requirement="CONFIRMABLE_ABSTENTION_OUTCOMES", available=audit["settled_confirmed"], required=MIN_SETTLED, missing=max(0, MIN_SETTLED - audit["settled_confirmed"]),
                              resolved_by="settled counterfactuals of rejected decisions on the shared simulator's predeclared alternative"))
    quality = "CONFIRMABLE_SETTLED" if samples else "NO_SETTLED_OUTCOMES"
    times = [d["target_ms"] for d in decisions if d.get("target_ms")]
    return dict(root_cause=root, binding_condition=binding, supporting=supporting, contradicting=contradicting, sample_size=evaluated, settled_confirmable=len(samples),
                period=dict(start_ms=min(times) if times else None, end_ms=max(times) if times else None), assets=assets, regimes=regimes, evidence_quality=quality,
                calibration=dict((k, v) for k, v in cal.items() if k != "model"), rejection_audit=audit, competing_explanations=competing,
                why_it_may_be_wrong=["a few dozen decisions from one market period cannot separate a calibration error from an unlucky stretch", "counterfactual outcomes for rejected decisions are model-based, not executions"],
                needs=needs, shortfall=shortfall, single_event_rule="no single winning or losing decision is treated as a pattern")
