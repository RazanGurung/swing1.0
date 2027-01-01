import csv
import json
import sys
import hashlib

from pathlib import Path
from collections import defaultdict
from statistics import mean, median
from datetime import datetime

ROOT = Path(sys.argv[1]).resolve()
SOURCE = ROOT / "candles_4h.csv"

manifest = json.loads(
    (ROOT / "manifest.json").read_text()
)

with SOURCE.open("rb") as f:
    digest = hashlib.file_digest(f, "sha256").hexdigest()

if digest != manifest["dataset_sha256"]:
    raise ValueError("Dataset checksum mismatch")

LOOKBACK = 20
PRICE_THRESHOLD = 0.02
VOLUME_THRESHOLD = 1.5
HORIZONS = (1, 2, 6, 12)

CUTOFF = int(
    datetime.fromisoformat(
        "2026-07-01T00:00:00+00:00"
    ).timestamp() * 1000
)

markets = defaultdict(list)

with SOURCE.open() as f:

    for row in csv.DictReader(f):

        markets[row["symbol"]].append({
            "t": int(row["open_time_ms"]),
            "T": int(row["close_time_ms"]),
            "o": float(row["open"]),
            "c": float(row["close"]),
            "v": float(row["volume"])
        })

groups = defaultdict(list)

for symbol, candles in markets.items():

    candles.sort(key=lambda r: r["t"])

    for i in range(LOOKBACK, len(candles)-1):

        current = candles[i]

        previous_volume = median(
            r["v"] for r in candles[i-LOOKBACK:i]
        )

        if previous_volume <= 0:
            continue

        price_change = current["c"] / current["o"] - 1
        relative_volume = current["v"] / previous_volume

        if price_change == 0:
            continue

        direction = 1 if price_change > 0 else -1
        direction_name = "up" if direction == 1 else "down"

        event = (
            abs(price_change) >= PRICE_THRESHOLD
            and relative_volume >= VOLUME_THRESHOLD
        )

        period = (
            "development"
            if current["T"] < CUTOFF
            else "holdout"
        )

        group = "event" if event else "baseline"

        for horizon in HORIZONS:

            if i + horizon >= len(candles):
                continue

            future = candles[i + horizon]

            # Prevent development outcomes crossing
            # into the holdout period.
            if period == "development" and future["T"] >= CUTOFF:
                continue

            entry = candles[i+1]["o"]

            forward_return = direction * (
                future["c"] / entry - 1
            )

            key = (
                symbol,
                period,
                direction_name,
                horizon * 4,
                group
            )

            groups[key].append(forward_return)

def summarize(values):

    if not values:
        return None

    return {
        "sample_size": len(values),
        "positive_rate": sum(
            r > 0 for r in values
        ) / len(values),

        "mean_return_pct": mean(values) * 100,
        "median_return_pct": median(values) * 100,
        "worst_return_pct": min(values) * 100,
        "best_return_pct": max(values) * 100
    }

results = []

keys = sorted({
    key[:4] for key in groups
})

for symbol, period, direction, hours in keys:

    event = summarize(groups[
        (symbol, period, direction, hours, "event")
    ])

    baseline = summarize(groups[
        (symbol, period, direction, hours, "baseline")
    ])

    difference = None

    if event and baseline:
        difference = (
            event["mean_return_pct"]
            - baseline["mean_return_pct"]
        )

    results.append({
        "symbol": symbol,
        "period": period,
        "direction": direction,
        "horizon_hours": hours,
        "event": event,
        "baseline": baseline,
        "mean_difference_percentage_points": difference
    })

report = {
    "experiment": "volume_continuation_v1",
    "hypothesis": "Large high-volume candles predict continuation",
    "dataset_id": manifest["dataset_id"],
    "dataset_sha256": digest,
    "parameters": {
        "lookback": LOOKBACK,
        "price_threshold": PRICE_THRESHOLD,
        "relative_volume_threshold": VOLUME_THRESHOLD,
        "horizons_hours": [h*4 for h in HORIZONS],
        "holdout_start": "2026-07-01T00:00:00Z"
    },
    "status": "descriptive_unvalidated",
    "limitations": [
        "Returns are gross and exclude trading costs.",
        "Observations and horizons may overlap.",
        "Sample observations are not independent.",
        "No causal relationship is established.",
        "No profitability claim is established."
    ],
    "results": results
}

destination = ROOT / "volume_continuation_v1.json"

with destination.open("x") as f:
    json.dump(report, f, indent=2)

print("\n========== 24H RESULTS ==========\n")

for r in results:

    if r["horizon_hours"] != 24:
        continue

    e = r["event"]
    b = r["baseline"]

    if not e or not b:
        continue

    print(
        f'{r["symbol"]} | '
        f'{r["period"]} | '
        f'{r["direction"]}'
    )

    print(
        f'Event: n={e["sample_size"]}, '
        f'continuation={e["positive_rate"]:.1%}, '
        f'mean={e["mean_return_pct"]:.3f}%'
    )

    print(
        f'Baseline: n={b["sample_size"]}, '
        f'continuation={b["positive_rate"]:.1%}, '
        f'mean={b["mean_return_pct"]:.3f}%'
    )

    print(
        f'Difference: '
        f'{r["mean_difference_percentage_points"]:.3f} pp\n'
    )

print("Full results saved to:", destination)
