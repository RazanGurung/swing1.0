"""Reference helpers for publishing research data to the JEV Research Lab.

Stdlib only. These helpers implement the *file contract* described in
docs/RESEARCH_LAB.md and know nothing about the research database schema; the
research workspace decides what to publish and calls these to write it safely.

  write_snapshot()  atomically replace a snapshot file (temp file + rename)
  append_event()    append one event to events.jsonl with a monotonic seq

Readers (the Go server) never see a half-written snapshot, and tolerate a
half-written final event line.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = 1
EVENTS_FILE = "events.jsonl"

# File name -> shape. "items" files hold a list of records that each need a
# string "id"; "data" files hold one object.
SNAPSHOT_FILES = {
    "status.json": "data",
    "resources.json": "data",
    "data_sources.json": "data",
    "performance.json": "data",
    "paper_trading.json": "data",
    "hypotheses.json": "items",
    "experiments.json": "items",
    "findings.json": "items",
    "model_evaluations.json": "items",
}


def utc_now() -> str:
    """RFC 3339 UTC timestamp with second precision, e.g. 2026-12-24T12:00:00Z."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_snapshot(directory: str | os.PathLike, name: str, payload: Any, *, generated_at: str | None = None) -> Path:
    """Atomically write ``name`` into ``directory`` and return its path.

    ``payload`` is a list of records for "items" files or a dict for "data"
    files. Raises ValueError for unknown names or wrongly shaped payloads so
    publisher bugs fail loudly instead of publishing something unreadable.
    """
    shape = SNAPSHOT_FILES.get(name)
    if shape is None:
        raise ValueError(f"unknown snapshot file {name!r}")
    if shape == "items":
        if not isinstance(payload, list) or not all(isinstance(r, dict) and isinstance(r.get("id"), str) and r["id"] for r in payload):
            raise ValueError(f"{name} must be a list of objects that each have a non-empty string 'id'")
    elif not isinstance(payload, dict):
        raise ValueError(f"{name} must be an object")

    document = {"schema_version": SCHEMA_VERSION, "generated_at": generated_at or utc_now(), shape: payload}
    body = json.dumps(document, separators=(",", ":"), ensure_ascii=False, allow_nan=False)

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / name
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=f".{name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(body)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, target)  # atomic on POSIX and Windows
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise
    return target


def _last_seq(path: Path) -> int:
    """Highest seq among the complete lines in the last 64 KiB of the log."""
    if not path.exists():
        return 0
    with path.open("rb") as fh:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        fh.seek(max(0, size - 65536))
        tail = fh.read()
    last = 0
    for line in tail.split(b"\n")[:-1] if not tail.endswith(b"\n") else tail.split(b"\n"):
        try:
            last = max(last, int(json.loads(line)["seq"]))
        except (ValueError, KeyError, TypeError):
            continue
    return last


def append_event(
    directory: str | os.PathLike,
    event_type: str,
    component: str,
    *,
    run_id: str = "",
    status: str = "",
    message: str = "",
    hypothesis_id: str = "",
    experiment_id: str = "",
    detail: dict | None = None,
    ts: str | None = None,
) -> dict:
    """Append one event and return it. Single-writer: only one process may append.

    Each event is written with one ``write`` call ending in a newline, so a
    concurrent reader sees either the whole line or an incomplete tail that it
    ignores.
    """
    if not event_type or not component:
        raise ValueError("event_type and component are required")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / EVENTS_FILE
    event: dict[str, Any] = {
        "seq": _last_seq(path) + 1,
        "ts": ts or utc_now(),
        "type": event_type,
        "component": component,
    }
    for key, value in (("run_id", run_id), ("status", status), ("message", message),
                       ("hypothesis_id", hypothesis_id), ("experiment_id", experiment_id)):
        if value:
            event[key] = value
    if detail:
        event["detail"] = detail
    line = json.dumps(event, separators=(",", ":"), ensure_ascii=False, allow_nan=False) + "\n"
    with path.open("ab") as fh:
        fh.write(line.encode("utf-8"))
        fh.flush()
        os.fsync(fh.fileno())
    return event


def append_events(directory: str | os.PathLike, events: Iterable[dict]) -> list[dict]:
    """Convenience wrapper: append several events built from keyword dicts."""
    return [append_event(directory, **e) for e in events]
