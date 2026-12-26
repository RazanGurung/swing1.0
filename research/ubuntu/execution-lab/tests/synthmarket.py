"""Synthetic public market for tests: marks, hourly funding rates and archived books in the real schemas, plus Central's real (unmodified) code.
Never touches production data."""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from simulation import mechanics  # noqa: E402
from simulation.market import MarketData  # noqa: E402

# Central's own mechanics are reused unmodified and verified against their pinned hashes (mechanics.load fails closed on any mismatch).
# In the repository they are a sibling lab; in an installed release the installer exposes a read-only copy of the three pinned files here.
CENTRAL_SRC = Path(os.environ["EXECUTION_TEST_CENTRAL"]) if os.environ.get("EXECUTION_TEST_CENTRAL") else HERE.parents[1] / "central-lab"
B = 14_400_000
H = 3_600_000
T0 = 118_056 * B
MIN = 60_000


def deflate(obj):
    c = zlib.compressobj(wbits=-15)
    return c.compress(json.dumps(obj).encode()) + c.flush()


def levels(mid, half, n, size, step):
    bids = [dict(px=mid - half - i * step, sz=size) for i in range(n)]
    asks = [dict(px=mid + half + i * step, sz=size) for i in range(n)]
    return [bids, asks]


class Market:
    """paths: {asset: callable(t_ms) -> mid}. marks every 30 s, books every 10 s, funding every hour. `drop_marks` = [(a, b)] windows with no marks."""

    def __init__(self, paths, t_start=T0 - H, t_end=T0 + 3 * B, rate=0.0001, drop_marks=(), drop_books=(), book_size=None, maximum=40, funding=True, half=0.5, depth_levels=6):
        self.tmp = Path(tempfile.mkdtemp(prefix="exec-sim-"))
        self.central = self.tmp / "central-lab"
        self.central.mkdir()
        for f in ("margin.py", "execution.py", "bridge.py"):
            shutil.copyfile(CENTRAL_SRC / f, self.central / f)
        self.feed_path, self.books_path = self.tmp / "feed.db", self.tmp / "events.db"
        feed = sqlite3.connect(self.feed_path)
        feed.execute("create table marks(c,t,mark,oracle,maximum,primary key(c,t))")
        feed.execute("create table rates(c,h,source,seen,rate,primary key(c,h))")
        books = sqlite3.connect(self.books_path)
        books.execute("create table books(coin,bucket,t,seen,bid,ask,depth)")
        for a, f in paths.items():
            t = (t_start // 30_000) * 30_000
            while t <= t_end:
                if not any(x <= t <= y for x, y in drop_marks):
                    feed.execute("insert into marks values(?,?,?,?,?)", (a, t, f(t), f(t), maximum))
                t += 30_000
            if funding:
                h = (t_start // H) * H
                while h <= t_end:
                    feed.execute("insert into rates values(?,?,?,?,?)", (a, h, h, h + 1000, rate))
                    h += H
            t = (t_start // 10_000) * 10_000
            size = book_size or (0.05 if a == "BTC" else 1.0)
            while t <= t_end:
                if not any(x <= t <= y for x, y in drop_books):
                    mid = f(t)
                    lv = levels(mid, half if a == "BTC" else 0.05, depth_levels, size, half if a == "BTC" else 0.05)
                    books.execute("insert into books values(?,?,?,?,?,?,?)", (a, t // 5000, t, t, lv[0][0]["px"], lv[1][0]["px"], deflate(lv)))
                t += 10_000
        feed.commit()
        books.commit()
        self.feed, self.books = feed, books
        self.mech = mechanics.load(self.central)
        self.md = MarketData(self.feed, self.books, self.mech)
        self.feed.execute("BEGIN")

    def close(self):
        for c in (self.feed, self.books):
            try:
                c.close()
            except Exception:
                pass
        shutil.rmtree(self.tmp, ignore_errors=True)


def flat(px):
    return lambda t: px


def ramp(px0, pct_per_hour, start=T0):
    return lambda t: px0 * (1 + pct_per_hour * (t - start) / H)


def piecewise(points):
    """[(t, px), ...] linear interpolation, flat outside."""
    pts = sorted(points)

    def f(t):
        if t <= pts[0][0]:
            return pts[0][1]
        for (t1, p1), (t2, p2) in zip(pts, pts[1:]):
            if t <= t2:
                return p1 + (p2 - p1) * (t - t1) / (t2 - t1)
        return pts[-1][1]
    return f
