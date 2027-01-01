"""Evidence integrity at the point rows enter learning: an observation counts once.

An observation is identified by (slot, asset). Seen again with identical content it is dropped and counted; seen again with different content it is a CONFLICT and every version is quarantined (excluded from
training and evaluation) with the explanation recorded. The decision uses only the rows' own identity and content, never outcomes or scores, so applying it to the whole source before any block is
processed cannot select flattering evidence; it can only remove rows. Rows without a (slot, asset) identity cannot be matched and are kept only if their full content is unique."""
import json

IDENTICAL, CONFLICT = "IDENTICAL_DUPLICATE_DROPPED", "CONFLICTING_DUPLICATE_QUARANTINED"


def _norm(v):
    if isinstance(v, float):
        return round(v, 12)
    if isinstance(v, dict):
        return {k: _norm(x) for k, x in sorted(v.items())}
    if isinstance(v, (list, tuple)):
        return [_norm(x) for x in v]
    return v


def signature(row):
    return json.dumps(_norm(row), sort_keys=True, default=str)


def identity(row):
    return (row["slot"], row["asset"]) if "slot" in row and "asset" in row else None


def clean(blocks):
    """blocks: [(start, [rows])] in source order. Returns (blocks, events). Pure; the caller records the events."""
    versions = {}
    for _start, rows in blocks:
        for r in rows:
            k = identity(r)
            if k is not None:
                versions.setdefault(k, set()).add(signature(r))
    conflicted = {k for k, v in versions.items() if len(v) > 1}
    seen_content, seen_key, events, out = set(), set(), [], []
    for start, rows in blocks:
        kept = []
        for r in rows:
            k, sig = identity(r), signature(r)
            if k in conflicted:
                events.append(dict(kind=CONFLICT, block=start, slot=k[0], asset=k[1], digest=sig,
                                   explanation=f"{len(versions[k])} different versions of the observation for slot {k[0]} {k[1]} exist in the source; none can be trusted, so none is used"))
                continue
            if (k is not None and k in seen_key) or (k is None and sig in seen_content):
                events.append(dict(kind=IDENTICAL, block=start, slot=None if k is None else k[0], asset=None if k is None else k[1], digest=sig,
                                   explanation="an identical observation was already admitted; repeating it adds no independent evidence"))
                continue
            seen_key.add(k) if k is not None else seen_content.add(sig)
            kept.append(r)
        out.append((start, kept))
    return out, events


def record(db, experiment_id, events, now):
    for e in events:
        db.execute("INSERT OR IGNORE INTO ev_evidence_quarantine(experiment_id,kind,block,slot,asset,row_digest,explanation,at_ms) VALUES(?,?,?,?,?,?,?,?)",
                   (experiment_id, e["kind"], e["block"], e["slot"], e["asset"], e["digest"], e["explanation"], now))


def counts(events):
    out = {IDENTICAL: 0, CONFLICT: 0}
    for e in events:
        out[e["kind"]] += 1
    return out
