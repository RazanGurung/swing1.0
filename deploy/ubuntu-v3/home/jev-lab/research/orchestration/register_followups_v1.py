import json
import sqlite3

from orchestration.queue_v1 import ROOT

from orchestration.test_specs_v1 import validate_spec

RESEARCH_DB = ROOT / "storage/jev_research.db"


def register_followups(record, draft):

    if record["prompt_version"] != "experiment_analyst_v4":
        raise ValueError("Unsupported analyst version")

    if record["status"] != "guardrails_passed_unreviewed":
        raise ValueError("Invalid analysis status")

    experiment_id = record["experiment_id"]
    reference = str(draft.relative_to(ROOT))

    with sqlite3.connect(RESEARCH_DB) as conn:

        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")

        existing = conn.execute("""
            SELECT id FROM hypotheses
            WHERE json_valid(rationale)
            AND json_extract(
                CASE WHEN json_valid(rationale)
                THEN rationale ELSE '{}' END,
                '$.draft_reference'
            ) = ?
        """, (reference,)).fetchall()

        if existing:
            return [row[0] for row in existing]

        experiment = conn.execute("""
            SELECT metrics_json
            FROM experiments
            WHERE id = ?
            AND status = 'completed'
        """, (experiment_id,)).fetchone()

        if not experiment:
            raise ValueError("Original experiment unavailable")

        report = json.loads(experiment[0])

        if len(report["results"]) != 1:
            raise ValueError("Follow-up scope requires one result group")

        result = report["results"][0]

        evidence_ids = [
            row[0]
            for row in conn.execute("""
                SELECT DISTINCT evidence_id
                FROM experiment_evidence
                WHERE experiment_id = ?
            """, (experiment_id,))
        ]

        if not evidence_ids:
            raise ValueError("Experiment evidence missing")

        registered = []

        for h in record["output"]["hypotheses"]:

            validate_spec(h["test_spec"])

            rationale = {
                "type": "autonomous_experiment_proposal",
                "experiment_id": experiment_id,
                "evidence_ids": evidence_ids,
                "draft_reference": reference,
                "scope": {
                    "symbol": result["symbol"],
                    "direction": result["direction"]
                },
                "measurement": h["measurement"],
                "test": h["test"],
                "required_data": h["required_data"],
                "test_spec": h["test_spec"],
                "review_status": "unreviewed"
            }

            hid = conn.execute("""
                INSERT INTO hypotheses (
                    title, hypothesis, rationale,
                    falsification_criteria,
                    model, prompt_version, status
                ) VALUES (?, ?, ?, ?, ?, ?, 'proposed')
            """, (
                h["title"],
                h["claim"],
                json.dumps(rationale),
                h["falsifier"],
                record["model"],
                record["prompt_version"]
            )).lastrowid

            registered.append(hid)

    return registered
