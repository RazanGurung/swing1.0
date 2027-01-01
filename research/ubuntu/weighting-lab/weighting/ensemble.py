"""One shadow decision: eligibility -> policy scores -> constraints -> combined probability -> disagreement -> experimental action.
Pure and deterministic; the same inputs always give the same decision, which is what makes every weight reproducible."""
import math

import configuration as C
from weighting import constraints, policies


def eligibility(ctx):
    """Per-member status for this opportunity (spec section 9). Missing evidence is never confused with poor performance."""
    out = {}
    proto, slot, at = ctx["proto"], ctx["slot"], ctx["at"]
    for m, meta in C.MEMBERS.items():
        x = ctx["inputs"].get(m)
        if x is None:
            out[m] = (C.MISSING, "no forecast frozen for this slot")
        elif meta["category"] != C.DIRECTIONAL:
            out[m] = (C.INCOMPAT_T, f"{meta['category']} cannot be averaged into a directional probability")
        elif not (isinstance(x["p"], (int, float)) and 0 <= x["p"] <= 1 and math.isfinite(x["p"])):
            out[m] = (C.MISSING, "invalid probability")
        elif not (C.B * (slot + 1) <= x["issued"] <= at < C.B * (slot + 2)):
            out[m] = (C.STALE, "issued outside the freeze window before the target")
        else:
            n = sum(1 for h in ctx["history"] if h["inputs"][m]["v"] == x["v"])
            if n == 0:
                out[m] = (C.NEW_MODEL, "no settled evidence for this model version")
            elif n < proto["reliability"]["min_settled_for_estimate"]:
                out[m] = (C.LIMITED, f"{n} settled observations for this version")
            else:
                out[m] = (C.ELIGIBLE, f"{n} settled observations for this version")
    return out


PARTICIPATING = (C.ELIGIBLE, C.LIMITED, C.NEW_MODEL)


def disagreement(weights, probs, proto):
    if len(weights) < 3:
        return None, "INSUFFICIENT_MODELS"
    mean = sum(weights[m] * probs[m] for m in weights)
    sd = math.sqrt(sum(weights[m] * (probs[m] - mean) ** 2 for m in weights))
    t = proto["disagreement"]
    cls = ("STRONG_AGREEMENT" if sd < t["strong_agreement"] else "MODERATE_AGREEMENT" if sd < t["moderate_agreement"] else
           "MIXED" if sd < t["mixed"] else "HIGH_DISAGREEMENT" if sd < t["high"] else "EXTREME_DISAGREEMENT")
    return sd, cls


def label(p, family_p):
    """Central's own decision rule, reused unchanged so differences between policies come only from the weights."""
    action = "long" if p > .5 else "short"
    if len(family_p) == 2 and (list(family_p.values())[0] - .5) * (list(family_p.values())[1] - .5) <= 0:
        return action, "family disagreement"
    if .49 < p < .51:
        return action, "weak consensus"
    return action, None


def decide(policy_cfg, ctx):
    """policy_cfg = dict(kind, params). Returns the full shadow record (never raises on thin evidence; it abstains explicitly)."""
    proto = ctx["proto"]
    status = eligibility(ctx)
    eligible = [m for m, (s, _) in status.items() if s in PARTICIPATING]
    excluded = {m: dict(status=s, detail=d) for m, (s, d) in status.items() if s not in PARTICIPATING}
    base = dict(eligible=eligible, excluded=excluded, status={m: s for m, (s, _) in status.items()})
    if len(eligible) < 2:
        return dict(base, weights={}, p_original=None, p_combined=None, action="abstain", abstain_reason="INSUFFICIENT_ELIGIBLE_MODELS",
                    fallback="NO_COMPATIBLE_MODELS" if not eligible else "TOO_FEW_COMPATIBLE_MODELS", explanation={}, family_p={}, disagreement=None,
                    disagreement_class="INSUFFICIENT_MODELS", effective_models=None, concentration=None)
    pctx = dict(ctx, eligible=eligible)
    out = policies.KINDS[policy_cfg["kind"]](pctx, policy_cfg.get("params", {}))
    scores = out["scores"]
    # family structure: each present family carries half the influence unless the policy learns family weights itself
    present = [f for f in C.FAMILIES if any(C.MEMBERS[m]["family"] == f for m in eligible)]
    if out["family_halves"] and policy_cfg["kind"] != "central_replica":
        raw = {}
        for f in present:
            keys = [m for m in eligible if C.MEMBERS[m]["family"] == f]
            tot = sum(scores[k] for k in keys)
            for k in keys:
                raw[k] = scores[k] / tot / len(present)
        scores = raw
    elif policy_cfg["kind"] == "central_replica":
        raw = dict(scores)
    else:
        raw = dict(scores)
    proposed = constraints.normalize({k: raw[k] for k in eligible})
    intro = [m for m in eligible if out["counts"].get(m, 0) < proto["constraints"]["intro_min_settled"]]
    constrained = policy_cfg.get("constrained", policy_cfg["kind"] not in ("central_replica", "equal_member", "equal_family"))
    fallback = None
    policy_fallback = out.get("fallback")
    weights, flags, bad = constraints.apply(raw, eligible, intro, ctx.get("prev"), proto, constrained)
    if weights is None:
        fallback = bad
        weights, f2, _ = constraints.apply({m: 1.0 for m in eligible}, eligible, intro, None, proto, False)
        flags = flags + ["FALLBACK_EQUAL_MEMBER"]
    probs = {m: ctx["inputs"][m]["p"] for m in eligible}
    if fallback is None and "combine" in out:
        p = out["combine"](weights)          # probability-space policies (stacking) map the constrained weights to a calibrated forecast
    else:
        p = out["p_override"] if "p_override" in out and fallback is None else sum(weights[m] * probs[m] for m in eligible)
    fam_p = {}
    for f in present:
        keys = [m for m in eligible if C.MEMBERS[m]["family"] == f]
        fam_total = sum(weights[k] for k in keys)
        fam_p[f] = sum(weights[k] * probs[k] for k in keys) / fam_total if fam_total else None
    if "family_override" in out and fallback is None and len(present) == 2:
        fam_p = dict(out["family_override"])
    if not (0 <= p <= 1) or not math.isfinite(p):
        return dict(base, weights={}, p_original=None, p_combined=None, action="abstain", abstain_reason="NUMERICAL_FAILURE", fallback="NONFINITE_PROBABILITY",
                    explanation={}, family_p={}, disagreement=None, disagreement_class="INSUFFICIENT_MODELS", effective_models=None, concentration=None)
    sd, cls = disagreement(weights, probs, proto)
    action, reason = label(p, fam_p)
    if policy_cfg.get("abstain_on") and cls in policy_cfg["abstain_on"]:
        action, reason = "abstain", "HIGH_MODEL_DISAGREEMENT"
    elif reason:
        action_final = "abstain"
        reason_final = {"family disagreement": "FAMILY_DISAGREEMENT", "weak consensus": "WEAK_CONSENSUS"}[reason]
        action, reason = action_final, reason_final
    hhi = sum(v * v for v in weights.values())
    expl = {}
    for m in C.MEMBERS:
        if m in weights:
            expl[m] = dict(version=ctx["inputs"][m]["v"], status=status[m][0], previous_weight=(ctx.get("prev") or {}).get(m), proposed_weight=proposed.get(m) if proposed else None,
                           final_weight=weights[m], settled_observations=out["counts"].get(m), evidence=out["parts"].get(m) if isinstance(out["parts"], dict) else None,
                           adjustments=[f for f in flags] + (["INTRODUCTORY_LIMIT"] if m in intro and "INTRO_CAP" in flags else []))
    return dict(base, weights=weights, p_original=sum(weights[m] * probs[m] for m in eligible), p_combined=p, family_p=fam_p, disagreement=sd, disagreement_class=cls,
                effective_models=1 / hhi if hhi else None, concentration=hhi, action=action, abstain_reason=reason if action == "abstain" else None,
                fallback=fallback or policy_fallback, flags=flags, explanation=expl, policy_parts=out["parts"] if not isinstance(out["parts"], dict) or "components" in out["parts"] or "eta" in out["parts"] else {})
