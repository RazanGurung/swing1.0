"""Read-only adapters over JEV's canonical market stores. Nothing here copies, writes or caches market data beyond one in-process read of the active hot snapshot.

* Candles   jev-lab/history  (history.sqlite: `cold` archive + `hot` index over the pinned v2 snapshot). The snapshot/archive reader is the history lab's own `read`/`validate`,
            loaded unmodified, so replay and production parse the same bytes the same way.
* Events    market-archive/state/events.db  (books, trades) stamped at receipt.
* Feed      paper-feed/state/feed.db        (marks/oracle stamped at receipt, hourly funding rates).

Every observation keeps three different times: the market EVENT time, the time JEV could first have USED it (`available_ms`) and the time JEV first STORED it (`first_seen_ms`).
A historical download is never treated as having been available at its market timestamp: candle availability follows the protocol's close-plus-delay rule."""
import hashlib
import heapq
import importlib.util
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from .config import close_ms, dump

_HISTORY_MOD = None


def history_module(lab_dir=None):
    """The history lab's source file, loaded under a private name (its module name would clash with other labs)."""
    global _HISTORY_MOD
    if _HISTORY_MOD is None:
        here = Path(__file__).resolve().parents[2]
        for cand in ([Path(lab_dir) / "history.py"] if lab_dir else []) + [here / "jev-lab" / "history" / "history.py"]:
            if cand.is_file():
                spec = importlib.util.spec_from_file_location("replay_reused_history", cand)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                _HISTORY_MOD = mod
                break
        else:
            raise FileNotFoundError("the history lab's history.py was not found")
    return _HISTORY_MOD


def ro(path, timeout=1.0):
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(str(p))
    # as_uri() percent-encodes and writes an absolute Windows path as file:///C:/..., which `file:C:/...?mode=ro` (the older spelling) is not; both resolve identically on POSIX
    db = sqlite3.connect(f"{p.resolve().as_uri()}?mode=ro", uri=True, timeout=timeout)
    db.execute("PRAGMA query_only=ON")
    return db


class SourceUnavailable(Exception):
    pass


class GenerationChanged(SourceUnavailable):
    """The canonical store no longer matches the input generation a replay was pinned to. The replay stops; it never silently reads a mixed generation."""


def content_digest(rows):
    h = hashlib.sha256()
    n = 0
    for r in rows:
        h.update(dump(r).encode())
        h.update(b"\n")
        n += 1
    return h.hexdigest(), n


# ---- candles --------------------------------------------------------------------------------------------------------------------------
class CandleSource:
    """Merged view of the canonical candle store. `interval` is JEV's own label (1m ... 1M). Rows are dicts:
    open_ms, close_ms, o, h, l, c, v, n, origin ('hot' or the archive tag), first_seen_ms, revision."""

    def __init__(self, history_dir, venue=None, market_type="PERPETUAL", lab_dir=None):
        self.dir = Path(history_dir)
        self.state = self.dir / "state"
        self.db_path = self.state / "history.sqlite"
        self.venue = venue or "UNRECORDED"
        self.market_type = market_type
        self.h = history_module(lab_dir or self.dir)
        self._hot = None
        self._saved = None
        self._active = None
        self.generation = None                   # the input generation this reader is pinned to (see pin)

    def available(self):
        return self.db_path.is_file()

    def _load_hot(self):
        if self._hot is not None:
            return
        self._hot, self._saved = {}, None
        with closing(ro(self.db_path)) as db:
            act = db.execute("select name,saved from active where id=1").fetchone() if db.execute("select 1 from sqlite_master where name='active'").fetchone() else None
        if not act:
            return
        pin = self.state / act[0]
        if not pin.is_file():
            raise SourceUnavailable(f"active snapshot {act[0]} is missing")
        for saved, key, rows in self.h.read(pin):
            if saved != act[1]:
                raise SourceUnavailable("the active snapshot changed while reading")
            self._hot[key] = rows
        self._saved, self._active = act[1], act[0]

    # ---- input generation ---------------------------------------------------------------------------------------------------------
    def _db_state(self):
        """(active snapshot name, its save time, number of cold rows first stored at or before the pinned `seen` limit) as the store holds them now."""
        with closing(ro(self.db_path)) as db:
            act = (db.execute("select name,saved from active where id=1").fetchone() if db.execute("select 1 from sqlite_master where name='active'").fetchone() else None) or (None, None)
            limit = self.generation["cold_max_seen"] if self.generation else db.execute("select coalesce(max(seen),0) from cold").fetchone()[0]
            count = db.execute("select count(*) from cold where coalesce(seen,0)<=?", (limit,)).fetchone()[0]
        return act[0], act[1], limit, count

    def pin(self):
        """Pin ONE consistent input generation: the active hot snapshot (name and save time) plus the cold archive as it stands now. Cold rows stored after this point (the live collector keeps
        appending) are filtered out by their `seen` stamp, so a long replay never combines an old hot snapshot with a newer cold generation; a snapshot swap, or a cold row that was replaced or
        removed, is detected by `check_generation` and fails safely. The generation id goes into every manifest and checkpoint."""
        self._hot = None
        self.generation = None
        self._load_hot()
        name, saved, limit, count = self._db_state()
        self.generation = dict(active=name, saved=saved, cold_max_seen=limit, cold_rows=count)
        self.generation["id"] = hashlib.sha256(dump(self.generation).encode()).hexdigest()[:16]
        return dict(self.generation)

    def check_generation(self):
        """Raises GenerationChanged if the pinned generation is no longer exactly what the store holds. Cheap checks run on every read; this full check runs at checkpoints and on resume."""
        if self.generation is None:
            return self.pin()
        name, saved, limit, count = self._db_state()
        g = self.generation
        if (name, saved) != (g["active"], g["saved"]):
            raise GenerationChanged(f"the active hot snapshot changed from {g['active']} to {name}; the replay is pinned to generation {g['id']}")
        if count != g["cold_rows"]:
            raise GenerationChanged(f"the cold archive no longer holds the {g['cold_rows']} rows of generation {g['id']} (now {count}): a pinned row was replaced or removed")
        return dict(g)

    def _quick_check(self):
        if self.generation is None:
            self.pin()
            return
        with closing(ro(self.db_path)) as db:
            act = (db.execute("select name,saved from active where id=1").fetchone() if db.execute("select 1 from sqlite_master where name='active'").fetchone() else None) or (None, None)
        if tuple(act) != (self.generation["active"], self.generation["saved"]):
            raise GenerationChanged(f"the active hot snapshot changed from {self.generation['active']} to {act[0]} during the replay")

    def keys(self):
        self._quick_check()
        with closing(ro(self.db_path)) as db:
            cold = {r[0] for r in db.execute("select distinct k from cold where coalesce(seen,0)<=?", (self.generation["cold_max_seen"],))}
        return sorted(cold | set(self._hot))

    def _cold(self, key, lo=None, hi=None):
        sql, args = "select t,row,source,seen from cold where k=? and coalesce(seen,0)<=?", [key, self.generation["cold_max_seen"]]
        if lo is not None:
            sql, args = sql + " and t>=?", args + [lo]
        if hi is not None:
            sql, args = sql + " and t<=?", args + [hi]
        with closing(ro(self.db_path)) as db:
            for t, raw, src, seen in db.execute(sql + " order by t", args):
                yield t, json.loads(raw), src, seen

    def rows(self, asset, interval, start_ms=None, end_ms=None):
        """Candles with open time in [start_ms, end_ms], oldest first, streamed (constant memory beyond the already loaded hot index). A timestamp present in both stores is
        yielded once from each (hot first), so duplicates and conflicts stay visible to the caller."""
        self._quick_check()
        key = f"{asset}:{interval}"
        hot = ((t, r, "hot", self._saved) for t, r in sorted(self._hot.get(key, {}).items()) if (start_ms is None or t >= start_ms) and (end_ms is None or t <= end_ms))
        cold = ((t, r, src or "archive", seen) for t, r, src, seen in self._cold(key, start_ms, end_ms))
        for t, r, origin, seen in heapq.merge(hot, cold, key=lambda x: (x[0], x[2] != "hot")):
            yield dict(asset=asset, interval=interval, open_ms=r[0], close_ms=r[1], o=float(r[2]), h=float(r[3]), l=float(r[4]), c=float(r[5]), v=float(r[6]), n=int(r[7]),
                       origin=origin, first_seen_ms=seen, revision=0, venue=self.venue, market_type=self.market_type)

    def digest(self, asset, interval, start_ms=None, end_ms=None):
        return content_digest(([r[k] for k in ("open_ms", "close_ms", "o", "h", "l", "c", "v", "n")] for r in self.rows(asset, interval, start_ms, end_ms)))


def candle_available_ms(interval, open_ms, delay_ms):
    """When a decision may first use the candle: its last millisecond plus one, plus the protocol delay."""
    return close_ms(interval, open_ms) + 1 + delay_ms


# ---- books / trades / marks / funding ---------------------------------------------------------------------------------------------------
class EventSource:
    def __init__(self, events_db):
        self.path = Path(events_db)

    def available(self):
        return self.path.is_file()

    def books(self, asset, start_ms=None, end_ms=None, asof_ms=None):
        """Book snapshots whose EVENT time t is in range and that had been RECEIVED (`seen`) by `asof_ms`. depth stays a compressed blob (never decoded or copied here)."""
        sql, args = "select coin,bucket,t,seen,bid,ask,depth from books where coin=?", [asset]
        if start_ms is not None:
            sql, args = sql + " and t>=?", args + [start_ms]
        if end_ms is not None:
            sql, args = sql + " and t<=?", args + [end_ms]
        if asof_ms is not None:
            sql, args = sql + " and seen<=?", args + [asof_ms]
        with closing(ro(self.path)) as db:
            for r in db.execute(sql + " order by t", args):
                yield dict(asset=r[0], bucket=r[1], t=r[2], seen=r[3], bid=r[4], ask=r[5], depth=r[6])

    def trades(self, asset, start_ms=None, end_ms=None, asof_ms=None):
        sql, args = "select coin,t,tid,seen,side,px,sz,initial from trades where coin=?", [asset]
        if start_ms is not None:
            sql, args = sql + " and t>=?", args + [start_ms]
        if end_ms is not None:
            sql, args = sql + " and t<=?", args + [end_ms]
        if asof_ms is not None:
            sql, args = sql + " and seen<=?", args + [asof_ms]
        with closing(ro(self.path)) as db:
            for r in db.execute(sql + " order by t,tid", args):
                yield dict(asset=r[0], t=r[1], tid=r[2], seen=r[3], side=r[4], px=r[5], sz=r[6], initial=r[7])


class FeedSource:
    def __init__(self, feed_db):
        self.path = Path(feed_db)

    def available(self):
        return self.path.is_file()

    def marks(self, asset, start_ms=None, end_ms=None, asof_ms=None):
        """Marks and oracles are stamped at receipt, so t is both the event time and the availability time."""
        hi = end_ms if asof_ms is None else (asof_ms if end_ms is None else min(end_ms, asof_ms))
        sql, args = "select c,t,mark,oracle,maximum from marks where c=?", [asset]
        if start_ms is not None:
            sql, args = sql + " and t>=?", args + [start_ms]
        if hi is not None:
            sql, args = sql + " and t<=?", args + [hi]
        with closing(ro(self.path)) as db:
            for r in db.execute(sql + " order by t", args):
                yield dict(asset=r[0], t=r[1], mark=r[2], oracle=r[3], maximum=r[4])

    def rates(self, asset, start_ms=None, end_ms=None, asof_ms=None):
        """Hourly funding: h is the settlement hour, seen is when JEV stored it (the earliest it can have been used)."""
        sql, args = "select c,h,source,seen,rate from rates where c=?", [asset]
        if start_ms is not None:
            sql, args = sql + " and h>=?", args + [start_ms]
        if end_ms is not None:
            sql, args = sql + " and h<=?", args + [end_ms]
        if asof_ms is not None:
            sql, args = sql + " and seen<=?", args + [asof_ms]
        with closing(ro(self.path)) as db:
            for r in db.execute(sql + " order by h", args):
                yield dict(asset=r[0], hour=r[1], source=r[2], seen=r[3], rate=r[4])


class Sources:
    """The set of canonical stores for one home directory; any of them may be missing (reported, never faked)."""

    def __init__(self, paths, venue=None):
        self.paths = paths
        self.candles = CandleSource(paths.history_dir, venue=venue)
        self.events = EventSource(paths.events_db)
        self.feed = FeedSource(paths.feed_db)
        self.recovered = None
        self.funding = self.feed
        rec = getattr(paths, "recovered_db", None)
        if rec is not None and Path(rec).is_file():             # the one-time Hyperliquid extension, read-only; absent => exactly the canonical behaviour
            from . import recovered as R
            self.recovered = R.RecoveredHistory(rec)
            self.candles = R.MergedCandles(self.candles, self.recovered)
            self.funding = R.RecoveredFunding(self.recovered, self.feed)

    def status(self):
        return dict(candles=self.candles.available(), events=self.events.available(), feed=self.feed.available())
