import json
import sqlite3
import time

from decimal import Decimal

from orchestration.queue_v1 import ROOT, connect

MARKET_DB = ROOT / "storage/jev_market.db"

INTERVAL_MS = 14400000
HORIZONS = (4, 8, 24, 48)


def main():

    now_ms = time.time_ns() // 1000000

    inserted = 0

    with connect() as queue, sqlite3.connect(
        MARKET_DB.as_uri() + "?mode=ro",
        uri=True
    ) as market:

        market.row_factory = sqlite3.Row
        market.execute("BEGIN")

        queue.execute("""
            CREATE TABLE IF NOT EXISTS event_outcomes (
                event_id INTEGER NOT NULL,
                horizon_hours INTEGER NOT NULL,
                symbol TEXT NOT NULL,
                triggered INTEGER NOT NULL,
                direction TEXT NOT NULL,
                reference_close TEXT NOT NULL,
                future_close TEXT NOT NULL,
                directional_return_pct REAL NOT NULL,
                outcome TEXT NOT NULL,
                future_observed_at_ms INTEGER NOT NULL,
                future_candle_sha256 TEXT NOT NULL,
                measured_at_ms INTEGER NOT NULL,
                prospective_eligible INTEGER NOT NULL,
                PRIMARY KEY(event_id, horizon_hours),
                FOREIGN KEY(event_id) REFERENCES market_events(id)
            )
        """)

        exists = queue.execute("""
            SELECT name FROM sqlite_master
            WHERE type = 'table'
            AND name = 'market_events'
        """).fetchone()

        if not exists:
            print("No market event registry yet")
            return

        events = queue.execute("""
            SELECT * FROM market_events
            ORDER BY id
        """).fetchall()

        for event in events:

            evidence = json.loads(event["evidence_json"])

            if "triggered" not in evidence:
                continue

            direction = evidence.get("direction")

            if direction not in ("up", "down"):
                continue

            reference = market.execute("""
                SELECT close
                FROM candle_observations
                WHERE symbol = ?
                AND timeframe = '4h'
                AND open_time_ms = ?
                AND content_sha256 = ?
            """, (
                event["symbol"],
                event["open_time_ms"],
                evidence["candle_sha256"]
            )).fetchone()

            if reference is None:
                raise ValueError("Original observation missing")

            reference_close = Decimal(reference["close"])

            for hours in HORIZONS:

                target = (
                    event["open_time_ms"]
                    + hours*3600000
                )

                future = market.execute("""
                    SELECT *
                    FROM candle_observations
                    WHERE symbol = ?
                    AND timeframe = '4h'
                    AND open_time_ms = ?
                    AND observed_at_ms > close_time_ms
                    AND observed_at_ms <= ?
                    ORDER BY observed_at_ms, content_sha256
                    LIMIT 1
                """, (
                    event["symbol"], target, now_ms
                )).fetchone()

                if future is None:
                    continue

                future_close = Decimal(future["close"])

                factor = 1 if direction == "up" else -1

                directional_return = factor * (
                    future_close / reference_close - 1
                ) * 100

                outcome = (
                    "continuation" if directional_return > 0
                    else "reversal" if directional_return < 0
                    else "unchanged"
                )

                eligible = int(
                    event["detected_at_ms"] <
                    future["close_time_ms"] + 1
                )

                cursor = queue.execute("""
                    INSERT OR IGNORE INTO event_outcomes (
                        event_id,
                        horizon_hours,
                        symbol,
                        triggered,
                        direction,
                        reference_close,
                        future_close,
                        directional_return_pct,
                        outcome,
                        future_observed_at_ms,
                        future_candle_sha256,
                        measured_at_ms,
                        prospective_eligible
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    event["id"],
                    hours,
                    event["symbol"],
                    int(evidence["triggered"]),
                    direction,
                    str(reference_close),
                    str(future_close),
                    float(directional_return),
                    outcome,
                    future["observed_at_ms"],
                    future["content_sha256"],
                    now_ms,
                    eligible
                ))

                inserted += cursor.rowcount

    print("Outcome measurement completed")
    print("New matured outcomes:", inserted)


if __name__ == "__main__":
    main()
