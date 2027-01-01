"""Every improvement goes to the engine that owns the behaviour it changes. An improvement with no receiver is recorded as an explicit blocker, never turned into some other parameter change."""

# category -> (destination engine, supported for Fusion paper activation by a real downstream receiver?, what the receiver is / what is missing)
ROUTES = {
    "MODEL_CALIBRATION": ("rehabilitation-lab", False, "owned by the ML / rehabilitation engines; their own promotion levels keep them shadow-only"),
    "ANALYTICAL_SIGNAL": ("analytical-evaluation", False, "owned by analytical research and validation"),
    "MODEL_WEIGHTING": ("weighting-lab", False, "weighting is shadow-only by database constraint; a Fusion-native candidate would be needed"),
    "REGIME_RELIABILITY": ("regime-lab", False, "regime intelligence is shadow-only; no Fusion parameter models it"),
    "MINIMUM_EDGE": ("fusion-lab", True, "Fusion policy parameter min_edge (bounded, validated challenger lifecycle)"),
    "TRANSACTION_COST": ("fusion-lab", True, "Fusion policy parameter hurdle_usd (bounded, validated challenger lifecycle)"),
    "UNCERTAINTY": ("fusion-lab", True, "Fusion policy parameters shrink_k and disagreement_penalty"),
    "RISK_AVERSION": ("fusion-lab", True, "Fusion policy parameters risk_aversion, liq_penalty"),
    "CAPITAL_ALLOCATION": ("fusion-lab", True, "Fusion policy parameters risk_budget_frac, portfolio_risk_frac, stop_sigma"),
    "ENTRY_TIMING": ("execution-lab", False, "no Fusion parameter changes entry timing; the execution engine is shadow-only"),
    "EXIT_TIMING": ("execution-lab", False, "exit policy is not a changeable Fusion parameter"),
    "LEVERAGE_SELECTION": ("leverage-lab", False, "Fusion chooses leverage from its own expected-value search; the 20x ceiling is fixed and no leverage rule is changeable"),
    "LIQUIDITY_EXECUTION": ("depth-paper-v1", False, "the depth challenger is an isolated Ubuntu experiment with no Fusion receiver"),
    "TRADE_REJECTION": ("decision-evaluation", True, "expressed through min_edge and hurdle_usd"),
    "ECONOMIC_CALIBRATION": ("economics-lab", False, "economics@1 parameters (calib_slope, calib_intercept, win_scale, loss_scale, cost_scale) need promotion protocol v2 and a bundle schema that may add them; the frozen v1 bundle refuses new rules"),
    "KNOWLEDGE": ("knowledge-lab", False, "knowledge integration keeps its own shadow lifecycle"),
}
# Fusion parameter -> category (what an accepted parameter change is routed as)
PARAMETER_CATEGORY = {"min_edge": "MINIMUM_EDGE", "hurdle_usd": "TRANSACTION_COST", "shrink_k": "UNCERTAINTY", "disagreement_penalty": "UNCERTAINTY", "risk_aversion": "RISK_AVERSION",
                      "liq_penalty": "RISK_AVERSION", "calib_slope": "ECONOMIC_CALIBRATION", "calib_intercept": "ECONOMIC_CALIBRATION", "win_scale": "ECONOMIC_CALIBRATION",
                      "loss_scale": "ECONOMIC_CALIBRATION", "cost_scale": "ECONOMIC_CALIBRATION", "risk_budget_frac": "CAPITAL_ALLOCATION", "portfolio_risk_frac": "CAPITAL_ALLOCATION", "stop_sigma": "CAPITAL_ALLOCATION"}


def route(category):
    if category not in ROUTES:
        return dict(category=category, destination=None, supported=False, blocker="UNSUPPORTED_CANDIDATE_TYPE", note="no engine owns this kind of improvement; it is recorded, not converted")
    dest, supported, note = ROUTES[category]
    return dict(category=category, destination=dest, supported=supported, blocker=None if supported else "NO_FUSION_RECEIVER", note=note)


def category_of(changes):
    cats = {PARAMETER_CATEGORY.get(k) for k in changes}
    cats.discard(None)
    if len(cats) == 1:
        return cats.pop()
    return None if not cats else "MULTI_CATEGORY"


def supported_types():
    return sorted(c for c, (_, ok, _) in ROUTES.items() if ok), sorted(c for c, (_, ok, _) in ROUTES.items() if not ok)
