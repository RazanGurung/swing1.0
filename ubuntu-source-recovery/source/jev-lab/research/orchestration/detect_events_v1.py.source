import csv
import json
import time
import hashlib
import sqlite3
import sys

from pathlib import Path
from statistics import median

from orchestration.queue_v1 import (
    ROOT,
    connect
)

DATASET = Path(sys.argv[1]).resolve()
CSV = DATASET / "candles_4h.csv"
MARKET_DB = ROOT / "storage/jev_market.db"

INTERVAL = 14400000
LOOKBACK = 20

manifest = json.loads(
    (DATASET / "manifest.json").read_text()
)

with CSV.open("rb") as f:
    digest = hashlib.file_digest(f, "sha256").hexdigest()

if digest != manifest["dataset_sha256"]:
    raise ValueError("Historical dataset checksum failed")

historical = {}

with CSV.open() as f:
    for row in csv.DictReader(f):
        key = (row["symbol"], int(row["open_time_ms"]))
        historical[key] = float(row["volume"])


def evaluate(price_open, price_close, volume, previous_volumes):

    baseline = median(previous_volumes)

    if baseline <= 0:
        raise ValueError("Invalid volume baseline")

    change = price_close / price_open - 1
    relative_volume = volume / baseline

    triggered = (
        abs(change) >= 0.02
        and relative_volume >= 1.5
    )

    return {
        "price_change_pct": change * 100,
        "relative_volume": relative_volume,
        "direction": (
            "up" if change > 0
            else "down" if change < 0
            else "flat"
        ),
        "triggered": triggered
    }


def main():

    inspected = 0
    triggered = 0

    with connect() as queue, sqlite3.connect(
        MARKET_DB.as_uri() + "?mode=ro",
        uri=True
    ) as market:

        market.row_factory = sqlite3.Row
        market.execute("BEGIN")

        queue.execute("""
            CREATE TABLE IF NOT EXISTS market_events (
                id INTEGER PRIMARY KEY,
                detector_version TEXT NOT NULL,
                symbol TEXT NOT NULL,
                open_time_ms INTEGER NOT NULL,
                observed_at_ms INTEGER NOT NULL,
                detected_at_ms INTEGER NOT NULL,
                status TEXT NOT NULL,
                evidence_json TEXT NOT NULL,
                UNIQUE (
                    detector_version,
                    symbol,
                    open_time_ms
                )
            )
        """)

        candidates = market.execute("""
            SELECT *
            FROM candle_observations
            WHERE prospective = 1
            ORDER BY observed_at_ms,
                     open_time_ms,
                     content_sha256
        """).fetchall()

        for row in candidates:

            symbol = row["symbol"]
            t = row["open_time_ms"]
            observed = row["observed_at_ms"]

            existing = queue.execute("""
                SELECT id FROM market_events
                WHERE detector_version = 'expansion_v1'
                AND symbol = ?
                AND open_time_ms = ?
            """, (symbol,t)).fetchone()

            if existing:
                continue

            inspected += 1

            previous = {}

            if manifest["snapshot_time_ms"] <= observed:

                for timestamp in range(
                    t-LOOKBACK*INTERVAL,
                    t,
                    INTERVAL
                ):
                    key = (symbol, timestamp)

                    if key in historical:
                        previous[timestamp] = historical[key]

            live = market.execute("""
                SELECT open_time_ms, volume
                FROM candle_observations
                WHERE symbol = ?
                AND timeframe = '4h'
                AND open_time_ms >= ?
                AND open_time_ms < ?
                AND observed_at_ms <= ?
                ORDER BY observed_at_ms, content_sha256
            """, (
                symbol, t-LOOKBACK*INTERVAL, t, observed
            )).fetchall()

            for candle in live:
                previous[candle["open_time_ms"]] = (
                    float(candle["volume"])
                )

            required = list(range(
                t-LOOKBACK*INTERVAL,
                t,
                INTERVAL
            ))

            evidence = {
                "symbol": symbol,
                "timeframe": "4h",
                "open_time_ms": t,
                "close_time_ms": row["close_time_ms"],
                "observed_at_ms": observed,
                "historical_dataset_sha256": digest,
                "candle_sha256": row["content_sha256"]
            }

            delay = observed - row["close_time_ms"] - 1

            evidence["collection_delay_ms"] = delay

            if delay < 0 or delay > 1800000:

                status = "late_observation"

            elif not all(x in previous for x in required):

                status = "insufficient_history"

            else:

                result = evaluate(
                    float(row["open"]),
                    float(row["close"]),
                    float(row["volume"]),
                    [previous[x] for x in required]
                )

                evidence.update(result)

                evidence["baseline_volume_values"] = [
                    previous[x] for x in required
                ]

                status = (
                    "research_pending"
                    if result["triggered"]
                    else "no_trigger"
                )

            if status == "research_pending":
                triggered += 1

            queue.execute("""
                INSERT INTO market_events (
                    detector_version,
                    symbol,
                    open_time_ms,
                    observed_at_ms,
                    detected_at_ms,
                    status,
                    evidence_json
                ) VALUES (
                    'expansion_v1', ?, ?, ?, ?, ?, ?
                )
            """, (
                symbol,
                t,
                observed,
                time.time_ns() // 1000000,
                status,
                json.dumps(evidence, allow_nan=False)
            ))

    print("Market event scan completed")
    print("New prospective candles inspected:", inspected)
    print("Research triggers generated:", triggered)


if __name__ == "__main__":
    main()
