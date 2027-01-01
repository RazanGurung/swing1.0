"""Independent judgement of an adaptive-learning experiment. Pure functions over recorded per-block scores; it never reads market data and never trains anything.

Verdicts here are bounded by the evidence class. Historical or walk-forward evidence can at most say HISTORICAL_IMPROVEMENT / WALK_FORWARD_IMPROVEMENT and must then wait for prospective validation; this module can never return PROSPECTIVE_IMPROVEMENT or VALIDATED_IMPROVEMENT, because those need evidence that does not yet exist."""
import math
import random
import statistics

from . import harm as HARM

MIN_BLOCKS = 8
ALPHA = 0.05
RESAMPLES = 2000
SEED = 20261229


def _boot(xs, rng):
    n = len(xs)
    means = sorted(sum(xs[rng.randrange(n)] for _ in range(n)) / n for _ in range(RESAMPLES))
    p = sum(1 for m in means if m <= 0) / RESAMPLES
    return dict(lo=means[int(0.025 * RESAMPLES)], hi=means[int(0.975 * RESAMPLES) - 1], p_le_zero=p)


def _holm(ps):
    """ps: {key: p}. Holm-Bonferroni adjusted p-values."""
    order = sorted(ps, key=lambda k: ps[k])
    m, out, run = len(order), {}, 0.0
    for i, k in enumerate(order):
        run = max(run, min(1.0, (m - i) * ps[k]))
        out[k] = run
    return out


def verdict(diffs, p_adj, evidence_class, walk_forward):
    n = len(diffs)
    if n < MIN_BLOCKS:
        return "INSUFFICIENT_EVIDENCE"
    mean = statistics.mean(diffs)
    ci = _boot(diffs, random.Random(SEED))
    if ci["hi"] < 0:
        return "HISTORICAL_DETERIORATION"
    trimmed = sorted(diffs)[:-1]                                         # sensitivity: remove the single best block
    if mean > 0 and ci["lo"] > 0 and p_adj < ALPHA and statistics.mean(trimmed) > 0:
        return "WALK_FORWARD_IMPROVEMENT" if walk_forward else "HISTORICAL_IMPROVEMENT"
    return "NO_MEASURABLE_IMPROVEMENT"


def summarize(by, blocks, commits, cfg, evidence_class):
    """by: {method_id: {block: metrics}}; blocks: all block starts seen; commits: {block: {method, n_train}}."""
    inc = by.get("incumbent", {})
    scored = [b for b in sorted(inc) if inc[b].get("n")]
    walk_forward = evidence_class == "HISTORICAL_WALK_FORWARD"
    out = dict(evidence_class=evidence_class, blocks_scored=len(scored), first_block=scored[0] if scored else None, last_block=scored[-1] if scored else None, rule="precommitted past-only walk-forward",
               answer_limits="Historical evidence only. It cannot satisfy the prospective requirements of the promotion protocol and it is not a measurement of Fusion's trading performance.")
    rows, ps, diffs_by = {}, {}, {}
    rng = random.Random(SEED)
    for mid in sorted(by):
        if mid == "incumbent":
            continue
        ds = [inc[b]["brier"] - by[mid][b]["brier"] for b in scored if b in by[mid] and by[mid][b].get("n")]
        diffs_by[mid] = ds
        if len(ds) >= 2:
            ci = _boot(ds, rng)
            ps[mid] = ci["p_le_zero"]
            rows[mid] = dict(blocks=len(ds), mean_brier_improvement=statistics.mean(ds), ci95=[ci["lo"], ci["hi"]], p_le_zero=ci["p_le_zero"], blocks_better=sum(1 for x in ds if x > 0))
        else:
            rows[mid] = dict(blocks=len(ds))
    adj = _holm({k: v for k, v in ps.items() if k != "__selector__"})
    for mid, r in rows.items():
        r["holm_p"] = adj.get(mid, r.get("p_le_zero"))
        r["verdict"] = verdict(diffs_by[mid], r["holm_p"] if r["holm_p"] is not None else 1.0, evidence_class, walk_forward) if r["blocks"] else "INSUFFICIENT_EVIDENCE"
    sel = rows.pop("__selector__", dict(blocks=0, verdict="INSUFFICIENT_EVIDENCE"))
    sel["verdict"] = verdict(diffs_by.get("__selector__", []), sel.get("p_le_zero", 1.0), evidence_class, walk_forward) if diffs_by.get("__selector__") else "INSUFFICIENT_EVIDENCE"
    chosen = [commits[b]["method"] for b in scored if b in commits]
    sel["choices"] = {m: chosen.count(m) for m in sorted(set(chosen))}
    sel["blocks_not_incumbent"] = sum(1 for m in chosen if m != "incumbent")
    out["selector"], out["methods"] = sel, rows
    out["incumbent"] = dict(mean_brier=statistics.mean(inc[b]["brier"] for b in scored)) if scored else {}
    # hindsight: the best single method per block. A ceiling that was not achievable at the time the decision was made.
    best = []
    for b in scored:
        cands = [by[m][b]["brier"] for m in by if m != "__selector__" and b in by[m] and by[m][b].get("n")]
        best.append(inc[b]["brier"] - min(cands))
    out["hindsight_upper_bound"] = dict(label="HINDSIGHT_UPPER_BOUND_NOT_ACHIEVABLE", mean_brier_improvement=statistics.mean(best) if best else None)
    per_asset = {}
    for asset in ("BTC", "ETH"):
        ds = [inc[b]["brier_" + asset] - by["__selector__"][b]["brier_" + asset] for b in scored if ("brier_" + asset) in inc[b] and b in by.get("__selector__", {}) and ("brier_" + asset) in by["__selector__"][b]]
        if ds:
            out["selector"]["by_asset_" + asset] = dict(blocks=len(ds), mean_brier_improvement=statistics.mean(ds))
            per_asset[asset] = ds
    if len(per_asset) >= 2:                                              # an average gain must not hide a loss on one asset
        out["asset_harm"] = HARM.assess(per_asset, diffs_by.get("__selector__", []), measure="brier_improvement")
    if any("economic_proxy" in inc[b] for b in scored):
        out["economic_proxy"] = dict(label="ECONOMIC_PROXY_NOT_FUSION", note="declared edge rule over the same recorded opportunities; not Fusion's decision pipeline")
    out["promotion_eligible"] = False
    out["next"] = "AWAITING_PROSPECTIVE_VALIDATION" if out["selector"]["verdict"] in ("HISTORICAL_IMPROVEMENT", "WALK_FORWARD_IMPROVEMENT") else "RETAIN_INCUMBENT"
    if out.get("asset_harm", {}).get("blocks_global_promotion") and out["next"] == "AWAITING_PROSPECTIVE_VALIDATION":
        out["next"] = "RETAIN_INCUMBENT"                                   # a global correction that harms one asset is not carried forward on its average
    return out
