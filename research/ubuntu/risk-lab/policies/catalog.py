"""The registered risk policies. A policy is only a name plus a frozen config; the shared pipeline in decide.py does the work.

The twelve portfolios requested in the research brief, in that order, plus bounded autonomous challengers. Policies that depend on an engine that is not
connected (regime labels, Dynamic Model Weighting) are not registered until their snapshot exists, so they cannot quietly behave like another policy."""
from configuration import dump, sha

BASE = [
    # (name, kind, role, config, requires)
    ("central_incumbent", "central_incumbent", "incumbent", {}, None),
    ("fixed_1x", "fixed_1x", "benchmark", {"margin_usd": 500}, None),
    ("fixed_margin", "fixed_margin", "benchmark", {"margin_usd": 500}, "central_code"),
    ("existing_adaptive", "existing_adaptive", "benchmark", {"margin_usd": 500}, "central_code"),
    ("adaptive_leverage", "adaptive", "challenger", {"objective": "lower_bound", "margin": {"rule": "fixed", "usd": 500}, "overlays": []}, None),
    ("adaptive_margin", "adaptive", "challenger", {"objective": "lower_bound", "margin": {"rule": "equity_fraction", "fraction": 0.05}, "overlays": []}, None),
    ("volatility_adjusted", "adaptive", "challenger", {"objective": "lower_bound", "margin": {"rule": "volatility_scaled", "usd": 500}, "overlays": []}, None),
    ("regime_adjusted", "adaptive", "challenger", {"objective": "lower_bound", "margin": {"rule": "fixed", "usd": 500}, "overlays": ["regime"]}, "regime"),
    ("drawdown_protected", "adaptive", "challenger", {"objective": "lower_bound", "margin": {"rule": "fixed", "usd": 500}, "overlays": ["drawdown"]}, None),
    ("capital_optimized", "adaptive", "challenger", {"objective": "lower_bound", "margin": {"rule": "fixed", "usd": 500}, "overlays": ["joint"]}, None),
    ("conservative_growth", "adaptive", "challenger", {"objective": "growth", "margin": {"rule": "kelly"}, "overlays": ["drawdown"]}, None),
    ("hybrid_risk", "adaptive", "challenger", {"objective": "lower_bound", "margin": {"rule": "risk_budget"}, "overlays": ["drawdown", "joint"]}, None),
    ("weighting_aware", "adaptive", "challenger", {"objective": "lower_bound", "margin": {"rule": "fixed", "usd": 500}, "overlays": ["weighting"]}, "weighting"),
]
VERSION = 1
OBJECTIVES = ("net_pnl", "growth", "downside", "lower_bound", "robust")
MARGIN_GRID = ({"rule": "fixed", "usd": 500}, {"rule": "equity_fraction", "fraction": 0.03}, {"rule": "equity_fraction", "fraction": 0.05}, {"rule": "risk_budget"})
OVERLAY_GRID = ([], ["drawdown"], ["joint"], ["drawdown", "joint"])


def policy_id(name, version=VERSION):
    return f"{name}@{version}"


def chash(kind, config):
    return sha(dump({"kind": kind, "config": config}).encode())


def initial(available):
    """available: set of dependency names that are connected (e.g. {'central_code', 'regime', 'weighting'}). Returns policy dicts."""
    out = []
    for name, kind, role, config, requires in BASE:
        if requires and requires not in available:
            continue
        out.append(dict(policy_id=policy_id(name), name=name, kind=kind, role=role, config=config, requires=requires, config_hash=chash(kind, config), parent=None))
    return out


def generate(known_hashes, rejected_hashes, limit, parent="adaptive_leverage@1"):
    """Up to `limit` new, never-tried, never-rejected challengers from a bounded grid (objective x margin rule x overlays). Deterministic order; no random search."""
    out = []
    for obj in OBJECTIVES:
        for margin in MARGIN_GRID:
            for overlays in OVERLAY_GRID:
                config = {"objective": obj, "margin": dict(margin), "overlays": list(overlays)}
                h = chash("adaptive", config)
                if h in known_hashes or h in rejected_hashes:
                    continue
                name = f"auto_{obj}_{margin['rule']}{('_' + str(margin['fraction'])) if 'fraction' in margin else ''}_{'-'.join(overlays) or 'none'}"
                out.append(dict(policy_id=policy_id(name), name=name, kind="adaptive", role="challenger", config=config, requires=None, config_hash=h, parent=parent,
                                hypothesis=f"Does the {obj} objective with {margin['rule']} margin and overlays {overlays or 'none'} improve net result on matched opportunities over {parent}?"))
                if len(out) >= limit:
                    return out
    return out
