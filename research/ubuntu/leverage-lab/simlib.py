"""Locates the canonical shared financial simulation library (`execution-lab/simulation`, `execution-lab/exits`) and Central's hash-pinned mechanics.

The leverage engine contains NO financial simulator. Margin, fees, slippage, funding and liquidation are Central's (loaded unmodified through `simulation.mechanics`);
every alternative is settled by `simulation.settlement.simulate`. If the library or a pin is missing, settlement is unavailable and nothing is settled: there is no fallback.
`CachedMarket` only memoises read-only market look-ups for one engine run (many scenarios of one opportunity share one price path); it adds no financial logic."""
import json
import os
import sqlite3
import sys
from contextlib import closing, contextmanager
from pathlib import Path


class SimulationUnavailable(Exception):
    pass


def locate(home):
    cands = []
    for env in ("LEVERAGE_EXECUTION_LAB", "FUSION_EXECUTION_LAB"):
        if os.environ.get(env):
            cands.append(Path(os.environ[env]))
    cands += [Path(home) / "execution-lab" / "current", Path(home) / "execution-lab", Path(__file__).resolve().parent.parent / "execution-lab"]
    for c in cands:
        if (c / "simulation" / "settlement.py").is_file() and (c / "exits" / "policies.py").is_file():
            return c
    raise SimulationUnavailable("the shared simulation library was not found; nothing can be settled")


class CachedMarket:
    """Same read-only interface as `simulation.market.MarketData`, with per-run memoisation. Every method still takes an explicit time and never returns a later observation."""

    def __init__(self, inner):
        self.inner = inner
        self.feed, self.books, self.mech = inner.feed, inner.books, inner.mech
        self._c = {}

    def _memo(self, key, fn):
        if key not in self._c:
            if len(self._c) > 20000:
                self._c.clear()
            self._c[key] = fn()
        return self._c[key]

    def marks(self, asset, t0, t1):
        return self._memo(("m", asset, t0, t1), lambda: self.inner.marks(asset, t0, t1))

    def mark_at(self, asset, n):
        return self._memo(("a", asset, n), lambda: self.inner.mark_at(asset, n))

    def quote(self, asset, n):
        return self._memo(("q", asset, n), lambda: self.inner.quote(asset, n))

    def _depth(self, asset, n):
        return self._memo(("d", asset, n), lambda: self.inner._depth(asset, n))

    def execute(self, asset, n, taking_side, qty, min_source, min_fraction=0.5):
        return self._memo(("e", asset, n, taking_side, round(qty, 9), min_source, min_fraction), lambda: self.inner.execute(asset, n, taking_side, qty, min_source, min_fraction))


class Sim:
    def __init__(self, home, central_dir):
        self.root = locate(home)
        if str(self.root) not in sys.path:
            sys.path.append(str(self.root))             # appended: this engine's own modules always win a name clash
        import simulation
        from exits import policies as exit_policies
        from simulation import mechanics, settlement
        from simulation import market as market_mod
        from simulation import position as position_mod
        self.simulation, self.exit_policies = simulation, exit_policies
        self.mechanics, self.settlement, self.market_mod, self.position_mod = mechanics, settlement, market_mod, position_mod
        try:
            self.mech = mechanics.load(central_dir)
        except mechanics.MechanicsUnavailable as e:
            raise SimulationUnavailable(str(e))
        self.exec_proto = json.loads((self.root / "protocols" / "protocol_v1.json").read_text())
        if self.exec_proto["hard_limits"]["max_leverage"] != 20:
            raise SimulationUnavailable("the execution protocol changed the leverage ceiling")

    def rule(self, cfg):
        return self.exit_policies.make(cfg, self.exec_proto)

    @contextmanager
    def feeds(self, feed_db, books_db):
        # Release the rollback-journal read lock before simulation.
        with closing(sqlite3.connect(":memory:")) as snapshot:
            with self.mechanics.feeds(feed_db, books_db) as (live, books):
                if Path(feed_db).stat().st_size > 64*1024*1024:
                    raise RuntimeError("feed exceeds in-memory snapshot budget")
                live.backup(snapshot)
                live.rollback()
                live.close()
                snapshot.execute("PRAGMA query_only=ON")
                yield snapshot, books

    def market(self, feed, books, cached=True):
        m = self.market_mod.MarketData(feed, books, self.mech)
        return CachedMarket(m) if cached else m

    def spec(self, **kw):
        return self.position_mod.PositionSpec(**kw)
