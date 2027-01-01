"""Portfolio-level capital allocation across BTC, ETH and cash.

Simultaneous opportunities are processed against ONE equity snapshot in a deterministic order, and margin is reserved atomically: a reservation
reduces what the next opportunity can see, so the same dollars can never be spent twice. BTC and ETH are not treated as independent: when two
positions point the same way and returns are correlated, their combined risk is  sqrt(N1^2 + N2^2 + 2*rho*N1*N2)  rather than N1 + N2, and the
capital-optimised policy scales both notionals down so the pair carries no more risk than independent positions would. Only reductions are applied."""
import math

from risk_budget.limits import Limits


def combined_risk(notionals_signed, rho):
    """Effective notional of a BTC+ETH pair. Opposite-direction positions partly hedge each other; same-direction ones compound."""
    n1, n2 = notionals_signed
    return math.sqrt(max(0.0, n1 * n1 + n2 * n2 + 2.0 * rho * n1 * n2))


def correlation_scale(side1, notional1, side2, notional2, rho):
    """Factor in (0, 1] applied to the second notional so the pair carries no more risk than two INDEPENDENT positions of the same sizes would.
    Uncorrelated or hedged pairs are left alone; the more two positions move together in the same direction, the more the second one is reduced."""
    if not notional1 or not notional2:
        return 1.0
    pair = combined_risk((side1 * notional1, side2 * notional2), rho)
    independent = math.sqrt(notional1 * notional1 + notional2 * notional2)
    return 1.0 if pair <= independent + 1e-12 else independent / pair


class Reservations:
    """One equity snapshot, sequential atomic reservations. `snapshot()` is what the next decision may rely on."""

    def __init__(self, proto, equity, committed_margin, committed_notional, open_positions, state):
        self.proto = proto
        self.equity = equity
        self.committed_margin = committed_margin
        self.committed_notional = committed_notional
        self.open_positions = open_positions
        self.state = state
        self.log = []

    def limits(self):
        return Limits(self.proto, self.equity, self.committed_margin, self.committed_notional, self.open_positions, self.state)

    def available_before(self):
        return self.limits().available_margin_usd

    def reserve(self, asset, margin_usd, notional_usd, detail=None):
        before = self.available_before()
        self.committed_margin += margin_usd
        self.committed_notional += notional_usd
        if margin_usd > 0:
            self.open_positions += 1
        self.log.append(dict(asset=asset, margin_usd=margin_usd, notional_usd=notional_usd, available_before_usd=before, available_after_usd=self.available_before(), detail=detail))
        return self.log[-1]


def order_for_allocation(items):
    """Deterministic processing order: larger preliminary utility first, then asset name. `items` are dicts with 'asset' and optional 'priority'."""
    return sorted(items, key=lambda x: (-(x.get("priority") or 0.0), x["asset"]))
