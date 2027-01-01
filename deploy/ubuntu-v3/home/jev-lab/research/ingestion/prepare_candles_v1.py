import csv
import gzip
import json
import hashlib
import sys

from decimal import Decimal
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()

SOURCE = ROOT / "source.json.gz"
OUTPUT = ROOT / "candles_4h.csv"
MANIFEST = ROOT / "manifest.json"

FIELDS = ("t", "T", "o", "h", "l", "c", "v", "n")
INTERVAL_MS = 14400000

with SOURCE.open("rb") as f:
    digest = hashlib.file_digest(f, "sha256").hexdigest()

expected = (ROOT / "SHA256SUMS").read_text().split()[0]

if digest != expected:
    raise ValueError("Source checksum mismatch")

if OUTPUT.exists() or MANIFEST.exists():
    raise FileExistsError("Dataset output already exists")

rows = []
counts = {}
excluded = {}

def numeric(value):
    x = Decimal(str(value))
    if not x.is_finite():
        raise ValueError("Non-finite numeric value")
    return x

with gzip.open(SOURCE, "rt") as f:

    header = json.loads(next(f))

    if header["version"] != 2:
        raise ValueError("Unsupported snapshot version")

    snapshot_ms = int(header["savedAtMs"])

    for line in f:

        record = json.loads(line, parse_float=Decimal)
        symbol = record.get("coin")

        if symbol not in ("BTC", "ETH"):
            continue

        if record.get("interval") != "4h":
            continue

        if symbol in counts:
            raise ValueError("Duplicate market series")

        lengths = [len(record[k]) for k in FIELDS]

        if len(set(lengths)) != 1:
            raise ValueError(f"{symbol}: Unequal columns")

        counts[symbol] = 0
        excluded[symbol] = 0
        previous = None

        for values in zip(*(record[k] for k in FIELDS)):

            t, T, o, h, l, c, v, n = map(numeric, values)

            if t != int(t) or T != int(T):
                raise ValueError("Invalid timestamp")

            t, T = int(t), int(T)

            if T >= snapshot_ms:
                excluded[symbol] += 1
                continue

            if t < 0 or t % INTERVAL_MS:
                raise ValueError("Timestamp misalignment")

            if T - t + 1 != INTERVAL_MS:
                raise ValueError("Invalid candle duration")

            if previous is not None and t-previous != INTERVAL_MS:
                raise ValueError(f"{symbol}: Gap or duplicate")

            if (
                min(o,h,l,c) <= 0
                or h < max(o,c,l)
                or l > min(o,c,h)
                or v < 0
                or n < 0
                or n != int(n)
            ):
                raise ValueError(f"{symbol}: Invalid OHLCV")

            rows.append([
                symbol, "4h", t, T,
                o, h, l, c, v, int(n)
            ])

            previous = t
            counts[symbol] += 1

if set(counts) != {"BTC", "ETH"} or not all(counts.values()):
    raise ValueError("Required market data missing")

rows.sort(key=lambda r: (r[0], r[2]))

with OUTPUT.open("x", newline="") as f:

    writer = csv.writer(f)

    writer.writerow([
        "symbol", "timeframe",
        "open_time_ms", "close_time_ms",
        "open", "high", "low", "close",
        "volume", "trade_count"
    ])

    writer.writerows(rows)

with OUTPUT.open("rb") as f:
    output_digest = hashlib.file_digest(f, "sha256").hexdigest()

manifest = {
    "schema_version": 1,
    "dataset_id": ROOT.name,
    "source": "JEV candle snapshot",
    "source_version": header["version"],
    "snapshot_time_ms": snapshot_ms,
    "source_sha256": digest,
    "dataset_sha256": output_digest,
    "timeframe": "4h",
    "symbols": sorted(counts),
    "closed_candles": counts,
    "excluded_unfinished": excluded,
    "total_rows": len(rows),
    "quality_status": "passed",
    "data_type": "retrospective_snapshot",
    "historical_availability_verified": False
}

with MANIFEST.open("x") as f:
    json.dump(manifest, f, indent=2)

print(json.dumps(manifest, indent=2))
print("\nResearch dataset created successfully.")
