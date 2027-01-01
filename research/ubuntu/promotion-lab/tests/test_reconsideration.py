"""Closed questions are reconsidered only on MATERIAL new independent evidence: recorded, bounded, never repeated on the same evidence."""
import sqlite3
import unittest
from unittest import mock

from promotionlab import db as DB
from promotionlab.evolution import knowledge as KN
from promotionlab.evolution import questions as QST
from promotionlab.evolution import reconsider as RC
from test_questions import Base, DAY

QID = "RQ-G-demo"


class Decide(unittest.TestCase):
    def test_small_growth_is_not_material(self):
        out, why = RC.decide(100, 115, 0, None, 10 * DAY)
        self.assertEqual(out, RC.INSUFFICIENT)
        self.assertIn("at least 25", why)

    def test_the_floor_and_the_relative_growth_must_both_hold(self):
        self.assertEqual(RC.decide(40, 55, 0, None, DAY)[0], RC.INSUFFICIENT)       # 15 < the 20-opportunity floor
        self.assertEqual(RC.decide(400, 430, 0, None, DAY)[0], RC.INSUFFICIENT)     # 30 >= 20 but < 25% of 400
        self.assertEqual(RC.decide(40, 61, 0, None, DAY)[0], RC.REOPENED)
        self.assertEqual(RC.decide(400, 500, 0, None, DAY)[0], RC.REOPENED)

    def test_the_budget_and_the_gap_are_enforced(self):
        self.assertEqual(RC.decide(100, 200, RC.MAX_RECONSIDERATIONS, None, 100 * DAY)[0], RC.BUDGET)
        self.assertEqual(RC.decide(100, 200, 1, 95 * DAY, 100 * DAY)[0], RC.TOO_SOON)
        self.assertEqual(RC.decide(100, 200, 1, 80 * DAY, 100 * DAY)[0], RC.REOPENED)

    def test_the_evidence_floor_is_the_one_knowledge_already_uses(self):
        self.assertEqual(RC.MIN_NEW, KN.MIN_OBSERVATIONS)


class ThroughTheQuestionLifecycle(Base):
    def setUp(self):
        super().setUp()
        self.up, self.fids = self.failures(1)
        self.resolve(self.fids[0], "STOP_RESEARCH", dict(reason="no permitted alternative remains"))
        self.n = 100

    def run_q(self):
        row = dict(question_id=QID, created_ms=1, status="OPEN", closed_ms=None, independent_count=self.n)
        with mock.patch.object(QST, "_de", return_value=({QID: row}, {}, None)):
            return QST.run(self.ctl)

    def rows(self):
        return [dict(r) for r in self.db.execute("SELECT * FROM ev_reconsiderations ORDER BY reconsideration_id")]

    def view_state(self):
        with mock.patch.object(QST, "_de", return_value=({QID: dict(question_id=QID, created_ms=1, status="OPEN", closed_ms=None, independent_count=self.n)}, {}, None)):
            return next(r for r in QST.view(self.db, self.ctl.paths, self.ctl.now)["questions"] if r["question_id"] == QID)

    def test_the_first_sight_of_a_closed_question_sets_the_baseline_and_reopens_nothing(self):
        out = self.run_q()
        self.assertEqual(out["reconsideration"], {RC.ANCHOR: 1})
        self.assertEqual(self.view_state()["state"], "STOPPED_WITH_REASON")
        self.assertEqual(self.rows()[0]["new_independent"], 100)

    def test_the_same_evidence_seen_again_and_again_changes_nothing(self):
        for _ in range(5):
            self.run_q()
            self.ctl.clock.advance(DAY)
        self.assertEqual([r["outcome"] for r in self.rows()], [RC.ANCHOR])
        self.assertEqual(self.view_state()["state"], "STOPPED_WITH_REASON")

    def test_immaterial_growth_is_recorded_once_and_does_not_reopen(self):
        self.run_q()
        self.n = 110
        self.run_q()
        self.run_q()
        self.assertEqual([r["outcome"] for r in self.rows()], [RC.ANCHOR, RC.INSUFFICIENT])
        self.assertEqual(self.view_state()["state"], "STOPPED_WITH_REASON")

    def test_material_growth_reopens_with_the_previous_and_new_evidence_recorded(self):
        self.run_q()
        self.ctl.clock.advance(DAY)
        self.n = 130
        out = self.run_q()
        self.assertEqual(out["reconsideration"], {RC.REOPENED: 1})
        self.assertEqual(out["reopened"], 1)
        row = self.rows()[-1]
        self.assertEqual((row["outcome"], row["previous_independent"], row["new_independent"], row["added"], row["budget_remaining"]), (RC.REOPENED, 100, 130, 30, 2))
        self.assertTrue(row["previous_digest"] and row["new_digest"] and row["previous_digest"] != row["new_digest"])
        state = self.view_state()
        self.assertEqual(state["state"], "INVESTIGATING")
        self.assertFalse(state["terminal"])
        self.assertIn("130", state["explanation"])
        events = [r[0] for r in self.db.execute("SELECT state FROM ev_question_events WHERE question_id=? ORDER BY event_id", (QID,))]
        self.assertIn("REOPENED", events)

    def test_reopening_is_not_repeated_while_the_question_is_open(self):
        self.run_q()
        self.ctl.clock.advance(DAY)
        self.n = 130
        self.run_q()
        self.n = 400                                                       # more evidence while already under investigation is not a second reopening
        self.ctl.clock.advance(DAY)
        self.run_q()
        self.assertEqual([r["outcome"] for r in self.rows()].count(RC.REOPENED), 1)

    def test_after_it_closes_again_the_baseline_is_the_evidence_it_was_reopened_on(self):
        self.run_q()
        self.ctl.clock.advance(DAY)
        self.n = 130
        self.run_q()
        self.ctl.clock.advance(DAY)
        self.resolve(self.fids[0], "RETAIN_INCUMBENT", dict(reason="the alternative also failed; the incumbent is retained"))      # later progress supersedes the reopening
        self.assertEqual(self.view_state()["state"], "INCUMBENT_RETAINED")
        self.run_q()
        self.n = 140                                                       # 10 above the new baseline of 130
        self.run_q()
        self.assertEqual(self.rows()[-1]["outcome"], RC.INSUFFICIENT)
        self.assertEqual(self.rows()[-1]["previous_independent"], 130)

    def test_a_question_without_an_independent_count_is_never_reconsidered(self):
        row = dict(question_id=QID, created_ms=1, status="OPEN", closed_ms=None, independent_count=None)
        with mock.patch.object(QST, "_de", return_value=({QID: row}, {}, None)):
            QST.run(self.ctl)
        self.assertEqual(self.rows(), [])

    def test_the_record_is_append_only(self):
        self.run_q()
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.execute("UPDATE ev_reconsiderations SET outcome='X'")
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.execute("DELETE FROM ev_reconsiderations")


if __name__ == "__main__":
    unittest.main()
