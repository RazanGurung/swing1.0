import math
import sqlite3
from memory.publish_registry_v1 import collect_registries

from collections import defaultdict
from contextlib import closing
from datetime import datetime
from pathlib import Path
from statistics import median

from memory.jev_publish import (
    write_snapshot,
    append_event,
)

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "storage" / "jev_research.db"
PUBLISH = ROOT / "runtime" / "publish"


def evaluation_timestamp(run_id):
    try:
        stamp = run_id.rsplit(":", 1)[-1]
        value = datetime.strptime(stamp, "%Y%m%dT%H%M%SZ")
        return value.strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return None


def collect():
    with closing(sqlite3.connect(
        DB.resolve().as_uri() + "?mode=ro",
        uri=True,
        timeout=15,
    )) as conn:

        conn.row_factory = sqlite3.Row
        conn.execute("BEGIN")

        rows = conn.execute("""
            SELECT
                run_id,
                model,
                benchmark_version,
                passed,
                error,
                duration_seconds
            FROM model_evaluations
        """).fetchall()

        registries = collect_registries(conn)

    groups = defaultdict(list)

    for row in rows:
        key = (
            row["model"],
            row["benchmark_version"],
        )
        groups[key].append(row)

    items = []

    for (model, benchmark), group in sorted(groups.items()):
        item = {
            "id": f"{model}|{benchmark}",
            "model": model,
            "benchmark": benchmark,
            "total": len(group),
            "passed": 0,
            "failed": 0,
            "errors": 0,
            "unscored": 0,
        }

        durations = []
        timestamps = []

        for row in group:
            if row["error"] is not None:
                item["errors"] += 1
            elif row["passed"] == 1:
                item["passed"] += 1
            elif row["passed"] == 0:
                item["failed"] += 1
            else:
                item["unscored"] += 1

            elapsed = row["duration_seconds"]

            if elapsed is not None:
                if math.isfinite(elapsed) and elapsed >= 0:
                    durations.append(elapsed * 1000)

            stamp = evaluation_timestamp(row["run_id"])

            if stamp:
                timestamps.append(stamp)

        if durations:
            durations.sort()
            index = math.ceil(0.95 * len(durations)) - 1

            item["latency_ms"] = {
                "p50": round(median(durations)),
                "p95": round(durations[index]),
            }

        if timestamps:
            item["evaluated_at"] = max(timestamps)

        assert (
            item["passed"]
            + item["failed"]
            + item["errors"]
            + item["unscored"]
            == item["total"]
        )

        items.append(item)

    return items, registries


def main():
    items, registries = collect()

    write_snapshot(
        PUBLISH,
        "model_evaluations.json",
        items,
    )

    for table, records in registries.items():
        write_snapshot(PUBLISH, f"{table}.json", records)
        print(f"{table}: {len(records)} records published")

    total = sum(item["total"] for item in items)

    write_snapshot(
        PUBLISH,
        "status.json",
        {
            "producer": "jev-research-publisher",
            "research_version": "0.2",
            "stage": "manual_export",
            "stage_detail": (
                "Research registries and model evaluations published. "
                "Autonomous research service not configured."
            ),
        },
    )

    append_event(
        PUBLISH,
        "research.published",
        "publisher",
        status="succeeded",
        message=f"Published {total} evaluation records.",
        detail={
            "evaluation_records": total,
            "model_benchmark_groups": len(items),
            "registry_counts": {
                name: len(records)
                for name, records in registries.items()
            },
        },
    )

    print("Publishing completed")
    print("Evaluation records:", total)
    print("Model benchmark groups:", len(items))
    print("Publish directory:", PUBLISH)


if __name__ == "__main__":
    main()
