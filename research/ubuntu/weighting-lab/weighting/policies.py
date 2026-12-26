"""Weighting policies. Each policy turns *already settled* earlier evidence into non-negative member scores; the shared pipeline then
normalizes and constrains them. Policies are deterministic functions of (config, history): re-running them after a restart or
replaying the same outcomes twice gives identical results, so updates are idempotent by construction."""
import math

import configuration as C
from stats import brier, platt_fit

KAPPA = 6.0          # same exponent scale as the incumbent
SCORE_CLAMP = 0.7    # same bound as the incumbent


def _clamp(x, lim=SCORE_CLAMP):
    return max(-lim, min(lim, x))


def losses_for(member, version, history):
    """(loss, age_in_slots_from_newest_history_entry) for every settled earlier decision made by the same model version."""
    return [(brier(h["inputs"][member]["p"], h["y"]), h) for h in history if h["inputs"][member]["v"] == version]


def central_score(n_losses, total, prior=32.0):
    return math.exp(_clamp(KAPPA * (0.25 * n_losses - total) / (prior + n_losses)))


# ------------------------------------------------------------------ incumbent replica (exact)

def central_replica(ctx, cfg):
    """The incumbent's weighting, reproduced from its published description and code: up to 120 previous scored decisions per asset,
    only the same model version, exp(6 * summed Brier advantage / (32 + n)) clipped to +-0.7, normalized within family, each family 1/2."""
    hist = ctx["history"][:120]
    raw, counts = {}, {}
    for m in C.MEMBERS:
        ls = [(h["inputs"][m]["p"] - h["y"]) ** 2 for h in hist if h["inputs"][m]["v"] == ctx["inputs"][m]["v"]]
        counts[m] = len(ls)
        raw[m] = math.exp(max(-.7, min(.7, 6 * sum(.25 - x for x in ls) / (32 + len(ls)))))
    w = dict(raw)
    groups = []
    for fam in C.FAMILIES:
        keys = [m for m in C.MEMBERS if C.MEMBERS[m]["family"] == fam]
        total = sum(w[k] for k in keys)
        for k in keys:
            w[k] /= 2 * total
        groups.append(2 * sum(w[k] * ctx["inputs"][k]["p"] for k in keys))
    p = sum(groups) / 2
    return dict(scores=w, counts=counts, p_override=p, family_override=dict(zip(C.FAMILIES, groups)), parts={"raw_scores": raw}, family_halves=True)


# ------------------------------------------------------------------ simple benchmarks

def equal_member(ctx, cfg):
    return dict(scores={m: 1.0 for m in ctx["eligible"]}, counts=_counts(ctx), parts={}, family_halves=False)


def equal_family(ctx, cfg):
    return dict(scores={m: 1.0 for m in ctx["eligible"]}, counts=_counts(ctx), parts={}, family_halves=True)


def _counts(ctx):
    return {m: sum(1 for h in ctx["history"] if h["inputs"][m]["v"] == ctx["inputs"][m]["v"]) for m in C.MEMBERS}


# ------------------------------------------------------------------ evidence-based policies

def long_term(ctx, cfg):
    """All same-version history (no 120 cap), shrunk toward neutral by a prior sample size."""
    prior = float(cfg.get("prior_n", 32))
    scores, counts, parts = {}, {}, {}
    for m in ctx["eligible"]:
        ls = [l for l, _ in losses_for(m, ctx["inputs"][m]["v"], ctx["history"])]
        counts[m] = len(ls)
        scores[m] = central_score(len(ls), sum(ls), prior)
        parts[m] = dict(n=len(ls), mean_brier=(sum(ls) / len(ls)) if ls else None, prior_n=prior)
    return dict(scores=scores, counts=counts, parts=parts, family_halves=bool(cfg.get("family_halves", True)))


def recency(ctx, cfg):
    """Exponentially decayed evidence. Old observations stay in the database; they simply carry less analytical influence."""
    half = float(cfg["half_life_slots"])
    prior = float(cfg.get("prior_n", 32))
    scores, counts, parts = {}, {}, {}
    for m in ctx["eligible"]:
        pairs = losses_for(m, ctx["inputs"][m]["v"], ctx["history"])
        decayed_n = total = 0.0
        for l, h in pairs:
            d = 0.5 ** (max(0, ctx["slot"] - h["slot"]) / half)
            decayed_n += d
            total += d * l
        counts[m] = len(pairs)
        scores[m] = central_score(decayed_n, total, prior)
        parts[m] = dict(n=len(pairs), effective_n=decayed_n, half_life_slots=half)
    return dict(scores=scores, counts=counts, parts=parts, family_halves=bool(cfg.get("family_halves", True)))


def calibration_slope(pairs):
    """Slope of observed outcome on logit(p) over settled same-version history; 1.0 is calibrated, <1 overconfident."""
    ps = [p for p, _ in pairs]
    ys = [y for _, y in pairs]
    if len(ps) < 30 or len(set(ys)) < 2:
        return None
    try:
        a, _b = platt_fit(ps, ys)
    except Exception:
        return None
    return a


def reliability(ctx, cfg):
    """Long-term skill discounted for poor calibration. Operational availability is recorded but cannot differentiate members here:
    Central only decides when every input exists, so availability is 1.0 by construction (documented limitation)."""
    base = long_term(ctx, cfg)
    for m in ctx["eligible"]:
        pairs = [(h["inputs"][m]["p"], h["y"]) for h in ctx["history"] if h["inputs"][m]["v"] == ctx["inputs"][m]["v"]]
        slope = calibration_slope(pairs)
        factor = 1.0 if slope is None else max(0.5, min(1.0, 1.0 / (1.0 + abs(1.0 - slope))))
        base["scores"][m] *= factor
        base["parts"][m].update(calibration_slope=slope, calibration_factor=factor, availability="1.0 by construction")
    return base


def diversity(ctx, cfg):
    """Long-term skill divided by redundancy: members whose forecasts are nearly copies of earlier family members share one vote."""
    strength = float(cfg.get("strength", 0.5))
    base = long_term(ctx, cfg)
    minimum = ctx["proto"]["diversity"]["min_matched"]
    series = {m: {h["slot"]: h["inputs"][m]["p"] for h in ctx["history"] if h["inputs"][m]["v"] == ctx["inputs"][m]["v"]} for m in ctx["eligible"]}
    for m in ctx["eligible"]:
        redundancy, used = 0.0, []
        for o in ctx["eligible"]:
            if o == m or C.MEMBERS[o]["family"] != C.MEMBERS[m]["family"]:
                continue
            common = sorted(set(series[m]) & set(series[o]))
            if len(common) < minimum:
                used.append(dict(other=o, matched=len(common), status="INSUFFICIENT_EVIDENCE"))
                continue
            rho = pearson([series[m][s] for s in common], [series[o][s] for s in common])
            if rho is None:
                used.append(dict(other=o, matched=len(common), status="DEGENERATE"))
                continue
            shrunk = rho * len(common) / (len(common) + 60.0)
            redundancy += max(0.0, shrunk)
            used.append(dict(other=o, matched=len(common), correlation=rho, shrunk=shrunk))
        factor = 1.0 / (1.0 + strength * redundancy)
        base["scores"][m] *= factor
        base["parts"][m].update(redundancy=redundancy, diversity_factor=factor, pairs=used)
    return base


def pearson(a, b):
    n = len(a)
    if n < 3:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((x - mb) ** 2 for x in b)
    if va < 1e-18 or vb < 1e-18:
        return None
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb)


def online_hedge(ctx, cfg):
    """Fixed-share Hedge over chronological settled outcomes. Recomputed from the full ordered history on every call, so applying
    the same outcomes twice cannot change the result (idempotent), and only outcomes settled before the decision are used."""
    eta = float(cfg["eta"])
    share = float(cfg.get("share", 0.02))
    members = list(ctx["eligible"])
    w = {m: 1.0 / len(members) for m in members}
    used = 0
    for h in reversed(ctx["history"]):          # oldest first
        if any(h["inputs"][m]["v"] != ctx["inputs"][m]["v"] for m in members):
            continue                           # a different model version carries no inherited skill
        used += 1
        w = {m: w[m] * math.exp(-eta * brier(h["inputs"][m]["p"], h["y"])) for m in members}
        total = sum(w.values())
        w = {m: (1 - share) * v / total + share / len(members) for m, v in w.items()}
    return dict(scores=w, counts={m: used for m in members}, parts={"eta": eta, "share": share, "rounds": used}, family_halves=False)


def hybrid(ctx, cfg):
    """Interpretable, bounded blend of independently defined components. No learned meta-model."""
    comps = {
        "long_term": long_term(ctx, {"prior_n": 32, "family_halves": False}),
        "recency": recency(ctx, {"half_life_slots": 48, "prior_n": 32, "family_halves": False}),
        "diversity": diversity(ctx, {"strength": 0.5, "prior_n": 32}),
    }
    blend = float(cfg.get("blend", 0.5))
    norm = {}
    for name, c in comps.items():
        t = sum(c["scores"].values())
        norm[name] = {m: v / t for m, v in c["scores"].items()}
    scores = {}
    for m in ctx["eligible"]:
        perf = 0.5 * norm["long_term"][m] + 0.5 * norm["recency"][m]
        scores[m] = (1 - blend) * perf + blend * norm["diversity"][m]
    return dict(scores=scores, counts=comps["long_term"]["counts"], parts={"components": {k: {m: round(v, 6) for m, v in x.items()} for k, x in norm.items()}, "blend": blend},
                family_halves=False)


# ------------------------------------------------------------------ regime-conditioned weighting (optional MRI integration)

def regime_conditioned(ctx, cfg):
    """Long-term skill measured *within the current regime*, partially pooled toward the member's overall skill so a thin regime cannot
    produce extreme weights. The regime label of the current decision and of every historical row is the frozen copy recorded when that
    decision was made (labels known at that time only). Without a label, or without enough same-regime evidence, it falls back to the
    regime-free long-term policy and says so."""
    ext = ctx.get("ext") or C.load_extensions()[0]
    rg = ext["regime"]
    prior = float(cfg.get("prior_n", rg["prior_n"]))
    pool = float(rg["pooling_strength"])
    minimum = int(rg["min_regime_settled"])
    current = ctx.get("regime")
    base = long_term(ctx, {"prior_n": prior, "family_halves": True})
    if not current:
        base["fallback"] = "REGIME_UNAVAILABLE"
        for m in base["parts"]:
            base["parts"][m]["regime"] = None
        return base
    thin = 0
    for m in ctx["eligible"]:
        v = ctx["inputs"][m]["v"]
        pairs = losses_for(m, v, ctx["history"])
        allmean = (sum(l for l, _ in pairs) / len(pairs)) if pairs else 0.25
        inside = [l for l, h in pairs if h.get("regime") == current]
        n_r = len(inside)
        if n_r < minimum:
            thin += 1
        n_eff = n_r + pool
        total = sum(inside) + pool * allmean
        base["scores"][m] = central_score(n_eff, total, prior)
        base["parts"][m].update(regime=current, n_regime=n_r, pooled_with=pool, regime_mean_brier=(sum(inside) / n_r) if n_r else None,
                                overall_mean_brier=allmean if pairs else None, thin_regime=n_r < minimum)
    if thin == len(ctx["eligible"]):
        base["fallback"] = "REGIME_EVIDENCE_THIN"
    return base


# ------------------------------------------------------------------ regularized probability stacking

_FITS = {}


def _sigmoid(z):
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def logit(p, clip):
    p = min(1.0 - clip, max(clip, p))
    return math.log(p / (1.0 - p))


def fit_stack(xs, ys, lam, iterations):
    """Ridge-regularized logistic stacker on the logit of each member probability. Coefficients are constrained to be non-negative
    (a member can lose influence but cannot be inverted), and the penalty pulls them toward an equal split with zero intercept, so thin
    evidence leaves the stacker close to equal weighting. Deterministic projected gradient descent: same data, same coefficients."""
    n, k = len(xs), len(xs[0])
    theta0 = [1.0 / k] * k + [0.0]
    theta = list(theta0)
    curvature = 0.25 * (sum(sum(v * v for v in row) + 1.0 for row in xs) / n) + 2.0 * lam
    step = 1.0 / curvature
    for _ in range(iterations):
        grad = [0.0] * (k + 1)
        for row, y in zip(xs, ys):
            e = _sigmoid(sum(t * x for t, x in zip(theta, row)) + theta[k]) - y
            for i in range(k):
                grad[i] += e * row[i]
            grad[k] += e
        theta = [t - step * (g / n + 2.0 * lam * (t - t0)) for t, g, t0 in zip(theta, grad, theta0)]
        for i in range(k):
            theta[i] = max(0.0, theta[i])
    return theta


def stacking(ctx, cfg):
    """Chronologically honest stacking. At a decision made at time `at` the stacker is fitted only on outcomes that were already settled
    (the shared history rule), only up to the most recent refit boundary, and only on rows whose model versions match the current inputs.
    Every decision it makes is therefore an out-of-sample prediction of a stacker that has never seen that outcome or any later one.
    The fit is reused between refit boundaries (cache); the cache key contains the exact training rows, so reuse cannot change a result."""
    ext = ctx.get("ext") or C.load_extensions()[0]
    st = ext["stacking"]
    members = list(ctx["eligible"])
    lam = float(cfg["ridge_lambda"])
    refit = int(st["refit_every_slots"])
    boundary = (ctx["slot"] // refit) * refit
    versions = {m: ctx["inputs"][m]["v"] for m in members}
    rows = [h for h in ctx["history"] if h["slot"] < boundary and h["scored"] is not None and h["scored"] <= ctx["at"]
            and all(h["inputs"][m]["v"] == versions[m] for m in members)][:int(st["max_train"])]
    counts = {m: len(rows) for m in members}
    equal = {m: 1.0 for m in members}
    if len(rows) < int(st["min_train"]):
        return dict(scores=equal, counts=counts, parts={m: dict(training_rows=len(rows), required=int(st["min_train"]), note="equal weights until enough chronological history exists") for m in members},
                    family_halves=True, fallback="STACKING_INSUFFICIENT_TRAINING")
    clip = float(st["logit_clip"])
    xs = [[logit(h["inputs"][m]["p"], clip) for m in members] for h in rows]
    ys = [h["y"] for h in rows]
    key = (ctx["asset"], boundary, lam, tuple(members), tuple(sorted(versions.items())), len(rows), rows[0]["slot"], rows[-1]["slot"], sum(ys))
    theta = _FITS.get(key)
    if theta is None:
        theta = fit_stack(xs, ys, lam, int(st["iterations"]))
        if len(_FITS) > 128:
            _FITS.clear()
        _FITS[key] = theta
    beta, bias = theta[:-1], theta[-1]
    scale = sum(beta)
    if scale <= 1e-9:
        return dict(scores=equal, counts=counts, parts={m: dict(training_rows=len(rows), note="stacker collapsed to zero; equal weights") for m in members}, family_halves=True,
                    fallback="STACKING_DEGENERATE")
    x_now = {m: logit(ctx["inputs"][m]["p"], clip) for m in members}

    def combine(w):
        return _sigmoid(scale * sum(w[m] * x_now[m] for m in members) + bias)

    parts = {m: dict(training_rows=len(rows), fit_boundary_slot=boundary, coefficient=beta[i], ridge_lambda=lam, sharpness=scale, intercept=bias,
                     training_window=[rows[-1]["slot"], rows[0]["slot"]]) for i, m in enumerate(members)}
    return dict(scores={m: beta[i] for i, m in enumerate(members)}, counts=counts, parts=parts, family_halves=False, combine=combine)


KINDS = dict(central_replica=central_replica, equal_member=equal_member, equal_family=equal_family, long_term=long_term, recency=recency,
             reliability=reliability, diversity=diversity, online_hedge=online_hedge, hybrid=hybrid, regime_conditioned=regime_conditioned, stacking=stacking)
