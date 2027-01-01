"""The only door through which a historical decision may read market data.

A `PointInTime` view is bound to one decision cutoff. It answers with observations whose AVAILABILITY time is at or before the cutoff and nothing else:
  * candles    available at close + the protocol delay
  * books      received (`seen`) by the cutoff
  * trades     received by the cutoff
  * marks      stamped at receipt, so stamped by the cutoff
  * funding    stored (`seen`) by the cutoff
An open-ended read is filtered silently. An EXPLICIT request that reaches beyond the cutoff is a look-ahead attempt: it raises `FutureAccessError` and records an incident that
invalidates the experiment. The cutoff can only move forward. Everything a decision read is hashed into an input manifest, so the decision can be reproduced and audited.
Time is never read from the wall clock here and nothing is patched globally."""
from . import config as C
from .sources import candle_available_ms, content_digest


class FutureAccessError(Exception):
    pass


class CutoffError(Exception):
    pass


class PointInTime:
    def __init__(self, sources, cutoff_ms, protocol, experiment_id=None, on_violation=None, training_cutoff_ms=None):
        self.sources = sources
        self.delay = protocol["availability"]["candle_available_delay_ms"]
        self.cutoff = int(cutoff_ms)
        self.training_cutoff = int(training_cutoff_ms) if training_cutoff_ms is not None else None
        self.experiment_id = experiment_id
        self.on_violation = on_violation
        self._reads = {}

    # ---- time -------------------------------------------------------------------------------------------------------------------
    def advance(self, cutoff_ms):
        """Move the cutoff forward (a new decision). Moving it back would let a later decision re-read what an earlier one never could."""
        cutoff_ms = int(cutoff_ms)
        if cutoff_ms < self.cutoff:
            raise CutoffError(f"the cutoff may not move backwards ({cutoff_ms} < {self.cutoff})")
        if cutoff_ms != self.cutoff:
            self.cutoff = cutoff_ms
            self._reads = {}
        return self

    def _violate(self, kind, detail):
        if self.on_violation is not None:
            self.on_violation(kind, detail, self.cutoff, self.experiment_id)
        raise FutureAccessError(f"{kind}: {detail}")

    def candle_available(self, interval, open_ms):
        return candle_available_ms(interval, open_ms, self.delay)

    def latest_open(self, interval):
        """Open time of the newest candle a decision at the cutoff may use."""
        t = C.grid_start(interval, self.cutoff - self.delay)
        while C.close_ms(interval, t) + 1 + self.delay > self.cutoff:
            t = C.grid_start(interval, t - 1)
        return t

    # ---- reads ------------------------------------------------------------------------------------------------------------------
    def candles(self, asset, interval, start_ms=None, end_ms=None):
        if end_ms is not None and self.candle_available(interval, C.grid_start(interval, end_ms)) > self.cutoff:
            self._violate("FUTURE_CANDLE_REQUEST", f"{asset} {interval} candle opening {C.iso(C.grid_start(interval, end_ms))} is not available until "
                          f"{C.iso(self.candle_available(interval, C.grid_start(interval, end_ms)))}, after the cutoff {C.iso(self.cutoff)}")
        hi = (None if interval == "1M" else self.latest_open(interval)) if end_ms is None else C.grid_start(interval, end_ms)
        # availability is the candle's OWN close (a native monthly candle is not a calendar month), plus the protocol delay
        rows = [r for r in self.sources.candles.rows(asset, interval, start_ms, hi) if r["close_ms"] + 1 + self.delay <= self.cutoff]
        self._note("candles", asset, interval, [[r["open_ms"], r["close_ms"], r["o"], r["h"], r["l"], r["c"], r["v"], r["n"]] for r in rows], rows[0]["open_ms"] if rows else None, rows[-1]["open_ms"] if rows else None)
        return rows

    def _guard_window(self, kind, asset, end_ms):
        if end_ms is not None and end_ms > self.cutoff:
            self._violate(kind, f"{asset} observations up to {C.iso(end_ms)} requested at cutoff {C.iso(self.cutoff)}")

    def books(self, asset, start_ms=None, end_ms=None):
        self._guard_window("FUTURE_BOOK_REQUEST", asset, end_ms)
        rows = [b for b in self.sources.events.books(asset, start_ms, end_ms, asof_ms=self.cutoff) if b["t"] <= self.cutoff]
        self._note("books", asset, "books", [[b["t"], b["seen"], b["bid"], b["ask"]] for b in rows], rows[0]["t"] if rows else None, rows[-1]["t"] if rows else None)
        return rows

    def trades(self, asset, start_ms=None, end_ms=None):
        self._guard_window("FUTURE_TRADE_REQUEST", asset, end_ms)
        rows = [t for t in self.sources.events.trades(asset, start_ms, end_ms, asof_ms=self.cutoff) if t["t"] <= self.cutoff]
        self._note("trades", asset, "trades", [[t["t"], t["tid"], t["px"], t["sz"]] for t in rows], rows[0]["t"] if rows else None, rows[-1]["t"] if rows else None)
        return rows

    def marks(self, asset, start_ms=None, end_ms=None):
        self._guard_window("FUTURE_MARK_REQUEST", asset, end_ms)
        rows = list(self.sources.feed.marks(asset, start_ms, end_ms, asof_ms=self.cutoff))
        self._note("marks", asset, "marks", [[m["t"], m["mark"], m["oracle"]] for m in rows], rows[0]["t"] if rows else None, rows[-1]["t"] if rows else None)
        return rows

    def funding(self, asset, start_ms=None, end_ms=None):
        self._guard_window("FUTURE_FUNDING_REQUEST", asset, end_ms)
        rows = list(self.sources.feed.rates(asset, start_ms, end_ms, asof_ms=self.cutoff))
        self._note("funding", asset, "funding", [[r["hour"], r["seen"], r["rate"]] for r in rows], rows[0]["hour"] if rows else None, rows[-1]["hour"] if rows else None)
        return rows

    # ---- the input manifest -----------------------------------------------------------------------------------------------------
    def _note(self, kind, asset, label, rows, first, last):
        key = (kind, asset, label)
        d, n = content_digest(rows)
        prev = self._reads.get(key)
        # several reads of one series inside a decision are merged: the manifest records the widest range and a digest of the digests
        self._reads[key] = dict(kind=kind, asset=asset, series=label, first_ms=first if prev is None or prev["first_ms"] is None else (min(first, prev["first_ms"]) if first is not None else prev["first_ms"]),
                                last_ms=last if prev is None or prev["last_ms"] is None else (max(last, prev["last_ms"]) if last is not None else prev["last_ms"]),
                                n=n + (prev["n"] if prev else 0), digest=d if prev is None else C.sha((prev["digest"] + d).encode()))

    def manifest(self):
        reads = sorted(self._reads.values(), key=lambda r: (r["kind"], r["asset"], r["series"]))
        body = dict(cutoff_ms=self.cutoff, cutoff=C.iso(self.cutoff), training_cutoff_ms=self.training_cutoff, candle_delay_ms=self.delay, reads=reads)
        body["manifest_id"] = "IM-" + C.digest(body)[:20]
        return body

    def record_manifest(self, db, now):
        """Persist the manifest (a reference list with digests, no market data). Idempotent."""
        m = self.manifest()
        n = sum(r["n"] for r in m["reads"])
        db.execute("INSERT OR IGNORE INTO rp_manifests VALUES(?,?,?,?,?,?,?,?,?,?,?)", (m["manifest_id"], "DECISION_INPUT", "point_in_time", None, None, None, self.cutoff, n,
                   C.digest(m["reads"]), C.dump(m), int(now)))
        return m["manifest_id"]
