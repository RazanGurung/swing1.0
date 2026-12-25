"""Approved candidate-modification library.

A candidate is a *configuration*: {strategy, params}. The engine can only apply strategies named in
configuration.APPROVED_STRATEGIES; nothing here evaluates generated code. Parameters are estimated by fit() on the training
segment handed in (never on later data) and stored as JSON, so every prediction is reproducible from recorded information.

Abstention always falls back to the parent version's training-frequency baseline probability so that the candidate is scored on
*all* matched opportunities; selective coverage alone can therefore never inflate its score."""
from dataclasses import replace

from configuration import APPROVED_STRATEGIES, POST_HOC, REFIT, ML_FAMILY_COLUMNS
from source_adapters import ml_model
from stats import brier, mean, platt_fit, sigmoid, logit, clip

VOL_DIMENSIONS = ("volatility", "trend", "volume", "state")


class CandidateError(ValueError):
    pass


def validate(spec):
    """Strict allow-list validation of a configuration (the only external input the engine will execute)."""
    if not isinstance(spec, dict) or set(spec) != {"strategy", "params"}:
        raise CandidateError("configuration must contain exactly strategy and params")
    s, p = spec["strategy"], spec["params"]
    if s not in APPROVED_STRATEGIES:
        raise CandidateError(f"strategy {s!r} is not approved")
    if not isinstance(p, dict):
        raise CandidateError("params must be an object")
    allowed = {
        "probability_shrinkage": {"target"}, "platt_calibration": set(),
        "volatility_conditioned_calibration": {"dimension"}, "confidence_abstention": {"min_coverage"},
        "regime_abstention": {"dimension", "values"}, "ridge_regularization": {"lam"}, "feature_removal": {"drop"},
        "training_window": {"window"}, "recency_weighting": {"half_life"}, "class_weighting": set()}[s]
    extra = set(p) - allowed
    if extra:
        raise CandidateError(f"unknown parameters for {s}: {sorted(extra)}")
    if "dimension" in p and p["dimension"] not in VOL_DIMENSIONS:
        raise CandidateError("unsupported regime dimension")
    for k in ("lam", "window", "half_life", "min_coverage"):
        if k in p and not (isinstance(p[k], (int, float)) and p[k] > 0):
            raise CandidateError(f"{k} must be a positive number")
    if "values" in p and not (isinstance(p["values"], list) and p["values"] and all(isinstance(v, str) for v in p["values"])):
        raise CandidateError("values must be a non-empty list of regime names")
    if "drop" in p and not isinstance(p["drop"], int):
        raise CandidateError("drop must be a feature index")
    return spec


def is_refit(spec):
    return spec["strategy"] in REFIT


# ------------------------------------------------------------------------------------ fitting
def _best_alpha(opps):
    best, best_loss = 1.0, None
    for k in range(0, 11):
        a = k / 10
        loss = mean(brier(o.base + a * (o.p - o.base), o.y) for o in opps)
        if best_loss is None or loss < best_loss - 1e-12:
            best, best_loss = a, loss
    return best


def fit(spec, train, rows=None, key=None):
    """train: labeled Opp list (post-hoc strategies). rows: [(slot,x,y)] (refit strategies). Returns JSON-able fitted params."""
    validate(spec)
    s, p = spec["strategy"], spec["params"]
    if s in POST_HOC:
        if not train:
            raise CandidateError("no training opportunities")
        if s == "probability_shrinkage":
            return {"alpha": _best_alpha(train)}
        if s == "platt_calibration":
            a, b = platt_fit([o.p for o in train], [o.y for o in train])
            return {"a": a, "b": b}
        if s == "volatility_conditioned_calibration":
            dim = p.get("dimension", "volatility")
            out = {"dimension": dim, "global": _best_alpha(train), "alpha": {}}
            for val in sorted({o.regime.get(dim) for o in train if o.regime.get(dim)}):
                sub = [o for o in train if o.regime.get(dim) == val]
                if len(sub) >= 60:
                    out["alpha"][val] = _best_alpha(sub)
            return out
        if s == "confidence_abstention":
            floor = p.get("min_coverage", .8)
            best, best_loss = 0.0, None
            for t in (0.0, .005, .01, .02, .03, .05, .075, .1):
                preds = [o.base if abs(o.p - .5) < t else o.p for o in train]
                cov = sum(abs(o.p - .5) >= t for o in train) / len(train)
                if cov < floor and t > 0:
                    continue
                loss = mean(brier(q, o.y) for q, o in zip(preds, train))
                if best_loss is None or loss < best_loss - 1e-12:
                    best, best_loss = t, loss
            return {"threshold": best}
        if s == "regime_abstention":
            dim = p["dimension"]
            keep = []
            for val in p["values"]:
                sub = [o for o in train if o.regime.get(dim) == val]
                if len(sub) >= 30 and mean(brier(o.base, o.y) - brier(o.p, o.y) for o in sub) < 0:
                    keep.append(val)   # abstain only where the training segment itself shows the parent losing to baseline
            return {"dimension": dim, "abstain": keep}
    # refit strategies -----------------------------------------------------------------------------
    if not rows or key is None:
        raise CandidateError("refit strategies need training rows and a model key")
    fam = key.replace("_adjusted", "")
    kw = {}
    cols = list(ML_FAMILY_COLUMNS[fam])
    if s == "ridge_regularization":
        kw["lam"] = float(p["lam"])
    elif s == "feature_removal":
        if p["drop"] not in cols or len(cols) < 2:
            raise CandidateError("feature is not part of this family")
        cols = [c for c in cols if c != p["drop"]]
    elif s == "training_window":
        kw["window"] = int(p["window"])
    elif s == "recency_weighting":
        kw["half_life"] = float(p["half_life"])
    elif s == "class_weighting":
        kw["class_weight"] = True
    m = ml_model.fit_family(rows, cols, **kw)
    return {"model": m, "key": key}


# ------------------------------------------------------------------------------------ predicting
def predict(spec, fitted, o):
    """Returns (probability, abstained). Deterministic given spec + fitted params + opportunity.

    The opportunity is blinded first: a candidate can never read the outcome or the paper result of the row it predicts."""
    if o.y is not None or o.pay is not None:
        o = replace(o, y=None, pay=None)
    s = spec["strategy"]
    if s == "probability_shrinkage":
        return clip(o.base + fitted["alpha"] * (o.p - o.base), .001, .999), False
    if s == "platt_calibration":
        return clip(sigmoid(fitted["a"] * logit(o.p) + fitted["b"]), .001, .999), False
    if s == "volatility_conditioned_calibration":
        a = fitted["alpha"].get(o.regime.get(fitted["dimension"]), fitted["global"])
        return clip(o.base + a * (o.p - o.base), .001, .999), False
    if s == "confidence_abstention":
        return (o.base, True) if abs(o.p - .5) < fitted["threshold"] else (o.p, False)
    if s == "regime_abstention":
        return (o.base, True) if o.regime.get(fitted["dimension"]) in fitted["abstain"] else (o.p, False)
    if o.x is None:
        raise CandidateError("refit candidate needs the opportunity's feature vector")
    m = fitted["model"]
    q = ml_model.probability(ml_model.vector(o.x, m), m["b"])
    if fitted["key"].endswith("_adjusted"):
        q = min(.999, max(.001, q + m["adjust"]))
    return q, False


def describe(spec):
    s, p = spec["strategy"], spec["params"]
    return {
        "probability_shrinkage": "shrink the parent's probability toward its training-frequency baseline by a factor fitted on training data",
        "platt_calibration": "recalibrate the parent's probability with a two-parameter logistic map fitted on training data",
        "volatility_conditioned_calibration": f"shrink separately per {p.get('dimension', 'volatility')} regime",
        "confidence_abstention": "fall back to the baseline when the parent's probability is too close to 0.5",
        "regime_abstention": f"fall back to the baseline in {p.get('dimension')} regime(s) {p.get('values')} where training shows the parent losing to it",
        "ridge_regularization": f"refit with L2 regularization strength {p.get('lam')}",
        "feature_removal": f"refit without feature index {p.get('drop')}",
        "training_window": f"refit on the most recent {p.get('window')} samples",
        "recency_weighting": f"refit with exponential recency weights (half-life {p.get('half_life')} slots)",
        "class_weighting": "refit with balanced class weights"}[s]
