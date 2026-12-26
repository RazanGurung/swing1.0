"""Optional integrations with sibling engines (Market Regime Intelligence, Autonomous Model Rehabilitation, Trade Decision Attribution).
Each has a versioned read-only contract (see the adapter modules) and an explicit fallback: when a sibling has not published, the weighting
engine continues with independently available evidence and records the fallback. Nothing from a sibling is ever required, and nothing
is fabricated when it is absent. `consumed` states how the information is actually used."""
import configuration as C
from adapters import attribution, regime, rehabilitation

USE = dict(
    regime="Regime-conditioned weighting policies (labels known at decision time only)",
    rehabilitation="Context attached to member explanations; no weight is changed",
    attribution="Context attached to member explanations; no weight is changed")


def load_all(paths, now_ms):
    return dict(regime=regime.load(paths, now_ms), rehabilitation=rehabilitation.load(paths, now_ms), attribution=attribution.load(paths, now_ms))


def status(paths, now_ms, loaded=None):
    got = loaded or load_all(paths, now_ms)
    out = {}
    for key, name in (("regime", "Market Regime Intelligence"), ("rehabilitation", "Model Rehabilitation"), ("attribution", "Trade Decision Attribution")):
        h = got[key].health if key == "regime" else got[key]["health"]
        ok = h["status"] == "available"
        out[key] = dict(name=name, status=h["status"], detail=h["detail"], generated_at=h.get("generated_at"), schema_version=h.get("schema_version"),
                        contract=f"{key}-v1", consumed=ok, used_for=USE[key] if ok else "not used: " + h["status"].replace("_", " "))
    return out
