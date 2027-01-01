"""Evidence-conditioned follow-up recommendations. Pure functions of recorded numbers; nothing here touches a database.

A failure never implies that the opposite parameter change will work. Every CANDIDATE recommendation states the mechanism it tests and
why the recorded evidence makes that mechanism distinguishable from the one that failed. When the evidence supports no new hypothesis
the answer is STOP or WAIT, with the reason, not a guess."""
CANDIDATE, INVESTIGATION, WAIT, STOP = "CANDIDATE", "INVESTIGATION", "WAIT", "STOP"

POSTHOC_CALIBRATIONS = ("probability_shrinkage", "platt_calibration")


def _heterogeneous(regimes, min_n):
    """A regime dimension where the correction helped in at least one condition and hurt in another, each with enough observations."""
    by_dim = {}
    for name, t in (regimes or {}).items():
        if ":" in name and t.get("n", 0) >= min_n:
            by_dim.setdefault(name.split(":", 1)[0], []).append((name, t["gain"]))
    for dim, items in sorted(by_dim.items()):
        if any(g > 0 for _, g in items) and any(g < 0 for _, g in items):
            return dim, sorted(items)
    return None, []


def recommend(spec, summary, *, stage, holdout=None, protected=(), folds=None, verdict=None, proto, policy, refit_supported=False, min_regime_n=60, expected=None):
    """spec: the failed configuration. summary: the measured paired summary at the failing stage. Returns a list of recommendation dicts."""
    strategy, params = spec["strategy"], spec["params"]
    fu = policy["followup"]
    gain = (summary or {}).get("gain")
    margin = expected if expected is not None else proto["margin"]
    if gain is None:
        return [dict(kind=WAIT, why="no measured figures were recorded for this failure, so no hypothesis can be justified")]
    if stage == "INDEPENDENT_COMPARISON" and verdict in ("INSUFFICIENT_EVIDENCE", "INCONCLUSIVE"):
        return [dict(kind=WAIT, why="the prospective window did not give a decisive result; gather more matched observations before another variant")]
    if abs(gain) < fu["min_abs_effect_for_followup"]:
        return [dict(kind=STOP, why=f"the measured effect ({gain:+.6f}) is below {fu['min_abs_effect_for_followup']}, economically insignificant; "
                                    f"further variants of the same mechanism are not justified")]
    out = []
    dim, items = _heterogeneous((summary or {}).get("regimes"), min_regime_n)
    if strategy in POSTHOC_CALIBRATIONS and gain < 0:
        out.append(dict(kind=INVESTIGATION, topic="DIAGNOSIS_REVIEW",
                        why="the correction made the paired Brier worse, so the overconfidence diagnosis may not describe this model's error; "
                            "re-check the calibration slope on observations the diagnosis did not use"))
        if dim:
            out.append(dict(kind=CANDIDATE, spec={"strategy": "volatility_conditioned_calibration", "params": {"dimension": dim}},
                            mechanism=f"shrink separately per {dim} condition",
                            distinguishes=f"the uniform correction hurt overall, but the recorded per-condition gains differ in sign ({items}); a conditional "
                                          f"correction tests whether the harm is confined to some conditions"))
    elif strategy == "ridge_regularization":
        lam = float(params["lam"])
        if gain > 0 and not protected and not (holdout and holdout.get("available") and holdout.get("gain", 0) < 0):
            new = min(fu["ridge"]["max_lam"], lam * fu["ridge"]["stronger_factor"])
            if new > lam and refit_supported:
                out.append(dict(kind=CANDIDATE, spec={"strategy": "ridge_regularization", "params": {"lam": new}},
                                mechanism=f"stronger L2 regularization ({lam:g} -> {new:g})",
                                distinguishes=f"the first setting moved the paired Brier in the right direction ({gain:+.6f}) but fell short of the "
                                              f"{margin} margin; a stronger setting tests whether the effect is regularization-limited. A weaker setting is "
                                              f"not proposed because nothing recorded points to over-regularization"))
        else:
            out.append(dict(kind=INVESTIGATION, topic="FEATURE_STABILITY",
                            why="regularization did not help where it was fitted or hurt a protected metric; check whether the feature distribution shifted "
                                "between the training and evaluation periods before changing regularization again"))
    elif strategy == "confidence_abstention":
        floor = proto["shadow"]["min_coverage"]
        cov = (summary or {}).get("coverage")
        if cov is not None and cov < floor:
            new = round(min(fu["abstention_coverage_cap"], max(params.get("min_coverage", floor), floor) + fu["abstention_coverage_step"]), 4)
            if new > params.get("min_coverage", 0):
                out.append(dict(kind=CANDIDATE, spec={"strategy": "confidence_abstention", "params": {"min_coverage": new}},
                                mechanism=f"coverage-preserving abstention threshold (minimum coverage {params.get('min_coverage', floor):g} -> {new:g})",
                                distinguishes=f"selection coverage {cov:.2f} fell below the required {floor}; requiring a higher coverage at fit time tests whether "
                                              f"a less selective threshold keeps coverage without losing the gain"))
        else:
            out.append(dict(kind=INVESTIGATION, topic="OPPORTUNITY_COST",
                            why="abstention met the coverage requirement but did not improve accuracy; compare the financial cost of abstaining against the losses avoided"))
    elif strategy == "regime_abstention":
        out.append(dict(kind=INVESTIGATION, topic="REGIME_STABILITY",
                        why="the training segment's weak regime did not stay weak on later data; test whether the regime effect is stable across folds before abstaining on it"))
    elif strategy == "volatility_conditioned_calibration" and gain < 0:
        out.append(dict(kind=INVESTIGATION, topic="DIAGNOSIS_REVIEW", why="per-condition calibration also failed; the weakness may not be a calibration problem"))
    if stage == "WALK_FORWARD" and folds is not None and folds < proto["historical"]["min_positive_fold_fraction"]:
        out.append(dict(kind=INVESTIGATION, topic="FOLD_INSTABILITY",
                        why=f"only {folds:.0%} of walk-forward folds improved on the parent; the gain is not stable over time"))
    if not out:
        out.append(dict(kind=STOP, why="the recorded evidence supports no new, distinguishable hypothesis for this failure"))
    return out
