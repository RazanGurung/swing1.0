import json

from collections import defaultdict


def identifier(prefix, value):
    return f"{prefix}-{value:06d}"


def collect_registries(conn):

    hypotheses = []
    experiments = []
    findings = []

    experiment_links = defaultdict(list)
    evidence_links = defaultdict(set)

    for row in conn.execute("""
        SELECT e.hypothesis_id, x.evidence_id
        FROM experiment_evidence x
        JOIN experiments e ON e.id = x.experiment_id
    """):
        evidence_links[row["hypothesis_id"]].add(
            identifier("E", row["evidence_id"])
        )

    for row in conn.execute("""
        SELECT e.*, h.title AS hypothesis_title
        FROM experiments e
        JOIN hypotheses h ON h.id = e.hypothesis_id
    """):

        eid = identifier("X", row["id"])
        hid = identifier("H", row["hypothesis_id"])

        experiment_links[row["hypothesis_id"]].append(eid)

        report = json.loads(row["metrics_json"] or "{}")

        item = {
            "id": eid,
            "hypothesis_id": hid,
            "title": row["hypothesis_title"],
            "status": row["status"],
            "methodology": row["methodology"],
            "methodology_version": row["methodology_version"],
            "dataset_ref": row["dataset_reference"],
            "created_at": row["created_at"],
            "limitations": (row["limitations"] or "").splitlines(),
        }

        if report.get("experiment") == "volume_continuation_v1":

            results = report.get("results", [])
            pairs = defaultdict(dict)

            for result in results:

                if result["horizon_hours"] != 24:
                    continue

                key = (result["symbol"], result["direction"])

                pairs[key][result["period"]] = (
                    result["mean_difference_percentage_points"]
                )

            comparable = 0
            flips = 0

            for pair in pairs.values():

                a = pair.get("development")
                b = pair.get("holdout")

                if a is not None and b is not None:
                    comparable += 1
                    flips += int(a*b < 0)

            item["metrics"] = {
                "comparison_groups_24h": comparable,
                "advantage_sign_changes_24h": flips
            }

            item["results"] = results

            item["reproducibility"] = {
                "dataset_sha256": report.get("dataset_sha256"),
                "assessment": report.get("status"),
                "parameters": report.get("parameters")
            }

        elif report:
            item["results"] = report

        experiments.append(item)

    for row in conn.execute("SELECT * FROM hypotheses"):

        item = {
            "id": identifier("H", row["id"]),
            "title": row["title"],
            "claim": row["hypothesis"],
            "status": row["status"],
            "falsification_criteria": row["falsification_criteria"],
            "created_at": row["created_at"],
            "evidence_refs": sorted(evidence_links[row["id"]]),
            "experiment_ids": experiment_links[row["id"]],
            "rationale": row["rationale"]
        }

        if row["model"]:
            item["originating_model"] = row["model"]

        if row["prompt_version"]:
            item["prompt_version"] = row["prompt_version"]

        hypotheses.append(item)

    validation_mapping = {
        "unreviewed": "unverified",
        "supported": "unverified",
        "contradicted": "rejected",
        "inconclusive": "inconclusive"
    }

    for row in conn.execute("""
        SELECT f.*, e.hypothesis_id,
               h.title AS hypothesis_title
        FROM findings f
        JOIN experiments e ON e.id = f.experiment_id
        JOIN hypotheses h ON h.id = e.hypothesis_id
    """):

        validation = validation_mapping.get(
            row["validation_status"],
            "unverified"
        )

        kind = (
            "rejected_finding"
            if validation == "rejected"
            else "unresolved_question"
        )

        findings.append({
            "id": identifier("F", row["id"]),
            "hypothesis_id": identifier("H", row["hypothesis_id"]),
            "experiment_id": identifier("X", row["experiment_id"]),
            "title": row["hypothesis_title"],
            "summary": row["conclusion"],
            "kind": kind,
            "validation": validation,
            "limitations": row["limitations"].splitlines(),
            "recommendations": (
                [row["future_research"]]
                if row["future_research"]
                else []
            ),
            "created_at": row["created_at"]
        })

    return {
        "hypotheses": hypotheses,
        "experiments": experiments,
        "findings": findings
    }
