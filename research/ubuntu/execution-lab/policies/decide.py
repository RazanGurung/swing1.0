"""Registering one execution decision (before any outcome exists) and the learned selectors.

Only information with a timestamp <= the evidence cutoff is used. Selectors rank candidate policies by the LOWER confidence bound of their paired
improvement over the benchmark on opportunities that were already settled at registration time; with too little evidence they keep the benchmark."""
import json
import math
import sqlite3

from configuration import B, MAX_LEVERAGE, check_leverage, dump
from entry import policies as ent
from exits import policies as ex
from simulation import evidence as EV
from simulation.rules import liquidation_ratio

Z = 1.645


def select(db, proto, candidates, baseline, now, asset=None):
    """Choose among candidate policy ids using only settled, confirmable, non-approximate paired results already known at `now`. Returns (policy_id, stats)."""
    need = proto["learning"]["min_pooled_opportunities"]
    z = proto["learning"]["lower_bound_z"]
    best, best_lb, table = baseline, 0.0, {}
    for cand in candidates:
        rows = db.execute(
            "SELECT a.net_pnl_usd - b.net_pnl_usd AS diff FROM simulations a JOIN simulations b ON b.asset=a.asset AND b.start_ms=a.start_ms AND b.policy_id=? "
            "WHERE a.policy_id=? AND a.net_pnl_usd IS NOT NULL AND b.net_pnl_usd IS NOT NULL AND a.exit_ms<? AND b.exit_ms<? AND a.approximate=0 AND b.approximate=0 "
            "AND a.evidence IN ('POSITION_SPECIFIC_SIMULATION','PROSPECTIVE_SHADOW_EXECUTION') AND b.evidence IN ('POSITION_SPECIFIC_SIMULATION','PROSPECTIVE_SHADOW_EXECUTION')"
            + (" AND a.asset=?" if asset else ""), (baseline, cand, now, now) + ((asset,) if asset else ())).fetchall()
        xs = [r[0] for r in rows]
        n = len(xs)
        if n < need:
            table[cand] = dict(n=n, status="insufficient")
            continue
        mean = sum(xs) / n
        sd = math.sqrt(sum((v - mean) ** 2 for v in xs) / (n - 1)) if n > 1 else float("inf")
        lb = mean - z * sd / math.sqrt(n)
        table[cand] = dict(n=n, mean=round(mean, 6), lower_bound=round(lb, 6))
        if lb > best_lb:
            best, best_lb = cand, lb
    return best, dict(candidates=len(candidates), chosen=best, lower_bound=best_lb, table={k: table[k] for k in sorted(table)[:40]})


def _policy_cfg(db, pid):
    r = db.execute("SELECT entry_cfg, exit_cfg FROM exec_policies WHERE policy_id=?", (pid,)).fetchone()
    return json.loads(r[0]), json.loads(r[1])


def resolve_configs(db, proto, pol, now, asset):
    """Turn a policy (possibly an adaptive selector) into concrete entry/exit configs with the evidence behind the choice."""
    entry, exit_ = json.loads(pol["entry_cfg"]), json.loads(pol["exit_cfg"])
    why = {}
    if entry.get("kind") == "adaptive":
        pid, st = select(db, proto, entry["pool"], entry["baseline"], now, asset)
        entry = _policy_cfg(db, pid)[0]
        why["entry"] = dict(st, selected_policy=pid)
    if exit_.get("kind") == "adaptive":
        pid, st = select(db, proto, exit_["pool"], exit_["baseline"], now, asset)
        exit_ = _policy_cfg(db, pid)[1]
        why["exit"] = dict(st, selected_policy=pid)
    return entry, exit_, why


def exposure(opp, risk_cfg, rec):
    """(leverage, margin_usd, risk_source, risk_ref). The risk engine's recommendation is a ceiling: execution may use less, never more."""
    src = risk_cfg.get("source")
    if src == "central":
        return check_leverage(opp["central_leverage"], allow_zero=False), float(opp["central_margin_usd"]), "CENTRAL", None
    if src == "fixed":
        return check_leverage(risk_cfg["leverage"], allow_zero=False), float(risk_cfg["margin_usd"]), "FIXED", None
    if src == "risk_engine":
        if rec is None:
            return check_leverage(opp["central_leverage"], allow_zero=False), float(opp["central_margin_usd"]), "FALLBACK_CENTRAL", "risk engine recommendation unavailable before registration"
        if rec["decision"] == "NO_TRADE" or rec["leverage"] == 0:
            return 0, 0.0, "RISK_ENGINE", rec["ref"]
        return min(check_leverage(rec["leverage"], allow_zero=False), MAX_LEVERAGE), float(rec["margin_usd"]), "RISK_ENGINE", rec["ref"]
    raise ValueError(f"unknown risk source {src!r}")


def liquidation_buffer_ok(side, leverage, buffer):
    ratio = liquidation_ratio(side, leverage, 0.0005, 40.0)
    dist = 1.0 - ratio if side == 1 else ratio - 1.0
    return dist >= buffer


def register(db, proto, pol, opp, now, provenance, rec=None):
    """Insert one immutable execution decision. Returns True if a new row was written."""
    entry_cfg, exit_cfg, why = resolve_configs(db, proto, pol, opp["entry_at_ms"], opp["asset"])   # point-in-time: only results settled before this entry
    entry = ent.make(entry_cfg, proto)
    lev, margin, rsrc, rref = exposure(opp, json.loads(pol["risk_cfg"]), rec)
    action, reason = entry.action, ""
    if lev == 0 or entry_cfg.get("kind") == "skip":
        action, lev, margin, reason = "SKIP_TRADE", 0, 0.0, "policy or risk engine abstains"
    elif not liquidation_buffer_ok(opp["side"], lev, proto["exit_library"]["risk_budget_liq_buffer"]):
        action, lev, margin, reason = "SKIP_TRADE", 0, 0.0, "liquidation buffer below the protocol minimum"
    else:
        reason = f"{entry_cfg['kind']} entry, {exit_cfg['kind']} exit, {lev}x on USD {margin:g}"
    window = {"delay": entry_cfg.get("delay_ms", 0)}.get(entry_cfg["kind"], 0) or proto["entry_library"].get(
        {"confirm": "confirm_window_ms", "pullback": "pullback_window_ms", "breakout": "breakout_window_ms", "retest": "breakout_window_ms", "stabilize": "stabilize_window_ms",
         "liquidity": "liquidity_window_ms", "staged": "staged_second_delay_ms"}.get(entry_cfg["kind"], ""), 0)
    expires = opp["entry_at_ms"] + window
    plan = dict(entry=entry_cfg, exit=exit_cfg, risk=json.loads(pol["risk_cfg"]), selection=why)
    cur = db.execute("INSERT OR IGNORE INTO execution_decisions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'SHADOW_ONLY')",
                     (pol["policy_id"], opp["asset"], opp["start_ms"], now, min(now, opp["entry_at_ms"]) if provenance == "PROSPECTIVE" else now, action, exit_cfg["kind"], lev, margin,
                      lev * margin, rsrc, rref, dump(plan), reason, expires, provenance))
    return cur.rowcount == 1
