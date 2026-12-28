import json, math
def select(db, proto, candidates, baseline, now, asset=None):
    """Choose among candidate policy ids using only settled, confirmable, non-approximate paired results already known at `now`. Returns (policy_id, stats)."""
    need = proto["learning"]["min_pooled_opportunities"]
    z = proto["learning"]["lower_bound_z"]
    best, best_lb, table = baseline, 0.0, {}
    for cand in candidates:
        rows = db.execute(
            "SELECT a.net_pnl_usd - b.net_pnl_usd AS diff FROM temp.eligible a JOIN temp.eligible b ON b.asset=a.asset AND b.start_ms=a.start_ms AND b.policy_id=? "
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