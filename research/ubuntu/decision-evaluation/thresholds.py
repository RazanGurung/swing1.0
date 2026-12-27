"""Threshold intelligence: how would the whole eligible opportunity set have fared under alternative acceptance rules?

The replay uses EVERY eligible decision that reached the expected-value stage, executed or rejected, never only the trades. A candidate rule is the same rule the pipeline applies
(edge >= minimum edge AND expected value after costs > 0), evaluated on the stored stage data with a candidate minimum edge and cost scale. Lowering the minimum edge therefore cannot
convert a negative-expected-value rejection into a trade. Every accepted opportunity is valued at the SAME predeclared comparable alternative (the leverage engine's original-direction
1x scenario), so candidates differ only in WHICH opportunities they take, never in leverage or sizing, and no PnL is ever rescaled. Downstream stages (risk, capital, leverage choice)
are taken from the incumbent's own decision where it reached them; where it did not, that is counted and reported as an assumption."""
import json

import database as D
import skill
import sources as S
from configuration import canonical, digest

WEEK = 7 * 24 * 3600 * 1000


def candidate_name(me, cs):
    return f"edge{me:g}_cost{cs:g}"


def eligible_rows(eng):
    return [dict(r) for r in eng.db.execute("""
        SELECT r.review_id,r.source_decision_id,r.asset,r.slot,r.target_ms,r.action,r.side,e.alt_net_usd,e.alt_outcome,e.evidence_provenance,e.financial_outcome,e.alt_name
        FROM decision_reviews r JOIN decision_evaluations e ON e.review_id=r.review_id
        JOIN (SELECT review_id, max(rev) m FROM decision_evaluations GROUP BY review_id) x ON x.review_id=e.review_id AND x.m=e.rev
        WHERE r.source_engine='FUSION' AND r.portfolio_id='fusion-primary' ORDER BY r.target_ms, r.asset""")]


def replay_accept(stage, min_edge, cost_scale):
    """The pipeline's own acceptance rule on stored data. Returns (accepted_by_rule, info)."""
    ev = stage["ev"] or {}
    d = ev.get("data") or {}
    if ev.get("status") != "OK" or "p_adjusted" not in d or d.get("ev_unit") is None or d.get("cost") is None:
        return None, "STAGE_NOT_REACHED"
    edge = abs(d["p_adjusted"] - 0.5)
    ev_c = (d["ev_unit"] + d["cost"]) - d["cost"] * cost_scale
    return (edge >= min_edge and ev_c > 0), dict(edge=edge, ev_c=ev_c)


def run(eng, now):
    proto = eng.proto
    th = proto["thresholds"]
    rows = eligible_rows(eng)
    if not rows:
        return dict(candidates=0, note="no evaluated decisions yet")
    try:
        stages = S.fusion_stage_data(eng.paths.fusion_db, [r["source_decision_id"] for r in rows])
    except S.Unavailable as e:
        D.incident(eng.db, now, "source_unavailable", "fusion", str(e))
        return dict(candidates=0, error=str(e))
    inc = th["incumbent"]
    pts = []
    skipped = dict(stage_not_reached=0, alternative_unavailable=0)
    for r in rows:
        st = stages.get(r["source_decision_id"])
        if not st:
            skipped["stage_not_reached"] += 1
            continue
        acc, info = replay_accept(st, inc["min_edge"], inc["cost_scale"])
        if acc is None:
            skipped["stage_not_reached"] += 1       # rejected before the expected-value rule applies (data, knowledge, model availability): unchanged by any threshold
            continue
        if r["alt_net_usd"] is None or r["alt_outcome"] not in ("MISSED_PROFIT", "AVOIDED_LOSS", "FINANCIALLY_NEUTRAL"):
            if r["action"] == "TRADE" and r["alt_net_usd"] is None:
                skipped["alternative_unavailable"] += 1
            else:
                skipped["alternative_unavailable"] += 1
            continue
        pts.append(dict(r, stage=st, downstream="RECORDED" if r["action"] == "TRADE" or (st["reason"] not in ("EDGE_DOES_NOT_COVER_COSTS", "EDGE_BELOW_MINIMUM")) else "ASSUMED"))
    results = []
    base_vals = []
    for p in pts:
        acc, _ = replay_accept(p["stage"], inc["min_edge"], inc["cost_scale"])
        # the incumbent's own recorded action decides whether downstream stages passed
        base_vals.append(p["alt_net_usd"] if (acc and (p["action"] == "TRADE" or p["downstream"] == "ASSUMED")) else 0.0)
    for me in th["min_edge_grid"]:
        for cs in th["cost_scale_grid"]:
            name = candidate_name(me, cs)
            vals, trades, flips_blocked_by_ev, assumed = [], 0, 0, 0
            for p, b in zip(pts, base_vals):
                acc, info = replay_accept(p["stage"], me, cs)
                took = bool(acc and (p["action"] == "TRADE" or p["downstream"] == "ASSUMED"))
                if acc and p["action"] != "TRADE" and p["downstream"] == "ASSUMED":
                    assumed += 1
                if p["downstream"] == "ASSUMED" and not acc and info != "STAGE_NOT_REACHED" and info["ev_c"] <= 0 and info["edge"] >= me:
                    flips_blocked_by_ev += 1
                vals.append(p["alt_net_usd"] if took else 0.0)
                trades += took
            diffs = [v - b for v, b in zip(vals, base_vals)]
            cum, peak, dd = 0.0, 0.0, 0.0
            for v in vals:
                cum += v
                peak = max(peak, cum)
                dd = max(dd, peak - cum)
            avoided = sum(-p["alt_net_usd"] for p, v in zip(pts, vals) if v == 0.0 and p["alt_net_usd"] < 0)
            missed = sum(p["alt_net_usd"] for p, v in zip(pts, vals) if v == 0.0 and p["alt_net_usd"] > 0)
            flags = [p["evidence_provenance"] == "PROSPECTIVE_SHADOW" for p in pts]
            tgt = [p["target_ms"] for p, f in zip(pts, flags) if f]
            weeks = (max(tgt) - min(tgt)) / WEEK if len(tgt) > 1 else 0.0
            a = skill.assess(diffs, prospective_flags=flags, weeks_prospective=weeks, proto=proto, family_size=len(th["min_edge_grid"]) * len(th["cost_scale_grid"]) - 1)
            research_only = not (th["operational_bounds"]["min_edge"][0] <= me <= th["operational_bounds"]["min_edge"][1] and th["operational_bounds"]["cost_scale"][0] <= cs <= th["operational_bounds"]["cost_scale"][1])
            same = all(abs(x) < 1e-12 for x in diffs)
            results.append(dict(candidate=name, min_edge=me, cost_scale=cs, research_only=research_only, is_incumbent=(me == inc["min_edge"] and cs == inc["cost_scale"]),
                                eligible=len(pts), trades=trades, participation=round(trades / len(pts), 4) if pts else None, net_pnl_usd=round(sum(vals), 4), net_vs_incumbent_usd=round(sum(diffs), 4),
                                avoided_losses_usd=round(avoided, 4), missed_profits_usd=round(missed, 4), max_drawdown_usd=round(dd, 4), no_effect=same,
                                no_effect_reason=("every opportunity this rule would add still has a non-positive expected value after costs" if same and flips_blocked_by_ev else None),
                                downstream_assumed=assumed, assessment=a,
                                note="valued at the predeclared 1x original-direction alternative for every opportunity; downstream risk, capital and leverage stages taken from the incumbent decision where recorded"))
    with D.tx(eng.db):
        for r in results:
            eng.db.execute("INSERT OR REPLACE INTO threshold_results(candidate,computed_ms,min_edge,cost_scale,research_only,body) VALUES(?,?,?,?,?,?)",
                           (r["candidate"], now, r["min_edge"], r["cost_scale"], int(r["research_only"]), canonical(r)))
    return dict(candidates=len(results), eligible=len(pts), skipped=skipped)


def latest(eng):
    return [json.loads(r["body"]) for r in eng.db.execute("SELECT body FROM threshold_results ORDER BY min_edge, cost_scale")]
