"""Versioned, read-only contracts with sibling engines. Each sibling publishes atomic JSON snapshots (the same envelope this engine
publishes: schema_version, snapshot_id, generated_at, expires_at, data). The weighting engine only ever reads them; it never imports a
sibling's code and never touches a sibling's database. A missing, stale, invalid or unsupported snapshot is a normal, recorded fallback."""
import json
import time
from pathlib import Path

MAX_BYTES = 8 * 1024 * 1024
SUPPORTED = (1,)


def parse_ts(value):
    try:
        return int((time.mktime(time.strptime(value, "%Y-%m-%dT%H:%M:%SZ")) - time.timezone) * 1000)
    except (TypeError, ValueError, OverflowError):
        return None


def read_snapshot(directory, name, now_ms, max_age_ms):
    """Return (data, health). data is None unless the snapshot is present, supported, well-formed and fresh."""
    health = dict(status="not_connected", detail="nothing published", generated_at=None, schema_version=None)
    path = Path(directory) / name
    try:
        if path.stat().st_size > MAX_BYTES:
            return None, dict(health, status="invalid", detail="snapshot exceeds the size limit")
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, health
    except (OSError, ValueError):
        return None, dict(health, status="invalid", detail="snapshot is unreadable or not JSON")
    if not isinstance(doc, dict):
        return None, dict(health, status="invalid", detail="snapshot is not an object")
    version = doc.get("schema_version")
    health["schema_version"] = version
    if version not in SUPPORTED:
        return None, dict(health, status="unsupported_schema", detail=f"schema_version {version!r} is not supported (supported: {list(SUPPORTED)})")
    generated = parse_ts(doc.get("generated_at"))
    if generated is None:
        return None, dict(health, status="invalid", detail="generated_at missing or malformed")
    health["generated_at"] = doc.get("generated_at")
    if not isinstance(doc.get("data"), dict):
        return None, dict(health, status="invalid", detail="data object missing")
    if now_ms - generated > max_age_ms:
        return None, dict(health, status="stale", detail=f"published {doc.get('generated_at')}")
    return doc["data"], dict(health, status="available", detail=f"published {doc.get('generated_at')}")
