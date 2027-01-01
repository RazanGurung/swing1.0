import json
from orchestration.test_specs_v1 import TEST_SPEC_SCHEMA, validate_spec
from orchestration.quality_policy import tighten, flags
from orchestration.research_feedback import check_prose, check_contrast, for_analysis
import sqlite3
import urllib.request
import sys

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
MODEL = "qwen3.5:4b"

EXPERIMENT_ID = int(sys.argv[1])

with sqlite3.connect(
    (ROOT / "storage/jev_research.db").as_uri()
    + "?mode=ro",
    uri=True
) as conn:

    conn.row_factory = sqlite3.Row

    experiment = conn.execute("""
        SELECT e.*, h.hypothesis
        FROM experiments e
        JOIN hypotheses h ON h.id = e.hypothesis_id
        WHERE e.id = ?
        AND e.status = 'completed'
    """, (EXPERIMENT_ID,)).fetchone()

if experiment is None:
    raise ValueError("Completed experiment not found")

report = json.loads(experiment["metrics_json"])


evidence = []

for result in report["results"]:

    if not result["event"] or not result["baseline"]:
        continue

    evidence.append({
        "id": f"E{len(evidence)+1:02}",
        "symbol": result["symbol"],
        "direction": result["direction"],
        "period": result["period"],
        "horizon_hours": result["horizon_hours"],
        "event": result["event"],
        "baseline": result["baseline"],
        "mean_difference_percentage_points":
            result["mean_difference_percentage_points"]
    })

if not evidence:
    raise ValueError("No usable experiment results")

allowed_ids = [item["id"] for item in evidence]

research_input = {
    "review_feedback": for_analysis(EXPERIMENT_ID),
    "experiment_id": EXPERIMENT_ID,
    "hypothesis": experiment["hypothesis"],
    "primary_metric": report.get(
        "parameters", {}
    ).get("metric", "mean_directional_return"),
    "verified_evidence": evidence,
    "limitations": report.get("limitations", []),
    "research_rules": [
        "Compare equivalent groups.",
        "Continuation and reversal rates are not profitability.",
        "Do not assume causal relationships.",
        "New proposals require fresh evidence.",
        "Do not invent missing measurements."
    ]
}

hypothesis_schema = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "claim": {"type": "string"},
        "evidence_ids": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "string",
                "enum": allowed_ids
            }
        },
        "measurement": {"type": "string"},
        "test": {"type": "string"},
        "falsifier": {"type": "string"},
        "required_data": {
            "type": "array",
            "minItems": 1,
            "items": {"type": "string"}
        }
    },
    "required": [
        "title", "claim", "evidence_ids",
        "measurement", "test", "falsifier", "required_data"
    ],
    "additionalProperties": False
}

hypothesis_schema["properties"]["test_spec"] = TEST_SPEC_SCHEMA
hypothesis_schema["required"].append("test_spec")


schema = {
    "type": "object",
    "properties": {
        "assessment": {"type": "string"},
        "hypotheses": {
            "type": "array",
            "minItems": 2,
            "maxItems": 2,
            "items": hypothesis_schema
        }
    },
    "required": ["assessment", "hypotheses"],
    "additionalProperties": False
}


system_prompt = """
You are JEV's scientific market research analyst.

Use verified evidence and previous corrections. Treat review diagnostics as exploratory only.
Do not infer direction from sample size. Prefer independent follow-ups addressing limited coverage.
Use only supplied evidence identifiers. Keep all prose short. For directional comparisons
use higher or lower consistently, with the opposite effect in the falsifier.

Compare event and baseline evidence within the supplied groups. Do not assume unavailable periods or comparison groups.
Identify contradictions without inventing explanations.
Continuation frequency is not expected profitability.

Do not repeat numerical results in generated prose.
Reference evidence identifiers instead.
Do not use digits in prose except valid evidence identifiers.

Generate two genuinely distinct research hypotheses.

For each:
- Claim: a measurable, uncertain market relationship.
- Evidence IDs: observations motivating the claim.
- Measurement: define the actual variable being investigated.
- Test: compare outcomes using that variable.
- Falsifier: specify evidence contradicting the claim.
- Required data: identify the data needed for the test.

The test must measure the variable named in the claim.
Do not use ratios of signed mean returns.
Statistical insignificance alone does not falsify a claim.
New hypotheses require fresh validation data.

Never recommend trades.
Return concise, valid JSON.
"""

policy=research_input["review_feedback"].get("adaptive_policy",{})
tighten(schema,policy,allowed_ids)
if policy:
    system_prompt += "\nPrior review feedback: " + " ".join(policy["instructions"])

payload = {
    "model": MODEL,
    "messages": [
        {
            "role": "system",
            "content": system_prompt
        },
        {
            "role": "user",
            "content": json.dumps(
                research_input,
                separators=(",", ":")
            )
        }
    ],
    "format": schema,
    "think": False,
    "stream": False,
    "keep_alive": 0,
    "options": {
        "temperature": 0,
        "seed": 42,
        "num_ctx": 2048,
        "num_predict": 640
    }
}

def validate(answer):

    if not isinstance(answer, dict):
        raise ValueError("Invalid response")

    if set(answer) != {"assessment", "hypotheses"}:
        raise ValueError("Unexpected response structure")

    if not isinstance(answer["assessment"], str):
        raise ValueError("Invalid assessment")

    if not answer["assessment"].strip():
        raise ValueError("Empty assessment")

    hypotheses = answer["hypotheses"]

    if not isinstance(hypotheses, list) or len(hypotheses) != 2:
        raise ValueError("Expected two hypotheses")

    claims = set()

    for h in hypotheses:

        if set(h) != set(hypothesis_schema["required"]):
            raise ValueError("Invalid hypothesis structure")

        for field in ("title", "claim", "measurement", "test", "falsifier"):

            if not isinstance(h[field], str) or not h[field].strip():
                raise ValueError(f"Invalid {field}")

        refs = h["evidence_ids"]

        if not isinstance(refs, list) or not refs:
            raise ValueError("Missing evidence references")

        if not all(
            isinstance(ref, str) and ref in allowed_ids
            for ref in refs
        ):
            raise ValueError("Invalid evidence reference")

        required = h["required_data"]

        if not isinstance(required, list) or not required:
            raise ValueError("Missing required data")

        if not all(
            isinstance(x, str) and x.strip()
            for x in required
        ):
            raise ValueError("Invalid required data")

        validate_spec(h["test_spec"])
        check_contrast(h)

        claim = h["claim"].strip().casefold()

        if claim in claims:
            raise ValueError("Duplicate claim")

        claims.add(claim)

    prose = [answer["assessment"]]

    for h in hypotheses:
        prose.extend([
            h["title"],
            h["claim"],
            h["measurement"],
            h["test"],
            h["falsifier"]
        ])

    for value in prose:

        check_prose(value, allowed_ids)
    for value in [answer["assessment"]]+[h[key] for h in hypotheses for key in ("title","claim")]:
        flagged=flags(value)
        if flagged:
            raise ValueError("Review required for " + sorted(flagged)[0])

    return answer


run_id = uuid4().hex

record = {
    "run_id": run_id,
    "created_at": datetime.now(timezone.utc).isoformat(),
    "experiment_id": EXPERIMENT_ID,
    "model": MODEL,
    "prompt_version": "experiment_analyst_v4",
    "feedback_version": 2,
    "configuration": payload,
    "status": "unreviewed"
}

try:

    request = urllib.request.Request(
        "http://127.0.0.1:11434/api/chat",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}
    )

    with urllib.request.urlopen(
        request, timeout=300
    ) as response:
        raw = json.load(response)

    record["raw_response"] = raw

    if raw.get("done_reason") == "length":
        raise ValueError("Model response truncated")

    answer = json.loads(raw["message"]["content"])

    record["output"] = validate(answer)
    record["status"] = "guardrails_passed_unreviewed"

except Exception as error:

    record["status"] = "failed"
    record["error"] = str(error)

destination = ROOT / "drafts" / (
    f"analysis-v4-{run_id}.json"
)

destination.write_text(
    json.dumps(record, indent=2),
    encoding="utf-8"
)

print(json.dumps({
    "model": MODEL,
    "experiment_id": EXPERIMENT_ID,
    "status": record["status"],
    "output": record.get("output"),
    "error": record.get("error"),
    "saved_to": str(destination)
}, indent=2))
