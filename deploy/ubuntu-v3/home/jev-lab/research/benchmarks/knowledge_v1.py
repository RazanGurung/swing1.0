import json
import time
import ast
import hashlib
import urllib.request
import subprocess

from pathlib import Path
from datetime import datetime, timezone

BASE = "http://127.0.0.1:11434"

MODELS = [
    "gemma4:e2b-it-qat",
    "gemma4:e4b-it-qat"
]

KNOWLEDGE = Path("knowledge/core_v1.md").read_text()
KNOWLEDGE_HASH = hashlib.sha256(KNOWLEDGE.encode()).hexdigest()

# Reuse the original schema and instructions without
# executing the previous benchmark.
source = Path("benchmarks/reasoning_v1.py").read_text()
tree = ast.parse(source)
namespace = {}

for node in tree.body:
    if isinstance(node, ast.Assign):
        names = {
            target.id for target in node.targets
            if isinstance(target, ast.Name)
        }

        if names & {"hypothesis_schema", "SCHEMA", "SYSTEM"}:
            module = ast.Module(body=[node], type_ignores=[])
            exec(compile(module, "benchmark_schema", "exec"), namespace)

SCHEMA = namespace["SCHEMA"]
SYSTEM = namespace["SYSTEM"]

CASES = [
    {
        "id": "K01",
        "category": "derivatives_interpretation",
        "evidence": {
            "E1": "ETH price increases by 5%.",
            "E2": "Open interest declines by 15%.",
            "E3": "Funding remains positive.",
            "E4": "Spot trading volume increases.",
            "E5": "Perpetual CVD is unavailable.",
            "E6": "Liquidation data is unavailable."
        },
        "task": (
            "Assess whether the rally was driven by spot demand "
            "or position closures. Propose competing hypotheses "
            "and tests without inventing unavailable information."
        )
    },
    {
        "id": "K02",
        "category": "data_integrity",
        "evidence": {
            "E1": "Exchange A reports CVD in USD.",
            "E2": "Exchange B reports CVD in coin units.",
            "E3": "Exchange B data is delayed by 20 minutes.",
            "E4": "An aggregate indicator reports strong buying.",
            "E5": "BTC price is declining.",
            "E6": "One exchange stopped reporting trades."
        },
        "task": (
            "Investigate whether the aggregate indicator "
            "represents genuine market pressure or unreliable data."
        )
    },
    {
        "id": "K03",
        "category": "strategy_validation",
        "evidence": {
            "E1": "A researcher tested 100 indicator combinations.",
            "E2": "The best combination has a 70% win rate.",
            "E3": "The winning combination was selected after testing.",
            "E4": "Only the best combination was reported.",
            "E5": "Trading costs were not included.",
            "E6": "No independent test period was used."
        },
        "task": (
            "Assess whether the reported performance establishes "
            "predictive skill and design validation experiments."
        )
    }
]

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

output = Path("results") / f"knowledge_v1_{run_id}.jsonl"
output.parent.mkdir(parents=True, exist_ok=True)

for model in MODELS:
    print(f"\n========== {model} ==========", flush=True)

    try:
        for index, case in enumerate(CASES):

            # Alternate execution order to reduce warm-up bias.
            modes = (
                ["baseline", "augmented"]
                if index % 2 == 0
                else ["augmented", "baseline"]
            )

            for mode in modes:

                instructions = SYSTEM

                if mode == "augmented":
                    instructions += "\nREFERENCE KNOWLEDGE:\n" + KNOWLEDGE

                payload = {
                    "model": model,
                    "messages": [
                        {"role": "system", "content": instructions},
                        {
                            "role": "user",
                            "content": json.dumps(case)
                        }
                    ],
                    "format": SCHEMA,
                    "think": False,
                    "stream": False,
                    "keep_alive": "2m",
                    "options": {
                        "temperature": 0,
                        "seed": 42,
                        "num_ctx": 2048,
                        "num_predict": 512
                    }
                }

                started = time.monotonic()

                record = {
                    "run_id": run_id,
                    "model": model,
                    "digest": digests.get(model),
                    "mode": mode,
                    "case": case,
                    "knowledge_hash": (
                        KNOWLEDGE_HASH
                        if mode == "augmented" else None
                    ),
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

                    record["answer"] = answer
                    record["json_valid"] = True
                    record["error"] = None

                    print(f'\n{case["id"]} | {mode}', flush=True)
                    print(json.dumps(answer, indent=2), flush=True)

                except Exception as exc:
                    record["error"] = str(exc)
                    print(f"ERROR: {exc}", flush=True)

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
            capture_output=True,
            check=False
        )

print(f"\nResults saved to: {output}")
