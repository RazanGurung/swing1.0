"""Chronologically safe history queries. A decision made at time `at` may only see outcomes that were already scored by then and whose
slot ended at least four slots earlier - exactly the rule the incumbent applies - so nothing from the future can leak into a weight."""
import json

import configuration as C


def _row(r):
    return dict(slot=r["slot"], at=r["at_ms"], inputs=json.loads(r["inputs"]), y=r["y"], scored=r["scored_ms"], regime=r["regime"])


def settled_before(db, asset, at, limit=5000):
    """Newest first, mirroring `where scored<=n and i+4<=n//B order by i desc` in Central."""
    rows = db.execute("SELECT o.*, g.regime AS regime FROM observations o LEFT JOIN observation_regimes g ON g.asset=o.asset AND g.slot=o.slot "
                      "WHERE o.asset=? AND o.y IS NOT NULL AND o.scored_ms<=? AND o.slot+4<=? ORDER BY o.slot DESC LIMIT ?",
                      (asset, at, at // C.B, limit)).fetchall()
    return [_row(r) for r in rows]


def previous_weights(db, policy_id, asset, slot):
    r = db.execute("SELECT weights FROM shadow_decisions WHERE policy_id=? AND asset=? AND slot<? AND weights<>'{}' ORDER BY slot DESC LIMIT 1",
                   (policy_id, asset, slot)).fetchone()
    return json.loads(r[0]) if r else None


def regime_of(db, asset, slot):
    r = db.execute("SELECT regime FROM observation_regimes WHERE asset=? AND slot=?", (asset, slot)).fetchone()
    return r[0] if r else None
