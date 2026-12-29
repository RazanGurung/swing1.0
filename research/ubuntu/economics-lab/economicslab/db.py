"""The economics lab's own SQLite state. Append-only everywhere except `eco_meta` (the mode). Triggers make UPDATE and DELETE impossible on the evidence tables. No candles, order books, funding or
settlement results are copied here: rows hold references, digests and derived estimates only."""
import json
import sqlite3
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE eco_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE eco_protocols(version TEXT PRIMARY KEY, sha256 TEXT NOT NULL, body TEXT NOT NULL, frozen_ms INTEGER NOT NULL);
CREATE TABLE eco_runs(run_id INTEGER PRIMARY KEY, started_ms INTEGER NOT NULL, finished_ms INTEGER, mode TEXT NOT NULL, status TEXT NOT NULL, detail TEXT);
CREATE TABLE eco_opportunities(opp_id TEXT PRIMARY KEY, asset TEXT NOT NULL, slot INTEGER NOT NULL, target_ms INTEGER NOT NULL, horizon_bars INTEGER NOT NULL, first_seen_ms INTEGER NOT NULL,
  state TEXT NOT NULL, provenance TEXT NOT NULL, parent_decision TEXT, portfolio TEXT, policy TEXT, protocol TEXT NOT NULL);
CREATE TABLE eco_snapshots(digest TEXT PRIMARY KEY, opp_id TEXT NOT NULL, decision_id TEXT NOT NULL, captured_ms INTEGER NOT NULL, replay_class TEXT NOT NULL, complete INTEGER NOT NULL,
  missing TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE eco_forecasts(opp_id TEXT NOT NULL, kind TEXT NOT NULL, value REAL NOT NULL, source TEXT NOT NULL, at_ms INTEGER NOT NULL, PRIMARY KEY(opp_id, kind, source));
CREATE TABLE eco_estimates(est_id INTEGER PRIMARY KEY, opp_id TEXT NOT NULL, policy TEXT NOT NULL, at_ms INTEGER NOT NULL, body TEXT NOT NULL, UNIQUE(opp_id, policy));
CREATE TABLE eco_outcomes(opp_id TEXT PRIMARY KEY, observed_ms INTEGER NOT NULL, r_dir REAL, direction_correct INTEGER, realized_net_usd REAL, complete INTEGER NOT NULL, evidence TEXT NOT NULL,
  flags TEXT NOT NULL, body TEXT);
CREATE TABLE eco_calibration(model_id INTEGER PRIMARY KEY, created_ms INTEGER NOT NULL, method TEXT NOT NULL, status TEXT NOT NULL, n INTEGER NOT NULL, params TEXT NOT NULL, evidence TEXT NOT NULL);
CREATE TABLE eco_actions(opp_id TEXT PRIMARY KEY, at_ms INTEGER NOT NULL, body TEXT NOT NULL);
CREATE TABLE eco_costs(est_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, status TEXT NOT NULL, n INTEGER NOT NULL, body TEXT NOT NULL);
CREATE TABLE eco_comparisons(cmp_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, subject TEXT NOT NULL, versus TEXT NOT NULL, evidence_class TEXT NOT NULL, matched INTEGER NOT NULL, verdict TEXT NOT NULL, body TEXT NOT NULL,
  UNIQUE(subject, versus, evidence_class, matched, verdict));
CREATE TABLE eco_errors(opp_id TEXT PRIMARY KEY, at_ms INTEGER NOT NULL, classification TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE eco_pattern_events(event_id INTEGER PRIMARY KEY, pattern TEXT NOT NULL, at_ms INTEGER NOT NULL, kind TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE eco_candidates(challenger_id TEXT PRIMARY KEY, digest TEXT NOT NULL UNIQUE, family TEXT NOT NULL, created_ms INTEGER NOT NULL, body TEXT NOT NULL);
CREATE TABLE eco_candidate_events(event_id INTEGER PRIMARY KEY, challenger_id TEXT NOT NULL REFERENCES eco_candidates, at_ms INTEGER NOT NULL, state TEXT NOT NULL, reason TEXT, body TEXT,
  UNIQUE(challenger_id, state));
CREATE TABLE eco_experiments(exp_id INTEGER PRIMARY KEY, challenger_id TEXT NOT NULL REFERENCES eco_candidates, at_ms INTEGER NOT NULL, kind TEXT NOT NULL, evidence_class TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE eco_promotion_refs(ref_id INTEGER PRIMARY KEY, challenger_id TEXT NOT NULL REFERENCES eco_candidates, proposal_id TEXT NOT NULL, state TEXT NOT NULL, at_ms INTEGER NOT NULL, body TEXT,
  UNIQUE(challenger_id, proposal_id, state));
CREATE TABLE eco_incidents(incident_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, kind TEXT NOT NULL, ref TEXT, detail TEXT);
CREATE TABLE eco_mode_log(at_ms INTEGER NOT NULL, mode TEXT NOT NULL, actor TEXT NOT NULL, reason TEXT);
"""
APPEND_ONLY = ("eco_protocols", "eco_runs_noop", "eco_opportunities", "eco_snapshots", "eco_forecasts", "eco_estimates", "eco_outcomes", "eco_calibration", "eco_errors", "eco_actions", "eco_costs", "eco_comparisons", "eco_pattern_events",
               "eco_candidates", "eco_candidate_events", "eco_experiments", "eco_promotion_refs", "eco_incidents", "eco_mode_log")
VERSION = 1


def _triggers():
    out = ""
    for t in APPEND_ONLY:
        if t.endswith("_noop"):
            continue
        out += (f"CREATE TRIGGER {t}_no_update BEFORE UPDATE ON {t} BEGIN SELECT RAISE(ABORT,'{t} is append-only'); END;"
                f"CREATE TRIGGER {t}_no_delete BEFORE DELETE ON {t} BEGIN SELECT RAISE(ABORT,'{t} is append-only'); END;")
    return out


def open_db(path, timeout=5.0):
    db = sqlite3.connect(str(path), timeout=timeout, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA busy_timeout=5000")
    db.execute("PRAGMA foreign_keys=ON")
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='eco_meta'").fetchone():
        db.executescript("BEGIN;" + SCHEMA + _triggers() + "INSERT INTO eco_meta VALUES('schema_version','1'); COMMIT;")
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


def dump(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), default=str)


def meta(db, key, default=None):
    r = db.execute("SELECT value FROM eco_meta WHERE key=?", (key,)).fetchone()
    return json.loads(r[0]) if r else default


def set_meta(db, key, value):
    db.execute("INSERT INTO eco_meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))
