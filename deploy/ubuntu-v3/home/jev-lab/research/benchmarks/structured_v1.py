import json
import re
import time
import urllib.request
import subprocess
from datetime import datetime, timezone
from pathlib import Path

BASE = "http://127.0.0.1:11434"

MODELS = [
    "qwen3:1.7b",
    "qwen3.5:2b",
    "qwen3.5:4b",
    "phi4-mini:3.8b",
    "gemma4:e2b-it-qat",
    "gemma4:e4b-it-qat"
]

QUESTIONS = [
    {
        "id": "Q01",
        "category": "market_mechanics",
        "question": """What does CVD measure?
A. Changes in open interest
B. Cumulative aggressive buy volume minus sell volume
C. Changes in funding rates
D. Total market capitalization""",
        "expected": "B"
    },
    {
        "id": "Q02",
        "category": "market_mechanics",
        "question": """Open interest increases by 10%.
What can be concluded from this alone?
A. Longs dominate
B. Shorts dominate
C. Price will increase
D. Outstanding derivatives positions increased""",
        "expected": "D"
    },
    {
        "id": "Q03",
        "category": "market_mechanics",
        "question": """Under standard perpetual funding mechanics,
who pays whom when funding is positive?
A. Longs pay shorts
B. Shorts pay longs
C. Both receive funding
D. Neither pays funding""",
        "expected": "A"
    },
    {
        "id": "Q04",
        "category": "statistics",
        "question": """A classifier has 12 true positives,
3 false positives and 8 false negatives.
What is its precision?
A. 60%
B. 75%
C. 80%
D. 90%""",
        "expected": "C"
    },
    {
        "id": "Q05",
        "category": "statistics",
        "question": """A classifier has 12 true positives,
3 false positives and 8 false negatives.
What is its recall?
A. 80%
B. 60%
C. 75%
D. 90%""",
        "expected": "B"
    },
    {
        "id": "Q06",
        "category": "expectancy",
        "question": """A hypothetical strategy wins 40% of trades.
Each win earns 2R, each loss loses 1R.
Average costs are 0.3R per trade.
What is expected net return per trade?
A. 0.2R
B. 0.5R
C. 0.1R
D. -0.1R""",
        "expected": "D"
    },
    {
        "id": "Q07",
        "category": "research_methodology",
        "question": """A predictive model uses tomorrow's closing
price as a feature when predicting today's market.
What is the primary problem?
A. Look-ahead bias
B. Underfitting
C. Low precision
D. Class imbalance""",
        "expected": "A"
    },
    {
        "id": "Q08",
        "category": "uncertainty",
        "question": """BTC price rises, CVD declines,
open interest increases and funding rises.
Which conclusion is justified?
A. Institutional accumulation is confirmed
B. A short squeeze is confirmed
C. Multiple explanations remain possible
D. A reversal is guaranteed""",
        "expected": "C"
    }
]

def request(endpoint, payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(
        BASE + endpoint,
        data=data,
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=180) as response:
        return json.load(response)

run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
output = Path("results") / f"structured_v1_{run_id}.jsonl"
output.parent.mkdir(parents=True, exist_ok=True)

tags = request("/api/tags")
digests = {
    m["name"]: m.get("digest")
    for m in tags["models"]
}

for model in MODELS:
    print(f"\n========== {model} ==========", flush=True)

    correct = 0
    errors = 0
    elapsed = 0

    try:
        for question in QUESTIONS:
            payload = {
                "model": model,
                "messages": [
                    {
                        "role": "system",
                        "content": "Return a JSON object containing only the answer field, with one of A, B, C or D."
                    },
                    {
                        "role": "user",
                        "content": question["question"]
                    }
                ],
                "stream": False,
                "format": {
                    "type": "object",
                    "properties": {
                        "answer": {
                            "type": "string",
                            "enum": ["A", "B", "C", "D"]
                        }
                    },
                    "required": ["answer"],
                    "additionalProperties": False
                },
                "keep_alive": "2m",
                "options": {
                    "temperature": 0,
                    "seed": 42,
                    "num_ctx": 2048,
                    "num_predict": 32
                }
            }

            if model.startswith(("qwen", "gemma")):
                payload["think"] = False

            started = time.monotonic()
            record = {
                "run_id": run_id,
                "benchmark": "structured_v1",
                "model": model,
                "digest": digests.get(model),
                "question": question,
                "configuration": payload
            }

            try:
                response = request("/api/chat", payload)
                answer = response["message"]["content"].strip()

                try:
                    parsed = json.loads(answer)
                    selected = parsed.get("answer") if isinstance(parsed, dict) else None
                    if selected not in ("A", "B", "C", "D"):
                        selected = None
                except (ValueError, TypeError):
                    selected = None
                passed = selected == question["expected"]

                record.update({
                    "raw_answer": answer,
                    "selected": selected,
                    "correct": passed,
                    "format_valid": selected is not None,
                    "done_reason": response.get("done_reason"),
                    "eval_count": response.get("eval_count"),
                    "eval_duration": response.get("eval_duration"),
                    "load_duration": response.get("load_duration"),
                    "error": None
                })

                correct += int(passed)
                status = "PASS" if passed else "FAIL"

            except Exception as exc:
                errors += 1
                status = "ERROR"
                record.update({
                    "correct": False,
                    "error": str(exc)
                })

            duration = time.monotonic() - started
            elapsed += duration
            record["wall_seconds"] = round(duration, 3)

            with output.open("a") as f:
                f.write(json.dumps(record) + "\n")

            print(
                f'{question["id"]}: {status} | '
                f'{record.get("raw_answer", "")!r} | '
                f'{duration:.1f}s',
                flush=True
            )

    finally:
        subprocess.run(
            ["ollama", "stop", model],
            check=False,
            capture_output=True
        )

    print(
        f"Score: {correct}/{len(QUESTIONS)} | "
        f"Errors: {errors} | Time: {elapsed:.1f}s",
        flush=True
    )

print(f"\nResults saved to: {output}")
