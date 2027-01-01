"""The engine's own database (WAL, versioned migrations, immutability triggers) and safe read-only access to protected sources.
Only references and derived evidence are stored; the Central ledger is never copied wholesale or written."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from configuration import dump


def m001():
    sql = """
    CREATE TABLE engine_runs(
      run_id INTEGER PRIMARY KEY, started_ms INTEGER NOT NULL, finished_ms INTEGER, status TEXT NOT NULL, error TEXT,
      trigger_source TEXT NOT NULL DEFAULT 'timer', software TEXT NOT NULL, protocol_sha TEXT NOT NULL, summary TEXT);
    CREATE TABLE task_state(task TEXT PRIMARY KEY, last_started_ms INTEGER, last_finished_ms INTEGER, last_status TEXT, detail TEXT);
    CREATE TABLE protocols(version TEXT PRIMARY KEY, sha256 TEXT NOT NULL, body TEXT NOT NULL, frozen_ms INTEGER NOT NULL);
    CREATE TABLE source_health(source TEXT PRIMARY KEY, at_ms INTEGER NOT NULL, status TEXT NOT NULL, latest_source_ms INTEGER, detail TEXT);
    CREATE TABLE observations(
      asset TEXT NOT NULL, slot INTEGER NOT NULL, at_ms INTEGER NOT NULL, inputs TEXT NOT NULL, inputs_digest TEXT NOT NULL,
      central_p REAL NOT NULL, central_decision TEXT NOT NULL, central_weights TEXT NOT NULL, central_samples TEXT NOT NULL,
      ingested_ms INTEGER NOT NULL, y INTEGER, scored_ms INTEGER, PRIMARY KEY(asset, slot));
    CREATE INDEX ix_obs_scored ON observations(asset, scored_ms);
    CREATE TABLE weighting_policies(
      policy_id TEXT PRIMARY KEY, kind TEXT NOT NULL, config TEXT NOT NULL, config_hash TEXT NOT NULL UNIQUE, parent TEXT,
      hypothesis_id TEXT, created_ms INTEGER NOT NULL, role TEXT NOT NULL, provenance TEXT NOT NULL DEFAULT 'AUTONOMOUS');
    CREATE TABLE research_hypotheses(
      hypothesis_id TEXT PRIMARY KEY, policy_id TEXT NOT NULL, question TEXT NOT NULL, primary_metric TEXT NOT NULL,
      secondary_metrics TEXT NOT NULL, criteria TEXT NOT NULL, criteria_digest TEXT NOT NULL, required_blocks INTEGER NOT NULL,
      protocol TEXT NOT NULL, created_ms INTEGER NOT NULL);
    CREATE TABLE shadow_decisions(
      policy_id TEXT NOT NULL REFERENCES weighting_policies, asset TEXT NOT NULL, slot INTEGER NOT NULL, registered_ms INTEGER NOT NULL,
      evidence_cutoff_ms INTEGER NOT NULL, weights TEXT NOT NULL, explanation TEXT NOT NULL, eligible TEXT NOT NULL, excluded TEXT NOT NULL,
      p_original REAL, p_combined REAL, p_calibrated TEXT, family_p TEXT, disagreement REAL, disagreement_class TEXT,
      effective_models REAL, concentration REAL, action TEXT NOT NULL, abstain_reason TEXT, fallback TEXT, mode TEXT NOT NULL DEFAULT 'SHADOW_ONLY',
      PRIMARY KEY(policy_id, asset, slot), FOREIGN KEY(asset, slot) REFERENCES observations(asset, slot));
    CREATE INDEX ix_shadow_slot ON shadow_decisions(asset, slot);
    CREATE TABLE missed_opportunities(asset TEXT NOT NULL, slot INTEGER NOT NULL, policy_id TEXT NOT NULL, reason TEXT NOT NULL,
      recorded_ms INTEGER NOT NULL, PRIMARY KEY(asset, slot, policy_id));
    CREATE TABLE reliability(
      asset TEXT NOT NULL, member TEXT NOT NULL, version INTEGER NOT NULL, window TEXT NOT NULL, computed_ms INTEGER NOT NULL,
      body TEXT NOT NULL, PRIMARY KEY(asset, member, version, window, computed_ms));
    CREATE TABLE correlations(asset TEXT NOT NULL, computed_ms INTEGER NOT NULL, body TEXT NOT NULL, PRIMARY KEY(asset, computed_ms));
    CREATE TABLE deterioration(asset TEXT NOT NULL, member TEXT NOT NULL, computed_ms INTEGER NOT NULL, state TEXT NOT NULL, detail TEXT NOT NULL,
      PRIMARY KEY(asset, member, computed_ms));
    CREATE TABLE backtests(
      policy_id TEXT NOT NULL REFERENCES weighting_policies, asset TEXT NOT NULL, period TEXT NOT NULL, computed_ms INTEGER NOT NULL,
      result TEXT NOT NULL, provenance TEXT NOT NULL DEFAULT 'HISTORICAL_RECONSTRUCTION', PRIMARY KEY(policy_id, asset, period, computed_ms));
    CREATE TABLE statistical_reviews(
      review_id TEXT PRIMARY KEY, policy_id TEXT NOT NULL REFERENCES weighting_policies, protocol TEXT NOT NULL, window_start_ms INTEGER NOT NULL,
      window_end_ms INTEGER NOT NULL, family_size INTEGER NOT NULL, body TEXT NOT NULL, verdict TEXT NOT NULL, reviewed_ms INTEGER NOT NULL,
      UNIQUE(policy_id, window_start_ms));
    CREATE TABLE policy_status(policy_id TEXT PRIMARY KEY REFERENCES weighting_policies, verdict TEXT NOT NULL, reason TEXT NOT NULL,
      updated_ms INTEGER NOT NULL, shadow_start_ms INTEGER);
    CREATE TABLE promotion_decisions(
      decision_id INTEGER PRIMARY KEY, policy_id TEXT NOT NULL REFERENCES weighting_policies, level INTEGER NOT NULL CHECK(level IN (1,2,3)),
      decision TEXT NOT NULL, reason TEXT NOT NULL, evidence_ref TEXT, decided_ms INTEGER NOT NULL,
      production_activation INTEGER NOT NULL DEFAULT 0 CHECK(production_activation = 0), UNIQUE(policy_id, level));
    CREATE TABLE champion_history(id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, policy_id TEXT NOT NULL, level INTEGER NOT NULL, reason TEXT NOT NULL);
    CREATE TABLE research_memory(
      memory_id TEXT PRIMARY KEY, kind TEXT NOT NULL, asset TEXT, finding TEXT NOT NULL, config_hash TEXT, outcome TEXT NOT NULL,
      evidence_n INTEGER NOT NULL, conclusion TEXT NOT NULL, status TEXT NOT NULL, policy_id TEXT, created_ms INTEGER NOT NULL,
      reconsidered_reason TEXT, reconsidered_ms INTEGER, UNIQUE(policy_id, finding));
    CREATE INDEX ix_mem_cfg ON research_memory(config_hash);
    CREATE TABLE integration_exports(
      export_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, policy_id TEXT NOT NULL, asset TEXT NOT NULL, slot INTEGER NOT NULL, body TEXT NOT NULL,
      expires_ms INTEGER NOT NULL, production_activation INTEGER NOT NULL DEFAULT 0 CHECK(production_activation = 0));
    CREATE TABLE resource_usage(usage_id INTEGER PRIMARY KEY, run_id INTEGER, at_ms INTEGER NOT NULL, cpu_s REAL, rss_mb REAL, loadavg REAL,
      free_disk_mb REAL, free_mem_mb REAL, db_mb REAL, decision TEXT);
    CREATE TABLE incidents(incident_id INTEGER PRIMARY KEY, kind TEXT NOT NULL, ref TEXT, detail TEXT NOT NULL, first_ms INTEGER NOT NULL,
      last_ms INTEGER NOT NULL, count INTEGER NOT NULL DEFAULT 1, resolved_ms INTEGER, UNIQUE(kind, ref, detail));
    CREATE TABLE audit_events(event_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, kind TEXT NOT NULL, ref TEXT, detail TEXT,
      provenance TEXT NOT NULL DEFAULT 'AUTONOMOUS');
    CREATE INDEX ix_audit_at ON audit_events(at_ms);
    CREATE TABLE manual_actions(action_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, ref TEXT, detail TEXT NOT NULL,
      provenance TEXT NOT NULL CHECK(provenance IN ('MANUAL','MANUALLY_ASSISTED')));
    """
    t = []
    for table in ("shadow_decisions", "missed_opportunities", "reliability", "correlations", "deterioration", "backtests", "statistical_reviews",
                  "weighting_policies", "research_hypotheses", "protocols", "audit_events", "champion_history", "integration_exports"):
        for op in ("UPDATE", "DELETE"):
            t.append(f"CREATE TRIGGER {table}_no_{op.lower()} BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT, '{table} is immutable'); END;")
    # An observation is a frozen copy of what Central recorded: only the outcome may be added, exactly once.
    t.append("CREATE TRIGGER obs_frozen BEFORE UPDATE ON observations WHEN OLD.inputs IS NOT NEW.inputs OR OLD.inputs_digest IS NOT NEW.inputs_digest "
             "OR OLD.central_p IS NOT NEW.central_p OR OLD.at_ms IS NOT NEW.at_ms OR OLD.central_weights IS NOT NEW.central_weights "
             "OR (OLD.y IS NOT NULL AND (OLD.y IS NOT NEW.y OR OLD.scored_ms IS NOT NEW.scored_ms)) "
             "BEGIN SELECT RAISE(ABORT, 'observation is frozen; an outcome can be recorded once'); END;")
    t.append("CREATE TRIGGER obs_no_delete BEFORE DELETE ON observations BEGIN SELECT RAISE(ABORT, 'observations are never deleted'); END;")
    t.append("CREATE TRIGGER policy_verdict_final BEFORE UPDATE OF verdict ON policy_status WHEN OLD.verdict IN "
             "('NO_MEASURABLE_IMPROVEMENT','DEGRADED','RESEARCH_REJECTED','RESEARCH_ACCEPTED','INTEGRITY_FAILURE') AND NEW.verdict IS NOT OLD.verdict "
             "BEGIN SELECT RAISE(ABORT, 'terminal verdict cannot change'); END;")
    return sql + "\n".join(t)


def m002():
    """Extensions: frozen regime labels per observation, frozen external context, and counterfactual net paper results."""
    sql = """
    ALTER TABLE engine_runs ADD COLUMN mode TEXT;
    CREATE TABLE observation_regimes(
      asset TEXT NOT NULL, slot INTEGER NOT NULL, regime TEXT NOT NULL, taxonomy TEXT NOT NULL, label_start_ms INTEGER NOT NULL,
      label_available_ms INTEGER NOT NULL, recorded_ms INTEGER NOT NULL, provenance TEXT NOT NULL CHECK(provenance IN ('PROSPECTIVE','HISTORICAL_BACKFILL')),
      PRIMARY KEY(asset, slot), FOREIGN KEY(asset, slot) REFERENCES observations(asset, slot));
    CREATE TABLE external_context(
      kind TEXT NOT NULL, ref TEXT NOT NULL, recorded_ms INTEGER NOT NULL, schema_version INTEGER NOT NULL, body TEXT NOT NULL,
      PRIMARY KEY(kind, ref, recorded_ms));
    CREATE TABLE netpaper_reference(
      asset TEXT NOT NULL, slot INTEGER NOT NULL, central_side INTEGER NOT NULL, central_p REAL NOT NULL, central_pnl REAL NOT NULL,
      margin_usd REAL NOT NULL, notional_usd REAL NOT NULL, leverage REAL, entry_at_ms INTEGER NOT NULL, entry_px REAL NOT NULL,
      exit_at_ms INTEGER, exit_px REAL, exit_reason TEXT NOT NULL, funding_usd REAL, entry_json TEXT NOT NULL, exit_json TEXT NOT NULL,
      recorded_ms INTEGER NOT NULL, PRIMARY KEY(asset, slot));
    CREATE TABLE netpaper_trades(
      strategy_id TEXT NOT NULL, asset TEXT NOT NULL, slot INTEGER NOT NULL, side INTEGER, status TEXT NOT NULL CHECK(status IN
        ('SAME_SIDE_ACTUAL','COUNTERFACTUAL','ABSTAINED','EXCLUDED')), pnl REAL, margin_usd REAL, fee_usd REAL, funding_usd REAL,
      liquidated INTEGER NOT NULL DEFAULT 0, reason TEXT, computed_ms INTEGER NOT NULL, PRIMARY KEY(strategy_id, asset, slot));
    CREATE INDEX ix_np_strategy ON netpaper_trades(strategy_id, asset, slot);
    """
    t = []
    for table in ("observation_regimes", "external_context", "netpaper_reference", "netpaper_trades"):
        for op in ("UPDATE", "DELETE"):
            t.append(f"CREATE TRIGGER {table}_no_{op.lower()} BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT, '{table} is immutable'); END;")
    return sql + "\n".join(t)


MIGRATIONS = [m001, m002]


@contextmanager
def read_only(path, timeout=0.25):
    """Open a protected database strictly read-only: short waits, no long transaction, never immutable mode (WAL is live)."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(str(p))
    db = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True, timeout=timeout)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA busy_timeout=250")
        yield db
    finally:
        db.close()


def open_engine_db(path, protected=()):
    p = Path(path).resolve()
    for q in protected:
        if p == Path(q).resolve():
            raise PermissionError(f"refusing to open protected database for writing: {q}")
    p.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(p), timeout=5, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA busy_timeout=5000")
    migrate(db)
    return db


def schema_version(db):
    return db.execute("PRAGMA user_version").fetchone()[0]


def migrate(db):
    current = schema_version(db)
    if current > len(MIGRATIONS):
        raise RuntimeError("database schema is newer than this engine")
    for number, fn in enumerate(MIGRATIONS[current:], start=current + 1):
        try:
            db.executescript(f"BEGIN IMMEDIATE;\n{fn()}\nPRAGMA user_version={number};\nCOMMIT;")
        except Exception:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise


@contextmanager
def transaction(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield db
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise


def audit(db, now, kind, ref=None, detail=None, provenance="AUTONOMOUS"):
    db.execute("INSERT INTO audit_events(at_ms,kind,ref,detail,provenance) VALUES(?,?,?,?,?)",
               (now, kind, ref, detail if isinstance(detail, str) else dump(detail), provenance))


def incident(db, now, kind, ref, detail):
    db.execute("INSERT INTO incidents(kind,ref,detail,first_ms,last_ms) VALUES(?,?,?,?,?) "
               "ON CONFLICT(kind,ref,detail) DO UPDATE SET last_ms=excluded.last_ms,count=count+1,resolved_ms=NULL",
               (kind, ref or "", detail, now, now))
