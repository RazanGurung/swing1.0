"""The scenario universe of one opportunity: NO TRADE plus every integer leverage 1..20 across dynamic margin alternatives, three sizing families and a secondary directional experiment.

Families (a scenario that two families both propose is registered once, with both family labels):
  FIXED_MARGIN    margin from the versioned grid, for every leverage                     (category A when the margin is the primary-compatible base margin, else B)
  FIXED_NOTIONAL  notional from the versioned list; margin = notional / leverage          (category B)
  EQUAL_RISK      a fixed fraction of reference equity at risk to a volatility stop;       (category C)  margin = risk / (leverage x stop fraction)
  DIRECTIONAL     the opposite direction at the directional margin, kept separate         (category D, relation OPPOSITE)
Direction is the one fixed at decision time (the fused/central probability); the future winning direction is never used. Alternatives that cannot be sized from decision-time
evidence are not invented: they are counted as skipped with the reason."""
import math

from configuration import MAX_LEVERAGE, check_leverage, digest, margin_grid


def stop_fraction(sigma_1h, g):
    """Estimated adverse move over the stop horizon at `stop_sigma` standard deviations, from decision-time volatility. None when volatility is unknown."""
    if sigma_1h is None or not math.isfinite(sigma_1h) or sigma_1h <= 0:
        return None
    return g["stop_sigma"] * sigma_1h * math.sqrt(g["stop_horizon_hours"])


def scenario_id(opportunity_id, side, leverage, margin):
    return "S-" + digest(dict(o=opportunity_id, s=side, l=leverage, m=round(margin, 2)), 28)


def build(opportunity_id, base_side, features, proto):
    """-> (list of scenario dicts, skipped dict). Pure and deterministic: same inputs, same universe."""
    g, acct = proto["grid"], proto["account"]
    ref = acct["reference_equity_usd"]
    maxlev = features.get("maximum")
    out, skipped = {}, {}

    def add(side, lev, margin, family, relation, category, risk=None):
        lev = check_leverage(lev)
        margin = round(float(margin), 2)
        if not g["min_margin_usd"] <= margin <= g["max_margin_usd"]:
            skipped[f"{family}:margin_out_of_bounds"] = skipped.get(f"{family}:margin_out_of_bounds", 0) + 1
            return
        key = (side, lev, margin)
        sid = scenario_id(opportunity_id, side, lev, margin)
        feasible, why = 1, None
        if maxlev is not None and lev > maxlev:
            feasible, why = 0, f"leverage {lev} exceeds the venue maximum {maxlev} for this asset at decision time"
        if key in out:
            e = out[key]
            if family not in e["families"]:
                e["families"].append(family)
            if risk is not None and e["risk_budget_usd"] is None:
                e["risk_budget_usd"] = risk
            if category < e["category"] and e["relation"] == relation:
                e["category"] = category
            return
        out[key] = dict(scenario_id=sid, side=side, relation=relation, leverage=lev, margin_usd=margin, notional_usd=round(margin * lev, 2), families=[family], category=category,
                        risk_budget_usd=risk, feasible=feasible, infeasible_reason=why)

    base_margin = acct["base_margin_usd"]
    for lev in g["leverages"]:
        for m in margin_grid(proto):
            add(base_side, lev, m, "FIXED_MARGIN", "ORIGINAL", "A" if abs(m - base_margin) < 1e-9 else "B")
    for n in g["fixed_notional_usd"]:
        for lev in g["leverages"]:
            add(base_side, lev, n / lev, "FIXED_NOTIONAL", "ORIGINAL", "B")
    sf = stop_fraction(features.get("sigma_1h"), g)
    if sf is None:
        skipped["EQUAL_RISK:volatility_unknown"] = len(g["equal_risk_pct_of_equity"]) * len(g["leverages"])
    else:
        for pct in g["equal_risk_pct_of_equity"]:
            risk = ref * pct
            for lev in g["leverages"]:
                add(base_side, lev, risk / (lev * sf), "EQUAL_RISK", "ORIGINAL", "C", risk=round(risk, 2))
    d = g["directional"]
    for m in d["margin_usd"]:
        for lev in d["leverages"]:
            add(-base_side, lev, m, "DIRECTIONAL", "OPPOSITE", "D")
    return sorted(out.values(), key=lambda s: (s["relation"], s["side"], s["leverage"], s["margin_usd"])), skipped


def cell_key(s):
    """The learning cell identity of a scenario for the original direction: grid cell, notional cell or equal-risk cell (a scenario may belong to several)."""
    keys = []
    if s["relation"] != "ORIGINAL":
        return keys
    for f in s["families"]:
        if f == "FIXED_MARGIN":
            keys.append(f"G:{s['leverage']}:{int(round(s['margin_usd']))}")
        elif f == "FIXED_NOTIONAL":
            keys.append(f"N:{int(round(s['notional_usd']))}:{s['leverage']}")
        elif f == "EQUAL_RISK":
            keys.append(f"R:{s['risk_budget_usd']:g}:{s['leverage']}")
    return keys
