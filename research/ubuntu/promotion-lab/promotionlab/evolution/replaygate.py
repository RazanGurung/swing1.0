"""Gates around the historical replay of a correction: can the incumbent be reproduced, how much of each decision can be reconstructed, and what the outcome of a correction is called.

Nothing here replays, simulates or values anything. The replay itself is the existing executor (the real Fusion pipeline over point-in-time candles, the stateful chunked driver, the shared simulator);
this module only decides how much weight its answer may carry, and how to name it, before anyone is allowed to read a financial number as evidence.

Three rules
  1. The incumbent is replayed FIRST and compared with what Fusion actually recorded. An alternative's financial result is never presented as strong evidence when the original decisions it is
     measured against cannot be reproduced. Every mismatch is recorded with the field and both values.
  2. Each decision is classified as perfectly reproducible or partially reconstructed from what its record carries. Nothing present-day is substituted for a missing historical input; a missing input is
     named and the decision keeps a lower ceiling.
  3. One outcome vocabulary, mapped onto the words the components already use. Where an existing word means the same thing it is reused; the new words only name states nothing existing named."""
from . import experiment as XP

VERSION = "replay-gate-v1"
OUTCOMES = ("NO_DECISION_EFFECT", "PARTIAL_DECISION_EFFECT", "ACTION_CHANGED", "EXECUTABLE", "CAPITAL_CONSTRAINED", "RISK_REJECTED", "UNRESOLVED_EXECUTION", "INSUFFICIENT_MARKET_DATA",
            "PARTIAL_EVIDENCE", "RECONSTRUCTION_MISMATCH", "FINANCIALLY_EVALUATED")
# Fusion's own classifications of a change against a recorded decision -> the shared outcome. Reused words map to themselves.
FROM_FUSION = {"NO_DECISION_EFFECT": "NO_DECISION_EFFECT", "PARTIAL_DECISION_EFFECT": "PARTIAL_DECISION_EFFECT", "DECISION_EFFECT_CONFIRMED": "ACTION_CHANGED",
               "DOWNSTREAM_CONSTRAINT_UNKNOWN": "UNRESOLVED_EXECUTION", "INSUFFICIENT_REPLAY_EVIDENCE": "PARTIAL_EVIDENCE"}
# decision-time inputs a faithful reconstruction needs, and where the decision record carries each. A missing one is named, never substituted.
REQUIRED_INPUTS = {"forecast": ("p_fused",), "uncertainty": ("uncertainty",), "regime": ("regime",), "payoff_and_cost": ("EXPECTED_VALUE.sigma_8h", "EXPECTED_VALUE.cost", "EXPECTED_VALUE.p_adjusted"),
                   "thresholds": ("NO_TRADE_ASSESSMENT.min_edge",), "funding": ("EXPECTED_VALUE.funding_known",), "risk_context": ("RISK_ENGINE_CONTEXT",)}
REPRODUCTION = dict(min_compared=20, exact_fields=("action", "side", "no_trade_reason"), numeric_fields=("leverage", "margin_usd"), rel_tol=1e-6)


def _stages(d):
    import json
    st = d.get("stages")
    st = json.loads(st) if isinstance(st, str) else (st or [])
    return {s["stage"]: (s.get("data") or {}) for s in st if isinstance(s, dict) and "stage" in s}


def _has(d, stages, ref):
    if "." in ref:
        stage, key = ref.split(".", 1)
        return stages.get(stage, {}).get(key) is not None
    if ref in stages:
        return bool(stages[ref]) or stages[ref] == {}
    return d.get(ref) is not None


def reconstruction_fidelity(decision):
    """PERFECTLY_REPRODUCIBLE when every decision-time input the replay needs is carried by the record, else PARTIALLY_RECONSTRUCTED with the missing inputs named."""
    d, stages = dict(decision), _stages(decision)
    missing = sorted(name for name, refs in REQUIRED_INPUTS.items() if not all(_has(d, stages, r) for r in refs))
    return dict(decision_id=d.get("decision_id"), fidelity="PERFECTLY_REPRODUCIBLE" if not missing else "PARTIALLY_RECONSTRUCTED", missing_inputs=missing,
                evidence_ceiling="FULL" if not missing else "REDUCED_BY_MISSING_INPUTS")


def fidelity_summary(decisions):
    rows = [reconstruction_fidelity(d) for d in decisions]
    perfect = sum(1 for r in rows if r["fidelity"] == "PERFECTLY_REPRODUCIBLE")
    missing = {}
    for r in rows:
        for m in r["missing_inputs"]:
            missing[m] = missing.get(m, 0) + 1
    return dict(decisions=len(rows), perfectly_reproducible=perfect, partially_reconstructed=len(rows) - perfect, missing_inputs=missing)


def _near(a, b, tol):
    if a is None or b is None:
        return a is b
    try:
        return abs(float(a) - float(b)) <= tol * max(1.0, abs(float(a)), abs(float(b)))
    except (TypeError, ValueError):
        return a == b


def reproduction_report(recorded, replayed, cfg=None):
    """The replayed incumbent against the recorded decisions for the same (asset, slot). Overlap is required: a replay window that shares no decision with the record cannot be checked, and says so."""
    cfg = dict(REPRODUCTION, **(cfg or {}))
    rec = {(d["asset"], d["slot"]): d for d in recorded}
    rep = {(d["asset"], d["slot"]): d for d in replayed}
    keys = sorted(set(rec) & set(rep))
    mismatches = []
    for k in keys:
        a, b = rec[k], rep[k]
        bad = {}
        for f in cfg["exact_fields"]:
            if a.get(f) != b.get(f):
                bad[f] = [a.get(f), b.get(f)]
        for f in cfg["numeric_fields"]:
            if not _near(a.get(f), b.get(f), cfg["rel_tol"]):
                bad[f] = [a.get(f), b.get(f)]
        ea, eb = _stages(a).get("NO_TRADE_ASSESSMENT", {}).get("ev_unit"), _stages(b).get("NO_TRADE_ASSESSMENT", {}).get("ev_unit")
        if not _near(ea, eb, cfg["rel_tol"]):
            bad["expected_value_arithmetic"] = [ea, eb]
        if bad:
            mismatches.append(dict(asset=k[0], slot=k[1], fields=bad))
    n = len(keys)
    out = dict(version=VERSION, recorded=len(rec), replayed=len(rep), compared=n, matched=n - len(mismatches), mismatches=mismatches[:25], mismatch_count=len(mismatches),
               match_rate=((n - len(mismatches)) / n) if n else None)
    if n == 0:
        return dict(out, status="NOT_APPLICABLE", ceiling="UNVERIFIED_INCUMBENT",
                    reason="the replay window shares no (asset, slot) with the recorded decisions, so the incumbent's reproduction cannot be verified")
    if n < cfg["min_compared"]:
        return dict(out, status="INSUFFICIENT_OVERLAP", ceiling="UNVERIFIED_INCUMBENT", reason=f"only {n} overlapping decisions; {cfg['min_compared']} are needed to say the incumbent reproduces")
    if mismatches:
        return dict(out, status="RECONSTRUCTION_MISMATCH", ceiling="DIAGNOSTIC_ONLY",
                    reason=f"{len(mismatches)} of {n} replayed incumbent decisions differ from what Fusion recorded; no alternative may be credited with strong financial evidence")
    return dict(out, status="REPRODUCED", ceiling="HISTORICAL_ESTIMATE", reason=f"all {n} overlapping decisions match the record in action, side, rejection reason, expected-value arithmetic, leverage and margin")


def final_outcome(screen=None, response=None, reproduction=None):
    """The single shared outcome of a correction's evaluation, with the reasons it is not stronger. A financial number is only FINANCIALLY_EVALUATED when the incumbent reproduced (or the response
    states the overlap check was not applicable and the number is capped accordingly)."""
    why = []
    if reproduction and reproduction["status"] == "RECONSTRUCTION_MISMATCH":
        return dict(outcome="RECONSTRUCTION_MISMATCH", reasons=[reproduction["reason"]], evidence_ceiling=reproduction["ceiling"])
    if response and response.get("experiment_status") == "COMPLETED" and (response.get("financial_metrics") or {}).get("net_vs_incumbent") is not None:
        ceiling = (reproduction or {}).get("ceiling", "UNVERIFIED_INCUMBENT")
        if reproduction is None or reproduction["status"] != "REPRODUCED":
            why.append((reproduction or {}).get("reason") or "no incumbent reproduction check was supplied")
        return dict(outcome="FINANCIALLY_EVALUATED", reasons=why, evidence_ceiling=ceiling, estimate="candle-bounded; not an execution result")
    if response and response.get("experiment_status") in ("REQUIRES_NEW_CAPABILITY", "UNAVAILABLE"):
        return dict(outcome="UNRESOLVED_EXECUTION", reasons=[(response.get("limitations") or ["the replay capability is not available"])[0]], evidence_ceiling="NONE")
    if response and response.get("experiment_status") not in (None, "COMPLETED"):
        return dict(outcome="INSUFFICIENT_MARKET_DATA", reasons=list(response.get("limitations") or ["the replay did not complete"]), evidence_ceiling="NONE")
    if screen:
        v = screen.get("verdict")
        if v == "NO_INCREMENTAL_BEHAVIOR":
            return dict(outcome="NO_DECISION_EFFECT", reasons=[screen["reason"]], evidence_ceiling="NONE")
        if v == "BEHAVIOR_CHANGED_DOWNSTREAM_UNEVALUATED":
            return dict(outcome="UNRESOLVED_EXECUTION", reasons=[screen["reason"]], evidence_ceiling="DIAGNOSTIC_ONLY")
        if v in ("BEHAVIOR_CHANGED_PARTIALLY_RESOLVED", "BEHAVIOR_CHANGED_FINANCIALLY_UNRESOLVED"):
            return dict(outcome="PARTIAL_EVIDENCE", reasons=[screen["reason"]], evidence_ceiling="DIAGNOSTIC_ONLY")
        if v == "BEHAVIOR_CHANGED_FINANCIALLY_RESOLVED":
            return dict(outcome="ACTION_CHANGED", reasons=[screen["reason"]], evidence_ceiling="DECISION_LEVEL_ESTIMATE")
    return dict(outcome="PARTIAL_EVIDENCE", reasons=["nothing conclusive was supplied"], evidence_ceiling="NONE")


def escalation_request(question, failure, screen, incumbent, challenger, assets, first_slot, last_slot, features=("RAW_MEMBERS",), params=None, candidate_id=None):
    """A CORRECTION experiment request for the existing executor, built only when the screen says the changed decisions need a full replay. The request is the existing contract's own
    (make_request), so its refusals (sealed holdout, leverage above 20x, future information) and its deduplication apply unchanged; nothing is run here."""
    if not screen or not screen.get("needs_full_replay"):
        return None
    return XP.make_request(question=question, failure=failure, incumbent=incumbent, challenger=challenger, assets=assets, first_slot=first_slot, last_slot=last_slot, features=list(features),
                           params=dict(params or {}, changes=screen["changes"]), candidate_id=candidate_id, origin="AUTONOMOUS_FAILURE_FOLLOW_UP")
