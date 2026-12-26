"""Autonomous Model Rehabilitation (AMRE) integration, contract `rehabilitation-v1` (optional, read-only).

Reads the engine's published models.json / candidates.json. AMRE identifies ML models as `ml-direction-<asset>:<member>`; members it
does not monitor simply have no entry. The information is used as *context* attached to a member's explanation (is the model rejected, under
rehabilitation, or has a candidate version appeared?) and shown on the dashboard. It never changes a weight: a rehabilitated model enters the
weighting only through the same evidence path as any new model version (NEW_MODEL status, introductory cap, settled evidence)."""
import re

import configuration as C
from adapters import contracts

ID = r"ml-direction-(btc|eth):(price|activity|combined)"


def load(paths, now_ms, max_age_ms=3600 * 1000):
    models, health = _items(paths, "models.json", now_ms, max_age_ms)
    cands, _ = _items(paths, "candidates.json", now_ms, max_age_ms)
    info = {}
    if models is None:
        return dict(health=health, by_member={})
    for item in models:
        m = re.fullmatch(ID, str(item.get("id", "")))
        if not m:
            continue
        asset, member = m.group(1).upper(), m.group(2)
        entry = dict(source_id=item["id"], classification=str(item.get("classification", "UNKNOWN"))[:60], candidates=[])
        info[(asset, member)] = entry
    for c in cands or []:
        m = re.fullmatch(ID, str(c.get("model_id", "")))
        if m and (m.group(1).upper(), m.group(2)) in info:
            info[(m.group(1).upper(), m.group(2))]["candidates"].append(dict(id=str(c.get("id"))[:60], verdict=str(c.get("verdict", ""))[:60], status=str(c.get("status", ""))[:40]))
    return dict(health=dict(health, models=len(info)), by_member=info)


def _items(paths, name, now_ms, max_age_ms):
    """AMRE list snapshots carry `items` at top level (not under `data`)."""
    import json
    from pathlib import Path
    health = dict(status="not_connected", detail="nothing published", generated_at=None, schema_version=None)
    try:
        doc = json.loads((Path(paths.rehab_dir) / name).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, health
    except (OSError, ValueError):
        return None, dict(health, status="invalid", detail=f"{name} unreadable")
    if not isinstance(doc, dict) or doc.get("schema_version") not in contracts.SUPPORTED:
        return None, dict(health, status="unsupported_schema", detail=f"schema_version {doc.get('schema_version') if isinstance(doc, dict) else None!r}")
    generated = contracts.parse_ts(doc.get("generated_at"))
    if generated is None or not isinstance(doc.get("items"), list):
        return None, dict(health, status="invalid", detail=f"{name} malformed")
    if now_ms - generated > max_age_ms:
        return None, dict(health, status="stale", detail=f"published {doc['generated_at']}", generated_at=doc["generated_at"], schema_version=1)
    return [x for x in doc["items"] if isinstance(x, dict) and isinstance(x.get("id", x.get("model_id")), str)], dict(
        status="available", detail=f"published {doc['generated_at']}", generated_at=doc["generated_at"], schema_version=1)


def context_for(info, asset, member):
    e = info["by_member"].get((asset, member))
    if not e:
        return None
    return dict(source="rehabilitation", classification=e["classification"], candidates=e["candidates"][:5], used_for="context only; no weight is changed")
