import json
import sqlite3
import hashlib
import time

from statistics import mean, median

from orchestration.queue_v1 import (
    ROOT, connect, now
)

RESEARCH_DB = ROOT / "storage/jev_research.db"

VERSION = "prospective_expansion_pilot_v1"

PARAMETERS = {
    "detector_version": "expansion_v1",
    "horizon_hours": 24,
    "min_event_n": 5,
    "min_baseline_n": 20,
    "markets": ["BTC", "ETH"],
    "directions": ["up", "down"]
}


def register_protocol():

    with sqlite3.connect(RESEARCH_DB) as conn:

        conn.execute("BEGIN IMMEDIATE")

        existing = conn.execute("""
            SELECT id, rationale
            FROM hypotheses
            WHERE prompt_version = ?
        """, (VERSION,)).fetchone()

        if existing:

            metadata = json.loads(existing[1])

            if metadata["parameters"] != PARAMETERS:
                raise ValueError("Protocol configuration changed")

            return existing[0], metadata["started_at_ms"]

        started = time.time_ns() // 1000000

        metadata = {
            "protocol": VERSION,
            "parameters": PARAMETERS,
            "started_at_ms": started
        }

        hid = conn.execute("""
            INSERT INTO hypotheses (
                title, hypothesis, rationale,
                falsification_criteria,
                prompt_version, status
            ) VALUES (?, ?, ?, ?, ?, 'testing')
        """, (
            "Prospective high-volume expansion study",
            "High-volume expansion events exhibit different "
            "forward directional returns from baseline candles.",
            json.dumps(metadata),
            "Compare prospectively collected event and baseline "
            "outcomes by market and direction. The pilot is "
            "descriptive; formal rejection needs a separately "
            "specified statistical inference protocol.",
            VERSION
        )).lastrowid

        return hid, started


def summarize(rows):

    values = [
        r["directional_return_pct"]
        for r in rows
    ]

    return {
        "sample_size": len(values),
        "positive_rate": sum(v > 0 for v in values)/len(values),
        "reversal_rate": sum(v < 0 for v in values)/len(values),
        "unchanged_rate": sum(v == 0 for v in values)/len(values),
        "mean_return_pct": mean(values),
        "median_return_pct": median(values),
        "worst_return_pct": min(values),
        "best_return_pct": max(values)
    }


def run_group(hid, started, symbol, direction, rows):

    reference = (
        f"{VERSION}:{started}:{symbol}:{direction}"
    )

    with sqlite3.connect(RESEARCH_DB) as conn:

        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")

        existing = conn.execute("""
            SELECT id FROM experiments
            WHERE methodology_version = ?
            AND dataset_reference = ?
        """, (VERSION, reference)).fetchone()

        if existing:
            print(symbol, direction, "pilot already completed")
            return

        events = []
        baseline = []
        selected = []

        for row in rows:

            selected.append(row)

            if row["triggered"]:
                events.append(row)
            else:
                baseline.append(row)

            if (
                len(events) >= PARAMETERS["min_event_n"]
                and len(baseline) >= PARAMETERS["min_baseline_n"]
            ):
                break

        if (
            len(events) < PARAMETERS["min_event_n"]
            or len(baseline) < PARAMETERS["min_baseline_n"]
        ):
            print(
                symbol, direction,
                f"waiting: events={len(events)}, "
                f"baseline={len(baseline)}"
            )
            return

        e = summarize(events)
        b = summarize(baseline)

        difference = (
            e["mean_return_pct"]
            - b["mean_return_pct"]
        )

        digest = hashlib.sha256(
            json.dumps(
                selected,
                sort_keys=True,
                separators=(",", ":")
            ).encode()
        ).hexdigest()

        limitations = [
            "Exploratory prospective pilot.",
            "Small sample size.",
            "Overlapping outcomes may be dependent.",
            "Close-to-close response, not executable trade returns.",
            "Transaction costs not modeled.",
            "No causal or profitable edge established."
        ]

        report = {
            "experiment": VERSION,
            "dataset_reference": reference,
            "evidence_sha256": digest,
            "parameters": PARAMETERS,
            "status": "descriptive_unvalidated",
            "results": [{
                "symbol": symbol,
                "direction": direction,
                "period": "prospective",
                "horizon_hours": 24,
                "event": e,
                "baseline": b,
                "mean_difference_percentage_points": difference
            }],
            "limitations": limitations
        }

        eid = conn.execute("""
            INSERT INTO experiments (
                hypothesis_id, methodology,
                methodology_version, dataset_reference,
                status, metrics_json, limitations
            ) VALUES (?, ?, ?, ?, 'completed', ?, ?)
        """, (
            hid,
            json.dumps(PARAMETERS),
            VERSION,
            reference,
            json.dumps(report),
            "\n".join(limitations)
        )).lastrowid

        evidence_id = conn.execute("""
            INSERT INTO evidence (
                source, source_reference,
                symbol, timeframe,
                observed_at, available_at, data_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            "JEV prospective event outcomes",
            reference,
            symbol,
            "4h",
            now(),
            now(),
            json.dumps({
                "evidence_sha256": digest,
                "observations": selected
            })
        )).lastrowid

        conn.execute("""
            INSERT INTO experiment_evidence (
                experiment_id, evidence_id, role
            ) VALUES (?, ?, 'context')
        """, (eid, evidence_id))

        conclusion = (
            f"{symbol} {direction} prospective pilot: "
            f"event sample={len(events)}, "
            f"baseline sample={len(baseline)}, "
            f"mean directional difference={difference:.3f} pp. "
            "Descriptive result requiring further validation."
        )

        conn.execute("""
            INSERT INTO findings (
                experiment_id, conclusion,
                validation_status, limitations
            ) VALUES (?, ?, 'unreviewed', ?)
        """, (
            eid,
            conclusion,
            "\n".join(limitations)
        ))

        print("New prospective experiment completed:", eid)
        print(conclusion)


def main():

    hid, started = register_protocol()

    print("Protocol:", VERSION)
    print("Hypothesis ID:", hid)

    with connect() as conn:

        rows = conn.execute("""
            SELECT o.*, e.open_time_ms, e.detected_at_ms,
                   e.evidence_json
            FROM event_outcomes o
            JOIN market_events e ON e.id = o.event_id
            WHERE o.horizon_hours = 24
            AND o.prospective_eligible = 1
            AND e.detector_version = 'expansion_v1'
            AND e.detected_at_ms >= ?
            AND e.open_time_ms + 14400000 > ?
            ORDER BY e.open_time_ms, e.id
        """, (started, started)).fetchall()

    records = [dict(r) for r in rows]

    for symbol in PARAMETERS["markets"]:

        for direction in PARAMETERS["directions"]:

            selected = [
                r for r in records
                if r["symbol"] == symbol
                and r["direction"] == direction
            ]

            run_group(
                hid, started, symbol, direction, selected
            )


if __name__ == "__main__":
    main()
