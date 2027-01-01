"""The reproducible 22-stage Fusion decision. A pure function of its inputs: identical inputs and policy always give an identical, hash-stable record.

Fusion never maps confidence to leverage. For every decision it evaluates the whole action space NO TRADE and 1x..20x, prices each alternative (expected net value,
liquidation probability, stop risk, portfolio risk) and records why every other alternative was rejected. NO TRADE is a genuine, measured decision.
Unknown is not zero: missing evidence is reported as a fallback or an unresolved reason, never as a neutral value that quietly influences the outcome."""
import hashlib
import math

from adapters import AVAILABLE, UNKNOWN_REGIME
from configuration import APPROVED_EXITS, MAX_LEVERAGE, check_leverage, dump
import economics_core as EC

STAGES = ("DECISION_IDENTITY", "CAUSALITY_AND_ELIGIBILITY", "CENTRAL_CONTEXT", "MODEL_FORECASTS", "REHABILITATION_ELIGIBILITY", "REGIME_CONTEXT", "CORRELATION_ADJUSTMENT",
          "WEIGHTING", "FORECAST_FUSION", "DISAGREEMENT_AND_UNCERTAINTY", "KNOWLEDGE_CHECK", "MARKET_EVIDENCE", "EXPECTED_VALUE", "NO_TRADE_ASSESSMENT", "RISK_ENGINE_CONTEXT",
          "CAPITAL_AND_DRAWDOWN", "PORTFOLIO_EXPOSURE", "LEVERAGE_ALTERNATIVES", "LEVERAGE_SELECTION", "ENTRY_PLAN", "EXIT_POLICY_AND_THESIS", "FINAL_RECORD")
FEE = 0.0005
SLIP = 0.0001
UNKNOWN_FUNDING_PER_8H = 0.0001


def _phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def pair_key(a, b):
    return "|".join(sorted((a, b)))


def decision_id(portfolio_id, asset, slot):
    return f"D-{portfolio_id}-{asset}-{slot}"


def liquidation_adverse_move(side, leverage, maximum, fee=FEE):
    """Fraction of price against the position that reaches Central's liquidation threshold (same expression as margin.evaluate, funding neglected)."""
    rate = 0.5 / maximum
    ratio = (side - 1.0 / leverage + fee) / (side - rate)
    return abs(1 - ratio)


class Stage:
    def __init__(self):
        self.rows = []

    def add(self, name, status, summary, **data):
        assert name == STAGES[len(self.rows)], f"stage order violated: {name}"
        self.rows.append(dict(n=len(self.rows) + 1, stage=name, status=status, summary=summary, **({"data": data} if data else {})))


def decide(ctx, policy_id, params, proto, portfolio_id):
    """ctx: asset, slot, target_ms, now, issued_ms, forecasts{member:p}|None, central{p,decision}|None, inputs{engine: Input}, knowledge Input|None, market{...},
    portfolio{equity, peak, cash, base_margin, open:[{asset,side,risk_usd,notional}]}, regime_skill{(regime,member):(n,brier)}, correlation{pair:(rho,n)}."""
    d = proto["decision"]
    S = Stage()
    asset, slot, target, now = ctx["asset"], ctx["slot"], ctx["target_ms"], ctx["now"]
    inputs = ctx["inputs"]
    usage, fallbacks = {}, []
    members = list(d["model_members"] if ctx.get("effective_members") is None else ctx["effective_members"])   # the frozen six unless a specialist registry resolved another set
    families = ctx.get("effective_families") or d["families"]
    rec = dict(decision_id=decision_id(portfolio_id, asset, slot), portfolio_id=portfolio_id, policy_id=policy_id, asset=asset, slot=slot, target_ms=target, decided_ms=now,
               action="NO_TRADE", side=None, leverage=0, margin_usd=None, risk_budget_usd=None, p_fused=None, uncertainty=None, ev_usd=None, score_usd=None, regime=None,
               regime_fallback=None, central_p=None, central_decision=None, central_leverage=None, no_trade_reason=None, inputs=[], alternatives=[], engine_usage=[], plan=None)

    def finish(reason, *rest):
        """Record a NO_TRADE conclusion and fill the remaining stages as not reached, so a record always has all 22 stages."""
        rec["no_trade_reason"] = reason
        for name in rest:
            S.add(name, "NOT_REACHED", f"not evaluated: {reason}")
        _usage_fill(rec, usage, inputs, params)
        return _final(rec, S)

    # 1-2 ------------------------------------------------------------------
    S.add("DECISION_IDENTITY", "OK", f"{asset} slot {slot} for the 4h bar opening at {target}", target_ms=target, policy=policy_id)
    elig = proto["decision"]["prospective_eligibility_ms"]
    issued = ctx.get("issued_ms")
    prospective = issued is not None and 0 <= now - issued <= elig and now < target
    rec["provenance"] = "PROSPECTIVE_SHADOW" if prospective else "HISTORICAL_RECONSTRUCTION"
    S.add("CAUSALITY_AND_ELIGIBILITY", "OK" if prospective else "RECONSTRUCTED", "decision registered inside the 30-minute prospective window" if prospective else "outside the prospective window: kept as reconstruction, excluded from prospective statistics",
          decided_ms=now, forecasts_issued_ms=issued, prospective_window_ms=elig)
    # 3 ---------------------------------------------------------------------
    c = ctx.get("central")
    if c:
        rec["central_p"], rec["central_decision"] = c.get("p"), c.get("decision")
        S.add("CENTRAL_CONTEXT", "OK", f"Central (read-only) says {c.get('decision')} at p={c.get('p'):.4f}; Fusion decides independently" if isinstance(c.get("p"), (int, float)) else "Central decision recorded", **c)
    else:
        S.add("CENTRAL_CONTEXT", "UNAVAILABLE", "Central has not recorded a decision for this slot; Fusion does not wait for it")
    # 4 ---------------------------------------------------------------------
    fc = ctx.get("forecasts")
    if not fc:
        S.add("MODEL_FORECASTS", "UNAVAILABLE", "the frozen member forecasts are not available for this slot")
        return finish("NO_FORECASTS", *STAGES[4:-1])
    reg = ctx.get("specialist_registry")
    S.add("MODEL_FORECASTS", "OK", f"{len(fc)} frozen member forecasts" if not reg else f"{len(members)} specialist forecasts from registry {reg.get('digest', '?')[:12]}",
          forecasts=fc, **({"registry": reg} if reg else {}))
    absent = [m for m in members if m not in fc or not isinstance(fc[m], (int, float)) or isinstance(fc[m], bool) or not math.isfinite(fc[m]) or not 0.0 <= fc[m] <= 1.0]
    if absent:   # a missing specialist is never filled with 0.5; the decision ends and says which one is unavailable
        rec["no_trade_reason"] = "SPECIALIST_FORECAST_UNAVAILABLE"
        S.rows[-1]["status"] = "FAILED"
        S.rows[-1]["summary"] = "no valid forecast from: " + ",".join(absent)
        for name in STAGES[4:-1]:
            S.add(name, "NOT_REACHED", "not evaluated: SPECIALIST_FORECAST_UNAVAILABLE")
        _usage_fill(rec, usage, inputs, params)
        return _final(rec, S)
    # 5 ---------------------------------------------------------------------
    rinp = inputs.get("rehabilitation")
    levels = (rinp.data or {}).get("levels") if rinp else None
    levels = levels or {m: "UNAVAILABLE" for m in members}
    infl = proto["rehabilitation_levels"]["influence_factor"]
    f_r = {}
    for m in members:
        lv = levels.get(m, "UNAVAILABLE")
        f_r[m] = infl[lv] if params["use_rehab"] else 1.0
    if not params["use_rehab"]:
        usage["rehabilitation"] = dict(status="ABLATED", used=0, fallback="ABLATED", influence="none", detail="rehabilitation disabled for this policy")
    elif rinp is None or not rinp.ok:
        fallbacks.append("REHABILITATION_UNAVAILABLE")
        usage["rehabilitation"] = dict(status=(rinp.status if rinp else "MISSING"), used=0, fallback="REHABILITATION_UNAVAILABLE", influence="neutral factors", detail=(rinp.reason if rinp else "no snapshot"))
    else:
        eff = {m: lv for m, lv in levels.items() if lv != "UNAVAILABLE"}
        usage["rehabilitation"] = dict(status="AVAILABLE", used=1, fallback=None, influence=f"{sum(1 for m in members if f_r[m] < 1)} member(s) down-weighted", detail=dump(eff))
    S.add("REHABILITATION_ELIGIBILITY", "OK" if params["use_rehab"] else "ABLATED", "separate eligibility level per member; a rejected model keeps zero influence however many candidates exist", levels=levels, factors=f_r)
    # 6 ---------------------------------------------------------------------
    gi = inputs.get("regime")
    regime = None
    if not params["use_regime"]:
        rec["regime_fallback"] = "ABLATED"
        usage["regime"] = dict(status="ABLATED", used=0, fallback="ABLATED", influence="none", detail="regime disabled for this policy")
    elif gi is not None and gi.ok:
        regime = gi.data["regime"]
        usage["regime"] = dict(status="AVAILABLE", used=1, fallback=None, influence="member skill by regime when evidence suffices", detail=regime)
    else:
        why = "UNKNOWN_REGIME" if gi is not None and gi.status == UNKNOWN_REGIME else "REGIME_UNAVAILABLE"
        rec["regime_fallback"] = why
        fallbacks.append(why)
        usage["regime"] = dict(status=(gi.status if gi else "MISSING"), used=0, fallback=why, influence="regime-free baseline", detail=(gi.reason if gi else "no snapshot"))
    rec["regime"] = regime
    S.add("REGIME_CONTEXT", "OK" if regime else "FALLBACK", f"regime {regime}" if regime else f"regime-free baseline used ({rec['regime_fallback']}); unknown is never treated as sideways", regime=regime, fallback=rec["regime_fallback"])
    f_g = {m: 1.0 for m in members}
    thin = False
    if regime:
        skill = ctx.get("regime_skill") or {}
        for m in members:
            n, brier = skill.get((regime, m), (0, None))
            if brier is not None and n >= params["regime_shrink_min_n"]:
                f_g[m] = math.exp(max(-0.7, min(0.7, 6 * (0.25 - brier))))
            else:
                thin = True
        if thin:
            rec["regime_fallback"] = rec["regime_fallback"] or "REGIME_EVIDENCE_THIN"
            fallbacks.append("REGIME_EVIDENCE_THIN") if "REGIME_EVIDENCE_THIN" not in fallbacks else None
            usage["regime"]["influence"] = "partly neutral: regime-specific evidence is thin for some members"
    # 7-8 -------------------------------------------------------------------
    winp = inputs.get("weighting")
    if not params["use_weighting"]:
        base, wsrc = None, "ABLATED"
        usage["weighting"] = dict(status="ABLATED", used=0, fallback="ABLATED", influence="none", detail="weighting disabled for this policy")
    elif winp is not None and winp.ok:
        base, wsrc = dict(winp.data["weights"]), "WEIGHTING_CHAMPION"
        usage["weighting"] = dict(status="AVAILABLE", used=1, fallback=None, influence="champion weights", detail=winp.data.get("policy_id"))
    else:
        base, wsrc = None, "CONSERVATIVE_BASELINE"
        fallbacks.append("WEIGHTING_" + (winp.status if winp else "MISSING"))
        usage["weighting"] = dict(status=(winp.status if winp else "MISSING"), used=0, fallback="CONSERVATIVE_BASELINE", influence="family-prior equal weights", detail=(winp.reason if winp else "no snapshot"))
    if base is None:
        base = {}
        for fam, ms in families.items():
            for m in ms:
                base[m] = d["family_prior_weight"][fam] / len(ms)
    raw = {m: base.get(m, 0.0) * f_r[m] * f_g[m] for m in members}   # a specialist the weighting engine has no weight for gets none: unknown is not a guess
    tot_raw = sum(raw.values())
    excluded = {m: ("REJECTED_BY_REHABILITATION" if f_r[m] == 0 else "NO_WEIGHTING_EVIDENCE" if m not in base else "ZERO_WEIGHT") for m in members if raw[m] <= 0}
    if tot_raw <= 0:
        S.add("CORRELATION_ADJUSTMENT", "NOT_REACHED", "no member has positive weight")
        S.add("WEIGHTING", "FAILED", "every member is excluded", source=wsrc, excluded=excluded)
        rec["inputs"] = _inputs(rec, fc, levels, {m: 0.0 for m in members}, excluded, members)
        return finish("ALL_MODELS_EXCLUDED", *STAGES[8:-1])
    corr = ctx.get("correlation") or {}
    prior_corr = dict(d["prior_correlation"], **(ctx.get("effective_prior_correlation") or {}))
    rho = {}
    for a in members:
        for b in members:
            if a < b:
                k = pair_key(a, b)
                got = corr.get(k)
                rho[k] = (got[0], "LEARNED") if got and got[1] >= 40 else (prior_corr.get(k, 0.0), "PRIOR")
    share = {m: raw[m] / tot_raw for m in members}
    adj = {}
    for m in members:
        pen = sum(max(0.0, rho[pair_key(m, o)][0]) * share[o] for o in members if o != m)
        adj[m] = raw[m] / (1 + pen)
    tot = sum(adj.values())
    w = {m: adj[m] / tot for m in members}
    S.add("CORRELATION_ADJUSTMENT", "OK", "correlated members share influence instead of being counted twice ('combined' is built from price and activity)", rho={k: v[0] for k, v in rho.items()}, rho_source={k: v[1] for k, v in rho.items()})
    S.add("WEIGHTING", "OK", f"weights from {wsrc}", base=base, rehab_factor=f_r, regime_factor=f_g, final=w, excluded=excluded)
    rec["inputs"] = _inputs(rec, fc, levels, w, excluded, members)
    # 9 ---------------------------------------------------------------------
    p_f = sum(w[m] * fc[m] for m in members)
    fam_p = {}
    for fam, ms in families.items():
        s = sum(w[m] for m in ms)
        fam_p[fam] = (sum(w[m] * fc[m] for m in ms) / s) if s > 0 else None
    rec["p_fused"] = p_f
    S.add("FORECAST_FUSION", "OK", f"fused P(up)={p_f:.4f}", p_fused=p_f, families=fam_p, original={m: fc[m] for m in members})
    # 10 --------------------------------------------------------------------
    sd = math.sqrt(sum(w[m] * (fc[m] - p_f) ** 2 for m in members))
    conflict = fam_p["ml"] is not None and fam_p["structure"] is not None and (fam_p["ml"] - 0.5) * (fam_p["structure"] - 0.5) <= 0
    gap = abs(fam_p["ml"] - fam_p["structure"]) if fam_p["ml"] is not None and fam_p["structure"] is not None else 0.0
    n_fb = len(fallbacks)
    u = max(0.0, min(1.0, params["disagreement_penalty"] * (0.5 * sd / 0.25 + (0.25 if conflict else 0.0) + 0.5 * gap) + min(0.25, 0.05 * n_fb)))
    rec["uncertainty"] = u
    S.add("DISAGREEMENT_AND_UNCERTAINTY", "OK", f"uncertainty {u:.3f}" + (" (the model families disagree on direction)" if conflict else ""), weighted_sd=sd, family_gap=gap, family_conflict=conflict, fallbacks=fallbacks)
    p_adj = 0.5 + (p_f - 0.5) * max(0.0, 1 - params["shrink_k"] * u)
    side = 1 if p_adj > 0.5 else -1 if p_adj < 0.5 else 0
    # 11 --------------------------------------------------------------------
    kfn = ctx.get("knowledge")
    kn = kfn("long" if side == 1 else "short") if callable(kfn) and side else None
    veto = []
    if kn is not None and kn.ok:
        veto = [x["test"] for x in kn.data.get("active", [])]
        usage["knowledge"] = dict(status="AVAILABLE", used=1, fallback=None, influence="veto by active validated rules" if veto else "no veto", detail=dump(dict(active=len(kn.data["active"]), shadow=len(kn.data["shadow"]))))
    else:
        usage["knowledge"] = dict(status=(kn.status if kn else "MISSING"), used=0, fallback="KNOWLEDGE_FAIL_OPEN", influence="none (a missing or stale permission never vetoes)", detail=(kn.reason if kn else "not read"))
    S.add("KNOWLEDGE_CHECK", "VETO" if veto else "OK", "validated active rule opposes this trade" if veto else "no active validated rule opposes this trade", tests=veto,
          shadow=(kn.data.get("shadow") if kn is not None and kn.ok else None))
    # 12 --------------------------------------------------------------------
    mk = ctx["market"]
    sig8 = mk["sigma_1h"] * math.sqrt(8) if mk.get("sigma_1h") else None
    S.add("MARKET_EVIDENCE", "OK" if sig8 and mk.get("maximum") and mk.get("bid") else "UNRESOLVED", "public market evidence at decision time" if sig8 else f"insufficient market evidence: {mk.get('reason')}", **{k: mk.get(k) for k in ("samples", "sigma_1h", "mark", "maximum", "funding_rate", "bid", "ask", "reason")})
    if not (sig8 and mk.get("maximum") and mk.get("bid") and mk.get("ask")):
        S.add("EXPECTED_VALUE", "UNRESOLVED", "no expected value without volatility, quote and venue limits")
        return finish("INSUFFICIENT_MARKET_EVIDENCE", *STAGES[13:-1])
    if veto:
        S.add("EXPECTED_VALUE", "NOT_REACHED", "vetoed by validated knowledge")
        return finish("KNOWLEDGE_VETO", *STAGES[13:-1])
    # 13 --------------------------------------------------------------------
    if side == 0:
        S.add("EXPECTED_VALUE", "NOT_REACHED", "fused probability is exactly 0.5")
        return finish("NO_DIRECTION", *STAGES[13:-1])
    edge_win = 2 * abs(p_adj - 0.5)
    spread = (mk["ask"] - mk["bid"]) / ((mk["ask"] + mk["bid"]) / 2)
    fr = mk.get("funding_rate")
    funding_cost = side * fr * 8 if fr is not None else UNKNOWN_FUNDING_PER_8H
    cost = 2 * FEE + 2 * SLIP + spread + max(funding_cost, 0.0)      # received funding is never counted as income
    ev_unit = edge_win * d["move_per_sigma"] * sig8 - cost
    econ = None
    if EC.is_economics_params(params):               # additive and default-off: a policy without economics parameters takes the incumbent formula above, byte for byte
        econ = EC.economics_ev_unit(p_adj, side, sig8, cost, d["move_per_sigma"], params)
        ev_unit = econ["ev_unit"]
    rec["side"] = side
    S.add("EXPECTED_VALUE", "OK", f"expected net return per unit notional {ev_unit:+.5f} for a {'long' if side == 1 else 'short'}",
          p_adjusted=p_adj, edge_win=edge_win, sigma_8h=sig8, cost=cost, spread=spread, funding_known=fr is not None, ev_unit=ev_unit,
          **({"economics_version": EC.VERSION, "economics": econ} if econ else {}))
    # 14 --------------------------------------------------------------------
    edge = abs(p_adj - 0.5)
    if edge < params["min_edge"] or ev_unit <= 0:
        S.add("NO_TRADE_ASSESSMENT", "NO_TRADE", "edge after shrinkage does not cover costs" if ev_unit <= 0 else "edge below the minimum", edge=edge, min_edge=params["min_edge"], ev_unit=ev_unit)
        rec["ev_usd"] = 0.0
        return finish("EDGE_DOES_NOT_COVER_COSTS" if ev_unit <= 0 else "EDGE_BELOW_MINIMUM", *STAGES[14:-1])
    S.add("NO_TRADE_ASSESSMENT", "TRADE_CANDIDATE", "positive net expectation; evaluating the full action space", edge=edge)
    # 15 --------------------------------------------------------------------
    kinp = inputs.get("risk")
    eligible_external = None
    if kinp and kinp.ok and "plans" in kinp.data:
        from dataclasses import replace
        kinp = replace(kinp, data=kinp.data["plans"][str(side)])
        eligible_external = kinp.data["eligible"]
    hurdle = params["hurdle_usd"]
    cap = MAX_LEVERAGE
    rbudget_ext = None
    if not params["use_risk_engine"]:
        usage["risk"] = dict(status="ABLATED", used=0, fallback="ABLATED", influence="none", detail="risk engine disabled for this policy")
    elif kinp is not None and kinp.ok:
        cap = min(cap, kinp.data["maximum_feasible_leverage"])
        rbudget_ext = kinp.data.get("risk_budget_usd")
        if kinp.data["decision"] == "NO_TRADE":
            hurdle *= params["risk_notrade_hurdle_mult"]
        usage["risk"] = dict(status="AVAILABLE", used=1, fallback=None, influence=f"feasible cap {cap}x" + (", higher hurdle (risk engine says no trade)" if kinp.data["decision"] == "NO_TRADE" else ""),
                             detail=dump(dict(snapshot=kinp.snapshot_id,recommended=kinp.data["recommended_leverage"], decision=kinp.data["decision"])))
    else:
        fallbacks.append("RISK_" + (kinp.status if kinp else "MISSING"))
        usage["risk"] = dict(status=(kinp.status if kinp else "MISSING"), used=0, fallback="OWN_RISK_MODEL", influence="Fusion's own volatility/liquidation model only", detail=(kinp.reason if kinp else "no snapshot"))
    S.add("RISK_ENGINE_CONTEXT", "OK" if usage["risk"]["used"] else "FALLBACK", "risk engine constraint applied; it can only lower the leverage cap, never raise it" if usage["risk"]["used"] else "the risk engine's evidence is unavailable; Fusion's own model applies",
          cap=cap, hurdle=hurdle, risk_budget_usd=rbudget_ext)
    # 16 --------------------------------------------------------------------
    pf = ctx["portfolio"]
    E, peak = pf["equity"], max(pf["peak"], pf["equity"])
    dd = (peak - E) / peak if peak else 0.0
    if dd >= params["dd_pause_at"]:
        S.add("CAPITAL_AND_DRAWDOWN", "PAUSED", f"drawdown {dd:.1%} reached the pause level; capital is protected", drawdown=dd)
        return finish("DRAWDOWN_PAUSE", *STAGES[16:-1])
    scale = 0.5 if dd >= params["dd_scale_at"] else 1.0
    M = pf["base_margin"] * scale
    if any(o["asset"] == asset for o in pf["open"]):
        S.add("CAPITAL_AND_DRAWDOWN", "BLOCKED", "this asset is already exposed; no stacking on an open position")
        return finish("ALREADY_EXPOSED", *STAGES[16:-1])
    if pf["cash"] < M:
        S.add("CAPITAL_AND_DRAWDOWN", "BLOCKED", "available capital is below the margin required")
        return finish("INSUFFICIENT_CAPITAL", *STAGES[16:-1])
    budget = params["risk_budget_frac"] * E
    S.add("CAPITAL_AND_DRAWDOWN", "OK", f"margin {M:.2f} USD (scale {scale}), per-trade risk budget {budget:.2f} USD, drawdown {dd:.2%}", margin=M, risk_budget=budget, drawdown=dd, equity=E)
    # 17 --------------------------------------------------------------------
    others = [o for o in pf["open"] if o["asset"] != asset]
    R, s_rel = (math.sqrt(sum(o["risk_usd"] ** 2 for o in others)) if others else 0.0), 0.0
    rho_ba = 0.8
    cap_total = params["portfolio_risk_frac"] * E
    S.add("PORTFOLIO_EXPOSURE", "OK", f"{len(others)} other open position(s); BTC and ETH are treated as correlated (rho {rho_ba}) so same-direction exposure counts more", open=others, portfolio_cap_usd=cap_total)
    # 18-19 -----------------------------------------------------------------
    cands = d["leverage_candidates"]
    if params.get("fixed_leverage") is not None:
        fl = check_leverage(params["fixed_leverage"], allow_zero=False)
        cands = [0, fl]
    alts, best = [], None
    maxv = int(mk["maximum"])
    for L in cands:
        check_leverage(L)
        if L == 0:
            alts.append(dict(leverage=0, ev_usd=0.0, risk_usd=0.0, p_liquidation=0.0, score_usd=0.0, feasible=1, rejection=None))
            continue
        N = L * M
        ev_usd = N * ev_unit
        sigma_usd = N * sig8
        adverse = liquidation_adverse_move(side, L, maxv)
        p_touch = min(1.0, 2 * (1 - _phi(adverse / sig8)))
        stop_risk = N * params["stop_sigma"] * sig8
        score = ev_usd - 0.5 * params["risk_aversion"] * sigma_usd ** 2 / M - params["liq_penalty"] * p_touch * M
        same = any(o["side"] == side for o in others)
        agg = math.sqrt(stop_risk ** 2 + R ** 2 + (2 * (1 if same else -1) * rho_ba * stop_risk * R if others else 0.0))
        why = None
        if L > cap or (params["use_risk_engine"] and eligible_external is not None and L not in eligible_external):
            why = f"RISK_ENGINE_CAP_{cap}"
        elif L > maxv:
            why = f"VENUE_MAXIMUM_{maxv}"
        elif stop_risk > min(budget, rbudget_ext if isinstance(rbudget_ext, (int, float)) and rbudget_ext > 0 else budget):
            why = "TRADE_RISK_BUDGET"
        elif agg > cap_total:
            why = "PORTFOLIO_RISK_CAP"
        elif p_touch > 0.05:
            why = "LIQUIDATION_PROBABILITY"
        a = dict(leverage=L, ev_usd=ev_usd, risk_usd=stop_risk, p_liquidation=p_touch, score_usd=score, feasible=0 if why else 1, rejection=why)
        alts.append(a)
        if not why and (best is None or score > best["score_usd"]):
            best = a
    S.add("LEVERAGE_ALTERNATIVES", "OK", f"{len(alts)} alternatives priced (NO TRADE and {cands[-1] if cands else 0}x ceiling); no confidence-to-leverage mapping", count=len(alts), ceiling=MAX_LEVERAGE)
    if best is None or best["score_usd"] < hurdle:
        for a in alts:
            a["rejection"] = a["rejection"] or ("SCORE_BELOW_HURDLE" if a["leverage"] else None)
        rec["alternatives"] = alts
        rec["ev_usd"] = 0.0
        S.add("LEVERAGE_SELECTION", "NO_TRADE", "no feasible leverage clears the expected-value hurdle after risk, liquidation and portfolio costs", best=best, hurdle=hurdle)
        return finish("NO_FEASIBLE_POSITIVE_SCORE" if best is None else "SCORE_BELOW_HURDLE", *STAGES[19:-1])
    for a in alts:
        if a is best:
            a["chosen"] = 1
        elif a["rejection"] is None:
            a["rejection"] = "LOWER_SCORE_THAN_CHOSEN" if a["leverage"] else "NO_TRADE_SCORES_LOWER"
    rec["alternatives"] = alts
    L = best["leverage"]
    rec.update(action="TRADE", leverage=check_leverage(L, allow_zero=False), margin_usd=M, risk_budget_usd=min(budget, rbudget_ext) if isinstance(rbudget_ext, (int, float)) and rbudget_ext > 0 else budget,
               ev_usd=best["ev_usd"], score_usd=best["score_usd"])
    higher = [a for a in alts if a["leverage"] > L]
    S.add("LEVERAGE_SELECTION", "TRADE", f"{L}x selected: highest risk-adjusted score; higher leverage rejected for {sorted({a['rejection'] for a in higher if a['rejection']})}", leverage=L, score=best["score_usd"], ev_usd=best["ev_usd"])
    # 20 --------------------------------------------------------------------
    einp = inputs.get("execution")
    entry = dict(kind="immediate", tranches=[dict(t_ms=max(target, now), fraction=1.0)], source="FUSION_DEFAULT")
    exit_cfg, exit_src = {"kind": params["exit"]}, "FUSION_POLICY"
    if not params["use_exec_engine"]:
        usage["execution"] = dict(status="ABLATED", used=0, fallback="ABLATED", influence="none", detail="adaptive entry/exit disabled for this policy")
    elif einp is not None and einp.ok:
        ek = str(einp.data.get("entry_policy") or "")
        delay = proto["decision"].get("entry_delay_ms", 300_000)
        if ek in ("delay",) or ek.startswith("delay"):
            entry = dict(kind="delay", tranches=[dict(t_ms=max(target, now) + delay, fraction=1.0)], source="EXECUTION_ENGINE")
        elif ek == "reduced":
            entry = dict(kind="reduced", tranches=[dict(t_ms=max(target, now), fraction=0.5)], source="EXECUTION_ENGINE")
        elif ek == "staged":
            entry = dict(kind="staged", tranches=[dict(t_ms=max(target, now), fraction=0.5), dict(t_ms=max(target, now) + 1_800_000, fraction=0.5)], source="EXECUTION_ENGINE")
        elif ek in ("immediate", ""):
            entry["source"] = "EXECUTION_ENGINE"
        else:
            entry["source"] = "FUSION_DEFAULT_UNSUPPORTED_ENTRY_KIND"
            fallbacks.append("ENTRY_POLICY_UNSUPPORTED")
        xk = str(einp.data.get("exit_policy") or "")
        if xk in APPROVED_EXITS:
            exit_cfg, exit_src = {"kind": xk, **({"trail_bps": 100} if xk == "hybrid" else {})}, "EXECUTION_ENGINE"
        usage["execution"] = dict(status="AVAILABLE", used=1, fallback=None, influence=f"entry {entry['kind']}, exit {exit_cfg['kind']}", detail=dump(dict(snapshot=einp.snapshot_id,entry=ek, exit=xk)))
    else:
        fallbacks.append("EXECUTION_" + (einp.status if einp else "MISSING"))
        usage["execution"] = dict(status=(einp.status if einp else "MISSING"), used=0, fallback="IMMEDIATE_ENTRY_CENTRAL_EXIT", influence="default entry and exit", detail=(einp.reason if einp else "no snapshot"))
    rec["plan"] = dict(entry=entry)
    S.add("ENTRY_PLAN", "OK", f"{entry['kind']} entry ({entry['source']})", entry=entry)
    # 21 --------------------------------------------------------------------
    thesis = dict(side=side, p_fused=p_f, p_adjusted=p_adj, uncertainty=u, ev_unit=ev_unit, regime=regime, horizon_ms=target + d["horizon_bars"] * proto["bar_ms"] - 0,
                  statement=f"{'long' if side == 1 else 'short'} {asset}: fused P(up)={p_f:.3f}, net edge {ev_unit:+.5f} per unit over the 8 h horizon")
    rec["plan"].update(exit=exit_cfg, exit_source=exit_src, thesis=thesis)
    S.add("EXIT_POLICY_AND_THESIS", "OK", f"original thesis and exit policy '{exit_cfg['kind']}' are frozen with the position and are never re-chosen with hindsight", exit=exit_cfg, thesis=thesis)
    _usage_fill(rec, usage, inputs, params)
    S.add("FINAL_RECORD", "OK", f"TRADE {side:+d} {asset} at {L}x, margin {M:.2f} USD", hash=None)
    return _final(rec, S, done=True)


def _inputs(rec, fc, levels, w, excluded, members):
    out = []
    for m in members:
        lv = levels.get(m, "UNAVAILABLE")
        out.append(dict(member=m, p_original=fc[m], eligible=0 if m in excluded else 1, eligibility=("EXCLUDED" if m in excluded else "ELIGIBLE"), rehab_level=lv, weight=w.get(m, 0.0), exclusion_reason=excluded.get(m)))
    return out


def _usage_fill(rec, usage, inputs, params):
    for e in ("regime", "rehabilitation", "weighting", "risk", "execution"):
        u = usage.get(e)
        if u is None:
            inp = inputs.get(e)
            u = dict(status=(inp.status if inp else "MISSING"), used=0, fallback="NOT_REACHED", influence="decision ended before this engine was consulted", detail=(inp.reason if inp else ""))
        rec["engine_usage"].append(dict(engine=e, **u))
    if "knowledge" in usage:
        rec["engine_usage"].append(dict(engine="knowledge", **usage["knowledge"]))


def _final(rec, S, done=False):
    if not done:
        # a NO_TRADE conclusion still gets its FINAL_RECORD stage
        while len(S.rows) < len(STAGES) - 1:
            S.add(STAGES[len(S.rows)], "NOT_REACHED", f"not evaluated: {rec['no_trade_reason']}")
        S.add("FINAL_RECORD", "OK", f"NO TRADE: {rec['no_trade_reason']}")
    rec["stages"] = S.rows
    assert len(rec["stages"]) == len(STAGES) == 22
    body = dump({k: rec[k] for k in ("decision_id", "action", "side", "leverage", "margin_usd", "p_fused", "uncertainty", "regime", "no_trade_reason", "alternatives", "inputs")})
    rec["hash"] = hashlib.sha256(body.encode()).hexdigest()
    rec["stages"][-1]["data"] = dict(hash=rec["hash"])
    if rec["action"] == "TRADE":
        check_leverage(rec["leverage"], allow_zero=False)
    return rec
