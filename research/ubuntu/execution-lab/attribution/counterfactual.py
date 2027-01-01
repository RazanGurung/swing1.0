"""Counterfactual financial comparison against Central's actual result, and missed/avoided classification.

A policy's alternatives from one opportunity are ONE market observation (paired by opportunity). Hindsight labels never feed decisions."""
from simulation import evidence as EV


def compare(central_pnl, sim):
    """Alternative minus original for one opportunity. None when either side is unresolved; never a fabricated zero."""
    if central_pnl is None or sim is None or sim.get("net_pnl_usd") is None:
        return dict(difference_usd=None, evidence=(sim or {}).get("evidence", EV.UNRESOLVED), confirmable=False, reason="unresolved result")
    return dict(difference_usd=round(sim["net_pnl_usd"] - central_pnl, 8), alternative_usd=sim["net_pnl_usd"], original_usd=central_pnl, evidence=sim["evidence"],
                approximate=bool(sim.get("approximate")), confirmable=EV.confirmable(sim["evidence"]) and not sim.get("approximate"))


def classify_non_trade(central_pnl, sim_status, flags=()):
    """Skipped / expired / unfilled / risk-rejected. Labelled with hindsight; a missed profit is NOT automatically a mistake."""
    if central_pnl is None:
        return dict(kind="UNKNOWN", note="Central's own result is not yet available")
    if "EXPIRED" in flags:
        base = "EXPIRED"
    elif sim_status == "NOT_FILLED":
        base = "UNFILLED"
    else:
        base = "SKIPPED"
    verdict = "MISSED_PROFIT" if central_pnl > 0 else "AVOIDED_LOSS" if central_pnl < 0 else "NEUTRAL"
    return dict(kind=f"{base}_{verdict}", hindsight_pnl_usd=central_pnl, note="HINDSIGHT_ONLY: Central's realised result for the same opportunity; not an execution mistake by itself")
