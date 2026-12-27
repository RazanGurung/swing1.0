"""Registers every decision of Fusion (all portfolios) and Central exactly once, incrementally, and records WHY each abstention happened.

Nothing is copied from the source except the stable references and the few fields needed to evaluate the decision; the original decision stays where it is. A decision that cannot
be evaluated is still registered (and later excluded with a reason), so no decision silently disappears from the queue."""
import json
from contextlib import suppress

import database as D
import sources as S
from configuration import B, canonical, digest


def review_id(engine, portfolio, decision_id):
    return "R-" + digest((engine, portfolio, decision_id))


def _status_row(eng, rid, target_ms, now, status="AWAITING_OUTCOME", reason="outcome not yet matured"):
    p = eng.proto
    matured = target_ms + p["horizon_bars"] * B + p["maturity"]["settle_grace_ms"]
    eng.db.execute("INSERT OR IGNORE INTO review_status(review_id,status,reason,updated_ms,matured_ms) VALUES(?,?,?,?,?)", (rid, status, reason, now, matured))


# ---- abstention conditions -----------------------------------------------------------------------------------------------------------
def fusion_conditions(d, params, usage, proto):
    """All conditions that stopped, or would independently have stopped, a Fusion decision. FIRST_STOP is the one the pipeline reported; the rest are conditions that hold on the
    recorded stage data regardless of it. A blocking condition would veto the trade on its own; a non-blocking one only contributed uncertainty."""
    q = proto["quality"]
    stages = {s["stage"]: s for s in d.get("stages") or []}
    found = {}

    def add(name, blocking, **detail):
        found.setdefault(name, (1 if blocking else 0, detail))
    ev = stages.get("EXPECTED_VALUE") or {}
    evd = ev.get("data") or {}
    if ev.get("status") == "OK" and "p_adjusted" in evd:
        edge = abs(evd["p_adjusted"] - 0.5)
        me = params.get("min_edge")
        if me is not None and edge < me:
            add("EDGE_BELOW_MINIMUM", True, edge=round(edge, 6), min_edge=me)
        if evd.get("ev_unit") is not None and evd["ev_unit"] <= 0:
            add("NEGATIVE_EXPECTED_VALUE", True, ev_unit=round(evd["ev_unit"], 6), cost=evd.get("cost"), spread=evd.get("spread"))
        if evd.get("funding_known") is False:
            add("FUNDING_UNKNOWN_FALLBACK", False, note="funding rate unknown: a default cost was charged")
    du = stages.get("DISAGREEMENT_AND_UNCERTAINTY") or {}
    dd = du.get("data") or {}
    if dd.get("family_conflict"):
        add("MODEL_DISAGREEMENT", False, family_gap=dd.get("family_gap"))
    u = d.get("uncertainty")
    if u is not None:
        k = params.get("shrink_k", 1.0)
        if max(0.0, 1 - k * u) < q["excess_shrinkage_factor"]:
            add("EXCESSIVE_SHRINKAGE", False, uncertainty=round(u, 4), shrink_factor=round(max(0.0, 1 - k * u), 4))
        if u >= q["high_uncertainty"]:
            add("HIGH_UNCERTAINTY", False, uncertainty=round(u, 4))
    if (stages.get("KNOWLEDGE_CHECK") or {}).get("status") == "VETO":
        add("KNOWLEDGE_VETO", True, tests=((stages["KNOWLEDGE_CHECK"].get("data") or {}).get("tests")))
    if (stages.get("MARKET_EVIDENCE") or {}).get("status") == "UNRESOLVED":
        add("MARKET_EVIDENCE_MISSING", True, summary=stages["MARKET_EVIDENCE"].get("summary"))
    if d.get("regime") is None and d.get("regime_fallback"):
        add("REGIME_UNKNOWN", False, fallback=d["regime_fallback"])
    for u_ in usage or []:
        if not u_["used"] and u_.get("fallback") and u_["fallback"] != "NOT_REACHED":
            add("STALE_OR_MISSING_INPUT", False, engine=u_["engine"], status=u_["status"], fallback=u_["fallback"])
    reason = d.get("no_trade_reason")
    first = proto["conditions"]["first_stop_map"].get(reason) if reason else None
    if reason and first is None:
        first = "OTHER:" + reason
    if first and first not in found:
        blocking = first in proto["conditions"]["blocking"]
        add(first, blocking, source_reason=reason)
    out = []
    for name, (blocking, detail) in found.items():
        out.append((name, "FIRST_STOP" if name == first else "ADDITIONAL", blocking, detail))
    return out, first


def central_conditions(decision):
    text = (decision or "").lower()
    if text in ("long", "short"):
        return [], None
    mapping = (("weak", "EDGE_BELOW_MINIMUM"), ("disagree", "MODEL_DISAGREEMENT"), ("knowledge", "KNOWLEDGE_VETO"), ("stale", "STALE_OR_MISSING_INPUT"), ("insufficient", "MARKET_EVIDENCE_MISSING"))
    name = next((c for k, c in mapping if k in text), "OTHER:" + (text or "unknown"))
    return [(name, "FIRST_STOP", 1, dict(central_decision=decision))], name


# ---- registration -------------------------------------------------------------------------------------------------------------------------
def _insert_review(eng, row, conds, now):
    c = eng.db.execute("""INSERT OR IGNORE INTO decision_reviews(review_id,source_engine,portfolio_id,source_decision_id,policy_id,asset,slot,target_ms,decided_ms,source_registered_ms,first_seen_ms,
                          provenance,action,side,leverage,margin_usd,risk_budget_usd,p_fused,uncertainty,regime,first_reason,times,refs,source_digest)
                          VALUES(:review_id,:source_engine,:portfolio_id,:source_decision_id,:policy_id,:asset,:slot,:target_ms,:decided_ms,:source_registered_ms,:first_seen_ms,:provenance,:action,:side,
                          :leverage,:margin_usd,:risk_budget_usd,:p_fused,:uncertainty,:regime,:first_reason,:times,:refs,:source_digest)""", row)
    if not c.rowcount:
        return 0
    for name, role, blocking, detail in conds:
        eng.db.execute("INSERT OR IGNORE INTO abstention_conditions VALUES(?,?,?,?,?)", (row["review_id"], name, role, blocking, canonical(detail)))
    _status_row(eng, row["review_id"], row["target_ms"], now)
    return 1


def register_fusion(eng, now, limit):
    wm = int(eng.meta("fusion_rowid", 0) or 0)
    rows = S.fusion_decisions_after(eng.paths.fusion_db, wm, limit)
    added, last = 0, wm
    params_cache = {}
    for d in rows:
        pol = d["policy_id"]
        if pol not in params_cache:
            params_cache[pol] = S.fusion_policy_params(eng.paths.fusion_db, pol)
        usage = S.fusion_usage(eng.paths.fusion_db, d["decision_id"])
        conds, first = fusion_conditions(d, params_cache[pol], usage, eng.proto) if d["action"] == "NO_TRADE" else ([], None)
        core = dict(id=d["decision_id"], a=d["action"], s=d["side"], l=d["leverage"], m=d["margin_usd"], p=d["p_fused"], r=d["no_trade_reason"])
        rid = review_id("FUSION", d["portfolio_id"], d["decision_id"])
        side = d["side"]
        if side is None and d["p_fused"] is not None and d["p_fused"] != 0.5:
            side = 1 if d["p_fused"] > 0.5 else -1      # the direction the fused forecast pointed to, for rejected decisions
        row = dict(review_id=rid, source_engine="FUSION", portfolio_id=d["portfolio_id"], source_decision_id=d["decision_id"], policy_id=d["policy_id"], asset=d["asset"], slot=d["slot"],
                   target_ms=d["target_ms"], decided_ms=d["decided_ms"], source_registered_ms=d["registered_ms"], first_seen_ms=now, provenance=d["provenance"], action=d["action"], side=side,
                   leverage=d["leverage"], margin_usd=d["margin_usd"], risk_budget_usd=d["risk_budget_usd"], p_fused=d["p_fused"], uncertainty=d["uncertainty"], regime=d["regime"], first_reason=d["no_trade_reason"],
                   times=canonical(dict(market_event_ms=d["target_ms"], decision_freeze_ms=d["decided_ms"], information_cutoff_ms=d["decided_ms"], decision_registered_ms=d["registered_ms"],
                                        forecast_available_ms=None, source_observed_ms=None)),
                   refs=canonical(dict(decision_id=d["decision_id"], hash=((d["stages"] or [{}])[-1].get("data") or {}).get("hash"), regime_fallback=d["regime_fallback"], central_decision=d["central_decision"])),
                   source_digest=digest(core))
        with D.tx(eng.db):
            added += _insert_review(eng, row, conds, now)
        last = max(last, d["rid"])
    if rows:
        eng.set_meta("fusion_rowid", last)
        eng.set_meta("fusion_seen_decisions", "1")
    return dict(read=len(rows), added=added, more=len(rows) >= limit)


def register_central(eng, now, limit):
    wm = int(eng.meta("central_rowid", 0) or 0)
    rows = S.central_decisions_after(eng.paths.central_ledger, wm, limit)
    added, last, held = 0, wm, 0
    for d in rows:
        if d["asset"] not in ("BTC", "ETH"):
            last = max(last, d["rid"])
            continue
        target = S.slot_target_ms(d["slot"])
        action = "TRADE" if d["decision"] in ("long", "short") else "NO_TRADE"
        order = S.central_order(eng.paths.central_ledger, d["asset"], target) if action == "TRADE" else None
        # A Central trade's leverage and margin exist only once its order does; register it then, so the immutable record never holds an invented leverage.
        if action == "TRADE" and order is None and now < target + eng.proto["maturity"]["settle_grace_ms"]:
            held += 1
            break       # the watermark stays before this decision; later ones wait too, to keep the scan strictly ordered
        side = 1 if d["p"] is not None and d["p"] > 0.5 else -1 if d["p"] is not None and d["p"] < 0.5 else None
        conds, first = central_conditions(d["decision"]) if action == "NO_TRADE" else ([], None)
        lev = int(order["leverage"]) if order and order.get("leverage") else 0
        did = f"C-{d['asset']}-{d['slot']}"
        core = dict(id=did, a=action, s=side, l=lev, p=d["p"], r=d["decision"])
        rid = review_id("CENTRAL", "central", did)
        row = dict(review_id=rid, source_engine="CENTRAL", portfolio_id="central", source_decision_id=did, policy_id="central", asset=d["asset"], slot=d["slot"], target_ms=target, decided_ms=d["at_ms"],
                   source_registered_ms=d["at_ms"], first_seen_ms=now, provenance="PROSPECTIVE_SHADOW", action=action, side=side if action == "TRADE" or side else None, leverage=lev,
                   margin_usd=(order or {}).get("margin"), risk_budget_usd=None, p_fused=d["p"], uncertainty=None, regime=None, first_reason=(None if action == "TRADE" else d["decision"]),
                   times=canonical(dict(market_event_ms=target, decision_freeze_ms=d["at_ms"], information_cutoff_ms=d["at_ms"], decision_registered_ms=d["at_ms"], forecast_available_ms=None, source_observed_ms=None)),
                   refs=canonical(dict(central_slot=d["slot"], leverage_known=bool(lev), order_found=order is not None, knowledge=d.get("knowledge"))), source_digest=digest(core))
        with D.tx(eng.db):
            added += _insert_review(eng, row, conds, now)
        last = max(last, d["rid"])
    if rows:
        eng.set_meta("central_rowid", last)
    return dict(read=len(rows), added=added, held=held, more=len(rows) >= limit)


def register(eng, now):
    out = {}
    lim = eng.proto["resources"]["max_rows_per_run"]
    for name, fn in (("fusion", register_fusion), ("central", register_central)):
        try:
            out[name] = fn(eng, now, lim)
            latest = S.fusion_latest_ms(eng.paths.fusion_db) if name == "fusion" else None
            if name == "central":
                row = eng.db.execute("SELECT max(decided_ms) FROM decision_reviews WHERE source_engine='CENTRAL'").fetchone()
                latest = row[0] if row else None
            eng.source_ok(name, now, None, latest)
        except S.Unavailable as e:
            out[name] = dict(error=str(e))
            eng.source_ok(name, now, str(e))
            D.incident(eng.db, now, "source_unavailable", name, str(e))
    return out


def verify_sources(eng, now, sample=25):
    """Spot-check that the recorded source digest still matches the source decision: a retroactively rewritten decision is an integrity incident, never silently re-registered."""
    bad = 0
    rows = eng.db.execute("SELECT review_id,source_engine,source_decision_id,portfolio_id,action,side,leverage,margin_usd,p_fused,first_reason,source_digest FROM decision_reviews WHERE source_engine='FUSION' "
                          "ORDER BY first_seen_ms DESC LIMIT ?", (sample,)).fetchall()
    if not rows:
        return 0
    try:
        from database import read_only
        with read_only(eng.paths.fusion_db) as db:
            for r in rows:
                s = db.execute("SELECT action,side,leverage,margin_usd,p_fused,no_trade_reason FROM fusion_decisions WHERE decision_id=?", (r["source_decision_id"],)).fetchone()
                if s is None:
                    bad += 1
                    D.incident(eng.db, now, "source_decision_missing", r["source_decision_id"], "a registered Fusion decision is no longer in the source database", "INTEGRITY")
                    continue
                sd = s["side"]
                if sd is None and s["p_fused"] is not None and s["p_fused"] != 0.5:
                    sd = 1 if s["p_fused"] > 0.5 else -1
                core = dict(id=r["source_decision_id"], a=s["action"], s=s["side"], l=s["leverage"], m=s["margin_usd"], p=s["p_fused"], r=s["no_trade_reason"])
                if digest(core) != r["source_digest"]:
                    bad += 1
                    D.incident(eng.db, now, "source_decision_changed", r["source_decision_id"], "a registered decision differs from the source: possible retroactive rewrite", "INTEGRITY")
    except (S.sqlite3.Error, OSError):
        pass
    return bad
