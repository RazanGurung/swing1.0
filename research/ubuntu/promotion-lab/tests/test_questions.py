"""Research-question accountability (promotionlab/evolution/questions.py). Synthetic records through the real controller entry point; the states are derived from what the owning components recorded."""
import json
import tempfile
import unittest
from pathlib import Path

import harness as H
from promotionlab import db as DB
from promotionlab.config import dump
from promotionlab.evolution import questions as QST
from promotionlab.evolution import store as ST
from promotionlab.evolution import sync as SYNC
from test_sync import Upstream, Base as SyncBase, HOUR

DAY = 86_400_000
SHORT = [dict(requirement="INDEPENDENT_CALIBRATION_OBSERVATIONS", available=16, required=80, missing=64, resolved_by="settled outcomes"),
         dict(requirement="CONFIRMABLE_ABSTENTION_OUTCOMES", available=16, required=30, missing=14, resolved_by="settled counterfactuals")]


class Base(SyncBase):
    def failures(self, n=3):
        up = Upstream(self.now, self.tmp)
        ids = up.full(n)
        up.seal()
        self.ws.configure(up.path)
        SYNC.run(self.ws.lab.ctl)
        self.db = self.ws.lab.ctl.db
        self.ctl = self.ws.lab.ctl
        return up, [r[0] for r in self.db.execute("SELECT failure_id FROM pm_failures ORDER BY failure_id")]

    def resolve(self, fid, disposition, detail=None, gid="G-demo", rid=None):
        ST.resolve(self.db, self.ctl.now, fid, disposition, detail or {}, gid, rid)

    def state(self, qid="RQ-G-demo"):
        return next(r for r in QST.view(self.db, self.ctl.paths, self.ctl.now)["questions"] if r["question_id"] == qid)


class Lifecycle(Base):
    def test_a_failed_correction_does_not_close_its_question(self):
        up, fids = self.failures(1)
        self.resolve(fids[0], "GENERATED_CANDIDATE", dict(reason="x"), rid=None)
        rec = QST.derive(self.db, QST.collect(self.db, self.ctl.paths)[0]["RQ-G-demo"], self.ctl.now)
        self.assertFalse(rec["terminal"])
        self.assertNotIn(rec["state"], QST.TERMINAL)

    def test_a_failure_with_no_record_linking_it_to_a_question_is_reported_unlinked_not_attached_by_guesswork(self):
        up, fids = self.failures(1)
        rec = QST.view(self.db, self.ctl.paths, self.ctl.now)
        self.assertEqual(rec["total"], 0)                                              # no resolution and no group: the failure is not attached to a question by guesswork
        self.assertEqual(rec["unlinked_failures"], fids)

    def test_a_waiting_question_states_the_exact_shortfall_and_keeps_the_requirement(self):
        up, fids = self.failures(1)
        self.resolve(fids[0], "COLLECT_MORE_EVIDENCE", dict(reason="calibration not supported", research_question="Is the stated probability mis-calibrated for the realised moves?",
                                                            needs=["at least 64 more settled, confirmable outcomes"], shortfall=SHORT))
        q = self.state()
        self.assertEqual(q["state"], "AWAITING_EVIDENCE")
        self.assertFalse(q["terminal"])
        self.assertEqual([(s["available"], s["required"], s["missing"]) for s in q["required_evidence"]], [(16, 80, 64), (16, 30, 14)])
        self.assertIn("mis-calibrated", q["latest_investigation"]["question"])
        self.assertFalse(q["stalled"])                                                  # waiting with a stated, closable shortfall is monitoring, not stalling
        for key in ("responsible_component", "next_permitted_action", "reconsideration_condition", "last_progress_ms", "remaining_uncertainty", "latest_evidence"):
            self.assertTrue(q[key], key)

    def test_when_the_required_evidence_arrives_the_question_advances_and_the_history_shows_it(self):
        up, fids = self.failures(1)
        self.resolve(fids[0], "COLLECT_MORE_EVIDENCE", dict(reason="not enough", shortfall=SHORT))
        QST.run(self.ctl)
        self.ctl.clock.advance(3 * HOUR)
        self.resolve(fids[0], "PLANNED_CANDIDATE", dict(reason="calibration is now supported; the smallest bounded change is planned"))
        out = QST.run(self.ctl)
        self.assertEqual(out["changed"], 1)
        self.assertEqual([e["state"] for e in self.state()["history"]], ["AWAITING_EVIDENCE", "EXPERIMENT_PLANNED"])

    def test_a_question_that_needs_a_missing_capability_is_flagged_and_then_closed_with_its_reason(self):
        up, fids = self.failures(1)
        self.resolve(fids[0], "REQUIRES_NEW_CAPABILITY", dict(reason="the loaded Fusion release does not review economics parameters"))
        q = self.state()
        self.assertEqual(q["state"], "REQUIRES_NEW_CAPABILITY")
        self.assertTrue(q["stalled"])                                                   # it can make no progress by itself: that is said, not hidden
        self.assertIn("no executable next step", q["stall_reason"])
        self.ctl.clock.advance(100 * DAY)
        out = QST.run(self.ctl, limits=dict(exhaust_after_ms=90 * DAY))
        q = self.state()
        self.assertEqual((q["state"], q["terminal"], q["exhausted"]), ("STOPPED_WITH_REASON", True, True))
        self.assertIn("exhausted", q["explanation"])
        self.assertIn("economics parameters", q["explanation"])
        self.assertTrue(q["reconsideration_condition"])

    def test_new_evidence_reopens_a_closed_question_and_the_reopening_is_recorded(self):
        up, fids = self.failures(2)
        self.resolve(fids[0], "RETAIN_INCUMBENT", dict(reason="rejected decisions would have lost money"))
        self.resolve(fids[1], "COVERED_BY_GROUP", dict(reason="same problem"))
        QST.run(self.ctl)
        self.assertEqual(self.state()["state"], "INCUMBENT_RETAINED")
        self.ctl.clock.advance(HOUR)
        self.resolve(fids[0], "COLLECT_MORE_EVIDENCE", dict(reason="new settled outcomes contradict the audit", shortfall=SHORT))
        out = QST.run(self.ctl)
        self.assertEqual(out["reopened"], 1)
        self.assertEqual([e["state"] for e in self.state()["history"]], ["INCUMBENT_RETAINED", "REOPENED", "AWAITING_EVIDENCE"])

    def test_a_tried_alternative_that_failed_before_the_incumbent_was_retained_is_resolved_without_improvement(self):
        up, fids = self.failures(1)
        rid = "R-demo"
        ST.add_lineage(self.db, self.ctl.now, research_id_=rid, root="R-root", generation=1, source_engine="EVOLUTION", target_engine="FUSION", status="CANDIDATE_GENERATED",
                       evidence_class="HISTORICAL_ESTIMATE", origin="AUTONOMOUS", group_id="G-demo", body={})
        self.resolve(fids[0], "GENERATED_CANDIDATE", dict(reason="alt"), rid=rid)
        self.assertEqual(self.state()["state"], "EXPERIMENT_PLANNED")
        ST.event(self.db, self.ctl.now + 5, rid, "EXPERIMENT_FAILED", dict(reason="no effect"), "failed")
        self.assertEqual(self.state()["state"], "ALTERNATIVE_REQUIRED")
        self.resolve(fids[0], "RETAIN_INCUMBENT", dict(reason="the alternative also failed and the rejections look justified"))
        q = self.state()
        self.assertEqual((q["state"], q["generated_alternatives"]), ("RESOLVED_WITHOUT_IMPROVEMENT", 1))

    def test_running_twice_records_nothing_twice_and_edits_nothing_upstream(self):
        up, fids = self.failures(2)
        self.resolve(fids[0], "COLLECT_MORE_EVIDENCE", dict(reason="r", shortfall=SHORT))
        self.resolve(fids[1], "COVERED_BY_GROUP", dict(reason="covered"))
        first = QST.run(self.ctl)
        second = QST.run(self.ctl)
        self.assertEqual((first["changed"], second["changed"], second["links"]), (1, 0, 0))
        n = self.db.execute("SELECT count(*) FROM ev_question_events").fetchone()[0]
        QST.run(self.ctl)
        self.assertEqual(self.db.execute("SELECT count(*) FROM ev_question_events").fetchone()[0], n)

    def test_every_derived_state_is_in_the_vocabulary_and_events_are_append_only(self):
        for s in list(QST.DISPOSITION_STATE.values()) + list(QST.RESEARCH_STATE.values()) + list(QST.OWNER):
            self.assertIn(s, QST.STATES)
        for s in QST.TERMINAL:
            self.assertIn(s, QST.STATES)
        up, fids = self.failures(1)
        self.resolve(fids[0], "RETAIN_INCUMBENT", dict(reason="r"))
        QST.run(self.ctl)
        with self.assertRaises(Exception):
            self.db.execute("UPDATE ev_question_events SET state='OPEN'")


class DecisionEvaluationLinks(Base):
    def test_a_question_is_linked_to_its_failures_through_the_proposal_that_names_it_and_its_closure_upstream_does_not_close_it(self):
        up, fids = self.failures(1)
        cid = self.db.execute("SELECT candidate_id FROM pm_failures").fetchone()[0]
        pid = cid[3:]
        de = Path(self.ctl.paths.decision_evaluation_db)
        de.parent.mkdir(parents=True, exist_ok=True)
        import sqlite3
        c = sqlite3.connect(de)
        c.executescript("CREATE TABLE research_questions(question_id TEXT PRIMARY KEY, pattern_id TEXT, created_ms INTEGER, status TEXT, evidence_digest TEXT, independent_at_creation INTEGER, closed_ms INTEGER, body TEXT);"
                        "CREATE TABLE correction_proposals(proposal_id TEXT PRIMARY KEY, question_id TEXT, target_engine TEXT, family TEXT, changes TEXT, within_bounds INTEGER, created_ms INTEGER, status TEXT, experiment_id TEXT, body TEXT);")
        c.execute("INSERT INTO research_questions VALUES('Q-1','P',1,'CLOSED_PROPOSALS_REJECTED','d',8,2,'{}')")
        c.execute("INSERT INTO correction_proposals VALUES(?,?,?,?,?,?,?,?,?,?)", (pid, "Q-1", "fusion", "f", "{}", 1, 1, "REJECTED_WITH_REASON", None, "{}"))
        c.commit()
        c.close()
        out = QST.run(self.ctl)
        self.assertEqual(out["decision_evaluation"], "read")
        q = self.state("Q-1")
        self.assertEqual(q["source"], "DECISION_EVALUATION")
        self.assertEqual(q["source_status"], "CLOSED_PROPOSALS_REJECTED")
        self.assertFalse(q["terminal"], "the upstream closure after rejected proposals is not an answer to the question")
        self.assertIn(dict(kind="PROPOSAL", ref=pid, basis="EXPLICIT"), q["links"])
        self.assertTrue(all(link["basis"] == "EXPLICIT" for link in q["links"]))

    def test_an_unreadable_decision_evaluation_source_is_reported_not_treated_as_no_questions(self):
        up, fids = self.failures(1)
        self.resolve(fids[0], "COLLECT_MORE_EVIDENCE", dict(reason="r"))
        Path(self.ctl.paths.decision_evaluation_db).parent.mkdir(parents=True, exist_ok=True)
        Path(self.ctl.paths.decision_evaluation_db).write_bytes(b"not a database")
        out = QST.run(self.ctl)
        self.assertIn("cannot be read", out["decision_evaluation"])
        self.assertEqual(out["questions"], 1)


if __name__ == "__main__":
    unittest.main()
