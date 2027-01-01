import json
import time
import urllib.request
import subprocess
from pathlib import Path
from datetime import datetime, timezone

BASE = "http://127.0.0.1:11434"

MODELS = [
    "qwen3:1.7b",
    "qwen3.5:2b",
    "qwen3.5:4b",
    "phi4-mini:3.8b",
    "gemma4:e2b-it-qat",
    "gemma4:e4b-it-qat"
]

CASES = [
    {
        "id": "R01",
        "category": "fundamental_shock",
        "evidence": {
            "E1": "BTC was trading above its weekly VWAP.",
            "E2": "CVD and price were rising before the announcement.",
            "E3": "An unexpected central bank rate increase was announced.",
            "E4": "BTC subsequently declined by 4%.",
            "E5": "Open interest declined by 12%.",
            "E6": "No confirmed liquidation data is available."
        },
        "task": (
            "Explain the reversal. Propose two alternative hypotheses "
            "and design tests that could distinguish between them."
        )
    },
    {
        "id": "R02",
        "category": "conflicting_market_data",
        "evidence": {
            "E1": "Hyperliquid reports positive perpetual CVD.",
            "E2": "Exchange B reports negative perpetual CVD.",
            "E3": "Exchange B uses a different aggregation interval.",
            "E4": "Exchange C liquidation feed is unavailable.",
            "E5": "BTC price is nearly unchanged.",
            "E6": "Aggregate open interest is increasing."
        },
        "task": (
            "Interpret the conflicting observations and explain "
            "how to investigate whether the divergence is genuine."
        )
    },
    {
        "id": "R03",
        "category": "skill_vs_luck",
        "evidence": {
            "E1": "A hypothetical strategy completed 10 simulated trades.",
            "E2": "Eight trades were profitable.",
            "E3": "Total net profit after costs was positive.",
            "E4": "The overall market rose throughout the test.",
            "E5": "All trades were long positions.",
            "E6": "No benchmark or out-of-sample test was performed."
        },
        "task": (
            "Determine whether these results establish trading skill. "
            "Propose alternative explanations and a validation experiment."
        )
    }
]

hypothesis_schema = {
    "type": "object",
    "properties": {
        "claim": {"type": "string"},
        "evidence_ids": {
            "type": "array",
            "items": {"type": "string"}
        },
        "test": {"type": "string"},
        "falsifier": {"type": "string"}
    },
    "required": [
        "claim", "evidence_ids", "test", "falsifier"
    ],
    "additionalProperties": False
}

SCHEMA = {
    "type": "object",
    "properties": {
        "interpretation": {"type": "string"},
        "hypotheses": {
            "type": "array",
            "items": hypothesis_schema
        },
        "missing_data": {"type": "string"},
        "uncertainty": {"type": "string"}
    },
    "required": [
        "interpretation",
        "hypotheses",
        "missing_data",
        "uncertainty"
    ],
    "additionalProperties": False
}

SYSTEM = """
You are a quantitative cryptocurrency researcher.
Treat all supplied evidence as hypothetical.
Separate observations from explanations.
Do not invent events, statistics or unsupported conclusions.
Provide exactly two alternative, testable hypotheses.
For each hypothesis, cite evidence IDs, propose a test,
and state what result would contradict the hypothesis.
Acknowledge missing information and uncertainty.
Keep the entire response concise and under 180 words.
Respond using the required JSON schema.
"""

def request(endpoint, payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(
        BASE + endpoint,
        data=data,
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=300) as response:
        return json.load(response)

tags = request("/api/tags")
digests = {m["name"]: m.get("digest") for m in tags["models"]}

run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
output = Path("results") / f"reasoning_v1_{run_id}.jsonl"
output.parent.mkdir(parents=True, exist_ok=True)

for model in MODELS:
    print(f"\n========== {model} ==========", flush=True)

    try:
        for case in CASES:
            payload = {
                "model": model,
                "messages": [
                    {"role": "system", "content": SYSTEM},
                    {
                        "role": "user",
                        "content": json.dumps(case)
                    }
                ],
                "format": SCHEMA,
                "stream": False,
                "keep_alive": "2m",
                "options": {
                    "temperature": 0,
                    "seed": 42,
                    "num_ctx": 2048,
                    "num_predict": 512
                }
            }

            if model.startswith(("qwen", "gemma")):
                payload["think"] = False

            started = time.monotonic()

            record = {
                "run_id": run_id,
                "benchmark": "reasoning_v1",
                "model": model,
                "digest": digests.get(model),
                "case": case,
                "configuration": payload
            }

            try:
                response = request("/api/chat", payload)
                raw = response["message"]["content"]

                record["raw_answer"] = raw
                record["done_reason"] = response.get("done_reason")
                record["eval_count"] = response.get("eval_count")
                record["eval_duration"] = response.get("eval_duration")

                answer = json.loads(raw)

                hypotheses = answer.get("hypotheses", [])
                citations = [
                    evidence_id
                    for hypothesis in hypotheses
                    for evidence_id in hypothesis["evidence_ids"]
                ]

                record.update({
                    "answer": answer,
                    "json_valid": True,
                    "hypothesis_count_valid": len(hypotheses) == 2,
                    "evidence_ids_valid": all(
                        x in case["evidence"] for x in citations
                    ),
                    "error": None
                })

                print(f'\n{case["id"]}:', flush=True)
                print(json.dumps(answer, indent=2), flush=True)

            except Exception as exc:
                record["error"] = str(exc)
                print(f'ERROR: {exc}', flush=True)

            record["wall_seconds"] = round(
                time.monotonic() - started, 3
            )

            with output.open("a") as f:
                f.write(json.dumps(record) + "\n")

            print(
                f'Time: {record["wall_seconds"]:.1f}s',
                flush=True
            )

    finally:
        subprocess.run(
            ["ollama", "stop", model],
            check=False,
            capture_output=True
        )

print(f"\nResults saved to: {output}")
