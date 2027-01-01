"""The exploration engine's own database. WAL, versioned migration, immutability triggers and leverage CHECK constraints at the database level.

A scenario is registered once, before its outcome exists, under a deterministic identifier; its specification, its frozen decision-time context and every
settled result are append-only. Learning examples, mistakes, evaluations and policy versions are append-only as well; only a challenger's status row can change."""
import shutil
import sqlite3
import tempfile
from contextlib import contextmanager
from pathlib import Path

IMMUTABLE = ("leverage_protocols", "leverage_opportunities", "leverage_context", "leverage_scenario_specs", "leverage_scenario_results", "leverage_liquidations",
             "leverage_funding_events", "leverage_portfolios", "leverage_positions", "leverage_ledger", "leverage_equity_history", "leverage_learning_examples",
             "leverage_policy_versions", "leverage_mistakes", "leverage_evaluations", "leverage_promotions", "leverage_rollbacks", "leverage_experiments")
IMMUTABLE_V2 = ("leverage_learning_supplements",)


def m001():
    return """
    CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, applied_ms INTEGER NOT NULL);
    CREATE TABLE leverage_engine_runs(run_id INTEGER PRIMARY KEY, started_ms INTEGER NOT NULL, finished_ms INTEGER, status TEXT NOT NULL, error TEXT, trigger_source TEXT NOT NULL DEFAULT 'timer',
      software TEXT NOT NULL, protocol_sha TEXT NOT NULL, summary TEXT, mode TEXT);
    CREATE TABLE task_state(task TEXT PRIMARY KEY, last_started_ms INTEGER, last_finished_ms INTEGER, last_status TEXT, detail TEXT, last_success_ms INTEGER, completed_runs INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE leverage_source_health(source TEXT PRIMARY KEY, at_ms INTEGER NOT NULL, status TEXT NOT NULL, latest_source_ms INTEGER, detail TEXT);
    CREATE TABLE leverage_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE leverage_incidents(incident_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, kind TEXT NOT NULL, ref TEXT, detail TEXT, klass TEXT NOT NULL DEFAULT 'INFRASTRUCTURE', UNIQUE(kind, ref, detail));
    CREATE TABLE leverage_protocols(version TEXT PRIMARY KEY, sha256 TEXT NOT NULL, body TEXT NOT NULL, frozen_ms INTEGER NOT NULL);

    CREATE TABLE leverage_opportunities(opportunity_id TEXT PRIMARY KEY, asset TEXT NOT NULL CHECK(asset IN ('BTC','ETH')), slot INTEGER NOT NULL, target_ms INTEGER NOT NULL, decided_ms INTEGER NOT NULL,
      registered_ms INTEGER NOT NULL, provenance TEXT NOT NULL CHECK(provenance IN ('PROSPECTIVE_SHADOW','HISTORICAL_RECONSTRUCTION')), original_side INTEGER CHECK(original_side IN (-1,1)),
      original_action TEXT, original_leverage INTEGER CHECK(original_leverage IS NULL OR original_leverage BETWEEN 0 AND 20), original_margin_usd REAL, source_refs TEXT NOT NULL, protocol TEXT NOT NULL,
      entry_plan TEXT NOT NULL, exit_policy TEXT NOT NULL, horizon_ms INTEGER NOT NULL, UNIQUE(asset, slot, protocol));
    CREATE INDEX ix_opp_target ON leverage_opportunities(target_ms);
    CREATE TABLE leverage_exclusions(exclusion_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, asset TEXT, slot INTEGER, source TEXT NOT NULL, reason TEXT NOT NULL, UNIQUE(asset, slot, source, reason));
    CREATE TABLE leverage_context(opportunity_id TEXT PRIMARY KEY REFERENCES leverage_opportunities, frozen_ms INTEGER NOT NULL, features TEXT NOT NULL, vol_bucket TEXT NOT NULL, regime_bucket TEXT NOT NULL, direction_known INTEGER NOT NULL);

    CREATE TABLE leverage_scenario_specs(scenario_id TEXT PRIMARY KEY, opportunity_id TEXT NOT NULL REFERENCES leverage_opportunities, side INTEGER NOT NULL CHECK(side IN (-1,1)),
      relation TEXT NOT NULL CHECK(relation IN ('ORIGINAL','OPPOSITE','SIGNAL_FREE')), leverage INTEGER NOT NULL CHECK(leverage BETWEEN 1 AND 20), margin_usd REAL NOT NULL CHECK(margin_usd > 0),
      notional_usd REAL NOT NULL, families TEXT NOT NULL, category TEXT NOT NULL, risk_budget_usd REAL, feasible INTEGER NOT NULL CHECK(feasible IN (0,1)), infeasible_reason TEXT,
      registered_ms INTEGER NOT NULL, spec TEXT NOT NULL);
    CREATE INDEX ix_scn_opp ON leverage_scenario_specs(opportunity_id, leverage);
    CREATE TABLE leverage_scenario_results(scenario_id TEXT PRIMARY KEY REFERENCES leverage_scenario_specs, status TEXT NOT NULL, evidence TEXT NOT NULL, net_pnl_usd REAL, gross_pnl_usd REAL,
      fees_usd REAL, funding_usd REAL, slippage_usd REAL, entry_px REAL, exit_px REAL, entry_ms INTEGER, exit_ms INTEGER, exit_reason TEXT, mfe_usd REAL, mae_usd REAL,
      liquidated INTEGER NOT NULL DEFAULT 0, flags TEXT NOT NULL, settled_ms INTEGER NOT NULL, final INTEGER NOT NULL DEFAULT 1, detail TEXT);
    CREATE TABLE leverage_settlement_queue(scenario_id TEXT PRIMARY KEY REFERENCES leverage_scenario_specs, due_ms INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, last_attempt_ms INTEGER,
      state TEXT NOT NULL DEFAULT 'PENDING' CHECK(state IN ('PENDING','DONE','GAVE_UP')), reason TEXT);
    CREATE INDEX ix_queue ON leverage_settlement_queue(state, due_ms);
    CREATE TABLE leverage_liquidations(scenario_id TEXT PRIMARY KEY REFERENCES leverage_scenario_specs, at_ms INTEGER, exit_px REAL, loss_usd REAL, detail TEXT);
    CREATE TABLE leverage_funding_events(scenario_id TEXT PRIMARY KEY REFERENCES leverage_scenario_specs, funding_usd REAL, detail TEXT);

    CREATE TABLE leverage_policy_versions(policy_id TEXT PRIMARY KEY, params TEXT NOT NULL, params_hash TEXT NOT NULL UNIQUE, parent TEXT, created_ms INTEGER NOT NULL, reason TEXT, expected_improvement TEXT,
      validation TEXT, promotion_criteria TEXT, rollback_criteria TEXT);
    CREATE TABLE leverage_portfolios(portfolio_id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('FIXED','DYNAMIC_LEVERAGE','DYNAMIC_MARGIN','JOINT','EQUAL_RISK','CONSERVATIVE','NO_TRADE','FROZEN_CHAMPION','ADAPTIVE_CHAMPION','CHALLENGER')),
      policy_id TEXT NOT NULL, spec TEXT NOT NULL, started_ms INTEGER NOT NULL, initial_equity_usd REAL NOT NULL CHECK(initial_equity_usd > 0), note TEXT);
    CREATE TABLE leverage_positions(portfolio_id TEXT NOT NULL REFERENCES leverage_portfolios, opportunity_id TEXT NOT NULL REFERENCES leverage_opportunities, scenario_id TEXT REFERENCES leverage_scenario_specs,
      action TEXT NOT NULL CHECK(action IN ('TRADE','NO_TRADE','CAPITAL_UNAVAILABLE','INSOLVENT','NOT_ELIGIBLE')), leverage INTEGER CHECK(leverage IS NULL OR leverage BETWEEN 1 AND 20), margin_usd REAL,
      opened_ms INTEGER, closed_ms INTEGER, net_pnl_usd REAL, status TEXT, reason TEXT, decided_ms INTEGER NOT NULL, detail TEXT, PRIMARY KEY(portfolio_id, opportunity_id));
    CREATE TABLE leverage_ledger(event_id INTEGER PRIMARY KEY, portfolio_id TEXT NOT NULL REFERENCES leverage_portfolios, opportunity_id TEXT, at_ms INTEGER NOT NULL,
      kind TEXT NOT NULL CHECK(kind IN ('RESERVE_MARGIN','RELEASE_MARGIN','BOOK_PNL')), amount_usd REAL NOT NULL, detail TEXT, UNIQUE(portfolio_id, opportunity_id, kind));
    CREATE TABLE leverage_equity_history(portfolio_id TEXT NOT NULL REFERENCES leverage_portfolios, at_ms INTEGER NOT NULL, equity_usd REAL NOT NULL, cash_usd REAL NOT NULL, reserved_usd REAL NOT NULL, PRIMARY KEY(portfolio_id, at_ms));

    CREATE TABLE leverage_learning_examples(opportunity_id TEXT PRIMARY KEY REFERENCES leverage_opportunities, known_ms INTEGER NOT NULL, context_key TEXT NOT NULL, cells TEXT NOT NULL, independent INTEGER NOT NULL DEFAULT 1);
    CREATE TABLE leverage_model_predictions(prediction_id INTEGER PRIMARY KEY, opportunity_id TEXT NOT NULL REFERENCES leverage_opportunities, policy_id TEXT NOT NULL, made_ms INTEGER NOT NULL,
      leverage INTEGER, margin_usd REAL, predicted_utility REAL, predicted_p_liq REAL, uncertainty REAL, n_effective REAL, level TEXT, detail TEXT, UNIQUE(opportunity_id, policy_id));
    CREATE TABLE leverage_mistakes(mistake_id INTEGER PRIMARY KEY, opportunity_id TEXT NOT NULL REFERENCES leverage_opportunities, kind TEXT NOT NULL, original_leverage INTEGER, original_margin_usd REAL,
      original_exposure_usd REAL, original_expected_value REAL, realized_net_pnl REAL, alternative_leverage INTEGER, alternative_margin_usd REAL, alternative_net_pnl REAL, estimated_regret REAL,
      risk_difference REAL, evidence_quality TEXT, market_context TEXT, pattern TEXT NOT NULL, recurrence_count INTEGER NOT NULL DEFAULT 1, proposed_correction TEXT, validation_status TEXT NOT NULL,
      at_ms INTEGER NOT NULL, UNIQUE(opportunity_id, kind));
    CREATE TABLE leverage_experiments(experiment_id TEXT PRIMARY KEY, kind TEXT NOT NULL, hypothesis TEXT, config TEXT NOT NULL, created_ms INTEGER NOT NULL);
    CREATE TABLE leverage_challengers(candidate_id TEXT PRIMARY KEY, policy_id TEXT NOT NULL REFERENCES leverage_policy_versions, parent_policy TEXT NOT NULL, mutation TEXT NOT NULL, hypothesis TEXT,
      created_ms INTEGER NOT NULL, stage TEXT NOT NULL, status TEXT NOT NULL, portfolio_id TEXT);
    CREATE TABLE leverage_challenger_events(event_id INTEGER PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES leverage_challengers, at_ms INTEGER NOT NULL, stage TEXT NOT NULL, verdict TEXT NOT NULL,
      evidence_class TEXT NOT NULL, body TEXT);
    CREATE TABLE leverage_evaluations(evaluation_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, window TEXT NOT NULL, subject TEXT NOT NULL, versus TEXT NOT NULL, question TEXT, conclusion TEXT NOT NULL, body TEXT NOT NULL);
    CREATE TABLE leverage_promotions(promotion_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, candidate_id TEXT NOT NULL, from_policy TEXT NOT NULL, to_policy TEXT NOT NULL, evidence TEXT NOT NULL);
    CREATE TABLE leverage_rollbacks(rollback_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, from_policy TEXT NOT NULL, to_policy TEXT NOT NULL, reason TEXT NOT NULL, evidence TEXT NOT NULL);
    CREATE TABLE leverage_coverage(computed_ms INTEGER NOT NULL, dimension TEXT NOT NULL, key TEXT NOT NULL, registered INTEGER, feasible INTEGER, simulated INTEGER, settled INTEGER, unresolved INTEGER, liquidated INTEGER,
      eligible INTEGER, PRIMARY KEY(computed_ms, dimension, key));
    """


def m002():
    """Recovered evidence (additive, append-only). A learning example is finalised once and never rewritten. When a scenario that had no usable result at that time later receives one (a late or
    depth-based settlement), the outcome is appended here under its own availability time (known_ms = when it was settled, never earlier), once per scenario, and only for a cell the example does
    not already hold, so the same outcome can never contribute twice."""
    return """
    CREATE TABLE leverage_learning_supplements(scenario_id TEXT PRIMARY KEY REFERENCES leverage_scenario_specs, opportunity_id TEXT NOT NULL REFERENCES leverage_learning_examples,
      known_ms INTEGER NOT NULL, cells TEXT NOT NULL, evidence TEXT NOT NULL, recorded_ms INTEGER NOT NULL);
    CREATE INDEX ix_supp_opp ON leverage_learning_supplements(opportunity_id, known_ms);
    """


MIGRATIONS = {1: m001, 2: m002}
NEW_TABLES = {1: None, 2: IMMUTABLE_V2}


def _triggers(tables=None):
    out = []
    for t in (tables if tables is not None else IMMUTABLE):
        out.append(f"CREATE TRIGGER {t}_no_update BEFORE UPDATE ON {t} BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END;")
        out.append(f"CREATE TRIGGER {t}_no_delete BEFORE DELETE ON {t} BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END;")
    if tables is None:
        out.append("CREATE TRIGGER leverage_challenger_events_no_update BEFORE UPDATE ON leverage_challenger_events BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;")
        out.append("CREATE TRIGGER leverage_challenger_events_no_delete BEFORE DELETE ON leverage_challenger_events BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;")
    return "".join(out)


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


# Components this module may be authorised to migrate. Promotion serves two independent databases (production and the correction sandbox); the session's database identity tells them apart.
_GUARD_COMPONENTS = ("leverage",)


def _pending_guard(db, applied, target):
    """Always-on protection at the migration boundary. An EXISTING database that needs migrations is never upgraded by an engine start, a direct call or a maintenance command, and a database that
    has tables but no version is refused as malformed. Only the coordinated migration (deploy/migration_orchestrator.py) authorises a step, and the authorisation must agree with THREE independent records:
    the session file (random token held only in this process's environment), the context file named by and hashed in the session, and the coordinator's append-only journal (a STEP_AUTHORIZED record naming
    the same context digest). The context carries the release revision and package identity that the coordinator verified, the sha256 of THIS module's source file, and the database identity (resolved
    path, device, inode, owner, source and target version) for exactly one component. A present-but-arbitrary revision proves nothing here: it must equal the journaled one. Expired, malformed,
    foreign or replayed authorisations are refused. The coordinator deletes them when the step ends.
    A new, empty database may always be initialised; read-only consumers never reach migrate(). This stops accidental and unsupported invocation, not an operator who can edit SQLite or the state directory."""
    import hashlib
    import json
    import os
    import re
    import time

    def slurp(p):
        with open(p, "rb") as f:
            return f.read()

    tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    if applied and max(applied) >= target:
        return
    if not applied and not tables:
        return
    mine = next((os.path.realpath(r[2]) for r in db.execute("PRAGMA database_list") if r[1] == "main"), "")
    msg = ("MAINTENANCE_REQUIRED pending database migration (at %s, this release needs %s): not upgrading; run the coordinated migration" % (max(applied), target)) if applied else "MAINTENANCE_REQUIRED unversioned database with existing tables: refusing to initialise over it"
    ok = False
    if applied:
        token, path = os.environ.get("JEV_MIGRATION_SESSION", ""), os.environ.get("JEV_MIGRATION_SESSION_FILE", "")
        try:
            s = json.loads(slurp(path).decode("utf-8"))
            d = os.path.dirname(os.path.realpath(path))
            raw = slurp(os.path.join(d, os.path.basename(s["context_file"])))
            csha = hashlib.sha256(raw).hexdigest()
            c = json.loads(raw.decode("utf-8"))
            comp = s["component"]
            e = c["databases"][comp]
            st = os.stat(mine)
            own = hashlib.sha256(slurp(os.path.abspath(__file__))).hexdigest()
            journaled = False
            for line in slurp(os.path.join(d, "migration-journal.jsonl")).split(b"\n"):
                try:
                    j = json.loads(line)
                except ValueError:
                    continue
                if j.get("event") == "STEP_AUTHORIZED" and j.get("context_sha256") == csha and j.get("migration_id") == c["migration_id"] and j.get("revision") == c["revision"] and j.get("component") == comp:
                    journaled = True
                    break
            now = time.time()
            ok = (bool(token) and s.get("token") == token and s.get("format") == 1 and c.get("kind") == "migration-context" and s.get("context_sha256") == csha
                  and comp in _GUARD_COMPONENTS and list(c["databases"]) == [comp] and list(c["module_sha256"]) == [comp] and c["module_sha256"][comp] == own
                  and re.fullmatch(r"[0-9a-f]{40}", str(c.get("revision", ""))) is not None and s.get("revision") == c["revision"]
                  and bool(c.get("package_identity")) and s.get("package_identity") == c["package_identity"] and c.get("purpose") in ("apply", "rehearse")
                  and s.get("db") == mine and e["path"] == mine and (e["device"], e["inode"], e["uid"]) == (st.st_dev, st.st_ino, st.st_uid)
                  and s.get("from_version") == max(applied) == e["from_version"] and s.get("target") == target == e["target"]
                  and float(s.get("expires", 0)) > now and float(c.get("expires", 0)) > now and journaled)
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            ok = False
    if not ok:
        try:
            marker = mine + ".maintenance-required"
            if not os.path.exists(marker) or time.time() - os.path.getmtime(marker) > 3600:
                with open(marker, "w", encoding="utf-8") as f:
                    f.write(msg + "\n")
        except OSError:
            pass
        raise RuntimeError(msg)


def migrate(db, now_ms):
    have = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='schema_migrations'")}
    done = {r[0] for r in db.execute("SELECT version FROM schema_migrations")} if have else set()
    _pending_guard(db, done, max(MIGRATIONS))
    for v, fn in sorted(MIGRATIONS.items()):
        if v in done:
            continue
        db.executescript("BEGIN;" + fn() + f"INSERT INTO schema_migrations VALUES({v},{int(now_ms)});" + _triggers(NEW_TABLES.get(v)) + "COMMIT;")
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


def incident(db, now, kind, ref, detail, klass="INFRASTRUCTURE"):
    db.execute("INSERT OR IGNORE INTO leverage_incidents(at_ms,kind,ref,detail,klass) VALUES(?,?,?,?,?)", (int(now), kind, str(ref), str(detail)[:400], klass))


SCRATCH = None        # set by the engine to its private writable artifacts directory (the sandbox allows no other writable place)


@contextmanager
def read_only(path, scratch=None, max_copy=512 * 1024 * 1024):
    """A sibling database, read-only. `mode=ro` never `immutable` (the file is live WAL). When the directory is not writable and no shared-memory sidecar exists,
    SQLite cannot open a WAL database read-only: fall back to a private, bounded copy of the database and its WAL, which is read and then deleted."""
    path = Path(path)
    tmp = None
    try:
        try:
            con = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.5)
            con.execute("select count(*) from sqlite_master").fetchone()
        except sqlite3.OperationalError:
            if not path.exists() or path.stat().st_size > max_copy:
                raise
            tmp = Path(tempfile.mkdtemp(prefix="lev-ro-", dir=scratch or SCRATCH))
            shutil.copy2(path, tmp / path.name)
            wal = Path(str(path) + "-wal")
            if wal.exists():
                shutil.copy2(wal, tmp / (path.name + "-wal"))
            con = sqlite3.connect((tmp / path.name).as_uri() + "?mode=ro", uri=True, timeout=0.5)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA query_only=ON")
            yield con
            con.rollback()
        finally:
            con.close()
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
