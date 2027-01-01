"""Optional, read-only contract with the Autonomous Risk Intelligence engine (contract `risk-v1`).

Reads only the published snapshot integration/central-risk-shadow.json; never imports its code and never opens its database. A recommendation may be used for
an opportunity only if it concerns that opportunity (target_open matches) and was REGISTERED before this engine registered its own decision. Leverage is
re-validated here (0..20). The risk recommendation is a ceiling: execution intelligence may choose less exposure, never more."""
from adapters import contracts
from simulation.limits import LeverageError, check_leverage

NAME = "integration/central-risk-shadow.json"


def load(paths, now_ms, max_age_ms=2 * 3600 * 1000):
    data, health = contracts.read_snapshot(paths.risk_dir, NAME, now_ms, max_age_ms)
    if data is None:
        return {}, health
    out = {}
    for d in data.get("decisions", []):
        try:
            asset = d["asset"]
            lev = check_leverage(d["recommended_leverage"])
            out[(asset, d["target_open"])] = dict(decision=d["decision"], leverage=lev, margin_usd=float(d["recommended_margin_usd"]), registered_at=d["registered_at"],
                                                  policy_id=d.get("policy_id"), ref=f"risk:{d.get('policy_id')}:{d['target_open']}")
        except (KeyError, TypeError, ValueError, LeverageError):
            health = dict(health, status="invalid", detail="a recommendation was malformed or exceeded the leverage ceiling and was rejected")
            continue
    return out, health


def recommendation(recs, asset, start_iso, registered_iso_cutoff_ms, parse):
    r = recs.get((asset, start_iso))
    if r is None:
        return None
    t = parse(r["registered_at"])
    return r if t is not None and t <= registered_iso_cutoff_ms else None
