import json
import sqlite3

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "storage" / "jev_research.db"
RESULTS = ROOT / "results"

SUPPORTED = {
    "baseline_v1",
    "structured_v1",
    "reasoning_v1",
    "knowledge_v1",
    "evidence_v1",
}


def encode(value):
    if value is None:
        return None
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        allow_nan=False,
    )


def normalize(record, path, line_number):
    benchmark, file_run = path.stem.rsplit("_", 1)

    run_id = (
        f"{benchmark}:"
        f"{record.get('run_id') or file_run}"
    )

    case = record.get("question", record.get("case"))

    if isinstance(case, dict):
        case_id = case["id"]
        expected = case.get(
            "expected", record.get("expected")
        )
        evidence = record.get(
            "evidence", case.get("evidence", case)
        )
    else:
        case_id = case
        expected = record.get("expected")
        evidence = record.get("evidence")

    if not case_id:
        raise ValueError("Missing case identifier")

    if record.get("mode"):
        case_id = f"{record['mode']}:{case_id}"

    error = record.get("error") or None

    if error is not None and not isinstance(error, str):
        error = encode(error)

    passed = None

    if benchmark in {
        "baseline_v1",
        "structured_v1",
        "evidence_v1",
    } and error is None:

        score = record.get(
            "correct", record.get("passed")
        )

        if isinstance(score, bool):
            passed = int(score)

    duration = record.get(
        "wall_seconds", record.get("seconds")
    )

    original = {
        "source_file": path.name,
        "source_line": line_number,
        "raw_record": record,
    }

    return (
        run_id,
        benchmark,
        record["model"],
        str(case_id),
        encode(evidence),
        expected,
        encode(original),
        passed,
        error,
        duration,
    )


def main():
    if not DB.is_file():
        raise FileNotFoundError(DB)

    conn = sqlite3.connect(DB, timeout=30)
    conn.execute("PRAGMA foreign_keys = ON")

    inserted = 0
    duplicates = 0

    try:
        with conn:
            for path in sorted(RESULTS.glob("*.jsonl")):

                benchmark = path.stem.rsplit("_", 1)[0]

                if benchmark not in SUPPORTED:
                    print(f"Skipped: {path.name}")
                    continue

                file_inserted = 0
                file_duplicates = 0

                with path.open(encoding="utf-8") as file:
                    for number, line in enumerate(file, 1):

                        if not line.strip():
                            continue

                        record = json.loads(line)
                        values = normalize(
                            record, path, number
                        )

                        cursor = conn.execute("""
                            INSERT INTO model_evaluations (
                                run_id,
                                benchmark_version,
                                model,
                                case_id,
                                evidence_json,
                                expected_answer,
                                response_json,
                                passed,
                                error,
                                duration_seconds
                            )
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            ON CONFLICT(
                                run_id, model, case_id
                            ) DO NOTHING
                        """, values)

                        if cursor.rowcount == 1:
                            file_inserted += 1
                        else:
                            existing = conn.execute("""
                                SELECT response_json
                                FROM model_evaluations
                                WHERE run_id = ?
                                  AND model = ?
                                  AND case_id = ?
                            """, (
                                values[0],
                                values[2],
                                values[3],
                            )).fetchone()

                            if existing[0] != values[6]:
                                raise ValueError(
                                    f"Conflicting record: "
                                    f"{path.name}:{number}"
                                )

                            file_duplicates += 1

                inserted += file_inserted
                duplicates += file_duplicates

                print(
                    f"{path.name}: "
                    f"{file_inserted} inserted, "
                    f"{file_duplicates} existing"
                )

        total = conn.execute(
            "SELECT COUNT(*) FROM model_evaluations"
        ).fetchone()[0]

        print("\nImport completed")
        print("New records:", inserted)
        print("Existing records:", duplicates)
        print("Total evaluations:", total)

    finally:
        conn.close()


if __name__ == "__main__":
    main()
