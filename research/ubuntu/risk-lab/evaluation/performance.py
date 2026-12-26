"""Portfolio accounting, paired comparison against Central and the frozen review.

Rules that matter for honesty:
* The unit of evidence is the OPPORTUNITY. The 21 leverage outcomes Central simulated for one opportunity are one market observation, so every count and
  every interval below is over opportunities. A pair is only used when BOTH policies have a settled outcome for the same opportunity.
* Unresolved decisions have no outcome row and are excluded, never counted as zero. A NO_TRADE decision has a real, explicit zero (no exposure).
* Windows are anchored on the newest settled opportunity, not on the wall clock, so a report can be reproduced exactly from the database.
* Historical reconstruction and prospective evidence are always reported separately; a reconstruction can never satisfy a review."""
import json
from statistics import fmean, pstdev

import stats
from configuration import dump

ROWS_SQL = """
SELECT d.asset, d.start_ms, o.entry_at_ms, oo.done_ms, d.leverage, d.margin_usd, d.notional_usd, d.action, d.provenance, d.reason, d.drawdown_state,
       x.pnl_usd, x.liquidated, x.approximate
FROM shadow_decisions d
JOIN opportunities o ON o.asset=d.asset AND o.start_ms=d.start_ms
JOIN opportunity_outcomes oo ON oo.asset=d.asset AND oo.start_ms=d.start_ms
JOIN decision_outcomes x ON x.policy_id=d.policy_id AND x.asset=d.asset AND x.start_ms=d.start_ms
WHERE d.policy_id=? {extra} ORDER BY oo.done_ms, d.asset"""


def settled_rows(db, policy_id, provenance=None):
    extra = "AND d.provenance=?" if provenance else ""
    args = (policy_id, provenance) if provenance else (policy_id,)
    cols = ("asset", "start_ms", "entry_at_ms", "done_ms", "leverage", "margin_usd", "notional_usd", "action", "provenance", "reason", "drawdown_state", "pnl", "liquidated", "approximate")
    return [dict(zip(cols, r)) for r in db.execute(ROWS_SQL.format(extra=extra), args)]


def anchor_ms(db):
    r = db.execute("SELECT MAX(done_ms) FROM opportunity_outcomes").fetchone()
    return r[0]


def window_rows(rows, window, proto, anchor):
    ms = proto["review"]["window_ms"][window]
    return rows if ms is None or anchor is None else [r for r in rows if r["done_ms"] >= anchor - ms]


def metrics(rows, initial_equity):
    """Net performance of a list of settled rows (one per opportunity)."""
    n = len(rows)
    if not n:
        return dict(opportunities=0, trades=0, status="NO_SETTLED_OPPORTUNITIES")
    pnl = [r["pnl"] for r in rows]
    trades = [r for r in rows if r["action"] == "TRADE"]
    eq, peak, dd, dd_start, dur, max_dur = initial_equity, initial_equity, 0.0, None, 0, 0
    curve = []
    for r in sorted(rows, key=lambda r: (r["done_ms"], r["asset"])):
        eq += r["pnl"]
        curve.append((r["done_ms"], round(eq, 6)))
        if eq >= peak:
            peak, dd_start, dur = eq, None, 0
        else:
            dd_start = dd_start or r["done_ms"]
            dur = r["done_ms"] - dd_start
            max_dur = max(max_dur, dur)
            dd = max(dd, (peak - eq) / peak)
    gains = sum(v for v in pnl if v > 0)
    losses = -sum(v for v in pnl if v < 0)
    tr = [r["pnl"] for r in trades]
    sd = pstdev(tr) if len(tr) > 1 else None
    return dict(opportunities=n, trades=len(trades), no_trade=n - len(trades), net_pnl_usd=round(sum(pnl), 6), start_equity_usd=initial_equity, end_equity_usd=round(eq, 6),
                net_roi=(eq - initial_equity) / initial_equity, mean_pnl_per_opportunity=fmean(pnl), mean_pnl_per_trade=(fmean(tr) if tr else None),
                max_drawdown=dd, max_drawdown_duration_ms=max_dur, profit_factor=(gains / losses if losses > 0 else None),
                liquidations=sum(1 for r in trades if r["liquidated"]), liquidation_rate=(sum(1 for r in trades if r["liquidated"]) / len(trades) if trades else None),
                avg_leverage=(fmean([r["leverage"] for r in trades]) if trades else None), max_leverage=(max(r["leverage"] for r in trades) if trades else None),
                avg_margin_usd=(fmean([r["margin_usd"] for r in trades]) if trades else None), capital_utilisation=(fmean([r["margin_usd"] for r in rows]) / initial_equity),
                pnl_per_trade_sd=sd, approximate_share=(sum(1 for r in trades if r["approximate"]) / len(trades) if trades else None),
                observed_from_ms=min(r["done_ms"] for r in rows), observed_to_ms=max(r["done_ms"] for r in rows), curve=curve[-200:])


def paired(rows_p, rows_c, proto, seed):
    """Paired difference (policy minus reference) over opportunities both settled. Returns mean, block-bootstrap interval and a plain signal label."""
    c = {(r["asset"], r["start_ms"]): r for r in rows_c}
    pairs = [(r, c[(r["asset"], r["start_ms"])]) for r in rows_p if (r["asset"], r["start_ms"]) in c]
    rv = proto["review"]
    if not pairs:
        return dict(n=0, signal="TOO_FEW_OBSERVATIONS")
    block_ms = rv["block_days"] * 86_400_000
    items = [dict(t=a["entry_at_ms"], d=a["pnl"] - b["pnl"]) for a, b in pairs]
    blocks = stats.group_blocks(items, lambda x: x["t"], block_ms)
    d = [x["d"] for x in items]
    mean = fmean(d)
    ci = stats.block_bootstrap([[x["d"] for x in b] for b in blocks], stats.flat_mean, rv["bootstrap_resamples"], seed)
    wins = sum(1 for v in d if v > 0)
    losses = sum(1 for v in d if v < 0)
    signal = "TOO_FEW_OBSERVATIONS" if len(d) < 10 or ci is None else ("POSITIVE_SIGNAL" if ci[0] > 0 else "NEGATIVE_SIGNAL" if ci[1] < 0 else "NO_CLEAR_SIGNAL")
    return dict(n=len(d), blocks=len(blocks), mean_diff_usd=mean, ci=ci, signal=signal, better=wins, worse=losses, same=len(d) - wins - losses,
                total_diff_usd=sum(d), identical=all(abs(v) < 1e-12 for v in d))


def evidence_label(n_prospective, n_historical, signal, verdict=None):
    """A plain, non-verdict description of how much to trust a comparison."""
    if verdict in ("STATISTICALLY_SUPPORTED", "NO_CONFIRMED_IMPROVEMENT", "DEGRADED", "REJECTED"):
        return verdict
    if n_prospective + n_historical < 10:
        return "INSUFFICIENT_EVIDENCE"
    if n_prospective < 10:
        return "HISTORICALLY_SUPPORTED" if signal == "POSITIVE_SIGNAL" else "EARLY_OBSERVATION"
    return "PRELIMINARY_EVIDENCE" if signal == "POSITIVE_SIGNAL" else "PROSPECTIVE_TESTING"


def review(db, policy_id, proto, family_size, now_ms):
    """The frozen review. Runs exactly once per policy, over its first `min_blocks` complete prospective weekly blocks, against Central AND fixed 1x.

    A policy is STATISTICALLY_SUPPORTED only if, on those blocks: its paired mean difference vs Central and vs fixed 1x has a Bonferroni-adjusted sign-flip p below
    alpha and a lower bound above the minimum effect, drawdown is not materially worse than Central's and the liquidation rate is not higher.
    Returns None until enough blocks exist."""
    rv = proto["review"]
    block_ms = rv["block_days"] * 86_400_000
    mine = settled_rows(db, policy_id, "PROSPECTIVE")
    if not mine:
        return None
    start = min(r["entry_at_ms"] for r in mine)
    end = start + rv["min_blocks"] * block_ms
    complete = max(r["done_ms"] for r in mine) >= end
    if not complete:
        return None
    exists = db.execute("SELECT 1 FROM statistical_reviews WHERE policy_id=? AND window_start_ms=?", (policy_id, start)).fetchone()
    if exists:
        return None
    mine = [r for r in mine if start <= r["entry_at_ms"] < end]
    out = dict(policy_id=policy_id, window_start_ms=start, window_end_ms=end, family_size=family_size, comparisons={})
    ok = True
    for ref in rv["must_beat"]:
        theirs = [r for r in settled_rows(db, ref, "PROSPECTIVE") if start <= r["entry_at_ms"] < end]
        p = paired(mine, theirs, proto, f"review|{policy_id}|{ref}")
        keyed = {(r["asset"], r["start_ms"]) for r in theirs}
        by_block = {}
        for r in mine:
            if (r["asset"], r["start_ms"]) in keyed:
                other = next(t for t in theirs if (t["asset"], t["start_ms"]) == (r["asset"], r["start_ms"]))
                by_block.setdefault((r["entry_at_ms"] - start) // block_ms, []).append(r["pnl"] - other["pnl"])
        block_means = [fmean(v) for k, v in sorted(by_block.items()) if len(v) >= rv["min_opportunities_per_block"]]
        p_raw = stats.sign_flip_p(block_means, f"signflip|{policy_id}|{ref}") if len(block_means) >= rv["min_blocks"] else 1.0
        p_adj = min(1.0, p_raw * family_size)
        passed = (p.get("ci") is not None and p["ci"][0] > rv["min_effect_usd_per_opportunity"] and p_adj < rv["alpha"] and len(block_means) >= rv["min_blocks"])
        out["comparisons"][ref] = dict(paired=p, blocks_used=len(block_means), p_raw=p_raw, p_adjusted=p_adj, passed=passed)
        ok = ok and passed
    init = proto["account"]["initial_equity_usd"]
    cm = metrics([r for r in settled_rows(db, "central_incumbent@1", "PROSPECTIVE") if start <= r["entry_at_ms"] < end], init)
    mm = metrics(mine, init)
    worse_dd = bool(cm.get("max_drawdown") is not None and mm.get("max_drawdown") is not None and mm["max_drawdown"] > cm["max_drawdown"] * (1 + rv["max_drawdown_worsening_fraction"]) + 1e-9)
    liq_up = bool((mm.get("liquidation_rate") or 0) > (cm.get("liquidation_rate") or 0) + rv["max_liquidation_rate_increase"] + 1e-12)
    out.update(drawdown=dict(policy=mm.get("max_drawdown"), central=cm.get("max_drawdown"), materially_worse=worse_dd),
               liquidation=dict(policy=mm.get("liquidation_rate"), central=cm.get("liquidation_rate"), higher=liq_up))
    vs_c = out["comparisons"][rv["must_beat"][0]]["paired"]
    if ok and not worse_dd and not liq_up:
        verdict = "STATISTICALLY_SUPPORTED"
    elif vs_c.get("ci") is not None and vs_c["ci"][1] < 0:
        verdict = "DEGRADED"
    else:
        verdict = "NO_CONFIRMED_IMPROVEMENT"
    out["verdict"] = verdict
    out["review_id"] = "R-" + stats.digest([policy_id, start, end])[:16]
    return out


def store_review(db, rev, protocol_version, now_ms):
    db.execute("INSERT INTO statistical_reviews VALUES(?,?,?,?,?,?,?,?,?)", (rev["review_id"], rev["policy_id"], protocol_version, rev["window_start_ms"], rev["window_end_ms"],
                                                                             rev["family_size"], dump(json.loads(json.dumps(rev, default=str))), rev["verdict"], now_ms))
