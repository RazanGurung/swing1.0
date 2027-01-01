import json
import sqlite3
import argparse

from pathlib import Path
from contextlib import closing

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "storage" / "jev_research.db"


def connect_readonly():
    conn = sqlite3.connect(
        DB.resolve().as_uri() + "?mode=ro",
        uri=True,
        timeout=15,
    )
    conn.row_factory = sqlite3.Row
    return conn


def model_profile(model):
    with closing(connect_readonly()) as conn:
        rows = conn.execute("""
            SELECT
                benchmark_version,
                COUNT(*) AS total,
                SUM(CASE WHEN passed = 1
                    THEN 1 ELSE 0 END) AS passed,
                SUM(CASE WHEN passed = 0
                    THEN 1 ELSE 0 END) AS failed,
                SUM(CASE WHEN error IS NOT NULL
                    THEN 1 ELSE 0 END) AS errors,
                SUM(CASE WHEN passed IS NULL
                    AND error IS NULL
                    THEN 1 ELSE 0 END) AS unscored,
                AVG(duration_seconds) AS avg_seconds
            FROM model_evaluations
            WHERE model = ?
            GROUP BY benchmark_version
        """, (model,)).fetchall()

    profile = []

    for row in rows:
        item = dict(row)
        scored = item["passed"] + item["failed"]

        item["scored_accuracy"] = (
            item["passed"] / scored
            if scored else None
        )

        item["error_rate"] = (
            item["errors"] / item["total"]
        )

        profile.append(item)

    return profile


def supported_findings(limit=5):
    with closing(connect_readonly()) as conn:
        rows = conn.execute("""
            SELECT
                f.id AS finding_id,
                h.id AS hypothesis_id,
                e.id AS experiment_id,
                h.hypothesis,
                f.conclusion,
                f.limitations,
                f.future_research,
                e.methodology_version,
                e.dataset_reference,
                e.metrics_json,
                f.created_at
            FROM findings f
            JOIN experiments e
                ON e.id = f.experiment_id
            JOIN hypotheses h
                ON h.id = e.hypothesis_id
            WHERE f.validation_status = 'supported'
              AND e.status = 'completed'
              AND h.status = 'supported'
            ORDER BY f.created_at DESC
            LIMIT ?
        """, (limit,)).fetchall()

    return [dict(row) for row in rows]


def build_research_context(model):
    findings = supported_findings()

    return {
        "model": model,
        "benchmark_history": model_profile(model),
        "supported_findings": findings,
        "knowledge_status": (
            "Supported findings available."
            if findings else
            "No validated market research findings yet."
        ),
        "limitations": [
            "Benchmark scenarios are hypothetical.",
            "Benchmark accuracy does not establish profitability.",
            "Stored conclusions may require further validation.",
            "Do not invent missing findings or observations.",
        ],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--model",
        default="qwen3.5:4b"
    )
    args = parser.parse_args()

    context = build_research_context(args.model)

    print(json.dumps(context, indent=2))
