import json
import re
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



corrections = [
    "Do not transfer observations between assets or periods.",
    "Positive outcome frequency is not expected profitability.",
    "Compare mean returns using differences, not unstable ratios.",
    "A proposed test must measure the feature in its claim.",
    "Statistical insignificance alone does not falsify a hypothesis.",
    "Previously examined observations are not fresh validation data."
]


labelled_evidence = []

for row in evidence:

    eid, market, period, direction, en, ep, em, bn, bp, bm = row

    labelled_evidence.append(
        f"{eid}: {market}, {period}, {direction}. "
        f"Event sample={en}, continuation={ep}%, "
        f"mean directional return={em}%. "
        f"Baseline sample={bn}, continuation={bp}%, "
        f"mean directional return={bm}%."
    )

research_input = {
    "experiment_id": EXPERIMENT_ID,
    "hypothesis": experiment["hypothesis"],
    "evaluation_horizon": "24 hours",
    "verified_evidence": labelled_evidence,
    "previous_corrections": corrections,
    "limitations": [
        "Previously examined observations are not independent validation data.",
        "No transaction costs included.",
        "Observations may overlap.",
        "No causal or validated profitable edge established."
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

Use verified evidence and previous corrections.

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

        references = re.findall(r"\\bE\\d+\\b", value)

        if any(ref not in allowed_ids for ref in references):
            raise ValueError("Unknown evidence reference in prose")

        cleaned = re.sub(r"\\bE\\d+\\b", "", value)

        if re.search(r"\\d", cleaned):
            raise ValueError("Disallowed numerical restatement")

    return answer


run_id = uuid4().hex

record = {
    "run_id": run_id,
    "created_at": datetime.now(timezone.utc).isoformat(),
    "experiment_id": EXPERIMENT_ID,
    "model": MODEL,
    "prompt_version": "experiment_analyst_v3",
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
    f"analysis-v3-{run_id}.json"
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
