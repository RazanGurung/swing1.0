"""Read-only view of Central Intelligence's ledger: one Opportunity per entered Central trade, plus Central's own complete leverage trial for it.

Nothing is written here and nothing is recomputed: the leverage vector is what Central's own settlement produced (fees, slippage, hourly funding,
maintenance margin, liquidation and the risk stop are already in each number). Trials Central vetoed, or whose order never opened, are not
opportunities. The ledger is opened with mode=ro and a short transaction; immutable mode is never used because the database is live (WAL)."""
import json

import database as D
from configuration import B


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
        """Return dict(opportunities, outcomes, equity_at, latest_tick_ms, orders_open). All values are copies; the ledger is released immediately."""
        with D.read_only(self.paths.central_ledger) as db:
            have = {r[0] for r in db.execute("select name from sqlite_master where type='table'")}
            if not {"trials", "orders"} <= have:
                return dict(opportunities=[], outcomes=[], ticks=[], latest_tick_ms=None, note="Central has not created trials/orders yet")
            rows = db.execute(
                "select t.coin, t.start, t.context, t.cap, t.entry, t.results, t.done, o.p, o.status, o.entry, o.exit, o.pnl "
                "from trials t join orders o on o.coin=t.coin and o.start=t.start and o.model='Central' "
                "where t.start>=? order by t.start, t.coin limit ?", (since_start_ms, limit)).fetchall()
            ticks = []
            latest = None
            if "ticks" in have:
                ticks = [(r[0], r[1]) for r in db.execute("select t, equity from ticks order by t")]
                latest = ticks[-1][0] if ticks else None
            db.rollback()
        opps, outs = [], []
        for coin, start, context, cap, raw_trial, raw_results, done, p, status, raw_entry, raw_exit, pnl in rows:
            trial = _loads(raw_trial) or {}
            entry = _loads(raw_entry)
            if not entry or trial.get("veto") or p is None:      # vetoed or never opened: Central did not trade, so there is nothing to size
                continue
            opps.append(dict(
                asset=coin, start_ms=int(start), side=int(trial.get("side") or (1 if p > 0.5 else -1)), p=float(p), entry_at_ms=int(entry["at"]),
                entry_px=float(entry["px"]), bid=entry.get("bid"), ask=entry.get("ask"), capacity=entry.get("capacity"), budget_usd=trial.get("budget"),
                stress=entry.get("stress"), range_1h=entry.get("range_1h"), central_cap=trial.get("cap", cap), central_leverage=int(entry.get("leverage", 1)),
                central_margin_usd=float(entry.get("margin", 500)), central_policy=entry.get("policy"), central_samples=entry.get("samples"), context=context,
                central_selected=trial.get("selected"), central_scores=trial.get("scores") or {}))
            vec = _loads(raw_results) or {}
            if done is not None and vec and len(vec) == int(trial.get("cap", cap)):
                ex = _loads(raw_exit) or {}
                outs.append(dict(asset=coin, start_ms=int(start), vector={int(k): float(v) for k, v in vec.items()}, done_ms=int(done),
                                 central_status=status, central_pnl=pnl, central_exit_reason=ex.get("reason")))
        return dict(opportunities=opps, outcomes=outs, ticks=ticks, latest_tick_ms=latest)


def equity_at(ticks, t_ms):
    """Central's recorded account equity at the last tick not after t_ms (None if there was none). Ticks hold JSON like {"Central": 10009.5}."""
    best = None
    for t, raw in ticks:
        if t > t_ms:
            break
        best = raw
    d = _loads(best) if isinstance(best, str) else best
    if isinstance(d, dict):
        v = d.get("Central")
        return float(v) if isinstance(v, (int, float)) else None
    return None


def slot_of(start_ms):
    return start_ms // B
