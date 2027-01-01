import json
import sqlite3
import hashlib

from datetime import datetime, timezone

from orchestration.queue_v1 import (
    ROOT, connect, now
)

from orchestration.prospective_pilot_v1 import summarize

RESEARCH_DB = ROOT / "storage/jev_research.db"

VERSION = "catalog_directional_response_v1"


def select_sample(rows, min_events, min_baseline):

    selected = []
    events = []
    baseline = []

    for row in rows:

        selected.append(row)

        if row["triggered"]:
            events.append(row)
        else:
            baseline.append(row)

        if (
            len(events) >= min_events
            and len(baseline) >= min_baseline
        ):
            return selected, events, baseline

    return None


def register(plan, selected, events, baseline):

    source_id = plan["source_hypothesis_id"]

    spec = plan["test_spec"]

    symbol = plan["symbol"]
    direction = plan["direction"]
    horizon = spec["horizon_hours"]

    reference = f"{VERSION}:hypothesis-{source_id}"

    e = summarize(events)
    b = summarize(baseline)

    metric = spec["metric"]

    if metric == "mean_directional_return":
        difference = (
            e["mean_return_pct"] - b["mean_return_pct"]
        )

    elif metric == "continuation_rate":
        difference = (
            e["positive_rate"] - b["positive_rate"]
        ) * 100

    elif metric == "reversal_rate":
        difference = (
            e["reversal_rate"] - b["reversal_rate"]
        ) * 100

    else:
        raise ValueError("Unsupported research metric")

    digest = hashlib.sha256(
        json.dumps(
            selected,
            sort_keys=True,
            separators=(",", ":")
        ).encode()
    ).hexdigest()

    limitations = [
        "Exploratory prospective research.",
        "Sample minimum is not a statistical power calculation.",
        "Overlapping outcomes may be dependent.",
        "No transaction costs modeled.",
        "Close-to-close responses are not executable trades.",
        "No causal or validated profitable edge established."
    ]

    report = {
        "experiment": VERSION,
        "source_hypothesis_id": source_id,
        "evidence_sha256": digest,
        "parameters": {
            "metric": metric,
            "expected_effect": spec["expected_effect"],
            "horizon_hours": horizon,
            "plan": plan
        },
        "primary_difference_percentage_points": difference,
        "status": "descriptive_unvalidated",
        "results": [{
            "symbol": symbol,
            "direction": direction,
            "period": "prospective",
            "horizon_hours": horizon,
            "event": e,
            "baseline": b,
            "mean_difference_percentage_points": (
                e["mean_return_pct"] - b["mean_return_pct"]
            )
        }],
        "limitations": limitations
    }

    with sqlite3.connect(RESEARCH_DB) as conn:

        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")

        existing = conn.execute("""
            SELECT id FROM experiments
            WHERE methodology_version = ?
            AND dataset_reference = ?
        """, (VERSION, reference)).fetchone()

        if existing:
            return existing[0]

        hid = conn.execute("""
            INSERT INTO hypotheses (
                title, hypothesis, rationale,
                falsification_criteria,
                prompt_version, status
            ) VALUES (?, ?, ?, ?, ?, 'inconclusive')
        """, (
            f"Catalog study: {symbol} {direction} {metric}",
            plan["canonical_question"],
            json.dumps({
                "type": "canonical_research_hypothesis",
                "originating_hypothesis_id": source_id,
                "plan": plan
            }),
            "Assess expected effect using fresh eligible evidence. "
            "The descriptive result alone cannot establish "
            "formal support or rejection.",
            VERSION
        )).lastrowid

        eid = conn.execute("""
            INSERT INTO experiments (
                hypothesis_id, methodology,
                methodology_version, dataset_reference,
                status, metrics_json, limitations
            ) VALUES (?, ?, ?, ?, 'completed', ?, ?)
        """, (
            hid,
            json.dumps(plan),
            VERSION,
            reference,
            json.dumps(report),
            "\n".join(limitations)
        )).lastrowid

        observed_at = datetime.fromtimestamp(
            max(r["future_observed_at_ms"] for r in selected)
            / 1000,
            timezone.utc
        ).isoformat()

        evidence_id = conn.execute("""
            INSERT INTO evidence (
                source, source_reference,
                symbol, timeframe,
                observed_at, available_at, data_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            "JEV prospective catalog experiment",
            reference,
            symbol,
            "4h",
            observed_at,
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
            f"{symbol} {direction}, {horizon}h: "
            f"{metric} difference={difference:.4f} pp; "
            f"event n={len(events)}, baseline n={len(baseline)}. "
            "Exploratory result requiring validation."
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

        return eid


def main():

    completed = 0

    with connect() as queue:

        plans = queue.execute("""
            SELECT * FROM experiment_plans
            WHERE status = 'waiting_data'
            ORDER BY hypothesis_id
        """).fetchall()

        print("Plans awaiting data:", len(plans))

        for row in plans:

            plan = json.loads(row["plan_json"])

            if plan.get("protocol") != VERSION:
                continue

            spec = plan["test_spec"]

            records = queue.execute("""
                SELECT o.*, e.open_time_ms,
                       e.detected_at_ms, e.evidence_json
                FROM event_outcomes o
                JOIN market_events e ON e.id = o.event_id
                WHERE o.symbol = ?
                AND o.direction = ?
                AND o.horizon_hours = ?
                AND o.prospective_eligible = 1
                AND e.detector_version = 'expansion_v1'
                AND e.detected_at_ms >= ?
                AND e.open_time_ms + 14400000 > ?
                ORDER BY e.open_time_ms, e.id
            """, (
                plan["symbol"],
                plan["direction"],
                spec["horizon_hours"],
                plan["start_ms"],
                plan["start_ms"]
            )).fetchall()

            records = [dict(r) for r in records]

            sample = select_sample(
                records,
                max(5, plan["min_event_n"]),
                max(20, plan["min_baseline_n"])
            )

            if sample is None:

                event_n = sum(r["triggered"] for r in records)

                print(
                    "Plan", row["hypothesis_id"],
                    "waiting:",
                    f"events={event_n}",
                    f"baseline={len(records)-event_n}"
                )

                continue

            eid = register(plan, *sample)

            queue.execute("""
                UPDATE experiment_plans
                SET status = 'completed',
                    reason = ?
                WHERE hypothesis_id = ?
            """, (
                f"Completed experiment {eid}",
                row["hypothesis_id"]
            ))

            completed += 1

    print("Catalog experiments completed:", completed)


if __name__ == "__main__":
    main()
