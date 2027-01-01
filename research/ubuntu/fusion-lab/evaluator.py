"""The independent evaluator. READ-ONLY on both Fusion and Central; it writes only its own database (evaluator.db).

Unit of analysis: ONE decision opportunity (asset, 4h slot) matched across portfolios. The 20 leverage alternatives considered for a single trade are never 20 observations.
Evidence is never pooled across classes: only PROSPECTIVE_SHADOW decisions that were paper-traded count towards a conclusion; reconstructions are reported separately.
Conclusions use a moving-block bootstrap on the matched paired differences, Holm correction across the whole comparison family, and a minimum prospective duration."""
import json
import sqlite3
from contextlib import closing

import central_view as cv
import database as D
import stats
from configuration import B, dump

SCHEMA = """
CREATE TABLE IF NOT EXISTS ev_reports(report_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, subject TEXT NOT NULL, versus TEXT NOT NULL, window TEXT NOT NULL, conclusion TEXT NOT NULL, body TEXT NOT NULL,
  UNIQUE(at_ms, subject, versus, window));
CREATE TABLE IF NOT EXISTS ev_runs(run_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, summary TEXT);
"""


def open_eval(path):
    db = sqlite3.connect(str(path), timeout=5.0, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    return db


def outcomes(db, portfolio_id, since_ms=0, until_ms=None):
    """{(asset, slot): row} for every decision of a portfolio. pnl is None while the outcome is unresolved; NO_TRADE resolves to 0 (no exposure) immediately."""
    q = ("SELECT d.asset,d.slot,d.target_ms,d.action,d.side,d.leverage,d.margin_usd,d.provenance,d.no_trade_reason,d.regime,d.p_fused,x.status,x.net_pnl_usd,x.fees_usd,x.funding_usd,x.liquidated,"
         "x.entry_actual_ms,x.exit_ms,x.evidence,p.position_id FROM fusion_decisions d LEFT JOIN fusion_positions p ON p.decision_id=d.decision_id LEFT JOIN fusion_position_results x ON x.position_id=p.position_id "
         "WHERE d.portfolio_id=? AND d.target_ms>=?" + (" AND d.target_ms<=?" if until_ms else "") + " ORDER BY d.target_ms")
    args = (portfolio_id, since_ms) + ((until_ms,) if until_ms else ())
    out = {}
    for r in db.execute(q, args):
        if r["action"] == "NO_TRADE":
            pnl, res = 0.0, True
        elif r["status"] in ("SETTLED", "LIQUIDATED", "NOT_FILLED"):
            pnl, res = r["net_pnl_usd"] or 0.0, True
        else:
            pnl, res = None, False
        out[(r["asset"], r["slot"])] = dict(r, pnl=pnl, resolved=res)
    return out


def central_matched(ledger, since_ms=0):
    out = {}
    for t in cv.central_trades(ledger, since_ms):
        slot = t["target_ms"] // B - 2
        if t["status"] == "closed":
            pnl, res = t["pnl"] or 0.0, True
        elif t["status"] in ("pending", "open"):
            pnl, res = None, False
        else:
            pnl, res = 0.0, True
        out[(t["asset"], slot)] = dict(pnl=pnl, resolved=res, leverage=t["leverage"], target_ms=t["target_ms"], status=t["status"], traded=t["status"] in ("closed", "open"), side=t.get("side"))
    return out


def max_drawdown(curve):
    peak, worst = None, 0.0
    for v in curve:
        peak = v if peak is None else max(peak, v)
        worst = min(worst, (v - peak) / peak if peak else 0.0)
    return -worst


def metrics(out, initial, equity=None):
    """Performance of one outcome set (resolved decisions only)."""
    res = [v for v in out.values() if v["resolved"]]
    traded = [v for v in res if v.get("action") == "TRADE" or v.get("traded")]
    pnls = [v["pnl"] for v in traded]
    wins = [x for x in pnls if x > 0]
    losses = [x for x in pnls if x < 0]
    curve = equity if equity else _curve(res, initial)
    streak = cur = 0
    for x in pnls:
        cur = cur + 1 if x < 0 else 0
        streak = max(streak, cur)
    levs = [v.get("leverage") for v in traded if v.get("leverage")]
    return dict(decisions=len(out), resolved=len(res), unresolved=len(out) - len(res), trades=len(traded), no_trade=len(res) - len(traded), net_pnl=round(sum(pnls), 6), roi=round(sum(pnls) / initial, 6),
                hit_rate=round(len(wins) / len(pnls), 4) if pnls else None, avg_win=round(sum(wins) / len(wins), 4) if wins else None, avg_loss=round(sum(losses) / len(losses), 4) if losses else None,
                profit_factor=round(sum(wins) / -sum(losses), 4) if losses else None, expectancy=round(sum(pnls) / len(pnls), 4) if pnls else None, max_drawdown=round(max_drawdown(curve), 6),
                avg_leverage=round(sum(levs) / len(levs), 3) if levs else None, max_leverage=max(levs) if levs else None, liquidations=sum(1 for v in traded if v.get("liquidated")),
                fees_usd=round(sum(v.get("fees_usd") or 0.0 for v in traded), 4), funding_usd=round(sum(v.get("funding_usd") or 0.0 for v in traded), 6), longest_losing_streak=streak)


def _curve(res, initial):
    eq, out = initial, [initial]
    for v in sorted(res, key=lambda v: v.get("target_ms") or 0):
        if v["pnl"]:
            eq += v["pnl"]
            out.append(eq)
    return out


def paired(a, b, prospective_only=True):
    """Paired differences a-b on the decision opportunities BOTH resolved, chronological. `a` rows must carry provenance when prospective_only."""
    keys = sorted((k for k in a if k in b and a[k]["resolved"] and b[k]["resolved"] and (not prospective_only or a[k].get("provenance") == "PROSPECTIVE_SHADOW")), key=lambda k: (a[k]["target_ms"], k[0]))
    return keys, [a[k]["pnl"] - b[k]["pnl"] for k in keys]


def decompose(a, b, keys):
    """Where did the difference come from? Same / same-side-different-leverage / opposite / only one traded / neither."""
    cats = {}
    for k in keys:
        x, y = a[k], b[k]
        xs = x.get("side") if x.get("action") == "TRADE" else None
        ys = _central_side(y)
        if xs is None and ys is None:
            c = "BOTH_NO_TRADE"
        elif xs is not None and ys is None:
            c = "FUSION_ONLY"
        elif xs is None:
            c = "CENTRAL_ONLY"
        elif xs != ys:
            c = "OPPOSITE_DIRECTION"
        elif x.get("leverage") == y.get("leverage"):
            c = "SAME_TRADE"
        else:
            c = "SAME_DIRECTION_DIFFERENT_LEVERAGE"
        d = cats.setdefault(c, dict(n=0, pnl_fusion=0.0, pnl_other=0.0))
        d["n"] += 1
        d["pnl_fusion"] += x["pnl"]
        d["pnl_other"] += y["pnl"]
    for d in cats.values():
        d["pnl_fusion"], d["pnl_other"], d["difference"] = round(d["pnl_fusion"], 4), round(d["pnl_other"], 4), round(d["pnl_fusion"] - d["pnl_other"], 4)
    return cats


def _central_side(y):
    if y.get("side") is not None and y.get("action"):
        return y["side"] if y["action"] == "TRADE" else None
    return y.get("side") if y.get("traded") else None


def compare(proto, fusion, other, label, initial, seed, central=False):
    """One comparison with block-bootstrap interval, one-sided p-value for 'fusion better', conclusion (before multiplicity correction)."""
    e = proto["evaluation"]
    keys, diffs = paired(fusion, other)
    n = len(diffs)
    out = dict(versus=label, matched=n, mean_difference=round(stats.mean(diffs), 6) if diffs else None, total_difference=round(sum(diffs), 4) if diffs else 0.0, interval=None, p_better=None)
    if n >= e["min_matched_collecting"]:
        ci = stats.block_bootstrap_mean(diffs, e["block"], e["bootstrap_resamples"], e["confidence"], f"{seed}:{label}")
        out["interval"] = [round(ci[0], 6), round(ci[1], 6)] if ci else None
        out["p_better"] = stats.bootstrap_p_le_zero(diffs, e["block"], e["bootstrap_resamples"], f"{seed}:{label}:p") if ci else None
    out["decomposition"] = decompose(fusion, other, keys)
    if keys:
        t0, t1 = fusion[keys[0]]["target_ms"], fusion[keys[-1]]["target_ms"]
        out["prospective_weeks"] = round((t1 - t0) / (7 * 86_400_000), 2)
    else:
        out["prospective_weeks"] = 0.0
    return out


def conclude(proto, cmp, dd_fusion, dd_other, liq_fusion, liq_other):
    """Map one comparison to a conclusion. VALIDATED_IMPROVEMENT requires every frozen requirement; nothing here can be lowered by the learning loop."""
    e = proto["evaluation"]
    n = cmp["matched"]
    if n < e["min_matched_collecting"]:
        return "INSUFFICIENT_EVIDENCE"
    if n < e["min_matched_for_conclusion"] or cmp["interval"] is None:
        return "COLLECTING_EVIDENCE"
    lo, hi = cmp["interval"]
    m = cmp["mean_difference"]
    if hi < 0:
        return "FUSION_UNDERPERFORMING"
    if abs(m) <= e["equivalence_margin_usd"] and lo > -e["equivalence_margin_usd"] and hi < e["equivalence_margin_usd"]:
        return "COMPARABLE"
    if lo > 0:
        ok = (dd_fusion - dd_other) <= e["max_extra_drawdown_fraction"] and (liq_fusion - liq_other) <= e["max_extra_liquidations"] and cmp["prospective_weeks"] >= e["min_prospective_weeks_validated"]
        cmp["validated_requirements"] = dict(interval_above_zero=True, drawdown_not_worse=(dd_fusion - dd_other) <= e["max_extra_drawdown_fraction"], liquidations_not_worse=(liq_fusion - liq_other) <= e["max_extra_liquidations"],
                                            prospective_weeks=cmp["prospective_weeks"], weeks_required=e["min_prospective_weeks_validated"])
        return "VALIDATED_IMPROVEMENT" if ok else "FUSION_OUTPERFORMING"
    return "INCONCLUSIVE"


def passive(feed, asset, t0, t1):
    try:
        a = feed.execute("select mark from marks where c=? and t>=? order by t limit 1", (asset, t0)).fetchone()
        b = feed.execute("select mark from marks where c=? and t<=? order by t desc limit 1", (asset, t1)).fetchone()
        return round(b[0] / a[0] - 1, 6) if a and b else None
    except sqlite3.Error:
        return None


def run(engine, now):
    """Evaluate the primary, frozen baseline and every benchmark against Central; write reports into evaluator.db."""
    proto = engine.proto
    initial = proto["account"]["initial_equity_usd"]
    epoch = engine.meta("epoch_ms", 0)
    primary = engine.meta("primary_portfolio_id", "fusion-primary")
    ev = open_eval(engine.paths.evaluator_db)
    fus = D.open_db(engine.paths.db, readonly=True)
    summary = {}
    try:
        with closing(cv.ro(engine.paths.central_ledger)) as ledger:
            central = central_matched(ledger, epoch)
            cenv = {k: dict(v, action="TRADE" if v["traded"] else "NO_TRADE") for k, v in central.items()}
            portfolios = [r for r in fus.execute("SELECT portfolio_id,kind,policy_id FROM fusion_portfolios")]
            outs = {p["portfolio_id"]: outcomes(fus, p["portfolio_id"], epoch) for p in portfolios}
        try:
            feed = cv.ro(engine.paths.feed_db)
        except sqlite3.Error:
            feed = None
        windows = proto["evaluation"]["windows_hours"]
        family = []
        for wname, hours in list(windows.items()) + [("MATCHED_SINCE_START", None)]:
            since = epoch if hours is None else max(epoch, now - hours * 3_600_000)
            sel = lambda o: {k: v for k, v in o.items() if v["target_ms"] >= since}
            c_sel = sel(cenv)
            rows = {"Central": dict(metrics(c_sel, initial), kind="INCUMBENT")}
            for p in portfolios:
                rows[p["portfolio_id"]] = dict(metrics(sel(outs[p["portfolio_id"]]), initial), kind=p["kind"], policy=p["policy_id"])
            rows["Cash"] = dict(net_pnl=0.0, roi=0.0, kind="BENCHMARK", max_drawdown=0.0)
            if feed:
                for a in ("BTC", "ETH"):
                    rows[f"Passive {a}"] = dict(roi=passive(feed, a, since, now), kind="BENCHMARK", note="unleveraged buy-and-hold over the window")
            comps = []
            prev = engine.meta("previous_primary_portfolio_id")
            plan = []                                   # (subject, [versus...])
            for p in portfolios:
                pid, kind = p["portfolio_id"], p["kind"]
                if pid == primary:
                    v = [("Central", cenv)]
                    if wname == "MATCHED_SINCE_START":
                        v += [(q["portfolio_id"], outs[q["portfolio_id"]]) for q in portfolios if q["portfolio_id"] != primary and (q["kind"] in ("FROZEN", "ABLATION") or q["portfolio_id"] == prev)]
                elif wname == "MATCHED_SINCE_START" and kind == "CHALLENGER":
                    v = [(primary, outs[primary])]
                elif wname == "MATCHED_SINCE_START" and kind == "FROZEN":
                    v = [("Central", cenv)]
                else:
                    v = []
                plan.append((pid, v))
            for pid, versus in plan:
                for label, other in versus:
                    c = compare(proto, sel(outs[pid]), sel(other), label, initial, f"{pid}:{wname}")
                    c["subject"] = pid
                    c["_dd_f"] = rows[pid]["max_drawdown"]
                    c["_dd_o"] = rows[label]["max_drawdown"] if label in rows else 0.0
                    c["_lq_f"] = rows[pid]["liquidations"]
                    c["_lq_o"] = rows[label]["liquidations"] if label in rows else 0
                    comps.append(c)
            # Holm correction across the whole family of one-sided tests of this window
            ps = [c["p_better"] for c in comps if c["p_better"] is not None]
            adj = iter(stats.holm(ps)) if ps else iter([])
            for c in comps:
                c["p_holm"] = next(adj) if c["p_better"] is not None else None
                c["conclusion"] = conclude(proto, c, c.pop("_dd_f"), c.pop("_dd_o"), c.pop("_lq_f"), c.pop("_lq_o"))
                if c["conclusion"] == "VALIDATED_IMPROVEMENT" and (c["p_holm"] is None or c["p_holm"] > proto["evaluation"]["alpha"]):
                    c["conclusion"] = "FUSION_OUTPERFORMING"
                    c["note"] = "interval is above zero but the multiplicity-corrected p-value does not meet alpha"
                family.append((wname, c))
            body = dict(window=wname, since_ms=since, until_ms=now, rows=rows, comparisons=comps, evidence="PROSPECTIVE_SHADOW decisions that were paper-traded; reconstructions are never pooled")
            ev.execute("INSERT OR REPLACE INTO ev_reports(at_ms,subject,versus,window,conclusion,body) VALUES(?,?,?,?,?,?)", (now, "ALL", "ALL", wname, _headline(comps, primary), dump(body)))
            for c in comps:
                ev.execute("INSERT OR REPLACE INTO ev_reports(at_ms,subject,versus,window,conclusion,body) VALUES(?,?,?,?,?,?)", (now, c["subject"], c["versus"], wname, c["conclusion"], dump(c)))
            summary[wname] = _headline(comps, primary)
        ev.execute("INSERT INTO ev_runs(at_ms,summary) VALUES(?,?)", (now, json.dumps(summary)))
        if feed:
            feed.close()
    finally:
        fus.close()
        ev.close()
    return dict(status="OK", conclusions=summary)


def _headline(comps, primary):
    for c in comps:
        if c["subject"] == primary and c["versus"] == "Central":
            return c["conclusion"]
    return "INSUFFICIENT_EVIDENCE"


def latest_reports(path, window=None):
    """Latest stored report per (window, subject, versus), for the publisher and the learning loop."""
    try:
        ev = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=1.0)
    except sqlite3.Error:
        return {}
    ev.row_factory = sqlite3.Row
    out = {}
    try:
        for r in ev.execute("SELECT * FROM ev_reports r WHERE at_ms=(SELECT max(at_ms) FROM ev_reports)"):
            out[(r["window"], r["subject"], r["versus"])] = dict(at_ms=r["at_ms"], conclusion=r["conclusion"], body=json.loads(r["body"]))
    except sqlite3.Error:
        pass
    finally:
        ev.close()
    return out
