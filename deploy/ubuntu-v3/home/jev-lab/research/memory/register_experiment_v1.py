import json
import sqlite3
import hashlib
import sys

from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
DATASET = Path(sys.argv[1]).resolve()

DB = ROOT / "storage/jev_research.db"

REPORT = DATASET / "volume_continuation_v1.json"
MANIFEST = DATASET / "manifest.json"
CSV = DATASET / "candles_4h.csv"

report = json.loads(REPORT.read_text())
manifest = json.loads(MANIFEST.read_text())

with CSV.open("rb") as f:
    digest = hashlib.file_digest(f, "sha256").hexdigest()

if (
    digest != manifest["dataset_sha256"]
    or digest != report["dataset_sha256"]
):
    raise ValueError("Dataset integrity verification failed")

if report["experiment"] != "volume_continuation_v1":
    raise ValueError("Unexpected experiment version")

dataset_reference = (
    str(DATASET.relative_to(ROOT))
    + "#sha256:" + digest
)

now = datetime.now(timezone.utc).isoformat()

observed_at = datetime.fromtimestamp(
    manifest["snapshot_time_ms"] / 1000,
    timezone.utc
).isoformat()

limitations = "\n".join(report["limitations"])

pairs = {}

for row in report["results"]:

    if row["horizon_hours"] != 24:
        continue

    key = (row["symbol"], row["direction"])

    pairs.setdefault(key, {})[row["period"]] = (
        row["mean_difference_percentage_points"]
    )

flips = 0
comparable = 0

for pair in pairs.values():

    a = pair.get("development")
    b = pair.get("holdout")

    if a is not None and b is not None:
        comparable += 1
        if a*b < 0:
            flips += 1

conclusion = (
    "Descriptive 24-hour results show inconsistent "
    "continuation advantages across assets and periods. "
    f"Mean return advantage changed sign in "
    f"{flips} of {comparable} comparable groups. "
    "The evidence does not establish a robust market edge."
)

future_research = (
    "Investigate trend and volatility regimes, "
    "return distributions, extreme observations, "
    "dependence-aware uncertainty estimates, "
    "transaction costs, CVD, open interest and funding."
)

conn = sqlite3.connect(DB)

try:

    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("BEGIN IMMEDIATE")

    existing = conn.execute("""
        SELECT id, metrics_json
        FROM experiments
        WHERE methodology_version = ?
        AND dataset_reference = ?
    """, (
        "volume_continuation_v1",
        dataset_reference
    )).fetchone()

    if existing:

        if json.loads(existing[1]) != report:
            raise ValueError("Existing experiment conflicts")

        print("Experiment already registered:", existing[0])
        conn.rollback()
        sys.exit(0)

    hypothesis_id = conn.execute("""
        INSERT INTO hypotheses (
            title,
            hypothesis,
            rationale,
            falsification_criteria,
            status
        ) VALUES (?, ?, ?, ?, ?)
    """, (
        "High-volume price expansion",
        "Large high-volume candles predict price continuation.",
        "Elevated volume accompanying expansion may "
        "indicate persistent directional pressure.",
        "Evaluate continuation and mean return relative "
        "to a same-direction baseline across periods. "
        "Formal statistical rejection requires further testing.",
        "inconclusive"
    )).lastrowid

    experiment_id = conn.execute("""
        INSERT INTO experiments (
            hypothesis_id,
            methodology,
            methodology_version,
            dataset_reference,
            status,
            metrics_json,
            limitations
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (
        hypothesis_id,
        json.dumps(report["parameters"]),
        "volume_continuation_v1",
        dataset_reference,
        "completed",
        json.dumps(report),
        limitations
    )).lastrowid

    evidence_id = conn.execute("""
        INSERT INTO evidence (
            source,
            source_reference,
            timeframe,
            observed_at,
            available_at,
            data_json
        ) VALUES (?, ?, ?, ?, ?, ?)
    """, (
        "JEV historical candle dataset",
        str(MANIFEST.relative_to(ROOT)),
        "4h",
        observed_at,
        now,
        json.dumps(manifest)
    )).lastrowid

    conn.execute("""
        INSERT INTO experiment_evidence (
            experiment_id,
            evidence_id,
            role
        ) VALUES (?, ?, ?)
    """, (
        experiment_id,
        evidence_id,
        "context"
    ))

    finding_id = conn.execute("""
        INSERT INTO findings (
            experiment_id,
            conclusion,
            validation_status,
            limitations,
            future_research
        ) VALUES (?, ?, ?, ?, ?)
    """, (
        experiment_id,
        conclusion,
        "inconclusive",
        limitations,
        future_research
    )).lastrowid

    conn.commit()

    print("Registration completed")
    print("Hypothesis ID:", hypothesis_id)
    print("Experiment ID:", experiment_id)
    print("Evidence ID:", evidence_id)
    print("Finding ID:", finding_id)
    print("Conclusion:", conclusion)

except Exception:
    conn.rollback()
    raise

finally:
    conn.close()
