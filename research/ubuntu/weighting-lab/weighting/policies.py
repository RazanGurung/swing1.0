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


KINDS = dict(central_replica=central_replica, equal_member=equal_member, equal_family=equal_family, long_term=long_term, recency=recency,
             reliability=reliability, diversity=diversity, online_hedge=online_hedge, hybrid=hybrid)
