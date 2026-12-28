"""Hard risk restrictions, kept separate from anything the engine learns. Learned preferences can only choose LESS risk than these permit;
there is no code path that raises a limit, and a decision that violates one is replaced by NO_TRADE and recorded as an incident."""
import math

from .configuration import MAX_LEVERAGE, LeverageError, check_leverage


class Limits:
    """Numeric ceilings for one decision, derived from the frozen protocol and the portfolio snapshot (equity can only shrink them)."""

    def __init__(self, proto, equity, committed_margin=0.0, committed_notional=0.0, open_positions=0, state="NORMAL"):
        h = proto["hard_limits"]
        d = proto["drawdown"]
        self.equity = max(0.0, float(equity))
        self.state = state
        self.max_leverage = min(MAX_LEVERAGE, int(h["max_leverage"]), int(d["leverage_ceiling"][state]))
        self.exposure_multiplier = min(1.0, float(d["exposure_multiplier"][state]))      # never above 1
        self.max_margin_usd = self.equity * h["max_margin_fraction_of_equity"] * self.exposure_multiplier
        self.max_trade_budget_usd = self.equity * h["per_trade_loss_budget_fraction"] * self.exposure_multiplier
        reserve = self.equity * h["min_cash_fraction"]
        self.available_margin_usd = max(0.0, min(self.equity * h["max_committed_margin_fraction"] - committed_margin, self.equity - committed_margin - reserve))
        self.max_notional_usd = max(0.0, self.equity * h["max_aggregate_notional_to_equity"] - committed_notional)
        self.slots_left = max(0, int(h["max_concurrent_positions"]) - int(open_positions))
        self.min_liq_buffer = h["min_liquidation_buffer_fraction"]

    def margin_ceiling(self):
        return max(0.0, min(self.max_margin_usd, self.available_margin_usd))


def validate_decision(leverage, margin_usd, limits, tol=1e-9):
    """Return a list of violation codes for a proposed (leverage, margin). NO_TRADE (0, 0) is always valid."""
    try:
        lev = check_leverage(leverage)
    except LeverageError:
        return ["MAXIMUM_LEVERAGE_EXCEEDED"]
    if not isinstance(margin_usd, (int, float)) or isinstance(margin_usd, bool) or not math.isfinite(margin_usd) or margin_usd < 0:
        return ["INSUFFICIENT_MARGIN"]
    if lev == 0:
        return [] if margin_usd == 0 else ["INSUFFICIENT_MARGIN"]
    if margin_usd == 0:
        return ["INSUFFICIENT_MARGIN"]
    out = []
    if lev > limits.max_leverage:
        out.append("DRAWDOWN_RESTRICTION" if limits.max_leverage < MAX_LEVERAGE else "MAXIMUM_LEVERAGE_EXCEEDED")
    if margin_usd > limits.margin_ceiling() + tol:
        out.append("INSUFFICIENT_MARGIN")
    if margin_usd * lev > limits.max_notional_usd + tol:
        out.append("PORTFOLIO_CONCENTRATION")
    if limits.slots_left < 1:
        out.append("PORTFOLIO_CONCENTRATION")
    return out
