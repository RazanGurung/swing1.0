"""Persistence helpers over the evolution tables (migration 2). Every write is append-only and idempotent; reads never need a lock beyond the controller's own transaction."""
import json
import math

from ..config import digest, dump


# ---- canonical candidate identity ---------------------------------------------------------------------------------------------------------------------------------------
def _sig(x, digits=6):
    return float(f"{x:.{digits}g}") if x else 0.0


def canon_changes(changes):
    """{param: [old, new]} -> sorted tuples with six significant digits, so parameter order and float noise never create a 'different' candidate."""
    return [(k, _sig(float(v[0])), _sig(float(v[1]))) for k, v in sorted(changes.items())]


def parameter_digest(changes):
    return digest(canon_changes(changes))[:16]


def family_of(changes):
    """Mutation family = the SET of parameters touched (the controller's existing definition, so budgets and lineage agree)."""
    return digest(sorted(changes))[:16]


def material_key(changes, step=0.05):
    """Materially equivalent candidates share this key: the same parameters moved the same way into the same 5% geometric bucket of the target value."""
    out = []
    for k, v in sorted(changes.items()):
        new = float(v[1])
        sign = (new > float(v[0])) - (new < float(v[0]))
        bucket = round(math.log(abs(new)) / math.log(1 + step)) if new else 0
        out.append((k, sign, bucket))
    return digest(out)[:16]


def research_id(root, generation, parent, pdigest):
    return "R-" + digest([root, generation, parent, pdigest])[:16]


def proposal_id(research_id_):
    return "C-" + digest(["evolution", research_id_])[:16]                  # the inbox contract requires C- plus 16 hex characters


# ---- lineage ---------------------------------------------------------------------------------------------------------------------------------------------------------------
def add_lineage(db, now, *, research_id_, root, parent_research=None, parent_candidate=None, candidate=None, generation, hypothesis=None, source_engine, target_engine, failure_class=None,
                pdigest=None, training_digest=None, protocol=None, available_ms=None, status, evidence_class, origin, family=None, group_id=None, body=None):
    """True when a new lineage row was written. The birth record never changes; later status lives in ev_events."""
    if db.execute("SELECT 1 FROM ev_lineage WHERE research_id=?", (research_id_,)).fetchone():
        return False
    db.execute("INSERT INTO ev_lineage(research_id,root_research_id,parent_research_id,parent_candidate_id,candidate_id,generation,hypothesis_id,source_engine,target_engine,failure_class,"
               "parameter_digest,training_digest,evaluation_protocol,created_ms,available_ms,evaluated_ms,next_eligible_ms,status,evidence_class,origin,family,group_id,body) "
               "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (research_id_, root, parent_research, parent_candidate, candidate, generation, hypothesis, source_engine, target_engine, failure_class, pdigest, training_digest, protocol,
                now, available_ms, None, None, status, evidence_class, origin, family, group_id, dump(body or {})))
    event(db, now, research_id_, status, "created", "birth")
    return True


def event(db, now, rid, status, detail=None, idem=None):
    idem = idem or status
    cur = db.execute("INSERT OR IGNORE INTO ev_events(research_id,status,at_ms,detail,idem) VALUES(?,?,?,?,?)", (rid, status, now, detail if isinstance(detail, str) or detail is None else dump(detail), idem))
    return cur.rowcount > 0


def status_of(db, rid):
    r = db.execute("SELECT status FROM ev_events WHERE research_id=? ORDER BY event_id DESC LIMIT 1", (rid,)).fetchone()
    return r[0] if r else None


def lineage(db, rid):
    r = db.execute("SELECT * FROM ev_lineage WHERE research_id=?", (rid,)).fetchone()
    return dict(r) if r else None


def children(db, rid):
    return [dict(r) for r in db.execute("SELECT * FROM ev_lineage WHERE parent_research_id=? ORDER BY created_ms, research_id", (rid,))]


def generation_of(db, candidate_id):
    r = db.execute("SELECT generation,root_research_id,research_id FROM ev_lineage WHERE candidate_id=?", (candidate_id,)).fetchone()
    return dict(r) if r else None


# ---- dispositions ----------------------------------------------------------------------------------------------------------------------------------------------------------
def resolve(db, now, failure_id, disposition, detail, group_id=None, rid=None):
    cur = db.execute("INSERT OR IGNORE INTO ev_resolutions(failure_id,disposition,group_id,research_id,detail,at_ms) VALUES(?,?,?,?,?,?)",
                     (failure_id, disposition, group_id, rid, dump(detail) if not isinstance(detail, str) else detail, now))
    return cur.rowcount > 0


def latest_resolution(db, failure_id):
    r = db.execute("SELECT * FROM ev_resolutions WHERE failure_id=? ORDER BY resolution_id DESC LIMIT 1", (failure_id,)).fetchone()
    return dict(r) if r else None


# ---- research memory -------------------------------------------------------------------------------------------------------------------------------------------------------
def remember(db, now, kind, key, outcome, reason, family=None, reconsider=None, ref=None):
    cur = db.execute("INSERT OR IGNORE INTO ev_memory(kind,key,family,outcome,reason,reconsider,ref,at_ms) VALUES(?,?,?,?,?,?,?,?)", (kind, key, family, outcome, reason[:400], reconsider, ref, now))
    return cur.rowcount > 0


def recall(db, kind, key):
    return [dict(r) for r in db.execute("SELECT * FROM ev_memory WHERE kind=? AND key=? ORDER BY memory_id", (kind, key))]


def family_failures(db, family):
    """Distinct candidates of this mutation family that already ended in a recorded failure (memory entries of kind CANDIDATE with outcome FAILED)."""
    return db.execute("SELECT count(DISTINCT key) FROM ev_memory WHERE kind='CANDIDATE' AND family=? AND outcome='FAILED'", (family,)).fetchone()[0]


# ---- provenance ------------------------------------------------------------------------------------------------------------------------------------------------------------
def provenance(db, now, rid, stage, origin, ref=None):
    cur = db.execute("INSERT OR IGNORE INTO ev_provenance(research_id,stage,origin,ref,at_ms) VALUES(?,?,?,?,?)", (rid, stage, origin, ref, now))
    return cur.rowcount > 0


def provenance_of(db, rid):
    return {r["stage"]: r["origin"] for r in db.execute("SELECT stage,origin FROM ev_provenance WHERE research_id=?", (rid,))}


def loads(x):
    return json.loads(x) if isinstance(x, str) else (x or {})
