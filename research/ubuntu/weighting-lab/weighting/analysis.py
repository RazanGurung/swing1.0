"""Model reliability, calibration, redundancy and deterioration estimates from settled evidence only. Missing evidence stays None
(never zero); every estimate carries its sample size and effective sample size."""
import math

import configuration as C
from stats import brier, calibration_bins, ece, logloss, mean, platt_fit
from weighting.policies import pearson


def effective_n(advantages):
    """AR(1) effective sample size of a per-slot advantage series; a conservative reduction when consecutive outcomes are correlated."""
    n = len(advantages)
    if n < 30:
        return float(n)
    r = pearson(advantages[:-1], advantages[1:])
    if r is None:
        return float(n)
    r = max(-0.9, min(0.95, r))
    return max(1.0, min(float(n), n * (1 - r) / (1 + r)))


def estimate(pairs, proto):
    """pairs = [(p, y)] oldest first. Predictive reliability metrics for one model version over one window."""
    n = len(pairs)
    if n == 0:
        return dict(n=0, status="INSUFFICIENT_EVIDENCE")
    ps = [p for p, _ in pairs]
    ys = [y for _, y in pairs]
    br = mean(brier(p, y) for p, y in pairs)
    base_rate = sum(ys) / n
    adv = [0.25 - brier(p, y) for p, y in pairs]
    out = dict(n=n, effective_n=effective_n(adv), brier=br, skill_vs_coin=0.25 - br, logloss=mean(logloss(p, y) for p, y in pairs), base_rate=base_rate,
               skill_vs_base_rate=brier(base_rate, 1) * base_rate + brier(base_rate, 0) * (1 - base_rate) - br)
    called = [(p, y) for p, y in pairs if p != 0.5]
    out["directional_accuracy"] = mean(1.0 if (p > .5) == bool(y) else 0.0 for p, y in called) if called else None
    pos = [(p, y) for p, y in called if y == 1]
    neg = [(p, y) for p, y in called if y == 0]
    out["balanced_accuracy"] = (mean(1.0 if p > .5 else 0.0 for p, _ in pos) + mean(1.0 if p <= .5 else 0.0 for p, _ in neg)) / 2 if pos and neg else None
    cal_min = proto["reliability"]["calibration_min_settled"]
    if n >= proto["reliability"]["min_settled_for_estimate"] and len(set(ys)) == 2:
        a, b = platt_fit(ps, ys)
        out.update(calibration_slope=a, calibration_intercept=b)
    else:
        out.update(calibration_slope=None, calibration_intercept=None)
    out["ece"] = ece(ps, ys, proto["reliability"]["calibration_bins"]) if n >= cal_min else None
    out["calibration_bins"] = calibration_bins(ps, ys, proto["reliability"]["calibration_bins"]) if n >= cal_min else None
    out["overconfident"] = None if out["calibration_slope"] is None else out["calibration_slope"] < 0.8
    out["status"] = "ESTIMATED" if n >= proto["reliability"]["min_settled_for_estimate"] else "LIMITED_EVIDENCE"
    return out


def windows(history_old_first, member, version, proto):
    """History is [obs] oldest first. Returns metrics per configured window for one member version."""
    pairs = [(h["inputs"][member]["p"], h["y"]) for h in history_old_first if h["inputs"][member]["v"] == version]
    out = {}
    for name, size in proto["reliability"]["windows_slots"].items():
        out[name] = estimate(pairs if size is None else pairs[-size:], proto)
    return out


def correlation_matrix(history_old_first, proto):
    """Pairwise forecast and error correlation over matched same-version observations. Insufficient evidence is None, not 0."""
    minimum = proto["diversity"]["min_matched"]
    members = list(C.MEMBERS)
    latest = {m: history_old_first[-1]["inputs"][m]["v"] for m in members} if history_old_first else {}
    rows = [h for h in history_old_first if all(h["inputs"][m]["v"] == latest[m] for m in members)]
    out = []
    for i, a in enumerate(members):
        for b in members[i + 1:]:
            ps_a = [h["inputs"][a]["p"] for h in rows]
            ps_b = [h["inputs"][b]["p"] for h in rows]
            n = len(rows)
            item = dict(a=a, b=b, matched=n, same_family=C.MEMBERS[a]["family"] == C.MEMBERS[b]["family"])
            if n < minimum:
                item.update(status="INSUFFICIENT_EVIDENCE", forecast_correlation=None, error_correlation=None, directional_agreement=None)
            else:
                fc = pearson(ps_a, ps_b)
                ec = pearson([p - h["y"] for p, h in zip(ps_a, rows)], [p - h["y"] for p, h in zip(ps_b, rows)])
                agree = mean(1.0 if (x > .5) == (y > .5) else 0.0 for x, y in zip(ps_a, ps_b))
                half = (1 / math.sqrt(max(1, n - 3)))
                z = lambda r: None if r is None else (max(-0.999, min(0.999, r)))
                ci = None
                if fc is not None:
                    zz = math.atanh(z(fc))
                    ci = [math.tanh(zz - 1.96 * half), math.tanh(zz + 1.96 * half)]
                item.update(status="ESTIMATED" if fc is not None else "DEGENERATE", forecast_correlation=fc, forecast_ci95=ci, error_correlation=ec,
                            directional_agreement=agree,
                            redundant=bool(fc is not None and fc >= proto["diversity"]["redundant_correlation"]))
            out.append(item)
    return dict(members=members, versions=latest, matched=len(rows), pairs=out)


def deterioration(history_old_first, member, version, proto):
    """Research state for one member, from recent versus long-term evidence. It only describes; nothing here disables a model."""
    pairs = [(h["inputs"][member]["p"], h["y"]) for h in history_old_first if h["inputs"][member]["v"] == version]
    minimum = proto["reliability"]["min_settled_for_estimate"]
    recent_n = proto["reliability"]["windows_slots"]["recent"]
    if len(pairs) < max(minimum, recent_n + 30):
        return "INSUFFICIENT_EVIDENCE", dict(n=len(pairs), needed=max(minimum, recent_n + 30))
    long = estimate(pairs[:-recent_n], proto)
    rec = estimate(pairs[-recent_n:], proto)
    drop = long["skill_vs_coin"] - rec["skill_vs_coin"]
    se = math.sqrt(1.0 / max(1.0, rec["effective_n"])) * 0.25   # coarse scale of Brier-advantage noise for a 0..1 forecast
    detail = dict(n=len(pairs), long_skill=long["skill_vs_coin"], recent_skill=rec["skill_vs_coin"], change=-drop, noise_scale=se)
    if drop > 3 * se and rec["skill_vs_coin"] < 0:
        return "DEGRADED", detail
    if drop > 2 * se:
        return "DECLINING", detail
    if drop > se:
        return "WATCHLIST", detail
    if -drop > 2 * se:
        return "IMPROVING", detail
    return "STABLE", detail
