"""SYNTHETIC test data in the real store schemas. Never touches production data and is never presented as market evidence.

`build_home` writes a miniature `home` tree: the history lab's real SQLite schema and v2 snapshot format, the market archive's books and trades tables and the paper feed's marks and
funding tables, so the replay adapters run unmodified against the same layouts as production."""
import gzip
import json
import math
import sqlite3
import sys
import tempfile
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
sys.path.insert(0, str(LAB))

from replaylab import config as C  # noqa: E402
from replaylab import sources as S  # noqa: E402

B = 14_400_000
SYNTHETIC_LABEL = "SYNTHETIC_TEST_DATA"
EPOCH_4H = 118_000 * B             # an arbitrary 4h-aligned instant in 2026, shared by the tests


def lcg(seed):
    x = seed & 0x7FFFFFFF or 1
    while True:
        x = (1103515245 * x + 12345) & 0x7FFFFFFF
        yield x / 0x7FFFFFFF


def candles(asset, interval, start_ms, n, seed=7, price=50_000.0, drift=0.0, vol=0.004, calendar=False):
    """n consecutive candles on the calendar grid as history rows [t, T, o, h, l, c, v, n] (deterministic)."""
    rnd = lcg(seed + (0 if asset == "BTC" else 1000))
    t = C.grid_start(interval, start_ms)
    out, px = [], price if asset == "BTC" else price / 16
    for _ in range(n):
        o = px
        ret = drift + vol * (next(rnd) - 0.5) * 2
        c = o * (1 + ret)
        hi = max(o, c) * (1 + 0.5 * vol * next(rnd))
        lo = min(o, c) * (1 - 0.5 * vol * next(rnd))
        out.append([t, C.close_ms(interval, t), round(o, 2), round(hi, 2), round(lo, 2), round(c, 2), round(100 + 50 * next(rnd), 3), 1000 + int(1000 * next(rnd))])
        t, px = C.next_open(interval, t), c
    return out


def write_snapshot(path, saved_ms, series):
    """series: {(asset, interval): rows}. The history lab's v2 gzip snapshot: a header line, then one line per series of parallel arrays."""
    with gzip.open(path, "wb") as f:
        f.write((json.dumps(dict(version=2, savedAtMs=saved_ms)) + "\n").encode())
        for (asset, interval), rows in series.items():
            cols = list(zip(*rows)) if rows else [[]] * 8
            f.write((json.dumps(dict(coin=asset, interval=interval, **dict(zip(("t", "T", "o", "h", "l", "c", "v", "n"), map(list, cols))))) + "\n").encode())


def build_home(root=None, hot=None, cold=None, saved_ms=None, books=None, marks=None, rates=None):
    """hot / cold: {(asset, interval): rows}. books: {asset: [(t, seen, mid)]}. marks: {asset: [(t, mark)]}. rates: {asset: [(hour, seen, rate)]}. Returns the home path."""
    home = Path(root or tempfile.mkdtemp(prefix="replay-home-"))
    state = home / "jev-lab" / "history" / "state"
    state.mkdir(parents=True, exist_ok=True)
    h = S.history_module()
    db = sqlite3.connect(state / "history.sqlite")
    h.schema(db)
    saved = saved_ms or max([r[1] for rows in list((hot or {}).values()) + list((cold or {}).values()) for r in rows] + [1]) + 1
    if hot:
        write_snapshot(state / "pin-1-1.gz", saved, hot)
        db.execute("insert or replace into active values(1,?,?)", ("pin-1-1.gz", saved))
        for (asset, interval), rows in hot.items():
            key = f"{asset}:{interval}"
            for a, b in h.ranges([r[0] for r in rows], h.step(key) if interval != "1M" else 30 * 86_400_000):
                db.execute("insert into hot values(?,?,?)", (key, a, b))
    for (asset, interval), rows in (cold or {}).items():
        for r in rows:
            db.execute("insert or replace into cold values(?,?,?,?,?)", (f"{asset}:{interval}", r[0], json.dumps(r, separators=(",", ":")), "archive", saved - 1))
    db.commit()
    db.close()
    if books:
        (home / "market-archive" / "state").mkdir(parents=True, exist_ok=True)
        ev = sqlite3.connect(home / "market-archive" / "state" / "events.db")
        ev.execute("create table books(coin,bucket,t,seen,bid,ask,depth,primary key(coin,bucket))")
        ev.execute("create table trades(coin,t,tid,seen,side,px,sz,initial,primary key(coin,t,tid))")
        for a, rows in books.items():
            for t, seen, mid in rows:
                d = zlib.compressobj(wbits=-15)
                depth = d.compress(json.dumps([[dict(px=mid - 1, sz=5)], [dict(px=mid + 1, sz=5)]]).encode()) + d.flush()
                ev.execute("insert into books values(?,?,?,?,?,?,?)", (a, t // 5000, t, seen, str(mid - 0.5), str(mid + 0.5), depth))
        ev.commit()
        ev.close()
    if marks or rates:
        (home / "paper-feed" / "state").mkdir(parents=True, exist_ok=True)
        fd = sqlite3.connect(home / "paper-feed" / "state" / "feed.db")
        fd.execute("create table marks(c,t,mark,oracle,maximum,primary key(c,t))")
        fd.execute("create table rates(c,h,source,seen,rate,primary key(c,h))")
        for a, rows in (marks or {}).items():
            for t, m in rows:
                fd.execute("insert into marks values(?,?,?,?,?)", (a, t, m, m, 40))
        for a, rows in (rates or {}).items():
            for hr, seen, rate in rows:
                fd.execute("insert into rates values(?,?,?,?,?)", (a, hr, "test", seen, rate))
        fd.commit()
        fd.close()
    return home


def paths_for(home):
    return C.Paths(Path(home) / "replay-lab", home)


def add_central(home):
    """Central's pinned mechanics, byte-identical, so Fusion's shared simulator loads (the same copy Fusion's own tests use). Not market data."""
    import shutil
    src = LAB.parent / "central-lab"
    dst = Path(home) / "central-lab"
    dst.mkdir(parents=True, exist_ok=True)
    for f in ("margin.py", "execution.py", "bridge.py"):
        shutil.copyfile(src / f, dst / f)
    return home
