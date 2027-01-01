"""The engine's own database (WAL, versioned migrations, immutability triggers, leverage CHECK constraints) and safe read-only access to protected sources.
Only references and derived evidence are stored; Central's ledger is never copied wholesale or written."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from configuration import ENTRY_ACTIONS, MAX_LEVERAGE, dump

LEV = f"INTEGER NOT NULL CHECK(typeof({{c}})='integer' AND {{c}} BETWEEN 0 AND {MAX_LEVERAGE})"
ACTIONS = ",".join(f"'{a}'" for a in ENTRY_ACTIONS)


def lev(column):
    return LEV.format(c=column)


def m001():
    sql = f"""
    CREATE TABLE engine_runs(run_id INTEGER PRIMARY KEY, started_ms INTEGER NOT NULL, finished_ms INTEGER, status TEXT NOT NULL, error TEXT,
      trigger_source TEXT NOT NULL DEFAULT 'timer', software TEXT NOT NULL, protocol_sha TEXT NOT NULL, summary TEXT, mode TEXT);
    CREATE TABLE task_state(task TEXT PRIMARY KEY, last_started_ms INTEGER, last_finished_ms INTEGER, last_status TEXT, detail TEXT,
      last_success_ms INTEGER, completed_runs INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE protocols(version TEXT PRIMARY KEY, sha256 TEXT NOT NULL, body TEXT NOT NULL, frozen_ms INTEGER NOT NULL);
    CREATE TABLE source_health(source TEXT PRIMARY KEY, at_ms INTEGER NOT NULL, status TEXT NOT NULL, latest_source_ms INTEGER, detail TEXT);

    -- One row per Central trading opportunity: a frozen copy of what Central knew and did. Many simulated alternatives of it are ONE observation.
    CREATE TABLE opportunities(
      asset TEXT NOT NULL, start_ms INTEGER NOT NULL, side INTEGER NOT NULL CHECK(side IN (-1,1)), p REAL NOT NULL, entry_at_ms INTEGER NOT NULL,
      entry_px REAL NOT NULL, bid REAL, ask REAL, capacity REAL, budget_usd REAL, central_leverage {lev('central_leverage')}, central_margin_usd REAL NOT NULL,
      central_cap INTEGER, horizon_ms INTEGER NOT NULL, ingested_ms INTEGER NOT NULL,
      provenance TEXT NOT NULL CHECK(provenance IN ('PROSPECTIVE','HISTORICAL_RECONSTRUCTION')), PRIMARY KEY(asset, start_ms));
    -- Central's own completed result for the trade it took (never modified, never recomputed here).
    CREATE TABLE central_outcomes(asset TEXT NOT NULL, start_ms INTEGER NOT NULL, status TEXT NOT NULL, pnl_usd REAL, exit_at_ms INTEGER, exit_px REAL, exit_reason TEXT,
      funding_usd REAL, recorded_ms INTEGER NOT NULL, PRIMARY KEY(asset, start_ms), FOREIGN KEY(asset, start_ms) REFERENCES opportunities(asset, start_ms));
    -- Opportunities Central itself did not trade (neutral band, missed window, veto, exposure, loss limit). Context for the missed/avoided analysis.
    CREATE TABLE central_skips(asset TEXT NOT NULL, start_ms INTEGER NOT NULL, p REAL, reason TEXT NOT NULL, recorded_ms INTEGER NOT NULL, PRIMARY KEY(asset, start_ms));

    CREATE TABLE exec_policies(policy_id TEXT PRIMARY KEY, kind TEXT NOT NULL, stage INTEGER NOT NULL, entry_cfg TEXT NOT NULL, exit_cfg TEXT NOT NULL, risk_cfg TEXT NOT NULL,
      config_hash TEXT NOT NULL UNIQUE, parent TEXT, hypothesis_id TEXT, created_ms INTEGER NOT NULL,
      role TEXT NOT NULL CHECK(role IN ('incumbent','benchmark','challenger')), requires TEXT, separate_objective INTEGER NOT NULL DEFAULT 0,
      provenance TEXT NOT NULL DEFAULT 'AUTONOMOUS');
    CREATE TABLE experiments(experiment_id TEXT PRIMARY KEY, policy_id TEXT NOT NULL REFERENCES exec_policies, parent_policy TEXT, proposal TEXT NOT NULL, stage INTEGER NOT NULL,
      assets TEXT NOT NULL, conditions TEXT, primary_metric TEXT NOT NULL, secondary_metrics TEXT NOT NULL, training_cutoff_ms INTEGER NOT NULL, window_rule TEXT NOT NULL,
      min_evidence INTEGER NOT NULL, budget TEXT NOT NULL, acceptance TEXT NOT NULL, failure TEXT NOT NULL, software TEXT NOT NULL, created_ms INTEGER NOT NULL);

    -- A registered execution decision. Written once, before the outcome is known, from information with timestamp <= evidence_cutoff_ms.
    CREATE TABLE execution_decisions(
      policy_id TEXT NOT NULL REFERENCES exec_policies, asset TEXT NOT NULL, start_ms INTEGER NOT NULL, registered_ms INTEGER NOT NULL, evidence_cutoff_ms INTEGER NOT NULL,
      entry_action TEXT NOT NULL CHECK(entry_action IN ({ACTIONS})), exit_policy TEXT NOT NULL, leverage {lev('leverage')}, margin_usd REAL NOT NULL CHECK(margin_usd >= 0),
      notional_usd REAL NOT NULL CHECK(notional_usd >= 0 AND notional_usd <= margin_usd * {MAX_LEVERAGE} + 0.000001), risk_source TEXT NOT NULL, risk_ref TEXT,
      plan TEXT NOT NULL, reason TEXT NOT NULL, expires_ms INTEGER NOT NULL,
      provenance TEXT NOT NULL CHECK(provenance IN ('PROSPECTIVE','HISTORICAL_RECONSTRUCTION')), mode TEXT NOT NULL DEFAULT 'SHADOW_ONLY' CHECK(mode = 'SHADOW_ONLY'),
      CHECK((entry_action = 'SKIP_TRADE' AND leverage = 0 AND margin_usd = 0) OR (entry_action <> 'SKIP_TRADE' AND leverage >= 1 AND margin_usd > 0)),
      PRIMARY KEY(policy_id, asset, start_ms), FOREIGN KEY(asset, start_ms) REFERENCES opportunities(asset, start_ms));
    CREATE INDEX ix_dec_prov ON execution_decisions(provenance, start_ms);

    -- The position-specific settlement of a decision (simulation library output). Unresolved/open simulations carry NULL results, never zero.
    CREATE TABLE simulations(
      policy_id TEXT NOT NULL, asset TEXT NOT NULL, start_ms INTEGER NOT NULL, simulation_id TEXT NOT NULL UNIQUE, status TEXT NOT NULL
        CHECK(status IN ('SETTLED','LIQUIDATED','NOT_FILLED','UNRESOLVED')), evidence TEXT NOT NULL, approximate INTEGER NOT NULL CHECK(approximate IN (0,1)),
      net_pnl_usd REAL, gross_pnl_usd REAL, fees_usd REAL, funding_usd REAL, slippage_usd REAL, entry_px REAL, exit_px REAL, qty REAL, leverage {lev('leverage')},
      margin_usd REAL, notional_usd REAL, mfe_usd REAL, mae_usd REAL, entry_ms INTEGER, exit_ms INTEGER, exit_reason TEXT, liquidated INTEGER NOT NULL CHECK(liquidated IN (0,1)),
      bounds TEXT, flags TEXT NOT NULL, simulated_ms INTEGER NOT NULL, provenance TEXT NOT NULL, software TEXT NOT NULL,
      CHECK(status IN ('UNRESOLVED') OR net_pnl_usd IS NOT NULL),
      PRIMARY KEY(policy_id, asset, start_ms), FOREIGN KEY(policy_id, asset, start_ms) REFERENCES execution_decisions(policy_id, asset, start_ms));
    CREATE INDEX ix_sim_exit ON simulations(exit_ms);
    CREATE TABLE position_events(simulation_id TEXT NOT NULL, seq INTEGER NOT NULL, t_ms INTEGER NOT NULL, event TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(simulation_id, seq));
    CREATE TABLE position_lifecycle(simulation_id TEXT NOT NULL, seq INTEGER NOT NULL, prev_state TEXT, new_state TEXT NOT NULL, t_ms INTEGER NOT NULL, trigger TEXT NOT NULL,
      PRIMARY KEY(simulation_id, seq));

    CREATE TABLE reconciliations(asset TEXT NOT NULL, start_ms INTEGER NOT NULL, classification TEXT NOT NULL, recorded_pnl REAL, replay_pnl REAL, difference REAL, detail TEXT,
      checked_ms INTEGER NOT NULL, PRIMARY KEY(asset, start_ms));
    CREATE TABLE attributions(asset TEXT NOT NULL, start_ms INTEGER NOT NULL, body TEXT NOT NULL, computed_ms INTEGER NOT NULL, PRIMARY KEY(asset, start_ms));
    CREATE TABLE missed_avoided(policy_id TEXT NOT NULL, asset TEXT NOT NULL, start_ms INTEGER NOT NULL, kind TEXT NOT NULL, hindsight_pnl_usd REAL, central_pnl_usd REAL, note TEXT NOT NULL,
      computed_ms INTEGER NOT NULL, PRIMARY KEY(policy_id, asset, start_ms));

    CREATE TABLE portfolio_snapshots(policy_id TEXT NOT NULL, at_ms INTEGER NOT NULL, equity_usd REAL NOT NULL, realized_usd REAL NOT NULL, drawdown REAL NOT NULL, peak_usd REAL NOT NULL,
      trades INTEGER NOT NULL, PRIMARY KEY(policy_id, at_ms));
    CREATE TABLE paired_evaluations(eval_id TEXT PRIMARY KEY, policy_id TEXT NOT NULL, versus TEXT NOT NULL, window TEXT NOT NULL, provenance TEXT NOT NULL, computed_ms INTEGER NOT NULL,
      n INTEGER NOT NULL, body TEXT NOT NULL);
    CREATE INDEX ix_pe ON paired_evaluations(policy_id, versus, window, provenance, computed_ms);
    CREATE TABLE statistical_reviews(review_id TEXT PRIMARY KEY, policy_id TEXT NOT NULL REFERENCES exec_policies, protocol TEXT NOT NULL, window_start_ms INTEGER NOT NULL,
      window_end_ms INTEGER NOT NULL, family_size INTEGER NOT NULL, body TEXT NOT NULL, verdict TEXT NOT NULL, reviewed_ms INTEGER NOT NULL, UNIQUE(policy_id, window_start_ms));
    CREATE TABLE policy_status(policy_id TEXT PRIMARY KEY REFERENCES exec_policies, verdict TEXT NOT NULL, reason TEXT NOT NULL, updated_ms INTEGER NOT NULL);
    CREATE TABLE promotion_decisions(decision_id INTEGER PRIMARY KEY, policy_id TEXT NOT NULL REFERENCES exec_policies, level INTEGER NOT NULL CHECK(level IN (1,2,3)),
      decision TEXT NOT NULL, reason TEXT NOT NULL, evidence_ref TEXT, decided_ms INTEGER NOT NULL, production_activation INTEGER NOT NULL DEFAULT 0 CHECK(production_activation = 0),
      UNIQUE(policy_id, level));
    CREATE TABLE champion_history(id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, policy_id TEXT NOT NULL, level INTEGER NOT NULL, reason TEXT NOT NULL);

    -- Persistent execution mistake memory. A mistake is "learned from" only when a later independently evaluated result shows reduced recurrence or improvement.
    CREATE TABLE mistakes(mistake_id TEXT PRIMARY KEY, kind TEXT NOT NULL, asset TEXT, description TEXT NOT NULL, occurrences INTEGER NOT NULL, eligible INTEGER NOT NULL,
      impact_usd REAL NOT NULL, contexts TEXT NOT NULL, corrections TEXT NOT NULL, status TEXT NOT NULL, evidence_quality TEXT NOT NULL, first_ms INTEGER NOT NULL, last_ms INTEGER NOT NULL,
      recurrence_after INTEGER NOT NULL DEFAULT 0, learned INTEGER NOT NULL DEFAULT 0 CHECK(learned IN (0,1)));
    CREATE TABLE mistake_events(mistake_id TEXT NOT NULL REFERENCES mistakes, asset TEXT NOT NULL, start_ms INTEGER NOT NULL, policy_id TEXT NOT NULL, impact_usd REAL NOT NULL,
      recorded_ms INTEGER NOT NULL, PRIMARY KEY(mistake_id, asset, start_ms, policy_id));
    CREATE TABLE findings(finding_id TEXT PRIMARY KEY, kind TEXT NOT NULL, asset TEXT, finding TEXT NOT NULL, policy_id TEXT, refs TEXT NOT NULL, evidence_n INTEGER NOT NULL,
      historical_n INTEGER NOT NULL, prospective_n INTEGER NOT NULL, status TEXT NOT NULL, conditions TEXT, effect_usd REAL, created_ms INTEGER NOT NULL);
    CREATE TABLE research_memory(memory_id TEXT PRIMARY KEY, kind TEXT NOT NULL, finding TEXT NOT NULL, config_hash TEXT, outcome TEXT NOT NULL, evidence_n INTEGER NOT NULL,
      conclusion TEXT NOT NULL, status TEXT NOT NULL, policy_id TEXT, created_ms INTEGER NOT NULL, UNIQUE(policy_id, finding));
    CREATE TABLE integration_exports(export_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, policy_id TEXT NOT NULL, asset TEXT NOT NULL, start_ms INTEGER NOT NULL, body TEXT NOT NULL,
      expires_ms INTEGER NOT NULL, production_activation INTEGER NOT NULL DEFAULT 0 CHECK(production_activation = 0));
    CREATE TABLE external_context(kind TEXT NOT NULL, ref TEXT NOT NULL, recorded_ms INTEGER NOT NULL, schema_version INTEGER NOT NULL, body TEXT NOT NULL, PRIMARY KEY(kind, ref, recorded_ms));
    CREATE TABLE live_state(key TEXT PRIMARY KEY, at_ms INTEGER NOT NULL, body TEXT NOT NULL);
    CREATE TABLE resource_usage(usage_id INTEGER PRIMARY KEY, run_id INTEGER, at_ms INTEGER NOT NULL, cpu_s REAL, rss_mb REAL, loadavg REAL, free_disk_mb REAL, free_mem_mb REAL,
      db_mb REAL, decision TEXT);
    CREATE TABLE incidents(incident_id INTEGER PRIMARY KEY, kind TEXT NOT NULL, ref TEXT, detail TEXT NOT NULL, first_ms INTEGER NOT NULL, last_ms INTEGER NOT NULL,
      count INTEGER NOT NULL DEFAULT 1, resolved_ms INTEGER, UNIQUE(kind, ref, detail));
    CREATE TABLE audit_events(event_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, kind TEXT NOT NULL, ref TEXT, detail TEXT, provenance TEXT NOT NULL DEFAULT 'AUTONOMOUS');
    CREATE INDEX ix_audit_at ON audit_events(at_ms);
    CREATE TABLE manual_actions(action_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, ref TEXT, detail TEXT NOT NULL, provenance TEXT NOT NULL CHECK(provenance IN ('MANUAL','MANUALLY_ASSISTED')));
    """
    t = []
    for table in ("opportunities", "central_outcomes", "central_skips", "execution_decisions", "simulations", "position_events", "position_lifecycle", "reconciliations", "attributions",
                  "missed_avoided", "paired_evaluations", "statistical_reviews", "exec_policies", "experiments", "protocols", "audit_events", "champion_history", "integration_exports",
                  "external_context", "mistake_events"):
        for op in ("UPDATE", "DELETE"):
            t.append(f"CREATE TRIGGER {table}_no_{op.lower()} BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT, '{table} is immutable'); END;")
    t.append("CREATE TRIGGER policy_verdict_final BEFORE UPDATE OF verdict ON policy_status WHEN OLD.verdict IN "
             "('CONFIRMED_IMPROVEMENT','NO_CONFIRMED_IMPROVEMENT','DEGRADED','REJECTED') AND NEW.verdict IS NOT OLD.verdict "
             "BEGIN SELECT RAISE(ABORT, 'terminal verdict cannot change'); END;")
    return sql + "\n".join(t)


MIGRATIONS = [m001]


@contextmanager
def read_only(path, timeout=0.25):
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
    db.execute("INSERT INTO audit_events(at_ms,kind,ref,detail,provenance) VALUES(?,?,?,?,?)", (now, kind, ref, detail if isinstance(detail, str) else dump(detail), provenance))


def incident(db, now, kind, ref, detail):
    db.execute("INSERT INTO incidents(kind,ref,detail,first_ms,last_ms) VALUES(?,?,?,?,?) ON CONFLICT(kind,ref,detail) DO UPDATE SET last_ms=excluded.last_ms,count=count+1,resolved_ms=NULL",
               (kind, ref or "", detail, now, now))
