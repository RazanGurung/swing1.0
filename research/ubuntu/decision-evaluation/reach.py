"""Reachability screen: can a proposed parameter change influence the condition that actually stopped the decisions it is meant to fix?

Fusion's pipeline order (fusion-lab/pipeline.py: FORECAST_FUSION -> DISAGREEMENT_AND_UNCERTAINTY -> EXPECTED_VALUE -> ... -> LEVERAGE_SELECTION) fixes which parameter acts where. A change that
only acts after a blocking condition has already decided the outcome cannot change that outcome, however often it is proposed. This is a CAUSAL-ORDER screen over the recorded blocking
conditions; it never claims that a reachable change would help, and it never claims that an unreachable condition is wrong. A correctly rejected opportunity is a valid result.

The map is versioned here (not in the frozen evaluation protocol, whose hash must not change) and is cross-checked against Fusion's own decision-path analysis by the consumer: a proposal
this screen lets through can still be rejected there as ineffective, and that rejection is remembered (lineage.rejected_directions)."""
import json

VERSION = "de-reach-v1"

# parameter -> blocking conditions it can influence (a condition absent from a parameter's set is NOT reachable by it)
REACH = {
    "min_edge": {"EDGE_BELOW_MINIMUM"},
    "shrink_k": {"EDGE_BELOW_MINIMUM", "NEGATIVE_EXPECTED_VALUE", "EXCESSIVE_SHRINKAGE"},          # moves the adjusted probability, hence the edge and the expected value
    "disagreement_penalty": {"EDGE_BELOW_MINIMUM", "NEGATIVE_EXPECTED_VALUE", "MODEL_DISAGREEMENT"},
    "hurdle_usd": {"SCORE_BELOW_HURDLE"},                                                         # acts on the leverage score, AFTER the expected-value stage
    "liq_penalty": {"RISK_BUDGET", "SCORE_BELOW_HURDLE"},
    "risk_aversion": {"RISK_BUDGET", "SCORE_BELOW_HURDLE"},
    "risk_budget_frac": {"RISK_BUDGET"},
    "portfolio_risk_frac": {"RISK_BUDGET"},
    "stop_sigma": set(),                                                                           # an exit parameter: it cannot change an entry decision
}


def _blocking(eng, review_id):
    """{condition: detail} for the blocking conditions recorded for one review. The expected-value condition is split so that a non-positive recorded expectation is distinguishable from
    a score-hurdle stop that the protocol maps to the same condition name."""
    out = {}
    for r in eng.db.execute("SELECT condition,detail FROM abstention_conditions WHERE review_id=? AND blocking=1", (review_id,)):
        try:
            d = json.loads(r["detail"]) if r["detail"] else {}
        except ValueError:
            d = {}
        name = r["condition"]
        if name == "NEGATIVE_EXPECTED_VALUE" and d.get("source_reason") == "SCORE_BELOW_HURDLE" and "ev_unit" not in d:
            name = "SCORE_BELOW_HURDLE"
        out[name] = d
    return out


def screen(eng, pattern_id, parameter, min_members=5):
    """How many of the pattern's recorded abstentions could `parameter` influence at all?
    Returns dict(verdict, members, reachable, blockers). verdict: REACHABLE | UNREACHABLE | UNSCREENED (no abstention conditions to judge: a trade pattern, or too few members)."""
    reach = REACH.get(parameter)
    ids = [r[0] for r in eng.db.execute("SELECT review_id FROM pattern_members WHERE pattern_id=? ORDER BY review_id", (pattern_id,))]
    if not ids:
        # a conservatism or threshold signal is about an engine's abstentions as a whole, not about listed members: judge it against that engine's own recorded abstentions
        # (Fusion's only: a Fusion parameter says nothing about another engine's decisions, so those stay UNSCREENED)
        p = eng.db.execute("SELECT kind,engine FROM patterns WHERE pattern_id=?", (pattern_id,)).fetchone()
        if p and p["kind"] in ("CONSERVATISM", "THRESHOLD") and str(p["engine"]).upper() == "FUSION":
            ids = [r[0] for r in eng.db.execute("SELECT review_id FROM decision_reviews WHERE source_engine='FUSION' AND action='NO_TRADE' ORDER BY review_id")]
    counts, n, ok = {}, 0, 0
    for rid in ids:
        b = _blocking(eng, rid)
        if not b:
            continue
        n += 1
        for name in b:
            counts[name] = counts.get(name, 0) + 1
        if reach is not None and set(b) <= reach:
            ok += 1
    if reach is None or n < min_members:
        return dict(verdict="UNSCREENED", version=VERSION, members=n, reachable=ok, blockers=counts, parameter=parameter, reason="unknown parameter" if reach is None else "too few recorded abstentions")
    return dict(verdict="REACHABLE" if ok else "UNREACHABLE", version=VERSION, members=n, reachable=ok, blockers=counts, parameter=parameter)


# competing explanations to investigate when no threshold can reach the blocker. These are research questions, not conclusions: none is assumed to be wrong.
EXPECTED_VALUE_EXPLANATIONS = (
    "the estimated movement magnitude is too small for these conditions",
    "the probability is miscalibrated in this context",
    "the cost estimate (spread, funding, slippage) is too large",
    "the payoff is asymmetric (average loss larger than average win), which a symmetric expected value ignores",
    "the forecasts are unreliable here and the abstention is correct",
    "the abstentions were correct and the later profit was a favourable outcome",
)
