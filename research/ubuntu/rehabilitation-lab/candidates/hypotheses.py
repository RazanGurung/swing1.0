"""Improvement hypotheses: specific, testable and frozen before any candidate is trained or scored."""
from stats import digest

WEAKNESS_TEXT = {
    "OVERCONFIDENCE": "probabilities are more extreme than outcomes justify (calibration slope {calibration_slope:.3f}, Brier {brier:.4f} vs baseline {baseline_brier:.4f})",
    "CALIBRATION_BIAS": "probabilities are systematically biased (mean signed error {mean_signed_error:+.4f})",
    "CONCEPT_DRIFT": "recent skill ({recent_skill:+.4f}) is below earlier skill ({earlier_skill:+.4f}) relative to the baseline",
    "FEATURE_INSTABILITY": "feature '{feature}' has shifted {standardized_shift:.2f} standard deviations from its earlier distribution",
    "NO_SKILL_VS_BASELINE": "the model has no measurable skill over its training-frequency baseline (skill {skill:+.4f})",
    "NEGATIVE_NET_PAPER_RESULT": "independently priced paper results are net negative ({net:+.2f} over {trades} trades)",
}


def weakness_text(diag):
    code, m = diag["code"], diag["measured"]
    if code in WEAKNESS_TEXT:
        try:
            return WEAKNESS_TEXT[code].format(**m)
        except (KeyError, ValueError, TypeError):
            pass
    if "regime_skill" in m:
        return (f"in {diag['affected_regime']} conditions the model trails its baseline "
                f"(skill {m['regime_skill']:+.4f} vs {m['overall_skill']:+.4f} overall, n={diag['sample_size']})")
    return code.replace("_", " ").lower()


def intervention_params(intervention, diag):
    """Deterministic parameters for an approved intervention, or None when the diagnosis cannot support it."""
    m = diag["measured"]
    if intervention in ("probability_shrinkage", "platt_calibration", "class_weighting"):
        return {}
    if intervention == "volatility_conditioned_calibration":
        return {"dimension": m.get("dimension", "volatility")} if diag.get("affected_regime") else None
    if intervention == "confidence_abstention":
        return {"min_coverage": 0.8}
    if intervention == "regime_abstention":
        return {"dimension": m["dimension"], "values": [diag["affected_regime"]]} if diag.get("affected_regime") else None
    if intervention == "ridge_regularization":
        return {"lam": 10.0}
    if intervention == "feature_removal":
        return {"drop": int(m["feature_index"])} if "feature_index" in m else None
    if intervention == "training_window":
        return {"window": 840}
    if intervention == "recency_weighting":
        return {"half_life": 420}
    return None


def build(stream, diag, intervention, params, proto, now, provenance="AUTONOMOUS"):
    sh = proto["shadow"]
    required = sh["min_blocks"] * sh["min_labels_per_block"]
    modification = {"strategy": intervention, "params": params}
    secondary = ["paired_logloss", "calibration_bias", "prediction_coverage", "per_regime_brier", "net_paper_result_where_priced",
                 "max_drawdown_where_priced"]
    invalid = [f"paired Brier gain confidence interval still includes zero after {sh['min_blocks']} complete weekly blocks",
               "significant paired deterioration in the primary metric",
               "coverage below " + str(sh["min_coverage"]) + " of matched opportunities",
               "material deterioration in any protected metric", "any integrity incident on candidate inputs"]
    expected = f"paired Brier gain of at least {proto['margin']} over the parent on matched opportunities"
    criteria = dict(primary=proto["primary_metric"], margin=proto["margin"], required_n=required, secondary=secondary,
                    invalidation=invalid, protocol=proto["version"], modification=modification)
    return dict(
        hypothesis_id="H" + digest([stream.model_id, stream.version, diag["diagnosis_id"], modification])[:19],
        model_id=stream.model_id, version=stream.version, diagnosis_id=diag["diagnosis_id"],
        weakness=f"{diag['code']}: {weakness_text(diag)}", modification=modification, expected=expected,
        primary_metric=proto["primary_metric"], secondary_metrics=secondary, invalidation=invalid, required_n=required,
        protocol=proto["version"], max_attempts=proto["candidate_budget"]["max_cycles_per_parent"],
        criteria_digest=digest(criteria), created_ms=now, provenance=provenance, status="REGISTERED")
