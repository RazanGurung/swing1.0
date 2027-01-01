"""Prospective shadow operation. A shadow decision is registered only if its target slot has not yet opened; it is immutable once written and
is never reconstructed after an outage (late opportunities are recorded as missed, with the reason)."""
import json

import configuration as C
from database import audit, incident, transaction
from stats import digest
from weighting import ensemble
from weighting.history import previous_weights, regime_of, settled_before


def ingest(db, now, decisions):
    """Idempotent: copies the frozen inputs of unseen Central decisions and records an outcome once, when Central has scored it."""
    new = settled = 0
    for d in decisions:
        row = db.execute("SELECT y, inputs_digest FROM observations WHERE asset=? AND slot=?", (d["asset"], d["slot"])).fetchone()
        if row is None:
            db.execute("INSERT INTO observations(asset,slot,at_ms,inputs,inputs_digest,central_p,central_decision,central_weights,central_samples,ingested_ms,y,scored_ms) "
                       "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                       (d["asset"], d["slot"], d["at"], json.dumps(d["inputs"], sort_keys=True), d["inputs_digest"], d["central_p"], d["central_decision"],
                        json.dumps(d["central_weights"], sort_keys=True), json.dumps(d["central_samples"], sort_keys=True), now, d["y"], d["scored"] if d["y"] is not None else None))
            new += 1
            settled += d["y"] is not None
            continue
        if row["inputs_digest"] != d["inputs_digest"]:
            incident(db, now, "source_changed_history", f"{d['asset']}:{d['slot']}", "Central's recorded inputs changed after ingestion; the frozen copy is kept")
        elif row["y"] is None and d["y"] is not None:
            db.execute("UPDATE observations SET y=?, scored_ms=? WHERE asset=? AND slot=? AND y IS NULL", (d["y"], d["scored"], d["asset"], d["slot"]))
            settled += 1
        elif row["y"] is not None and d["y"] is not None and row["y"] != d["y"]:
            incident(db, now, "source_changed_outcome", f"{d['asset']}:{d['slot']}", "Central reports a different outcome than was first recorded; the first is kept")
    return dict(new=new, settled=settled)


def register(db, now, proto, policies, budget=400, ext=None, context=None):
    """Create the shadow decision of every active policy for every observation that still can be forecast prospectively."""
    done = missed = 0
    for pol in policies:
        rows = db.execute("SELECT o.* FROM observations o WHERE o.ingested_ms>=? AND NOT EXISTS (SELECT 1 FROM shadow_decisions s WHERE s.policy_id=? AND s.asset=o.asset AND s.slot=o.slot) "
                          "AND NOT EXISTS (SELECT 1 FROM missed_opportunities m WHERE m.policy_id=? AND m.asset=o.asset AND m.slot=o.slot) ORDER BY o.slot, o.asset LIMIT ?",
                          (pol["created_ms"], pol["policy_id"], pol["policy_id"], budget)).fetchall()
        cfg = json.loads(pol["config"])
        for o in rows:
            if now >= C.B * (o["slot"] + 2):
                db.execute("INSERT OR IGNORE INTO missed_opportunities VALUES(?,?,?,?,?)", (o["asset"], o["slot"], pol["policy_id"],
                           "observed after the target slot opened; a prospective forecast cannot be reconstructed", now))
                missed += 1
                continue
            hist = settled_before(db, o["asset"], o["at_ms"])
            ctx = dict(asset=o["asset"], slot=o["slot"], at=o["at_ms"], inputs=json.loads(o["inputs"]), history=hist, proto=proto, ext=ext,
                       regime=regime_of(db, o["asset"], o["slot"]), prev=previous_weights(db, pol["policy_id"], o["asset"], o["slot"]))
            d = ensemble.decide(cfg, ctx)
            for m, e in d["explanation"].items():          # optional sibling context: informative only, never a weight input
                extra = {k: v for k, v in ((context or {}).get(o["asset"], {}).get(m, {})).items() if v}
                if extra:
                    e["context"] = extra
            db.execute("INSERT OR IGNORE INTO shadow_decisions(policy_id,asset,slot,registered_ms,evidence_cutoff_ms,weights,explanation,eligible,excluded,p_original,p_combined,"
                       "p_calibrated,family_p,disagreement,disagreement_class,effective_models,concentration,action,abstain_reason,fallback) "
                       "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (pol["policy_id"], o["asset"], o["slot"], now, o["at_ms"], json.dumps(d["weights"], sort_keys=True), json.dumps(d["explanation"], sort_keys=True, default=str),
                        json.dumps(d["eligible"]), json.dumps(d["excluded"], sort_keys=True), d["p_original"], d["p_combined"], None, json.dumps(d["family_p"], sort_keys=True), d["disagreement"], d["disagreement_class"],
                        d["effective_models"], d["concentration"], d["action"], d["abstain_reason"], d["fallback"]))
            done += 1
    return dict(registered=done, missed=missed)
