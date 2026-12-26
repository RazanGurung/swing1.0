"""Optional, read-only Market Regime Intelligence (MRI) context, contract `regime-v1`.

MRI publishes ~/jev-lab/research/runtime/regime/labels.json (taxonomy + per-asset labels with start_ms / available_ms / regime). This module only READS it.
A label may describe an opportunity only if it had become available by the moment the parent forecast was issued (`issued_ms`), so a label computed later can never
leak into an earlier diagnosis. Anything else (missing, stale, malformed, unsupported schema, unknown regime name) is a recorded fallback to the existing,
regime-free diagnostics: this engine never depends on MRI. The existing expanding-percentile tags are untouched; MRI adds two further dimensions
(`mri_regime`, `mri_transition`) that the existing diagnosis, candidate-validation and per-regime review machinery already know how to evaluate."""
import json
import time
from pathlib import Path

NAME = "labels.json"
MAX_BYTES = 8 * 1024 * 1024
MAX_LABELS = 50_000
MAX_REGIMES = 24
ASSETS = ("BTC", "ETH")
MAX_AGE_MS = 12 * 3600 * 1000
B = 14_400_000

HEALTH = dict(status="not_connected", detail="not loaded yet", labelled_observations=0, labels=0, taxonomy=None)
_BY_ASSET = {}


def _ts(value):
    try:
        return int((time.mktime(time.strptime(value, "%Y-%m-%dT%H:%M:%SZ")) - time.timezone) * 1000)
    except (TypeError, ValueError, OverflowError):
        return None


def refresh(directory, now_ms, max_age_ms=MAX_AGE_MS):
    """Load labels.json. Never raises; the outcome is in HEALTH."""
    global _BY_ASSET
    _BY_ASSET = {}
    base = dict(status="not_connected", detail="nothing published", labelled_observations=HEALTH.get("labelled_observations", 0), labels=0, taxonomy=None)
    path = Path(directory) / NAME
    try:
        if path.stat().st_size > MAX_BYTES:
            return _set(dict(base, status="invalid", detail="snapshot exceeds the size limit"))
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _set(base)
    except (OSError, ValueError):
        return _set(dict(base, status="invalid", detail="snapshot is unreadable or not JSON"))
    if not isinstance(doc, dict) or doc.get("schema_version") != 1:
        return _set(dict(base, status="unsupported_schema", detail=f"schema_version {doc.get('schema_version') if isinstance(doc, dict) else None!r} is not supported (supported: [1])"))
    generated = _ts(doc.get("generated_at"))
    data = doc.get("data")
    if generated is None or not isinstance(data, dict):
        return _set(dict(base, status="invalid", detail="generated_at or data missing"))
    if now_ms - generated > max_age_ms:
        return _set(dict(base, status="stale", detail=f"published {doc.get('generated_at')}"))
    try:
        tax = data["taxonomy"]
        names, version = tax["regimes"], tax["version"]
        if not (isinstance(version, str) and isinstance(names, list) and 1 <= len(names) <= MAX_REGIMES and all(isinstance(n, str) and 0 < len(n) <= 40 for n in names)):
            raise ValueError("taxonomy malformed")
        known, out, total = set(names), {}, 0
        for asset in ASSETS:
            clean = []
            for lab in data["assets"].get(asset, {}).get("labels", []):
                s, a, r = lab["start_ms"], lab["available_ms"], lab["regime"]
                if type(s) is not int or type(a) is not int or a < s or r not in known:
                    raise ValueError("label malformed, retroactively available, or outside the taxonomy")
                clean.append((s, a, r))
            total += len(clean)
            out[asset] = sorted(clean)
        if total > MAX_LABELS:
            raise ValueError("too many labels")
    except (KeyError, TypeError, ValueError, AttributeError) as err:
        return _set(dict(base, status="invalid", detail=f"rejected: {err}"))
    _BY_ASSET = out
    return _set(dict(base, status="available", detail=f"published {doc.get('generated_at')}", labels=total, taxonomy=version))


def _set(h):
    HEALTH.clear()
    HEALTH.update(h)
    return HEALTH


def label_at(asset, at_ms, max_age_ms=MAX_AGE_MS):
    """Newest label known by `at_ms` (available_ms <= at_ms, period started, not older than max_age_ms), or None."""
    best = None
    for s, a, r in _BY_ASSET.get(asset, ()):
        if s > at_ms:
            break
        if a <= at_ms:
            best = (s, a, r)
    if best is None or at_ms - best[0] > max_age_ms:
        return None
    return best


def dimensions(asset, issued_ms):
    """Extra regime dimensions for one opportunity, using only labels available at issued_ms. {} when MRI is unavailable or has no label.
    An explicit 'unknown' becomes UNKNOWN, which the diagnostics already exclude from regime comparisons."""
    if HEALTH["status"] != "available" or asset is None:
        return {}
    cur = label_at(asset, issued_ms)
    if cur is None:
        return {}
    s, a, r = cur
    if r == "unknown":
        return {"mri_regime": "UNKNOWN", "mri_transition": "UNKNOWN"}
    prev = label_at(asset, s - 1)
    recent = prev is not None and prev[2] != r and prev[2] != "unknown"
    return {"mri_regime": r.upper(), "mri_transition": "RECENT_CHANGE" if recent else "STABLE"}
