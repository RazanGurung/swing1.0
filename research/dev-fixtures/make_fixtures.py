"""DEVELOPMENT FIXTURES ONLY.

Writes clearly labelled sample research files so the Research Lab UI can be
previewed and tested without the real research workspace. Never point a
production PEZ_RESEARCH_DIR at this output. Every record is prefixed
"[FIXTURE]" and the status producer is "dev-fixture".

Usage:  python research/dev-fixtures/make_fixtures.py <output-dir> [empty|full]
"""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "publisher"))
import jev_publish as pub  # noqa: E402


def iso(delta_s: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=delta_s)).strftime("%Y-%m-%dT%H:%M:%SZ")


def main(out: str, mode: str = "full") -> None:
    pub.write_snapshot(out, "status.json", {
        "active_model": "qwen3.5:4b", "stage": "hypothesis_generation" if mode == "full" else "idle",
        "stage_detail": "[FIXTURE]", "run_id": "fixture-run-1", "producer": {"name": "dev-fixture", "version": "0"},
        "last_data_collection_at": iso(-120), "last_inference_at": iso(-45),
        "queue": {"running": 1 if mode == "full" else 0, "pending": 2 if mode == "full" else 0},
    })
    if mode == "empty":
        for name in ("hypotheses.json", "experiments.json", "findings.json", "model_evaluations.json"):
            pub.write_snapshot(out, name, [])
        return
    pub.write_snapshot(out, "hypotheses.json", [
        {"id": "H-0001", "title": "[FIXTURE] Funding-rate skew precedes mean reversion", "claim": "Extreme positive funding followed by falling open interest precedes a 4h pullback more often than baseline.",
         "status": "testing", "originating_model": "qwen3.5:4b", "prompt_version": "hypothesis_v1", "created_at": iso(-86400),
         "evidence_refs": ["EV-12", "EV-14"], "methodology": "Event study on 1h candles with funding snapshots.",
         "falsification_criteria": ["Hit rate within baseline confidence interval", "Effect disappears after costs"],
         "required_data": ["Historical funding by exchange"], "experiment_ids": ["E-0001"]},
        {"id": "H-0002", "title": "[FIXTURE] <b>Liquidation clusters</b> attract price", "claim": "Price gravitates toward dense liquidation levels.",
         "status": "supported", "originating_model": "qwen3.5:4b", "created_at": iso(-172800)},
        {"id": "H-0003", "title": "[FIXTURE] Weekend volume predicts Monday gap", "claim": "Low weekend volume widens Monday gaps.",
         "status": "rejected", "originating_model": "qwen3.5:2b", "created_at": iso(-259200), "experiment_ids": ["E-0002"]},
    ])
    pub.write_snapshot(out, "experiments.json", [
        {"id": "E-0001", "hypothesis_id": "H-0001", "title": "[FIXTURE] Funding skew event study", "status": "running", "methodology": "event_study", "methodology_version": "0.1",
         "dataset_ref": "fixture://funding-1h", "started_at": iso(-1800), "limitations": ["Single exchange"]},
        {"id": "E-0002", "hypothesis_id": "H-0003", "title": "[FIXTURE] Weekend gap test", "status": "failed", "started_at": iso(-90000), "completed_at": iso(-89000),
         "failure": {"reason": "insufficient samples", "n": 7}, "reproducibility": {"seed": 7, "code_ref": "fixture"}},
        {"id": "E-0003", "hypothesis_id": "H-0002", "title": "[FIXTURE] Liquidation proximity", "status": "completed", "started_at": iso(-50000), "completed_at": iso(-47000),
         "metrics": {"precision": 0.58, "n": 214}, "results": "Modest effect; see limitations."},
        {"id": "E-0004", "hypothesis_id": "H-0001", "title": "[FIXTURE] Queued robustness check", "status": "pending"},
    ])
    pub.write_snapshot(out, "findings.json", [
        {"id": "F-0001", "kind": "supported_finding", "validation": "validated", "title": "[FIXTURE] Liquidation proximity effect is modest", "summary": "Fixture finding with full trace.", "hypothesis_id": "H-0002", "experiment_id": "E-0003", "created_at": iso(-40000)},
        {"id": "F-0002", "kind": "supported_finding", "validation": "validated", "title": "[FIXTURE] Claimed validated without trace", "summary": "Should be downgraded by the server."},
        {"id": "F-0003", "kind": "limitation", "validation": "unverified", "title": "[FIXTURE] Single-exchange data only", "created_at": iso(-30000)},
    ])
    pub.write_snapshot(out, "model_evaluations.json", [
        {"id": "ME-1", "model": "qwen3.5:4b", "benchmark": "baseline_v1", "total": 48, "passed": 20, "failed": 28, "errors": 0, "unscored": 0, "latency_ms": {"p50": 4100, "p95": 9800}, "model_digest": "fixture0000000000", "prompt_config": "baseline_v1", "evaluated_at": iso(-600000)},
        {"id": "ME-2", "model": "qwen3.5:4b", "benchmark": "reasoning_v1", "total": 18, "passed": 0, "failed": 0, "errors": 0, "unscored": 18, "evaluated_at": iso(-500000)},
        {"id": "ME-3", "model": "qwen3.5:4b", "benchmark": "evidence_v1", "total": 16, "passed": 12, "failed": 0, "errors": 4, "unscored": 0, "evaluated_at": iso(-400000)},
    ])
    pub.write_snapshot(out, "resources.json", {"cpu_percent": 37.5, "memory": {"used_bytes": 3 * 1024**3, "total_bytes": 7 * 1024**3},
                                                 "gpu": {"available": True, "memory_used_bytes": 900 * 1024**2, "memory_total_bytes": 2 * 1024**3},
                                                 "storage": {"used_bytes": 40 * 1024**3, "total_bytes": 220 * 1024**3}})
    pub.write_snapshot(out, "data_sources.json", {"sources": [{"id": "hyperliquid", "name": "Hyperliquid (fixture)", "kind": "perp", "status": "connected", "last_success_at": iso(-20), "failed_requests": 0}]})
    kinds = [("cycle.started", "scheduler", "started"), ("market.evidence_collected", "collector", "succeeded"), ("inference.started", "agent", "started"),
             ("hypothesis.generated", "agent", "succeeded"), ("validation.failed", "validator", "failed"), ("experiment.queued", "scheduler", "info")]
    for i, (t, c, s) in enumerate(kinds * 2):
        pub.append_event(out, t, c, run_id="fixture-run-1", status=s, message=f"[FIXTURE] {t}", hypothesis_id="H-0001" if i % 3 == 0 else "", ts=iso(-600 + i * 40))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "full")
