"""Net paper performance of shadow weighting policies compared with Central, equal weighting and the individual models.

Every strategy is evaluated on exactly the trades Central itself opened (same entry time, entry price, margin, leverage and notional) so the only
thing that differs is the direction. Same direction as Central: Central's own recorded net result is used unchanged. Opposite direction: the position is
settled with Central's own mechanics (fees, slippage, hourly funding, maintenance margin and liquidation) from the archived entry and exit quotes.
Abstaining earns nothing and risks nothing. The intratrade budget stop is not simulated for a counterfactual position, which is stated wherever results
appear. Reported ROI is descriptive and supplementary: the frozen Brier-score review remains the only source of a verdict."""
import json

import configuration as C
from stats import block_bootstrap, digest, flat_mean, group_blocks, mean

LABEL = "PRELIMINARY_NET_PAPER"
CENTRAL = "central_actual"
NEUTRAL = (0.49, 0.51)       # Central's own neutral band: no trade for a probability inside it


def side_of_p(p):
    return 0 if NEUTRAL[0] < p < NEUTRAL[1] else (1 if p > 0.5 else -1)


def reference_from_order(o, now, slot_of):
    """One immutable reference row from a closed Central order, or None when it cannot serve as a reference (e.g. no entry)."""
    e, x = o["entry"], o["exit"]
    try:
        slot = slot_of(o["start"])
        reason = str(x.get("reason") or "unknown")
        funding = (x.get("settlement") or {}).get("funding_usd", x.get("funding_usd"))
        return dict(asset=o["asset"], slot=slot, central_side=1 if o["p"] > 0.5 else -1, central_p=o["p"], central_pnl=o["pnl"], margin_usd=float(e.get("margin", 500)),
                    notional_usd=float(e.get("notional", 500)), leverage=e.get("leverage"), entry_at_ms=int(e["at"]), entry_px=float(e["px"]),
                    exit_at_ms=int(x["at"]) if "at" in x else None, exit_px=float(x["px"]) if x.get("px") is not None else None, exit_reason=reason,
                    funding_usd=float(funding) if funding is not None else None, entry_json=C.dump(e), exit_json=C.dump(x), recorded_ms=now)
    except (KeyError, TypeError, ValueError):
        return None


def store_references(db, orders, now):
    n = 0
    for o in orders:
        ref = reference_from_order(o, now, lambda start: start // C.B - 2)
        if ref is None:
            continue
        cur = db.execute("INSERT OR IGNORE INTO netpaper_reference VALUES(:asset,:slot,:central_side,:central_p,:central_pnl,:margin_usd,:notional_usd,:leverage,:entry_at_ms,:entry_px,"
                         ":exit_at_ms,:exit_px,:exit_reason,:funding_usd,:entry_json,:exit_json,:recorded_ms)", ref)
        n += cur.rowcount
    return n


def strategy_sides(db, asset, slot, strategy):
    """Side (+1/-1) or 0 for abstain, or None when the strategy has no decision for that slot yet."""
    if strategy == CENTRAL:
        return "central"
    if strategy.startswith("member:"):
        r = db.execute("SELECT inputs FROM observations WHERE asset=? AND slot=?", (asset, slot)).fetchone()
        if not r:
            return None
        return side_of_p(json.loads(r["inputs"])[strategy.split(":", 1)[1]]["p"])
    r = db.execute("SELECT action FROM shadow_decisions WHERE policy_id=? AND asset=? AND slot=?", (strategy, asset, slot)).fetchone()
    if not r:
        return None
    return 1 if r["action"] == "long" else -1 if r["action"] == "short" else 0


def counterfactual(mech, feeds, ref, side):
    """Settle `side` on Central's recorded entry using Central's mechanics. Returns (row, retryable_reason)."""
    margin, ex = mech["margin"], mech["execution"]
    feed, books = feeds
    if ref["exit_reason"] != "target" or ref["exit_at_ms"] is None:
        return dict(status="EXCLUDED", reason=f"reference position ended by '{ref['exit_reason']}'; the opposite-side exit cannot be reconstructed"), None
    e, x = json.loads(ref["entry_json"]), json.loads(ref["exit_json"])
    if not all(k in x for k in ("bid", "ask")):
        return dict(status="EXCLUDED", reason="reference exit quote is missing"), None
    qty = ref["notional_usd"] / ref["entry_px"]
    risk = margin.evaluate(feed, books, ref["asset"], e, side, qty, ref["exit_at_ms"], ex.FEE)
    if "pnl" in risk:
        return dict(status="COUNTERFACTUAL", side=side, pnl=float(risk["pnl"]), margin_usd=ref["margin_usd"], fee_usd=None, funding_usd=risk.get("funding_usd"), liquidated=1,
                    reason=risk.get("reason")), None
    if risk["blocked"]:
        return None, f"settlement data incomplete: {risk['blocked']}"
    px = ex.fill(dict(bid=x["bid"], ask=x["ask"]), -side)
    gross = qty * side * (px - ref["entry_px"])
    fee = ex.FEE * qty * (px + ref["entry_px"])
    funding = risk["funding_usd"]
    pnl = round(max(-ref["margin_usd"], gross - fee + funding), 8)
    return dict(status="COUNTERFACTUAL", side=side, pnl=pnl, margin_usd=ref["margin_usd"], fee_usd=round(fee, 8), funding_usd=funding, liquidated=0,
                reason="coverage gap in marks" if risk.get("coverage_gap") else None), None


def settle_pending(db, now, ext, strategies, mech, feeds, budget):
    """Fill netpaper_trades for every (strategy, reference) pair that has a decision and no row. Idempotent and bounded per run."""
    np_ = ext["netpaper"]
    refs = db.execute("SELECT * FROM netpaper_reference ORDER BY slot, asset").fetchall()
    expensive = done = retry = 0
    for ref in refs:
        for strat in strategies:
            if db.execute("SELECT 1 FROM netpaper_trades WHERE strategy_id=? AND asset=? AND slot=?", (strat, ref["asset"], ref["slot"])).fetchone():
                continue
            side = strategy_sides(db, ref["asset"], ref["slot"], strat)
            if side is None:
                continue
            row = None
            if side == "central" or side == ref["central_side"]:
                row = dict(status="SAME_SIDE_ACTUAL", side=ref["central_side"], pnl=ref["central_pnl"], margin_usd=ref["margin_usd"], fee_usd=None, funding_usd=ref["funding_usd"], liquidated=int("liquidation" in ref["exit_reason"]),
                           reason=None)
            elif side == 0:
                row = dict(status="ABSTAINED", side=None, pnl=0.0, margin_usd=0.0, fee_usd=0.0, funding_usd=0.0, liquidated=0, reason=None)
            else:
                if expensive >= np_["max_new_trades_per_run"] or budget.exhausted():
                    continue
                expensive += 1
                row, why = counterfactual(mech, feeds, ref, side)
                if row is None:
                    age_h = (now - ref["recorded_ms"]) / 3_600_000
                    if age_h < np_["retry_incomplete_hours"]:
                        retry += 1
                        continue
                    row = dict(status="EXCLUDED", reason=why)
            db.execute("INSERT OR IGNORE INTO netpaper_trades(strategy_id,asset,slot,side,status,pnl,margin_usd,fee_usd,funding_usd,liquidated,reason,computed_ms) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                       (strat, ref["asset"], ref["slot"], row.get("side"), row["status"], row.get("pnl"), row.get("margin_usd"), row.get("fee_usd"), row.get("funding_usd"),
                        row.get("liquidated", 0), row.get("reason"), now))
            done += 1
    return dict(references=len(refs), settled=done, counterfactual_evaluations=expensive, awaiting_data=retry)


def _metrics(rows, central_rows, np_):
    """rows/central_rows: aligned lists of (slot, pnl, margin, status) for the same slots."""
    trades = [r for r in rows if r["status"] in ("SAME_SIDE_ACTUAL", "COUNTERFACTUAL")]
    pnl = sum(r["pnl"] for r in trades)
    deployed = sum(r["margin_usd"] or 0 for r in trades)
    wins = sum(r["pnl"] for r in trades if r["pnl"] > 0)
    losses = -sum(r["pnl"] for r in trades if r["pnl"] < 0)
    cum = peak = dd = 0.0
    for r in sorted(rows, key=lambda r: (r["slot"], r["asset"])):
        cum += r["pnl"] or 0.0
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
    out = dict(slots=len(rows), trades=len(trades), abstentions=sum(1 for r in rows if r["status"] == "ABSTAINED"), net_pnl_usd=round(pnl, 4), margin_deployed_usd=round(deployed, 4),
               net_roi_on_margin=(pnl / deployed) if deployed else None, roi_on_account=pnl / np_["account_usd"], win_rate=(sum(1 for r in trades if r["pnl"] > 0) / len(trades)) if trades else None,
               profit_factor=(wins / losses) if losses else None, max_drawdown_usd=round(dd, 4), liquidations=sum(r["liquidated"] for r in trades),
               fees_usd=round(sum(r["fee_usd"] or 0 for r in trades), 4), funding_usd=round(sum(r["funding_usd"] or 0 for r in trades), 4),
               counterfactual_trades=sum(1 for r in trades if r["status"] == "COUNTERFACTUAL"))
    diffs = [(r["slot"], (r["pnl"] or 0.0) - c["pnl"]) for r, c in zip(rows, central_rows)]
    out["mean_pnl_difference_vs_central_usd"] = mean(d for _, d in diffs) if diffs else None
    if len(trades) >= np_["min_trades_for_interval"] and diffs:
        blocks = [[d for _, d in b] for b in group_blocks(diffs, lambda t: t[0], np_["block_slots"])]
        ci = block_bootstrap(blocks, flat_mean, np_["bootstrap_resamples"], "np:" + digest([len(rows)]))
        out["difference_ci"] = list(ci) if ci else None
        out["signal"] = "NO_CLEAR_SIGNAL" if not ci else "POSITIVE_SIGNAL" if ci[0] > 0 else "NEGATIVE_SIGNAL" if ci[1] < 0 else "NO_CLEAR_SIGNAL"
    else:
        out.update(difference_ci=None, signal="TOO_FEW_TRADES")
    return out


def summarize(db, ext, strategies):
    """Per strategy, over the slots where that strategy has an evaluable result AND Central has a reference; Central is aggregated over the same slots."""
    np_ = ext["netpaper"]
    refs = {(r["asset"], r["slot"]): r for r in db.execute("SELECT * FROM netpaper_reference")}
    out = []
    for strat in strategies:
        rows = [dict(r) for r in db.execute("SELECT * FROM netpaper_trades WHERE strategy_id=? ORDER BY slot, asset", (strat,))]
        excluded = [r for r in rows if r["status"] == "EXCLUDED"]
        ok = [r for r in rows if r["status"] != "EXCLUDED" and (r["asset"], r["slot"]) in refs]
        central_rows = [dict(slot=r["slot"], asset=r["asset"], pnl=refs[(r["asset"], r["slot"])]["central_pnl"]) for r in ok]
        m = _metrics(ok, central_rows, np_)
        central = _metrics([dict(slot=r["slot"], asset=r["asset"], status="SAME_SIDE_ACTUAL", pnl=c["pnl"], margin_usd=refs[(r["asset"], r["slot"])]["margin_usd"], fee_usd=None, funding_usd=refs[(r["asset"], r["slot"])]["funding_usd"],
                                 liquidated=int("liquidation" in refs[(r["asset"], r["slot"])]["exit_reason"])) for r, c in zip(ok, central_rows)], central_rows, np_)
        by_asset = {}
        for asset in C.ASSETS:
            sub = [r for r in ok if r["asset"] == asset]
            if sub:
                cs = [dict(slot=r["slot"], pnl=refs[(r["asset"], r["slot"])]["central_pnl"]) for r in sub]
                by_asset[asset] = dict(net_pnl_usd=round(sum(r["pnl"] or 0 for r in sub), 4), central_net_pnl_usd=round(sum(c["pnl"] for c in cs), 4), slots=len(sub))
        out.append(dict(strategy=strat, result=m, central_same_slots=central, excluded=len(excluded), excluded_reasons=sorted({r["reason"] for r in excluded if r["reason"]})[:4], by_asset=by_asset))
    return out


def strategy_ids(db):
    pols = [r["policy_id"] for r in db.execute("SELECT policy_id FROM weighting_policies ORDER BY created_ms, policy_id")]
    return [CENTRAL] + pols + [f"member:{m}" for m in C.MEMBERS]


def paired_diff(db, a, b, ext):
    """Mean per-slot net PnL difference (a minus b) on slots where neither strategy is excluded, with a block-bootstrap interval when there is enough data."""
    np_ = ext["netpaper"]
    rows = db.execute("SELECT x.slot AS slot, x.pnl AS pa, y.pnl AS pb FROM netpaper_trades x JOIN netpaper_trades y ON x.asset=y.asset AND x.slot=y.slot "
                      "WHERE x.strategy_id=? AND y.strategy_id=? AND x.status<>'EXCLUDED' AND y.status<>'EXCLUDED' ORDER BY x.slot, x.asset", (a, b)).fetchall()
    diffs = [(r["slot"], (r["pa"] or 0.0) - (r["pb"] or 0.0)) for r in rows]
    out = dict(n=len(diffs), mean_pnl_difference_usd=mean(d for _, d in diffs) if diffs else None, ci=None, signal="TOO_FEW_TRADES")
    active = sum(1 for r in rows if (r["pa"] or 0.0) != 0.0 or (r["pb"] or 0.0) != 0.0)
    if active >= np_["min_trades_for_interval"]:
        blocks = [[d for _, d in blk] for blk in group_blocks(diffs, lambda t: t[0], np_["block_slots"])]
        ci = block_bootstrap(blocks, flat_mean, np_["bootstrap_resamples"], "npd:" + digest([a, b, len(diffs)]))
        out["ci"] = list(ci) if ci else None
        out["signal"] = "NO_CLEAR_SIGNAL" if not ci else "POSITIVE_SIGNAL" if ci[0] > 0 else "NEGATIVE_SIGNAL" if ci[1] < 0 else "NO_CLEAR_SIGNAL"
    return out


def comparisons(db, ext, summaries):
    """For every dynamic (challenger) policy: paired net PnL against Central, equal-family weighting and the best individual model in hindsight."""
    members = [s for s in summaries if s["strategy"].startswith("member:")]
    best = max(members, key=lambda s: s["result"]["net_pnl_usd"], default=None)
    out = {}
    for s in summaries:
        sid = s["strategy"]
        if sid == CENTRAL or sid.startswith("member:"):
            continue
        row = db.execute("SELECT role FROM weighting_policies WHERE policy_id=?", (sid,)).fetchone()
        if not row or row["role"] != "challenger":
            continue
        out[sid] = dict(vs_central=paired_diff(db, sid, CENTRAL, ext), vs_equal_family=paired_diff(db, sid, "equal_family@1", ext),
                        vs_best_member=dict(paired_diff(db, sid, best["strategy"], ext), member=best["strategy"].split(":", 1)[1],
                                            note="the best individual model with hindsight over the same period, a deliberately demanding comparator") if best else None)
    return out
