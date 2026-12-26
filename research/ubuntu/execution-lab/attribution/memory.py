"""Persistent execution mistake memory. Detection is rule-based on recorded facts; a mistake is "learned from" only when a later, independently evaluated
result shows reduced recurrence AND improved financial outcome (see `mark_learned`). Counting repetition requires `mistake_min_occurrences`."""
import json

DETECTORS = {
    "LATE_OR_EXPENSIVE_ENTRY": "entry already moved with the trade by more than the late-entry threshold before Central entered",
    "WIDE_SPREAD_ENTRY": "entry executed while the observed spread exceeded 2 bp",
    "PROFIT_GIVEBACK": "less than 40% of an observable favourable move of at least USD 3 was kept",
    "HIGH_COST_RATIO": "fees and funding consumed more than half of the gross profit",
    "EXCESSIVE_FUNDING": "funding paid exceeded 25% of the gross profit",
    "LIQUIDATION_PROXIMITY": "the adverse excursion consumed more than 80% of the distance to liquidation",
    "LIQUIDATED": "the position was liquidated",
}


def detect(attr):
    """Mistake kinds present in one attributed trade, with the USD effect where it can be stated. Returns [(kind, impact_usd, context)]."""
    out = []
    e, x, c, lv = attr.get("entry", {}), attr.get("exit", {}), attr.get("costs", {}), attr.get("leverage_margin", {})
    ctx = f"lev{lv.get('leverage')}"
    if e.get("classification") == "LATE_ENTRY":
        out.append(("LATE_OR_EXPENSIVE_ENTRY", None, ctx))
    if (e.get("spread_bps") or 0) > 2.0:
        out.append(("WIDE_SPREAD_ENTRY", None, ctx))
    if x.get("available") and (x.get("mfe_usd") or 0) >= 3.0 and x.get("capture_ratio") is not None and x["capture_ratio"] < 0.4:
        out.append(("PROFIT_GIVEBACK", -x["profit_given_back_usd"], ctx))
    g = c.get("gross_pnl_usd")
    if g and g > 0:
        if (c["fees_usd"] + abs(min(0.0, c.get("funding_usd") or 0.0))) > 0.5 * g:
            out.append(("HIGH_COST_RATIO", -(c["fees_usd"]), ctx))
        if (c.get("funding_usd") or 0.0) < -0.25 * g:
            out.append(("EXCESSIVE_FUNDING", c["funding_usd"], ctx))
    if lv.get("liquidated"):
        out.append(("LIQUIDATED", c.get("net_pnl_usd"), ctx))
    return out


def record(db, now, asset, start_ms, policy_id, kind, impact, ctx, quality, eligible_total):
    mid = f"{kind}|{asset}"
    row = db.execute("SELECT * FROM mistakes WHERE mistake_id=?", (mid,)).fetchone()
    if row is None:
        db.execute("INSERT INTO mistakes(mistake_id,kind,asset,description,occurrences,eligible,impact_usd,contexts,corrections,status,evidence_quality,first_ms,last_ms) "
                   "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (mid, kind, asset, DETECTORS[kind], 0, eligible_total, 0.0, json.dumps({}), "[]", "OBSERVED", quality, now, now))
        row = db.execute("SELECT * FROM mistakes WHERE mistake_id=?", (mid,)).fetchone()
    inserted = db.execute("INSERT OR IGNORE INTO mistake_events VALUES(?,?,?,?,?,?)", (mid, asset, start_ms, policy_id, impact or 0.0, now)).rowcount
    if inserted:
        ctxs = json.loads(row["contexts"])
        ctxs[ctx] = ctxs.get(ctx, 0) + 1
        db.execute("UPDATE mistakes SET occurrences=occurrences+1, eligible=?, impact_usd=impact_usd+?, contexts=?, last_ms=?, evidence_quality=? WHERE mistake_id=?",
                   (eligible_total, impact or 0.0, json.dumps(ctxs, sort_keys=True), now, quality, mid))
    return mid


def refresh_status(db, proto, now):
    """OBSERVED -> RECURRING once the predefined minimum is reached. LEARNED is never set here."""
    need = proto["learning"]["mistake_min_occurrences"]
    db.execute("UPDATE mistakes SET status='RECURRING' WHERE status='OBSERVED' AND occurrences>=?", (need,))


def mark_learned(db, mistake_id, now, before_rate, after_rate, eligible_after, net_improvement_usd, proto):
    """Learned only with: enough eligible post-correction trades, strictly reduced recurrence, and a positive independently evaluated financial improvement."""
    need = proto["learning"]["mistake_learned_min_eligible"]
    ok = eligible_after >= need and after_rate < before_rate and net_improvement_usd is not None and net_improvement_usd > 0
    db.execute("UPDATE mistakes SET learned=?, status=?, recurrence_after=? WHERE mistake_id=?", (1 if ok else 0, "LEARNED" if ok else "CORRECTION_UNPROVEN", int(round(after_rate * eligible_after)), mistake_id))
    return ok
