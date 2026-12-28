"""Root-cause research: hypotheses, the decision-stage dependency check, bounded challengers and proposal documents. Pure.

The dependency check is the rule that a correction must act on the stage that actually stopped a decision. Lowering a downstream threshold (e.g. a score hurdle) cannot rescue an opportunity that was
rejected earlier because its expected net return was negative; such a proposal is rejected BEFORE any expensive experiment, with the recorded reason. It replays only stored stage data."""
import hashlib
import json

from . import economics_core as EC

STAGE_OF = {"min_edge": "NO_TRADE_ASSESSMENT", "shrink_k": "DISAGREEMENT_AND_UNCERTAINTY", "disagreement_penalty": "DISAGREEMENT_AND_UNCERTAINTY", "hurdle_usd": "LEVERAGE_SELECTION",
            "risk_aversion": "LEVERAGE_ALTERNATIVES", "liq_penalty": "LEVERAGE_ALTERNATIVES", "stop_sigma": "LEVERAGE_ALTERNATIVES", "risk_budget_frac": "LEVERAGE_ALTERNATIVES",
            "portfolio_risk_frac": "PORTFOLIO_EXPOSURE", **{k: "EXPECTED_VALUE" for k in EC.DEFAULTS}}
ORDER = ("DISAGREEMENT_AND_UNCERTAINTY", "EXPECTED_VALUE", "NO_TRADE_ASSESSMENT", "LEVERAGE_SELECTION", "LEVERAGE_ALTERNATIVES", "PORTFOLIO_EXPOSURE")
FAMILY_OF = {"calib_slope": "CALIBRATED_PROBABILITY", "calib_intercept": "CALIBRATED_PROBABILITY", "win_scale": "ASYMMETRIC_PAYOFF", "loss_scale": "ASYMMETRIC_PAYOFF", "cost_scale": "CONDITIONAL_COST", "shrink_k": "UNCERTAINTY_CALIBRATION"}
INEFFECTIVE, EFFECTIVE, INSUFFICIENT = "INEFFECTIVE", "EFFECTIVE", "INSUFFICIENT_STORED_INPUTS"


def replay_decision(rec, changes):
    """Would `changes` ({param: [old, new]}) change this recorded decision's outcome at the stage it stopped? `rec` = dict(action, no_trade_reason, p_fused, uncertainty, p_adjusted, sigma_8h, cost,
    edge, min_edge, side, move_per_sigma). Returns dict(effect, reason)."""
    new = {k: float(v[1]) for k, v in changes.items()}
    reason = rec.get("no_trade_reason")
    if rec.get("action") == "TRADE":
        return dict(effect="UNKNOWN", reason="an executed trade's response needs a full replay of leverage selection")
    if reason not in ("EDGE_DOES_NOT_COVER_COSTS", "EDGE_BELOW_MINIMUM"):
        return dict(effect="NONE", reason=f"the decision stopped at {reason}, before any of these parameters is read")
    p_adj, sig8, cost, mps = rec.get("p_adjusted"), rec.get("sigma_8h"), rec.get("cost"), rec.get("move_per_sigma", 0.8)
    if None in (p_adj, sig8, cost):
        return dict(effect="UNKNOWN", reason="stored expected-value inputs are missing")
    if "shrink_k" in new:
        pf, u = rec.get("p_fused"), rec.get("uncertainty")
        if None in (pf, u):
            return dict(effect="UNKNOWN", reason="stored fusion inputs are missing")
        p_adj = 0.5 + (pf - 0.5) * max(0.0, 1 - new["shrink_k"] * u)
    side = rec.get("side") or (1 if p_adj > 0.5 else -1)
    econ = {k: v for k, v in new.items() if k in EC.DEFAULTS}
    ev = EC.economics_ev_unit(p_adj, side, sig8, cost, mps, econ)["ev_unit"]
    edge = abs(p_adj - 0.5)
    min_edge = new.get("min_edge", rec.get("min_edge", 0.02))
    after = dict(ev_positive=ev > 0, edge_ok=edge >= min_edge)
    downstream_only = [k for k in new if STAGE_OF.get(k) in ("LEVERAGE_SELECTION", "LEVERAGE_ALTERNATIVES", "PORTFOLIO_EXPOSURE")]
    if after["ev_positive"] and after["edge_ok"]:
        return dict(effect="WOULD_PASS_STOPPING_STAGE", reason="every condition at the stopping stage would pass; risk and sizing stages were never evaluated for this decision", ev_unit=ev)
    why = [] if after["ev_positive"] else [f"expected net return per unit notional stays {ev:+.6f}"]
    if not after["edge_ok"]:
        why.append(f"edge {edge:.5f} stays below the minimum {min_edge}")
    if downstream_only:
        why.append(", ".join(downstream_only) + " act only on stages this decision never reached")
    return dict(effect="NONE", reason="; ".join(why), ev_unit=ev)


def dependency_check(records, changes, min_effective=1):
    """Run `replay_decision` over the recorded universe. INEFFECTIVE when no decision's outcome could change; the verdict lists the reasons so the rejection is explainable and remembered."""
    results = [replay_decision(r, changes) for r in records]
    would = sum(1 for r in results if r["effect"] == "WOULD_PASS_STOPPING_STAGE")
    unknown = sum(1 for r in results if r["effect"] == "UNKNOWN")
    reasons = {}
    for r in results:
        reasons[r["reason"]] = reasons.get(r["reason"], 0) + 1
    verdict = EFFECTIVE if would >= min_effective else (INSUFFICIENT if unknown == len(results) and results else INEFFECTIVE)
    return dict(verdict=verdict, decisions=len(results), would_change=would, unknown=unknown, reasons=sorted(reasons.items(), key=lambda kv: -kv[1])[:5])


# ---- bounded challengers --------------------------------------------------------------------------------------------------------------------------
def bounded_step(current, target, bounds, max_step=0.25):
    """Move from `current` toward `target` by at most `max_step` of the current value (Fusion's own rule) and never outside `bounds`. From a zero current value the step is limited by the bound alone."""
    lo, hi = bounds
    if current:
        delta = max(-abs(current) * max_step, min(abs(current) * max_step, target - current))
    else:
        delta = target - current
    return round(min(hi, max(lo, current + delta)), 6)


def hypotheses_from(patterns, calibration_model, payoff, cost_bias, current):
    """Turn recurring patterns into explicit, bounded, testable hypotheses. One per supported pattern, each naming the causal stage, the incumbent behaviour and the exact bounded change."""
    out = []
    for p in patterns:
        name = p["pattern"]
        changes, family, stage, mech = None, None, "EXPECTED_VALUE", None
        if name in ("OVERCONFIDENT_PROBABILITY", "UNDERCONFIDENT_PROBABILITY") and calibration_model and calibration_model["method"] == "SHRUNK_LOGISTIC":
            tgt = calibration_model["params"]
            family, stage = "CALIBRATED_PROBABILITY", "EXPECTED_VALUE"
            changes = {"calib_slope": [current["calib_slope"], bounded_step(current["calib_slope"], tgt["slope"], EC.BOUNDS["calib_slope"])]}
            mech = "recalibrating stated probabilities to observed frequencies changes the sign of the expectation only where stated probability exceeded the observed one"
        elif name == "ASYMMETRIC_PAYOFF_IGNORED" and payoff and payoff.get("status") == "ESTIMATED":
            family = "ASYMMETRIC_PAYOFF"
            changes = {"win_scale": [current["win_scale"], bounded_step(current["win_scale"], payoff["win_scale"], EC.BOUNDS["win_scale"])],
                       "loss_scale": [current["loss_scale"], bounded_step(current["loss_scale"], payoff["loss_scale"], EC.BOUNDS["loss_scale"])]}
            mech = "separating winning from losing magnitude replaces the symmetric payoff assumption with the empirically supported one"
        elif name in ("UNDERESTIMATED_EXECUTION_COST", "EXCESSIVE_EXECUTION_COST_ESTIMATE") and cost_bias is not None:
            family = "CONDITIONAL_COST"
            changes = {"cost_scale": [current["cost_scale"], bounded_step(current["cost_scale"], current["cost_scale"] * (1 + cost_bias), EC.BOUNDS["cost_scale"])]}
            mech = "scaling the cost estimate toward the realised cost removes a systematic cost error"
        elif name in ("SYSTEMATIC_EV_UNDERESTIMATION", "SYSTEMATIC_EV_OVERESTIMATION", "VOLATILITY_MODEL_ERROR") and payoff and payoff.get("status") == "ESTIMATED":
            family = "EMPIRICAL_MOVE_MAGNITUDE"
            s = (payoff["win_scale"] + payoff["loss_scale"]) / 2
            changes = {"win_scale": [current["win_scale"], bounded_step(current["win_scale"], s, EC.BOUNDS["win_scale"])], "loss_scale": [current["loss_scale"], bounded_step(current["loss_scale"], s, EC.BOUNDS["loss_scale"])]}
            mech = "scaling both magnitudes to the empirically observed move size corrects a symmetric over- or under-estimate"
        elif name == "EXCESSIVE_UNCERTAINTY_SHRINKAGE":
            family, stage = "UNCERTAINTY_CALIBRATION", "DISAGREEMENT_AND_UNCERTAINTY"
            cur = current.get("shrink_k", 1.0)
            changes = {"shrink_k": [cur, bounded_step(cur, cur * 0.75, (0.5, 2.0))]}
            mech = "a smaller shrinkage coefficient keeps more of the fused edge when shrinkage, not the forecast, removed most of it"
        if not changes:
            continue
        changes = {k: v for k, v in changes.items() if abs(v[1] - v[0]) > 1e-9}
        if not changes:
            continue
        out.append(dict(pattern=name, family=family, causal_stage=stage, changes=changes, mechanism=mech, question=hypothesis_question(name, changes)))
    return out


def hypothesis_question(pattern, changes):
    return f"Does the bounded change {json.dumps({k: v[1] for k, v in changes.items()}, sort_keys=True)} reduce the recurring pattern {pattern} on unseen opportunities without adding losses?"


def challenger_spec(h, parent_policy, parent_digest, evidence, now_ms, protocol):
    """An immutable challenger: identity is the digest of (parent, changes). Contains no executable content."""
    body = dict(parent_policy=parent_policy, parent_digest=parent_digest, family=h["family"], changes=h["changes"], economics_version=EC.VERSION)
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    return dict(challenger_id="EC-" + digest[:12], digest=digest, **body, hypothesis=h["question"], triggering_pattern=h["pattern"], causal_stage=h["causal_stage"], expected_mechanism=h["mechanism"],
                evaluation_plan=dict(historical="LEVEL_1_CANDLE", walk_forward=True, prospective="matched opportunities, no incumbent trades required", promotion_floor=dict(matched=protocol["evaluation"]["promotion_min_matched"], weeks=protocol["evaluation"]["promotion_min_weeks"])),
                max_experiment_days=protocol["challengers"]["max_experiment_days"], stop_conditions=["INEFFECTIVE_AT_STOPPING_STAGE", "DETERIORATION", "EXPIRED"], created_ms=now_ms,
                rollback="restore the parent policy through the existing promotion rollback path", evidence=evidence)


def proposal_document(spec, independent, now_ms, ttl_days=30):
    """Fusion's existing inbox contract (correction_policy_v1, inbox_version 2): proposal data only. Nothing in it is executed."""
    pid = "C-" + hashlib.sha256((spec["parent_policy"] + spec["digest"]).encode()).hexdigest()[:16]
    return dict(inbox_version=2, proposal_id=pid, target_engine="fusion", source_engine="ECONOMICS", max_leverage=20, changes=spec["changes"], created_ms=now_ms, expires_ms=now_ms + ttl_days * 86_400_000,
                independent_opportunities=independent, diagnosis=spec["triggering_pattern"], question_id=spec["challenger_id"],
                question=dict(kind=spec["triggering_pattern"], recurring_pattern=dict(key=f"{spec['triggering_pattern']}|ECONOMICS", independent=independent), proposed_explanation=spec["expected_mechanism"]),
                expected_mechanism=spec["expected_mechanism"], status="PROPOSED")
