from contextlib import closing
import fcntl
import json
import subprocess
import sys

from pathlib import Path

from orchestration.queue_v1 import (
    ROOT,
    connect,
    discover,
    now
)

from memory.jev_publish import append_event
from orchestration.research_feedback import diagnostic


class DraftRejected(Exception):
    def __init__(self, reason, draft):
        super().__init__(reason)
        self.draft = draft


def ensure_analysis_history(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS analysis_attempts (
        job_id INTEGER, experiment_id INTEGER, attempt INTEGER, finished_at TEXT,
        status TEXT, correction TEXT, draft TEXT, error TEXT,
        PRIMARY KEY(job_id,attempt))""")


def reject_draft(job, exc):
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        ensure_analysis_history(conn)
        row = conn.execute("SELECT attempts,status FROM jobs WHERE id=?", (job["id"],)).fetchone()
        if not row or row["status"] != "running":
            raise RuntimeError("Analysis job ownership lost")
        retry = row["attempts"] < 3 and job["job_type"] == "general_analysis"
        status = "pending" if retry else "failed"
        conn.execute("""INSERT INTO analysis_attempts VALUES(?,?,?,?,?,?,?,?)""",
                     (job["id"],job["experiment_id"],row["attempts"],now(),
                      "retry" if retry else "exhausted",diagnostic(exc),exc.draft,str(exc)[:500]))
        conn.execute("""UPDATE jobs SET status=?,finished_at=?,output_reference=?,error=?
                        WHERE id=?""", (status,None if retry else now(),exc.draft,
                                       str(exc)[:500],job["id"]))
    return retry


RUNTIME = ROOT / "runtime"
PUBLISH = RUNTIME / "publish"

RUNTIME.mkdir(parents=True, exist_ok=True)


def event(job, status, message):

    try:
        append_event(
            PUBLISH,
            "research.analysis",
            "research-worker",
            run_id=f"job-{job['id']}",
            status=status,
            experiment_id=f"X-{job['experiment_id']:06d}",
            message=message
        )
    except Exception as exc:
        print("Activity publication warning:", exc)


def claim():

    with closing(connect()) as conn, conn:

        conn.execute("BEGIN IMMEDIATE")

        # This worker holds the exclusive process lock.
        # Previously running jobs indicate interruption.

        conn.execute("""
            UPDATE jobs
            SET status = 'failed',
                finished_at = ?,
                error = 'Previous worker interrupted'
            WHERE status = 'running'
        """, (now(),))

        row = conn.execute("""
            SELECT *
            FROM jobs
            WHERE status = 'pending'
            ORDER BY id
            LIMIT 1
        """).fetchone()

        if row is None:
            return None

        conn.execute("""
            UPDATE jobs
            SET status = 'running',
                attempts = attempts + 1,
                started_at = ?,
                finished_at = NULL,
                error = NULL
            WHERE id = ?
            AND status = 'pending'
        """, (now(), row["id"]))

        return dict(row)


def finish(job_id, status, output=None, error=None):

    with closing(connect()) as conn, conn:

        conn.execute("""
            UPDATE jobs
            SET status = ?,
                finished_at = ?,
                output_reference = ?,
                error = ?
            WHERE id = ?
            AND status = 'running'
        """, (
            status, now(), output, error, job_id
        ))


def execute(job):

    agents = {
        "general_analysis": (
            "agents.analyze_experiment_v4",
            "experiment_analyst_v4"
        ),
        "experiment_analysis": (
            "agents.analyze_experiment_v2",
            "experiment_analyst_v2"
        ),
        "prospective_analysis": (
            "agents.analyze_experiment_v3",
            "experiment_analyst_v3"
        )
    }

    if job["job_type"] not in agents:
        raise ValueError("Unsupported job type")

    agent, expected_version = agents[job["job_type"]]

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            agent,
            str(job["experiment_id"])
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=330
    )

    if result.returncode != 0:
        raise RuntimeError(result.stderr[-1500:])

    output = json.loads(result.stdout)

    draft = Path(output["saved_to"]).resolve()

    if not draft.is_relative_to(ROOT / "drafts"):
        raise ValueError("Invalid output location")

    record = json.loads(draft.read_text())

    if (record.get("experiment_id")==job["experiment_id"]
            and record.get("prompt_version")==expected_version
            and record.get("status")==output.get("status")=="failed"):
        raise DraftRejected(record.get("error") or "Agent validation failed", str(draft.relative_to(ROOT)))
    if (
        output.get("status") != "guardrails_passed_unreviewed"
        or record["experiment_id"] != job["experiment_id"]
        or record["status"] != "guardrails_passed_unreviewed"
        or record["prompt_version"] != expected_version
    ):
        raise ValueError("Draft validation failed")

    if expected_version == "experiment_analyst_v4":

        from orchestration.register_followups_v1 import (
            register_followups
        )

        ids = register_followups(record, draft)

        print("New follow-up hypotheses:", ids)

    return str(draft.relative_to(ROOT))



def scan_market_events():

    dataset = (
        ROOT / "datasets/snapshot-20261224T070159Z"
    )

    try:

        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "orchestration.detect_events_v1",
                str(dataset)
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=60
        )

        print(result.stdout)

        if result.returncode != 0:
            print("Market scan failed:", result.stderr[-1500:])

    except Exception as exc:
        print("Market scan failed:", exc)


def main():

    with (RUNTIME / "research-worker.lock").open("a") as lock:

        try:
            fcntl.flock(
                lock,
                fcntl.LOCK_EX | fcntl.LOCK_NB
            )
        except BlockingIOError:
            print("Another research worker is running")
            return

        from orchestration.performance_v1 import run as assess
        try:
            run_cycle()
        finally:
            # Even rejected drafts must inform the following scheduled pass.
            assess()


def run_cycle():
    scan_market_events()

    try:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "orchestration.measure_outcomes_v1"
            ],
            cwd=ROOT,
            timeout=30,
            check=True
        )
    except Exception as exc:
        print("Outcome measurement failed:", exc)

    try:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "orchestration.prospective_pilot_v1"
            ],
            cwd=ROOT,
            timeout=30,
            check=True
        )
    except Exception as exc:
        print("Prospective experiment failed:", exc)

    try:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "orchestration.experiment_planner_v1"
            ],
            cwd=ROOT,
            timeout=30,
            check=True
        )
    except Exception as exc:
        print("Experiment planning failed:", exc)

    try:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "orchestration.catalog_executor_v1"
            ],
            cwd=ROOT,
            timeout=30,
            check=True
        )
    except Exception as exc:
        print("Catalog experiment failed:", exc)

    try:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "orchestration.scientific_critic_v1"
            ],
            cwd=ROOT,
            timeout=90,
            check=True
        )
    except Exception as exc:
        print("Scientific validation failed:", exc)

    print("New research jobs:", discover())

    job = claim()

    if job is None:
        print("No pending analysis jobs")
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "orchestration.adaptive_investigator"
            ],
            cwd=ROOT,
            timeout=210
        )
        if result.returncode != 0:
            sys.exit(result.returncode)
        return

    print("Executing research job:", job["id"])

    event(job, "started", "Experiment analysis started")

    try:

        output = execute(job)

        finish(
            job["id"],
            "awaiting_review",
            output=output
        )

        event(
            job,
            "succeeded",
            "Analysis draft awaiting scientific review"
        )

        print("Draft saved:", output)

    except DraftRejected as exc:
        retry = reject_draft(job, exc)
        event(job, "warning" if retry else "failed",
              "Draft rejected. Correction queued." if retry else "Draft retry budget exhausted.")
        print("Analysis rejection:", diagnostic(exc), "retry:", retry)

    except Exception as exc:

        finish(
            job["id"],
            "failed",
            error=str(exc)[:1500]
        )

        event(
            job,
            "failed",
            "Research analysis failed"
        )

        print("Research job failed:", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
