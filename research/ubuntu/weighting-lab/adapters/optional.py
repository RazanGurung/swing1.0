"""Optional integrations with sibling engines (regime intelligence, rehabilitation, trade attribution). Each is versioned and has an
explicit fallback: when a sibling has not published, the weighting engine continues with independently available evidence and
records the fallback. Nothing from a sibling is ever required, and nothing is fabricated when it is absent."""
import json
import time

SCHEMA_SUPPORTED = 1


def probe(directory, name, now_ms, max_age_ms=3_600_000):
    d = {"name": name, "status": "not_connected", "detail": "nothing published", "consumed": False}
    try:
        raw = json.loads((directory / "manifest.json").read_text())
    except (OSError, ValueError):
        return d
    if raw.get("schema_version") != SCHEMA_SUPPORTED:
        return {**d, "status": "unsupported_schema", "detail": f"schema {raw.get('schema_version')}"}
    try:
        t = time.mktime(time.strptime(raw["generated_at"], "%Y-%m-%dT%H:%M:%SZ")) - time.timezone
    except (KeyError, ValueError):
        return {**d, "status": "invalid", "detail": "generated_at missing"}
    age = now_ms - t * 1000
    return {**d, "status": "stale" if age > max_age_ms else "available", "detail": f"published {raw['generated_at']}", "generated_at": raw["generated_at"]}


def status(paths, now_ms):
    """Version 1 reports availability only. Regime-conditioned weighting needs a published regime schema that does not exist yet,
    so `consumed` stays False and regime-conditioned policies are reported as awaiting that integration, never simulated."""
    return {
        "regime": probe(paths.regime_dir, "Market Regime Intelligence", now_ms),
        "rehabilitation": probe(paths.rehab_dir, "Model Rehabilitation", now_ms),
        "attribution": probe(paths.attribution_dir, "Trade Decision Attribution", now_ms),
    }
