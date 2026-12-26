"""Chronologically safe history queries. A decision made at time `at` may only see outcomes that were already scored by then and whose
slot ended at least four slots earlier - exactly the rule the incumbent applies - so nothing from the future can leak into a weight."""
import json

import configuration as C


def _row(r):
    return dict(slot=r["slot"], at=r["at_ms"], inputs=json.loads(r["inputs"]), y=r["y"], scored=r["scored_ms"])


def settled_before(db, asset, at, limit=5000):
    """Newest first, mirroring `where scored<=n and i+4<=n//B order by i desc` in Central."""
    rows = db.execute("SELECT * FROM observations WHERE asset=? AND y IS NOT NULL AND scored_ms<=? AND slot+4<=? ORDER BY slot DESC LIMIT ?",
                      (asset, at, at // C.B, limit)).fetchall()
    return [_row(r) for r in rows]


def previous_weights(db, policy_id, asset, slot):
    r = db.execute("SELECT weights FROM shadow_decisions WHERE policy_id=? AND asset=? AND slot<? AND weights<>'{}' ORDER BY slot DESC LIMIT 1",
                   (policy_id, asset, slot)).fetchone()
    return json.loads(r[0]) if r else None
