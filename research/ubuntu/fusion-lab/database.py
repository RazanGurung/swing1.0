"""Fusion's own database (WAL, versioned migration, immutability triggers, leverage CHECK constraints at the database level).

Decisions, their inputs and alternatives, positions (original thesis and exit policy), ledger events, equity points, results, attributions, mistakes, reviews and
policy versions are append-only: a row is never updated or deleted. Corrections are new rows. A separate evaluator database holds the independent comparison."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

IMMUTABLE = ("fusion_protocols", "fusion_policies", "fusion_portfolios", "fusion_decisions", "fusion_decision_inputs", "fusion_alternatives", "fusion_engine_usage",
             "fusion_positions", "fusion_position_results", "fusion_ledger_events", "fusion_equity", "fusion_attributions", "fusion_counterfactuals", "fusion_mistakes",
             "fusion_candidate_events", "fusion_policy_events", "fusion_reviews", "fusion_input_snapshots")


IMMUTABLE_V3 = ("fusion_promotion_requests",)
IMMUTABLE_V2 = ("fusion_proposal_events", "fusion_decision_effects", "fusion_mistakes_v2", "fusion_candidate_origin")


def m002():
    """Additive: proposal receipts/lifecycle, causal decision-path results, versioned (v2) mistakes and candidate origin. Nothing in v1 is altered."""
    return """
    CREATE TABLE fusion_proposal_events(event_id INTEGER PRIMARY KEY, proposal_id TEXT NOT NULL, state TEXT NOT NULL, at_ms INTEGER NOT NULL, reason TEXT, body TEXT, source_ref TEXT,
      UNIQUE(proposal_id, state));
    CREATE INDEX ix_prop_state ON fusion_proposal_events(proposal_id, event_id);
    CREATE TABLE fusion_decision_effects(effect_id TEXT PRIMARY KEY, decision_id TEXT NOT NULL REFERENCES fusion_decisions, change_digest TEXT NOT NULL, classification TEXT NOT NULL,
      effect TEXT, first_blocker TEXT, body TEXT NOT NULL, at_ms INTEGER NOT NULL, UNIQUE(decision_id, change_digest));
    CREATE TABLE fusion_mistakes_v2(decision_id TEXT NOT NULL REFERENCES fusion_decisions, category TEXT NOT NULL, learning_version TEXT NOT NULL, pattern TEXT NOT NULL, measure REAL,
      detail TEXT, at_ms INTEGER NOT NULL, PRIMARY KEY(decision_id, category, learning_version));
    CREATE TABLE fusion_candidate_origin(candidate_id TEXT PRIMARY KEY REFERENCES fusion_candidates, origin TEXT NOT NULL CHECK(origin IN ('PATTERN','PROPOSAL')), proposal_id TEXT, at_ms INTEGER NOT NULL);
    """


def m001():
    return """
    CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, applied_ms INTEGER NOT NULL);
    CREATE TABLE engine_runs(run_id INTEGER PRIMARY KEY, started_ms INTEGER NOT NULL, finished_ms INTEGER, status TEXT NOT NULL, error TEXT, trigger_source TEXT NOT NULL DEFAULT 'timer',
      software TEXT NOT NULL, protocol_sha TEXT NOT NULL, summary TEXT, mode TEXT);
    CREATE TABLE task_state(task TEXT PRIMARY KEY, last_started_ms INTEGER, last_finished_ms INTEGER, last_status TEXT, detail TEXT, last_success_ms INTEGER, completed_runs INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE source_health(source TEXT PRIMARY KEY, at_ms INTEGER NOT NULL, status TEXT NOT NULL, latest_source_ms INTEGER, detail TEXT);
    CREATE TABLE fusion_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE fusion_incidents(incident_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, kind TEXT NOT NULL, ref TEXT, detail TEXT, klass TEXT NOT NULL DEFAULT 'INFRASTRUCTURE',
      UNIQUE(kind, ref, detail));
    CREATE TABLE fusion_protocols(version TEXT PRIMARY KEY, sha256 TEXT NOT NULL, body TEXT NOT NULL, frozen_ms INTEGER NOT NULL);
    CREATE TABLE fusion_policies(policy_id TEXT PRIMARY KEY, params TEXT NOT NULL, params_hash TEXT NOT NULL UNIQUE, parent TEXT, created_ms INTEGER NOT NULL, note TEXT);
    CREATE TABLE fusion_policy_events(event_id INTEGER PRIMARY KEY, policy_id TEXT NOT NULL REFERENCES fusion_policies, at_ms INTEGER NOT NULL, event TEXT NOT NULL, detail TEXT);
    CREATE TABLE fusion_portfolios(portfolio_id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('PRIMARY','FROZEN','CHALLENGER','ABLATION')), policy_id TEXT NOT NULL REFERENCES fusion_policies,
      started_ms INTEGER NOT NULL, initial_equity_usd REAL NOT NULL CHECK(initial_equity_usd > 0), note TEXT);
    CREATE TABLE fusion_input_snapshots(snapshot_row INTEGER PRIMARY KEY, engine TEXT NOT NULL, asof_ms INTEGER NOT NULL, status TEXT NOT NULL, snapshot_id TEXT, generated_ms INTEGER, detail TEXT);

    CREATE TABLE fusion_decisions(decision_id TEXT PRIMARY KEY, portfolio_id TEXT NOT NULL REFERENCES fusion_portfolios, policy_id TEXT NOT NULL REFERENCES fusion_policies,
      asset TEXT NOT NULL, slot INTEGER NOT NULL, target_ms INTEGER NOT NULL,
      decided_ms INTEGER NOT NULL, registered_ms INTEGER NOT NULL, provenance TEXT NOT NULL CHECK(provenance IN ('PROSPECTIVE_SHADOW','HISTORICAL_RECONSTRUCTION')),
      action TEXT NOT NULL CHECK(action IN ('TRADE','NO_TRADE')), side INTEGER CHECK(side IN (-1,1)),
      leverage INTEGER NOT NULL CHECK(leverage >= 0 AND leverage <= 20), margin_usd REAL, risk_budget_usd REAL,
      p_fused REAL, uncertainty REAL, ev_usd REAL, score_usd REAL, regime TEXT, regime_fallback TEXT,
      central_p REAL, central_decision TEXT, central_leverage INTEGER, no_trade_reason TEXT,
      stages TEXT NOT NULL, body TEXT NOT NULL,
      CHECK((action='TRADE' AND leverage BETWEEN 1 AND 20 AND side IS NOT NULL AND margin_usd > 0) OR (action='NO_TRADE' AND leverage = 0)),
      UNIQUE(portfolio_id, asset, slot));
    CREATE INDEX ix_dec_time ON fusion_decisions(target_ms, portfolio_id);
    CREATE TABLE fusion_decision_inputs(decision_id TEXT NOT NULL REFERENCES fusion_decisions, member TEXT NOT NULL, p_original REAL NOT NULL, eligible INTEGER NOT NULL CHECK(eligible IN (0,1)),
      eligibility TEXT NOT NULL, rehab_level TEXT NOT NULL, weight REAL NOT NULL, exclusion_reason TEXT, PRIMARY KEY(decision_id, member));
    CREATE TABLE fusion_alternatives(decision_id TEXT NOT NULL REFERENCES fusion_decisions, leverage INTEGER NOT NULL CHECK(leverage >= 0 AND leverage <= 20), ev_usd REAL, risk_usd REAL,
      p_liquidation REAL, score_usd REAL, feasible INTEGER NOT NULL, rejection TEXT, chosen INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(decision_id, leverage));
    CREATE TABLE fusion_engine_usage(decision_id TEXT NOT NULL REFERENCES fusion_decisions, engine TEXT NOT NULL, status TEXT NOT NULL, used INTEGER NOT NULL CHECK(used IN (0,1)),
      fallback TEXT, influence TEXT, detail TEXT, PRIMARY KEY(decision_id, engine));

    CREATE TABLE fusion_positions(position_id TEXT PRIMARY KEY, decision_id TEXT NOT NULL UNIQUE REFERENCES fusion_decisions, portfolio_id TEXT NOT NULL REFERENCES fusion_portfolios,
      asset TEXT NOT NULL, side INTEGER NOT NULL CHECK(side IN (-1,1)), leverage INTEGER NOT NULL CHECK(leverage BETWEEN 1 AND 20), margin_usd REAL NOT NULL CHECK(margin_usd > 0),
      risk_budget_usd REAL, entry_ms INTEGER NOT NULL, horizon_ms INTEGER NOT NULL, exit_policy TEXT NOT NULL, entry_plan TEXT NOT NULL, thesis TEXT NOT NULL, spec TEXT NOT NULL, opened_ms INTEGER NOT NULL);
    CREATE TABLE fusion_position_results(position_id TEXT PRIMARY KEY REFERENCES fusion_positions, status TEXT NOT NULL CHECK(status IN ('SETTLED','LIQUIDATED','NOT_FILLED','UNRESOLVED')),
      net_pnl_usd REAL, gross_pnl_usd REAL, fees_usd REAL, funding_usd REAL, slippage_usd REAL, entry_px REAL, exit_px REAL, entry_actual_ms INTEGER, exit_ms INTEGER, exit_reason TEXT,
      mfe_usd REAL, mae_usd REAL, liquidated INTEGER NOT NULL CHECK(liquidated IN (0,1)), evidence TEXT NOT NULL, flags TEXT, settled_ms INTEGER NOT NULL, body TEXT NOT NULL);
    CREATE TABLE fusion_ledger_events(event_id INTEGER PRIMARY KEY, portfolio_id TEXT NOT NULL REFERENCES fusion_portfolios, position_id TEXT NOT NULL, at_ms INTEGER NOT NULL,
      kind TEXT NOT NULL CHECK(kind IN ('RESERVE_MARGIN','RELEASE_MARGIN','BOOK_PNL')), amount_usd REAL NOT NULL, detail TEXT, UNIQUE(position_id, kind));
    CREATE TABLE fusion_equity(portfolio_id TEXT NOT NULL REFERENCES fusion_portfolios, at_ms INTEGER NOT NULL, equity_usd REAL NOT NULL, cash_usd REAL NOT NULL, reserved_usd REAL NOT NULL,
      realized_usd REAL NOT NULL, unrealized_usd REAL, PRIMARY KEY(portfolio_id, at_ms));

    CREATE TABLE fusion_attributions(position_id TEXT PRIMARY KEY REFERENCES fusion_positions, at_ms INTEGER NOT NULL, body TEXT NOT NULL);
    CREATE TABLE fusion_counterfactuals(decision_id TEXT NOT NULL REFERENCES fusion_decisions, kind TEXT NOT NULL, leverage INTEGER, net_pnl_usd REAL, evidence TEXT NOT NULL, at_ms INTEGER NOT NULL,
      body TEXT, PRIMARY KEY(decision_id, kind, leverage));
    CREATE TABLE fusion_mistakes(mistake_id INTEGER PRIMARY KEY, decision_id TEXT NOT NULL REFERENCES fusion_decisions, portfolio_id TEXT NOT NULL, category TEXT NOT NULL
      CHECK(category IN ('DIRECTIONAL','MARKET_CONDITION','ENTRY','RISK','EXIT','OPPORTUNITY','INFRASTRUCTURE')), pattern TEXT NOT NULL, loss_usd REAL, detail TEXT, at_ms INTEGER NOT NULL,
      UNIQUE(decision_id, category));
    CREATE TABLE fusion_candidates(candidate_id TEXT PRIMARY KEY, policy_id TEXT NOT NULL REFERENCES fusion_policies, parent_policy TEXT NOT NULL, mutation TEXT NOT NULL, hypothesis TEXT NOT NULL,
      created_ms INTEGER NOT NULL, stage TEXT NOT NULL, status TEXT NOT NULL, portfolio_id TEXT);
    CREATE TABLE fusion_candidate_events(event_id INTEGER PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES fusion_candidates, at_ms INTEGER NOT NULL, stage TEXT NOT NULL, verdict TEXT NOT NULL,
      evidence_class TEXT NOT NULL, body TEXT NOT NULL);
    CREATE TABLE fusion_reviews(review_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, subject TEXT NOT NULL, versus TEXT NOT NULL, window TEXT NOT NULL, conclusion TEXT NOT NULL, body TEXT NOT NULL);
    """


def m003():
    """Additive: the receiver's append-only request ledger (authorisations and safety rollbacks written by the external promotion controller)."""
    return """
    CREATE TABLE fusion_promotion_requests(event_id INTEGER PRIMARY KEY, request_id TEXT NOT NULL, kind TEXT NOT NULL, state TEXT NOT NULL, at_ms INTEGER NOT NULL, reason TEXT, body TEXT,
      UNIQUE(request_id, state));
    CREATE INDEX ix_promo_req ON fusion_promotion_requests(request_id, event_id);
    """


def m004():
    """Additive: the Central Brain's reasoning layer. Model identities, deliberations, every inference attempt, validated assessments and syntheses. Append-only;
    a replaced model is a new row, so a changed digest can never inherit the trust of the version it replaced. One assessment per (deliberation, model identity, round)
    is enforced by the database, so recovery can never regenerate or double-count a completed assessment."""
    return """
    CREATE TABLE brain_models(model_key TEXT PRIMARY KEY, model_id TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL, digest TEXT NOT NULL, family TEXT NOT NULL,
      config TEXT NOT NULL, first_seen_ms INTEGER NOT NULL);
    CREATE TABLE brain_deliberations(deliberation_id TEXT PRIMARY KEY, packet_id TEXT NOT NULL, packet_digest TEXT NOT NULL, purpose TEXT NOT NULL, decision_cutoff_ms INTEGER,
      expires_ms INTEGER NOT NULL, config_digest TEXT NOT NULL, opened_ms INTEGER NOT NULL, packet TEXT NOT NULL, UNIQUE(packet_digest, config_digest));
    CREATE TABLE brain_inference_events(event_id INTEGER PRIMARY KEY, deliberation_id TEXT NOT NULL REFERENCES brain_deliberations, model_key TEXT, role TEXT, round INTEGER,
      kind TEXT NOT NULL, status TEXT, detail TEXT, input_tokens INTEGER, output_tokens INTEGER, seconds REAL, peak_mem_mb REAL, at_ms INTEGER NOT NULL);
    CREATE INDEX ix_brain_ev ON brain_inference_events(deliberation_id, event_id);
    CREATE TABLE brain_assessments(assessment_id TEXT PRIMARY KEY, deliberation_id TEXT NOT NULL REFERENCES brain_deliberations, model_key TEXT NOT NULL REFERENCES brain_models,
      role TEXT NOT NULL, round INTEGER NOT NULL, status TEXT NOT NULL, body TEXT NOT NULL, issues TEXT NOT NULL, late INTEGER NOT NULL CHECK(late IN (0,1)), at_ms INTEGER NOT NULL,
      UNIQUE(deliberation_id, model_key, round));
    CREATE TABLE brain_syntheses(deliberation_id TEXT PRIMARY KEY REFERENCES brain_deliberations, status TEXT NOT NULL, body TEXT NOT NULL, usable_for_decision INTEGER NOT NULL CHECK(usable_for_decision IN (0,1)), at_ms INTEGER NOT NULL);
    """


IMMUTABLE_V4 = ("brain_models", "brain_deliberations", "brain_inference_events", "brain_assessments", "brain_syntheses")


def m005():
    """Additive: post-decision reflection, specialist accountability and the Central Brain's own persistent skills. Everything is append-only. A reflection and a specialist outcome are
    keyed by (decision, learning version), so a revised method writes new rows beside the old ones instead of editing them. A skill version is immutable and a skill's state is the last
    of its events, so lineage, rejection and suspension are history that can never be rewritten. A rejected specification stays in brain_skill_versions (unique digest), which is
    how the system remembers what it already tried."""
    return """
    CREATE TABLE brain_reflections(reflection_id TEXT PRIMARY KEY, decision_id TEXT NOT NULL REFERENCES fusion_decisions, version TEXT NOT NULL, kind TEXT NOT NULL,
      evidence_confirmed INTEGER NOT NULL CHECK(evidence_confirmed IN (0,1)), evidence_reasons TEXT NOT NULL, measures TEXT NOT NULL, questions TEXT NOT NULL, explanations TEXT NOT NULL,
      finding TEXT NOT NULL, at_ms INTEGER NOT NULL, UNIQUE(decision_id, version));
    CREATE TABLE brain_specialist_outcomes(decision_id TEXT NOT NULL REFERENCES fusion_decisions, member TEXT NOT NULL, version TEXT NOT NULL, p_original REAL NOT NULL, weight REAL NOT NULL,
      eligible INTEGER NOT NULL, regime TEXT, outcome_up INTEGER, outcome_source TEXT NOT NULL, called_up INTEGER, correct INTEGER, brier REAL, flips_side INTEGER, ensemble_correct INTEGER,
      at_ms INTEGER NOT NULL, PRIMARY KEY(decision_id, member, version));
    CREATE TABLE brain_skills(skill_id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('CAUTION','STRENGTH')), origin TEXT NOT NULL, created_ms INTEGER NOT NULL);
    CREATE TABLE brain_skill_versions(skill_id TEXT NOT NULL REFERENCES brain_skills, version INTEGER NOT NULL, spec TEXT NOT NULL, spec_digest TEXT NOT NULL UNIQUE, parent_version INTEGER,
      origin TEXT NOT NULL, created_ms INTEGER NOT NULL, PRIMARY KEY(skill_id, version));
    CREATE TABLE brain_skill_events(event_id INTEGER PRIMARY KEY, skill_id TEXT NOT NULL, version INTEGER NOT NULL, state TEXT NOT NULL
      CHECK(state IN ('PROPOSED','VALIDATED_SHADOW','REJECTED','INSUFFICIENT_EVIDENCE','SUSPENDED','RETIRED','SUPERSEDED')), evidence TEXT NOT NULL, at_ms INTEGER NOT NULL,
      FOREIGN KEY(skill_id, version) REFERENCES brain_skill_versions(skill_id, version));
    CREATE INDEX ix_skill_ev ON brain_skill_events(skill_id, version, event_id);
    CREATE TABLE brain_skill_applications(decision_id TEXT NOT NULL REFERENCES fusion_decisions, skill_id TEXT NOT NULL, version INTEGER NOT NULL, matched INTEGER NOT NULL CHECK(matched IN (0,1)),
      state TEXT NOT NULL, at_ms INTEGER NOT NULL, PRIMARY KEY(decision_id, skill_id, version));
    """


IMMUTABLE_V5 = ("brain_reflections", "brain_specialist_outcomes", "brain_skills", "brain_skill_versions", "brain_skill_events", "brain_skill_applications")


def m006():
    """Additive: the two links between the Central Brain's skills and the machinery that already exists. brain_skill_proposals records, once per skill version, what happened when the version was
    offered to the existing correction receiver (a proposal id, or an explicit reason none was made). brain_questions publishes research questions for the existing historical experiment executor
    to pick up read-only. Both append-only; neither can start anything by itself."""
    return """
    CREATE TABLE brain_skill_proposals(skill_id TEXT NOT NULL, version INTEGER NOT NULL, proposal_id TEXT, status TEXT NOT NULL, reason TEXT NOT NULL, category TEXT, at_ms INTEGER NOT NULL,
      PRIMARY KEY(skill_id, version), FOREIGN KEY(skill_id, version) REFERENCES brain_skill_versions(skill_id, version));
    CREATE TABLE brain_questions(question_id TEXT PRIMARY KEY, kind TEXT NOT NULL, subject TEXT NOT NULL, hypothesis TEXT NOT NULL, origin TEXT NOT NULL, assets TEXT NOT NULL,
      incumbent TEXT NOT NULL, challenger TEXT NOT NULL, required_features TEXT NOT NULL, evidence TEXT NOT NULL, source_ref TEXT, at_ms INTEGER NOT NULL);
    """


IMMUTABLE_V6 = ("brain_skill_proposals", "brain_questions")


def m007():
    """Additive: an independent completion state per learning responsibility per decision. A reflection that exists must never stop a missing specialist assessment from being produced later,
    and a decision whose evidence has not matured must be retried, not skipped forever. Append-only: the current state is the latest event, every earlier attempt stays on record, and a
    PERMANENT incompatibility (a mismatched horizon, a contradictory outcome) is a recorded reason, not silence."""
    return """
    CREATE TABLE brain_learning_progress(event_id INTEGER PRIMARY KEY, decision_id TEXT NOT NULL REFERENCES fusion_decisions,
      responsibility TEXT NOT NULL CHECK(responsibility IN ('REFLECTION','SPECIALIST_OUTCOMES','OUTCOME_CONSISTENCY')),
      state TEXT NOT NULL CHECK(state IN ('COMPLETE','PENDING_EVIDENCE','INCOMPATIBLE','NOT_APPLICABLE')), reason TEXT NOT NULL, detail TEXT, attempt INTEGER NOT NULL,
      next_retry_ms INTEGER, at_ms INTEGER NOT NULL);
    CREATE INDEX ix_blp ON brain_learning_progress(decision_id, responsibility, event_id);
    """


IMMUTABLE_V7 = ("brain_learning_progress",)


def m008():
    """Additive: what the Central Brain concluded when a correction derived from one of its skills failed. One row per failed proposal: the causes it could and could not determine from the
    recorded events, the materially different alternative it offered (if any) or the decision to retain the incumbent. Append-only, so a failure is remembered and the same
    equivalent correction is never retried."""
    return """
    CREATE TABLE brain_failure_investigations(proposal_id TEXT PRIMARY KEY, skill_id TEXT NOT NULL, version INTEGER NOT NULL, depth INTEGER NOT NULL, failed_state TEXT NOT NULL, causes TEXT NOT NULL,
      not_determined TEXT NOT NULL, outcome TEXT NOT NULL CHECK(outcome IN ('ALTERNATIVE_OFFERED','RETAIN_INCUMBENT','NO_FURTHER_ALTERNATIVE_WITHIN_BUDGET')), alternative_proposal_id TEXT, alternative_changes TEXT,
      at_ms INTEGER NOT NULL);
    """


IMMUTABLE_V8 = ("brain_failure_investigations",)


MIGRATIONS = {1: m001, 2: m002, 3: m003, 4: m004, 5: m005, 6: m006, 7: m007, 8: m008}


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
_GUARD_COMPONENTS = ("fusion",)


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
        db.executescript("BEGIN;" + fn() + f"INSERT INTO schema_migrations VALUES({v},{int(now_ms)});" + _triggers(IMMUTABLE if v == 1 else IMMUTABLE_V2 if v == 2 else IMMUTABLE_V3 if v == 3 else IMMUTABLE_V4 if v == 4 else IMMUTABLE_V5 if v == 5 else IMMUTABLE_V6 if v == 6 else IMMUTABLE_V7 if v == 7 else IMMUTABLE_V8) + "COMMIT;")
    return db


def _triggers(tables=None):
    out = []
    for t in (tables or IMMUTABLE):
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
    db.execute("INSERT OR IGNORE INTO fusion_incidents(at_ms,kind,ref,detail,klass) VALUES(?,?,?,?,?)", (int(now), kind, str(ref), str(detail)[:500], klass))
