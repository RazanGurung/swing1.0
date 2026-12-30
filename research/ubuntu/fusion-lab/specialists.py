"""Interchangeable specialists: the `specialist-report-v1` contract, a declarative registry and effective-member resolution.

Fusion's six members are a frozen protocol constant. This module never edits it. It resolves an *effective* member set from a registry, and when the registry is
absent or disabled that set is exactly the frozen list, so existing behaviour and hashes are unchanged.

A specialist is data, not code: an id, a version, a family and a lifecycle status. Nothing here imports, executes or evaluates specialist-supplied code.
Unavailable is never zero: a specialist with no valid report is excluded and the reason is recorded; it is never replaced by a neutral 0.5."""
import hashlib
import json
import math

from adapters import AVAILABLE, FUTURE, FUTURE_SKEW_MS, INVALID, MISSING, STALE

SCHEMA = "specialist-report-v1"
STATUSES = ("ACTIVE", "SHADOW", "DISABLED", "RETIRED")       # only ACTIVE specialists influence a decision
RECOMMENDATIONS = ("LONG", "SHORT", "NO_TRADE", "ABSTAIN")
CALIBRATION = ("CALIBRATED", "UNCALIBRATED", "UNKNOWN")
REQUIRED = ("schema", "specialist_id", "specialist_version", "specialist_type", "asset", "issued_at_ms", "available_at_ms", "target_time_ms", "horizon_bars",
            "recommendation", "direction_probability", "uncertainty", "confidence_calibration_status", "evidence_digest")
OPTIONAL = ("expected_return", "expected_downside", "market_context", "supporting_evidence", "contradictory_evidence", "invalidation_conditions",
            "historical_reliability", "data_quality", "limitations", "source_references", "model_selection")
SAME_FAMILY_RHO, CROSS_FAMILY_RHO = 0.5, 0.2                    # conservative priors for a pair the protocol does not declare


class RegistryError(ValueError):
    pass


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(obj):
    return hashlib.sha256(canonical(obj).encode()).hexdigest()


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


# ---- the report ----------------------------------------------------------------------------------------------------------------------------------------------------
def validate_report(rep, now_ms, max_age_ms, expect_asset=None, expect_target_ms=None):
    """Return (status, reason). status is one of the existing adapter statuses; AVAILABLE means the report may be used at decision time."""
    if not isinstance(rep, dict):
        return INVALID, "report is not an object"
    miss = [k for k in REQUIRED if k not in rep]
    if miss:
        return INVALID, "missing fields: " + ",".join(miss)
    if rep["schema"] != SCHEMA:
        return INVALID, f"unsupported schema {rep['schema']!r}"
    p = rep["direction_probability"]
    if not _num(p) or not 0.0 <= p <= 1.0:
        return INVALID, "direction_probability must be a finite number in [0,1]"
    u = rep["uncertainty"]
    if not _num(u) or not 0.0 <= u <= 1.0:
        return INVALID, "uncertainty must be a finite number in [0,1]"
    if rep["recommendation"] not in RECOMMENDATIONS:
        return INVALID, f"recommendation {rep['recommendation']!r} is not one of {RECOMMENDATIONS}"
    if rep["confidence_calibration_status"] not in CALIBRATION:
        return INVALID, "unknown confidence_calibration_status"
    for k in ("issued_at_ms", "available_at_ms", "target_time_ms", "horizon_bars"):
        if not isinstance(rep[k], int) or isinstance(rep[k], bool):
            return INVALID, f"{k} must be an integer"
    if rep["issued_at_ms"] > rep["available_at_ms"]:
        return INVALID, "issued after it became available"
    if rep["available_at_ms"] > now_ms + FUTURE_SKEW_MS:
        return FUTURE, "available_at is in the future: point-in-time violation"
    if rep["available_at_ms"] >= rep["target_time_ms"]:
        return FUTURE, "report was not available before the target period opened"
    if expect_asset is not None and rep["asset"] != expect_asset:
        return INVALID, f"report is for {rep['asset']}, expected {expect_asset}"
    if expect_target_ms is not None and rep["target_time_ms"] != expect_target_ms:
        return INVALID, "report is for a different target period"
    if now_ms - rep["available_at_ms"] > max_age_ms:
        return STALE, "report is older than the allowed age"
    for k in ("expected_return", "expected_downside"):
        if k in rep and rep[k] is not None and not _num(rep[k]):
            return INVALID, f"{k} must be a finite number when present"
    return AVAILABLE, ""


def from_member_forecast(member, p, asset, issued_ms, target_ms, version="legacy", stype="DIRECTIONAL_MODEL", horizon_bars=2, selection=None):
    """Wrap one of the six existing member forecasts as a report, so current specialists and new ones use one contract. Nothing is inferred beyond the probability."""
    rep = dict(schema=SCHEMA, specialist_id=member, specialist_version=version, specialist_type=stype, asset=asset, issued_at_ms=issued_ms, available_at_ms=issued_ms,
               target_time_ms=target_ms, horizon_bars=horizon_bars, recommendation="LONG" if p > 0.5 else "SHORT" if p < 0.5 else "ABSTAIN", direction_probability=p,
               uncertainty=1.0 - 2.0 * abs(p - 0.5), confidence_calibration_status="UNKNOWN",
               limitations=["adapted from an existing member forecast; no independent uncertainty estimate"])
    if selection:
        rep["model_selection"] = selection
    rep["evidence_digest"] = digest({k: v for k, v in rep.items()})
    return rep


# ---- the registry --------------------------------------------------------------------------------------------------------------------------------------------------
def frozen_registry(proto):
    """The registry that reproduces the frozen protocol exactly."""
    d = proto["decision"]
    fam_of = {m: f for f, ms in d["families"].items() for m in ms}
    return dict(schema="specialist-registry-v1", enabled=False,
                specialists={m: dict(version="frozen", type="DIRECTIONAL_MODEL", family=fam_of[m], status="ACTIVE") for m in d["model_members"]})


def check_registry(reg, proto):
    """Raise RegistryError for anything that could silently change a decision. Never normalises or guesses."""
    if not isinstance(reg, dict) or reg.get("schema") != "specialist-registry-v1":
        raise RegistryError("unsupported registry schema")
    sp = reg.get("specialists")
    if not isinstance(sp, dict) or not sp:
        raise RegistryError("registry has no specialists")
    fams = proto["decision"]["families"]
    for sid, e in sp.items():
        if not isinstance(sid, str) or not sid or "|" in sid:
            raise RegistryError(f"invalid specialist id {sid!r}")
        if e.get("status") not in STATUSES:
            raise RegistryError(f"{sid}: status must be one of {STATUSES}")
        if e.get("family") not in fams:
            raise RegistryError(f"{sid}: family must be one of {tuple(fams)} (the disagreement stage is defined over these)")
        if not isinstance(e.get("version"), str) or not e["version"]:
            raise RegistryError(f"{sid}: version is required")
    if not any(e["status"] == "ACTIVE" for e in sp.values()):
        raise RegistryError("no ACTIVE specialist")
    return True


def effective(proto, reg=None):
    """(members, families, prior_correlation, info). With no registry or `enabled` false this is exactly the frozen protocol."""
    d = proto["decision"]
    if reg is None or not reg.get("enabled"):
        return list(d["model_members"]), {f: list(ms) for f, ms in d["families"].items()}, {}, None
    check_registry(reg, proto)
    sp = reg["specialists"]
    frozen = [m for m in d["model_members"] if m in sp and sp[m]["status"] == "ACTIVE"]
    added = sorted(m for m, e in sp.items() if e["status"] == "ACTIVE" and m not in d["model_members"])
    members = frozen + added
    families = {f: [m for m in members if sp[m]["family"] == f] for f in d["families"]}
    prior = {}
    for i, a in enumerate(members):
        for b in members[i + 1:]:
            k = "|".join(sorted((a, b)))
            if k not in d["prior_correlation"] and (a not in d["model_members"] or b not in d["model_members"]):   # frozen pairs keep exactly the protocol's behaviour
                prior[k] = SAME_FAMILY_RHO if sp[a]["family"] == sp[b]["family"] else CROSS_FAMILY_RHO
    info = dict(digest=digest({m: [sp[m]["version"], sp[m]["family"], sp[m]["status"]] for m in sorted(sp)}), members=members,
                shadow=sorted(m for m, e in sp.items() if e["status"] == "SHADOW"), disabled=sorted(m for m, e in sp.items() if e["status"] in ("DISABLED", "RETIRED")))
    return members, families, prior, info


def resolve(proto, reg, reports, asset, target_ms, now_ms, max_age_ms):
    """Decision-time resolution. `reports` maps specialist id -> report (or None). Returns (ctx_patch, forecasts, unavailable).
    Active specialists without a valid report are excluded and listed with the reason; nothing is substituted for them. SHADOW specialists are validated and
    returned separately so they can be scored without influencing the decision."""
    members, families, prior, info = effective(proto, reg)
    forecasts, unavailable, shadow = {}, {}, {}
    for m in members:
        st, why = validate_report((reports or {}).get(m), now_ms, max_age_ms, asset, target_ms)
        if st == AVAILABLE:
            forecasts[m] = reports[m]["direction_probability"]
        else:
            unavailable[m] = dict(status=st if (reports or {}).get(m) is not None else MISSING, reason=why or "no report")
    if info:
        for m in info["shadow"]:
            st, why = validate_report((reports or {}).get(m), now_ms, max_age_ms, asset, target_ms)
            shadow[m] = reports[m]["direction_probability"] if st == AVAILABLE else None
    live = [m for m in members if m in forecasts]
    if not info:
        patch = {}
    else:
        patch = dict(effective_members=live, effective_families={f: [m for m in ms if m in forecasts] for f, ms in families.items()}, effective_prior_correlation=prior,
                     specialist_registry=dict(info, unavailable=unavailable, shadow_forecasts=shadow))
    return patch, forecasts, unavailable
