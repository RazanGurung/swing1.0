import csv
import json
import hashlib
import sqlite3
import math

from pathlib import Path
from statistics import median, mean
from collections import defaultdict
from datetime import datetime

from quant.block_bootstrap_v1 import compare

ROOT = Path(__file__).resolve().parents[1]

DB = ROOT / "storage/jev_research.db"

with sqlite3.connect(DB) as conn:

    row = conn.execute("""
        SELECT dataset_reference, metrics_json
        FROM experiments
        WHERE id = 1
        AND methodology_version = 'volume_continuation_v1'
    """).fetchone()

if row is None:
    raise ValueError("Original experiment missing")

reference, raw = row

report = json.loads(raw)

relative_path, digest = reference.split("#sha256:")

dataset = (ROOT / relative_path).resolve()

if not dataset.is_relative_to(ROOT / "datasets"):
    raise ValueError("Unexpected dataset location")

source = dataset / "candles_4h.csv"

with source.open("rb") as f:

    actual = hashlib.file_digest(f, "sha256").hexdigest()

if actual != digest:
    raise ValueError("Dataset checksum mismatch")

parameters = report["parameters"]

lookback = parameters["lookback"]
threshold = parameters["price_threshold"]
volume_threshold = parameters["relative_volume_threshold"]

cutoff = int(
    datetime.fromisoformat(
        parameters["holdout_start"]
    ).timestamp()*1000
)

markets = defaultdict(list)

with source.open() as f:

    for row in csv.DictReader(f):

        markets[row["symbol"]].append({
            "t": int(row["open_time_ms"]),
            "T": int(row["close_time_ms"]),
            "o": float(row["open"]),
            "c": float(row["close"]),
            "v": float(row["volume"])
        })

groups = defaultdict(list)

for symbol, rows in markets.items():

    rows.sort(key=lambda r: r["t"])

    for i in range(lookback, len(rows)-6):

        current = rows[i]
        future = rows[i+6]

        previous = median(
            x["v"] for x in rows[i-lookback:i]
        )

        if previous <= 0:
            continue

        change = current["c"]/current["o"]-1

        if change == 0:
            continue

        direction = "up" if change > 0 else "down"
        factor = 1 if change > 0 else -1

        period = (
            "development"
            if current["T"] < cutoff
            else "holdout"
        )

        if (
            period == "development"
            and future["T"] >= cutoff
        ):
            continue

        triggered = (
            abs(change) >= threshold
            and current["v"]/previous >= volume_threshold
        )

        response = factor * (
            future["c"]/rows[i+1]["o"]-1
        ) * 100

        groups[(symbol, period, direction)].append({
            "time_ms": current["t"],
            "triggered": triggered,
            "return_pct": response
        })

original = {
    (r["symbol"], r["period"], r["direction"]): r
    for r in report["results"]
    if r["horizon_hours"] == 24
}

reviews = []

for key, observations in sorted(groups.items()):

    expected = original[key]

    events = [
        x["return_pct"]
        for x in observations if x["triggered"]
    ]

    baseline = [
        x["return_pct"]
        for x in observations if not x["triggered"]
    ]

    reproduced = (
        len(events) == expected["event"]["sample_size"]
        and len(baseline) == expected["baseline"]["sample_size"]
        and math.isclose(
            mean(events),
            expected["event"]["mean_return_pct"],
            abs_tol=1e-9
        )
        and math.isclose(
            mean(baseline),
            expected["baseline"]["mean_return_pct"],
            abs_tol=1e-9
        )
    )

    if not reproduced:
        raise ValueError(f"Reproduction failed: {key}")

    stats = compare(observations)

    review = {
        "symbol": key[0],
        "period": key[1],
        "direction": key[2],
        "reproduction_passed": reproduced,
        **stats
    }

    reviews.append(review)

    print("\n", *key)
    print("Reproduction: PASS")
    print("Event sample:", stats["event_n"])
    print("Event time blocks:", stats["event_blocks"])
    print("Mean difference:",
          round(stats["mean_difference_pp"], 4))

    interval = stats["exploratory_95pct_interval_pp"]

    print(
        "Exploratory interval:",
        [round(x, 4) for x in interval]
        if interval else None
    )

    print("Average positive outcome:",
          stats["event_average_positive_pct"])

    print("Average negative outcome:",
          stats["event_average_negative_pct"])

destination = ROOT / "reviews/scientific_audit_001.json"

destination.write_text(json.dumps({
    "experiment_id": 1,
    "critic_version": "block_bootstrap_v1",
    "dataset_sha256": digest,
    "status": "exploratory_review",
    "promotion_allowed": False,
    "limitations": [
        "Audit designed after original results were examined.",
        "Block length is provisional.",
        "Intervals do not adjust for multiple comparisons.",
        "Observations may remain dependent across blocks.",
        "Independent validation and trading cost analysis required."
    ],
    "results": reviews
}, indent=2))

print("\nScientific review saved:", destination)
