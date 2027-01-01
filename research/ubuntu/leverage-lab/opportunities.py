"""Opportunity collection and immutable scenario registration.

One opportunity = one (asset, forecast slot) under one protocol version, however many engines looked at it. Its identifier is derived only from those fields, so a repeated or
overlapping observation can never create a second one; every source reference is kept. The scenario universe is registered BEFORE any outcome exists. A registration made
at or before the first planned entry is PROSPECTIVE_SHADOW; later ones are HISTORICAL_RECONSTRUCTION and are reported separately and never mixed into prospective conclusions."""
import json

import database as D
import scenarios as SC
import sources as SRC
from configuration import B, ASSETS, EVIDENCE, digest, canonical


def opportunity_id(asset, slot, protocol):
    return "O-" + digest(dict(a=asset, s=slot, p=protocol), 24)


def exclude(db, now, asset, slot, source, reason):
    db.execute("INSERT OR IGNORE INTO leverage_exclusions(at_ms,asset,slot,source,reason) VALUES(?,?,?,?,?)", (now, asset, slot, source, reason))


def _plan(d, proto, now):
    plan = d.get("plan") or {}
    entry = plan.get("entry")
    ok = isinstance(entry, dict) and isinstance(entry.get("tranches"), list) and entry["tranches"]
    if not ok:
        t = max(d["target_ms"], d["decided_ms"])
        entry = dict(kind="immediate", tranches=[dict(t_ms=t, fraction=1.0)], source="DEFAULT_IMMEDIATE")
    ex = plan.get("exit") if isinstance(plan.get("exit"), dict) and plan.get("exit", {}).get("kind") else proto["simulation"]["default_exit"]
    return entry, ex


def candidates(paths, proto, since_ms, now):
    """Primary Fusion decisions plus Central-only decisions for (asset, slot) pairs Fusion did not decide. Each as a uniform dict."""
    out, seen = [], set()
    for d in SRC.fusion_decisions(paths.fusion_db, since_ms):
        key = (d["asset"], d["slot"])
        seen.add(key)
        c = SRC.central_decision(paths.central_ledger, d["asset"], d["slot"])
        p = d.get("p_fused")
        out.append(dict(asset=d["asset"], slot=d["slot"], target_ms=d["target_ms"], decided_ms=d["decided_ms"], p=p, p_source="FUSION", uncertainty=d.get("uncertainty"),
                        regime=d.get("regime"), original_action=d["action"], original_side=d.get("side"), original_leverage=d.get("leverage"), original_margin=d.get("margin_usd"),
                        plan=d.get("plan"), refs=dict(fusion_decision=d["decision_id"], central=dict(p=c["p"], decision=c["decision"]) if c else None)))
    for c in SRC.central_decisions_since(paths.central_ledger, since_ms // B - 2):
        if c["asset"] not in ASSETS or (c["asset"], c["slot"]) in seen:
            continue
        target = (c["slot"] + 2) * B
        if target < since_ms:
            continue
        o = SRC.central_order(paths.central_ledger, c["asset"], target)
        out.append(dict(asset=c["asset"], slot=c["slot"], target_ms=target, decided_ms=c["at_ms"], p=c["p"], p_source="CENTRAL", uncertainty=None, regime=None,
                        original_action=c["decision"], original_side=None, original_leverage=(o or {}).get("leverage"), original_margin=None, plan=None,
                        refs=dict(central=dict(p=c["p"], decision=c["decision"]), central_order=o)))
    return out


def register(eng, now):
    """Register every new opportunity found in the read-only sources. Returns counts. Safe to repeat; a crash mid-way leaves only whole opportunities."""
    proto, db, paths = eng.proto, eng.db, eng.paths
    epoch = eng.meta("epoch_ms", 0)
    since = max(epoch, now - proto["simulation"]["reconstruct_window_ms"])
    new = excl = scen = 0
    cands = candidates(paths, proto, since, now)
    if not cands:
        return dict(new=0, excluded=0, scenarios=0, candidates=0)
    with eng.sim.feeds(paths.feed_db, paths.books_db) as (feed, books):
        market = eng.sim.market(feed, books, cached=False)
        for c in sorted(cands, key=lambda x: (x["target_ms"], x["asset"])):
            oid = opportunity_id(c["asset"], c["slot"], proto["protocol"])
            if db.execute("SELECT 1 FROM leverage_opportunities WHERE opportunity_id=?", (oid,)).fetchone():
                continue
            if c["decided_ms"] > now:
                continue
            if c["p"] is None or c["p"] == 0.5:
                with D.tx(db):
                    exclude(db, now, c["asset"], c["slot"], c["p_source"], "no decision-time direction (probability missing or exactly 0.5)")
                excl += 1
                continue
            side = 1 if c["p"] > 0.5 else -1
            feats = SRC.market_features(feed, books, eng.sim.mech, c["asset"], c["decided_ms"], proto)
            if feats["mark"] is None:
                with D.tx(db):
                    exclude(db, now, c["asset"], c["slot"], c["p_source"], "no market data at decision time: " + str(feats["reason"]))
                excl += 1
                continue
            entry, exit_cfg = _plan(c, proto, now)
            first = min(t["t_ms"] for t in entry["tranches"])
            prov = "PROSPECTIVE_SHADOW" if now <= first else "HISTORICAL_RECONSTRUCTION"
            horizon = c["target_ms"] + proto["simulation"]["horizon_bars"] * B
            scs, skipped = SC.build(oid, side, feats, proto)
            vb = SRC.vol_bucket(feats["sigma_1h"], proto)
            ctx = dict(features=feats, p=c["p"], p_source=c["p_source"], uncertainty=c["uncertainty"], skipped=skipped, scenario_count=len(scs))
            with D.tx(db):
                db.execute("INSERT INTO leverage_opportunities VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (oid, c["asset"], c["slot"], c["target_ms"], c["decided_ms"], now, prov, c["original_side"], c["original_action"], c["original_leverage"], c["original_margin"],
                            canonical(c["refs"]), proto["protocol"], canonical(entry), canonical(exit_cfg), horizon))
                db.execute("INSERT INTO leverage_context VALUES(?,?,?,?,?,?)", (oid, now, canonical(ctx), vb, (c["regime"] or "unknown"), 1))
                due = horizon + proto["simulation"]["settle_grace_ms"]
                for s in scs:
                    spec = dict(portfolio_id="leverage-exploration", policy_id="exploration", policy_version="1", opportunity_id=s["scenario_id"], asset=c["asset"], side=s["side"], leverage=s["leverage"],
                                margin_usd=s["margin_usd"], decision_ms=c["decided_ms"], entry_ms=first, parent_decision_id=oid, risk_budget_usd=s["risk_budget_usd"],
                                evidence_cutoff_ms=c["decided_ms"], protocol=proto["protocol"], config={"extras": {}})
                    db.execute("INSERT INTO leverage_scenario_specs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                               (s["scenario_id"], oid, s["side"], s["relation"], s["leverage"], s["margin_usd"], s["notional_usd"], canonical(s["families"]), s["category"], s["risk_budget_usd"],
                                s["feasible"], s["infeasible_reason"], now, canonical(spec)))
                    if s["feasible"]:
                        db.execute("INSERT INTO leverage_settlement_queue(scenario_id,due_ms) VALUES(?,?)", (s["scenario_id"], due))
                    else:
                        db.execute("INSERT INTO leverage_scenario_results(scenario_id,status,evidence,flags,settled_ms,final,detail) VALUES(?,?,?,?,?,1,?)",
                                   (s["scenario_id"], "INFEASIBLE", "INFEASIBLE", "[]", now, s["infeasible_reason"]))
            new += 1
            scen += len(scs)
    return dict(new=new, excluded=excl, scenarios=scen, candidates=len(cands))
