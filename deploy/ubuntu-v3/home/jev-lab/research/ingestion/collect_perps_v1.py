"""JEV Hyperliquid perp snapshots. Run from the research root with -m."""
import json
import math
import os
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen
from urllib.error import HTTPError

DB = Path(__file__).resolve().parents[1] / "storage/jev_market.db"
URL = os.environ["JEV_24H_URL"]
TTL = 600_000
SYMBOLS = ("BTC", "ETH")


def now():
    return time.time_ns() // 1_000_000


def fetch():
    for attempt in range(2):
        try:
            with urlopen(URL, timeout=5) as response:
                body = response.read(2_000_001)
            if len(body) > 2_000_000:
                raise ValueError("oversize")
            return json.loads(body), None
        except HTTPError as exc:
            return None, f"http_{exc.code}"
        except ValueError:
            return None, "invalid_response"
        except OSError:
            if attempt:
                return None, "fetch_error"
            time.sleep(1)


def normalize(row, observed):
    if not isinstance(row, dict):
        raise ValueError("missing_asset")
    stamp = row.get("asOfMs")
    if type(stamp) is not int or not 0 < stamp <= observed:
        raise ValueError("invalid_time")
    if observed - stamp > TTL:
        raise ValueError("stale")
    values = []
    for field in ("oi", "funding", "markPx", "dayNtlVlm", "change"):
        value = row.get(field)
        if value is None:
            if field in ("dayNtlVlm", "change"):
                values.append(None)
                continue
            raise ValueError("missing_" + field)
        try:
            if isinstance(value, bool):
                raise TypeError
            number = float(value)
            if (not math.isfinite(number)
                    or field in ("oi", "dayNtlVlm") and number < 0
                    or field == "markPx" and number <= 0):
                raise TypeError
        except (ValueError, TypeError, OverflowError):
            raise ValueError("invalid_" + field) from None
        values.append(number)
    oi, funding, mark, volume, change = values
    return stamp, oi, funding / 100, mark, volume, change


def record(db, payload, observed, error=None):
    results = {}
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS perp_snapshots_v1(
            symbol TEXT, source_ms INTEGER, observed_ms INTEGER,
            oi_usd REAL, funding_decimal REAL, mark_px REAL,
            day_notional_usd REAL, change_pct REAL, raw_json TEXT,
            source TEXT DEFAULT 'JEV /api/24h-changes Hyperliquid perp',
            PRIMARY KEY(symbol,source_ms))""")
        db.execute("""CREATE TABLE IF NOT EXISTS perp_polls_v1(
            id INTEGER PRIMARY KEY, observed_ms INTEGER, symbol TEXT,
            status TEXT, source_ms INTEGER)""")
        for symbol in SYMBOLS:
            row = payload.get(symbol) if isinstance(payload, dict) else None
            stamp = row.get("asOfMs") if isinstance(row, dict) else None
            if type(stamp) is not int or not 0 < stamp < 2**63:
                stamp = None
            try:
                if error:
                    raise ValueError(error)
                stamp, *fields = normalize(row, observed)
                raw = json.dumps(row, sort_keys=True, allow_nan=False)
                prior = db.execute("""SELECT raw_json FROM perp_snapshots_v1
                    WHERE symbol=? AND source_ms=?""", (symbol, stamp)).fetchone()
                if prior:
                    status = "duplicate" if prior[0] == raw else "conflict"
                else:
                    db.execute("""INSERT INTO perp_snapshots_v1
                        (symbol,source_ms,observed_ms,oi_usd,funding_decimal,
                         mark_px,day_notional_usd,change_pct,raw_json)
                        VALUES(?,?,?,?,?,?,?,?,?)""", (symbol, stamp, observed, *fields, raw))
                    status = "inserted"
            except ValueError as exc:
                status = str(exc) if "float" not in str(exc) else "invalid_number"
            db.execute("""INSERT INTO perp_polls_v1(observed_ms,symbol,status,source_ms)
                          VALUES(?,?,?,?)""", (observed, symbol, status, stamp))
            results[symbol] = status
    return results


def as_of(db, symbol, cutoff):
    return db.execute("""SELECT * FROM perp_snapshots_v1
        WHERE symbol=? AND observed_ms<=? AND source_ms BETWEEN ? AND ?
        ORDER BY source_ms DESC LIMIT 1""",
        (symbol, cutoff, cutoff - TTL, cutoff)).fetchone()


def health(path, at):
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
        rows = db.execute("""SELECT observed_ms,status,source_ms FROM perp_polls_v1
                             ORDER BY id DESC LIMIT 2""").fetchall()
        total, = db.execute("SELECT count(*) FROM perp_snapshots_v1").fetchone()
        last, = db.execute("""SELECT max(observed_ms) FROM perp_polls_v1
            GROUP BY observed_ms HAVING count(distinct symbol)=2 AND
            min(status IN ('inserted','duplicate'))=1
            ORDER BY observed_ms DESC LIMIT 1""").fetchone() or (None,)
    status = "unavailable"
    if len(rows) == 2 and all(r[1] in ("inserted", "duplicate") for r in rows):
        status = "online" if all(0 <= at-r[2] <= TTL for r in rows) else "stale"
    result = dict(id="jev-perps-v1", name="JEV BTC/ETH perpetual snapshots",
                  kind="market", status=status, stored_versions=total)
    if last:
        result["last_success_at"] = datetime.fromtimestamp(last/1000, timezone.utc).isoformat()
    return result


if __name__ == "__main__":
    from ingestion.collection_lock import acquire
    _lock = acquire()
    data, error = fetch()
    observed = now()
    with closing(sqlite3.connect(DB.as_uri()+"?mode=rw", uri=True)) as db:
        statuses = record(db, data, observed, error)
    print(statuses)
    if any(s not in ("inserted", "duplicate") for s in statuses.values()):
        raise SystemExit(1)

