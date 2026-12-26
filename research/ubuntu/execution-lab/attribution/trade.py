"""Foundational trade attribution (the future Trade Decision Attribution engine extends this; it does not replace it).

Everything is computed from recorded facts: Central's own order, its entry/exit records, its leverage trial and the public mark path. Hindsight measures
(best possible exit, best leverage) are stored but labelled HINDSIGHT_ONLY and never feed decision code. Unavailable measures are None, never zero."""
BPS = 1e-4
FEE = 0.0005


def _f(x):
    return x if isinstance(x, (int, float)) and x == x else None


def reconstruct_decision(opp):
    """What Central knew and chose, rebuilt from the frozen opportunity record. Contains no outcome information."""
    return dict(asset=opp["asset"], target_open_ms=opp["start_ms"], probability_up=opp["p"], direction="LONG" if opp["side"] == 1 else "SHORT",
                distance_from_neutral=abs(opp["p"] - 0.5), central_leverage=opp["central_leverage"], central_margin_usd=opp["central_margin_usd"],
                central_leverage_cap=opp.get("central_cap"), risk_budget_usd=opp.get("budget_usd"), entry_ms=opp["entry_at_ms"], horizon_ms=opp["horizon_ms"],
                policy="Central adaptive-v1 sizing, fixed 8h horizon", note="reconstructed from the frozen opportunity record; no later information")


def prediction_correctness(opp, market):
    """Did price move the way the forecast said over Central's own horizon? Measured on observed marks only."""
    a = market.mark_at(opp["asset"], opp["entry_at_ms"])
    b = market.mark_at(opp["asset"], opp["horizon_ms"])
    if not a or not b or b[0] <= a[0] or opp["horizon_ms"] - b[0] > 120_000:
        return dict(available=False, reason="mark path does not cover the forecast horizon")
    ret = b[1] / a[1] - 1.0
    return dict(available=True, correct=bool(opp["side"] * ret > 0), move_bps=round(ret / BPS, 3), signed_move_bps=round(opp["side"] * ret / BPS, 3))


def entry_quality(opp, market, entry_px=None):
    """Execution quality of the entry itself: spread and slippage against the mid observed at the entry time, and how far price had already moved since
    the forecast was issued (a late entry gives away part of the forecast's edge)."""
    entry_px = entry_px or opp["entry_px"]
    q = market.quote(opp["asset"], opp["entry_at_ms"])
    mid = (q["bid"] + q["ask"]) / 2 if q else None
    slip = opp["side"] * (entry_px / mid - 1.0) / BPS if mid else None
    issued = market.mark_at(opp["asset"], opp["start_ms"] - 14_400_000)
    moved = opp["side"] * (entry_px / issued[1] - 1.0) / BPS if issued else None
    spread = (q["ask"] - q["bid"]) / mid / BPS if q else None
    from entry.policies import classify_entry
    cls = classify_entry(opp["side"], issued[1], entry_px, spread, True) if issued else "UNCERTAIN"
    return dict(entry_px=entry_px, mid_at_entry=mid, slippage_bps=_f(slip), spread_bps=_f(spread), moved_since_forecast_bps=_f(moved), classification=cls)


def excursions(opp, market, exit_ms, entry_px=None, notional=None):
    """Maximum favourable / adverse excursion between entry and exit on observed marks (mark resolution: intra-interval extremes are not observable)."""
    entry_px = entry_px or opp["entry_px"]
    rows = market.marks(opp["asset"], opp["entry_at_ms"], exit_ms)
    if not rows:
        return dict(available=False)
    pnl = [opp["side"] * (m / entry_px - 1.0) for _, m, _ in rows]
    mfe, mae = max(0.0, max(pnl)), min(0.0, min(pnl))
    n = notional or opp["central_leverage"] * opp["central_margin_usd"]
    return dict(available=True, mfe_bps=round(mfe / BPS, 3), mae_bps=round(mae / BPS, 3), mfe_usd=round(mfe * n, 6), mae_usd=round(mae * n, 6), marks=len(rows),
                resolution="mark samples (~30 s); extremes between samples are not observable")


def exit_quality(opp, outcome, exc):
    """How much of the observable favourable move was kept. HINDSIGHT_ONLY: the best exit could not have been known beforehand."""
    if not exc.get("available") or outcome.get("pnl_usd") is None:
        return dict(available=False)
    n = opp["central_leverage"] * opp["central_margin_usd"]
    gross = outcome["pnl_usd"] - (outcome.get("funding_usd") or 0.0) + 2 * FEE * n
    mfe = exc["mfe_usd"]
    return dict(available=True, gross_pnl_usd=round(gross, 6), mfe_usd=mfe, capture_ratio=round(gross / mfe, 4) if mfe > 1e-9 else None,
                profit_given_back_usd=round(max(0.0, mfe - gross), 6), exit_reason=outcome.get("exit_reason"), basis="HINDSIGHT_ONLY")


def cost_attribution(opp, outcome):
    n = opp["central_leverage"] * opp["central_margin_usd"]
    fees = 2 * FEE * n
    fund = outcome.get("funding_usd")
    net = outcome.get("pnl_usd")
    return dict(fees_usd=round(fees, 6), funding_usd=_f(fund), net_pnl_usd=_f(net), gross_pnl_usd=None if net is None else round(net - (fund or 0.0) + fees, 6),
                note="fees are Central's 5 bp per side on notional; slippage is embedded in the recorded fill prices")


def leverage_margin_attribution(opp, outcome, vector, equity=None):
    """Separate the effect of leverage from the effect of direction. `vector` is Central's own complete trial {leverage: USD at 500 margin}."""
    out = dict(leverage=opp["central_leverage"], margin_usd=opp["central_margin_usd"], notional_usd=opp["central_leverage"] * opp["central_margin_usd"],
               equity_fraction=_f(opp["central_margin_usd"] / equity) if equity else None, liquidated=bool(str(outcome.get("exit_reason") or "").endswith("liquidation")))
    if vector and 1 in vector and opp["central_leverage"] in vector:
        one, chosen = vector[1], vector[opp["central_leverage"]]
        out.update(pnl_at_1x_usd=one, pnl_at_chosen_usd=chosen, leverage_effect_usd=round(chosen - one, 6),
                   linear_expectation_usd=round(one * opp["central_leverage"], 6), nonlinear_cost_usd=round(chosen - one * opp["central_leverage"], 6),
                   hindsight_best_leverage=max(vector, key=vector.get), hindsight_best_pnl_usd=max(vector.values()), hindsight_note="HINDSIGHT_ONLY: not knowable at entry")
    else:
        out["leverage_effect_usd"] = None
    return out


def attribute_trade(opp, outcome, market, vector=None, equity=None):
    exc = excursions(opp, market, outcome.get("exit_at_ms") or opp["horizon_ms"])
    return dict(decision=reconstruct_decision(opp), prediction=prediction_correctness(opp, market), entry=entry_quality(opp, market), excursions=exc,
                exit=exit_quality(opp, outcome, exc), costs=cost_attribution(opp, outcome), leverage_margin=leverage_margin_attribution(opp, outcome, vector, equity),
                central_outcome=dict(pnl_usd=_f(outcome.get("pnl_usd")), exit_reason=outcome.get("exit_reason")))
