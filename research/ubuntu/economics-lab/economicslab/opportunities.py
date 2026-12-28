"""One underlying market opportunity is ONE statistical observation, however many leverages, margins, directions or sizing policies were simulated for it. Pure.

Identity: asset + venue + market type + forecast slot (the 4h bar open the forecast targets) + horizon + protocol. Portfolio, model version and policy are ATTRIBUTES of the opportunity, not part
of its identity, so Central, Fusion's portfolios, the leverage lab and the replay engine all refer to the same object."""
import hashlib

STATES = ("OBSERVED", "TRADED", "ABSTAINED", "INSUFFICIENT_EVIDENCE", "INFRASTRUCTURE_LIMITATION", "MISSED_ELIGIBILITY_WINDOW", "NO_QUOTE", "EXECUTION_FAILURE", "UNRESOLVED")


def opportunity_id(asset, slot, horizon_bars=2, venue="HYPERLIQUID", market_type="PERPETUAL", protocol="fusion-v1"):
    raw = "|".join(str(x) for x in (asset, venue, market_type, slot, horizon_bars, protocol))
    return "OPP-" + hashlib.sha256(raw.encode()).hexdigest()[:16]


def classify_state(decision):
    """Separate an intentional abstention from an infrastructure failure. `decision` is a Fusion-style record: action, no_trade_reason, provenance."""
    a, why = decision.get("action"), (decision.get("no_trade_reason") or "")
    if a == "TRADE":
        return "TRADED"
    if why in ("INSUFFICIENT_MARKET_EVIDENCE", "INSUFFICIENT_EVIDENCE"):
        return "INSUFFICIENT_EVIDENCE"
    if why in ("INPUT_UNAVAILABLE", "SOURCE_UNAVAILABLE", "ENGINE_SHUTDOWN"):
        return "INFRASTRUCTURE_LIMITATION"
    if why in ("MISSED_ELIGIBILITY_WINDOW", "LATE"):
        return "MISSED_ELIGIBILITY_WINDOW"
    if why in ("NO_QUOTE",):
        return "NO_QUOTE"
    if a == "NO_TRADE":
        return "ABSTAINED"
    return "UNRESOLVED"


def provenance_class(decision):
    """Never retroactively promote an unobserved decision to prospective: only a decision registered at decision time as PROSPECTIVE_SHADOW is prospective."""
    return "PROSPECTIVE_SHADOW" if decision.get("provenance") == "PROSPECTIVE_SHADOW" and decision.get("registered_ms", 0) <= decision.get("decision_cutoff_ms", float("inf")) else "HISTORICAL_RECONSTRUCTION"


def independent_accounting(scenarios):
    """`scenarios`: dicts with `opportunity` (id) and `complete` (bool). Returns the count a statistic may use. 2,458 recovered scenarios from 7 opportunities are 7 observations (4 complete)."""
    by = {}
    for s in scenarios:
        o = by.setdefault(s["opportunity"], dict(scenarios=0, complete=False))
        o["scenarios"] += 1
        o["complete"] = o["complete"] or bool(s.get("complete"))
    return dict(scenarios=len(scenarios), independent=len(by), independent_complete=sum(1 for v in by.values() if v["complete"]), independent_incomplete=sum(1 for v in by.values() if not v["complete"]), ids=sorted(by))
