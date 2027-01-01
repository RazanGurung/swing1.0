"""The engine's own database (WAL, versioned migration, immutability triggers). It stores only DERIVED evaluation records and stable references to the engines it reads:
no forecast, candle, order book, leverage scenario, position ledger or decision payload is copied. Reviews, conditions, evaluations, links, pattern events and improvement events
are append-only; a correction is a new revision row."""
import shutil
import sqlite3
import tempfile
from contextlib import contextmanager
from pathlib import Path

IMMUTABLE = ("de_protocols", "decision_reviews", "abstention_conditions", "decision_evaluations", "outcome_links", "pattern_events", "pattern_members", "improvement_events")
IMMUTABLE_V2 = ("proposal_events", "lineage_links", "root_cause_analyses", "improvement_classifications")
SCRATCH = None


def m001():
    return """
    CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, applied_ms INTEGER NOT NULL);
    CREATE TABLE de_runs(run_id INTEGER PRIMARY KEY, started_ms INTEGER NOT NULL, finished_ms INTEGER, status TEXT NOT NULL, error TEXT, trigger_source TEXT NOT NULL DEFAULT 'timer',
      software TEXT NOT NULL, protocol_sha TEXT NOT NULL, summary TEXT, mode TEXT, eligible_matured INTEGER, evaluated_now INTEGER);
    CREATE TABLE de_tasks(task TEXT PRIMARY KEY, last_started_ms INTEGER, last_finished_ms INTEGER, last_status TEXT, detail TEXT, last_success_ms INTEGER, completed_runs INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE de_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE de_incidents(incident_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, kind TEXT NOT NULL, ref TEXT, detail TEXT, klass TEXT NOT NULL DEFAULT 'INFRASTRUCTURE', UNIQUE(kind, ref, detail));
    CREATE TABLE de_protocols(version TEXT PRIMARY KEY, sha256 TEXT NOT NULL, body TEXT NOT NULL, frozen_ms INTEGER NOT NULL);
    CREATE TABLE de_source_health(source TEXT PRIMARY KEY, at_ms INTEGER NOT NULL, status TEXT NOT NULL, latest_source_ms INTEGER, detail TEXT);

    CREATE TABLE decision_reviews(review_id TEXT PRIMARY KEY, source_engine TEXT NOT NULL CHECK(source_engine IN ('FUSION','CENTRAL')), portfolio_id TEXT NOT NULL, source_decision_id TEXT NOT NULL,
      policy_id TEXT, asset TEXT NOT NULL, slot INTEGER NOT NULL, target_ms INTEGER NOT NULL, decided_ms INTEGER, source_registered_ms INTEGER, first_seen_ms INTEGER NOT NULL,
      provenance TEXT NOT NULL, action TEXT NOT NULL CHECK(action IN ('TRADE','NO_TRADE')), side INTEGER CHECK(side IS NULL OR side IN (-1,1)),
      leverage INTEGER NOT NULL CHECK(leverage BETWEEN 0 AND 20), margin_usd REAL, risk_budget_usd REAL, p_fused REAL, uncertainty REAL, regime TEXT, first_reason TEXT,
      times TEXT NOT NULL, refs TEXT NOT NULL, source_digest TEXT NOT NULL, UNIQUE(source_engine, portfolio_id, source_decision_id));
    CREATE INDEX ix_rev_target ON decision_reviews(target_ms, source_engine);
    CREATE TABLE review_status(review_id TEXT PRIMARY KEY REFERENCES decision_reviews, status TEXT NOT NULL, reason TEXT, attempts INTEGER NOT NULL DEFAULT 0, last_attempt_ms INTEGER,
      updated_ms INTEGER NOT NULL, matured_ms INTEGER NOT NULL, rev INTEGER NOT NULL DEFAULT 0);
    CREATE INDEX ix_status ON review_status(status, matured_ms);
    CREATE TABLE abstention_conditions(review_id TEXT NOT NULL REFERENCES decision_reviews, condition TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('FIRST_STOP','ADDITIONAL')),
      blocking INTEGER NOT NULL CHECK(blocking IN (0,1)), detail TEXT, PRIMARY KEY(review_id, condition));
    CREATE TABLE decision_evaluations(review_id TEXT NOT NULL REFERENCES decision_reviews, rev INTEGER NOT NULL, evaluated_ms INTEGER NOT NULL, financial_outcome TEXT NOT NULL,
      alt_outcome TEXT, realized_net_usd REAL, alt_name TEXT, alt_net_usd REAL, alt_margin_usd REAL, alt_evidence TEXT, alt_mae_usd REAL, hindsight_cell TEXT, hindsight_net_usd REAL,
      quality TEXT NOT NULL, learning_disposition TEXT NOT NULL, root_causes TEXT NOT NULL, supporting TEXT NOT NULL, limitations TEXT NOT NULL, evidence_provenance TEXT NOT NULL,
      PRIMARY KEY(review_id, rev));
    CREATE TABLE outcome_links(review_id TEXT NOT NULL REFERENCES decision_reviews, rev INTEGER NOT NULL, alt_name TEXT NOT NULL, opportunity_id TEXT, scenario_id TEXT, protocol_version TEXT,
      evidence_class TEXT, net_pnl_usd REAL, status TEXT NOT NULL, reason TEXT, PRIMARY KEY(review_id, rev, alt_name));

    CREATE TABLE patterns(pattern_id TEXT PRIMARY KEY, kind TEXT NOT NULL, engine TEXT NOT NULL, asset TEXT, context TEXT, policy_version TEXT, key TEXT NOT NULL, state TEXT NOT NULL,
      occurrence_count INTEGER NOT NULL, independent_count INTEGER NOT NULL, impact_usd REAL, risk_impact TEXT, conclusion TEXT NOT NULL, evidence_class TEXT, first_ms INTEGER NOT NULL,
      last_ms INTEGER NOT NULL, proposed_correction TEXT, experiment_id TEXT, validation_status TEXT, resolution TEXT, body TEXT, UNIQUE(kind, key));
    CREATE TABLE pattern_events(event_id INTEGER PRIMARY KEY, pattern_id TEXT NOT NULL REFERENCES patterns, at_ms INTEGER NOT NULL, state TEXT NOT NULL, occurrence_count INTEGER NOT NULL,
      independent_count INTEGER NOT NULL, impact_usd REAL, conclusion TEXT NOT NULL, note TEXT);
    CREATE TABLE pattern_members(pattern_id TEXT NOT NULL REFERENCES patterns, review_id TEXT NOT NULL REFERENCES decision_reviews, PRIMARY KEY(pattern_id, review_id));
    CREATE TABLE research_questions(question_id TEXT PRIMARY KEY, pattern_id TEXT NOT NULL REFERENCES patterns, created_ms INTEGER NOT NULL, status TEXT NOT NULL, evidence_digest TEXT NOT NULL,
      independent_at_creation INTEGER NOT NULL, closed_ms INTEGER, body TEXT NOT NULL);
    CREATE TABLE correction_proposals(proposal_id TEXT PRIMARY KEY, question_id TEXT NOT NULL REFERENCES research_questions, target_engine TEXT NOT NULL, family TEXT NOT NULL, changes TEXT NOT NULL,
      within_bounds INTEGER NOT NULL, created_ms INTEGER NOT NULL, status TEXT NOT NULL, experiment_id TEXT, body TEXT NOT NULL);
    CREATE TABLE improvement_events(event_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, engine TEXT NOT NULL, subject_kind TEXT NOT NULL, subject_id TEXT NOT NULL, event TEXT NOT NULL,
      provenance TEXT NOT NULL, detail TEXT, source_ref TEXT NOT NULL, UNIQUE(source_ref, event));
    CREATE TABLE threshold_results(candidate TEXT PRIMARY KEY, computed_ms INTEGER NOT NULL, min_edge REAL NOT NULL, cost_scale REAL NOT NULL, research_only INTEGER NOT NULL, body TEXT NOT NULL);
    CREATE TABLE evaluation_coverage(at_ms INTEGER NOT NULL, engine TEXT NOT NULL, body_digest TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(at_ms, engine));
    """


def m002():
    """Correction integration (additive): the proposal lifecycle, explicit lineage links, competing root-cause analyses and improvement classifications. All append-only."""
    return """
    CREATE TABLE proposal_events(event_id INTEGER PRIMARY KEY, proposal_id TEXT NOT NULL REFERENCES correction_proposals, state TEXT NOT NULL, at_ms INTEGER NOT NULL, reason TEXT,
      source_ref TEXT NOT NULL, UNIQUE(proposal_id, state));
    CREATE TABLE lineage_links(link_id INTEGER PRIMARY KEY, proposal_id TEXT NOT NULL REFERENCES correction_proposals, stage TEXT NOT NULL, ref_kind TEXT NOT NULL, ref_id TEXT NOT NULL,
      basis TEXT NOT NULL CHECK(basis IN ('EXPLICIT','INFERRED_ASSOCIATION')), source_ref TEXT NOT NULL, at_ms INTEGER NOT NULL, body TEXT, UNIQUE(proposal_id, stage, ref_kind, ref_id, basis));
    CREATE TABLE root_cause_analyses(analysis_id INTEGER PRIMARY KEY, question_id TEXT NOT NULL REFERENCES research_questions, evidence_digest TEXT NOT NULL, at_ms INTEGER NOT NULL, body TEXT NOT NULL,
      UNIQUE(question_id, evidence_digest));
    CREATE TABLE improvement_classifications(class_id INTEGER PRIMARY KEY, subject_kind TEXT NOT NULL, subject_id TEXT NOT NULL, classification TEXT NOT NULL, at_ms INTEGER NOT NULL,
      basis TEXT NOT NULL, body TEXT, UNIQUE(subject_kind, subject_id, classification));
    """


def m003():
    """Research-question outcomes (additive). A question is closed only by an explicit, append-only resolution that names the proposals it rests on and the next action; the question and
    proposal rows keep only a derived, current status so that every representation agrees."""
    return """
    CREATE TABLE question_resolutions(resolution_id INTEGER PRIMARY KEY, question_id TEXT NOT NULL REFERENCES research_questions, at_ms INTEGER NOT NULL, disposition TEXT NOT NULL,
      next_action TEXT NOT NULL, detail TEXT, source_refs TEXT NOT NULL, UNIQUE(question_id, disposition));
    """


IMMUTABLE_V3 = ("question_resolutions",)


def m004():
    """Generic discovery (additive, append-only): one row per scan of an unchanged population, the groups that survived the family-wise control, and every later sighting of the same group."""
    return """
    CREATE TABLE discovery_runs(run_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, scan TEXT NOT NULL, population_digest TEXT NOT NULL, n INTEGER NOT NULL, tested_cells INTEGER NOT NULL,
      null_threshold REAL, permutations INTEGER NOT NULL, status TEXT NOT NULL, policy TEXT NOT NULL, UNIQUE(scan, population_digest));
    CREATE TABLE discoveries(discovery_id TEXT PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES discovery_runs, scan TEXT NOT NULL, key TEXT NOT NULL, dims TEXT NOT NULL, n INTEGER NOT NULL,
      effect REAL NOT NULL, z REAL NOT NULL, fwer_p REAL NOT NULL, evidence_class TEXT NOT NULL, first_ms INTEGER NOT NULL, body TEXT NOT NULL, UNIQUE(scan, key));
    CREATE TABLE discovery_sightings(sighting_id INTEGER PRIMARY KEY, discovery_id TEXT NOT NULL REFERENCES discoveries, run_id INTEGER NOT NULL REFERENCES discovery_runs, at_ms INTEGER NOT NULL,
      n INTEGER NOT NULL, effect REAL NOT NULL, z REAL NOT NULL, UNIQUE(discovery_id, run_id));
    """


IMMUTABLE_V4 = ("discovery_runs", "discoveries", "discovery_sightings")
MIGRATIONS = {1: m001, 2: m002, 3: m003, 4: m004}
TABLES_OF = {1: IMMUTABLE, 2: IMMUTABLE_V2, 3: IMMUTABLE_V3, 4: IMMUTABLE_V4}


def open_db(path, readonly=False):
    path = Path(path)
    if readonly:
        db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=1.0, isolation_level=None)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(str(path), timeout=5.0, isolation_level=None)
        db.execute("PRAGMA journal_mode=WAL")
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def _pending_guard(db, applied, target):
    """Always-on protection at the migration boundary: an EXISTING database that still needs migrations is never upgraded by an engine start, a direct call or a maintenance command.
    Only the coordinated migration (deploy/migration_orchestrator.py) authorises it, through a short-lived session file it writes while holding the writer locks. The file is bound to this
    database's resolved path, the version it is at, the version it must reach, the release revision and an expiry, and the coordinator deletes it when the step ends (success or failure).
    A new, empty database may always be initialised. Read-only consumers never reach migrate()."""
    import json
    import os
    import time
    if not applied or max(applied) >= target:
        return
    token, path = os.environ.get("JEV_MIGRATION_SESSION", ""), os.environ.get("JEV_MIGRATION_SESSION_FILE", "")
    try:
        mine = next((os.path.realpath(r[2]) for r in db.execute("PRAGMA database_list") if r[1] == "main"), "")
        s = json.load(open(path, encoding="utf-8"))
        ok = (bool(token) and s.get("token") == token and s.get("db") == mine and s.get("from_version") == max(applied)
              and s.get("target") == target and bool(s.get("revision")) and float(s.get("expires", 0)) > time.time())
    except (OSError, ValueError, TypeError):
        ok = False
    if not ok:
        msg = "MAINTENANCE_REQUIRED pending database migration (at %s, this release needs %s): not upgrading; run the coordinated migration" % (max(applied), target)
        try:
            marker = os.path.realpath(db.execute("PRAGMA database_list").fetchone()[2]) + ".maintenance-required"
            if not os.path.exists(marker) or time.time() - os.path.getmtime(marker) > 3600:
                with open(marker, "w", encoding="utf-8") as f:
                    f.write(msg + "\n")
        except (OSError, TypeError, IndexError):
            pass
        raise RuntimeError(msg)


def migrate(db, now_ms):
    have = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='schema_migrations'")}
    done = {r[0] for r in db.execute("SELECT version FROM schema_migrations")} if have else set()
    _pending_guard(db, done, max(MIGRATIONS))
    for v, fn in sorted(MIGRATIONS.items()):
        if v in done:
            continue
        db.executescript("BEGIN;" + fn() + f"INSERT INTO schema_migrations VALUES({v},{int(now_ms)});" + _triggers(TABLES_OF[v]) + "COMMIT;")
    return db


def _triggers(tables=None):
    out = []
    for t in (IMMUTABLE if tables is None else tables):
        out.append(f"CREATE TRIGGER {t}_no_update BEFORE UPDATE ON {t} BEGIN SELECT RAISE(ABORT,'{t} is append-only'); END;")
        out.append(f"CREATE TRIGGER {t}_no_delete BEFORE DELETE ON {t} BEGIN SELECT RAISE(ABORT,'{t} is append-only'); END;")
    return "".join(out)


@contextmanager
def tx(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield db
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise


def incident(db, now, kind, ref, detail, klass="INFRASTRUCTURE"):
    db.execute("INSERT OR IGNORE INTO de_incidents(at_ms,kind,ref,detail,klass) VALUES(?,?,?,?,?)", (int(now), kind, str(ref), str(detail)[:500], klass))


@contextmanager
def read_only(path):
    """Another engine's database, strictly read-only. A WAL database whose directory is not writable cannot always be opened `mode=ro`; in that case a bounded private copy is
    read instead (never the original) so evidence stays available. A missing file raises sqlite3.OperationalError for the caller to record as an unavailable source."""
    p = Path(path)
    if not p.exists():
        raise sqlite3.OperationalError(f"{p.name} does not exist")
    opened = False
    try:
        db = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True, timeout=1.0, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        opened = True
    except sqlite3.OperationalError:
        pass
    if opened:                       # an error raised by the caller's own query must propagate, never trigger the copy fallback and a second yield
        try:
            yield db
        finally:
            db.close()
        return
    if p.stat().st_size > 512 * 1024 * 1024:
        raise sqlite3.OperationalError("source database too large to copy")
    d = Path(tempfile.mkdtemp(prefix="de-ro-", dir=SCRATCH))
    try:
        for suffix in ("", "-wal", "-shm"):
            s = Path(str(p) + suffix)
            if s.exists():
                shutil.copy2(s, d / (p.name + suffix))
        db = sqlite3.connect(str(d / p.name), timeout=1.0, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            yield db
        finally:
            db.close()
    finally:
        shutil.rmtree(d, ignore_errors=True)
