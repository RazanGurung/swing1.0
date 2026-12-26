"""The engine's own database (WAL, versioned migrations, immutability triggers, leverage CHECK constraints) and safe read-only access to protected sources.
Only references and derived evidence are stored; Central's ledger is never copied wholesale or written."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from configuration import MAX_LEVERAGE, dump

LEV = f"INTEGER NOT NULL CHECK(typeof({{c}})='integer' AND {{c}} BETWEEN 0 AND {MAX_LEVERAGE})"


def lev(column):
    return LEV.format(c=column)


def m001():
    sql = f"""
    CREATE TABLE engine_runs(
      run_id INTEGER PRIMARY KEY, started_ms INTEGER NOT NULL, finished_ms INTEGER, status TEXT NOT NULL, error TEXT,
      trigger_source TEXT NOT NULL DEFAULT 'timer', software TEXT NOT NULL, protocol_sha TEXT NOT NULL, summary TEXT, mode TEXT);
    CREATE TABLE task_state(task TEXT PRIMARY KEY, last_started_ms INTEGER, last_finished_ms INTEGER, last_status TEXT, detail TEXT);
    CREATE TABLE protocols(version TEXT PRIMARY KEY, sha256 TEXT NOT NULL, body TEXT NOT NULL, frozen_ms INTEGER NOT NULL);
    CREATE TABLE source_health(source TEXT PRIMARY KEY, at_ms INTEGER NOT NULL, status TEXT NOT NULL, latest_source_ms INTEGER, detail TEXT);

    -- One row per Central trading opportunity: a frozen copy of what Central knew when it entered. Twenty leverage outcomes of this
    -- opportunity are ONE market observation; every statistic counts rows of this table, never leverage levels.
    CREATE TABLE opportunities(
      asset TEXT NOT NULL, start_ms INTEGER NOT NULL, side INTEGER NOT NULL CHECK(side IN (-1,1)), p REAL NOT NULL,
      entry_at_ms INTEGER NOT NULL, entry_px REAL NOT NULL, bid REAL, ask REAL, capacity REAL, budget_usd REAL, stress REAL, range_1h REAL,
      central_cap INTEGER, central_leverage {lev('central_leverage')}, central_margin_usd REAL NOT NULL, central_policy TEXT, central_samples INTEGER,
      context TEXT, equity_usd REAL, ingested_ms INTEGER NOT NULL, provenance TEXT NOT NULL CHECK(provenance IN ('PROSPECTIVE','HISTORICAL_RECONSTRUCTION')),
      PRIMARY KEY(asset, start_ms));
    CREATE INDEX ix_opp_entry ON opportunities(entry_at_ms);
    -- Central's own leverage trial result (pnl in USD at its fixed margin, one value per leverage) once complete.
    CREATE TABLE opportunity_outcomes(
      asset TEXT NOT NULL, start_ms INTEGER NOT NULL, vector TEXT NOT NULL, done_ms INTEGER NOT NULL, central_status TEXT, central_pnl REAL,
      central_exit_reason TEXT, recorded_ms INTEGER NOT NULL, PRIMARY KEY(asset, start_ms),
      FOREIGN KEY(asset, start_ms) REFERENCES opportunities(asset, start_ms));
    CREATE INDEX ix_outcome_done ON opportunity_outcomes(done_ms);
    CREATE TABLE missed_opportunities(asset TEXT NOT NULL, start_ms INTEGER NOT NULL, reason TEXT NOT NULL, recorded_ms INTEGER NOT NULL,
      PRIMARY KEY(asset, start_ms));
    CREATE TABLE replica_checks(asset TEXT NOT NULL, start_ms INTEGER NOT NULL, central_selected INTEGER, replica_selected INTEGER, match INTEGER NOT NULL,
      detail TEXT, checked_ms INTEGER NOT NULL, PRIMARY KEY(asset, start_ms));

    CREATE TABLE risk_policies(
      policy_id TEXT PRIMARY KEY, kind TEXT NOT NULL, config TEXT NOT NULL, config_hash TEXT NOT NULL UNIQUE, parent TEXT, hypothesis_id TEXT,
      created_ms INTEGER NOT NULL, role TEXT NOT NULL CHECK(role IN ('incumbent','benchmark','challenger')), requires TEXT,
      provenance TEXT NOT NULL DEFAULT 'AUTONOMOUS');
    CREATE TABLE research_hypotheses(
      hypothesis_id TEXT PRIMARY KEY, policy_id TEXT NOT NULL, question TEXT NOT NULL, primary_metric TEXT NOT NULL, criteria TEXT NOT NULL,
      criteria_digest TEXT NOT NULL, protocol TEXT NOT NULL, created_ms INTEGER NOT NULL);

    -- A registered risk decision. Written once, before the outcome is known, from information with timestamp <= evidence_cutoff_ms.
    CREATE TABLE shadow_decisions(
      policy_id TEXT NOT NULL REFERENCES risk_policies, asset TEXT NOT NULL, start_ms INTEGER NOT NULL, registered_ms INTEGER NOT NULL,
      evidence_cutoff_ms INTEGER NOT NULL, leverage {lev('leverage')}, margin_usd REAL NOT NULL CHECK(margin_usd >= 0),
      notional_usd REAL NOT NULL CHECK(notional_usd >= 0 AND notional_usd <= margin_usd * {MAX_LEVERAGE} + 0.000001),
      max_feasible {lev('max_feasible')}, risk_budget_usd REAL, action TEXT NOT NULL CHECK(action IN ('TRADE','NO_TRADE')),
      reason TEXT NOT NULL, evidence_status TEXT NOT NULL, effective_n REAL, equity_usd REAL, drawdown_state TEXT, explanation TEXT NOT NULL,
      provenance TEXT NOT NULL CHECK(provenance IN ('PROSPECTIVE','HISTORICAL_RECONSTRUCTION')),
      mode TEXT NOT NULL DEFAULT 'SHADOW_ONLY' CHECK(mode = 'SHADOW_ONLY'),
      CHECK((action = 'NO_TRADE' AND leverage = 0 AND margin_usd = 0) OR (action = 'TRADE' AND leverage >= 1 AND margin_usd > 0)),
      PRIMARY KEY(policy_id, asset, start_ms), FOREIGN KEY(asset, start_ms) REFERENCES opportunities(asset, start_ms));
    CREATE INDEX ix_decision_prov ON shadow_decisions(provenance, start_ms);
    CREATE TABLE leverage_candidates(
      policy_id TEXT NOT NULL, asset TEXT NOT NULL, start_ms INTEGER NOT NULL, leverage {lev('leverage')}, margin_usd REAL NOT NULL, notional_usd REAL NOT NULL,
      quantity REAL NOT NULL, eligible INTEGER NOT NULL CHECK(eligible IN (0,1)), expected_net_usd REAL, lower_bound_usd REAL, downside_usd REAL,
      cost_usd REAL, funding_usd REAL, liquidation_distance REAL, liquidation_approximate INTEGER, effective_n REAL, utility REAL,
      rejections TEXT NOT NULL, PRIMARY KEY(policy_id, asset, start_ms, leverage),
      FOREIGN KEY(policy_id, asset, start_ms) REFERENCES shadow_decisions(policy_id, asset, start_ms));
    CREATE TABLE capital_allocations(
      policy_id TEXT NOT NULL, asset TEXT NOT NULL, start_ms INTEGER NOT NULL, equity_snapshot_usd REAL NOT NULL, available_before_usd REAL NOT NULL,
      reserved_margin_usd REAL NOT NULL, available_after_usd REAL NOT NULL, committed_before_usd REAL NOT NULL, notional_before_usd REAL NOT NULL,
      correlation REAL, correlation_source TEXT, detail TEXT, PRIMARY KEY(policy_id, asset, start_ms),
      FOREIGN KEY(policy_id, asset, start_ms) REFERENCES shadow_decisions(policy_id, asset, start_ms));
    -- What a decision earned once Central's own complete leverage trial settled it. Unresolved decisions have no row (never zero).
    CREATE TABLE decision_outcomes(
      policy_id TEXT NOT NULL, asset TEXT NOT NULL, start_ms INTEGER NOT NULL, pnl_usd REAL NOT NULL, margin_scale REAL NOT NULL,
      approximate INTEGER NOT NULL CHECK(approximate IN (0,1)), liquidated INTEGER NOT NULL CHECK(liquidated IN (0,1)), settled_ms INTEGER NOT NULL,
      basis TEXT NOT NULL, PRIMARY KEY(policy_id, asset, start_ms),
      FOREIGN KEY(policy_id, asset, start_ms) REFERENCES shadow_decisions(policy_id, asset, start_ms));
    CREATE TABLE hindsight(asset TEXT NOT NULL, start_ms INTEGER NOT NULL, best_leverage {lev('best_leverage')}, best_pnl_usd REAL NOT NULL, computed_ms INTEGER NOT NULL,
      note TEXT NOT NULL DEFAULT 'HINDSIGHT_ONLY: cannot have been known beforehand', PRIMARY KEY(asset, start_ms));
    CREATE TABLE portfolio_snapshots(
      policy_id TEXT NOT NULL, at_ms INTEGER NOT NULL, equity_usd REAL NOT NULL, realized_usd REAL NOT NULL, committed_margin_usd REAL NOT NULL,
      notional_usd REAL NOT NULL, effective_leverage REAL NOT NULL, drawdown REAL NOT NULL, peak_usd REAL NOT NULL, open_positions INTEGER NOT NULL,
      state TEXT NOT NULL, PRIMARY KEY(policy_id, at_ms));
    CREATE TABLE drawdown_states(policy_id TEXT NOT NULL, at_ms INTEGER NOT NULL, state TEXT NOT NULL, drawdown REAL NOT NULL, reason TEXT NOT NULL,
      PRIMARY KEY(policy_id, at_ms));
    CREATE TABLE exposure_snapshots(at_ms INTEGER PRIMARY KEY, body TEXT NOT NULL);
    CREATE TABLE paired_evaluations(
      eval_id TEXT PRIMARY KEY, policy_id TEXT NOT NULL, versus TEXT NOT NULL, window TEXT NOT NULL, provenance TEXT NOT NULL, computed_ms INTEGER NOT NULL,
      n INTEGER NOT NULL, body TEXT NOT NULL, UNIQUE(policy_id, versus, window, provenance, computed_ms));
    CREATE TABLE statistical_reviews(
      review_id TEXT PRIMARY KEY, policy_id TEXT NOT NULL REFERENCES risk_policies, protocol TEXT NOT NULL, window_start_ms INTEGER NOT NULL,
      window_end_ms INTEGER NOT NULL, family_size INTEGER NOT NULL, body TEXT NOT NULL, verdict TEXT NOT NULL, reviewed_ms INTEGER NOT NULL,
      UNIQUE(policy_id, window_start_ms));
    CREATE TABLE policy_status(policy_id TEXT PRIMARY KEY REFERENCES risk_policies, verdict TEXT NOT NULL, reason TEXT NOT NULL, updated_ms INTEGER NOT NULL);
    CREATE TABLE promotion_decisions(
      decision_id INTEGER PRIMARY KEY, policy_id TEXT NOT NULL REFERENCES risk_policies, level INTEGER NOT NULL CHECK(level IN (1,2,3)),
      decision TEXT NOT NULL, reason TEXT NOT NULL, evidence_ref TEXT, decided_ms INTEGER NOT NULL,
      production_activation INTEGER NOT NULL DEFAULT 0 CHECK(production_activation = 0), UNIQUE(policy_id, level));
    CREATE TABLE champion_history(id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, policy_id TEXT NOT NULL, level INTEGER NOT NULL, reason TEXT NOT NULL);
    CREATE TABLE risk_findings(
      finding_id TEXT PRIMARY KEY, kind TEXT NOT NULL, asset TEXT, finding TEXT NOT NULL, policy_id TEXT, refs TEXT NOT NULL, evidence_n INTEGER NOT NULL,
      historical_n INTEGER NOT NULL, prospective_n INTEGER NOT NULL, status TEXT NOT NULL, created_ms INTEGER NOT NULL);
    CREATE TABLE research_memory(
      memory_id TEXT PRIMARY KEY, kind TEXT NOT NULL, asset TEXT, finding TEXT NOT NULL, config_hash TEXT, outcome TEXT NOT NULL, evidence_n INTEGER NOT NULL,
      conclusion TEXT NOT NULL, status TEXT NOT NULL, policy_id TEXT, created_ms INTEGER NOT NULL, UNIQUE(policy_id, finding));
    CREATE INDEX ix_mem_cfg ON research_memory(config_hash);
    CREATE TABLE integration_exports(
      export_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, policy_id TEXT NOT NULL, asset TEXT NOT NULL, start_ms INTEGER NOT NULL, body TEXT NOT NULL,
      expires_ms INTEGER NOT NULL, production_activation INTEGER NOT NULL DEFAULT 0 CHECK(production_activation = 0));
    CREATE TABLE external_context(kind TEXT NOT NULL, ref TEXT NOT NULL, recorded_ms INTEGER NOT NULL, schema_version INTEGER NOT NULL, body TEXT NOT NULL,
      PRIMARY KEY(kind, ref, recorded_ms));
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
    for table in ("opportunities", "opportunity_outcomes", "missed_opportunities", "shadow_decisions", "leverage_candidates", "capital_allocations",
                  "decision_outcomes", "hindsight", "portfolio_snapshots", "drawdown_states", "paired_evaluations", "statistical_reviews", "risk_policies",
                  "research_hypotheses", "protocols", "audit_events", "champion_history", "integration_exports", "external_context", "replica_checks"):
        for op in ("UPDATE", "DELETE"):
            t.append(f"CREATE TRIGGER {table}_no_{op.lower()} BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT, '{table} is immutable'); END;")
    t.append("CREATE TRIGGER policy_verdict_final BEFORE UPDATE OF verdict ON policy_status WHEN OLD.verdict IN "
             "('STATISTICALLY_SUPPORTED','NO_CONFIRMED_IMPROVEMENT','DEGRADED','REJECTED') AND NEW.verdict IS NOT OLD.verdict "
             "BEGIN SELECT RAISE(ABORT, 'terminal verdict cannot change'); END;")
    return sql + "\n".join(t)


MIGRATIONS = [m001]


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
