"""The controller's own database: append-only, versioned, nothing but references, decisions and receipts (never market data, never a copy of a source ledger)."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

IMMUTABLE = ("pm_protocols", "pm_mode_log", "pm_findings", "pm_finding_status", "pm_opportunities", "pm_finding_opps", "pm_evidence", "pm_candidates", "pm_transitions", "pm_bundles",
             "pm_requests", "pm_receipts", "pm_checks", "pm_failures", "pm_interventions", "pm_verdicts", "pm_incidents", "pm_runs")


def m001():
    return """
    CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL);
    CREATE TABLE pm_meta(k TEXT PRIMARY KEY, v TEXT NOT NULL);
    CREATE TABLE pm_protocols(sha TEXT PRIMARY KEY, name TEXT NOT NULL, body TEXT NOT NULL, at_ms INTEGER NOT NULL);
    CREATE TABLE pm_mode_log(mode_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, mode TEXT NOT NULL, actor TEXT NOT NULL, reason TEXT);
    CREATE TABLE pm_findings(finding_id TEXT PRIMARY KEY, producer TEXT NOT NULL, origin_engine TEXT NOT NULL, origin_version TEXT, origin_policy TEXT, source_database TEXT NOT NULL,
      source_record TEXT NOT NULL, source_digest TEXT NOT NULL, source_protocol TEXT, candidate_ref TEXT, hypothesis_id TEXT, correction_id TEXT, parent_ref TEXT, asset TEXT, regime TEXT,
      decision_cutoff INTEGER, training_cutoff INTEGER, outcome_maturity INTEGER, evidence_class TEXT NOT NULL, independent_count INTEGER NOT NULL, evaluation_period TEXT,
      evaluation_result TEXT, limitations TEXT NOT NULL, category TEXT, body TEXT NOT NULL, first_seen_ms INTEGER NOT NULL, UNIQUE(producer, source_record, source_digest));
    CREATE TABLE pm_finding_status(event_id INTEGER PRIMARY KEY, finding_id TEXT NOT NULL REFERENCES pm_findings, status TEXT NOT NULL, reason TEXT, at_ms INTEGER NOT NULL, UNIQUE(finding_id, status));
    CREATE TABLE pm_opportunities(opportunity_id TEXT PRIMARY KEY, asset TEXT NOT NULL, decision_cutoff INTEGER, first_seen_ms INTEGER NOT NULL);
    CREATE TABLE pm_finding_opps(finding_id TEXT NOT NULL REFERENCES pm_findings, opportunity_id TEXT NOT NULL REFERENCES pm_opportunities, role TEXT NOT NULL CHECK(role IN ('COUNTED','EXCLUDED')),
      scenarios INTEGER NOT NULL, reason TEXT, PRIMARY KEY(finding_id, opportunity_id));
    CREATE TABLE pm_evidence(finding_id TEXT PRIMARY KEY REFERENCES pm_findings, evidence_class TEXT NOT NULL, dimensions TEXT NOT NULL, permitted TEXT NOT NULL, blockers TEXT NOT NULL, at_ms INTEGER NOT NULL);
    CREATE TABLE pm_candidates(candidate_id TEXT PRIMARY KEY, finding_id TEXT REFERENCES pm_findings, category TEXT NOT NULL, destination TEXT NOT NULL, scope TEXT NOT NULL, changes TEXT NOT NULL,
      parent_policy TEXT, fusion_candidate_id TEXT, origin TEXT NOT NULL, family TEXT NOT NULL, parent_candidate TEXT, created_ms INTEGER NOT NULL);
    CREATE TABLE pm_transitions(event_id INTEGER PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES pm_candidates, from_state TEXT, to_state TEXT NOT NULL, at_ms INTEGER NOT NULL, engine TEXT NOT NULL,
      reason TEXT NOT NULL, evidence TEXT, protocol TEXT, blockers TEXT, idem TEXT NOT NULL, UNIQUE(candidate_id, idem));
    CREATE TABLE pm_bundles(bundle_id TEXT PRIMARY KEY, digest TEXT NOT NULL UNIQUE, policy_id TEXT NOT NULL, version INTEGER NOT NULL, parent_version INTEGER, candidate_id TEXT NOT NULL REFERENCES pm_candidates,
      body TEXT NOT NULL, created_ms INTEGER NOT NULL);
    CREATE TABLE pm_requests(event_id INTEGER PRIMARY KEY, request_id TEXT NOT NULL, candidate_id TEXT NOT NULL REFERENCES pm_candidates, kind TEXT NOT NULL, state TEXT NOT NULL, at_ms INTEGER NOT NULL,
      body TEXT, UNIQUE(request_id, state));
    CREATE TABLE pm_receipts(receipt_id INTEGER PRIMARY KEY, request_id TEXT NOT NULL, kind TEXT NOT NULL, verified INTEGER NOT NULL CHECK(verified IN (0,1)), observed TEXT NOT NULL, at_ms INTEGER NOT NULL,
      UNIQUE(request_id, kind));
    CREATE TABLE pm_checks(check_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, subject TEXT NOT NULL, versus TEXT, verdict TEXT NOT NULL, body TEXT NOT NULL, UNIQUE(at_ms, subject, verdict));
    CREATE TABLE pm_failures(failure_id INTEGER PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES pm_candidates, classification TEXT NOT NULL, analysis TEXT NOT NULL, follow_up TEXT NOT NULL,
      follow_up_ref TEXT, at_ms INTEGER NOT NULL, UNIQUE(candidate_id, classification));
    CREATE TABLE pm_interventions(intervention_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, origin TEXT NOT NULL, description TEXT NOT NULL, ref TEXT, UNIQUE(origin, description, ref));
    CREATE TABLE pm_verdicts(verdict_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, scope TEXT NOT NULL, verdict TEXT NOT NULL, body TEXT NOT NULL, UNIQUE(scope, verdict, at_ms));
    CREATE TABLE pm_incidents(incident_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, kind TEXT NOT NULL, ref TEXT, detail TEXT, UNIQUE(kind, ref, detail));
    CREATE TABLE pm_runs(run_id INTEGER PRIMARY KEY, started_ms INTEGER NOT NULL, finished_ms INTEGER, mode TEXT NOT NULL, status TEXT NOT NULL, summary TEXT, error TEXT, software TEXT NOT NULL);
    CREATE INDEX ix_trans_c ON pm_transitions(candidate_id, event_id);
    CREATE INDEX ix_find_status ON pm_finding_status(finding_id, event_id);
    """


MIGRATIONS = {1: m001}


def open_db(path, readonly=False):
    path = Path(path)
    if readonly:
        # Reconciled from the deployed Ubuntu release (20261228T223517Z): a source database that cannot be opened read-only because of a stale journal is read through a
        # bounded in-memory snapshot (<= 32 MiB, no pending journal, unchanged while copied); anything else is an error. The source is never written.
        uri = path.resolve().as_uri() + "?mode=ro"
        db = sqlite3.connect(uri, uri=True, timeout=.3, isolation_level=None)
        try:
            db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        except sqlite3.Error as err:
            db.close()                                       # also releases the handle when the file is not a database (Windows cannot unlink an open file)
            if not (isinstance(err, sqlite3.OperationalError) and "readonly" in str(err)):
                raise

            def clean():
                st = path.stat()
                if st.st_size > 32 * 1024 ** 2:
                    raise sqlite3.OperationalError("snapshot limit")
                for ext in ("-journal", "-wal"):
                    f = Path(str(path) + ext)
                    if f.exists() and f.stat().st_size:
                        raise sqlite3.OperationalError("pending journal")
                return st.st_ino, st.st_size, st.st_ctime_ns
            before = clean()
            src = sqlite3.connect(uri + "&immutable=1", uri=True)
            db = sqlite3.connect(":memory:", isolation_level=None)
            try:
                src.backup(db)
            finally:
                src.close()
            if before != clean():
                raise sqlite3.OperationalError("source changed")
        db.execute("PRAGMA query_only=ON")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(str(path), timeout=5.0, isolation_level=None)
        db.execute("PRAGMA journal_mode=WAL")
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def triggers(tables):
    return "".join(f"CREATE TRIGGER {t}_no_update BEFORE UPDATE ON {t} BEGIN SELECT RAISE(ABORT,'{t} is append-only'); END;"
                   f"CREATE TRIGGER {t}_no_delete BEFORE DELETE ON {t} BEGIN SELECT RAISE(ABORT,'{t} is append-only'); END;" for t in tables)


def migrate(db, now_ms):
    have = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='schema_migrations'")}
    done = {r[0] for r in db.execute("SELECT version FROM schema_migrations")} if have else set()
    for v, fn in sorted(MIGRATIONS.items()):
        if v not in done:
            db.executescript("BEGIN;" + fn() + f"INSERT INTO schema_migrations VALUES({v},{int(now_ms)});" + (triggers(IMMUTABLE) if v == 1 else "") + "COMMIT;")
    return db


@contextmanager
def tx(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield db
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise


def meta(db, k, default=None):
    r = db.execute("SELECT v FROM pm_meta WHERE k=?", (k,)).fetchone()
    return r[0] if r else default


def set_meta(db, k, v):
    db.execute("INSERT INTO pm_meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))
