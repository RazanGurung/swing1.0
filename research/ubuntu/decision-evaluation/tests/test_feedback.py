"""Phase 1 feedback loop: a proposal the consumer rejected in preliminary screening (before any candidate existed) reaches this engine's own status columns, closes its research question
through an append-only resolution, and is never proposed again from the same unchanged evidence. The fixture has the shape of the 14 production proposals (six min_edge, five hurdle_usd,
three disagreement_penalty); identifiers are synthetic except the first, which keeps the production identifier."""
import hashlib
import json

import common as C
import database as D
import lineage as L
import questions as Q
from configuration import canonical
from test_correction import NOW0, PROD, Seeded

MIX = [("min_edge", [0.02, 0.015])] * 6 + [("hurdle_usd", [0.5, 0.375])] * 5 + [("disagreement_penalty", [1.0, 0.75])] * 3


def _ids():
    out = [PROD]
    out += ["C-" + hashlib.sha256(f"p{i}".encode()).hexdigest()[:16] for i in range(1, 14)]
    return out


class Feedback(Seeded):
    def seed_all(self, eng):
        ids = _ids()
        for i, (pid, (param, ch)) in enumerate(zip(ids, MIX)):
            self.seed(eng, pid=pid, qid=f"Q-test{i // 2:012d}", key=f"conservatism|ENGINE{i // 2}", changes={param: ch}, created=NOW0 - 1_000_000 + i)
        return ids

    def reject_all(self, ids):
        for k, pid in enumerate(ids):
            for st, off in (("DISCOVERED", 0), ("UNDER_REVIEW", 1), ("REJECTED_WITH_REASON", 2)):
                self.fusion_event(pid, st, NOW0 + k * 10 + off, "the change would not alter any of Fusion's recorded decisions" if st.startswith("REJECTED") else None)

    def test_all_fourteen_preliminary_rejections_reconcile_and_every_representation_agrees(self):
        eng = self.engine(NOW0)
        ids = self.seed_all(eng)
        self.reject_all(ids)
        self.assertEqual(self.w.f.execute("select count(*) from fusion_candidates").fetchone()[0], 0)     # no candidate was ever created
        out = L.sync(eng, NOW0 + 1000)
        self.assertEqual(out["statuses"]["proposals_updated"], 14)
        self.assertEqual({r[0] for r in eng.db.execute("select status from correction_proposals")}, {"REJECTED_WITH_REASON"})
        self.assertEqual({L.current_state(eng.db, p) for p in ids}, {"REJECTED_WITH_REASON"})
        self.assertEqual(eng.db.execute("select count(distinct question_id) from correction_proposals").fetchone()[0], eng.db.execute("select count(*) from question_resolutions").fetchone()[0])
        self.assertEqual({r[0] for r in eng.db.execute("select status from research_questions")}, {"CLOSED_PROPOSALS_REJECTED"})
        self.assertEqual({r[0] for r in eng.db.execute("select next_action from question_resolutions")}, {"FOLLOW_UP_REQUIRED"})
        self.assertEqual(L.rejected_directions(eng), {("min_edge", -1), ("hurdle_usd", -1), ("disagreement_penalty", -1)})
        self.assertEqual(eng.db.execute("select count(*) from proposal_events where proposal_id=? and state='PROPOSED'", (PROD,)).fetchone()[0], 1)    # the original history is kept

    def test_repeated_ingestion_creates_nothing_new(self):
        eng = self.engine(NOW0)
        ids = self.seed_all(eng)
        self.reject_all(ids)
        L.sync(eng, NOW0 + 1000)
        tables = ("proposal_events", "lineage_links", "improvement_classifications", "question_resolutions", "correction_proposals", "research_questions")
        before = [eng.db.execute(f"select count(*) from {t}").fetchone()[0] for t in tables]
        out = L.sync(eng, NOW0 + 2000)
        self.assertEqual(before, [eng.db.execute(f"select count(*) from {t}").fetchone()[0] for t in tables])
        self.assertEqual(out["statuses"], dict(proposals_updated=0, questions_resolved=0))

    def test_a_proposal_screened_out_before_any_candidate_is_remembered_by_the_question_generator(self):
        eng = self.engine(NOW0)
        ids = self.seed_all(eng)
        self.reject_all(ids)
        L.sync(eng, NOW0 + 1000)
        self.assertIn(("min_edge", -1), Q._rejected_experiments(eng))
        self.assertNotIn(("min_edge", +1), Q._rejected_experiments(eng))           # only the direction that was tried

    def test_an_in_flight_proposal_keeps_its_question_open(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        for st in ("DISCOVERED", "UNDER_REVIEW"):
            self.fusion_event(PROD, st, NOW0)
        L.sync(eng, NOW0 + 5)
        self.assertEqual(eng.db.execute("select status from research_questions").fetchone()[0], "OPEN")
        self.assertEqual(eng.db.execute("select count(*) from question_resolutions").fetchone()[0], 0)

    def test_a_procedural_closure_does_not_claim_the_idea_failed(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        for st in ("DISCOVERED", "UNDER_REVIEW", "DUPLICATE"):
            self.fusion_event(PROD, st, NOW0)
        L.sync(eng, NOW0 + 5)
        self.assertEqual(L.rejected_directions(eng), set())
        self.assertEqual(eng.db.execute("select disposition from question_resolutions").fetchone()[0], "PROPOSALS_PROCEDURALLY_CLOSED")

    def test_question_resolutions_are_append_only(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        for st in ("DISCOVERED", "UNDER_REVIEW", "REJECTED_WITH_REASON"):
            self.fusion_event(PROD, st, NOW0)
        L.sync(eng, NOW0 + 5)
        with self.assertRaises(Exception):
            eng.db.execute("update question_resolutions set next_action='X'")
        with self.assertRaises(Exception):
            eng.db.execute("delete from question_resolutions")

    def test_a_closed_question_is_not_recreated_from_unchanged_evidence_and_no_longer_blocks_new_work(self):
        eng = self.engine(NOW0)
        ids = self.seed_all(eng)
        self.reject_all(ids)
        L.sync(eng, NOW0 + 1000)
        self.assertEqual(eng.db.execute("select count(*) from research_questions where status in ('OPEN','TESTING')").fetchone()[0], 0)    # previously nine stayed open forever


if __name__ == "__main__":
    import unittest
    unittest.main()
