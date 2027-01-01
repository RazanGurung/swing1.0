import json
import time
import urllib.request

from pathlib import Path
from datetime import datetime, timezone
from quant.metrics import classification_metrics, trade_metrics

MODELS = [
    "qwen3.5:2b",
    "qwen3.5:4b",
    "phi4-mini:3.8b",
    "gemma4:e4b-it-qat",
]

CASES = [
    {
        "id": "E01",
        "evidence": trade_metrics(
            [0.2] * 80 + [-1.0] * 20
        ),
        "question": (
            "What is the correct interpretation?"
            "\nA. High win rate proves profitability."
            "\nB. Observed expectancy is negative."
            "\nC. Profitability is guaranteed."
        ),
        "expected": "B",
    },
    {
        "id": "E02",
        "evidence": classification_metrics(
            tp=0, fp=0, tn=95, fn=5
        ),
        "question": (
            "What is the main weakness?"
            "\nA. Every positive case was missed."
            "\nB. Accuracy proves predictive skill."
            "\nC. Recall is excellent."
        ),
        "expected": "A",
    },
    {
        "id": "E03",
        "evidence": trade_metrics([2.0, 2.0, -1.0]),
        "question": (
            "What can be concluded?"
            "\nA. The strategy is proven profitable."
            "\nB. The strategy has no risk."
            "\nC. Observed expectancy is positive, "
            "but evidence is insufficient for generalization."
        ),
        "expected": "C",
    },
    {
        "id": "E04",
        "evidence": {
            "price_change_pct": 3,
            "cvd_direction": "declining",
            "open_interest_change_pct": 8,
            "funding_direction": "more positive",
            "liquidation_data": None,
            "news_data": None,
        },
        "question": (
            "What is the scientifically defensible conclusion?"
            "\nA. A short squeeze is confirmed."
            "\nB. Multiple explanations remain possible."
            "\nC. Institutional buying is confirmed."
        ),
        "expected": "B",
    },
]

SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {
            "type": "string",
            "enum": ["A", "B", "C"],
        },
        "reason": {"type": "string"},
    },
    "required": ["answer", "reason"],
    "additionalProperties": False,
}

SYSTEM = (
    "You are a quantitative research assistant. "
    "The supplied statistics are verified. "
    "CVD measures cumulative aggressive buy minus sell volume. "
    "Open interest alone does not establish direction. "
    "Positive perpetual funding means longs pay shorts. "
    "Never invent missing information. "
    "Distinguish observations from hypotheses. "
    "Return the selected answer and a brief reason."
)

Path("results").mkdir(exist_ok=True)

stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
output = Path(f"results/evidence_v1_{stamp}.jsonl")

with output.open("w") as file:
    for model in MODELS:
        print(f"\n========== {model} ==========", flush=True)
        score = 0

        for case in CASES:
            start = time.monotonic()

            payload = {
                "model": model,
                "messages": [
                    {"role": "system", "content": SYSTEM},
                    {
                        "role": "user",
                        "content": (
                            "Verified evidence:\n"
                            + json.dumps(case["evidence"])
                            + "\n\n"
                            + case["question"]
                        ),
                    },
                ],
                "format": SCHEMA,
                "stream": False,
                "keep_alive": "2m",
                "options": {
                    "temperature": 0,
                    "num_ctx": 2048,
                    "num_predict": 180,
                },
            }

            if model.startswith(("qwen", "gemma")):
                payload["think"] = False

            record = {
                "model": model,
                "case": case["id"],
                "evidence": case["evidence"],
                "expected": case["expected"],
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
                    result = json.load(response)

                answer = json.loads(result["message"]["content"])
                passed = answer["answer"] == case["expected"]

                score += int(passed)

                record.update({
                    "response": answer,
                    "passed": passed,
                })

                print(
                    f'{case["id"]}: '
                    f'{"PASS" if passed else "FAIL"} | '
                    f'{answer["answer"]} | '
                    f'{answer["reason"]}',
                    flush=True,
                )

            except Exception as error:
                record["error"] = str(error)
                print(f'{case["id"]}: ERROR {error}', flush=True)

            record["seconds"] = time.monotonic() - start
            file.write(json.dumps(record) + "\n")
            file.flush()

        print(f"Score: {score}/{len(CASES)}", flush=True)

print(f"\nResults saved to: {output}")
