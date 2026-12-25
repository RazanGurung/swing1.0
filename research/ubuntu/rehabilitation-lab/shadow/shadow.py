"""Prospective shadow testing. Candidate predictions are registered before the target window opens and are immutable.

Rules:
  * an opportunity counts only if the candidate prediction is recorded before the target candle opens (same rule the existing
    evaluators apply to the parent);
  * opportunities that appear after candidate creation but were not registered in time (downtime, deferral) are recorded as
    missed and can never be reconstructed into forecasts;
  * the candidate never feeds back into the parent, paper trading or Central Intelligence."""
import json

from candidates import library
from diagnostics.regimes import tag
from configuration import B
from database import incident, audit
from stats import digest


def eligible(o, created_ms):
    """Opportunity whose target window had not yet opened when the candidate was created."""
    return o.target_open_ms > created_ms


def register(db, now, cand, stream, fitted):
    """Register pending predictions; returns dict(registered, missed). Idempotent (primary keys on candidate+slot)."""
    spec = json.loads(cand["config"])
    created = cand["shadow_start_ms"] or cand["created_ms"]
    tagged = {o.slot: o for o in tag(stream.opps)}
    reg = miss = 0
    known = {r[0] for r in db.execute("SELECT slot FROM shadow_predictions WHERE candidate_id=?", (cand["candidate_id"],))}
    known |= {r[0] for r in db.execute("SELECT slot FROM missed_opportunities WHERE candidate_id=?", (cand["candidate_id"],))}
    for slot in sorted(tagged):
        o = tagged[slot]
        if slot in known or not eligible(o, created):
            continue
        if o.y is not None or now >= o.target_open_ms or o.issued_ms >= o.target_open_ms:
            reason = "outcome already known" if o.y is not None else "target window already open"
            db.execute("INSERT OR IGNORE INTO missed_opportunities VALUES(?,?,?,?)", (cand["candidate_id"], slot, reason, now))
            miss += 1
            continue
        try:
            q, ab = library.predict(spec, fitted, o)
        except library.CandidateError as err:
            incident(db, now, "shadow_prediction_failed", cand["candidate_id"], f"slot {slot}: {err}")
            continue
        db.execute("INSERT OR IGNORE INTO shadow_predictions VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   (cand["candidate_id"], slot, now, o.target_open_ms, o.version, o.p, q, o.base, int(ab),
                    digest(list(o.x)) if o.x else None, json.dumps(o.regime, sort_keys=True)))
        reg += 1
    return dict(registered=reg, missed=miss)


def settle(db, now, cand, stream, tolerance=1e-10):
    """Attach outcomes to registered predictions and verify the parent's record was not revised. Returns counts."""
    by = {o.slot: o for o in stream.opps}
    settled = revised = 0
    pend = db.execute("""SELECT p.slot, p.p_parent, p.parent_version FROM shadow_predictions p
        LEFT JOIN shadow_outcomes o ON o.candidate_id=p.candidate_id AND o.slot=p.slot
        WHERE p.candidate_id=? AND o.slot IS NULL""", (cand["candidate_id"],)).fetchall()
    for r in pend:
        o = by.get(r["slot"])
        if o is None:
            continue
        if abs(o.p - r["p_parent"]) > tolerance or o.version != r["parent_version"]:
            incident(db, now, "parent_prediction_revised", cand["candidate_id"], f"slot {r['slot']}")
            revised += 1
            continue
        if o.y is None:
            continue
        db.execute("INSERT OR IGNORE INTO shadow_outcomes VALUES(?,?,?,?,?)",
                   (cand["candidate_id"], r["slot"], o.y, now, json.dumps(o.pay) if o.pay else None))
        settled += 1
    return dict(settled=settled, revised=revised)


def rows(db, candidate_id):
    out = []
    q = """SELECT p.slot,p.target_open_ms,p.p_parent,p.p_candidate,p.p_baseline,p.abstained,p.regime,o.y,o.pay
           FROM shadow_predictions p JOIN shadow_outcomes o ON o.candidate_id=p.candidate_id AND o.slot=p.slot
           WHERE p.candidate_id=? ORDER BY p.slot"""
    for r in db.execute(q, (candidate_id,)):
        out.append(dict(slot=r["slot"], target_open_ms=r["target_open_ms"], y=r["y"], p_parent=r["p_parent"], p_cand=r["p_candidate"],
                        p_base=r["p_baseline"], abstained=bool(r["abstained"]), regime=json.loads(r["regime"] or "{}"),
                        pay=json.loads(r["pay"]) if r["pay"] else None))
    return out


def progress(db, candidate_id, start_ms, proto, now):
    sh = proto["shadow"]
    start = window_start(start_ms)
    r = rows(db, candidate_id)
    counts = {}
    for x in r:
        k = (x["target_open_ms"] - start) // sh["block_ms"]
        if 0 <= k < sh["min_blocks"]:
            counts[k] = counts.get(k, 0) + 1
    registered = db.execute("SELECT count(*) FROM shadow_predictions WHERE candidate_id=?", (candidate_id,)).fetchone()[0]
    missed = db.execute("SELECT count(*) FROM missed_opportunities WHERE candidate_id=?", (candidate_id,)).fetchone()[0]
    end = start + sh["min_blocks"] * sh["block_ms"]
    return dict(window_start_ms=start, window_end_ms=end, registered=registered, settled=len(r), missed=missed,
                complete_blocks=sum(v >= sh["min_labels_per_block"] for v in counts.values()), required_blocks=sh["min_blocks"],
                required_labels_per_block=sh["min_labels_per_block"], labels_by_block=[counts.get(k, 0) for k in range(sh["min_blocks"])],
                review_due_ms=end + 4 * B + 3_600_000, window_elapsed=now >= end + 4 * B + 3_600_000)


def window_start(created_ms):
    """Fixed review window begins at the first UTC day boundary after creation, set once and never moved."""
    day = 86_400_000
    return (created_ms // day + 1) * day
