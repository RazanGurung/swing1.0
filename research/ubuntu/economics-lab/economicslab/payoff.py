"""Conditional payoff estimation with a hierarchical fallback and shrinkage. Pure.

An observation is one INDEPENDENT matured opportunity: dict(asset, regime, direction (+1/-1), z) where z = realised directional return / (move_per_sigma * sigma_8h), so z = 1 means 'moved exactly as
much as Fusion's incumbent assumes'. A winning z is > 0, a losing z < 0. The estimator returns the multiplier the incumbent should apply to its winning magnitude (`win_scale`) and to its losing
magnitude (`loss_scale`), the win/loss/flat probabilities and tail measures, each with its support and the hierarchy level that produced it.

Hierarchy, finest to coarsest:  asset+regime+direction  ->  asset+direction  ->  direction  ->  pooled  ->  incumbent (scales 1.0, no evidence).
Each level is shrunk toward its parent by `prior_strength` pseudo-observations, so a thin context borrows from a thicker one instead of producing a precise-looking number from a few trades."""
import math

LEVELS = ("asset_regime_direction", "asset_direction", "direction", "pooled")


def _key(level, o):
    return {"asset_regime_direction": (o["asset"], o.get("regime") or "UNKNOWN_REGIME", o["direction"]), "asset_direction": (o["asset"], o["direction"]), "direction": (o["direction"],), "pooled": ()}[level]


def _raw(rows):
    wins = [r["z"] for r in rows if r["z"] > 0]
    losses = [-r["z"] for r in rows if r["z"] < 0]
    n = len(rows)
    return dict(n=n, n_win=len(wins), n_loss=len(losses), n_flat=n - len(wins) - len(losses), win_mean=(sum(wins) / len(wins) if wins else None), loss_mean=(sum(losses) / len(losses) if losses else None),
                win_sd=_sd(wins), loss_sd=_sd(losses), zs=sorted(r["z"] for r in rows))


def _sd(xs):
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def _shrink(obs, n, parent, k):
    return parent if obs is None or n <= 0 else (n * obs + k * parent) / (n + k)


def _quantile(sorted_xs, q):
    if not sorted_xs:
        return None
    i = q * (len(sorted_xs) - 1)
    lo, hi = int(math.floor(i)), int(math.ceil(i))
    return sorted_xs[lo] + (sorted_xs[hi] - sorted_xs[lo]) * (i - lo)


def estimate(observations, context, protocol):
    """Estimate for `context` = dict(asset, regime, direction). Never raises on thin data: it falls back and says so."""
    k, minn = protocol["prior_strength"], protocol["min_level_samples"]
    chain, parent_w, parent_l, used = [], 1.0, 1.0, "incumbent"
    est = dict(win_scale=1.0, loss_scale=1.0)
    for level in reversed(LEVELS):                                    # coarse to fine, each shrunk toward the one above
        key = _key(level, context)
        rows = [o for o in observations if _key(level, o) == key]
        r = _raw(rows)
        w = _shrink(r["win_mean"], r["n_win"], parent_w, k)
        l = _shrink(r["loss_mean"], r["n_loss"], parent_l, k)
        chain.append(dict(level=level, n=r["n"], n_win=r["n_win"], n_loss=r["n_loss"], win_scale=w, loss_scale=l, supported=r["n"] >= minn))
        if r["n"] >= minn:
            parent_w, parent_l, used = w, l, level
            est = dict(win_scale=w, loss_scale=l)
            raw = r
        else:
            break                                                      # a finer level with too little data cannot override its parent
    if used == "incumbent":
        return dict(level="incumbent", status="INSUFFICIENT_EVIDENCE", win_scale=1.0, loss_scale=1.0, n=0, p_win=None, p_loss=None, p_flat=None, quantiles=None, expected_shortfall_z=None, chain=chain)
    n = raw["n"]
    zs = raw["zs"]
    tail = [z for z in zs if z <= _quantile(zs, 0.05)] if n >= 20 else []
    se_w = (raw["win_sd"] / math.sqrt(raw["n_win"])) if raw["win_sd"] and raw["n_win"] else None
    se_l = (raw["loss_sd"] / math.sqrt(raw["n_loss"])) if raw["loss_sd"] and raw["n_loss"] else None
    return dict(level=used, status="ESTIMATED", n=n, win_scale=est["win_scale"], loss_scale=est["loss_scale"], se_win=se_w, se_loss=se_l, p_win=raw["n_win"] / n, p_loss=raw["n_loss"] / n, p_flat=raw["n_flat"] / n,
                quantiles={q: _quantile(zs, q) for q in (0.05, 0.25, 0.5, 0.75, 0.95)}, expected_shortfall_z=(sum(tail) / len(tail) if tail else None), chain=chain)
