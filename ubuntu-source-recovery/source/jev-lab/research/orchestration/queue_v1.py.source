import sqlite3
import json
import sys

from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]

QUEUE_DB = ROOT / "storage/jev_orchestrator.db"
RESEARCH_DB = ROOT / "storage/jev_research.db"


def now():
    return datetime.now(timezone.utc).isoformat()


def connect():

    conn = sqlite3.connect(QUEUE_DB, timeout=30)
    conn.row_factory = sqlite3.Row

    conn.executescript("""
        CREATE TABLE IF NOT EXISTS jobs (
            id INTEGER PRIMARY KEY,
            job_key TEXT NOT NULL UNIQUE,
            job_type TEXT NOT NULL,
            experiment_id INTEGER NOT NULL,
            status TEXT NOT NULL CHECK (
                status IN (
                    'pending',
                    'running',
                    'awaiting_review',
                    'completed',
                    'failed'
                )
            ),
            attempts INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            started_at TEXT,
            finished_at TEXT,
            output_reference TEXT,
            error TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_jobs_status
        ON jobs(status);
    """)

    return conn




def discover():

    methods = {
        "volume_continuation_v1": (
            "v2", "experiment_analysis"
        ),
        "prospective_expansion_pilot_v1": (
            "v4", "general_analysis"
        ),
        "catalog_directional_response_v1": (
            "v4", "general_analysis"
        )
    }

    with sqlite3.connect(
        RESEARCH_DB.as_uri() + "?mode=ro",
        uri=True
    ) as research:

        experiments = research.execute("""
            SELECT id, methodology_version
            FROM experiments
            WHERE status = 'completed'
            AND methodology_version IN (?, ?, ?)
        """, tuple(methods)).fetchall()

    inserted = 0

    with connect() as queue:

        queue.execute("BEGIN IMMEDIATE")

        for experiment_id, methodology in experiments:

            existing = queue.execute("""
                SELECT id FROM jobs
                WHERE experiment_id = ?
                AND job_type IN (
                    'experiment_analysis',
                    'prospective_analysis',
                    'general_analysis'
                )
            """, (experiment_id,)).fetchone()

            if existing:
                continue

            if methodology != "volume_continuation_v1":

                table = queue.execute("""
                    SELECT name FROM sqlite_master
                    WHERE type = 'table'
                    AND name = 'scientific_reviews'
                """).fetchone()

                if table is None:
                    continue

                audited = queue.execute("""
                    SELECT experiment_id
                    FROM scientific_reviews
                    WHERE experiment_id = ?
                    AND critic_version = 'scientific_critic_v1'
                    AND status = 'audited_unvalidated'
                """, (experiment_id,)).fetchone()

                if audited is None:
                    continue

            version, job_type = methods[methodology]

            cursor = queue.execute("""
                INSERT OR IGNORE INTO jobs (
                    job_key, job_type, experiment_id,
                    status, created_at
                ) VALUES (?, ?, ?, 'pending', ?)
            """, (
                f"analysis-{version}:{experiment_id}",
                job_type,
                experiment_id,
                now()
            ))

            inserted += cursor.rowcount

    return inserted


def adopt_draft(path):

    draft = Path(path).resolve()

    if not draft.is_relative_to(ROOT / "drafts"):
        raise ValueError("Draft outside approved directory")

    record = json.loads(draft.read_text())

    if record["status"] != "guardrails_passed_unreviewed":
        raise ValueError("Draft not eligible for review")

    if record["prompt_version"] != "experiment_analyst_v2":
        raise ValueError("Unexpected analyst version")

    discover()

    with connect() as queue:

        cursor = queue.execute("""
            UPDATE jobs
            SET status = 'awaiting_review',
                output_reference = ?,
                finished_at = ?
            WHERE job_key = ?
            AND status = 'pending'
        """, (
            str(draft.relative_to(ROOT)),
            now(),
            f"analysis-v2:{record['experiment_id']}"
        ))

        print("Existing draft adopted:", cursor.rowcount)


def show():

    with connect() as queue:

        rows = queue.execute("""
            SELECT id, job_type, experiment_id,
                   status, attempts, output_reference
            FROM jobs
            ORDER BY id
        """).fetchall()

    print(json.dumps(
        [dict(row) for row in rows],
        indent=2
    ))


if __name__ == "__main__":

    action = sys.argv[1] if len(sys.argv) > 1 else "show"

    if action == "discover":
        print("New jobs:", discover())

    elif action == "adopt":
        adopt_draft(sys.argv[2])

    elif action == "show":
        show()

    else:
        raise SystemExit("Unknown action")
