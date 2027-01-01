"""Skill versus luck. Every statistic is computed per INDEPENDENT opportunity (one value per decision slot and asset), never per scenario, in chronological blocks.

`assess` turns a series of per-opportunity differences into one of the predeclared conclusions. `random_selection_test` asks the question the abstention logic must answer: does the policy's
choice of WHICH opportunities to take beat taking the same number of opportunities at random from the same eligible set (same assets, same alternative, same costs)?"""
import random

from stats import block_bootstrap_mean, holm, mean


def assess(values, *, prospective_flags=None, weeks_prospective=0.0, proto, recent=None, family_size=1):
    """values: chronological per-opportunity advantages (USD) of the subject over its comparison. Returns a dict with the conclusion and the evidence behind it."""
    s = proto["skill"]
    n = len(values)
    prosp = sum(1 for f in (prospective_flags or []) if f)
    out = dict(n=n, n_prospective=prosp, mean=None, ci=None, p=None, p_adjusted=None, weeks_prospective=round(weeks_prospective, 2), conclusion="INSUFFICIENT_EVIDENCE",
               reason=f"{n} independent opportunities; at least {s['min_matched_collecting']} are needed before any reading")
    if n < s["min_matched_collecting"]:
        return out
    out["mean"] = round(mean(values), 6)
    if n < s["min_matched_for_conclusion"]:
        out.update(conclusion="INSUFFICIENT_EVIDENCE", reason=f"{n} of {s['min_matched_for_conclusion']} independent opportunities needed for a conclusion; any difference is preliminary")
        lo, hi = _ci(values, s)
        out["ci"] = [round(lo, 4), round(hi, 4)] if lo is not None else None
        return out
    lo, hi = _ci(values, s)
    p = _p_le_zero(values, s)
    out.update(ci=[round(lo, 4), round(hi, 4)], p=round(p, 4), p_adjusted=round(min(1.0, p * family_size), 4))
    if recent and len(values) >= 2 * s["deterioration_window"]:
        k = s["deterioration_window"]
        rlo, rhi = _ci(values[-k:], s)
        if rhi is not None and rhi < 0 and mean(values[:-k]) > 0:
            out.update(conclusion="DETERIORATING", reason=f"the last {k} opportunities are significantly below zero after an earlier positive average")
            return out
    if hi < 0:
        out.update(conclusion="NO_DEMONSTRATED_ADVANTAGE", reason="the interval lies below zero")
    elif lo <= 0 or out["p_adjusted"] > s["alpha"]:
        out.update(conclusion="INCONCLUSIVE" if hi > s["equivalence_margin_usd"] else "NO_DEMONSTRATED_ADVANTAGE", reason="the interval includes zero after multiple-testing correction")
    else:
        validated = (prosp >= s["min_matched_for_conclusion"] and weeks_prospective >= s["min_prospective_weeks_validated"])
        if validated:
            out.update(conclusion="INDEPENDENTLY_VALIDATED", reason="advantage excludes zero on prospective evidence over the required period")
        else:
            out.update(conclusion="POTENTIAL_REPEATABLE_ADVANTAGE",
                       reason=f"advantage excludes zero, but only {prosp} prospective opportunities over {weeks_prospective:.1f} weeks ({s['min_matched_for_conclusion']} and {s['min_prospective_weeks_validated']} weeks are required to validate)")
    return out


def _ci(values, s):
    if len(values) < 4:
        return None, None
    return block_bootstrap_mean(values, s["block"], s["bootstrap_resamples"], s["confidence"], seed=len(values) * 7 + 1)


def _p_le_zero(values, s):
    from stats import bootstrap_p_le_zero
    return bootstrap_p_le_zero(values, s["block"], s["bootstrap_resamples"], seed=len(values) * 11 + 3)


def adjust(pvalues):
    return holm(pvalues)


def random_selection_test(taken, eligible, proto, seed=17):
    """taken: alternative PnLs of the opportunities the policy took; eligible: alternative PnLs (and asset) of every eligible opportunity, in the same units.
    The null: the policy's picks are exchangeable with a random pick of the same size within each asset. Returns the observed total, the null mean and the one-sided p-value."""
    s = proto["skill"]
    rnd = random.Random(seed)
    by_asset = {}
    for a, v in eligible:
        by_asset.setdefault(a, []).append(v)
    counts = {}
    for a, _ in taken:
        counts[a] = counts.get(a, 0) + 1
    observed = sum(v for _, v in taken)
    if not taken or any(counts[a] > len(by_asset.get(a, [])) for a in counts):
        return dict(n_taken=len(taken), n_eligible=len(eligible), observed=round(observed, 4), null_mean=None, p=None, note="not enough eligible opportunities to draw a matched random selection")
    ge, total = 0, 0.0
    for _ in range(s["random_benchmark_draws"]):
        t = 0.0
        for a, k in counts.items():
            t += sum(rnd.sample(by_asset[a], k))
        total += t
        ge += t >= observed - 1e-12
    return dict(n_taken=len(taken), n_eligible=len(eligible), observed=round(observed, 4), null_mean=round(total / s["random_benchmark_draws"], 4), p=round((ge + 1) / (s["random_benchmark_draws"] + 1), 4),
                note="matched on asset and number of trades; the alternative (same leverage, same margin, same costs) is identical for every opportunity")
