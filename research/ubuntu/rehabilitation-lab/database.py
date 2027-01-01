"""The engine's own SQLite database: versioned migrations, immutability triggers, safe connections.

Protected research databases are only ever opened with read_only(); this module is the only place that opens a
writable connection and it refuses any path that is not the engine's own database."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from configuration import dump

MIGRATIONS = []


def migration(fn):
    MIGRATIONS.append(fn)
    return fn


@migration
def m001_initial():
    """Returns the migration script (executed atomically by migrate)."""
    sql = """
    CREATE TABLE models(
      model_id TEXT PRIMARY KEY, family TEXT NOT NULL, asset TEXT NOT NULL, source TEXT NOT NULL,
      registry_id TEXT, label TEXT, supported INTEGER NOT NULL DEFAULT 1, first_seen_ms INTEGER NOT NULL);
    CREATE TABLE model_versions(
      model_id TEXT NOT NULL REFERENCES models, version INTEGER NOT NULL, fingerprint TEXT, created_ms INTEGER,
      decision TEXT, flags TEXT, first_seen_ms INTEGER NOT NULL, PRIMARY KEY(model_id, version));
    CREATE TABLE source_snapshots(
      snapshot_id INTEGER PRIMARY KEY, source TEXT NOT NULL, taken_ms INTEGER NOT NULL, status TEXT NOT NULL,
      latest_source_ms INTEGER, rows_seen INTEGER, problems TEXT, digest TEXT);
    CREATE TABLE engine_runs(
      run_id INTEGER PRIMARY KEY, started_ms INTEGER NOT NULL, finished_ms INTEGER, mode TEXT NOT NULL,
      status TEXT NOT NULL, summary TEXT, error TEXT, software TEXT NOT NULL, trigger_source TEXT NOT NULL DEFAULT 'unknown');
    CREATE TABLE monitoring_runs(
      run_id INTEGER PRIMARY KEY, engine_run INTEGER REFERENCES engine_runs, at_ms INTEGER NOT NULL, models INTEGER,
      counts TEXT);
    CREATE TABLE validation_protocols(
      version TEXT PRIMARY KEY, sha256 TEXT NOT NULL, body TEXT NOT NULL, frozen_ms INTEGER NOT NULL);
    CREATE TABLE eligibility_assessments(
      assessment_id INTEGER PRIMARY KEY, model_id TEXT NOT NULL REFERENCES models, version INTEGER NOT NULL,
      assessed_ms INTEGER NOT NULL, classification TEXT NOT NULL, reason TEXT NOT NULL, evidence TEXT NOT NULL,
      evidence_digest TEXT NOT NULL, protocol TEXT NOT NULL,
      UNIQUE(model_id, version, evidence_digest));
    CREATE INDEX ix_elig_model ON eligibility_assessments(model_id, assessed_ms);
    CREATE TABLE diagnoses(
      diagnosis_id TEXT PRIMARY KEY, model_id TEXT NOT NULL REFERENCES models, version INTEGER NOT NULL,
      assessment_id INTEGER REFERENCES eligibility_assessments, code TEXT NOT NULL, evidence_status TEXT NOT NULL,
      claim_type TEXT NOT NULL DEFAULT 'ASSOCIATION', affected_regime TEXT, sample_size INTEGER,
      measured TEXT NOT NULL, interventions TEXT NOT NULL, created_ms INTEGER NOT NULL, provenance TEXT NOT NULL);
    CREATE TABLE improvement_hypotheses(
      hypothesis_id TEXT PRIMARY KEY, model_id TEXT NOT NULL REFERENCES models, version INTEGER NOT NULL,
      diagnosis_id TEXT NOT NULL REFERENCES diagnoses, weakness TEXT NOT NULL, modification TEXT NOT NULL,
      expected TEXT NOT NULL, primary_metric TEXT NOT NULL, secondary_metrics TEXT NOT NULL,
      invalidation TEXT NOT NULL, required_n INTEGER NOT NULL, protocol TEXT NOT NULL, max_attempts INTEGER NOT NULL,
      criteria_digest TEXT NOT NULL, created_ms INTEGER NOT NULL, provenance TEXT NOT NULL, status TEXT NOT NULL);
    CREATE TABLE rehabilitation_cycles(
      cycle_id TEXT PRIMARY KEY, model_id TEXT NOT NULL REFERENCES models, version INTEGER NOT NULL,
      stage TEXT NOT NULL, status TEXT NOT NULL, started_ms INTEGER NOT NULL, completed_ms INTEGER,
      failure_reason TEXT, retry_count INTEGER NOT NULL DEFAULT 0, next_retry_ms INTEGER, provenance TEXT NOT NULL,
      evidence_digest TEXT NOT NULL, outcome TEXT, UNIQUE(model_id, version, evidence_digest));
    CREATE INDEX ix_cycle_model ON rehabilitation_cycles(model_id, started_ms);
    CREATE TABLE cycle_stages(
      cycle_id TEXT NOT NULL REFERENCES rehabilitation_cycles, stage TEXT NOT NULL, status TEXT NOT NULL,
      started_ms INTEGER, completed_ms INTEGER, inputs TEXT, result TEXT, failure_reason TEXT, protocol TEXT,
      software TEXT, PRIMARY KEY(cycle_id, stage));
    CREATE TABLE candidates(
      candidate_id TEXT PRIMARY KEY, cycle_id TEXT NOT NULL REFERENCES rehabilitation_cycles,
      hypothesis_id TEXT NOT NULL REFERENCES improvement_hypotheses, model_id TEXT NOT NULL REFERENCES models,
      parent_version INTEGER NOT NULL, strategy TEXT NOT NULL, config TEXT NOT NULL, config_hash TEXT NOT NULL,
      training_cutoff_ms INTEGER NOT NULL, data_dependencies TEXT NOT NULL, software TEXT NOT NULL,
      seed TEXT NOT NULL, family_size INTEGER NOT NULL, status TEXT NOT NULL, verdict TEXT NOT NULL,
      verdict_reason TEXT, created_ms INTEGER NOT NULL, provenance TEXT NOT NULL, shadow_start_ms INTEGER,
      UNIQUE(model_id, parent_version, config_hash, training_cutoff_ms));
    CREATE INDEX ix_cand_model ON candidates(model_id, created_ms);
    CREATE TABLE candidate_lineage(
      candidate_id TEXT PRIMARY KEY REFERENCES candidates, parent_ref TEXT NOT NULL, parent_kind TEXT NOT NULL,
      sibling_index INTEGER NOT NULL);
    CREATE TABLE candidate_artifacts(
      candidate_id TEXT NOT NULL REFERENCES candidates, kind TEXT NOT NULL, body TEXT NOT NULL, sha256 TEXT NOT NULL,
      created_ms INTEGER NOT NULL, PRIMARY KEY(candidate_id, kind));
    CREATE TABLE dataset_references(
      dataset_id TEXT PRIMARY KEY, source TEXT NOT NULL, description TEXT NOT NULL, first_slot INTEGER,
      last_slot INTEGER, n INTEGER, fingerprint TEXT NOT NULL, created_ms INTEGER NOT NULL);
    CREATE TABLE holdout_exposures(
      exposure_id INTEGER PRIMARY KEY, model_id TEXT NOT NULL, first_slot INTEGER NOT NULL, last_slot INTEGER NOT NULL,
      purpose TEXT NOT NULL, ref TEXT NOT NULL, at_ms INTEGER NOT NULL,
      UNIQUE(model_id, first_slot, last_slot, purpose, ref));
    CREATE TABLE historical_backtests(
      candidate_id TEXT NOT NULL REFERENCES candidates, period TEXT NOT NULL, n INTEGER, result TEXT NOT NULL,
      passed INTEGER NOT NULL, protocol TEXT NOT NULL, at_ms INTEGER NOT NULL, PRIMARY KEY(candidate_id, period));
    CREATE TABLE walk_forward_results(
      candidate_id TEXT NOT NULL REFERENCES candidates, fold INTEGER NOT NULL, result TEXT NOT NULL,
      protocol TEXT NOT NULL, at_ms INTEGER NOT NULL, PRIMARY KEY(candidate_id, fold));
    CREATE TABLE shadow_predictions(
      candidate_id TEXT NOT NULL REFERENCES candidates, slot INTEGER NOT NULL, registered_ms INTEGER NOT NULL,
      target_open_ms INTEGER NOT NULL, parent_version INTEGER NOT NULL, p_parent REAL NOT NULL,
      p_candidate REAL NOT NULL, p_baseline REAL NOT NULL, abstained INTEGER NOT NULL, features_digest TEXT,
      regime TEXT, PRIMARY KEY(candidate_id, slot));
    CREATE TABLE shadow_outcomes(
      candidate_id TEXT NOT NULL, slot INTEGER NOT NULL, y INTEGER NOT NULL, settled_ms INTEGER NOT NULL,
      pay TEXT, PRIMARY KEY(candidate_id, slot),
      FOREIGN KEY(candidate_id, slot) REFERENCES shadow_predictions(candidate_id, slot));
    CREATE TABLE missed_opportunities(
      candidate_id TEXT NOT NULL REFERENCES candidates, slot INTEGER NOT NULL, reason TEXT NOT NULL,
      recorded_ms INTEGER NOT NULL, PRIMARY KEY(candidate_id, slot));
    CREATE TABLE statistical_reviews(
      review_id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES candidates, protocol TEXT NOT NULL,
      window_start_ms INTEGER NOT NULL, window_end_ms INTEGER NOT NULL, body TEXT NOT NULL, verdict TEXT NOT NULL,
      reviewed_ms INTEGER NOT NULL, UNIQUE(candidate_id, window_start_ms));
    CREATE TABLE paired_evaluations(
      candidate_id TEXT NOT NULL REFERENCES candidates, comparator TEXT NOT NULL, review_id TEXT NOT NULL,
      result TEXT NOT NULL, PRIMARY KEY(candidate_id, comparator, review_id));
    CREATE TABLE promotion_decisions(
      decision_id INTEGER PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES candidates, level INTEGER NOT NULL,
      decision TEXT NOT NULL, reason TEXT NOT NULL, evidence_ref TEXT, decided_ms INTEGER NOT NULL,
      production_activation INTEGER NOT NULL DEFAULT 0 CHECK(production_activation = 0),
      UNIQUE(candidate_id, level));
    CREATE TABLE rejection_reasons(
      candidate_id TEXT NOT NULL REFERENCES candidates, stage TEXT NOT NULL, code TEXT NOT NULL, detail TEXT,
      at_ms INTEGER NOT NULL, PRIMARY KEY(candidate_id, stage, code));
    CREATE TABLE research_memory(
      memory_id TEXT PRIMARY KEY, family TEXT NOT NULL, asset TEXT, weakness TEXT NOT NULL, intervention TEXT NOT NULL,
      regime TEXT, outcome TEXT NOT NULL, evidence_n INTEGER NOT NULL, conclusion TEXT NOT NULL, status TEXT NOT NULL,
      candidate_id TEXT, model_id TEXT, created_ms INTEGER NOT NULL, reconsidered_reason TEXT, reconsidered_ms INTEGER,
      UNIQUE(candidate_id, intervention));
    CREATE INDEX ix_mem ON research_memory(family, weakness, intervention);
    CREATE TABLE resource_usage(
      usage_id INTEGER PRIMARY KEY, run_id INTEGER, at_ms INTEGER NOT NULL, cpu_s REAL, rss_mb REAL, loadavg REAL,
      free_disk_mb REAL, free_mem_mb REAL, db_mb REAL, decision TEXT);
    CREATE TABLE incidents(
      incident_id INTEGER PRIMARY KEY, kind TEXT NOT NULL, ref TEXT, detail TEXT NOT NULL, first_ms INTEGER NOT NULL,
      last_ms INTEGER NOT NULL, count INTEGER NOT NULL DEFAULT 1, resolved_ms INTEGER, UNIQUE(kind, ref, detail));
    CREATE TABLE audit_events(
      event_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, kind TEXT NOT NULL, ref TEXT, detail TEXT,
      provenance TEXT NOT NULL DEFAULT 'AUTONOMOUS');
    CREATE INDEX ix_audit_at ON audit_events(at_ms);
    CREATE TABLE task_state(
      task TEXT PRIMARY KEY, last_started_ms INTEGER, last_finished_ms INTEGER, last_status TEXT, detail TEXT);
    CREATE TABLE manual_actions(
      action_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, ref TEXT, detail TEXT NOT NULL,
      provenance TEXT NOT NULL CHECK(provenance IN ('MANUAL','MANUALLY_ASSISTED')));
    """
    triggers = []
    # Immutable evidence: no update/delete of predictions, outcomes, completed reviews, tests or lineage.
    for table in ("shadow_predictions", "shadow_outcomes", "statistical_reviews", "historical_backtests",
                  "walk_forward_results", "candidate_lineage", "candidate_artifacts", "paired_evaluations",
                  "validation_protocols", "dataset_references", "missed_opportunities", "improvement_hypotheses",
                  "diagnoses", "audit_events", "holdout_exposures"):
        for op in ("UPDATE", "DELETE"):
            if table == "improvement_hypotheses" and op == "UPDATE":
                continue  # only the status column changes; guarded below
            triggers.append(f"CREATE TRIGGER {table}_no_{op.lower()} BEFORE {op} ON {table} "
                            f"BEGIN SELECT RAISE(ABORT, '{table} is immutable'); END;")
    triggers.append("CREATE TRIGGER hypothesis_criteria_frozen BEFORE UPDATE ON improvement_hypotheses "
               "WHEN OLD.modification IS NOT NEW.modification OR OLD.expected IS NOT NEW.expected "
               "OR OLD.primary_metric IS NOT NEW.primary_metric OR OLD.secondary_metrics IS NOT NEW.secondary_metrics "
               "OR OLD.invalidation IS NOT NEW.invalidation OR OLD.required_n IS NOT NEW.required_n "
               "OR OLD.criteria_digest IS NOT NEW.criteria_digest OR OLD.protocol IS NOT NEW.protocol "
               "BEGIN SELECT RAISE(ABORT, 'success criteria cannot change after registration'); END;")
    triggers.append("CREATE TRIGGER candidate_config_frozen BEFORE UPDATE ON candidates "
               "WHEN OLD.config IS NOT NEW.config OR OLD.config_hash IS NOT NEW.config_hash OR OLD.strategy IS NOT NEW.strategy "
               "OR OLD.model_id IS NOT NEW.model_id OR OLD.parent_version IS NOT NEW.parent_version "
               "OR OLD.training_cutoff_ms IS NOT NEW.training_cutoff_ms OR OLD.seed IS NOT NEW.seed "
               "BEGIN SELECT RAISE(ABORT, 'candidate configuration is immutable'); END;")
    triggers.append("CREATE TRIGGER candidate_no_delete BEFORE DELETE ON candidates "
               "BEGIN SELECT RAISE(ABORT, 'candidates are never deleted'); END;")
    triggers.append("CREATE TRIGGER candidate_verdict_final BEFORE UPDATE OF verdict ON candidates "
               "WHEN OLD.verdict IN ('REHABILITATION_SUCCESSFUL','REHABILITATION_REJECTED','HISTORICAL_SCREEN_FAILED',"
               "'WALK_FORWARD_FAILED','INTEGRITY_FAILURE') AND NEW.verdict IS NOT OLD.verdict "
               "BEGIN SELECT RAISE(ABORT, 'terminal verdict cannot change'); END;")
    return sql + "\n".join(triggers)


@migration
def m002_correction_evolution():
    """Additive: structured failure memory, explicit experiment identity, follow-up lineage and measurable research pauses.
    Nothing existing is altered; every new table is append-only."""
    sql = """
    CREATE TABLE memory_context(
      memory_id TEXT PRIMARY KEY REFERENCES research_memory(memory_id), config_hash TEXT, labeled_total INTEGER, last_slot INTEGER,
      evidence_digest TEXT, regime_context TEXT NOT NULL, policy TEXT NOT NULL, recorded_ms INTEGER NOT NULL);
    CREATE TABLE failure_analyses(
      analysis_id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL UNIQUE REFERENCES candidates, model_id TEXT NOT NULL,
      parent_version INTEGER NOT NULL, hypothesis_id TEXT, failure_class TEXT NOT NULL, stage TEXT NOT NULL,
      evidence_kind TEXT NOT NULL, detail TEXT NOT NULL, recommended TEXT NOT NULL, policy TEXT NOT NULL, created_ms INTEGER NOT NULL);
    CREATE TABLE experiment_registry(
      experiment_id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL UNIQUE REFERENCES candidates, model_id TEXT NOT NULL,
      parent_version INTEGER NOT NULL, config_hash TEXT NOT NULL, hypothesis_key TEXT NOT NULL, regime_key TEXT NOT NULL,
      epoch INTEGER NOT NULL, evidence_digest TEXT NOT NULL, labeled_total INTEGER, training_cutoff_ms INTEGER NOT NULL,
      origin TEXT NOT NULL, proposal_id TEXT, created_ms INTEGER NOT NULL,
      UNIQUE(model_id, parent_version, config_hash, hypothesis_key, regime_key, epoch));
    CREATE TABLE followup_links(
      candidate_id TEXT PRIMARY KEY REFERENCES candidates, follows_candidate_id TEXT NOT NULL REFERENCES candidates,
      analysis_id TEXT NOT NULL REFERENCES failure_analyses, mechanism TEXT NOT NULL, depth INTEGER NOT NULL, created_ms INTEGER NOT NULL);
    CREATE TABLE research_pauses(
      pause_id TEXT PRIMARY KEY, model_id TEXT NOT NULL, version INTEGER NOT NULL, reason_class TEXT NOT NULL, reason TEXT NOT NULL,
      labeled_total INTEGER, reconsideration TEXT NOT NULL, opened_ms INTEGER NOT NULL);
    CREATE INDEX ix_pause_model ON research_pauses(model_id, version, opened_ms);
    """
    triggers = []
    for table in ("memory_context", "failure_analyses", "experiment_registry", "followup_links", "research_pauses"):
        for op in ("UPDATE", "DELETE"):
            triggers.append(f"CREATE TRIGGER {table}_no_{op.lower()} BEFORE {op} ON {table} "
                            f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END;")
    return sql + "\n".join(triggers)


@migration
def m003_specialist_feedback():
    """Additive: the intake of specialist feedback from promotion-lab and a record of each time it informed a cycle. Both tables are append-only."""
    sql = """
    CREATE TABLE feedback_intake(
      feedback_key TEXT PRIMARY KEY, knowledge_id INTEGER, specialist_function TEXT, cause TEXT, disposition TEXT NOT NULL, reason TEXT NOT NULL,
      codes TEXT NOT NULL, scope TEXT NOT NULL, evidence_digest TEXT NOT NULL, expires_ms INTEGER, at_ms INTEGER NOT NULL);
    CREATE TABLE feedback_consumption(
      consumption_id INTEGER PRIMARY KEY, feedback_key TEXT NOT NULL REFERENCES feedback_intake, cycle_id TEXT NOT NULL, model_id TEXT NOT NULL,
      outcome TEXT NOT NULL, diagnosis_code TEXT, reason TEXT NOT NULL, at_ms INTEGER NOT NULL, UNIQUE(feedback_key, cycle_id));
    """
    triggers = []
    for table in ("feedback_intake", "feedback_consumption"):
        for op in ("UPDATE", "DELETE"):
            triggers.append(f"CREATE TRIGGER {table}_no_{op.lower()} BEFORE {op} ON {table} "
                            f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END;")
    return sql + "\n".join(triggers)


@migration
def m004_feedback_events():
    """Additive: what became of a piece of specialist feedback after it was corroborated (a candidate was proposed, or none was and why). Append-only, and written only while the operator
    switch for specialist feedback exists. Prepared for deployment; not executed by the developer."""
    sql = """
    CREATE TABLE feedback_events(
      event_id INTEGER PRIMARY KEY, feedback_key TEXT NOT NULL REFERENCES feedback_intake, cycle_id TEXT NOT NULL, model_id TEXT NOT NULL, state TEXT NOT NULL,
      reason TEXT NOT NULL, reference TEXT, at_ms INTEGER NOT NULL, UNIQUE(feedback_key, cycle_id, state));
    """
    triggers = [f"CREATE TRIGGER feedback_events_no_{op.lower()} BEFORE {op} ON feedback_events BEGIN SELECT RAISE(ABORT, 'feedback_events is append-only'); END;" for op in ("UPDATE", "DELETE")]
    return sql + "\n".join(triggers)


@contextmanager
def read_only(path, timeout=0.25):
    """Open a protected database strictly read-only with short waits and no long transaction."""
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
    """Open/migrate the engine's own database (WAL). Refuses protected research database paths."""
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
    try:
        migrate(db)
    except BaseException:
        db.close()                      # a refused migration must not leave the file open
        raise
    return db


def schema_version(db):
    return db.execute("PRAGMA user_version").fetchone()[0]


# Components this module may be authorised to migrate. Promotion serves two independent databases (production and the correction sandbox); the session's database identity tells them apart.
_GUARD_COMPONENTS = ("rehabilitation",)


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


def migrate(db):
    current = schema_version(db)
    _pending_guard(db, [current] if current else [], len(MIGRATIONS))
    if current > len(MIGRATIONS):
        raise RuntimeError("database schema is newer than this engine")
    for number, fn in enumerate(MIGRATIONS[current:], start=current + 1):
        script = fn()
        try:
            db.executescript(f"BEGIN IMMEDIATE;\n{script}\nPRAGMA user_version={number};\nCOMMIT;")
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
               (now, kind, ref, dump(detail) if not isinstance(detail, str) else detail, provenance))


def incident(db, now, kind, ref, detail):
    db.execute("INSERT INTO incidents(kind,ref,detail,first_ms,last_ms) VALUES(?,?,?,?,?) "
               "ON CONFLICT(kind,ref,detail) DO UPDATE SET last_ms=excluded.last_ms,count=count+1,resolved_ms=NULL",
               (kind, ref or "", detail, now, now))
