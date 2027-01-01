"""Decision-time evidence preservation. A decision snapshot is a content-addressed record of exactly what Fusion knew and computed, built only from Fusion's own immutable decision record.
It never copies market datasets: market inputs are kept as the values the decision used plus references. The contract below lists the fields a perfect replay needs; any the producer did not retain
is named in `missing`, and a snapshot with missing fields can only support HISTORICAL_RECONSTRUCTION-quality replay. Missing state is never replaced by current state."""
import hashlib
import json

CONTRACT = ("decision_identity", "observed_ms", "decision_cutoff_ms", "forecast_issue_ms", "model_versions", "model_digests", "raw_probabilities", "fused_probability", "uncertainty_components",
            "weighting_inputs", "regime_inputs", "market_volatility", "quote", "funding_observation", "cost_assumptions", "risk_limits", "leverage_candidates", "policy_digest", "protocol_digest",
            "code_version", "stage_results", "rejection_reason")


def _stage(stages, name):
    return next((s for s in stages if s["stage"] == name), {})


def build(decision, input_rows, usage_rows, proto_digest=None, policy_digest=None, code_version=None):
    """`decision`: a fusion_decisions row as dict (stages parsed). Returns dict(body, digest, missing, complete, replay_class)."""
    stages = decision["stages"] if isinstance(decision["stages"], list) else json.loads(decision["stages"])
    ev, fus, dis, wt = (_stage(stages, n).get("data") or {} for n in ("EXPECTED_VALUE", "FORECAST_FUSION", "DISAGREEMENT_AND_UNCERTAINTY", "WEIGHTING"))
    mk = _stage(stages, "MARKET_EVIDENCE").get("data") or {}
    body = dict(
        decision_identity=dict(decision_id=decision["decision_id"], portfolio=decision["portfolio_id"], policy=decision["policy_id"], asset=decision["asset"], slot=decision["slot"], target_ms=decision["target_ms"]),
        observed_ms=decision.get("registered_ms"), decision_cutoff_ms=decision.get("decided_ms"), forecast_issue_ms=(decision.get("body") or {}).get("issued_ms") if isinstance(decision.get("body"), dict) else None,
        model_versions=None, model_digests=None, raw_probabilities={r["member"]: r["p_original"] for r in input_rows}, fused_probability=decision.get("p_fused"),
        uncertainty_components=dict(total=decision.get("uncertainty"), weighted_sd=dis.get("weighted_sd"), family_gap=dis.get("family_gap"), family_conflict=dis.get("family_conflict"), fallbacks=dis.get("fallbacks")),
        weighting_inputs=wt or None, regime_inputs=dict(regime=decision.get("regime"), fallback=decision.get("regime_fallback")), market_volatility=ev.get("sigma_8h"),
        quote={k: mk.get(k) for k in ("bid", "ask", "samples") if mk.get(k) is not None} or None, funding_observation=dict(known=ev.get("funding_known")) if ev else None,
        cost_assumptions=dict(cost=ev.get("cost"), spread=ev.get("spread")) if ev else None, risk_limits=mk.get("maximum"), leverage_candidates=None, policy_digest=policy_digest, protocol_digest=proto_digest,
        code_version=code_version, stage_results=[dict(stage=s["stage"], status=s["status"]) for s in stages], rejection_reason=decision.get("no_trade_reason"),
        engine_usage={u["engine"]: dict(status=u["status"], used=u["used"], fallback=u["fallback"]) for u in usage_rows}, expected_value=ev or None)
    missing = [k for k in CONTRACT if body.get(k) in (None, {}, [])]
    canon = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)
    digest = hashlib.sha256(canon.encode()).hexdigest()
    complete = not missing
    return dict(body=body, digest=digest, missing=missing, complete=complete, replay_class="RECORDED_INPUT_REPLAY" if complete else "HISTORICAL_RECONSTRUCTION")
