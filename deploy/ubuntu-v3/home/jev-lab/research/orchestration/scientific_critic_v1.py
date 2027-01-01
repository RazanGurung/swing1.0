import json
import sqlite3
import hashlib
import math

from orchestration.queue_v1 import (
    ROOT, connect, now
)

from quant.block_bootstrap_v1 import compare

RESEARCH_DB = ROOT / "storage/jev_research.db"

VERSION = "scientific_critic_v1"


def audit_prospective(experiment):

    report = json.loads(experiment["metrics_json"])

    if len(report["results"]) != 1:
        raise ValueError("Unexpected experiment result groups")

    result = report["results"][0]

    with sqlite3.connect(RESEARCH_DB) as conn:

        rows = conn.execute("""
            SELECT e.data_json
            FROM evidence e
            JOIN experiment_evidence x
            ON e.id = x.evidence_id
            WHERE x.experiment_id = ?
            AND x.role = 'context'
        """, (experiment["id"],)).fetchall()

    if len(rows) != 1:
        raise ValueError("Expected one experiment evidence record")

    evidence = json.loads(rows[0][0])

    observations = evidence["observations"]

    digest = hashlib.sha256(
        json.dumps(
            observations,
            sort_keys=True,
            separators=(",", ":")
        ).encode()
    ).hexdigest()

    if digest != report["evidence_sha256"]:
        raise ValueError("Evidence checksum mismatch")

    metric = report["parameters"].get(
        "metric", "mean_directional_return"
    )

    data = []

    for row in observations:

        if row["prospective_eligible"] != 1:
            raise ValueError("Ineligible observation")

        if row["symbol"] != result["symbol"]:
            raise ValueError("Market mismatch")

        if row["direction"] != result["direction"]:
            raise ValueError("Direction mismatch")

        if row["horizon_hours"] != result["horizon_hours"]:
            raise ValueError("Horizon mismatch")

        value = row["directional_return_pct"]

        if metric == "continuation_rate":
            value = float(value > 0) * 100

        elif metric == "reversal_rate":
            value = float(value < 0) * 100

        elif metric != "mean_directional_return":
            raise ValueError("Unsupported metric")

        data.append({
            "time_ms": row["open_time_ms"],
            "triggered": bool(row["triggered"]),
            "return_pct": value
        })

    stats = compare(data)

    if stats["event_n"] != result["event"]["sample_size"]:
        raise ValueError("Event sample size mismatch")

    if stats["baseline_n"] != result["baseline"]["sample_size"]:
        raise ValueError("Baseline sample size mismatch")

    if metric == "mean_directional_return":

        expected_event = result["event"]["mean_return_pct"]
        expected_baseline = result["baseline"]["mean_return_pct"]

    elif metric == "continuation_rate":

        expected_event = result["event"]["positive_rate"] * 100
        expected_baseline = result["baseline"]["positive_rate"] * 100

    else:

        expected_event = result["event"]["reversal_rate"] * 100
        expected_baseline = result["baseline"]["reversal_rate"] * 100

    if not math.isclose(
        stats["event_mean_pct"],
        expected_event,
        abs_tol=1e-9
    ):
        raise ValueError("Event result reproduction failed")

    if not math.isclose(
        stats["baseline_mean_pct"],
        expected_baseline,
        abs_tol=1e-9
    ):
        raise ValueError("Baseline result reproduction failed")

    warnings = [
        "Exploratory analysis; no automatic knowledge promotion.",
        "Multiple-comparison adjustment not implemented.",
        "No transaction-cost or execution simulation.",
        "Block dependence may persist."
    ]

    if stats["event_n"] < 30:
        warnings.append("Small event sample")

    if stats["event_blocks"] < 10:
        warnings.append("Limited event-bearing time blocks")

    if stats["successful_resamples"] < 1800:
        warnings.append("Limited successful bootstrap resamples")

    return {
        "experiment_id": experiment["id"],
        "metric": metric,
        "evidence_sha256": digest,
        "reproduction_passed": True,
        "promotion_allowed": False,
        "statistics": stats,
        "warnings": warnings
    }


def main():

    with sqlite3.connect(RESEARCH_DB) as research:

        research.row_factory = sqlite3.Row

        experiments = research.execute("""
            SELECT *
            FROM experiments
            WHERE status = 'completed'
            AND methodology_version IN (
                'prospective_expansion_pilot_v1',
                'catalog_directional_response_v1'
            )
        """).fetchall()

    with connect() as queue:

        queue.execute("""
            CREATE TABLE IF NOT EXISTS scientific_reviews (
                experiment_id INTEGER NOT NULL,
                critic_version TEXT NOT NULL,
                reviewed_at TEXT NOT NULL,
                status TEXT NOT NULL,
                report_json TEXT NOT NULL,
                PRIMARY KEY(experiment_id, critic_version)
            )
        """)

        for experiment in experiments:

            existing = queue.execute("""
                SELECT experiment_id
                FROM scientific_reviews
                WHERE experiment_id = ?
                AND critic_version = ?
            """, (experiment["id"], VERSION)).fetchone()

            if existing:
                continue

            try:

                review = audit_prospective(experiment)
                status = "audited_unvalidated"

            except Exception as exc:

                review = {
                    "experiment_id": experiment["id"],
                    "error": str(exc),
                    "promotion_allowed": False
                }

                status = "failed"

            queue.execute("""
                INSERT INTO scientific_reviews (
                    experiment_id,
                    critic_version,
                    reviewed_at,
                    status,
                    report_json
                ) VALUES (?, ?, ?, ?, ?)
            """, (
                experiment["id"],
                VERSION,
                now(),
                status,
                json.dumps(review)
            ))

            print(
                "Scientific review:",
                experiment["id"],
                status
            )

    print("Scientific review cycle completed")


if __name__ == "__main__":
    main()
