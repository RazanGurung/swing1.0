"""Hierarchical evidence pooling for leverage selection.

Central's rule learns only from trials with an identical (coin, direction, confidence bucket, volatility bucket) context and needs 12 of them.
Here every earlier complete leverage trial contributes with a similarity weight: exact context 1.0, same coin and direction 0.5, same coin 0.25,
anything else 0.1 (frozen in the protocol). Evidence is therefore shared across related situations but a distant situation counts for little.

Scientific rules that are enforced here, not just documented:
* One opportunity is one observation. All leverage outcomes of an opportunity come from the same market path, so for a given leverage each
  opportunity is counted once, and `n_opportunities` counts opportunities, never (opportunity x leverage) cells.
* Only trials whose result was complete at or before the decision's evidence cutoff are used (strictly before the entry time).
* Estimates are shrunk toward zero edge (a prior of `pooling_prior_n` zero-return observations), so little evidence cannot look like a strong edge.
* Missing leverage levels are missing, not zero: a leverage above a past opportunity's feasible cap simply has no observation from it."""
import ast
import math


def parse_context(raw):
    """Central stores str((coin, long?, confident?, volatile?)). Returns that tuple, or None if it is not in the expected shape."""
    try:
        t = ast.literal_eval(raw) if isinstance(raw, str) else tuple(raw)
    except (ValueError, SyntaxError):
        return None
    return t if isinstance(t, tuple) and len(t) == 4 else None


def similarity(now_ctx, past_ctx, w):
    if now_ctx is None or past_ctx is None:
        return w["global"]
    if now_ctx == past_ctx:
        return w["context"]
    if now_ctx[0] == past_ctx[0] and now_ctx[1] == past_ctx[1]:
        return w["coin_direction"]
    if now_ctx[0] == past_ctx[0]:
        return w["coin"]
    return w["global"]


def regime_factor(now_regime, past_regime, learn):
    """Regime-conditioned weighting only: a past opportunity from a different known regime counts less. Unknown on either side changes nothing."""
    if now_regime is None or past_regime is None or now_regime == past_regime:
        return 1.0
    return learn["regime_mismatch_factor"]


def eligible_evidence(history, cutoff_ms, start_ms):
    """history: dicts with asset, start_ms, done_ms, context, vector. Leak-free: complete strictly before the cutoff, and earlier than this opportunity."""
    return [h for h in history if h["done_ms"] < cutoff_ms and h["start_ms"] < start_ms]


def estimate(history, ctx_tuple, leverage, margin_usd, equity_usd, learn, ref_margin=500.0, regime=None):
    """Similarity-weighted, shrunk estimates of the net result (USD at `margin_usd`) of holding `leverage` on a comparable opportunity.

    Returns None when no past opportunity has that leverage level (nothing is invented)."""
    w = learn["similarity_weights"]
    prior = learn["pooling_prior_n"]
    scale = margin_usd / ref_margin
    ys, ws, direct = [], [], 0
    for h in history:
        v = h["vector"].get(leverage)
        if v is None:
            continue
        s = similarity(ctx_tuple, parse_context(h["context"]), w) * regime_factor(regime, h.get("regime"), learn)
        ys.append(v * scale)
        ws.append(s)
        direct += 1 if s >= w["context"] else 0
    n = len(ys)
    if n == 0:
        return None
    sw = sum(ws)
    mean_raw = sum(a * b for a, b in zip(ws, ys)) / sw
    var = sum(a * (b - mean_raw) ** 2 for a, b in zip(ws, ys)) / sw
    ess = sw * sw / sum(a * a for a in ws)                   # Kish effective sample size of the weighting
    k = sw / (sw + prior)                                   # shrinkage toward zero edge
    mean = k * mean_raw
    se = math.sqrt(var / ess) if ess > 0 else float("inf")
    neg = sum(a * max(0.0, -b) for a, b in zip(ws, ys)) / (sw + prior)
    growth = None
    if equity_usd and equity_usd > 0:
        growth = sum(a * math.log(max(1e-9, 1.0 + b / equity_usd)) for a, b in zip(ws, ys)) / (sw + prior)
    return dict(leverage=leverage, n_opportunities=n, n_direct=direct, effective_n=ess, weight_sum=sw, shrinkage=k, mean_usd=mean, mean_raw_usd=mean_raw,
                std_error_usd=se, expected_negative_usd=neg, log_growth=growth,
                lower_bound_usd=mean - learn["lower_bound_z"] * se)


OBJECTIVES = ("net_pnl", "growth", "downside", "lower_bound", "robust")


def utility(est, objective, learn):
    """One number per leverage under a registered objective. All are in USD per opportunity except `growth`, which is log-equity growth (scaled to USD-like units
    by the equity so objectives are comparable in the dashboard but only ever compared with themselves)."""
    m = est["mean_usd"]
    if objective == "net_pnl":
        return m
    if objective == "downside":
        return m - learn["downside_penalty"] * est["expected_negative_usd"]
    if objective == "lower_bound":
        return est["lower_bound_usd"]
    if objective == "growth":
        return est["log_growth"] if est["log_growth"] is not None else None
    if objective == "robust":
        s = learn["robust_mean_shrink"]
        return min(m, est["lower_bound_usd"], s * m - learn["downside_penalty"] * est["expected_negative_usd"])
    raise ValueError(f"unknown objective {objective}")


def select(cands, estimates, objective, learn, min_opportunities):
    """Choose a leverage from hard-feasible candidates using evidence. Returns (leverage, reason, notes).

    * Fewer than `min_opportunities` pooled opportunities at the 1x level -> INSUFFICIENT_EVIDENCE: hold 1x if feasible (Central's cold start never
      exceeds this safe floor here), otherwise no trade.
    * Otherwise a leverage above 1x needs enough effective evidence AT that level, a positive lower bound, and an objective gain over 1x of at least
      `min_improvement_usd_per_level` per extra level. If no feasible leverage has a positive objective, the answer is no trade."""
    feas = [c["leverage"] for c in cands if c["leverage"] >= 1 and c["eligible"]]
    notes = {}
    if not feas:
        return 0, "NO_FEASIBLE_LEVERAGE", notes
    e1 = estimates.get(1)
    if e1 is None or e1["n_opportunities"] < min_opportunities:
        for c in cands:
            if c["leverage"] > 1 and c["eligible"]:
                c["rejections"] = sorted(set(c["rejections"] + ["INSUFFICIENT_EVIDENCE"]))
        return (1, "INSUFFICIENT_EVIDENCE_HOLD_1X", notes) if 1 in feas else (0, "NO_FEASIBLE_LEVERAGE", notes)
    best, best_u = 0, 0.0
    u = {}
    for l in feas:
        e = estimates.get(l)
        c = cands[l]
        if e is None or e["effective_n"] < min_opportunities:
            c["rejections"] = sorted(set(c["rejections"] + ["INSUFFICIENT_EVIDENCE"]))
            continue
        val = utility(e, objective, learn)
        u[l] = val
        c["utility"] = val
        if val is None:
            continue
        if e["lower_bound_usd"] <= 0 and l > 1:
            c["rejections"] = sorted(set(c["rejections"] + ["HIGH_UNCERTAINTY"]))
            continue
        if val <= 0:
            c["rejections"] = sorted(set(c["rejections"] + ["LOW_EXPECTED_NET_RETURN"]))
            continue
        if l > 1 and 1 in u and u[1] is not None and val - u[1] < learn["min_improvement_usd_per_level"] * (l - 1):
            c["rejections"] = sorted(set(c["rejections"] + ["NOT_BEST_OBJECTIVE"]))
            continue
        if val > best_u or (val == best_u and best == 0):
            best, best_u = l, val
    if best == 0:
        return 0, "NO_TRADE_LOW_EXPECTED_NET_RETURN", notes
    for l in feas:
        if l != best and cands[l]["eligible"] and not cands[l]["rejections"]:
            cands[l]["rejections"] = ["NOT_BEST_OBJECTIVE"]
    return best, f"BEST_{objective.upper()}", notes


def kelly_margin(estimates1, equity_usd, learn, margin_ceiling):
    """Fractional-Kelly margin benchmark from the 1x return distribution (conservative: lower bound as the edge, quarter Kelly, hard cap).

    Edge is the shrunk lower bound, variance the weighted variance of 1x results; non-positive edge returns 0 (no trade). Never unrestricted."""
    e = estimates1
    if not e or e["effective_n"] < 2 or not equity_usd:
        return None
    ref = 500.0
    sd_usd2 = max(e["std_error_usd"] ** 2 * e["effective_n"], 1e-9)       # weighted variance of 1x results, USD^2 at the 500 reference margin
    mu_r = e["lower_bound_usd"] / ref                                     # edge as a return on margin (lower bound, shrunk)
    if mu_r <= 0:
        return 0.0
    var_r = sd_usd2 / (ref * ref)
    f = learn["kelly_fraction"] * mu_r / var_r                            # fraction of equity to commit as margin
    return min(margin_ceiling, learn["kelly_max_margin_fraction"] * equity_usd, max(0.0, f * equity_usd))
