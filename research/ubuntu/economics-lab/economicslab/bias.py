"""Selection-bias and missing-evidence protection. Pure.

Production finding (2026-12-28): twelve reliably simulated opportunities were profitable (10 of 12), yet six further matured opportunities, whose execution evidence was incomplete, ALL moved against
the prediction. Judging the settled subset alone would call a loss-making policy profitable. This module therefore reports, for every evaluation, the complete accounting of the opportunity universe,
tests whether missingness is associated with the outcome, and bounds the result instead of ignoring what is missing.

An opportunity is dict(id, matured (bool), complete (bool: reliable execution-equivalent P&L), pnl_usd (only when complete), direction_correct (True/False/None: lower-fidelity candle outcome), asset, ...)."""
import math

from . import config as _c  # noqa: F401  (kept so the module documents its protocol dependency)


def accounting(opps):
    total = len(opps)
    matured = [o for o in opps if o.get("matured")]
    complete = [o for o in matured if o.get("complete")]
    partial = [o for o in matured if not o.get("complete") and o.get("pnl_usd") is not None]
    unresolved = [o for o in opps if not o.get("matured")]
    invalid = [o for o in opps if o.get("invalid")]
    return dict(total=total, matured=len(matured), fully_settled=len(complete), partially_settled=len(partial), missing_market_evidence=len(matured) - len(complete), unresolved=len(unresolved),
                invalidated=len(invalid), infrastructure_failures=sum(1 for o in opps if o.get("infrastructure_failure")), independent_observations=len({o["id"] for o in matured}),
                coverage=(len(complete) / len(matured) if matured else None))


def fisher_exact_two_sided(a, b, c, d):
    """2x2 table [[a, b], [c, d]]; exact two-sided p by summing hypergeometric probabilities no larger than the observed one. Stdlib only."""
    n1, n2, k = a + b, c + d, a + c
    n = n1 + n2

    def pmf(x):
        return math.comb(n1, x) * math.comb(n2, k - x) / math.comb(n, k)
    lo, hi = max(0, k - n2), min(k, n1)
    p0 = pmf(a)
    return min(1.0, sum(pmf(x) for x in range(lo, hi + 1) if pmf(x) <= p0 + 1e-12))


def missingness_association(opps, alpha=0.05):
    """Is being incompletely settled associated with the outcome direction (where independently observable)? Returns dict(table, p_value, associated)."""
    m = [o for o in opps if o.get("matured") and o.get("direction_correct") is not None]
    comp_ok = sum(1 for o in m if o["complete"] and o["direction_correct"])
    comp_bad = sum(1 for o in m if o["complete"] and not o["direction_correct"])
    miss_ok = sum(1 for o in m if not o["complete"] and o["direction_correct"])
    miss_bad = sum(1 for o in m if not o["complete"] and not o["direction_correct"])
    if min(comp_ok + comp_bad, miss_ok + miss_bad) == 0:
        return dict(table=[[comp_ok, comp_bad], [miss_ok, miss_bad]], p_value=None, associated=None, note="one group is empty")
    p = fisher_exact_two_sided(comp_ok, comp_bad, miss_ok, miss_bad)
    return dict(table=[[comp_ok, comp_bad], [miss_ok, miss_bad]], p_value=p, associated=p < alpha)


def bounds(opps, loss_cap_usd=None, protocol=None):
    """Conservative and optimistic totals over ALL matured opportunities. Complete ones contribute their settled P&L. Each missing one contributes an interval: if its direction is known to have been
    wrong the upper end is 0 (an explicit, flagged assumption: no execution path rescues a wrong-direction trade) and the lower end is -loss_cap; if its direction was right the interval is
    [-loss_cap, +best_observed_win]; if nothing is known it is [-loss_cap, +best_observed_win]. `loss_cap_usd` defaults to a multiple of the worst settled loss: it is an assumption, reported as such."""
    protocol = protocol or dict(max_loss_cap_multiple=2.0)
    matured = [o for o in opps if o.get("matured")]
    comp = [o for o in matured if o.get("complete")]
    miss = [o for o in matured if not o.get("complete")]
    pnls = [o["pnl_usd"] for o in comp]
    worst = max([-p for p in pnls if p < 0] or [max([abs(p) for p in pnls] or [0.0])])
    best = max([p for p in pnls if p > 0] or [0.0])
    cap = loss_cap_usd if loss_cap_usd is not None else worst * protocol["max_loss_cap_multiple"]
    lo = hi = sum(pnls)
    for o in miss:
        if o.get("direction_correct") is False:
            lo += -cap
            hi += 0.0
        else:
            lo += -cap
            hi += best
    return dict(complete_case_total=sum(pnls), complete_case_mean=(sum(pnls) / len(pnls) if pnls else None), lower=lo, upper=hi, loss_cap_usd=cap, loss_cap_is_assumption=loss_cap_usd is None, n_complete=len(comp), n_missing=len(miss),
                assumptions=["a wrong-direction trade with missing execution evidence cannot earn more than 0", f"a missing trade cannot lose more than {cap:.2f} USD (assumed)", "a missing right-direction trade cannot earn more than the best settled win"])


def assess(opps, protocol, loss_cap_usd=None):
    """The one verdict every economics evaluation must carry before a profitability claim is allowed."""
    acc = accounting(opps)
    assoc = missingness_association(opps, protocol["association_alpha"])
    b = bounds(opps, loss_cap_usd, protocol)
    directional = [o for o in opps if o.get("matured") and o.get("direction_correct") is not None]
    complete_dir = [o for o in directional if o["complete"]]
    all_dir = (sum(1 for o in directional if o["direction_correct"]) / len(directional)) if directional else None
    comp_dir = (sum(1 for o in complete_dir if o["direction_correct"]) / len(complete_dir)) if complete_dir else None
    reasons = []
    if acc["coverage"] is not None and acc["coverage"] < protocol["min_coverage"]:
        reasons.append(f"only {acc['coverage']:.0%} of matured opportunities have reliable execution evidence (needs {protocol['min_coverage']:.0%})")
    if assoc["associated"]:
        reasons.append(f"missing evidence is associated with the outcome direction (exact p={assoc['p_value']:.4f})")
    if b["lower"] < 0 < b["upper"]:
        reasons.append(f"the result could be anywhere from {b['lower']:.2f} to {b['upper']:.2f} USD once the missing opportunities are bounded")
    if all_dir is not None and comp_dir is not None and comp_dir - all_dir > 0.10:
        reasons.append(f"directional accuracy is {comp_dir:.0%} on settled opportunities but {all_dir:.0%} on all matured ones")
    verdict = "INCONCLUSIVE_DUE_TO_MISSING_EVIDENCE" if reasons else ("COMPLETE_ENOUGH" if acc["matured"] else "NO_MATURED_OPPORTUNITIES")
    return dict(accounting=acc, association=assoc, bounds=b, directional=dict(complete_case=comp_dir, all_matured=all_dir), reasons=reasons, verdict=verdict,
                profitability_claim_allowed=verdict == "COMPLETE_ENOUGH" and b["lower"] > 0)
