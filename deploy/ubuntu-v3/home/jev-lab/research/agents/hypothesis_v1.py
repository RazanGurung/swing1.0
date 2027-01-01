import json
import urllib.request

from uuid import uuid4
from datetime import datetime, timezone
from pathlib import Path

from memory.retrieve import build_research_context

MODEL = "qwen3.5:4b"
ROOT = Path(__file__).resolve().parents[1]
PROMPT_VERSION = "hypothesis_v1"

SCENARIO = {
    "id": "synthetic_btc_001",
    "type": "hypothetical",
    "symbol": "BTC",
    "timeframe": "4h",
    "observations": {
        "E1": "BTC price increased by 3%.",
        "E2": "Cumulative volume delta declined.",
        "E3": "Open interest increased by 8%.",
        "E4": "Perpetual funding became more positive.",
    },
    "missing_data": [
        "Spot and perpetual CVD breakdown",
        "Liquidation activity",
        "Order book depth",
        "Fundamental news",
        "Cross-exchange positioning",
    ],
}

HYPOTHESIS_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "claim": {"type": "string"},
        "evidence_ids": {
            "type": "array",
            "items": {
                "type": "string",
                "enum": list(SCENARIO["observations"]),
            },
            "minItems": 1,
        },
        "test": {"type": "string"},
        "falsifier": {"type": "string"},
        "required_data": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 1,
        },
    },
    "required": [
        "title",
        "claim",
        "evidence_ids",
        "test",
        "falsifier",
        "required_data",
    ],
    "additionalProperties": False,
}

SCHEMA = {
    "type": "object",
    "properties": {
        "hypotheses": {
            "type": "array",
            "items": HYPOTHESIS_SCHEMA,
            "minItems": 2,
            "maxItems": 2,
        },
        "uncertainty": {"type": "string"},
    },
    "required": ["hypotheses", "uncertainty"],
    "additionalProperties": False,
}

SYSTEM = """
You are JEV's quantitative hypothesis generator.

The current scenario is hypothetical.

CVD is cumulative aggressive buy minus sell volume.
Rising open interest does not establish trade direction.
Positive perpetual funding means longs pay shorts.

Generate exactly two distinct competing hypotheses.

For each:
- Cite only supplied observation IDs.
- Make a testable claim, not a confirmed conclusion.
- Propose a specific test.
- Specify evidence that would falsify the claim.
- List the additional data required.

Never invent market events or missing information.
Do not recommend or execute trades.
Keep the response concise.
Return the required JSON structure.
"""


def validate(result):
    if not isinstance(result, dict):
        raise ValueError("Invalid response object")

    if set(result) != {"hypotheses", "uncertainty"}:
        raise ValueError("Unexpected response structure")

    hypotheses = result.get("hypotheses")

    if not isinstance(hypotheses, list):
        raise ValueError("Missing hypothesis list")

    if len(hypotheses) != 2:
        raise ValueError("Expected exactly two hypotheses")

    claims = set()
    allowed = set(SCENARIO["observations"])

    for item in hypotheses:
        if not isinstance(item, dict):
            raise ValueError("Invalid hypothesis object")

        if set(item) != set(HYPOTHESIS_SCHEMA["required"]):
            raise ValueError("Unexpected hypothesis structure")

        for field in (
            "title", "claim", "test", "falsifier"
        ):
            value = item.get(field)

            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Missing or invalid {field}")

        ids = item["evidence_ids"]

        if not isinstance(ids, list) or not ids:
            raise ValueError("Missing evidence references")

        if not all(
            isinstance(i, str) and i in allowed
            for i in ids
        ):
            raise ValueError("Unknown evidence references")

        data = item["required_data"]

        if not isinstance(data, list) or not data:
            raise ValueError("Missing data requirements")

        if not all(
            isinstance(x, str) and x.strip()
            for x in data
        ):
            raise ValueError("Invalid data requirements")

        claim = item["claim"].strip().casefold()

        if claim in claims:
            raise ValueError("Duplicate hypothesis claim")

        claims.add(claim)

    uncertainty = result.get("uncertainty")

    if not isinstance(uncertainty, str) or not uncertainty.strip():
        raise ValueError("Missing uncertainty assessment")

    return result


def main():
    context = build_research_context(MODEL)

    research_input = {
        "scenario": SCENARIO,
        "previous_findings": context["supported_findings"],
        "knowledge_status": context["knowledge_status"],
    }

    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {
                "role": "user",
                "content": json.dumps(research_input),
            },
        ],
        "format": SCHEMA,
        "think": False,
        "stream": False,
        "keep_alive": 0,
        "options": {
            "temperature": 0,
            "seed": 42,
            "num_ctx": 2048,
            "num_predict": 512,
        },
    }

    run_id = uuid4().hex

    record = {
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "model": MODEL,
        "prompt_version": PROMPT_VERSION,
        "input": research_input,
        "configuration": payload,
        "status": "unreviewed",
    }

    try:
        request = urllib.request.Request(
            "http://127.0.0.1:11434/api/chat",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )

        with urllib.request.urlopen(
            request, timeout=300
        ) as response:
            raw = json.load(response)

        record["raw_response"] = raw

        if raw.get("done_reason") == "length":
            raise ValueError("Model response truncated")

        answer = json.loads(raw["message"]["content"])
        record["hypothesis_output"] = validate(answer)
        record["status"] = "structure_valid"

    except Exception as error:
        record["status"] = "failed"
        record["error"] = str(error)

    destination = ROOT / "drafts" / f"{run_id}.json"

    destination.write_text(
        json.dumps(record, indent=2),
        encoding="utf-8",
    )

    print(json.dumps({
        "status": record["status"],
        "model": MODEL,
        "output": record.get("hypothesis_output"),
        "error": record.get("error"),
        "saved_to": str(destination),
    }, indent=2))


if __name__ == "__main__":
    main()
