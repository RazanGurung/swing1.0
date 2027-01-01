"""Pure economics: reproduce Fusion's incumbent expected value, explain it, and test which assumption would change a decision. No I/O.

`incumbent_ev` is the formula in fusion-lab/pipeline.py, evaluated from the same inputs; tests assert it equals the recorded stage data of a real Fusion decision."""
import math

from . import economics_core as EC

# Fusion's constants; tests assert these equal fusion-lab/pipeline.py and the frozen protocol.
FEE, SLIP, UNKNOWN_FUNDING_PER_8H, MOVE_PER_SIGMA = 0.0005, 0.0001, 0.0001, 0.8


def adjusted_probability(p_fused, uncertainty, shrink_k=1.0):
    return 0.5 + (p_fused - 0.5) * max(0.0, 1 - shrink_k * uncertainty)


def explicit_cost(spread, funding_rate, side, fee=FEE, slip=SLIP):
    """Fusion's explicit cost per unit notional: round-trip fees and slippage, the quoted spread once, and funding only when it is a cost. Received funding is never income.
    Returns dict(total, fees, slippage, spread, funding, funding_known). A missing funding rate is charged Fusion's explicit conservative placeholder and flagged, never treated as zero."""
    known = funding_rate is not None
    f = side * funding_rate * 8 if known else UNKNOWN_FUNDING_PER_8H
    funding = max(f, 0.0)
    total = 2 * fee + 2 * slip + spread + funding
    return dict(total=total, fees=2 * fee, slippage=2 * slip, spread=spread, funding=funding, funding_known=known)


def incumbent_ev(p_fused, uncertainty, sigma_1h, bid, ask, funding_rate, shrink_k=1.0, move_per_sigma=MOVE_PER_SIGMA, min_edge=0.02):
    p_adj = adjusted_probability(p_fused, uncertainty, shrink_k)
    side = 1 if p_adj > 0.5 else -1 if p_adj < 0.5 else 0
    sig8 = sigma_1h * math.sqrt(8)
    spread = (ask - bid) / ((ask + bid) / 2)
    cost = explicit_cost(spread, funding_rate, side)
    edge_win = 2 * abs(p_adj - 0.5)
    gross = edge_win * move_per_sigma * sig8
    net = gross - cost["total"]
    return dict(p_adjusted=p_adj, side=side, sigma_8h=sig8, edge=abs(p_adj - 0.5), edge_win=edge_win, gross=gross, cost=cost, ev_unit=net,
                accepts=bool(side and abs(p_adj - 0.5) >= min_edge and net > 0),
                break_even_p=0.5 + cost["total"] / (2 * move_per_sigma * sig8), required_move=cost["total"] / max(edge_win, 1e-12))


def explain_rejection(rec, central_p=None):
    """Which single assumption, relaxed alone, would flip the economic verdict? `rec` carries the incumbent inputs. Mirrors the production audit's seven checks and states
    plainly when no relaxation helps (the forecast itself is the limiting input). Pure."""
    base = incumbent_ev(**rec)
    tests = {}

    def ev_with(**kw):
        return incumbent_ev(**{**rec, **kw})["ev_unit"]
    tests["no_uncertainty_shrinkage"] = ev_with(shrink_k=0.0)
    tests["no_minimum_edge"] = base["ev_unit"]                      # min_edge is a separate condition; removing it cannot change the sign of ev_unit
    tests["fees_only"] = base["gross"] - 2 * FEE
    tests["favourable_funding_credited"] = base["gross"] - (base["cost"]["total"] - base["cost"]["funding"]) + (-abs(rec["funding_rate"]) * 8 if rec.get("funding_rate") is not None else 0.0)
    tests["double_expected_move"] = ev_with(move_per_sigma=rec.get("move_per_sigma", MOVE_PER_SIGMA) * 2)
    if central_p is not None:
        tests["central_probability_substituted"] = incumbent_ev(**{**rec, "p_fused": central_p})["ev_unit"]
    flips = sorted(k for k, v in tests.items() if v > 0)
    gross_over_cost = base["gross"] / base["cost"]["total"] if base["cost"]["total"] else None
    if base["ev_unit"] > 0:
        why = "the incumbent economics accept this opportunity"
    else:
        why = (f"expected gross return {base['gross'] * 100:.4f}% is {gross_over_cost:.2f}x the explicit costs {base['cost']['total'] * 100:.4f}%; the adjusted probability {base['p_adjusted'] * 100:.2f}% would need to reach "
               f"{base['break_even_p'] * 100:.2f}% to break even")
        why += ("; relaxing " + ", ".join(flips) + " alone would flip it" if flips else "; relaxing any single assumption alone would not flip it, so the forecast's edge is what limits it")
    return dict(base=base, single_assumption_ev=tests, flips=flips, plain=why)


# ---- accounting contract --------------------------------------------------------------------------------------------------------------------------
COMPONENTS = ("gross_price_return", "embedded_execution_cost", "explicit_fees", "funding", "liquidation_adjustment")


def reconcile(components, net_reported, tol=1e-9):
    """Gross price return minus embedded execution costs (spread/slippage already inside the simulated fill prices), explicit fees, funding paid (income is signed negative) and liquidation
    adjustment must equal the reported net. Each cost appears in exactly one component. Returns (ok, difference)."""
    missing = [c for c in COMPONENTS if c not in components or components[c] is None]
    if missing:
        return False, f"missing components: {missing}"
    net = components["gross_price_return"] - components["embedded_execution_cost"] - components["explicit_fees"] - components["funding"] - components["liquidation_adjustment"]
    return abs(net - net_reported) <= tol, net - net_reported


def double_count_audit(explicit_spread_charged, explicit_slippage_charged, fills_embed_spread, fills_embed_slippage):
    """Flags a cost that would be charged twice: once explicitly in an EV estimate and once inside simulated fill prices that the same P&L already contains."""
    flags = []
    if explicit_spread_charged and fills_embed_spread:
        flags.append("SPREAD_COUNTED_TWICE")
    if explicit_slippage_charged and fills_embed_slippage:
        flags.append("SLIPPAGE_COUNTED_TWICE")
    return flags
