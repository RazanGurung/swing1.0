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



EV_IMMUTABLE = ("ev_groups", "ev_lineage", "ev_events", "ev_resolutions", "ev_proposals", "ev_memory", "ev_method_events", "ev_commitments", "ev_block_scores", "ev_exposure", "ev_provenance")


def m002():
    """Closed-loop evolution metadata. Additive and append-only: no existing table is altered, and nothing here copies market data or a source ledger. A failure record in pm_failures is
    never edited; its disposition is a LINKED row in ev_resolutions, written by this database's owner (the controller)."""
    return """
    CREATE TABLE ev_groups(group_id TEXT PRIMARY KEY, signature TEXT NOT NULL UNIQUE, root_cause TEXT NOT NULL, diagnosis TEXT NOT NULL, members TEXT NOT NULL, created_ms INTEGER NOT NULL);
    CREATE TABLE ev_lineage(research_id TEXT PRIMARY KEY, root_research_id TEXT NOT NULL, parent_research_id TEXT, parent_candidate_id TEXT, candidate_id TEXT, generation INTEGER NOT NULL,
      hypothesis_id TEXT, source_engine TEXT NOT NULL, target_engine TEXT NOT NULL, failure_class TEXT, parameter_digest TEXT, training_digest TEXT, evaluation_protocol TEXT,
      created_ms INTEGER NOT NULL, available_ms INTEGER, evaluated_ms INTEGER, next_eligible_ms INTEGER, status TEXT NOT NULL, evidence_class TEXT NOT NULL, origin TEXT NOT NULL,
      family TEXT, group_id TEXT, body TEXT NOT NULL);
    CREATE TABLE ev_events(event_id INTEGER PRIMARY KEY, research_id TEXT NOT NULL REFERENCES ev_lineage, status TEXT NOT NULL, at_ms INTEGER NOT NULL, detail TEXT, idem TEXT NOT NULL,
      UNIQUE(research_id, idem));
    CREATE TABLE ev_resolutions(resolution_id INTEGER PRIMARY KEY, failure_id INTEGER NOT NULL REFERENCES pm_failures, disposition TEXT NOT NULL, group_id TEXT, research_id TEXT,
      detail TEXT NOT NULL, at_ms INTEGER NOT NULL, UNIQUE(failure_id, disposition));
    CREATE TABLE ev_proposals(proposal_id TEXT PRIMARY KEY, research_id TEXT NOT NULL REFERENCES ev_lineage, changes TEXT NOT NULL, path TEXT NOT NULL, published_ms INTEGER NOT NULL, body TEXT NOT NULL);
    CREATE TABLE ev_memory(memory_id INTEGER PRIMARY KEY, kind TEXT NOT NULL, key TEXT NOT NULL, family TEXT, outcome TEXT NOT NULL, reason TEXT NOT NULL, reconsider TEXT, ref TEXT, at_ms INTEGER NOT NULL,
      UNIQUE(kind, key, outcome));
    CREATE TABLE ev_method_events(event_id INTEGER PRIMARY KEY, experiment_id TEXT NOT NULL, method_id TEXT NOT NULL, status TEXT NOT NULL, reason TEXT NOT NULL, at_ms INTEGER NOT NULL, detail TEXT,
      UNIQUE(experiment_id, method_id, status, at_ms));
    CREATE TABLE ev_commitments(commitment_id TEXT PRIMARY KEY, experiment_id TEXT NOT NULL, block INTEGER NOT NULL, method_id TEXT NOT NULL, params TEXT NOT NULL, training_digest TEXT NOT NULL,
      training_cutoff INTEGER, n_train INTEGER NOT NULL, selection TEXT NOT NULL, evidence_class TEXT NOT NULL, created_ms INTEGER NOT NULL, UNIQUE(experiment_id, block));
    CREATE TABLE ev_block_scores(experiment_id TEXT NOT NULL, block INTEGER NOT NULL, method_id TEXT NOT NULL, n INTEGER NOT NULL, metrics TEXT NOT NULL, at_ms INTEGER NOT NULL,
      PRIMARY KEY(experiment_id, block, method_id));
    CREATE TABLE ev_exposure(exposure_id INTEGER PRIMARY KEY, experiment_id TEXT NOT NULL, range_start INTEGER NOT NULL, range_end INTEGER NOT NULL, role TEXT NOT NULL, purpose TEXT NOT NULL,
      at_ms INTEGER NOT NULL, UNIQUE(experiment_id, range_start, range_end, role));
    CREATE TABLE ev_provenance(provenance_id INTEGER PRIMARY KEY, research_id TEXT NOT NULL, stage TEXT NOT NULL, origin TEXT NOT NULL CHECK(origin IN ('AUTONOMOUS','MANUAL','MANUALLY_ASSISTED','HISTORICAL_RECONSTRUCTION','UNKNOWN')),
      ref TEXT, at_ms INTEGER NOT NULL, UNIQUE(research_id, stage));
    CREATE INDEX ix_ev_res_f ON ev_resolutions(failure_id, resolution_id);
    CREATE INDEX ix_ev_evt_r ON ev_events(research_id, event_id);
    """


EV3_IMMUTABLE = ("ev_studies", "ev_study_findings")


def m003():
    """Read-only historical study registry. A study is identified by the digest of what was read, never by where it lives; its rows are not copied here (only digests, counts and the
    findings derived from them). Append-only: a study that is read again with a different digest is refused, not overwritten."""
    return """
    CREATE TABLE ev_studies(study_id TEXT PRIMARY KEY, kind TEXT NOT NULL, source_digest TEXT NOT NULL, chain TEXT, population_digest TEXT NOT NULL, n INTEGER NOT NULL, first_slot INTEGER NOT NULL,
      last_slot INTEGER NOT NULL, sealed_from INTEGER, evidence_class TEXT NOT NULL, scope TEXT NOT NULL, selection_exposed INTEGER NOT NULL CHECK(selection_exposed IN (0,1)), ingested_ms INTEGER NOT NULL, body TEXT NOT NULL);
    CREATE TABLE ev_study_findings(finding_id TEXT PRIMARY KEY, study_id TEXT NOT NULL REFERENCES ev_studies, problem_key TEXT NOT NULL, root_cause TEXT NOT NULL, research_id TEXT,
      calibration TEXT NOT NULL, financial TEXT NOT NULL, body TEXT NOT NULL, at_ms INTEGER NOT NULL, UNIQUE(study_id, problem_key));
    """


EV4_IMMUTABLE = ("ev_experiment_requests", "ev_experiment_results")


def m004():
    """Historical experiment requests and results. A request is identified by the digest of what it asks (never by its name); a result is appended, never edited. The experiment itself runs in
    the replay engine; this records that it was asked for, by whom (origin), why (parent question and failure) and what came back."""
    return """
    CREATE TABLE ev_experiment_requests(experiment_id TEXT PRIMARY KEY, research_id TEXT, source_question_id TEXT, parent_failure_id INTEGER, origin TEXT NOT NULL, request_digest TEXT NOT NULL UNIQUE,
      population_digest TEXT, request TEXT NOT NULL, created_ms INTEGER NOT NULL);
    CREATE TABLE ev_experiment_results(result_id INTEGER PRIMARY KEY, experiment_id TEXT NOT NULL REFERENCES ev_experiment_requests, status TEXT NOT NULL, at_ms INTEGER NOT NULL, response TEXT NOT NULL,
      UNIQUE(experiment_id, status));
    """


EV5_IMMUTABLE = ("ev_evidence_quarantine",)


def m005():
    """Rows kept out of learning because they repeated an observation already admitted, or contradicted another version of it. Append-only; the source is never edited."""
    return """
    CREATE TABLE ev_evidence_quarantine(experiment_id TEXT NOT NULL, kind TEXT NOT NULL, block INTEGER NOT NULL, slot INTEGER, asset TEXT, row_digest TEXT NOT NULL, explanation TEXT NOT NULL, at_ms INTEGER NOT NULL,
      PRIMARY KEY(experiment_id, kind, block, row_digest));
    """


EV6_IMMUTABLE = ("ev_integrity_findings", "ev_integrity_events", "ev_integrity_census", "ev_integrity_supersessions", "ev_study_population")


def m006():
    """Evidence-integrity investigations. A finding is identified by (component, kind, subject), so a problem that returns is the SAME finding reopened, never a new unrelated one. Everything is
    append-only: the current state of a finding is its latest event, a correction never rewrites the original evidence, and a corrected interpretation is a superseding row that names the original."""
    return """
    CREATE TABLE ev_integrity_findings(finding_id TEXT PRIMARY KEY, component TEXT NOT NULL, kind TEXT NOT NULL, subject TEXT NOT NULL, severity TEXT NOT NULL, first_ms INTEGER NOT NULL, body TEXT NOT NULL,
      UNIQUE(component, kind, subject));
    CREATE TABLE ev_integrity_events(event_id INTEGER PRIMARY KEY, finding_id TEXT NOT NULL REFERENCES ev_integrity_findings, state TEXT NOT NULL, at_ms INTEGER NOT NULL, detail TEXT, idem TEXT NOT NULL,
      UNIQUE(finding_id, idem));
    CREATE TABLE ev_integrity_census(component TEXT NOT NULL, at_ms INTEGER NOT NULL, raw INTEGER, unique_observations INTEGER, unique_opportunities INTEGER, independent INTEGER, reported INTEGER,
      body TEXT NOT NULL, PRIMARY KEY(component, at_ms));
    CREATE TABLE ev_integrity_supersessions(supersession_id INTEGER PRIMARY KEY, finding_id TEXT NOT NULL REFERENCES ev_integrity_findings, subject_kind TEXT NOT NULL, subject_id TEXT NOT NULL,
      original_digest TEXT NOT NULL, corrected TEXT NOT NULL, reason TEXT NOT NULL, at_ms INTEGER NOT NULL, UNIQUE(finding_id, original_digest, corrected));
    CREATE TABLE ev_study_population(study_id TEXT NOT NULL REFERENCES ev_studies, asset TEXT NOT NULL, slot INTEGER NOT NULL, PRIMARY KEY(study_id, asset, slot));
    """


def m007():
    """Failure-memory synchronisation, question lifecycle, reusable research knowledge and behavioural screens of challengers. All append-only and additive: nothing here edits a record another
    component owns. ev_sync_failures maps an upstream failure to what this workspace holds (its identity is the upstream candidate, classification and a content digest, never an increasing id);
    ev_sync_conflicts quarantines a record that disagrees with what the workspace already holds. ev_question_events and ev_question_links are DERIVED lifecycle facts: a link states whether it is
    EXPLICIT (a record names the other) or INFERRED, and an inferred link is never presented as recorded. ev_knowledge keeps what a failed experiment taught, as scoped, expiring findings that are
    research knowledge only: they are not decision rules and never count as trading improvement."""
    return """
    CREATE TABLE ev_sync_runs(run_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, source_id TEXT NOT NULL, status TEXT NOT NULL, report TEXT NOT NULL);
    CREATE TABLE ev_sync_failures(sync_id INTEGER PRIMARY KEY, source_id TEXT NOT NULL, upstream_failure_id INTEGER, upstream_candidate_id TEXT NOT NULL, classification TEXT NOT NULL,
      content_digest TEXT NOT NULL, local_failure_id INTEGER, state TEXT NOT NULL, at_ms INTEGER NOT NULL, UNIQUE(source_id, upstream_candidate_id, classification));
    CREATE TABLE ev_sync_conflicts(conflict_id INTEGER PRIMARY KEY, source_id TEXT NOT NULL, upstream_candidate_id TEXT NOT NULL, classification TEXT NOT NULL, local_digest TEXT, upstream_digest TEXT NOT NULL,
      reason TEXT NOT NULL, at_ms INTEGER NOT NULL, UNIQUE(source_id, upstream_candidate_id, classification, upstream_digest));
    CREATE TABLE ev_question_events(event_id INTEGER PRIMARY KEY, question_id TEXT NOT NULL, state TEXT NOT NULL, component TEXT NOT NULL, detail TEXT NOT NULL, at_ms INTEGER NOT NULL, idem TEXT NOT NULL,
      UNIQUE(question_id, idem));
    CREATE TABLE ev_question_links(link_id INTEGER PRIMARY KEY, question_id TEXT NOT NULL, kind TEXT NOT NULL, ref TEXT NOT NULL, basis TEXT NOT NULL, at_ms INTEGER NOT NULL, UNIQUE(question_id, kind, ref));
    CREATE TABLE ev_knowledge(knowledge_id INTEGER PRIMARY KEY, kind TEXT NOT NULL, key TEXT NOT NULL, scope TEXT NOT NULL, statement TEXT NOT NULL, confidence TEXT NOT NULL, limitations TEXT NOT NULL,
      evidence TEXT NOT NULL, expires_ms INTEGER, reconsider TEXT NOT NULL, at_ms INTEGER NOT NULL, UNIQUE(kind, key));
    CREATE TABLE ev_behavior_screens(screen_id INTEGER PRIMARY KEY, candidate_key TEXT NOT NULL, population_digest TEXT NOT NULL, pathway TEXT NOT NULL, report TEXT NOT NULL, at_ms INTEGER NOT NULL,
      UNIQUE(candidate_key, population_digest, pathway));
    """


def m008():
    """Reconsideration of closed questions on material new independent evidence. Append-only: every decision keeps the previous and new evidence digest, the counts, the reason and the budget left."""
    return """
    CREATE TABLE ev_reconsiderations(reconsideration_id INTEGER PRIMARY KEY, question_id TEXT NOT NULL, outcome TEXT NOT NULL, previous_digest TEXT, new_digest TEXT NOT NULL,
      previous_independent INTEGER, new_independent INTEGER NOT NULL, added INTEGER, reason TEXT NOT NULL, budget_remaining INTEGER NOT NULL, criteria TEXT NOT NULL, at_ms INTEGER NOT NULL,
      UNIQUE(question_id, new_digest, outcome));
    """


EV7_IMMUTABLE = ("ev_sync_runs", "ev_sync_failures", "ev_sync_conflicts", "ev_question_events", "ev_question_links", "ev_knowledge", "ev_behavior_screens")
EV8_IMMUTABLE = ("ev_reconsiderations",)
MIGRATIONS = {1: m001, 2: m002, 3: m003, 4: m004, 5: m005, 6: m006, 7: m007, 8: m008}
TRIGGERED = {1: IMMUTABLE, 2: EV_IMMUTABLE, 3: EV3_IMMUTABLE, 4: EV4_IMMUTABLE, 5: EV5_IMMUTABLE, 6: EV6_IMMUTABLE, 7: EV7_IMMUTABLE, 8: EV8_IMMUTABLE}


MiB = 1024 ** 2
DEFAULT_SNAPSHOT_BYTES = 32 * MiB
# Per-source ceilings for the read-only fallback snapshot, keyed by the source file's name. The leverage database is larger than the general ceiling; the deployed Ubuntu correction
# adapter raises its own ceiling to 128 MiB for it. The ceiling is bounded and explicit on purpose: growth past it is a RECOVERABLE condition that names the size and the limit
# (SnapshotLimitExceeded), not an unexplained interruption, and the answer is a bounded query or a supported consistent copy, never a silently larger memory limit.
SNAPSHOT_LIMITS = {"leverage.db": 128 * MiB}


class SourceUnavailable(sqlite3.OperationalError):
    """A read-only source that cannot be read RIGHT NOW. Always recoverable: retry later, never treated as 'no data'. `kind` says why; `detail` carries the numbers."""
    kind = "SOURCE_UNAVAILABLE"

    def __init__(self, message, **detail):
        super().__init__(message)
        self.detail = detail


class SnapshotLimitExceeded(SourceUnavailable):
    kind = "SNAPSHOT_LIMIT_EXCEEDED"


class SourceNotQuiescent(SourceUnavailable):
    kind = "PENDING_JOURNAL_OR_WAL"


class SourceChanged(SourceUnavailable):
    kind = "SOURCE_CHANGED_WHILE_COPYING"


def snapshot_limit(path, override=None):
    return int(override) if override else SNAPSHOT_LIMITS.get(Path(path).name, DEFAULT_SNAPSHOT_BYTES)


def snapshot(path, uri, limit):
    """The bounded in-memory copy of a read-only source that cannot be opened in place. Raises a RECOVERABLE SourceUnavailable (never returns partial data) when the file is larger than `limit`,
    has a pending journal or WAL, or changes while it is copied. The source is never written."""
    path = Path(path)

    def clean():
        st = path.stat()
        if st.st_size > limit:
            raise SnapshotLimitExceeded(f"snapshot limit: {path.name} is {st.st_size} bytes, the bounded snapshot ceiling is {limit}", size=st.st_size, limit=limit, source=path.name)
        for ext in ("-journal", "-wal"):
            f = Path(str(path) + ext)
            if f.exists() and f.stat().st_size:
                raise SourceNotQuiescent(f"pending journal: {f.name} holds {f.stat().st_size} bytes the snapshot cannot include", size=f.stat().st_size, source=path.name)
        return st.st_ino, st.st_size, st.st_ctime_ns
    before = clean()
    src = sqlite3.connect(uri + "&immutable=1", uri=True)
    db = sqlite3.connect(":memory:", isolation_level=None)
    try:
        src.backup(db)
    finally:
        src.close()
    if before != clean():
        db.close()
        raise SourceChanged("source changed while it was being copied", source=path.name)
    return db


def open_db(path, readonly=False, max_snapshot_bytes=None):
    path = Path(path)
    if readonly:
        # Reconciled from the deployed Ubuntu release (20261228T223517Z): a source database that cannot be opened read-only because of a stale journal is read through a
        # bounded in-memory snapshot (<= its ceiling, no pending journal or WAL, unchanged while copied); anything else is a RECOVERABLE SourceUnavailable. The source is never written.
        uri = path.resolve().as_uri() + "?mode=ro"
        limit = snapshot_limit(path, max_snapshot_bytes)
        db = sqlite3.connect(uri, uri=True, timeout=.3, isolation_level=None)
        try:
            db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        except sqlite3.Error as err:
            db.close()                                       # also releases the handle when the file is not a database (Windows cannot unlink an open file)
            if not (isinstance(err, sqlite3.OperationalError) and "readonly" in str(err)):
                raise
            db = snapshot(path, uri, limit)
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


# Components this module may be authorised to migrate. Promotion serves two independent databases (production and the correction sandbox); the session's database identity tells them apart.
_GUARD_COMPONENTS = ("promotion", "promotion-sandbox")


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
        if v not in done:
            db.executescript("BEGIN;" + fn() + f"INSERT INTO schema_migrations VALUES({v},{int(now_ms)});" + triggers(TRIGGERED.get(v, ())) + "COMMIT;")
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
