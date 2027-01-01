"""Failure-memory synchronisation: the correction workspace must know every failure the production promotion controller has recorded, without ever writing to it.

Why this exists. A correction workspace that starts from a snapshot of the promotion database holds the failures that existed at snapshot time. Nothing afterwards told it about later ones, so
the research it did was about an old and incomplete failure set (14 of 16 in the audited case) and it still reported that it had finished. This module is the missing consumer. It runs inside the
controller's own scheduled evolution step (no scheduler, no daemon), reads the upstream promotion database READ-ONLY through the controller's own bounded `open_db(readonly=True)`, and mirrors
only what is missing into this workspace's own tables.

What identifies a failure. NOT an increasing id: an id says nothing about completeness. A failure is (upstream candidate id, classification) plus a content digest of what that candidate changed.
  * the same key and the same digest is the SAME failure: recognised, never duplicated (`PRESENT`);
  * the same key with a different digest is a CONFLICT: both versions stay visible, the upstream one is quarantined with the reason and is never mirrored, and the synchronisation does not report success;
  * different candidate ids that made the same change (different component prefixes, repeated proposals) are separate upstream failures that share a parameter digest: they are mirrored, counted as
    DUPLICATES of one unique change, and the existing follow-up groups them (it already deduplicates on the same digest).

Honesty rules. The result is `SYNCED` only when the source is fresh, the pass finished and nothing is missing or quarantined. A source that cannot be read (including the bounded snapshot refusing it,
which names the size and the limit), a stale source, an interrupted pass and a conflict each produce their own status and never `SYNCED`. A source that cannot be read changes nothing. Every pass is
idempotent and resumable: each failure is mirrored in its own transaction, so an interruption leaves a consistent prefix and the next pass completes exactly the rest.

What is mirrored for one failure: its finding (if the workspace lacks it), the candidate, the candidate's recorded transitions (original timestamps), and the failure itself. A mirrored candidate sits in
a terminal state, so the controller's promotion evaluation (which only considers running candidates) never treats it as its own."""
import json

from .. import db as DB
from .. import lifecycle as LC
from ..config import digest, dump
from . import store as ST

HOUR_MS = 3_600_000
LIMITS = dict(stale_after_ms=6 * HOUR_MS, max_per_run=200)
SOURCE_ID = "upstream-promotion"
SEVERITY = ("SYNCED", "STALE_SOURCE", "SYNCED_WITH_CONFLICTS", "INCOMPLETE", "SOURCE_UNAVAILABLE")


def _j(x):
    try:
        return json.loads(x) if isinstance(x, str) else (x or {})
    except ValueError:
        return {}


def _changes(cand):
    ch = _j(cand["changes"]) if cand else {}
    try:
        return {k: [float(v[0]), float(v[1])] for k, v in ch.items()}
    except (TypeError, ValueError, IndexError, KeyError):
        return None


def content_digest(cand, classification):
    """The identity of what a failure is about: the canonical change, its family and the classification. It deliberately excludes ids, timestamps and prose."""
    ch = _changes(cand)
    return digest([ST.canon_changes(ch) if ch else None, classification, cand["family"] if cand else None])[:16]


def parameter_key(cand):
    ch = _changes(cand)
    return ST.parameter_digest(ch) if ch else None


def _rows(db, sql, *args):
    return [dict(r) for r in db.execute(sql, args)]


def freshness(up, now, limits):
    """How current the upstream controller is, from its own run log: the age of its latest finished run. No finished run is reported, not guessed."""
    r = up.execute("SELECT max(finished_ms) FROM pm_runs WHERE status NOT IN ('RUNNING','FAILED')").fetchone()[0] if _has(up, "pm_runs") else None
    if r is None:
        return dict(state="UNKNOWN", latest_run_ms=None, age_ms=None, reason="the upstream controller has no finished run recorded")
    age = max(0, int(now) - int(r))
    return dict(state="FRESH" if age <= limits["stale_after_ms"] else "STALE", latest_run_ms=int(r), age_ms=age, limit_ms=limits["stale_after_ms"])


def _has(db, table):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone())


def _fingerprint(up):
    first = _rows(up, "SELECT candidate_id,created_ms,changes FROM pm_candidates ORDER BY created_ms,candidate_id LIMIT 5")
    return digest(first)[:16]


def _tx(db):
    class T:
        def __enter__(s):
            s.own = not db.in_transaction
            if s.own:
                db.execute("BEGIN IMMEDIATE")

        def __exit__(s, et, ev, tb):
            if s.own:
                db.execute("ROLLBACK" if et else "COMMIT")
            return False
    return T()


def _mapped(db, key):
    r = db.execute("SELECT * FROM ev_sync_failures WHERE source_id=? AND upstream_candidate_id=? AND classification=?", (SOURCE_ID, key[0], key[1])).fetchone()
    return dict(r) if r else None


def _mirror_one(db, up, now, f, cand, digest_):
    """Mirror one upstream failure into this workspace, atomically. Returns 'MIRRORED'."""
    finding_id = None
    if cand["finding_id"]:
        uf = up.execute("SELECT * FROM pm_findings WHERE finding_id=?", (cand["finding_id"],)).fetchone()
        if uf is not None:
            uf = dict(uf)
            same = db.execute("SELECT finding_id FROM pm_findings WHERE producer=? AND source_record=? AND source_digest=?", (uf["producer"], uf["source_record"], uf["source_digest"])).fetchone()
            if same:
                finding_id = same[0]                                     # the workspace already holds this very finding under its own id: reuse it
            elif db.execute("SELECT 1 FROM pm_findings WHERE finding_id=?", (uf["finding_id"],)).fetchone():
                finding_id = uf["finding_id"]
            else:
                cols = list(uf)
                db.execute(f"INSERT INTO pm_findings({','.join(cols)}) VALUES({','.join('?' * len(cols))})", [uf[c] for c in cols])
                finding_id = uf["finding_id"]
    if not db.execute("SELECT 1 FROM pm_candidates WHERE candidate_id=?", (cand["candidate_id"],)).fetchone():
        db.execute("INSERT INTO pm_candidates VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (cand["candidate_id"], finding_id, cand["category"], cand["destination"], cand["scope"], cand["changes"], cand["parent_policy"],
                                                                                  cand["fusion_candidate_id"], cand["origin"], cand["family"], cand["parent_candidate"], cand["created_ms"]))
        for t in _rows(up, "SELECT * FROM pm_transitions WHERE candidate_id=? ORDER BY event_id", cand["candidate_id"]):
            db.execute("INSERT OR IGNORE INTO pm_transitions(candidate_id,from_state,to_state,at_ms,engine,reason,evidence,protocol,blockers,idem) VALUES(?,?,?,?,?,?,?,?,?,?)",
                       (t["candidate_id"], t["from_state"], t["to_state"], t["at_ms"], t["engine"], t["reason"], t["evidence"], t["protocol"], t["blockers"], t["idem"]))
    db.execute("INSERT INTO pm_failures(candidate_id,classification,analysis,follow_up,follow_up_ref,at_ms) VALUES(?,?,?,?,?,?)",
               (f["candidate_id"], f["classification"], f["analysis"], f["follow_up"], None, f["at_ms"]))
    local_id = db.execute("SELECT failure_id FROM pm_failures WHERE candidate_id=? AND classification=?", (f["candidate_id"], f["classification"])).fetchone()[0]
    db.execute("INSERT INTO ev_sync_failures(source_id,upstream_failure_id,upstream_candidate_id,classification,content_digest,local_failure_id,state,at_ms) VALUES(?,?,?,?,?,?,?,?)",
               (SOURCE_ID, f["failure_id"], f["candidate_id"], f["classification"], digest_, local_id, "MIRRORED", now))
    return "MIRRORED"


def run(ctl, mode=None, upstream=None, limits=None):
    """One idempotent, bounded pass. `upstream` overrides the configured source path (tests). Returns the report (also recorded, append-only, in ev_sync_runs)."""
    limits = dict(LIMITS, **(limits or {}))
    db, now = ctl.db, ctl.now
    from pathlib import Path
    configured = upstream or DB.meta(db, "sync_upstream_db", None)                 # an explicit, human-set source: if it is configured and cannot be read, that is recorded
    path = Path(configured) if configured else Path(ctl.paths.home) / "promotion-lab" / "state" / "promotion.db"
    if not configured and not path.exists():
        return dict(status="NOT_CONFIGURED", note="no upstream promotion database is configured for this workspace, and the standard live location does not exist")
    try:
        if path.resolve() == Path(ctl.paths.db).resolve():
            return dict(status="SAME_SOURCE", note="this controller is the upstream source; nothing to synchronise")
    except OSError:
        pass
    if not path.exists():
        return _record(db, now, dict(status="SOURCE_UNAVAILABLE", reason="the upstream promotion database does not exist", source=str(path.name)), final=True)
    try:
        up = DB.open_db(path, readonly=True)
    except DB.SourceUnavailable as e:
        return _record(db, now, dict(status="SOURCE_UNAVAILABLE", reason=str(e), kind=e.kind, detail=e.detail, recoverable=True), final=True)
    except Exception as e:
        return _record(db, now, dict(status="SOURCE_UNAVAILABLE", reason=f"{type(e).__name__}: {e}"[:300], recoverable=True), final=True)
    try:
        if not (_has(up, "pm_failures") and _has(up, "pm_candidates")):
            return _record(db, now, dict(status="SOURCE_UNAVAILABLE", reason="the upstream database has no promotion failure tables"), final=True)
        fresh = freshness(up, now, limits)
        fp = _fingerprint(up)
        prev = db.execute("SELECT report FROM ev_sync_runs WHERE source_id=? ORDER BY run_id DESC LIMIT 1", (SOURCE_ID,)).fetchone()
        replaced = bool(prev and _j(prev[0]).get("source_fingerprint") not in (None, fp))
        failures = _rows(up, "SELECT * FROM pm_failures ORDER BY failure_id")
        cands = {c["candidate_id"]: c for c in _rows(up, "SELECT * FROM pm_candidates")}
        mirrored = recognised = quarantined = 0
        deferred_by_limit = 0
        for f in failures:
            key = (f["candidate_id"], f["classification"])
            cand = cands.get(f["candidate_id"])
            if cand is None:                                               # a failure whose candidate the source does not hold is itself incomplete: report it, never invent the candidate
                _conflict(db, now, key, None, digest(["NO_CANDIDATE", f["failure_id"]])[:16], "the upstream failure references a candidate the upstream database does not contain")
                quarantined += 1
                continue
            dg = content_digest(cand, f["classification"])
            m = _mapped(db, key)
            if m:
                if m["content_digest"] != dg:                              # recognised by key but the source now says something different: never trust the earlier mapping blindly
                    _conflict(db, now, key, m["content_digest"], dg, "the source's record for this candidate and classification no longer matches what was synchronised earlier")
                    quarantined += 1
                else:
                    recognised += 1
                continue
            local_f = db.execute("SELECT 1 FROM pm_failures WHERE candidate_id=? AND classification=?", key).fetchone()
            local_c = db.execute("SELECT * FROM pm_candidates WHERE candidate_id=?", (f["candidate_id"],)).fetchone()
            if local_c is not None:
                ldg = content_digest(dict(local_c), f["classification"])
                if ldg != dg:
                    _conflict(db, now, key, ldg, dg, "the workspace holds a candidate with this id but a different change; the upstream version is quarantined, not merged")
                    quarantined += 1
                    continue
                if local_f:
                    with _tx(db):
                        lid = db.execute("SELECT failure_id FROM pm_failures WHERE candidate_id=? AND classification=?", key).fetchone()[0]
                        db.execute("INSERT OR IGNORE INTO ev_sync_failures(source_id,upstream_failure_id,upstream_candidate_id,classification,content_digest,local_failure_id,state,at_ms) VALUES(?,?,?,?,?,?,?,?)",
                                   (SOURCE_ID, f["failure_id"], f["candidate_id"], f["classification"], dg, lid, "PRESENT", now))
                    recognised += 1
                    continue
            if mirrored >= limits["max_per_run"]:
                deferred_by_limit += 1
                continue
            with _tx(db):
                if local_c is not None:                                   # candidate already here (same change), only the failure is missing
                    db.execute("INSERT INTO pm_failures(candidate_id,classification,analysis,follow_up,follow_up_ref,at_ms) VALUES(?,?,?,?,?,?)",
                               (f["candidate_id"], f["classification"], f["analysis"], f["follow_up"], None, f["at_ms"]))
                    lid = db.execute("SELECT failure_id FROM pm_failures WHERE candidate_id=? AND classification=?", key).fetchone()[0]
                    db.execute("INSERT INTO ev_sync_failures(source_id,upstream_failure_id,upstream_candidate_id,classification,content_digest,local_failure_id,state,at_ms) VALUES(?,?,?,?,?,?,?,?)",
                               (SOURCE_ID, f["failure_id"], f["candidate_id"], f["classification"], dg, lid, "MIRRORED", now))
                else:
                    _mirror_one(db, up, now, f, cand, dg)
            mirrored += 1
        report = _report(db, up, now, failures, cands, fresh, fp, replaced, mirrored, recognised, deferred_by_limit)
    finally:
        up.close()
    return _record(db, now, report, final=True)


def _conflict(db, now, key, local_digest, upstream_digest, reason):
    db.execute("INSERT OR IGNORE INTO ev_sync_conflicts(source_id,upstream_candidate_id,classification,local_digest,upstream_digest,reason,at_ms) VALUES(?,?,?,?,?,?,?)",
               (SOURCE_ID, key[0], key[1], local_digest, upstream_digest, reason, now))


def _report(db, up, now, failures, cands, fresh, fp, replaced, mirrored, recognised, deferred):
    keys = {(f["candidate_id"], f["classification"]) for f in failures}
    held = {(r[0], r[1]) for r in db.execute("SELECT candidate_id,classification FROM pm_failures")}
    missing = sorted(k for k in keys if k not in held)
    by_change = {}
    for f in failures:
        c = cands.get(f["candidate_id"])
        by_change.setdefault(parameter_key(c) if c else "NO_CHANGE:" + f["candidate_id"], []).append(f["failure_id"])
    conflicts = db.execute("SELECT count(*) FROM ev_sync_conflicts WHERE source_id=?", (SOURCE_ID,)).fetchone()[0]
    unresolved = db.execute("SELECT failure_id,at_ms FROM pm_failures f WHERE NOT EXISTS(SELECT 1 FROM ev_resolutions r WHERE r.failure_id=f.failure_id) ORDER BY at_ms,failure_id LIMIT 1").fetchone()
    n_unres = db.execute("SELECT count(*) FROM pm_failures f WHERE NOT EXISTS(SELECT 1 FROM ev_resolutions r WHERE r.failure_id=f.failure_id)").fetchone()[0]
    local_only = sorted(k for k in held if k not in keys)
    last_ok = db.execute("SELECT at_ms FROM ev_sync_runs WHERE source_id=? AND status='SYNCED' ORDER BY run_id DESC LIMIT 1", (SOURCE_ID,)).fetchone()
    if missing or deferred:
        status = "INCOMPLETE"
    elif conflicts:
        status = "SYNCED_WITH_CONFLICTS"
    elif fresh["state"] != "FRESH":
        status = "STALE_SOURCE"
    else:
        status = "SYNCED"
    return dict(status=status, source_id=SOURCE_ID, source_fingerprint=fp, source_replaced=replaced, source_freshness=fresh,
                upstream_failure_count=len(failures), locally_recognised_count=len(keys & held), mirrored_this_pass=mirrored, previously_recognised=recognised,
                unique_failure_count=len(by_change), duplicate_failures=len(failures) - len(by_change), missing_failures=[list(k) for k in missing], missing_count=len(missing),
                deferred_by_limit=deferred, quarantined_conflicts=conflicts, local_only_failures=[list(k) for k in local_only],
                oldest_unresolved_failure=dict(failure_id=unresolved[0], at_ms=unresolved[1], age_ms=int(now) - int(unresolved[1])) if unresolved else None,
                unresolved_failures=n_unres, backlog=len(missing) + n_unres,
                last_successful_reconciliation_ms=int(now) if status == "SYNCED" else (last_ok[0] if last_ok else None))


def _record(db, now, report, final=True):
    report = dict(report)
    with _tx(db):
        db.execute("INSERT INTO ev_sync_runs(at_ms,source_id,status,report) VALUES(?,?,?,?)", (int(now), SOURCE_ID, report["status"], dump(report)))
    return report


def summary(db):
    """The latest recorded reconciliation, for the published documents. Never zero-filled: a workspace that has never synchronised says so."""
    r = db.execute("SELECT * FROM ev_sync_runs WHERE source_id=? ORDER BY run_id DESC LIMIT 1", (SOURCE_ID,)).fetchone()
    if r is None:
        return dict(status="NEVER_RUN", note="no synchronisation has been recorded for this workspace")
    ok = db.execute("SELECT at_ms FROM ev_sync_runs WHERE source_id=? AND status='SYNCED' ORDER BY run_id DESC LIMIT 1", (SOURCE_ID,)).fetchone()
    return dict(_j(r["report"]), recorded_ms=r["at_ms"], last_successful_reconciliation_ms=ok[0] if ok else None)
