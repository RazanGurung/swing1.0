"""One canonical capital ledger for experimental portfolios. Margin is reserved (never twice), returned on close (never counted as profit), and only
realised net PnL changes equity. Policy portfolios share observations and this code; they never share or copy a ledger."""
import math


class CapitalError(ValueError):
    pass


class Account:
    def __init__(self, equity_usd=10_000.0):
        self.start = float(equity_usd)
        self.cash = float(equity_usd)            # unreserved capital
        self.reserved = {}                       # position_id -> margin
        self.realized = 0.0
        self.closed = set()
        self.curve = [(0, self.start)]

    def equity(self):
        return self.cash + sum(self.reserved.values())

    def available(self):
        return self.cash

    def reserve(self, position_id, margin):
        if position_id in self.reserved or position_id in self.closed:
            raise CapitalError(f"capital for {position_id} already reserved or settled")
        if not (isinstance(margin, (int, float)) and math.isfinite(margin) and margin > 0):
            raise CapitalError("margin must be positive and finite")
        if margin > self.cash + 1e-9:
            raise CapitalError(f"insufficient available capital: {margin} > {self.cash}")
        self.cash -= margin
        self.reserved[position_id] = margin

    def release(self, position_id, net_pnl_usd, at_ms):
        """Return the reserved margin and book the net result. A position cannot be released twice."""
        if position_id not in self.reserved:
            raise CapitalError(f"{position_id} is not reserved (already released or never opened)")
        margin = self.reserved.pop(position_id)
        net = max(-margin, net_pnl_usd)          # isolated margin: the loss on one position cannot exceed its margin
        self.cash += margin + net
        self.realized += net
        self.closed.add(position_id)
        self.curve.append((at_ms, self.equity()))
        return net


def max_drawdown(values):
    peak, worst = None, 0.0
    for v in values:
        peak = v if peak is None else max(peak, v)
        worst = min(worst, (v - peak) / peak if peak else 0.0)
    return -worst
