import json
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

    if result["horizon_hours"] != 24:
        continue

    e = result["event"]
    b = result["baseline"]

    if not e or not b:
        continue

    evidence.append([
        f"E{len(evidence)+1:02}",
        result["symbol"],
        result["period"],
        result["direction"],
        e["sample_size"],
        round(e["positive_rate"] * 100, 1),
        round(e["mean_return_pct"], 3),
        b["sample_size"],
        round(b["positive_rate"] * 100, 1),
        round(b["mean_return_pct"], 3)
    ])

if not evidence:
    raise ValueError("No usable experiment evidence")

allowed_ids = [row[0] for row in evidence]

research_input = {
    "experiment_id": EXPERIMENT_ID,
    "hypothesis": experiment["hypothesis"],
    "horizon_hours": 24,
    "columns": [
        "id", "market", "period", "direction",
        "event_n", "event_positive_pct",
        "event_mean_return_pct",
        "baseline_n", "baseline_positive_pct",
        "baseline_mean_return_pct"
    ],
    "evidence": evidence,
    "limitations": [
        "Gross directional returns, no transaction costs.",
        "Observations may overlap.",
        "No causal or profitable edge established.",
        "Holdout results have been observed."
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
        "test", "falsifier", "required_data"
    ],
    "additionalProperties": False
}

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
You are JEV's quantitative research analyst.

Analyze only the supplied experiment evidence.
Positive rate is continuation frequency, not profitability.
Mean directional returns may be negative despite high
continuation frequency.

Compare development and holdout results.
Distinguish observed relationships from explanations.
Do not invent market events or causal claims.
Do not claim a statistically validated trading edge.

Propose exactly two distinct testable follow-up hypotheses.
For each, cite supplied evidence IDs, define a measurable
test, a falsification criterion and required data.
New hypotheses require fresh validation data.

Do not recommend or execute trades.
Keep all fields concise.
Return valid JSON.
"""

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

        for field in ("title", "claim", "test", "falsifier"):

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

        claim = h["claim"].strip().casefold()

        if claim in claims:
            raise ValueError("Duplicate claim")

        claims.add(claim)

    return answer


run_id = uuid4().hex

record = {
    "run_id": run_id,
    "created_at": datetime.now(timezone.utc).isoformat(),
    "experiment_id": EXPERIMENT_ID,
    "model": MODEL,
    "prompt_version": "experiment_analyst_v1",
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
    record["status"] = "structure_valid"

except Exception as error:

    record["status"] = "failed"
    record["error"] = str(error)

destination = ROOT / "drafts" / (
    f"analysis-{run_id}.json"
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
