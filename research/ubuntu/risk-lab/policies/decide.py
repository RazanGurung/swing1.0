"""The decision pipeline shared by every policy. A policy is data (kind + config); this module turns (opportunity, leak-free evidence, portfolio snapshot)
into one fully explained leverage/margin decision. It is pure: it reads nothing, writes nothing, and never sees an outcome.

Pipeline for the learning ("adaptive") policies:
  hard limits -> 21 candidates (0x..20x) with feasibility -> similarity-pooled evidence per leverage -> objective selection ->
  reduce-only overlays (drawdown state, volatility, correlated BTC/ETH exposure, regime) -> final validation -> decision.
Incumbent and replica policies (Central, fixed 1x, Central's cold-start and adaptive rules) deliberately bypass the engine's own limits so that they
reproduce Central; they are still bound by the 20x ceiling."""
from configuration import MAX_LEVERAGE, LeverageError, check_leverage
from leverage import candidates as cand
from learning import hierarchy as H
from risk_budget.limits import Limits, validate_decision
from sizing import margin as sizing
from allocation import joint

ADAPTIVE_KINDS = ("adaptive",)
REPLICA_KINDS = ("central_incumbent", "fixed_1x", "fixed_margin", "existing_adaptive")
NEEDS_CENTRAL = ("fixed_margin", "existing_adaptive")


def build_ctx(opp, extra=None):
    c = dict(side=opp["side"], entry_px=opp["entry_px"], bid=opp.get("bid"), ask=opp.get("ask"), capacity=opp.get("capacity"), budget_usd=opp.get("budget_usd"),
             stress=opp.get("stress"), range_1h=opp.get("range_1h"), central_cap=opp.get("central_cap"), max_venue_leverage=None, funding_rate_hourly=None, stale=False, integrity_failure=False)
    c.update(extra or {})
    return c


def _result(policy, opp, leverage, margin, reason, cands=None, explanation=None, evidence_status="EARLY_OBSERVATION", effective_n=None, max_feasible=0,
            budget=None, fallback=None, violations=None):
    check_leverage(leverage)
    margin = float(margin) if leverage else 0.0
    return dict(policy_id=policy["policy_id"], asset=opp["asset"], start_ms=opp["start_ms"], leverage=int(leverage), margin_usd=margin, notional_usd=margin * leverage,
                action="TRADE" if leverage else "NO_TRADE", reason=reason, max_feasible=int(max_feasible), risk_budget_usd=budget, candidates=cands or [],
                explanation=explanation or {}, evidence_status=evidence_status, effective_n=effective_n, fallback=fallback, violations=violations or [])


def _central_note(opp):
    return dict(leverage=opp["central_leverage"], margin_usd=opp["central_margin_usd"], cap=opp.get("central_cap"), samples=opp.get("central_samples"),
                policy=opp.get("central_policy"))


def decide(policy, opp, evidence, central_history, portfolio, proto, mech=None, extra=None, sibling=None, regime=None):
    """Return a decision dict, or None when the policy cannot be evaluated (for example Central's code is unavailable). Never raises for a bad proposal:
    a violation becomes NO_TRADE with `violations` set so the engine can record an incident."""
    kind = policy["kind"]
    cfg = policy["config"]
    ctx = build_ctx(opp, extra)
    if kind == "central_incumbent":
        return _result(policy, opp, opp["central_leverage"], opp["central_margin_usd"], "CENTRAL_ACTUAL", explanation=dict(central=_central_note(opp), note="Central's own recorded decision."),
                       max_feasible=opp.get("central_cap") or 0, budget=opp.get("budget_usd"), evidence_status="PROSPECTIVE_TESTING" if opp["provenance"] == "PROSPECTIVE" else "EARLY_OBSERVATION")
    if kind == "fixed_1x":
        return _result(policy, opp, 1, cfg.get("margin_usd", 500), "FIXED_1X", explanation=dict(central=_central_note(opp), note="Unleveraged benchmark at Central's margin."),
                       max_feasible=opp.get("central_cap") or 0, budget=opp.get("budget_usd"))
    if kind in NEEDS_CENTRAL:
        if mech is None:
            return None
        hist = central_history if kind == "existing_adaptive" else []
        lev, scores = mech["execution"].choose(opp["central_cap"], hist, abs(opp["p"] - 0.5), opp["stress"])
        try:
            check_leverage(lev)
        except LeverageError as e:
            return _result(policy, opp, 0, 0, "INVALID_LEVERAGE_REJECTED", violations=[str(e)], max_feasible=opp.get("central_cap") or 0)
        why = "CENTRAL_COLD_START_RULE" if kind == "fixed_margin" else ("CENTRAL_ADAPTIVE_V1" if len(hist) >= 12 else "CENTRAL_ADAPTIVE_V1_COLD_START")
        return _result(policy, opp, lev, cfg.get("margin_usd", 500) if lev else 0, why if lev else "CENTRAL_RULE_CHOSE_NO_TRADE",
                       explanation=dict(central=_central_note(opp), history_trials=len(hist), scores=scores), max_feasible=opp.get("central_cap") or 0, budget=opp.get("budget_usd"),
                       effective_n=float(len(hist)))
    if kind not in ADAPTIVE_KINDS:
        raise ValueError(f"unknown policy kind {kind}")

    # ------------------------------------------------------------ adaptive (learning) policies
    overlays = set(cfg.get("overlays", ()))
    state = portfolio["drawdown_state"] if "drawdown" in overlays else "NORMAL"
    limits = Limits(proto, portfolio["equity"], portfolio["committed_margin"], portfolio["committed_notional"], portfolio["open_positions"], state)
    learn = proto["learning"]
    rule = cfg["margin"]["rule"]
    params = cfg["margin"]
    ev = H.eligible_evidence(evidence, opp["entry_at_ms"], opp["start_ms"])
    ctx_t = H.parse_context(opp.get("context"))
    reg = regime.get("label") if regime else None
    equity = portfolio["equity"]
    kelly_usd = None
    if rule == "kelly":
        e1 = H.estimate(ev, ctx_t, 1, 500.0, equity, learn, regime=reg)
        kelly_usd = H.kelly_margin(e1, equity, learn, limits.margin_ceiling())
    fee = mech["execution"].FEE if mech else cand.FEE
    slip = mech["execution"].SLIP if mech else cand.SLIP
    margin_of = lambda lev: sizing.margin_for(rule, ctx, lev, limits, params, proto, kelly_usd)       # noqa: E731
    cands = cand.candidates(ctx, margin_of, limits, fee, slip)
    mf = cand.max_feasible(cands)
    estimates = {}
    for c in cands:
        if c["leverage"] and c["eligible"]:
            e = H.estimate(ev, ctx_t, c["leverage"], c["margin_usd"], equity, learn, regime=reg)
            if e:
                estimates[c["leverage"]] = e
                c.update(expected_net_usd=e["mean_usd"], lower_bound_usd=e["lower_bound_usd"], effective_n=e["effective_n"])
    lev, reason, _ = H.select(cands, estimates, cfg.get("objective", "lower_bound"), learn, learn["min_pooled_opportunities"])
    mults, fallback = {}, None
    if lev:
        base_margin = cands[lev]["margin_usd"]
        if "volatility" in overlays and ctx.get("range_1h"):
            mults["volatility"] = max(proto["volatility"]["min_scale"], min(1.0, proto["volatility"]["reference_range_1h"] / ctx["range_1h"]))
        if "joint" in overlays and sibling:
            mults["joint"] = joint.correlation_scale(ctx["side"], base_margin * lev, sibling["side"], sibling["notional_usd"], sibling["rho"])
        if "regime" in overlays:
            if regime and regime.get("label") is not None:
                mults["regime"] = 1.0                         # regime changes the EVIDENCE weighting above; it never raises exposure
            else:
                fallback = "REGIME_UNAVAILABLE"
        if "drawdown" in overlays:
            mults["drawdown"] = limits.exposure_multiplier
        if "weighting" in overlays:
            w = (extra or {}).get("weighting_multiplier")
            if w is None:
                fallback = fallback or "WEIGHTING_UNAVAILABLE"
            else:
                mults["weighting"] = min(1.0, float(w))
        factor = min([1.0] + list(mults.values()))
        margin = base_margin * factor
        if factor <= 0 or margin < 1.0:
            for c in cands:
                if c["leverage"] and c["eligible"] and not c["rejections"] and c["leverage"] == lev:
                    c["rejections"] = ["DRAWDOWN_RESTRICTION" if mults.get("drawdown") == 0 else "PORTFOLIO_CONCENTRATION"]
            lev, margin, reason = 0, 0.0, "EXPOSURE_REDUCED_TO_ZERO"
        else:
            bad = validate_decision(lev, margin, limits)
            if bad:
                return _result(policy, opp, 0, 0, "POLICY_VIOLATION_REJECTED", cands, violations=bad, max_feasible=mf, budget=limits.max_trade_budget_usd)
    else:
        margin = 0.0
    insufficient = reason.startswith("INSUFFICIENT_EVIDENCE")
    est = estimates.get(lev) if lev else estimates.get(1)
    n_pool = estimates[1]["n_opportunities"] if 1 in estimates else 0
    expl = dict(central=_central_note(opp), maximum_permitted=MAX_LEVERAGE, maximum_feasible=mf, objective=cfg.get("objective", "lower_bound"), margin_rule=rule,
                multipliers=mults, drawdown_state=state, evidence=dict(opportunities_pooled=n_pool, direct_matches=(est or {}).get("n_direct", 0),
                effective_n=(est or {}).get("effective_n"), shrinkage=(est or {}).get("shrinkage"), min_required=learn["min_pooled_opportunities"]),
                limits=dict(max_margin_usd=round(limits.margin_ceiling(), 2), max_leverage=limits.max_leverage, max_notional_usd=round(limits.max_notional_usd, 2)),
                rejected=[dict(leverage=c["leverage"], codes=c["rejections"]) for c in cands if c["leverage"] and c["rejections"]], regime=reg)
    return _result(policy, opp, lev, margin, reason, cands, expl, "INSUFFICIENT_EVIDENCE" if insufficient else ("PROSPECTIVE_TESTING" if opp["provenance"] == "PROSPECTIVE" else "EARLY_OBSERVATION"),
                   (est or {}).get("effective_n"), mf, limits.max_trade_budget_usd, fallback)
