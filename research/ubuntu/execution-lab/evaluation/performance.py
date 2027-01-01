"""Independent financial evaluation, logically separate from policy generation and from the simulator.

Rules that matter for honesty:
* The unit of evidence is the OPPORTUNITY. Every alternative simulated from one Central opportunity is one market observation; counts and intervals are over opportunities.
* A pair is used only when BOTH policies have a resolved result. Unresolved/open/incomplete results are excluded, never counted as zero. A policy that did not trade (expired,
  skipped, unfilled for lack of liquidity) has a real, explicit zero.
* Confirmed-improvement claims use only confirmable, non-approximate evidence (simulation.evidence.CONFIRMABLE). Scaled estimates, bounded and incomplete outcomes never qualify.
* Windows are anchored on the newest settled result, not on the wall clock, so every report reproduces exactly from the database.
* Prospective and reconstructed evidence are always separate; a reconstruction can never satisfy the frozen review."""
import json
import math

import stats
from simulation import evidence as EV
from simulation.portfolio import Account

WEEK = 7 * 24 * 3600 * 1000
COLS = ("asset", "start_ms", "provenance", "leverage", "margin_usd", "status", "evidence", "approximate", "net", "gross", "fees", "funding", "slippage", "entry_ms", "exit_ms",
        "liquidated", "mfe", "mae", "flags", "exit_reason")
SQL = """SELECT d.asset,d.start_ms,d.provenance,s.leverage,s.margin_usd,s.status,s.evidence,s.approximate,s.net_pnl_usd,s.gross_pnl_usd,s.fees_usd,s.funding_usd,s.slippage_usd,
 s.entry_ms,s.exit_ms,s.liquidated,s.mfe_usd,s.mae_usd,s.flags,s.exit_reason
 FROM execution_decisions d JOIN simulations s ON s.policy_id=d.policy_id AND s.asset=d.asset AND s.start_ms=d.start_ms WHERE d.policy_id=? {extra} ORDER BY d.start_ms, d.asset"""


def rows(db, policy_id, provenance=None, resolved_only=True):
    extra = "AND d.provenance=?" if provenance else ""
    out = [dict(zip(COLS, r)) for r in db.execute(SQL.format(extra=extra), (policy_id, provenance) if provenance else (policy_id,))]
    for r in out:
        r["flags"] = json.loads(r["flags"]) if r["flags"] else []
        r["time"] = r["exit_ms"] if r["exit_ms"] is not None else r["start_ms"]
    return [r for r in out if r["net"] is not None] if resolved_only else out


def confirmable_row(r):
    return r["net"] is not None and EV.confirmable(r["evidence"]) and not r["approximate"]


def anchor_ms(db):
    r = db.execute("SELECT MAX(exit_ms) FROM simulations WHERE net_pnl_usd IS NOT NULL").fetchone()
    return r[0]


def window_filter(rs, hours, anchor):
    return rs if hours is None or anchor is None else [r for r in rs if r["time"] >= anchor - hours * 3_600_000]


def metrics(rs, initial):
    """Portfolio metrics over resolved rows (one per opportunity): replayed chronologically through the canonical capital ledger."""
    if not rs:
        return dict(opportunities=0, trades=0, status="NO_RESOLVED_OPPORTUNITIES")
    acct = Account(initial)
    curve, rejected = [], 0
    for r in sorted(rs, key=lambda r: (r["time"], r["asset"])):
        traded = r["status"] in ("SETTLED", "LIQUIDATED")
        if traded:
            pid = f"{r['asset']}:{r['start_ms']}"
            try:
                acct.reserve(pid, r["margin_usd"])
                acct.release(pid, r["net"], r["time"])
            except Exception:
                rejected += 1
                continue
        curve.append(round(acct.equity(), 6))
    pnl = [r["net"] for r in rs]
    tr = [r for r in rs if r["status"] in ("SETTLED", "LIQUIDATED")]
    wins = [r["net"] for r in tr if r["net"] > 0]
    dur = [r["exit_ms"] - r["entry_ms"] for r in tr if r["exit_ms"] and r["entry_ms"]]
    eq = [initial] + curve
    peak, dd = initial, 0.0
    for v in eq:
        peak = max(peak, v)
        dd = max(dd, (peak - v) / peak)
    end = acct.equity()
    return dict(opportunities=len(rs), trades=len(tr), no_exposure=len(rs) - len(tr), net_pnl_usd=round(sum(pnl), 6), start_equity_usd=initial, end_equity_usd=round(end, 6),
                roi=round(end / initial - 1, 8), max_drawdown=round(dd, 8), profit_factor=stats.profit_factor(pnl), win_rate=round(len(wins) / len(tr), 6) if tr else None,
                expected_per_trade_usd=round(sum(r["net"] for r in tr) / len(tr), 6) if tr else None, expected_per_opportunity_usd=round(sum(pnl) / len(rs), 6),
                fees_usd=round(sum(r["fees"] or 0 for r in tr), 6), funding_usd=round(sum(r["funding"] or 0 for r in tr), 6), slippage_usd=round(sum(r["slippage"] or 0 for r in tr), 6),
                liquidations=sum(1 for r in rs if r["liquidated"]), mean_duration_min=round(sum(dur) / len(dur) / 60000, 3) if dur else None,
                capital_utilization=None if not dur else round(sum(r["margin_usd"] * (r["exit_ms"] - r["entry_ms"]) for r in tr if r["exit_ms"] and r["entry_ms"]) /
                                                         (initial * max(1, max(r["time"] for r in rs) - min(r["start_ms"] for r in rs))), 8),
                capital_rejected=rejected, approximate=sum(1 for r in rs if r["approximate"]), curve=curve[-200:])


def paired(a, b, confirmable_only=True):
    """Per-opportunity (a - b) over opportunities both resolved. Returns list of dict(asset,start_ms,diff,time)."""
    bi = {(r["asset"], r["start_ms"]): r for r in b}
    out = []
    for r in a:
        o = bi.get((r["asset"], r["start_ms"]))
        if o is None or (confirmable_only and not (confirmable_row(r) and confirmable_row(o))):
            continue
        out.append(dict(asset=r["asset"], start_ms=r["start_ms"], diff=r["net"] - o["net"], time=max(r["time"], o["time"])))
    return out


def summarize(pairs, z=1.645):
    xs = [p["diff"] for p in pairs]
    n = len(xs)
    if not n:
        return dict(n=0, status="NO_COMPARABLE_OPPORTUNITIES")
    mean = sum(xs) / n
    sd = math.sqrt(sum((v - mean) ** 2 for v in xs) / (n - 1)) if n > 1 else None
    se = sd / math.sqrt(n) if sd is not None else None
    return dict(n=n, mean_usd=round(mean, 6), total_usd=round(sum(xs), 6), lower_bound_usd=None if se is None else round(mean - z * se, 6), upper_bound_usd=None if se is None else round(mean + z * se, 6),
                positive_share=round(sum(1 for v in xs if v > 0) / n, 4))


def weekly_blocks(pairs):
    blocks = {}
    for p in pairs:
        blocks.setdefault(p["start_ms"] // WEEK, []).append(p["diff"])
    return {k: v for k, v in sorted(blocks.items())}


def evidence_label(n_pairs, prospective_pairs, summary, review_verdict=None):
    if review_verdict in ("CONFIRMED_IMPROVEMENT", "NO_CONFIRMED_IMPROVEMENT", "DEGRADED", "REJECTED"):
        return review_verdict
    if n_pairs == 0:
        return "INSUFFICIENT_EVIDENCE"
    if prospective_pairs >= 1:
        return "PROSPECTIVE_TESTING"
    if n_pairs < 12:
        return "EARLY_OBSERVATION"
    lb = summary.get("lower_bound_usd")
    return "HISTORICAL_SUPPORT" if lb is not None and lb > 0 else "PRELIMINARY_PATTERN"
