"""Read-only access to the EXISTING 4h candle store (jev_market.db / candle_observations). MRI never creates a candle database and never writes here.

A bar is usable only from its FIRST COMPLETE observation: close_time < snapshot_saved_at <= observed_at (the same provenance rule the Track B structure
worker applies). Earlier snapshots of a still-forming candle are ignored, so an incomplete candle can never leak into a label. A bar first completed
more than prospective_eligibility_ms after its close is still usable for research but can never count as prospective evidence."""
import math
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

B = 14_400_000

QUERY = """SELECT symbol, open_time_ms, open, high, low, close, volume, close_time_ms, snapshot_saved_at_ms, observed_at_ms
           FROM candle_observations WHERE timeframe='4h' AND symbol IN ('BTC','ETH') AND open_time_ms>=? AND observed_at_ms<=?
           ORDER BY open_time_ms, symbol, observed_at_ms"""


@contextmanager
def read_only(path):
    """mode=ro, never immutable (the file is live WAL); a short transaction released immediately."""
    con = sqlite3.connect(Path(path).as_uri() + "?mode=ro", uri=True, timeout=0.5)
    try:
        con.execute("PRAGMA query_only=ON")
        con.execute("PRAGMA temp_store=MEMORY")
        yield con
        con.rollback()
    finally:
        con.close()


def valid(o, h, l, c, v, open_ms, close_ms, saved, seen):
    nums = (o, h, l, c, v)
    if not all(isinstance(x, (int, float)) and math.isfinite(x) for x in nums):
        return "non-finite value"
    if min(o, h, l, c) <= 0 or v < 0:
        return "non-positive price or negative volume"
    if h < max(o, c, l) - 1e-12 or l > min(o, c, h) + 1e-12:
        return "inconsistent high/low"
    if open_ms % B:
        return "open time is not on a 4h boundary"
    if not (open_ms + B - 1 <= close_ms <= open_ms + B):
        return "close time does not match the 4h interval"
    if not (close_ms < saved <= seen):
        return "snapshot is not a completed-candle observation"
    return None


def read_bars(market_db, since_open_ms, now_ms, limit=60_000):
    """Return (bars_by_asset, problems). bars_by_asset[asset] is a list of dicts sorted by open_ms with one (the earliest complete) observation per bar.
    Future-dated observations (observed_at > now) are excluded by the query and counted as problems if they exist."""
    out = {"BTC": {}, "ETH": {}}
    problems = []
    if not Path(market_db).exists():
        return {k: [] for k in out}, [dict(kind="SOURCE_MISSING", detail=str(market_db))]
    with read_only(market_db) as con:
        n = 0
        for sym, t, o, h, l, c, v, end, saved, seen in con.execute(QUERY, (since_open_ms, now_ms)):
            n += 1
            if n > limit * 2:
                problems.append(dict(kind="SOURCE_CAPACITY", detail="row limit reached; older rows ignored"))
                break
            if t in out[sym]:
                continue                        # a later observation of an already accepted bar: the first complete one stays authoritative
            # Production OHLCV is decimal TEXT.
            try:
                o,h,l,c,v = (float(x) if isinstance(x,str) else x for x in (o,h,l,c,v))
            except (ValueError, OverflowError):
                problems.append(dict(kind="BAD_OBSERVATION", asset=sym, open_ms=t, detail="invalid decimal"))
                continue
            why = valid(o, h, l, c, v, t, end, saved, seen)
            if why:
                problems.append(dict(kind="BAD_OBSERVATION", asset=sym, open_ms=t, detail=why))
                continue
            out[sym][t] = dict(open_ms=t, open=float(o), high=float(h), low=float(l), close=float(c), volume=float(v), observed_ms=int(seen), close_ms=int(end))
        future = con.execute("SELECT COUNT(*) FROM candle_observations WHERE timeframe='4h' AND observed_at_ms>?", (now_ms,)).fetchone()[0]
    if future:
        problems.append(dict(kind="FUTURE_DATED_OBSERVATIONS", detail=f"{future} observation(s) dated after now were ignored"))
    bars = {a: [d[t] for t in sorted(d)][-limit:] for a, d in out.items()}
    return bars, problems


def bar_digest(b):
    import hashlib
    return hashlib.sha256(repr((b["open_ms"], b["open"], b["high"], b["low"], b["close"], b["volume"])).encode()).hexdigest()[:24]


def make_test_store(path, rows):
    """Create a candle_observations table with the production column names (tests only)."""
    con = sqlite3.connect(path)
    con.execute("""CREATE TABLE IF NOT EXISTS candle_observations(symbol TEXT, timeframe TEXT, open_time_ms INTEGER, open REAL, high REAL, low REAL, close REAL, volume REAL,
                   trade_count INTEGER, close_time_ms INTEGER, snapshot_saved_at_ms INTEGER, observed_at_ms INTEGER)""")
    con.executemany("INSERT INTO candle_observations VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    con.commit()
    con.close()
