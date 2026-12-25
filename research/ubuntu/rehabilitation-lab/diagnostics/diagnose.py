"""Deterministic, reproducible failure diagnosis. Every number is measured from labeled opportunities.

Diagnoses state *associations*, never causes: claim_type is always ASSOCIATION. Evidence status:
  SUPPORTED          interval excludes the null with enough observations
  SUGGESTIVE         point estimate crosses the threshold but the interval does not exclude the null
(Findings that do not reach either level are not recorded as diagnoses.)"""
from configuration import POST_HOC, REFIT, ML_FEATURES
from diagnostics import metrics as M
from diagnostics.regimes import tag
from diagnostics.eligibility import skill_gains, chunk
from stats import block_bootstrap, diff_bootstrap, flat_mean, mean, platt_fit, digest


def _slope(pairs):
    a, _ = platt_fit([p for p, _ in pairs], [y for _, y in pairs])
    return a


def _slope_stat(blocks):
    flat = [x for b in blocks for x in b]
    return _slope(flat) if len(flat) >= 30 else None


def diagnose(stream, proto, now_ms):
    d = proto["diagnosis"]
    labeled = tag(stream.labeled)
    n = len(labeled)
    out = []
    if n < proto["eligibility"]["min_labeled_for_diagnosis"]:
        return out
    seed = f"diag:{stream.model_id}:{stream.version}:{n}"
    res = d["bootstrap_resamples"]
    allowed = list(POST_HOC) + (list(REFIT) if stream.refit_supported else [])

    def add(code, status, regime, sample, measured, interventions):
        interventions = [i for i in interventions if i in allowed]
        if not interventions:
            return
        evid = dict(model_id=stream.model_id, version=stream.version, code=code, regime=regime, measured=measured)
        out.append(dict(diagnosis_id=digest([evid, n])[:24], code=code, evidence_status=status, claim_type="ASSOCIATION",
                        affected_regime=regime, sample_size=sample, measured=measured, interventions=interventions))

    pairs = [(o.p, o.y) for o in labeled]
    # 1. calibration / confidence ---------------------------------------------------------------
    blocks_p = chunk(pairs, proto["eligibility"]["block_opportunities"])
    slope = _slope(pairs)
    ci = block_bootstrap(blocks_p, _slope_stat, min(res, 200), seed + ":slope", d["confidence"])
    if slope < d["overconfidence_slope"]:
        sup = ci is not None and ci[1] < 1.0
        add("OVERCONFIDENCE", "SUPPORTED" if sup else "SUGGESTIVE", None, n,
            dict(calibration_slope=slope, slope_ci=ci, ece=M.predictive(labeled)["ece"], brier=M.predictive(labeled)["brier"],
                 baseline_brier=M.predictive(labeled)["baseline_brier"]),
            ["probability_shrinkage", "platt_calibration", "ridge_regularization"])
    bias = mean(p - y for p, y in pairs)
    bci = block_bootstrap([[p - y for p, y in b] for b in blocks_p], flat_mean, res, seed + ":bias", d["confidence"])
    if abs(bias) >= d["bias_abs"]:
        sup = bci is not None and (bci[0] > 0 or bci[1] < 0)
        add("CALIBRATION_BIAS", "SUPPORTED" if sup else "SUGGESTIVE", None, n, dict(mean_signed_error=bias, interval=bci),
            ["platt_calibration", "probability_shrinkage"])

    # 2. market-condition weakness ----------------------------------------------------------------
    overall = mean(skill_gains(labeled))
    for dim in sorted({k for o in labeled for k in o.regime}):
        for val in sorted({o.regime[dim] for o in labeled if dim in o.regime} - {"UNKNOWN"}):
            sub = [o for o in labeled if o.regime.get(dim) == val]
            if len(sub) < d["min_regime_n"]:
                continue
            gains = skill_gains(sub)
            g = mean(gains)
            if g >= 0 or g >= overall - proto["margin"]:
                continue
            rci = block_bootstrap(chunk(gains, 20), flat_mean, res, seed + f":{dim}:{val}", d["confidence"])
            sup = rci is not None and rci[1] < 0
            slope_r = _slope([(o.p, o.y) for o in sub])
            code = f"{val}_OVERCONFIDENCE" if slope_r < d["overconfidence_slope"] else f"{val}_UNDERPERFORMANCE"
            add(code, "SUPPORTED" if sup else "SUGGESTIVE", val, len(sub),
                dict(dimension=dim, regime_skill=g, regime_ci=rci, overall_skill=overall, regime_slope=slope_r,
                     baseline_brier=M.predictive(sub)["baseline_brier"], observed_brier=M.predictive(sub)["brier"]),
                ["volatility_conditioned_calibration" if dim == "volatility" else "probability_shrinkage",
                 "regime_abstention", "confidence_abstention"])

    # 3. drift / recency ------------------------------------------------------------------------------
    k = proto["eligibility"]["recent_opportunities"]
    if n >= 2 * k:
        recent, earlier = skill_gains(labeled[-k:]), skill_gains(labeled[:-k])
        diff = mean(recent) - mean(earlier)
        if diff < -d["drift_margin"]:
            dci = diff_bootstrap(chunk(recent, 21), chunk(earlier, 21), res, seed + ":drift", d["confidence"])
            add("CONCEPT_DRIFT", "SUPPORTED" if dci and dci[1] < 0 else "SUGGESTIVE", None, k,
                dict(recent_skill=mean(recent), earlier_skill=mean(earlier), difference=diff, difference_ci=dci, recent_n=len(recent)),
                ["training_window", "recency_weighting", "probability_shrinkage"])

    # 4. feature instability (features only) -------------------------------------------------------------
    feats = [o for o in labeled if o.x is not None]
    if len(feats) >= 2 * k:
        shifts = []
        for j in range(len(feats[0].x)):
            col = [o.x[j] for o in feats]
            hist, rec = col[:-k], col[-k:]
            mu = mean(hist)
            sd = (sum((v - mu) ** 2 for v in hist) / len(hist)) ** .5 or 1e-12
            shifts.append(abs(mean(rec) - mu) / sd)
        j = max(range(len(shifts)), key=shifts.__getitem__)
        if shifts[j] > d["feature_shift"]:
            add("FEATURE_INSTABILITY", "SUGGESTIVE", None, len(feats),
                dict(feature=ML_FEATURES[j] if j < len(ML_FEATURES) else str(j), feature_index=j, standardized_shift=shifts[j],
                     all_shifts=shifts), ["feature_removal", "training_window"])

    # 5. no skill versus baseline (the headline weakness) ---------------------------------------------------
    allg = skill_gains(labeled)
    gci = block_bootstrap(chunk(allg, proto["eligibility"]["block_opportunities"]), flat_mean, res, seed + ":skill", d["confidence"])
    if mean(allg) < 0 and not any(x["code"] in ("OVERCONFIDENCE",) for x in out):
        add("NO_SKILL_VS_BASELINE", "SUPPORTED" if gci and gci[1] < 0 else "SUGGESTIVE", None, n,
            dict(skill=mean(allg), skill_ci=gci), ["ridge_regularization", "feature_removal", "confidence_abstention",
                                                  "probability_shrinkage"])

    # 6. financial: many low-edge trades with negative net after the independent evaluator's costs -----------------
    fin = M.financial(labeled, min_trades=proto["protected_metrics"]["min_trades_for_financial"])
    if fin.get("available") and fin.get("sufficient") and fin["net"] < 0:
        add("NEGATIVE_NET_PAPER_RESULT", "SUGGESTIVE", None, fin["trades"],
            dict(net=fin["net"], trades=fin["trades"], per_trade=fin["per_trade"], profit_factor=fin["profit_factor"],
                 max_drawdown=fin["max_drawdown"], note="directional accuracy is not used to infer profitability"),
            ["confidence_abstention", "regime_abstention"])
    order = {"SUPPORTED": 0, "SUGGESTIVE": 1}
    out.sort(key=lambda x: (order[x["evidence_status"]], x["code"]))
    return out
