"""Read-only view of the public market path (paper-feed marks/funding rates, archived order books) that Central itself settles on.

Quote validity is Central's own `execution.quote` (reused, not re-implemented); this class only adds depth walking and a time-ordered mark iterator.
Every method takes an explicit time `n` and never returns an observation later than `n`, so callers can prove no future data was used."""
from . import liquidity

STALE_MS = 90_000
GAP_MS = 35_000          # Central's own definition of a coverage gap in the mark feed


class MarketData:
    def __init__(self, feed, books, mech):
        self.feed, self.books, self.mech = feed, books, mech

    def marks(self, asset, t0, t1):
        """(t, mark, maximum_venue_leverage) with t0 < t <= t1, oldest first."""
        return self.feed.execute("select t,mark,maximum from marks where c=? and t>? and t<=? order by t", (asset, t0, t1)).fetchall()

    def mark_at(self, asset, n):
        return self.feed.execute("select t,mark,maximum from marks where c=? and t<=? order by t desc limit 1", (asset, n)).fetchone()

    def quote(self, asset, n):
        """Central's own validated top-of-book quote at or before n (or None)."""
        return self.mech["execution"].quote(self.books, asset, n)

    def _depth(self, asset, n):
        row = self.books.execute("select t,seen,depth from books where coin=? and bucket>=? and bucket<=? order by bucket desc limit 1",
                                 (asset, (n - STALE_MS) // 5000, n // 5000)).fetchone()
        return liquidity.decode_depth(row[2]) if row else None

    def execute(self, asset, n, taking_side, qty, min_source, min_fraction=0.5):
        """Fill `qty` at time n. The observation must have been recorded at or after `min_source` (after the decision/trigger) and no later than n.
        Returns dict(qty, px, partial, basis, source, mid) or None. Depth is walked when available; otherwise Central's top-of-book capacity rule applies."""
        q = self.quote(asset, n)
        if not q or q["source"] < min_source or q["seen"] > n:
            return None
        mid = (q["bid"] + q["ask"]) / 2
        slip = self.mech["slippage"]
        book = self._depth(asset, n)
        fill = liquidity.take(book, taking_side, qty, slip, min_fraction) if book else None
        if fill is None:
            cap = q["capacity"]
            got = min(qty, cap)
            if got < min_fraction * qty or got <= 0:
                return None
            fill = dict(qty=got, px=self.mech["execution"].fill(q, taking_side), partial=got < qty * (1 - 1e-9), basis="TOP_OF_BOOK")
        fill.update(source=q["source"], mid=mid, spread=q["ask"] - q["bid"])
        return fill

# Opt-in only. Existing consumers (including Fusion) keep MarketData unchanged.
class _OneBook:
    """Expose only one timestamp-qualified snapshot to pinned Central.quote."""
    def __init__(self, row):
        self.row = row

    def execute(self, sql, args):
        if not sql.lower().startswith("select t,seen,bid,ask,depth from books "):
            raise RuntimeError("unexpected Central quote contract")
        return self

    def fetchone(self):
        return self.row


class AsOfMarket(MarketData):
    def _observed(self, asset, n):
        key = (asset, n)
        if getattr(self, "_book_key", None) != key:
            # Filter by receipt before LIMIT. Never skip a visible thin/invalid
            # book to find a more favorable historical price.
            row = self.books.execute(
                "select t,seen,bid,ask,depth from books where coin=? and bucket between ? and ? "
                "and seen<=? order by bucket desc limit 1",
                (asset, (n - STALE_MS)//5000, n//5000, n)).fetchone()
            self._book_row = row
            self._book_key = key
        return self._book_row

    def quote(self, asset, n):
        row = self._observed(asset, n)
        return self.mech["execution"].quote(_OneBook(row), asset, n)

    def _depth(self, asset, n):
        row = self._observed(asset, n)
        return liquidity.decode_depth(row[4]) if row and self.quote(asset, n) else None
