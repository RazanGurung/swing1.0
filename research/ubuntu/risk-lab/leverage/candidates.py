"""Every leverage action from 0x to 20x for one opportunity, screened by hard, non-learned constraints.

Nothing here estimates profit. Each candidate records the exact margin, notional, quantity, round-trip cost, stress loss and liquidation distance,
and a list of machine-readable reasons it is infeasible. Evidence (expected return, uncertainty) is attached later by the learning layer."""
import math

from configuration import MAX_LEVERAGE
from leverage import liquidation as liq

FEE = 0.0005          # Central's fee and slippage constants; verified against the pinned execution module at start-up (engine.verify_constants)
SLIP = 0.0001


def candidates(ctx, margin_fn, limits, fee=FEE, slip=SLIP):
    """margin_fn(leverage) -> USD margin for that leverage (a constant function for fixed-margin policies).
    ctx keys: side, entry_px, bid, ask, capacity, budget_usd, stress, max_venue_leverage (optional), funding_rate_hourly (optional), stale, integrity_failure."""
    side = ctx["side"]
    px = ctx["entry_px"]
    stress = ctx.get("stress") or 0.0
    spread = ((ctx["ask"] / ctx["bid"] - 1.0) if ctx.get("bid") and ctx.get("ask") else 0.0)
    rate, approx = liq.maintenance_rate(ctx.get("max_venue_leverage"))
    budget = min(ctx["budget_usd"] if ctx.get("budget_usd") is not None else 0.0, limits.max_trade_budget_usd)
    cap_qty = ctx.get("capacity")
    out = []
    for lev in range(0, MAX_LEVERAGE + 1):
        m = float(margin_fn(lev)) if lev else 0.0
        notional = m * lev
        qty = notional / px if px else 0.0
        c = dict(leverage=lev, margin_usd=m, notional_usd=notional, quantity=qty, eligible=True, rejections=[], expected_net_usd=None, lower_bound_usd=None,
                 downside_usd=None, cost_usd=None, funding_usd=None, liquidation_distance=None, liquidation_approximate=None, effective_n=None, utility=None)
        if lev == 0:
            c.update(cost_usd=0.0, downside_usd=0.0)
            out.append(c)
            continue
        c["cost_usd"] = notional * (2 * fee + 2 * slip + spread)
        c["downside_usd"] = notional * stress + c["cost_usd"]
        dist = liq.liquidation_distance(side, lev, fee, rate)
        c.update(liquidation_distance=dist, liquidation_approximate=approx)
        fr = ctx.get("funding_rate_hourly")
        if isinstance(fr, (int, float)):
            c["funding_usd"] = -side * notional * fr * 8      # expected over the 8h hold at the last known hourly rate; None when unknown (never zero)
        r = c["rejections"]
        if ctx.get("integrity_failure"):
            r.append("MODEL_INTEGRITY_FAILURE")
        if ctx.get("stale"):
            r.append("STALE_MARKET_DATA")
        if isinstance(ctx.get("central_cap"), int) and lev > ctx["central_cap"]:
            r.append("OUTSIDE_COUNTERFACTUAL_TRIAL")      # Central's trial never simulated this leverage, so its result could not be settled honestly
        if lev > limits.max_leverage:
            r.append("DRAWDOWN_RESTRICTION" if limits.max_leverage < MAX_LEVERAGE else "MAXIMUM_LEVERAGE_EXCEEDED")
        if m <= 0 or m > limits.margin_ceiling() + 1e-9:
            r.append("INSUFFICIENT_MARGIN")
        if notional > limits.max_notional_usd + 1e-9 or limits.slots_left < 1:
            r.append("PORTFOLIO_CONCENTRATION")
        if notional * stress > budget + 1e-9:
            r.append("RISK_BUDGET_EXCEEDED")
        if cap_qty is not None and qty > cap_qty + 1e-12:
            r.append("INSUFFICIENT_LIQUIDITY")
        if dist is None or dist < max(limits.min_liq_buffer, stress):
            r.append("EXCESSIVE_LIQUIDATION_RISK")
        c["rejections"] = sorted(set(r))
        c["eligible"] = not c["rejections"]
        out.append(c)
    return out


def max_feasible(cands):
    """Highest leverage with no hard rejection (0 when nothing but NO_TRADE is feasible)."""
    best = 0
    for c in cands:
        if c["leverage"] and c["eligible"]:
            best = max(best, c["leverage"])
    return best


def margin_scaled_cap(budget_usd, stress, capacity, price, margin_usd):
    """Central's own leverage capacity formula (budget and liquidity), generalised to any margin. At margin 500 it equals Central's recorded cap."""
    if margin_usd <= 0 or not stress:
        return 0
    by_budget = math.floor(budget_usd / (margin_usd * stress))
    by_liq = math.floor(capacity * price / margin_usd) if capacity is not None else MAX_LEVERAGE
    return max(0, min(MAX_LEVERAGE, by_budget, by_liq))
