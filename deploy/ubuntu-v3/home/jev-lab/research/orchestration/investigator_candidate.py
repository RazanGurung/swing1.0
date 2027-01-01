import json
import re
import sqlite3
import urllib.request

from uuid import uuid4
from datetime import datetime, timezone

from orchestration.queue_v1 import (
    ROOT, connect, now
)

MODEL = "qwen3.5:4b"
VERSION = "market_investigator_v3"

RESEARCH_DB = ROOT / "storage/jev_research.db"


def utc(ms):
    return datetime.fromtimestamp(
        ms / 1000, timezone.utc
    ).isoformat()


def claim_event():

    with connect() as conn:

        conn.execute("""
            CREATE TABLE IF NOT EXISTS event_investigations (
                event_id INTEGER PRIMARY KEY,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                draft_reference TEXT,
                error TEXT
            )
        """)

        exists = conn.execute("""
            SELECT name FROM sqlite_master
            WHERE type = 'table'
            AND name = 'market_events'
        """).fetchone()

        if not exists:
            return None

        conn.execute("BEGIN IMMEDIATE")

        conn.execute("""
            UPDATE event_investigations
            SET finished_at = ?,
                error = 'Previous investigation interrupted'
            WHERE finished_at IS NULL
        """, (now(),))

        conn.execute("""
            UPDATE market_events
            SET status = 'failed'
            WHERE status = 'investigating'
        """)

        row = conn.execute("""
            SELECT *
            FROM market_events
            WHERE status = 'research_pending'
            ORDER BY id
            LIMIT 1
        """).fetchone()

        if row is None:
            return None

        conn.execute("""
            UPDATE market_events
            SET status = 'investigating'
            WHERE id = ?
        """, (row["id"],))

        conn.execute("""
            INSERT INTO event_investigations (
                event_id, started_at
            ) VALUES (?, ?)
        """, (row["id"], now()))

        return dict(row)


def research_context():

    with sqlite3.connect(RESEARCH_DB) as conn:

        conn.row_factory = sqlite3.Row

        rows = conn.execute("""
            SELECT id, conclusion, validation_status
            FROM findings
            ORDER BY id DESC
            LIMIT 3
        """).fetchall()

    return [dict(row) for row in rows]


def investigate(event, record):

    evidence = json.loads(event["evidence_json"])

    event_ref = f"M-{event['id']:06d}"

    context = {
        "event_reference": event_ref,
        "symbol": event["symbol"],
        "timeframe": evidence["timeframe"],
        "price_change_pct": evidence["price_change_pct"],
        "relative_volume": evidence["relative_volume"],
        "direction": evidence["direction"],
        "prior_findings": research_context(),
        "available_data": [
            "Historical and prospective OHLCV",
            "Trade counts"
        ],
        "unavailable_event_data": [
            "Actual CVD",
            "Open interest",
            "Funding",
            "Order book",
            "Liquidations",
            "News and fundamentals"
        ]
    }

    fields = [
        "title", "claim", "measurement",
        "test", "falsifier"
    ]

    properties = {
        key: {"type": "string", "pattern": "^[A-Za-z .,?-]+$"}
        for key in fields
    }

    properties["required_data"] = {
        "type": "array",
        "minItems": 1,
        "items": {"type": "string"}
    }


    spec_fields = {
        "family": [
            "directional_response",
            "trend_regime",
            "volatility_regime",
            "market_microstructure",
            "fundamental",
            "novel"
        ],
        "metric": [
            "mean_directional_return",
            "continuation_rate",
            "reversal_rate",
            "other"
        ],
        "comparison": [
            "event_vs_baseline",
            "up_vs_down",
            "regime_comparison",
            "other"
        ],
        "expected_effect": [
            "higher",
            "lower",
            "different",
            "unspecified"
        ],
        "horizon_hours": [4, 8, 24, 48]
    }

    available_inputs = [
        "candles",
        "volume",
        "forward_outcomes",
        "trend",
        "volatility",
        "cvd",
        "open_interest",
        "funding",
        "liquidations",
        "order_book",
        "news",
        "other"
    ]

    spec_properties = {
        name: {"enum": values}
        for name, values in spec_fields.items()
    }

    spec_properties["inputs"] = {
        "type": "array",
        "minItems": 1,
        "items": {"enum": available_inputs}
    }

    properties["test_spec"] = {
        "type": "object",
        "properties": spec_properties,
        "required": list(spec_fields) + ["inputs"],
        "additionalProperties": False
    }

    schema = {
        "type": "object",
        "properties": {
            "hypotheses": {
                "type": "array",
                "minItems": 2,
                "maxItems": 2,
                "items": {
                    "type": "object",
                    "properties": properties,
                    "required": fields + ["required_data", "test_spec"],
                    "additionalProperties": False
                }
            }
        },
        "required": ["hypotheses"],
        "additionalProperties": False
    }

    prompt = """
Propose two competing, uncertain predictions using only observed candles.
Never explain motives, causes, news, traders or unseen positioning.
Use short plain English phrases. No digits or numbered titles in prose.
Use only the test spec for the numeric horizon.
A triggered event means high volume price expansion. Compare future
directional returns of triggered candles versus nontriggered baseline
candles of the same symbol and direction. Use independent future data.
Choose different metrics or horizons for the two competing predictions.
Allowed metrics are mean directional return, continuation rate or reversal
rate. Use directional_response, event_vs_baseline, and inputs candles,
volume, forward_outcomes. State the expected direction and a contrary
effect that would falsify it. Lack of significance is inconclusive.
Do not report results, repeat observations, or recommend trades.
One short sentence per field. Return JSON only.
"""

    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": prompt},
            {
                "role": "user",
                "content": json.dumps(context)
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

    record["configuration"] = payload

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
        raise ValueError("Truncated response")

    answer = json.loads(raw["message"]["content"])

    if set(answer) != {"hypotheses"}:
        raise ValueError("Invalid response structure")

    hypotheses = answer["hypotheses"]

    if not isinstance(hypotheses, list) or len(hypotheses) != 2:
        raise ValueError("Expected two hypotheses")

    claims = set()

    for h in hypotheses:

        if set(h) != set(fields + ["required_data", "test_spec"]):
            raise ValueError("Invalid hypothesis structure")

        for field in fields:

            if not isinstance(h[field], str) or not h[field].strip():
                raise ValueError(f"Invalid {field}")

            if re.search(r"\d", h[field]):
                raise ValueError("Unapproved numerical restatement")

        data = h["required_data"]

        if not isinstance(data, list) or not data:
            raise ValueError("Missing data requirements")

        if not all(
            isinstance(x, str) and x.strip()
            for x in data
        ):
            raise ValueError("Invalid data requirements")


        spec = h["test_spec"]

        if not isinstance(spec, dict):
            raise ValueError("Invalid test specification")

        if set(spec) != set(spec_fields) | {"inputs"}:
            raise ValueError("Unexpected test specification fields")

        for name, values in spec_fields.items():
            if spec[name] not in values:
                raise ValueError(f"Invalid test parameter: {name}")

        inputs = spec["inputs"]

        if not isinstance(inputs, list) or not inputs:
            raise ValueError("Missing research inputs")

        if not all(
            isinstance(x, str) and x in available_inputs
            for x in inputs
        ):
            raise ValueError("Invalid research inputs")

        claim = h["claim"].strip().casefold()

        if claim in claims:
            raise ValueError("Duplicate claim")

        claims.add(claim)

    return hypotheses


def register(event, hypotheses, draft):

    reference = (
        f"market_events:{event['detector_version']}:{event['id']}"
    )

    with sqlite3.connect(RESEARCH_DB) as conn:

        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")

        existing = conn.execute("""
            SELECT id FROM evidence
            WHERE source_reference = ?
        """, (reference,)).fetchone()

        if existing:
            raise ValueError(
                "Event already registered; manual review required"
            )

        evidence_id = conn.execute("""
            INSERT INTO evidence (
                source, source_reference,
                symbol, timeframe,
                observed_at, available_at, data_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            "JEV prospective market event",
            reference,
            event["symbol"],
            "4h",
            utc(event["observed_at_ms"]),
            utc(event["detected_at_ms"]),
            event["evidence_json"]
        )).lastrowid

        ids = []

        for h in hypotheses:

            rationale = {
                "type": "autonomous_market_proposal",
                "event_id": event["id"],
                "evidence_id": evidence_id,
                "draft_reference": str(draft.relative_to(ROOT)),
                "measurement": h["measurement"],
                "test": h["test"],
                "required_data": h["required_data"],
                "review_status": "unreviewed",
                "test_spec": h["test_spec"]
            }

            hid = conn.execute("""
                INSERT INTO hypotheses (
                    title, hypothesis, rationale,
                    falsification_criteria,
                    model, prompt_version, status
                ) VALUES (?, ?, ?, ?, ?, ?, 'proposed')
            """, (
                h["title"],
                h["claim"],
                json.dumps(rationale),
                h["falsifier"],
                MODEL,
                VERSION
            )).lastrowid

            ids.append(hid)

    return ids


def finish(event_id, status, draft, error=None):

    with connect() as conn:

        conn.execute("""
            UPDATE market_events
            SET status = ?
            WHERE id = ?
        """, (status, event_id))

        conn.execute("""
            UPDATE event_investigations
            SET finished_at = ?,
                draft_reference = ?,
                error = ?
            WHERE event_id = ?
        """, (
            now(),
            str(draft.relative_to(ROOT)),
            error,
            event_id
        ))


def main():

    event = claim_event()

    if event is None:
        print("No market events awaiting investigation")
        return

    run_id = uuid4().hex

    draft = ROOT / "drafts" / f"market-{run_id}.json"

    record = {
        "run_id": run_id,
        "created_at": now(),
        "event_id": event["id"],
        "model": MODEL,
        "prompt_version": VERSION,
        "status": "unreviewed"
    }

    try:

        hypotheses = investigate(event, record)

        record["hypotheses"] = hypotheses
        record["status"] = "structure_valid"

        draft.write_text(json.dumps(record, indent=2))

        ids = register(event, hypotheses, draft)

        finish(event["id"], "hypotheses_proposed", draft)

        print("Autonomous hypotheses proposed:", ids)

    except Exception as exc:

        record["status"] = "failed"
        record["error"] = str(exc)

        draft.write_text(json.dumps(record, indent=2))

        finish(event["id"], "failed", draft, str(exc))

        print("Market investigation failed:", exc)
        raise


if __name__ == "__main__":
    main()
