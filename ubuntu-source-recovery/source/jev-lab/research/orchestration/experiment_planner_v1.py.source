from contextlib import closing
import json
import sqlite3
import time

from orchestration.queue_v1 import (
    ROOT, connect, now
)

RESEARCH_DB = ROOT / "storage/jev_research.db"

AVAILABLE_INPUTS = {
    "candles",
    "volume",
    "forward_outcomes"
}

METRICS = {
    "mean_directional_return",
    "continuation_rate",
    "reversal_rate"
}


def classify(spec):

    if not isinstance(spec, dict):
        return "needs_review", "No structured test specification"

    missing = set(spec.get("inputs", [])) - AVAILABLE_INPUTS

    if missing:
        return (
            "waiting_capability",
            "Missing research inputs: " + ", ".join(sorted(missing))
        )

    supported = (
        spec.get("family") == "directional_response"
        and spec.get("comparison") == "event_vs_baseline"
        and spec.get("metric") in METRICS
        and spec.get("expected_effect") in (
            "higher", "lower", "different"
        )
        and spec.get("horizon_hours") in (4, 8, 24, 48)
        and "forward_outcomes" in spec.get("inputs", [])
    )

    if not supported:
        return (
            "waiting_method",
            "Research method not implemented in the approved catalog"
        )

    return "waiting_data", "Supported prospective research method"


def review_reason(rationale):
    if rationale.get("review_status") == "needs_review":
        return str(rationale.get("review_reason") or "Scientific review required")
    # Non-triggered candles can have high volume and small price moves.
    # A low-volume control group changes the estimand.
    import re
    if re.search(r"\b(?:low|lower)[ -]+volume\b", str(rationale.get("test","")), re.I):
        return "Low-volume controls differ from the non-triggered baseline"
    return None


def main():

    with closing(sqlite3.connect(RESEARCH_DB)) as conn, conn:

        conn.row_factory = sqlite3.Row

        hypotheses = conn.execute("""
            SELECT id, title, hypothesis, rationale
            FROM hypotheses
            WHERE status = 'proposed'
        """).fetchall()

    created = 0

    with connect() as queue:

        queue.execute("""
            CREATE TABLE IF NOT EXISTS experiment_plans (
                hypothesis_id INTEGER PRIMARY KEY,
                status TEXT NOT NULL,
                canonical_key TEXT,
                plan_json TEXT NOT NULL,
                reason TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)

        for h in hypotheses:

            existing = queue.execute("""
                SELECT hypothesis_id
                FROM experiment_plans
                WHERE hypothesis_id = ?
            """, (h["id"],)).fetchone()

            if existing:
                continue

            try:
                rationale = json.loads(h["rationale"])
            except (ValueError, TypeError):
                rationale = {}

            if not isinstance(rationale, dict):
                rationale = {}

            if rationale.get("type") not in (
                "autonomous_market_proposal",
                "autonomous_experiment_proposal"
            ):
                continue

            spec = rationale.get("test_spec")
            status, reason = classify(spec)
            gate = review_reason(rationale)
            if gate:
                status, reason = "needs_review", gate

            plan = {
                "source_hypothesis_id": h["id"],
                "original_claim": h["hypothesis"],
                "test_spec": spec,
                "source_event_id": rationale.get("event_id")
            }

            key = None


            if status == "waiting_data":

                symbol = None
                direction = None

                if rationale["type"] == "autonomous_market_proposal":

                    event = queue.execute("""
                        SELECT * FROM market_events
                        WHERE id = ?
                    """, (rationale["event_id"],)).fetchone()

                    if event:
                        evidence = json.loads(event["evidence_json"])
                        symbol = event["symbol"]
                        direction = evidence["direction"]

                else:

                    scope = rationale.get("scope", {})
                    symbol = scope.get("symbol")
                    direction = scope.get("direction")

                    plan["source_experiment_id"] = rationale.get(
                        "experiment_id"
                    )

                if symbol not in ("BTC", "ETH") or direction not in (
                    "up", "down"
                ):

                    status = "needs_review"
                    reason = "Unsupported or missing market scope"

                else:

                    key = (
                        f"{symbol}:{direction}:"
                        f"{spec['metric']}:"
                        f"{spec['horizon_hours']}"
                    )

                    duplicate = queue.execute("""
                        SELECT hypothesis_id FROM experiment_plans
                        WHERE canonical_key = ?
                        AND status IN (
                            'waiting_data', 'running', 'completed'
                        )
                    """, (key,)).fetchone()

                    if duplicate:

                        status = "related_plan"
                        reason = (
                            "Equivalent measurement already planned "
                            f"under hypothesis {duplicate['hypothesis_id']}"
                        )

                    else:

                        plan.update({
                            "protocol": "catalog_directional_response_v1",
                            "symbol": symbol,
                            "direction": direction,
                            "start_ms": time.time_ns() // 1000000,
                            "min_event_n": 5,
                            "min_baseline_n": 20,
                            "canonical_question": (
                                f"For {symbol} {direction} candles, "
                                f"is {spec['metric']} "
                                f"{spec['expected_effect']} for "
                                "triggered events versus baseline "
                                "observations?"
                            )
                        })


            queue.execute("""
                INSERT INTO experiment_plans (
                    hypothesis_id, status,
                    canonical_key, plan_json,
                    reason, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
            """, (
                h["id"],
                status,
                key,
                json.dumps(plan),
                reason,
                now()
            ))

            created += 1

    print("Experiment planning completed")
    print("New plans:", created)


if __name__ == "__main__":
    main()
