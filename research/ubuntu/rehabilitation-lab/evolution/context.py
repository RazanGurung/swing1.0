"""Market-context records that never invent a regime.

A context is built only from what the diagnosis recorded at diagnosis time (an immutable row) plus, optionally, the Market Regime
Intelligence label that was already published for the opportunity time. Unknown stays unknown. Two contexts expressed in different
vocabularies are NOT_COMPARABLE: the local percentile tags and the MRI regimes describe different things, so there is no mapping."""
import json

LOCAL = "rehab-local-v1"
MRI = "mri-v1"
MRI_DIMENSIONS = ("mri_regime", "mri_transition")
UNKNOWN = "UNKNOWN"
MARKET_WIDE = "MARKET_WIDE"

SAME, CHANGED, NOT_COMPARABLE = "SAME", "CHANGED", "NOT_COMPARABLE"


def vocabulary(dimension):
    return MRI if dimension in MRI_DIMENSIONS else LOCAL


def from_diagnosis(diag, classification_version, mri_at_creation=None):
    """diag: dict with code, affected_regime, measured (dict), diagnosis_id. mri_at_creation: optional {'mri_regime':..} label that was
    already published when the candidate was created (never a later label)."""
    measured = diag.get("measured") or {}
    dim, value = measured.get("dimension"), diag.get("affected_regime")
    conditioned = bool(value)
    known = bool(conditioned and dim and value != UNKNOWN)
    if not conditioned:
        scope, at_decision = MARKET_WIDE, MARKET_WIDE
    elif known:
        scope, at_decision = "CONDITIONED", value
    else:
        scope, at_decision = "CONDITIONED", UNKNOWN
    ctx = dict(scope=scope, original_condition=dict(dimension=dim, value=value, code=diag.get("code"), diagnosis_id=diag.get("diagnosis_id")),
               regime_at_decision=at_decision, dimension=dim if known else None, vocabulary=vocabulary(dim) if known else None,
               classification_version=classification_version or (vocabulary(dim) if known else None), evidence_available=known or scope == MARKET_WIDE, confidence=None,
               source="diagnosis:" + str(diag.get("diagnosis_id")))
    if mri_at_creation and mri_at_creation.get("mri_regime") not in (None, UNKNOWN):
        ctx["mri_at_creation"] = dict(label=mri_at_creation["mri_regime"], vocabulary=MRI, note="label already published when the candidate was created")
    return ctx


def key(ctx):
    """Stable identity of the context. Unknown or market-wide contexts get fixed keys so they never look like a regime change."""
    if not ctx:
        return UNKNOWN
    if ctx.get("scope") == MARKET_WIDE:
        return MARKET_WIDE
    if not ctx.get("dimension") or ctx.get("regime_at_decision") in (None, UNKNOWN):
        return UNKNOWN
    return f"{ctx['vocabulary']}|{ctx['dimension']}:{ctx['regime_at_decision']}"


def compare(previous, current):
    """SAME / CHANGED only when both sides are known and expressed in one vocabulary; otherwise NOT_COMPARABLE with the reason."""
    a, b = key(previous), key(current)
    if UNKNOWN in (a, b):
        return dict(status=NOT_COMPARABLE, detail="a regime was not recorded, so a change cannot be established")
    if MARKET_WIDE in (a, b):
        return dict(status=SAME if a == b else NOT_COMPARABLE,
                    detail="market-wide diagnosis" if a == b else "one diagnosis is market-wide and the other is regime-conditioned")
    if (previous.get("vocabulary") or "") != (current.get("vocabulary") or ""):
        return dict(status=NOT_COMPARABLE, detail="the two contexts use different regime vocabularies; there is no justified mapping")
    return dict(status=SAME if a == b else CHANGED, detail=f"{a} -> {b}")


def dumps(ctx):
    return json.dumps(ctx, sort_keys=True, separators=(",", ":"))


def loads(raw):
    try:
        return json.loads(raw) if raw else None
    except (TypeError, ValueError):
        return None
