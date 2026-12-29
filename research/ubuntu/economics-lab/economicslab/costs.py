"""Execution-cost calibration. Compares the explicit cost Fusion predicted at decision time (2 fees + 2 slippage + spread) with the explicit cost an executed, settled position actually paid
((fees + slippage) / notional). Funding is NOT calibrated: its sign convention is not asserted here and the predicted funding term is carried through unchanged.

The result is a `cost_scale` for economics@1, which scales the TOTAL predicted cost, so each pair is expressed as (predicted total, realised-equivalent total = realised explicit cost + the predicted
non-explicit remainder). Only executed positions with complete evidence contribute. Counterfactual and candle outcomes carry no realised cost and contribute nothing. Pure functions."""
import math
import random

from . import economics_core as EC

FEE, SLIP = 0.0005, 0.0001


def predicted_explicit(spread):
    return 2 * FEE + 2 * SLIP + (spread or 0.0)


def pair(decision_cost, spread, fees_usd, slippage_usd, margin_usd, leverage):
    """One independent observation, or None when anything needed is missing (never imputed)."""
    if None in (decision_cost, fees_usd, slippage_usd, margin_usd, leverage) or not margin_usd or not leverage:
        return None
    notional = margin_usd * leverage
    real_explicit = (fees_usd + slippage_usd) / notional
    pred_explicit = predicted_explicit(spread)
    remainder = max(decision_cost - pred_explicit, 0.0)                       # the predicted funding term, carried through
    return dict(predicted_total=decision_cost, realised_equivalent_total=real_explicit + remainder, predicted_explicit=pred_explicit, realised_explicit=real_explicit)


def estimate(pairs, protocol, seed=20261228, rounds=400):
    """Shrunk ratio-of-sums estimate of cost_scale with a bootstrap interval. Needs `min_level_samples` independent pairs; otherwise reports INSUFFICIENT_EVIDENCE and the incumbent scale 1.0."""
    n = len(pairs)
    need = protocol["payoff"]["min_level_samples"]
    lo_b, hi_b = EC.BOUNDS["cost_scale"]
    base = dict(n=n, needed=need, scale=1.0, bias=0.0, interval=None, status="INSUFFICIENT_EVIDENCE", excluded="funding is not calibrated; the predicted funding term is carried through unchanged")
    if n < need:
        return base
    pred = [p["predicted_total"] for p in pairs]
    real = [p["realised_equivalent_total"] for p in pairs]
    k = protocol["payoff"]["prior_strength"]
    w = n / (n + k)

    def ratio(ix):
        sp = sum(pred[i] for i in ix)
        return (sum(real[i] for i in ix) / sp) if sp > 0 else 1.0
    raw = ratio(range(n))
    rnd = random.Random(seed)
    boots = sorted(ratio([rnd.randrange(n) for _ in range(n)]) for _ in range(rounds))
    lo, hi = boots[int(0.025 * rounds)], boots[int(0.975 * rounds) - 1]
    shrunk = 1.0 + w * (raw - 1.0)
    scale = min(max(shrunk, lo_b), hi_b)
    differs = lo > 1.0 or hi < 1.0                                           # the interval excludes "the incumbent estimate is right"
    return dict(base, scale=scale if differs else 1.0, raw_ratio=raw, shrink_weight=w, bias=(scale - 1.0) if differs else 0.0, interval=[lo, hi],
                status="COST_BIAS_DETECTED" if differs else "INCUMBENT_COST_NOT_REJECTED")
