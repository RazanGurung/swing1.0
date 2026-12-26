"""MRI's own database: WAL, versioned migrations, immutability triggers. Only DERIVED evidence and source references are stored (never candles).

Historical classifications are permanent: a row is never updated or deleted, and a recomputation that disagrees with a stored row is recorded as an incident,
not applied. Evidence is kept in three strictly separate classes (provenance): PROSPECTIVE (registered in real time, inside the eligibility window),
HISTORICAL_RECONSTRUCTION (computed later from archived bars), and independently validated prospective evidence (a row in regime_reviews)."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from configuration import dump

IMMUTABLE = ("regime_observations", "regime_classifications", "regime_transitions", "regime_transition_outcomes", "regime_transition_forecasts",
             "regime_forecast_outcomes", "regime_durations", "regime_mistakes", "regime_mistake_dispositions", "regime_experiments", "regime_reviews",
             "regime_trade_outcomes", "protocols", "regime_taxonomies")


def m001():
    return """
    CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, applied_ms INTEGER NOT NULL);
    CREATE TABLE engine_runs(run_id INTEGER PRIMARY KEY, started_ms INTEGER NOT NULL, finished_ms INTEGER, status TEXT NOT NULL, error TEXT, trigger_source TEXT NOT NULL DEFAULT 'timer',
      software TEXT NOT NULL, protocol_sha TEXT NOT NULL, summary TEXT, mode TEXT);
    CREATE TABLE task_state(task TEXT PRIMARY KEY, last_started_ms INTEGER, last_finished_ms INTEGER, last_status TEXT, detail TEXT, last_success_ms INTEGER, completed_runs INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE protocols(version TEXT PRIMARY KEY, sha256 TEXT NOT NULL, body TEXT NOT NULL, frozen_ms INTEGER NOT NULL);
    CREATE TABLE regime_taxonomies(version TEXT PRIMARY KEY, regimes TEXT NOT NULL, created_ms INTEGER NOT NULL);
    CREATE TABLE source_health(source TEXT PRIMARY KEY, at_ms INTEGER NOT NULL, status TEXT NOT NULL, latest_source_ms INTEGER, detail TEXT);
    CREATE TABLE regime_incidents(incident_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, kind TEXT NOT NULL, asset TEXT, detail TEXT, UNIQUE(kind, asset, detail));

    CREATE TABLE regime_algorithms(algorithm_id TEXT PRIMARY KEY, name TEXT NOT NULL, params TEXT NOT NULL, config_hash TEXT NOT NULL UNIQUE, created_ms INTEGER NOT NULL,
      role TEXT NOT NULL CHECK(role IN ('incumbent','challenger','rejected','retired')), parent TEXT, stage TEXT NOT NULL DEFAULT 'INCUMBENT', note TEXT);

    -- One row per accepted candle: a reference and a digest, NOT the candle itself.
    CREATE TABLE regime_observations(asset TEXT NOT NULL, open_ms INTEGER NOT NULL, bar_sha TEXT NOT NULL, source_close_ms INTEGER NOT NULL, source_observed_ms INTEGER NOT NULL,
      registered_ms INTEGER NOT NULL, PRIMARY KEY(asset, open_ms));

    CREATE TABLE regime_classifications(asset TEXT NOT NULL, open_ms INTEGER NOT NULL, algorithm_id TEXT NOT NULL REFERENCES regime_algorithms, taxonomy_version TEXT NOT NULL,
      raw_regime TEXT NOT NULL, confirmed_regime TEXT NOT NULL, previous_regime TEXT, pending_regime TEXT, confidence REAL, confidence_kind TEXT NOT NULL, alternatives TEXT NOT NULL,
      evidence_for TEXT NOT NULL, evidence_against TEXT NOT NULL, secondary TEXT NOT NULL, completeness REAL, stability REAL, bars_in_regime INTEGER, unknown_reason TEXT,
      z REAL, vol REAL, vol_quantile REAL,
      source_open_ms INTEGER NOT NULL, source_close_ms INTEGER NOT NULL, source_observed_ms INTEGER NOT NULL, feature_available_ms INTEGER NOT NULL,
      classification_start_ms INTEGER NOT NULL, classification_available_ms INTEGER NOT NULL, registered_ms INTEGER NOT NULL,
      provenance TEXT NOT NULL CHECK(provenance IN ('PROSPECTIVE','HISTORICAL_RECONSTRUCTION')),
      CHECK(classification_available_ms >= source_close_ms), PRIMARY KEY(asset, open_ms, algorithm_id));
    CREATE INDEX ix_cls_time ON regime_classifications(algorithm_id, asset, classification_available_ms);

    CREATE TABLE regime_transitions(asset TEXT NOT NULL, algorithm_id TEXT NOT NULL, confirmed_open_ms INTEGER NOT NULL, from_regime TEXT NOT NULL, to_regime TEXT NOT NULL,
      kinds TEXT NOT NULL, raw_first_open_ms INTEGER NOT NULL, delay_bars INTEGER NOT NULL, available_ms INTEGER NOT NULL, provenance TEXT NOT NULL,
      PRIMARY KEY(asset, algorithm_id, confirmed_open_ms));
    CREATE TABLE regime_transition_outcomes(asset TEXT NOT NULL, algorithm_id TEXT NOT NULL, confirmed_open_ms INTEGER NOT NULL, reverted INTEGER NOT NULL CHECK(reverted IN (0,1)),
      within_bars INTEGER NOT NULL, resolved_open_ms INTEGER NOT NULL, PRIMARY KEY(asset, algorithm_id, confirmed_open_ms));
    CREATE TABLE regime_durations(asset TEXT NOT NULL, algorithm_id TEXT NOT NULL, regime TEXT NOT NULL, start_open_ms INTEGER NOT NULL, end_open_ms INTEGER NOT NULL, bars INTEGER NOT NULL,
      PRIMARY KEY(asset, algorithm_id, start_open_ms));

    -- A forecast is stored BEFORE its outcome is known; the outcome is a separate insert-only row.
    CREATE TABLE regime_transition_forecasts(asset TEXT NOT NULL, algorithm_id TEXT NOT NULL, issued_open_ms INTEGER NOT NULL, horizon_bars INTEGER NOT NULL, p_change REAL NOT NULL
      CHECK(p_change >= 0 AND p_change <= 1), method TEXT NOT NULL, n_durations INTEGER NOT NULL, regime TEXT NOT NULL, available_ms INTEGER NOT NULL, registered_ms INTEGER NOT NULL,
      provenance TEXT NOT NULL, PRIMARY KEY(asset, algorithm_id, issued_open_ms, horizon_bars));
    CREATE TABLE regime_forecast_outcomes(asset TEXT NOT NULL, algorithm_id TEXT NOT NULL, issued_open_ms INTEGER NOT NULL, horizon_bars INTEGER NOT NULL,
      changed INTEGER NOT NULL CHECK(changed IN (0,1)), resolved_ms INTEGER NOT NULL, PRIMARY KEY(asset, algorithm_id, issued_open_ms, horizon_bars));

    -- Derived, replaceable reports (each row carries the run that produced it; they are never an evidence source).
    CREATE TABLE regime_model_performance(run_id INTEGER NOT NULL, asset TEXT NOT NULL, regime TEXT NOT NULL, model TEXT NOT NULL, n INTEGER NOT NULL, skill_vs_coin REAL, ci_low REAL, ci_high REAL,
      status TEXT NOT NULL, provenance TEXT NOT NULL, PRIMARY KEY(run_id, asset, regime, model, provenance));
    CREATE TABLE regime_policy_performance(run_id INTEGER NOT NULL, engine TEXT NOT NULL, asset TEXT NOT NULL, regime TEXT NOT NULL, n INTEGER NOT NULL, mean_net_usd REAL, win_rate REAL,
      ci_low REAL, ci_high REAL, status TEXT NOT NULL, provenance TEXT NOT NULL, PRIMARY KEY(run_id, engine, asset, regime, provenance));
    CREATE TABLE regime_trade_outcomes(source TEXT NOT NULL, asset TEXT NOT NULL, start_ms INTEGER NOT NULL, regime_at_entry TEXT NOT NULL, label_available_ms INTEGER,
      entry_ms INTEGER NOT NULL, net_usd REAL, provenance TEXT NOT NULL, recorded_ms INTEGER NOT NULL, PRIMARY KEY(source, asset, start_ms));

    CREATE TABLE regime_mistakes(mistake_id TEXT PRIMARY KEY, algorithm_id TEXT NOT NULL, asset TEXT NOT NULL, open_ms INTEGER NOT NULL, kind TEXT NOT NULL, signature TEXT NOT NULL,
      original_regime TEXT NOT NULL, original_confidence REAL, information_cutoff_ms INTEGER NOT NULL, subsequent TEXT NOT NULL, impact TEXT, detected_ms INTEGER NOT NULL,
      provenance TEXT NOT NULL);
    CREATE TABLE regime_mistake_dispositions(mistake_id TEXT NOT NULL, at_ms INTEGER NOT NULL, status TEXT NOT NULL CHECK(status IN ('OPEN','CORRECTION_PROPOSED','UNDER_TEST','CORRECTED','REJECTED','ACCEPTED_LIMITATION')),
      proposal TEXT, experiment_id TEXT, PRIMARY KEY(mistake_id, at_ms));
    CREATE TABLE regime_learning_memory(signature TEXT PRIMARY KEY, kind TEXT NOT NULL, asset TEXT, count INTEGER NOT NULL, first_ms INTEGER NOT NULL, last_ms INTEGER NOT NULL, detail TEXT,
      proposed_correction TEXT, disposition TEXT);

    CREATE TABLE regime_challengers(algorithm_id TEXT PRIMARY KEY REFERENCES regime_algorithms, stage TEXT NOT NULL CHECK(stage IN ('BACKTEST','WALK_FORWARD','PROSPECTIVE_SHADOW','REVIEW','VALIDATED','REJECTED')),
      updated_ms INTEGER NOT NULL, reason TEXT);
    CREATE TABLE regime_experiments(experiment_id TEXT PRIMARY KEY, algorithm_id TEXT NOT NULL, config_hash TEXT NOT NULL, family TEXT NOT NULL, stage TEXT NOT NULL, proposal TEXT NOT NULL,
      result TEXT NOT NULL, p_value REAL, p_adjusted REAL, outcome TEXT NOT NULL, created_ms INTEGER NOT NULL, UNIQUE(config_hash, stage));
    CREATE TABLE regime_reviews(review_id TEXT PRIMARY KEY, scope TEXT NOT NULL, status TEXT NOT NULL, evidence TEXT NOT NULL, created_ms INTEGER NOT NULL);
    """


MIGRATIONS = [(1, m001)]


def _triggers():
    sql = []
    for t in IMMUTABLE:
        sql.append(f"CREATE TRIGGER IF NOT EXISTS {t}_no_update BEFORE UPDATE ON {t} BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END;")
        sql.append(f"CREATE TRIGGER IF NOT EXISTS {t}_no_delete BEFORE DELETE ON {t} BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END;")
    return "\n".join(sql)


def connect(path, timeout=5.0):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(path), timeout=timeout, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA busy_timeout=5000")
    return db


def migrate(db, now_ms):
    have = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    applied = {r[0] for r in db.execute("SELECT version FROM schema_migrations")} if "schema_migrations" in have else set()
    for version, fn in MIGRATIONS:
        if version in applied:
            continue
        db.execute("BEGIN IMMEDIATE")
        try:
            for stmt in [s for s in fn().split(";\n") if s.strip()]:
                db.execute(stmt)
            db.execute("INSERT INTO schema_migrations VALUES(?,?)", (version, now_ms))
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            raise
    for stmt in _triggers().split("\n"):
        db.execute(stmt)


@contextmanager
def tx(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield db
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise


def incident(db, now_ms, kind, asset=None, detail=""):
    db.execute("INSERT OR IGNORE INTO regime_incidents(at_ms,kind,asset,detail) VALUES(?,?,?,?)", (now_ms, kind, asset, str(detail)[:500]))
