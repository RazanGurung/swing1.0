import gzip
import json
import re
import sqlite3
import hashlib
import time

from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SOURCE = ROOT.parent / "runtime/candle-snapshot.json.gz"
DB = ROOT / "storage/jev_market.db"

INTERVAL = 14400000
OVERLAP = 48 * 60 * 60 * 1000

FIELDS = ("t", "T", "o", "h", "l", "c", "v", "n")

from ingestion.collection_lock import acquire
_lock = acquire()
observations = {}

with gzip.open(SOURCE, "rt") as f:

    header = json.loads(next(f))

    if header["version"] != 2:
        raise ValueError("Unsupported snapshot version")

    snapshot_ms = int(header["savedAtMs"])

    for line in f:

        if not re.search(r'"coin"\s*:\s*"(BTC|ETH)"', line):
            continue

        if not re.search(r'"interval"\s*:\s*"4h"', line):
            continue

        record = json.loads(line, parse_float=Decimal)
        symbol = record["coin"]

        if symbol in observations:
            raise ValueError("Duplicate market series")

        lengths = [len(record[k]) for k in FIELDS]

        if len(set(lengths)) != 1:
            raise ValueError("Unequal column lengths")

        rows = []

        for row in zip(*(record[k] for k in FIELDS)):

            t, T, o, h, l, c, v, n = [
                Decimal(str(value)) for value in row
            ]

            if not all(x.is_finite() for x in
                       (t,T,o,h,l,c,v,n)):
                raise ValueError("Invalid numeric value")

            if t != int(t) or T != int(T):
                raise ValueError("Invalid timestamps")

            t, T = int(t), int(T)

            if T >= snapshot_ms:
                continue

            if (
                t < 0
                or t % INTERVAL
                or T-t+1 != INTERVAL
                or min(o,h,l,c) <= 0
                or h < max(o,c,l)
                or l > min(o,c,h)
                or v < 0
                or n < 0
                or n != int(n)
            ):
                raise ValueError("Invalid candle")

            values = [str(x) for x in (o,h,l,c,v)]
            values.append(int(n))

            digest = hashlib.sha256(
                json.dumps(values, separators=(",", ":")).encode()
            ).hexdigest()

            rows.append((t,T,*values,digest))

        observations[symbol] = rows

if set(observations) != {"BTC", "ETH"}:
    raise ValueError("Required market series missing")

if not all(observations.values()):
    raise ValueError("Empty market series")

now = time.time_ns() // 1000000

if snapshot_ms > now + 60000:
    raise ValueError("Snapshot timestamp ahead of system clock")

stale = now - snapshot_ms > 30 * 60 * 1000

with sqlite3.connect(DB, timeout=30) as conn:

    conn.executescript("""
        CREATE TABLE IF NOT EXISTS collector_metadata (
            key TEXT PRIMARY KEY,
            value INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS candle_observations (
            symbol TEXT NOT NULL,
            timeframe TEXT NOT NULL,
            open_time_ms INTEGER NOT NULL,
            close_time_ms INTEGER NOT NULL,
            open TEXT NOT NULL,
            high TEXT NOT NULL,
            low TEXT NOT NULL,
            close TEXT NOT NULL,
            volume TEXT NOT NULL,
            trade_count INTEGER NOT NULL,
            content_sha256 TEXT NOT NULL,
            observed_at_ms INTEGER NOT NULL,
            snapshot_saved_at_ms INTEGER NOT NULL,
            prospective INTEGER NOT NULL,
            PRIMARY KEY (
                symbol,
                timeframe,
                open_time_ms,
                content_sha256
            )
        );

        CREATE TABLE IF NOT EXISTS collection_runs (
            id INTEGER PRIMARY KEY,
            collected_at_ms INTEGER NOT NULL,
            snapshot_saved_at_ms INTEGER NOT NULL,
            inspected_records INTEGER NOT NULL,
            inserted_records INTEGER NOT NULL,
            prospective_inserted INTEGER NOT NULL,
            snapshot_stale INTEGER NOT NULL
        );
    """)

    conn.execute("BEGIN IMMEDIATE")

    conn.execute("""
        INSERT OR IGNORE INTO collector_metadata
        VALUES ('collector_started_at_ms', ?)
    """, (now,))

    started = conn.execute("""
        SELECT value FROM collector_metadata
        WHERE key = 'collector_started_at_ms'
    """).fetchone()[0]

    inspected = 0
    inserted = 0
    prospective_inserted = 0

    for symbol, rows in observations.items():

        latest = conn.execute("""
            SELECT MAX(open_time_ms)
            FROM candle_observations
            WHERE symbol = ?
            AND timeframe = '4h'
        """, (symbol,)).fetchone()[0]

        cutoff = (
            latest if latest is not None
            else max(row[0] for row in rows)
        ) - OVERLAP

        for row in rows:

            t, T, o, h, l, c, v, n, digest = row

            if t < cutoff:
                continue

            inspected += 1

            prospective = int(T+1 >= started)

            cursor = conn.execute("""
                INSERT OR IGNORE INTO candle_observations
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                symbol, "4h", t, T, o, h, l, c, v, n,
                digest, now, snapshot_ms, prospective
            ))

            inserted += cursor.rowcount

            if prospective:
                prospective_inserted += cursor.rowcount

    conn.execute("""
        INSERT INTO collection_runs (
            collected_at_ms,
            snapshot_saved_at_ms,
            inspected_records,
            inserted_records,
            prospective_inserted,
            snapshot_stale
        ) VALUES (?, ?, ?, ?, ?, ?)
    """, (
        now, snapshot_ms, inspected, inserted,
        prospective_inserted, int(stale)
    ))

    conn.commit()

print("Collection completed")
print("Markets: BTC, ETH")
print("Timeframe: 4h")
print("Records inspected:", inspected)
print("New candle versions:", inserted)
print("New prospective versions:", prospective_inserted)
print("Snapshot stale:", stale)
print("Database:", DB)
