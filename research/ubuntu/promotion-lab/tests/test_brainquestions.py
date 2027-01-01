"""Fusion's published research questions reach the existing historical experiment contract and nothing else: isolated, deterministic, no network, no Ubuntu."""
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evo_harness import EvoLab  # noqa: E402

from promotionlab.evolution import brainquestions as BQ, experiment as X  # noqa: E402

NOW = 1_800_000_000_000
DDL = """CREATE TABLE brain_questions(question_id TEXT PRIMARY KEY, kind TEXT NOT NULL, subject TEXT NOT NULL, hypothesis TEXT NOT NULL, origin TEXT NOT NULL, assets TEXT NOT NULL,
  incumbent TEXT NOT NULL, challenger TEXT NOT NULL, required_features TEXT NOT NULL, evidence TEXT NOT NULL, source_ref TEXT, at_ms INTEGER NOT NULL)"""


def fusion_db(questions, with_table=True):
    path = Path(tempfile.mkdtemp()) / "fusion.db"
    db = sqlite3.connect(path)
    if with_table:
        db.execute(DDL)
        for q in questions:
            db.execute("INSERT INTO brain_questions VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (q["question_id"], q.get("kind", "ABSTENTION_COST"), "S", "h", q.get("origin", "AUTONOMOUS_PATTERN_DISCOVERY"), json.dumps(q.get("assets", ["BTC"])),
                                                                                         json.dumps(dict(policy="primary@1", params=dict(min_edge=0.02))), json.dumps(dict(policy="brain-question", params=dict(min_edge=0.018), changes=q.get("changes", {"min_edge": [0.02, 0.018]}))),
                                                                                         json.dumps(q.get("features", list(BQ.DEFAULT_FEATURES))), "{}", None, NOW))
    db.commit()
    db.close()
    return path


def executor(calls=None):
    def run(r):
        if calls is not None:
            calls.append(r["experiment_id"])
        return dict(experiment_status="COMPLETED", behavioral_effect="CHANGES_DECISIONS", eligible_opportunity_count=500, matched_opportunity_count=500, independent_opportunity_count=400,
                    financial_metrics=dict(net_vs_incumbent=1.0), population_digest="p")
    return run


class Questions(unittest.TestCase):
    def setUp(self):
        self.lab = EvoLab()
        self.db = self.lab.ctl.db

    def test_a_published_question_is_asked_once_through_the_existing_contract(self):
        p = fusion_db([dict(question_id="Q-1")])
        calls = []
        r = BQ.run_pending(self.db, NOW, p, executor(calls))
        self.assertEqual((r["source"], r["published"], len(r["asked"])), ("OK", 1, 1))
        a = r["asked"][0]
        self.assertFalse(a["promotion_eligible"])
        self.assertFalse(a["authorises_production"])
        again = BQ.run_pending(self.db, NOW + 1, p, executor(calls))
        self.assertEqual((len(again["asked"]), again["duplicates"], len(calls)), (0, 1, 1))

    def test_the_range_always_comes_from_the_discovery_window_never_the_question(self):
        q = fusion_db([dict(question_id="Q-2")])
        qs, _ = BQ.read_questions(q)
        req, why = BQ.to_request(qs[0])
        self.assertIsNone(why)
        pop = req["historical_population"]
        self.assertEqual((pop["first_slot"], pop["last_slot"]), (X.BOUNDARIES["discovery_start"], X.BOUNDARIES["discovery_stop_exclusive"] - 1))
        self.assertLess(pop["last_slot"], X.BOUNDARIES["sealed_holdout_start"])
        self.assertEqual(req["required_evidence_level"], "CANDLE_BOUNDED_ESTIMATE")
        self.assertEqual(X.validate(req), [])

    def test_unknown_origin_or_no_change_is_skipped_with_a_reason_not_run(self):
        p = fusion_db([dict(question_id="Q-3", origin="SOMETHING_ELSE"), dict(question_id="Q-4", changes={})])
        calls = []
        r = BQ.run_pending(self.db, NOW, p, executor(calls))
        self.assertEqual((len(r["asked"]), len(r["skipped"]), calls), (0, 2, []))

    def test_an_execution_grade_feature_is_refused_by_the_contract_not_lowered(self):
        p = fusion_db([dict(question_id="Q-5", features=["HISTORICAL_FORECASTS", "ORDER_BOOK_DEPTH"])])
        calls = []
        r = BQ.run_pending(self.db, NOW, p, executor(calls))
        self.assertEqual(calls, [])
        self.assertEqual(r["asked"][0]["status"], "INCOMPATIBLE_EVIDENCE")

    def test_the_per_tick_limit_holds(self):
        p = fusion_db([dict(question_id=f"Q-{i}", changes={"min_edge": [0.02, 0.018 - i * 0.0001]}) for i in range(5)])
        r = BQ.run_pending(self.db, NOW, p, executor(), limit=2)
        self.assertEqual(len(r["asked"]), 2)

    def test_an_older_fusion_without_the_table_or_a_missing_file_is_reported_not_guessed(self):
        self.assertTrue(BQ.run_pending(self.db, NOW, fusion_db([], with_table=False), executor())["source"].startswith("NOT_PUBLISHED"))
        self.assertTrue(BQ.run_pending(self.db, NOW, Path(tempfile.mkdtemp()) / "missing.db", executor())["source"].startswith("UNAVAILABLE"))

    def test_reading_never_writes_to_fusion(self):
        p = fusion_db([dict(question_id="Q-6")])
        before = p.read_bytes()
        BQ.run_pending(self.db, NOW, p, executor())
        self.assertEqual(p.read_bytes(), before)
        db = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
        self.assertEqual(db.execute("SELECT count(*) FROM brain_questions").fetchone()[0], 1)
        db.close()


if __name__ == "__main__":
    unittest.main()
