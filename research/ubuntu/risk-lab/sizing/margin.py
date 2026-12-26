"""Margin (position size) rules. Margin and leverage both scale exposure, so a rule that raises one must not silently raise the other:
each rule returns a margin for a GIVEN leverage and the caller re-checks the resulting notional against the hard limits.

All rules return a USD margin that is then clamped DOWN to the hard ceiling; nothing here can exceed it."""
from configuration import CENTRAL_MARGIN_USD


def fixed(ctx, leverage, limits, params):
    return min(float(params.get("usd", CENTRAL_MARGIN_USD)), limits.margin_ceiling())


def equity_fraction(ctx, leverage, limits, params):
    return min(limits.equity * float(params.get("fraction", 0.05)), limits.margin_ceiling())


def risk_budget(ctx, leverage, limits, params):
    """Fixed risk budget: size so that a stress-sized adverse move loses at most the per-trade budget, whatever the leverage.
    notional = budget / stress, margin = notional / leverage. A higher leverage therefore needs LESS margin for the same risk."""
    stress = ctx.get("stress")
    budget = min(ctx.get("budget_usd") or 0.0, limits.max_trade_budget_usd)
    if not stress or leverage < 1 or budget <= 0:
        return 0.0
    return min(budget / (stress * leverage), limits.margin_ceiling())


def volatility_scaled(ctx, leverage, limits, params, proto_vol):
    """Fixed margin scaled DOWN when the last hour's range exceeds the reference (never up)."""
    rng = ctx.get("range_1h")
    base = float(params.get("usd", CENTRAL_MARGIN_USD))
    if not rng or rng <= 0:
        return min(base, limits.margin_ceiling())
    scale = max(proto_vol["min_scale"], min(1.0, proto_vol["reference_range_1h"] / rng))
    return min(base * scale, limits.margin_ceiling())


RULES = ("fixed", "equity_fraction", "risk_budget", "volatility_scaled", "kelly")


def margin_for(rule, ctx, leverage, limits, params, proto, kelly_usd=None):
    if rule == "fixed":
        return fixed(ctx, leverage, limits, params)
    if rule == "equity_fraction":
        return equity_fraction(ctx, leverage, limits, params)
    if rule == "risk_budget":
        return risk_budget(ctx, leverage, limits, params)
    if rule == "volatility_scaled":
        return volatility_scaled(ctx, leverage, limits, params, proto["volatility"])
    if rule == "kelly":
        return 0.0 if kelly_usd is None else min(kelly_usd, limits.margin_ceiling())
    raise ValueError(f"unknown margin rule {rule}")
