"""Future-data poisoning: the executable definition of "no look-ahead".

`PoisonedSources` returns the same stores except that every observation made AVAILABLE after the cutoff is replaced by a value no model could produce by chance. A decision
procedure that depends only on what was available at the cutoff gives the identical answer on the clean and the poisoned stores; one that peeks does not. `poison_test` runs a
callable both ways. The same harness is applied to forecasts, training, regime classification, weighting, correction and portfolio allocation.

A detected look-ahead is recorded as an incident that INVALIDATES the experiment: its results may not be used as evidence."""
from . import config as C


class _Candles:
    def __init__(self, inner, cutoff, delay, factor):
        self.inner, self.cutoff, self.delay, self.factor = inner, cutoff, delay, factor
        self.venue, self.market_type = inner.venue, inner.market_type

    def __getattr__(self, name):                       # pin(), check_generation(), generation ... belong to the wrapped source
        return getattr(self.inner, name)

    def available(self):
        return self.inner.available()

    def rows(self, asset, interval, start_ms=None, end_ms=None):
        for r in self.inner.rows(asset, interval, start_ms, end_ms):
            if r["close_ms"] + 1 + self.delay > self.cutoff:
                r = dict(r, o=r["o"] * self.factor, h=r["h"] * self.factor, l=r["l"] * self.factor, c=r["c"] * self.factor, v=r["v"] * self.factor + 1.0, n=r["n"] + 7, poisoned=True)
            yield r

    def digest(self, *a, **k):
        return self.inner.digest(*a, **k)

    def keys(self):
        return self.inner.keys()


class _Events:
    def __init__(self, inner, cutoff, factor):
        self.inner, self.cutoff, self.factor = inner, cutoff, factor

    def available(self):
        return self.inner.available()

    def books(self, asset, start_ms=None, end_ms=None, asof_ms=None):
        for b in self.inner.books(asset, start_ms, end_ms, None):
            if asof_ms is not None and b["seen"] > asof_ms:
                continue                                            # same availability rule as the real store, applied to the ORIGINAL receipt time
            if b["seen"] > self.cutoff or b["t"] > self.cutoff:
                b = dict(b, bid=str(float(b["bid"]) * self.factor), ask=str(float(b["ask"]) * self.factor), poisoned=True)
            yield b

    def trades(self, asset, start_ms=None, end_ms=None, asof_ms=None):
        for t in self.inner.trades(asset, start_ms, end_ms, None):
            if asof_ms is not None and t["seen"] > asof_ms:
                continue
            if t["seen"] > self.cutoff or t["t"] > self.cutoff:
                t = dict(t, px=str(float(t["px"]) * self.factor), poisoned=True)
            yield t


class _Feed:
    def __init__(self, inner, cutoff, factor):
        self.inner, self.cutoff, self.factor = inner, cutoff, factor

    def available(self):
        return self.inner.available()

    def marks(self, asset, start_ms=None, end_ms=None, asof_ms=None):
        for m in self.inner.marks(asset, start_ms, end_ms, None):
            if asof_ms is not None and m["t"] > asof_ms:
                continue
            if m["t"] > self.cutoff:
                m = dict(m, mark=m["mark"] * self.factor, oracle=m["oracle"] * self.factor, poisoned=True)
            yield m

    def rates(self, asset, start_ms=None, end_ms=None, asof_ms=None):
        for r in self.inner.rates(asset, start_ms, end_ms, None):
            if asof_ms is not None and r["seen"] > asof_ms:
                continue
            if r["seen"] > self.cutoff:
                r = dict(r, rate=r["rate"] * self.factor + 0.001, poisoned=True)
            yield r


class PoisonedSources:
    def __init__(self, sources, cutoff_ms, protocol):
        f = protocol["leakage"]["poison_factor"]
        self.paths = sources.paths
        self.candles = _Candles(sources.candles, int(cutoff_ms), protocol["availability"]["candle_available_delay_ms"], f)
        self.events = _Events(sources.events, int(cutoff_ms), f)
        self.feed = _Feed(sources.feed, int(cutoff_ms), f)

    def status(self):
        return dict(candles=self.candles.available(), events=self.events.available(), feed=self.feed.available())


def poison_test(fn, sources, cutoff_ms, protocol, experiment_id=None):
    """`fn(pit)` receives a PointInTime view and returns a JSON-able result. Returns dict(ok, clean, poisoned, clean_digest, poisoned_digest)."""
    from .access import PointInTime
    clean = fn(PointInTime(sources, cutoff_ms, protocol, experiment_id))
    poisoned = fn(PointInTime(PoisonedSources(sources, cutoff_ms, protocol), cutoff_ms, protocol, experiment_id))
    dc, dp = C.digest(clean), C.digest(poisoned)
    return dict(ok=dc == dp, clean_digest=dc, poisoned_digest=dp, clean=clean, poisoned=poisoned)


def poison_test_raw(fn, sources, cutoff_ms, protocol):
    """For code that reads the stores directly instead of through a PointInTime view: `fn(sources)`. Exists to prove the harness catches a peeking procedure."""
    clean = fn(sources)
    poisoned = fn(PoisonedSources(sources, cutoff_ms, protocol))
    dc, dp = C.digest(clean), C.digest(poisoned)
    return dict(ok=dc == dp, clean_digest=dc, poisoned_digest=dp)


def record_lookahead(db, now, experiment_id, ref, detail):
    """An incident that invalidates the experiment."""
    from . import db as DB
    DB.incident(db, now, "LOOKAHEAD_DETECTED", ref, detail, experiment_id, invalidates=True)


def is_invalidated(db, experiment_id):
    return db.execute("SELECT 1 FROM rp_incidents WHERE experiment_id=? AND invalidates=1 LIMIT 1", (experiment_id,)).fetchone() is not None
