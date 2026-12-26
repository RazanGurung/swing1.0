"""Read-only view of Central Intelligence's ledger: its trades (opportunities), its own completed results, its skips and the forecasts it published later.

Nothing is written or recomputed. Central's own settlement is already in each recorded pnl (fees, slippage, hourly funding, maintenance margin, liquidation, risk
stop). The ledger is opened with mode=ro and a short transaction; immutable mode is never used because the database is live (WAL)."""
import json

import database as D
from configuration import B, HOLD


def _loads(raw):
    try:
        return json.loads(raw) if raw else None
    except (TypeError, ValueError):
        return None


class CentralSource:
    def __init__(self, paths):
        self.paths = paths

    def available(self):
        return self.paths.central_ledger.exists()

    def read(self, since_start_ms=0, limit=2000):
        """dict(opportunities, outcomes, skips, forecasts, latest_tick_ms). All values are copies; the ledger is released immediately."""
        empty = dict(opportunities=[], outcomes=[], skips=[], forecasts=[], latest_tick_ms=None)
        with D.read_only(self.paths.central_ledger) as db:
            have = {r[0] for r in db.execute("select name from sqlite_master where type='table'")}
            if "orders" not in have:
                return dict(empty, note="Central has not created orders yet")
            trials = {}
            if "trials" in have:
                for r in db.execute("select coin,start,cap,entry,results,done from trials where start>=?", (since_start_ms,)):
                    trials[(r[0], r[1])] = (r[2], _loads(r[3]) or {}, _loads(r[4]) or {}, r[5])
            rows = db.execute("select coin,start,issued,p,registered,status,entry,exit,pnl from orders where model='Central' and start>=? order by start,coin limit ?",
                              (since_start_ms, limit)).fetchall()
            latest = None
            if "ticks" in have:
                r = db.execute("select max(t) from ticks").fetchone()
                latest = r[0] if r else None
            db.rollback()
        opps, outs, skips, fcs = [], [], [], []
        for coin, start, issued, p, registered, status, raw_entry, raw_exit, pnl in rows:
            fcs.append(dict(asset=coin, start_ms=int(start), p=p, issued_ms=issued, available_ms=int(registered if registered is not None else issued)))
            entry = _loads(raw_entry)
            cap, trial, results, done = trials.get((coin, start), (None, {}, {}, None))
            if status in ("open", "closed") and entry and p is not None and not trial.get("veto"):
                opps.append(dict(asset=coin, start_ms=int(start), side=int(trial.get("side") or (1 if p > 0.5 else -1)), p=float(p), entry_at_ms=int(entry["at"]), entry_px=float(entry["px"]),
                                 bid=entry.get("bid"), ask=entry.get("ask"), capacity=entry.get("capacity"), budget_usd=trial.get("budget", entry.get("budget")),
                                 central_leverage=int(entry.get("leverage", 1)), central_margin_usd=float(entry.get("margin", 500)), central_cap=trial.get("cap", cap),
                                 horizon_ms=int(start) + HOLD, vector={int(k): float(v) for k, v in results.items()}, vector_done=done is not None))
                if status == "closed" and pnl is not None:
                    ex = _loads(raw_exit) or {}
                    st = ex.get("settlement") if isinstance(ex.get("settlement"), dict) else {}
                    outs.append(dict(asset=coin, start_ms=int(start), status=status, pnl_usd=float(pnl), exit_at_ms=ex.get("at"), exit_px=ex.get("px"), exit_reason=ex.get("reason"),
                                     funding_usd=st.get("funding_usd"), entry=entry, exit=ex, p=float(p)))
            elif status not in ("pending", "open", "closed"):
                skips.append(dict(asset=coin, start_ms=int(start), p=p, reason=str(status)))
        return dict(opportunities=opps, outcomes=outs, skips=skips, forecasts=fcs, latest_tick_ms=latest)


def later_forecasts(forecasts, asset, opp_start_ms):
    """Forecasts Central published for the NEXT slots of the same asset after this opportunity opened: the only genuine later predictions. Each carries the time it
    became available (when Central registered it), so a rule may use one only after that time."""
    return [dict(p=f["p"], available_ms=f["available_ms"], start_ms=f["start_ms"]) for f in forecasts
            if f["asset"] == asset and opp_start_ms < f["start_ms"] <= opp_start_ms + 2 * B and f["p"] is not None]
