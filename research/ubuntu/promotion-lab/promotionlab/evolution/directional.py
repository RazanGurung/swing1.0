"""Autonomous detection of directional bias, excessive mean-reversion expectations and neglected trend continuation, from point-in-time market conditions.

Nothing is assumed about which condition matters. For each block (a study week) the conditions are the tails of every market feature, with cut points taken from the quantiles of PAST, matured
blocks only (a two-block lag). A condition is selected for a block only if, in that past data alone, the forecasts were biased in it by more than a multiple-testing-corrected threshold with enough
independent observations. The selected conditions are then FROZEN and applied to the next block, whose outcomes decide whether the bias persisted. Only persistence out of sample is reported as a finding.

`reversion_expectation` = -sign(tail) x (mean forecast - realised up rate): positive when, after a fall (or rise), the forecasts expect more rebound (or pullback) than actually happened; negative when
the forecasts lean with the trend more than the market did. This is a statement about FORECASTS. Whether trades suffered is reported separately and never inferred from it."""
import math
import random
import statistics

from . import findings as FD

QUANTILES = (0.10, 0.25, 0.75, 0.90)
DEFAULTS = dict(lag_blocks=2, warmup_blocks=6, min_n=30, alpha=0.05, min_blocks_selected=3, min_active_oos=30, resamples=2000, seed=20261229)


def _q(xs, q):
    xs = sorted(xs)
    i = q * (len(xs) - 1)
    lo, hi = int(math.floor(i)), int(math.ceil(i))
    return xs[lo] + (xs[hi] - xs[lo]) * (i - lo)


def _features(opps):
    names = sorted({k for r in opps for k, v in (r.get("feat") or {}).items() if v is not None})
    return names


def _conds(past, names):
    out = []
    for f in names:
        vals = [r["feat"][f] for r in past if r["feat"].get(f) is not None]
        if len(vals) < 50:
            continue
        for q in QUANTILES:
            out.append((f, "le" if q < 0.5 else "ge", q, _q(vals, q)))
    return out


def _hit(r, c):
    v = (r.get("feat") or {}).get(c[0])
    return v is not None and (v <= c[3] if c[1] == "le" else v >= c[3])


def _sign(c):
    return -1 if c[1] == "le" else 1


def _resid(rows, arm):
    return [r["arms"][arm]["p"] - r["y"] for r in rows]


def scan(opps, arm="full", asset=None, cfg=None):
    """Returns per-condition out-of-sample results. `opps` carry `feat` (see marketcontext.Market.attach), `week`, `y` and the arm's decision."""
    cfg = dict(DEFAULTS, **(cfg or {}))
    rows = [r for r in opps if (asset is None or r["asset"] == asset)]
    weeks = sorted({r["week"] for r in rows})
    names = _features(rows)
    nd = statistics.NormalDist()
    trail = {}
    tested = 0
    for k, w in enumerate(weeks):
        if k < cfg["warmup_blocks"]:
            continue
        cut = weeks[k - cfg["lag_blocks"]] if k - cfg["lag_blocks"] >= 0 else None
        past = [r for r in rows if cut is not None and r["week"] <= cut]
        conds = _conds(past, names)
        m = max(1, len(conds))
        zthr = nd.inv_cdf(1 - cfg["alpha"] / (2 * m))
        block = [r for r in rows if r["week"] == w]
        for c in conds:
            act = [r for r in past if _hit(r, c)]
            tested += 1
            if len(act) < cfg["min_n"]:
                continue
            res = _resid(act, arm)
            n_eff = len(act) / FD.HORIZON_SLOTS                                # outcomes of adjacent slots overlap
            sd = statistics.pstdev(res)
            if not sd:
                continue
            z = statistics.mean(res) / (sd / math.sqrt(n_eff))
            if abs(z) < zthr:
                continue
            sig = (c[0], c[1], c[2])
            now = [r for r in block if _hit(r, c)]
            d = trail.setdefault(sig, dict(blocks_selected=0, by_week={}, past_bias_sign=[], thresholds=[]))
            d["blocks_selected"] += 1
            d["past_bias_sign"].append(1 if statistics.mean(res) > 0 else -1)
            d["thresholds"].append(c[3])
            if now:
                tr = [r for r in now if r["arms"][arm]["lev"] > 0]
                d["by_week"][w] = dict(n=len(now), resid_sum=sum(_resid(now, arm)), up=sum(r["y"] for r in now), pred_up=sum(1 for r in now if r["arms"][arm]["p"] >= 0.5),
                                       trades=len(tr), long_trades=sum(1 for r in tr if r["arms"][arm]["side"] == 1), net=sum(r["arms"][arm]["low"] for r in tr))
    rng = random.Random(cfg["seed"])
    results = []
    for sig, d in trail.items():
        wk = d["by_week"]
        n = sum(v["n"] for v in wk.values())
        if d["blocks_selected"] < cfg["min_blocks_selected"] or n == 0:
            continue
        sign = -1 if sig[1] == "le" else 1
        bias = sum(v["resid_sum"] for v in wk.values()) / n
        keys = sorted(wk)
        boots = []
        for _ in range(cfg["resamples"]):
            pick = [wk[keys[rng.randrange(len(keys))]] for _ in keys]
            nn = sum(v["n"] for v in pick)
            boots.append(-sign * sum(v["resid_sum"] for v in pick) / nn if nn else 0.0)
        boots.sort()
        lo, hi = boots[int(0.025 * cfg["resamples"])], boots[int(0.975 * cfg["resamples"]) - 1]
        score = -sign * bias
        enough = n >= cfg["min_active_oos"] and len(keys) >= 3
        if not enough:
            verdict = "INSUFFICIENT_EVIDENCE"
        elif lo > 0:
            verdict = "PERSISTENT_OVER_EXPECTATION_OF_REVERSION"
        elif hi < 0:
            verdict = "PERSISTENT_LEANING_WITH_TREND_BEYOND_REALITY"
        else:
            verdict = "NOT_PERSISTENT"
        tr = sum(v["trades"] for v in wk.values())
        results.append(dict(feature=sig[0], tail=sig[1], quantile=sig[2], blocks_selected=d["blocks_selected"], blocks_with_observations=len(keys), oos_opportunities=n,
                            oos_forecast_minus_realised_up=bias, reversion_expectation=score, ci95=[lo, hi], verdict=verdict, mean_cut_point=statistics.mean(d["thresholds"]),
                            oos_trades=tr, oos_long_trades=sum(v["long_trades"] for v in wk.values()), oos_trade_net=sum(v["net"] for v in wk.values()),
                            evidence="HISTORICAL_WALK_FORWARD", selection_exposed=True, financial_note="trade results inside a condition describe what happened; they are not evidence that a correction would help"))
    results.sort(key=lambda r: (r["verdict"] != "PERSISTENT_OVER_EXPECTATION_OF_REVERSION", -abs(r["reversion_expectation"])))
    return dict(conditions_tested=tested, features=names, results=results, rule="past-only quantile cut points, Bonferroni-corrected selection, frozen before the next block", config=cfg)


def describe_condition(opps, feature, op, value, arm="full", asset=None):
    """DESCRIPTIVE ONLY: counts for a condition someone else proposed (for example an audit's "fell more than 5%"). It is a reproduction aid, never a discovery and never a decision rule."""
    rows = [r for r in opps if (asset is None or r["asset"] == asset) and (r.get("feat") or {}).get(feature) is not None]
    act = [r for r in rows if (r["feat"][feature] <= value if op == "le" else r["feat"][feature] >= value)]
    tr = [r for r in act if r["arms"][arm]["lev"] > 0]
    return dict(label="DESCRIPTIVE_NOT_DISCOVERED", feature=feature, op=op, value=value, opportunities=len(act), predicted_up=sum(1 for r in act if r["arms"][arm]["p"] >= 0.5), realised_up=sum(r["y"] for r in act),
                accepted_trades=len(tr), accepted_long=sum(1 for r in tr if r["arms"][arm]["side"] == 1), net=sum(r["arms"][arm]["low"] for r in tr), missing_feature=len([r for r in opps if (asset is None or r["asset"] == asset)]) - len(rows))
