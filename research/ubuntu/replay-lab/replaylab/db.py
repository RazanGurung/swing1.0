"""The replay engine's own database (WAL, versioned migration, immutability triggers).

It holds references and findings, never market data: manifests name immutable observations by source, range and content digest; coverage reports, experiments, checkpoints,
decisions, outcomes, parity findings, holdout exposure and incidents are append-only. A row is never updated or deleted; a correction is a new row. Nothing in the production
stores is written."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

IMMUTABLE = ("rp_protocols", "rp_manifests", "rp_coverage_runs", "rp_coverage", "rp_experiments", "rp_experiment_events", "rp_checkpoints", "rp_decisions", "rp_outcomes",
             "rp_incidents", "rp_parity_runs", "rp_parity_findings", "rp_parity_gates", "rp_holdout_access", "rp_findings", "rp_inbox_events", "rp_task_log")


def m001():
    return """
    CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL);
    CREATE TABLE rp_meta(k TEXT PRIMARY KEY, v TEXT NOT NULL);
    CREATE TABLE rp_protocols(sha TEXT PRIMARY KEY, name TEXT NOT NULL, body TEXT NOT NULL, at_ms INTEGER NOT NULL);
    CREATE TABLE rp_manifests(manifest_id TEXT PRIMARY KEY, kind TEXT NOT NULL, source TEXT NOT NULL, asset TEXT, interval TEXT, first_ms INTEGER, last_ms INTEGER, n INTEGER NOT NULL,
      content_digest TEXT NOT NULL, body TEXT NOT NULL, created_ms INTEGER NOT NULL);
    CREATE TABLE rp_coverage_runs(run_id TEXT PRIMARY KEY, as_of_ms INTEGER NOT NULL, created_ms INTEGER NOT NULL, digest TEXT NOT NULL, summary TEXT NOT NULL);
    CREATE TABLE rp_coverage(run_id TEXT NOT NULL REFERENCES rp_coverage_runs, source TEXT NOT NULL, asset TEXT NOT NULL, interval TEXT NOT NULL, first_ms INTEGER, last_ms INTEGER,
      expected INTEGER NOT NULL, actual INTEGER NOT NULL, missing INTEGER NOT NULL, duplicates INTEGER NOT NULL, conflicts INTEGER NOT NULL, late INTEGER NOT NULL, invalid INTEGER NOT NULL,
      recoverable_gaps INTEGER NOT NULL, unrecoverable_gaps INTEGER NOT NULL, fidelity TEXT NOT NULL, uses TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(run_id, source, asset, interval));
    CREATE TABLE rp_experiments(experiment_id TEXT PRIMARY KEY, parent_id TEXT, kind TEXT NOT NULL, hypothesis_id TEXT, correction_id TEXT, source_model_version TEXT, candidate_model_version TEXT,
      code_commit TEXT, config_digest TEXT NOT NULL, manifest_ids TEXT NOT NULL, training_start_ms INTEGER, training_end_ms INTEGER, development_start_ms INTEGER, development_end_ms INTEGER,
      evaluation_start_ms INTEGER, evaluation_end_ms INTEGER, holdout_start_ms INTEGER, holdout_end_ms INTEGER, random_seed INTEGER NOT NULL, evidence_class TEXT NOT NULL,
      protocol_sha TEXT NOT NULL, created_ms INTEGER NOT NULL, body TEXT NOT NULL);
    CREATE TABLE rp_experiment_events(experiment_id TEXT NOT NULL REFERENCES rp_experiments, seq INTEGER NOT NULL, at_ms INTEGER NOT NULL, state TEXT NOT NULL, detail TEXT,
      PRIMARY KEY(experiment_id, seq));
    CREATE TABLE rp_checkpoints(checkpoint_id TEXT PRIMARY KEY, experiment_id TEXT NOT NULL REFERENCES rp_experiments, virtual_ms INTEGER NOT NULL, seq INTEGER NOT NULL,
      state_digest TEXT NOT NULL, state TEXT NOT NULL, created_ms INTEGER NOT NULL);
    CREATE TABLE rp_decisions(experiment_id TEXT NOT NULL REFERENCES rp_experiments, portfolio_id TEXT NOT NULL, decision_id TEXT NOT NULL, asset TEXT NOT NULL, slot INTEGER NOT NULL,
      decision_time_ms INTEGER NOT NULL, market_event_time_ms INTEGER NOT NULL, source_available_time_ms INTEGER NOT NULL, decision_cutoff_ms INTEGER NOT NULL, training_cutoff_ms INTEGER,
      outcome_maturity_ms INTEGER NOT NULL, model_version TEXT NOT NULL, input_manifest_id TEXT, action TEXT NOT NULL, side INTEGER, leverage INTEGER NOT NULL CHECK(leverage BETWEEN 0 AND 20),
      margin_usd REAL, evidence_level TEXT NOT NULL, no_trade_reason TEXT, body TEXT NOT NULL, PRIMARY KEY(experiment_id, portfolio_id, decision_id));
    CREATE TABLE rp_outcomes(experiment_id TEXT NOT NULL, portfolio_id TEXT NOT NULL, decision_id TEXT NOT NULL, at_ms INTEGER NOT NULL, outcome_class TEXT NOT NULL, evidence_level TEXT NOT NULL,
      pnl_confirmed REAL, pnl_conservative REAL, pnl_optimistic REAL, financial_outcome TEXT NOT NULL, decision_quality TEXT NOT NULL, flags TEXT, body TEXT NOT NULL,
      PRIMARY KEY(experiment_id, portfolio_id, decision_id), FOREIGN KEY(experiment_id, portfolio_id, decision_id) REFERENCES rp_decisions);
    CREATE TABLE rp_incidents(incident_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, experiment_id TEXT, kind TEXT NOT NULL, ref TEXT, detail TEXT, invalidates INTEGER NOT NULL DEFAULT 0 CHECK(invalidates IN (0,1)));
    CREATE TABLE rp_parity_runs(parity_run_id TEXT PRIMARY KEY, mode TEXT NOT NULL CHECK(mode IN ('A_MARKET_DATA','B_RECORDED_INPUT','C_SOURCE_REPLAY')), as_of_ms INTEGER NOT NULL, created_ms INTEGER NOT NULL,
      protocol_sha TEXT NOT NULL, code_commit TEXT, summary TEXT NOT NULL);
    CREATE TABLE rp_parity_findings(parity_run_id TEXT NOT NULL REFERENCES rp_parity_runs, finding_id TEXT NOT NULL, stage TEXT NOT NULL, classification TEXT NOT NULL, subject TEXT NOT NULL,
      expected TEXT, observed TEXT, abs_diff REAL, rel_diff REAL, source_refs TEXT, earliest_divergent_stage TEXT, affected_model TEXT, affected_decision TEXT, portfolio_impact_usd REAL,
      suspected_cause TEXT, evidence TEXT, PRIMARY KEY(parity_run_id, finding_id));
    CREATE TABLE rp_parity_gates(parity_run_id TEXT NOT NULL REFERENCES rp_parity_runs, gate TEXT NOT NULL, status TEXT NOT NULL, reasons TEXT NOT NULL, comparable INTEGER NOT NULL, quarantined INTEGER NOT NULL,
      PRIMARY KEY(parity_run_id, gate));
    CREATE TABLE rp_holdout_access(access_id INTEGER PRIMARY KEY, experiment_id TEXT NOT NULL, period_start_ms INTEGER NOT NULL, period_end_ms INTEGER NOT NULL, purpose TEXT NOT NULL, at_ms INTEGER NOT NULL);
    CREATE TABLE rp_findings(finding_id TEXT PRIMARY KEY, experiment_id TEXT NOT NULL, subject TEXT NOT NULL, versus TEXT NOT NULL, classification TEXT NOT NULL, created_ms INTEGER NOT NULL, body TEXT NOT NULL);
    CREATE TABLE rp_inbox_events(finding_id TEXT NOT NULL REFERENCES rp_findings, seq INTEGER NOT NULL, at_ms INTEGER NOT NULL, state TEXT NOT NULL, detail TEXT, PRIMARY KEY(finding_id, seq));
    CREATE TABLE rp_task_log(task_id INTEGER PRIMARY KEY, name TEXT NOT NULL, started_ms INTEGER NOT NULL, finished_ms INTEGER, status TEXT NOT NULL, detail TEXT, resources TEXT);
    CREATE INDEX rp_decisions_time ON rp_decisions(experiment_id, decision_time_ms);
    CREATE INDEX rp_outcomes_class ON rp_outcomes(experiment_id, outcome_class);
    CREATE INDEX rp_incidents_exp ON rp_incidents(experiment_id, kind);
    """


MIGRATIONS = {1: m001}


def open_db(path, readonly=False):
    path = Path(path)
    if readonly:
        db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=1.0, isolation_level=None)
        db.execute("PRAGMA query_only=ON")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(str(path), timeout=5.0, isolation_level=None)
        db.execute("PRAGMA journal_mode=WAL")
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def _triggers(tables):
    out = []
    for t in tables:
        out.append(f"CREATE TRIGGER {t}_no_update BEFORE UPDATE ON {t} BEGIN SELECT RAISE(ABORT,'{t} is append-only'); END;")
        out.append(f"CREATE TRIGGER {t}_no_delete BEFORE DELETE ON {t} BEGIN SELECT RAISE(ABORT,'{t} is append-only'); END;")
    return "".join(out)


def migrate(db, now_ms):
    have = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='schema_migrations'")}
    done = {r[0] for r in db.execute("SELECT version FROM schema_migrations")} if have else set()
    for v, fn in sorted(MIGRATIONS.items()):
        if v in done:
            continue
        db.executescript("BEGIN;" + fn() + f"INSERT INTO schema_migrations VALUES({v},{int(now_ms)});" + _triggers(IMMUTABLE) + "COMMIT;")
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


def meta(db, key, default=None):
    r = db.execute("SELECT v FROM rp_meta WHERE k=?", (key,)).fetchone()
    return default if r is None else r[0]


def set_meta(db, key, value):
    db.execute("INSERT INTO rp_meta VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (key, str(value)))


def incident(db, now, kind, ref=None, detail="", experiment_id=None, invalidates=False):
    db.execute("INSERT INTO rp_incidents(at_ms,experiment_id,kind,ref,detail,invalidates) VALUES(?,?,?,?,?,?)", (int(now), experiment_id, kind, None if ref is None else str(ref), str(detail)[:500], int(bool(invalidates))))
