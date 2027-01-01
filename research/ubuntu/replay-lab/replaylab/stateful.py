"""Chronological, stateful historical accounting over many chunks (weeks), on top of the existing runner.

The runner already keeps ONE Fusion account per portfolio in the experiment's isolated Fusion database and runs the real decision pipeline slot by slot. What it did not have is a driver that
  * advances through a long range in chunks (a weekly boundary is where members are refitted) WITHOUT resetting the account, the open positions or the drawdown history;
  * proves at every boundary that nothing was reset (the snapshot at the end of a chunk equals the state the next chunk starts from);
  * resumes deterministically after an interruption (decisions and outcomes are written once, and every finished chunk is an append-only event of the experiment);
  * reports the evaluation modes SEPARATELY and never adds them together.

It adds no market data, no settlement mechanics and no decision logic. Evidence levels are never upgraded: a candle-only range stays LEVEL_1_CANDLE and cannot confirm a correction."""
import json

from . import db as DB

VERSION = "stateful-replay-v1"
WEEK_SLOTS = 42


def chunks(first, last, size=WEEK_SLOTS):
    a = first
    while a <= last:
        b = min(a + size - 1, last)
        yield a, b
        a = b + 1


def snapshot(exp):
    """The state every portfolio carries across a boundary, from the ledger alone."""
    out = {}
    for p in exp.eng.active_portfolios():
        pid = p["portfolio_id"]
        acct = exp.kit.PF.replay(exp.eng.sim, exp.eng.db, pid, p["initial_equity_usd"])
        opens = [r[0] for r in exp.eng.db.execute("SELECT position_id FROM fusion_positions p WHERE portfolio_id=? AND NOT EXISTS(SELECT 1 FROM fusion_position_results x WHERE x.position_id=p.position_id AND x.status IN ('SETTLED','LIQUIDATED'))", (pid,))]
        peak = max([p["initial_equity_usd"]] + [r[0] for r in exp.eng.db.execute("SELECT equity_usd FROM fusion_equity WHERE portfolio_id=?", (pid,))])
        out[pid] = dict(equity=round(acct.equity(), 6), cash=round(acct.cash, 6), realized=round(acct.realized, 6), open_positions=sorted(opens), peak_equity=round(peak, 6))
    return out


def _done(exp):
    return {(d["slots"][0], d["slots"][1]) for d in (json.loads(r[0]) for r in exp.rdb.execute("SELECT detail FROM rp_experiment_events WHERE experiment_id=? AND state='CHUNK_FINISHED'", (exp.exp_id,)))}


def run_continuous(exp, first, last, size=WEEK_SLOTS, refit=None, stop_after=None, budget_events=1_000_000):
    """Run [first, last] chunk by chunk. `refit(chunk_first_slot)` is called before each NEW chunk (training cutoff = that slot's time; the member provider must refit only on earlier data).
    A chunk already finished is skipped: its decisions are in the ledger. `stop_after` simulates an interruption after that many new chunks."""
    done = _done(exp)
    report = dict(version=VERSION, chunks=[], resumed=[], boundary_checks=[])
    new = 0
    prev = None
    final = last
    for a, b in chunks(first, final, size):
        if (a, b) in done:
            report["resumed"].append((a, b))
            continue
        if stop_after is not None and new >= stop_after:
            report["interrupted_before"] = (a, b)
            break
        before = snapshot(exp)
        if prev is not None:
            report["boundary_checks"].append(dict(before_chunk=(a, b), state_matches_previous_end=before == prev))     # a reset anywhere would show here
        if refit is not None:
            refit(a)
        out = exp.run(a, b, budget_events=budget_events, drain=(b == final))                       # only the final chunk drains; every earlier boundary leaves open positions open
        if not out.get("finished", True):
            report["paused_in"] = (a, b)
            break
        prev = snapshot(exp)
        with DB.tx(exp.rdb):
            exp._event("CHUNK_FINISHED", dict(slots=[a, b], end_state=prev, chain=out.get("chain")))
        report["chunks"].append(dict(slots=(a, b), events=out.get("events"), end_state=prev))
        new += 1
    return report


# ---- the evaluation modes, kept apart --------------------------------------------------------------------------------------------------------------------------------------------
def _drawdown(series):
    peak, worst = None, 0.0
    for v in series:
        peak = v if peak is None else max(peak, v)
        worst = max(worst, (peak - v) / peak if peak else 0.0)
    return worst


def report(exp, primary="fusion-primary", comparator="fusion-frozen-baseline"):
    """Five separate views. Nothing here sums one view into another and nothing upgrades the evidence level."""
    db, rdb = exp.eng.db, exp.rdb
    summary = exp.summary()
    out = dict(version=VERSION, evaluation_modes={}, never_combined=True)
    out["evaluation_modes"]["opportunity_level"] = dict(note="independent bounded settlements per decision; not an account", by_portfolio={pid: v["by_level"] for pid, v in summary.items()})
    sp = {}
    for pid, v in summary.items():
        eq = [r[0] for r in db.execute("SELECT equity_usd FROM fusion_equity WHERE portfolio_id=? ORDER BY at_ms", (pid,))]
        res = [r[0] for r in db.execute("SELECT reserved_usd FROM fusion_equity WHERE portfolio_id=? ORDER BY at_ms", (pid,))]
        init = next((p["initial_equity_usd"] for p in exp.eng.active_portfolios() if p["portfolio_id"] == pid), None)
        sp[pid] = dict(final_equity_usd=v["equity_conservative_usd"], realized_usd=v["realized_conservative_usd"], initial_equity_usd=init, equity_points=len(eq), max_drawdown_fraction=_drawdown(eq) if eq else None,
                       mean_capital_utilisation=(sum(r / e for r, e in zip(res, eq) if e) / len(eq)) if eq else None, trades=v["trades"], decisions=v["decisions"],
                       basis="conservative candle-bounded estimate" if "LEVEL_1_CANDLE" in v["by_level"] else "see evidence levels")
    out["evaluation_modes"]["stateful_portfolio"] = sp
    rows = {}
    for pid in (primary, comparator):
        rows[pid] = {(r["asset"], r["slot"]): dict(r) for r in db.execute("SELECT asset,slot,action,leverage,side FROM fusion_decisions WHERE portfolio_id=?", (pid,))}
    both = sorted(set(rows[primary]) & set(rows[comparator]))
    differ = [k for k in both if (rows[primary][k]["action"], rows[primary][k]["leverage"], rows[primary][k]["side"]) != (rows[comparator][k]["action"], rows[comparator][k]["leverage"], rows[comparator][k]["side"])]
    out["evaluation_modes"]["matched_decisions"] = dict(matched=len(both), different_decisions=len(differ), identical_decisions=len(both) - len(differ), comparator=comparator,
                                                         note="the same asset and slot in both portfolios; settled differences are read from the opportunity view for the differing slots only")
    spans = {}
    for r in db.execute("SELECT d.portfolio_id,d.asset,d.slot,p.opened_ms,p.horizon_ms FROM fusion_positions p JOIN fusion_decisions d ON d.decision_id=p.decision_id WHERE d.portfolio_id=? ORDER BY d.asset,p.opened_ms", (primary,)):
        spans.setdefault(r["asset"], []).append((r["opened_ms"], r["horizon_ms"]))
    kept = 0
    for asset, sp_ in spans.items():
        end = -1
        for s, e in sp_:
            if s >= end:
                kept += 1
                end = e
    total = sum(len(v) for v in spans.values())
    out["evaluation_modes"]["non_overlapping"] = dict(positions=total, non_overlapping=kept, overlapped_removed=total - kept, basis="earliest position per asset whose window does not overlap an earlier kept one")
    levels = {r[0]: r[1] for r in rdb.execute("SELECT evidence_level,count(*) FROM rp_decisions WHERE experiment_id=? GROUP BY evidence_level", (exp.exp_id,))}
    unresolved = rdb.execute("SELECT count(*) FROM rp_outcomes WHERE experiment_id=? AND outcome_class LIKE 'UNRESOLVED%'", (exp.exp_id,)).fetchone()[0]
    out["evaluation_modes"]["evidence_completeness"] = dict(decisions_by_evidence_level=levels, unresolved_outcomes=unresolved, confirmable=False if set(levels) <= {"LEVEL_1_CANDLE"} else None,
                                                             note="a candle-only range can reject or support a diagnosis; it can never confirm a correction")
    return out
