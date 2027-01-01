"""Specialist feedback from failed corrections reaches rehabilitation: recorded once, routed or excluded with a reason, and used only to order a model's own diagnoses."""
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import synth  # noqa: E402,F401
import database as D  # noqa: E402
from evolution import feedback as FB  # noqa: E402
from test_correction_evolution import EngineIntegration  # noqa: E402

NOW = 2_000_000_000_000
DAY = 86_400_000


def make_source(path, rows):
    db = sqlite3.connect(str(path))
    db.execute("CREATE TABLE ev_knowledge(knowledge_id INTEGER PRIMARY KEY, kind TEXT, key TEXT, scope TEXT, statement TEXT, confidence TEXT, limitations TEXT, evidence TEXT, "
               "expires_ms INTEGER, reconsider TEXT, at_ms INTEGER, UNIQUE(kind,key))")
    for i, (kind, key, fn, cause, exp) in enumerate(rows, 1):
        db.execute("INSERT INTO ev_knowledge VALUES(?,?,?,?,?,?,?,?,?,?,?)", (i, kind, key, json.dumps({"assets": ["ETH"]}), "q", "LOW", "[]",
                                                                            json.dumps(dict(cause=cause, specialist_function=fn)), exp, "r", NOW - DAY))
    db.commit()
    db.close()


def diag(code):
    return dict(diagnosis_id="d-" + code, code=code, evidence_status="SUPPORTED", affected_regime=None, sample_size=100, measured={}, interventions=[])


class Feedback(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.src = Path(self.t.name) / "promotion.db"
        self.db = D.open_engine_db(Path(self.t.name) / "r.db")
        self.db.execute("PRAGMA foreign_keys=OFF")
        self.addCleanup(self.db.close)

    def rows(self, sql):
        return [dict(r) for r in self.db.execute(sql)]

    def test_each_feedback_gets_a_disposition_and_a_reason(self):
        make_source(self.src, [("SPECIALIST_FEEDBACK", "k1", "probability calibration", "EDGE_ESTIMATION_ERROR", NOW + 30 * DAY),
                               ("SPECIALIST_FEEDBACK", "k2", "execution-cost forecast", "COST_ESTIMATION_ERROR", NOW + 30 * DAY),
                               ("SPECIALIST_FEEDBACK", "k3", "probability calibration", "EDGE_ESTIMATION_ERROR", NOW - DAY),
                               ("RESEARCH_KNOWLEDGE", "k4", None, "X", None)])
        out = FB.intake(self.db, NOW, self.src)
        self.assertEqual(out["status"], "OK")
        self.assertEqual(out["seen"], 3)                       # research knowledge is not specialist feedback
        got = {r["feedback_key"]: r for r in self.rows("SELECT * FROM feedback_intake")}
        self.assertEqual(got["k1"]["disposition"], FB.ROUTED)
        self.assertEqual(got["k2"]["disposition"], FB.EXCLUDED)
        self.assertIn("economics-lab", got["k2"]["reason"])
        self.assertEqual(got["k3"]["disposition"], FB.EXPIRED)

    def test_the_same_feedback_is_not_recorded_twice(self):
        make_source(self.src, [("SPECIALIST_FEEDBACK", "k1", "probability calibration", "EDGE_ESTIMATION_ERROR", NOW + DAY)])
        a = FB.intake(self.db, NOW, self.src)
        b = FB.intake(self.db, NOW + 1000, self.src)
        self.assertEqual((a["new"], b["new"]), (1, 0))
        self.assertEqual(len(self.rows("SELECT * FROM feedback_intake")), 1)

    def test_missing_source_is_reported_not_raised(self):
        self.assertEqual(FB.intake(self.db, NOW, None)["status"], "NOT_CONFIGURED")
        self.assertEqual(FB.intake(self.db, NOW, Path(self.t.name) / "absent.db")["status"], "SOURCE_UNAVAILABLE")

    def test_feedback_only_reorders_a_models_own_diagnoses(self):
        make_source(self.src, [("SPECIALIST_FEEDBACK", "k1", "probability calibration", "EDGE_ESTIMATION_ERROR", NOW + DAY)])
        FB.intake(self.db, NOW, self.src)
        mine = [diag("BULLISH_BIAS"), diag("OVERCONFIDENCE")]
        out = FB.prioritise(self.db, NOW, "C-1", "m1", mine)
        self.assertEqual([d["code"] for d in out], ["OVERCONFIDENCE", "BULLISH_BIAS"])
        self.assertEqual(sorted(d["code"] for d in out), sorted(d["code"] for d in mine))   # same diagnoses, nothing added or removed
        row = self.rows("SELECT * FROM feedback_consumption")[0]
        self.assertEqual((row["outcome"], row["diagnosis_code"]), (FB.CORROBORATED, "OVERCONFIDENCE"))

    def test_feedback_is_not_attributed_to_a_model_that_has_not_shown_the_weakness(self):
        make_source(self.src, [("SPECIALIST_FEEDBACK", "k1", "probability calibration", "EDGE_ESTIMATION_ERROR", NOW + DAY)])
        FB.intake(self.db, NOW, self.src)
        out = FB.prioritise(self.db, NOW, "C-2", "m2", [diag("BULLISH_BIAS")])
        self.assertEqual([d["code"] for d in out], ["BULLISH_BIAS"])
        row = self.rows("SELECT * FROM feedback_consumption")[0]
        self.assertEqual(row["outcome"], FB.NOT_CORROBORATED)
        self.assertIsNone(row["diagnosis_code"])

    def test_one_consideration_per_feedback_per_cycle(self):
        make_source(self.src, [("SPECIALIST_FEEDBACK", "k1", "probability calibration", "EDGE_ESTIMATION_ERROR", NOW + DAY)])
        FB.intake(self.db, NOW, self.src)
        for _ in range(3):
            FB.prioritise(self.db, NOW, "C-1", "m1", [diag("OVERCONFIDENCE")])
        FB.prioritise(self.db, NOW, "C-9", "m1", [diag("OVERCONFIDENCE")])
        self.assertEqual(len(self.rows("SELECT * FROM feedback_consumption")), 2)

    def test_expired_feedback_is_not_used_after_expiry(self):
        make_source(self.src, [("SPECIALIST_FEEDBACK", "k1", "probability calibration", "EDGE_ESTIMATION_ERROR", NOW + DAY)])
        FB.intake(self.db, NOW, self.src)
        FB.prioritise(self.db, NOW + 2 * DAY, "C-3", "m1", [diag("OVERCONFIDENCE")])
        self.assertEqual(self.rows("SELECT * FROM feedback_consumption"), [])

    def test_records_are_append_only(self):
        make_source(self.src, [("SPECIALIST_FEEDBACK", "k1", "probability calibration", "EDGE_ESTIMATION_ERROR", NOW + DAY)])
        FB.intake(self.db, NOW, self.src)
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.execute("UPDATE feedback_intake SET disposition='ROUTED'")
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.execute("DELETE FROM feedback_intake")

    def test_source_is_opened_read_only(self):
        make_source(self.src, [("SPECIALIST_FEEDBACK", "k1", "probability calibration", "EDGE_ESTIMATION_ERROR", NOW + DAY)])
        before = self.src.read_bytes()
        FB.intake(self.db, NOW, self.src)
        self.assertEqual(before, self.src.read_bytes())


class ThroughTheEngine(EngineIntegration):
    """The scheduled entry point (Engine.run) performs the intake and the prioritisation; no test helper calls them."""

    def test_engine_run_consumes_feedback_without_changing_eligibility(self):
        eng = self.build()
        src = Path(self.tmp.name) / "promotion.db"
        make_source(src, [("SPECIALIST_FEEDBACK", "k1", "probability calibration", "EDGE_ESTIMATION_ERROR", 4_000_000_000_000),
                          ("SPECIALIST_FEEDBACK", "k2", "regime classification", "REGIME_SPECIFIC_BIAS", 4_000_000_000_000)])
        self.paths.promotion_db = src
        self.paths.config.mkdir(parents=True, exist_ok=True)
        self.paths.feedback_flag.write_text("1", encoding="utf-8")
        eng.run("all", force=True)
        intake = {r["feedback_key"]: r["disposition"] for r in self.q("SELECT * FROM feedback_intake")}
        self.assertEqual(intake, {"k1": FB.ROUTED, "k2": FB.EXCLUDED})
        used = self.q("SELECT * FROM feedback_consumption")
        self.assertTrue(used, "an overconfident model reached hypothesis generation, so routed feedback must have been considered")
        self.assertTrue(all(u["feedback_key"] == "k1" for u in used))
        self.assertTrue(any(u["outcome"] == FB.CORROBORATED for u in used))
        before = self.q("SELECT count(*) n FROM rehabilitation_cycles")[0]["n"]
        eng.run("all", force=True)                                               # a second scheduled run must not duplicate anything
        self.assertEqual(len(self.q("SELECT * FROM feedback_intake")), 2)
        self.assertEqual(len(self.q("SELECT DISTINCT feedback_key, cycle_id FROM feedback_consumption")), len(self.q("SELECT * FROM feedback_consumption")))
        self.assertGreaterEqual(self.q("SELECT count(*) n FROM rehabilitation_cycles")[0]["n"], before)

    def test_disabled_by_default_even_when_the_promotion_store_is_present(self):
        eng = self.build()
        src = Path(self.tmp.name) / "promotion.db"
        make_source(src, [("SPECIALIST_FEEDBACK", "k1", "probability calibration", "EDGE_ESTIMATION_ERROR", 4_000_000_000_000)])
        self.paths.promotion_db = src
        self.assertFalse(FB.enabled(self.paths))
        eng.run("all", force=True)
        self.assertEqual(self.q("SELECT * FROM feedback_intake"), [])
        self.assertEqual(self.q("SELECT * FROM feedback_consumption"), [])
        self.assertTrue(self.q("SELECT * FROM rehabilitation_cycles"))        # everything else ran as usual

    def test_without_feedback_the_engine_behaves_as_before(self):
        eng = self.build()
        eng.run("all", force=True)
        self.assertEqual(self.q("SELECT * FROM feedback_intake"), [])
        self.assertEqual(self.q("SELECT * FROM feedback_consumption"), [])
        self.assertTrue(self.q("SELECT * FROM rehabilitation_cycles"))


if __name__ == "__main__":
    unittest.main()
