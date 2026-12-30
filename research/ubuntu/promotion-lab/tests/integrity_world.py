"""Fixtures for the evidence-integrity tests: source databases shaped like the real ones (Decision Evaluation's own DDL, and the leverage tables the audit reads), plus a stand-in study.
SYNTHETIC: the numbers are planted to reproduce the audited proportions, never taken from a production database."""
import importlib.util
import json
import sqlite3
from pathlib import Path

UBUNTU = Path(__file__).resolve().parents[2]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


DE_DDL = _load("de_schema_for_integrity_tests", UBUNTU / "decision-evaluation" / "database.py")


def de_db(paths):
    p = paths.decision_evaluation_db
    p.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(p)
    db.executescript(DE_DDL.m001())
    return db


def add_revision(db, review, rev, at, outcome="LOSS", quality="SUPPORTED_BY_AVAILABLE_EVIDENCE", extra=""):
    db.execute("INSERT INTO decision_evaluations(review_id,rev,evaluated_ms,financial_outcome,quality,learning_disposition,root_causes,supporting,limitations,evidence_provenance) VALUES(?,?,?,?,?,?,?,?,?,?)",
               (review, rev, at, outcome, quality, "CONTINUE_OBSERVING", "[]", json.dumps(dict(x=extra)), "[]", "PROSPECTIVE_SHADOW"))
    db.commit()


def lev_db(paths, usable=22, empty=24, reported=None, recovered=0, summary=True):
    p = paths.leverage_db
    p.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(p)
    db.executescript("""CREATE TABLE leverage_opportunities(opportunity_id TEXT PRIMARY KEY);
                        CREATE TABLE leverage_learning_examples(opportunity_id TEXT PRIMARY KEY, cells TEXT NOT NULL);
                        CREATE TABLE leverage_scenario_results(scenario_id TEXT PRIMARY KEY, settled_ms INTEGER NOT NULL);
                        CREATE TABLE leverage_learning_supplements(scenario_id TEXT PRIMARY KEY, opportunity_id TEXT NOT NULL, known_ms INTEGER NOT NULL, cells TEXT NOT NULL);""")
    for i in range(usable + empty):
        oid = f"O{i}"
        db.execute("INSERT INTO leverage_opportunities VALUES(?)", (oid,))
        db.execute("INSERT INTO leverage_learning_examples VALUES(?,?)", (oid, json.dumps({"G:3:500": [0.01, 0, "s"]} if i < usable else {})))
        db.execute("INSERT INTO leverage_scenario_results VALUES(?,?)", (f"S{i}", 1000 + i))
    for i in range(recovered):
        oid = f"O{usable + i}"
        db.execute("INSERT INTO leverage_learning_supplements VALUES(?,?,?,?)", (f"R{i}", oid, 5000 + i, json.dumps({"G:3:500": [0.02, 0, "r"]})))
    db.commit()
    db.close()
    if summary:
        paths.leverage_summary.parent.mkdir(parents=True, exist_ok=True)
        paths.leverage_summary.write_text(json.dumps(dict(opportunities=dict(ready=reported if reported is not None else usable + empty))))


class Study:
    """Stand-in for a historical study reader: the interface `studies.register` uses."""
    kind = "SYNTHETIC_STUDY"

    def __init__(self, sid, slots, asset="ETH", evidence_class="HISTORICAL_RECONSTRUCTION"):
        self.sid, self.slots, self.asset, self.ec = sid, list(slots), asset, evidence_class

    def opportunities(self):
        return [dict(asset=self.asset, slot=s) for s in self.slots]

    def describe(self):
        from promotionlab.evolution.studies import population_digest
        keys = [(self.asset, s) for s in self.slots]
        return dict(study_id=self.sid, kind=self.kind, source_digest="d-" + self.sid, chain=None, population_digest=population_digest(keys), n=len(keys), first_slot=min(self.slots), last_slot=max(self.slots),
                    sealed_from=123894, evidence_class=self.ec, scope="synthetic", selection_exposed=1, body={})
