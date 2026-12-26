"""Frozen regime labels per observation. A label is copied into the engine's own immutable table at the time the observation is ingested, using only
labels MRI could already have known at the decision's freeze time. Later changes in MRI's taxonomy or relabelling never alter a recorded row."""
import json

import configuration as C
from stats import brier


def record(db, now, labels, max_age_ms):
    """Record a label for every observation that has none yet. Returns (recorded, unlabelled). Idempotent."""
    if not labels.available:
        return 0, 0
    taxonomy = labels.taxonomy["version"]
    done = missing = 0
    rows = db.execute("SELECT o.asset,o.slot,o.at_ms FROM observations o LEFT JOIN observation_regimes g ON g.asset=o.asset AND g.slot=o.slot "
                      "WHERE g.slot IS NULL ORDER BY o.slot").fetchall()
    for r in rows:
        lab = labels.label_at(r["asset"], r["at_ms"], max_age_ms)
        if lab is None:
            missing += 1
            continue
        prospective = now < C.B * (r["slot"] + 2)
        db.execute("INSERT OR IGNORE INTO observation_regimes VALUES(?,?,?,?,?,?,?,?)",
                   (r["asset"], r["slot"], lab["regime"], taxonomy, lab["start_ms"], lab["available_ms"], now, "PROSPECTIVE" if prospective else "HISTORICAL_BACKFILL"))
        done += 1
    return done, missing


def matrix(db, proto, min_n):
    """Per asset x regime x member: settled count and Brier skill against a 50/50 forecast, from the frozen labels. Cells below min_n are unavailable."""
    out = {}
    for asset in C.ASSETS:
        cells = {}
        rows = db.execute("SELECT g.regime AS regime, o.inputs AS inputs, o.y AS y FROM observations o JOIN observation_regimes g ON g.asset=o.asset AND g.slot=o.slot "
                          "WHERE o.asset=? AND o.y IS NOT NULL", (asset,)).fetchall()
        by = {}
        for r in rows:
            by.setdefault(r["regime"], []).append((json.loads(r["inputs"]), r["y"]))
        for regime, items in sorted(by.items()):
            row = dict(n=len(items), members={})
            for m in C.MEMBERS:
                losses = [brier(x[m]["p"], y) for x, y in items]
                row["members"][m] = dict(n=len(losses), skill_vs_coin=(proto["baseline_brier"] - sum(losses) / len(losses)) if len(losses) >= min_n else None,
                                         status="ESTIMATED" if len(losses) >= min_n else "INSUFFICIENT_EVIDENCE")
            cells[regime] = row
        out[asset] = cells
    return out
