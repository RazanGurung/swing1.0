"""The approved weighting-policy catalog. Policies are instantiated from the frozen grids in the protocol; the engine cannot invent a new
algorithm, run generated code or alter a policy once registered. Success criteria are frozen into each hypothesis at creation."""
import configuration as C
from stats import digest


def pid(kind, suffix=""):
    return f"{kind}{'_' + suffix if suffix else ''}@1"


def catalog(proto):
    g = proto["grids"]
    items = [
        dict(id=pid("central_replica"), kind="central_replica", params={}, role="incumbent", constrained=False,
             question="Can the incumbent weighting be reproduced exactly from its recorded inputs and history?"),
        dict(id=pid("equal_member"), kind="equal_member", params={}, role="benchmark", constrained=False,
             question="Does any evidence-based policy beat giving every compatible model the same weight?"),
        dict(id=pid("equal_family"), kind="equal_family", params={}, role="benchmark", constrained=False,
             question="Does any evidence-based policy beat equal weights within each model family?"),
    ]
    q = {
        "long_term": "Does weighting by longer same-version performance improve the combined forecast over the incumbent's 120-decision window?",
        "recency": "Does down-weighting older evidence improve adaptation, or does it chase short-term noise?",
        "reliability": "Does discounting poorly calibrated models improve the combined forecast?",
        "diversity": "Does reducing the influence of near-duplicate model variants improve the combined forecast?",
        "online_hedge": "Does a bounded online expert-aggregation rule improve the combined forecast?",
        "hybrid": "Does a bounded blend of long-term, recent and diversity-adjusted evidence improve the combined forecast?",
    }
    for n0 in g["long_term_prior_n"]:
        items.append(dict(id=pid("long_term", f"n{n0}"), kind="long_term", params={"prior_n": n0}, role="challenger", question=q["long_term"]))
    for h in g["recency_half_life_slots"]:
        items.append(dict(id=pid("recency", f"h{h}"), kind="recency", params={"half_life_slots": h}, role="challenger", question=q["recency"]))
    items.append(dict(id=pid("reliability", "n32"), kind="reliability", params={"prior_n": 32}, role="challenger", question=q["reliability"]))
    for s in g["diversity_strength"]:
        items.append(dict(id=pid("diversity", f"s{s}"), kind="diversity", params={"strength": s, "prior_n": 32}, role="challenger", question=q["diversity"]))
    for e in g["hedge_eta"]:
        items.append(dict(id=pid("online_hedge", f"e{e}"), kind="online_hedge", params={"eta": e}, role="challenger", question=q["online_hedge"]))
    for b in g["hybrid_blend"]:
        items.append(dict(id=pid("hybrid", f"b{b}"), kind="hybrid", params={"blend": b}, role="challenger", question=q["hybrid"]))
        items.append(dict(id=pid("hybrid_gate", f"b{b}"), kind="hybrid", params={"blend": b}, role="challenger", abstain_on=["HIGH_DISAGREEMENT", "EXTREME_DISAGREEMENT"],
                          question="Does abstaining under high model disagreement improve decision quality without gutting coverage?"))
    ext, _ = C.load_extensions()
    for lam in ext["stacking"]["ridge_lambda"]:
        items.append(dict(id=pid("stacking", f"l{lam}"), kind="stacking", params={"ridge_lambda": lam}, role="challenger", extension=True,
                          question="Does a regularized, non-negative probability stacker fitted on strictly earlier settled outcomes improve the combined forecast?"))
    for n0 in (32, ext["regime"]["prior_n"]):
        items.append(dict(id=pid("regime_conditioned", f"n{n0}"), kind="regime_conditioned", params={"prior_n": n0}, role="challenger", extension=True, requires="regime",
                          question="Does weighting models by their skill within the regime known at decision time improve the combined forecast over regime-free weighting?"))
    for it in items:
        it.setdefault("constrained", it["kind"] not in ("central_replica", "equal_member", "equal_family"))
        it.setdefault("extension", False)
        it["config"] = dict(kind=it["kind"], params=it["params"], constrained=it["constrained"], abstain_on=it.get("abstain_on"), protocol=proto["version"])
        it["config_hash"] = digest(it["config"])
    return items


def hypothesis_for(item, proto):
    r = proto["review"]
    crit = dict(primary="paired Brier gain versus the incumbent", margin=r["margin"], alpha=r["alpha"], correction=r["correction"], min_blocks=r["min_blocks"],
                min_labels_per_block=r["min_labels_per_block"], protected=dict(coverage=r["min_coverage_vs_incumbent"], ece=r["max_ece_worsening"], logloss=r["max_logloss_worsening"]),
                must_not_lose_to="equal_family@1 (point estimate)")
    return dict(hypothesis_id="W-" + digest([item["id"], crit])[:12], policy_id=item["id"], question=item["question"], primary_metric="paired_brier_gain_vs_incumbent",
                secondary_metrics=["paired_logloss_gain", "ece_change", "coverage_ratio", "weight_turnover", "effective_models"], criteria=crit,
                criteria_digest=digest(crit), required_blocks=r["min_blocks"])
