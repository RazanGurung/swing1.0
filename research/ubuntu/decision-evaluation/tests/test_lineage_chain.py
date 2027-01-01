"""The end-to-end chain published with each proposal: only stages with identifier-bearing evidence are RECORDED, the rest say what is missing."""
import json

import lineage as L
import publish
from common import Base  # noqa: F401  (Seeded builds on it)
from test_correction import NOW0, PROD, Seeded


def stage(ch, name):
    return next(s for s in ch["stages"] if s["stage"] == name)


class Chain(Seeded):
    def test_a_proposal_only_chain_records_the_proposal_and_names_every_missing_dependency(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        L.sync(eng, NOW0)
        ch = L.chain(eng, PROD)
        self.assertEqual(stage(ch, "CORRECTION_PROPOSAL")["status"], "RECORDED")
        self.assertEqual(stage(ch, "MISTAKE")["status"], "RECORDED")
        for s in ("CHALLENGER_EXPERIMENT", "HISTORICAL_TESTING", "WALK_FORWARD", "PROSPECTIVE_SHADOW", "INDEPENDENT_VALIDATION", "PROMOTION_OR_REJECTION", "POST_PROMOTION", "ROLLBACK_OR_CORRECTION"):
            self.assertEqual(stage(ch, s)["status"], "NOT_RECORDED", s)
            self.assertTrue(stage(ch, s)["missing"], s)
        self.assertEqual(ch["current_state"], "PROPOSED")
        self.assertEqual(len(ch["stages"]), len(L.CHAIN_STAGES))
        self.assertEqual(ch["missing_dependencies"][0]["stage"], "OPPORTUNITY")

    def test_b_a_rejected_proposal_carries_its_reason_and_closes_the_chain(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        self.fusion_event(PROD, "UNDER_REVIEW", NOW0 + 1)
        self.fusion_event(PROD, "REJECTED_WITH_REASON", NOW0 + 2, "the change would not alter any recorded decision")
        L.sync(eng, NOW0 + 5)
        ch = L.chain(eng, PROD)
        self.assertEqual(ch["standing"], "CLOSED_WITHOUT_IMPROVEMENT")
        self.assertIn("would not alter", ch["rejection_reason"])
        self.assertEqual(stage(ch, "PROMOTION_OR_REJECTION")["status"], "RECORDED")
        self.assertEqual(ch["last_successful_transition"]["state"], "REJECTED_WITH_REASON")

    def test_c_an_explicit_challenger_and_its_stages_are_recorded_and_an_inferred_one_is_not(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        self.fusion_candidate("cand-001", {"min_edge": [0.02, 0.015]}, origin="PROPOSAL", proposal=PROD)
        self.fusion_candidate("cand-002", {"min_edge": [0.02, 0.016]})                    # legacy: association only
        for i, st in enumerate(("DISCOVERED", "UNDER_REVIEW", "ACCEPTED_FOR_EXPERIMENT", "BACKTESTING", "SHADOW_TESTING")):
            self.fusion_event(PROD, st, NOW0 + i + 1)
        L.sync(eng, NOW0 + 50)
        ch = L.chain(eng, PROD)
        ids = [e.get("challenger_id") for e in stage(ch, "CHALLENGER_EXPERIMENT")["evidence"]]
        self.assertEqual(ids, ["cand-001"], "an inferred association must never evidence a stage")
        self.assertEqual(stage(ch, "HISTORICAL_TESTING")["status"], "RECORDED")
        self.assertEqual(stage(ch, "PROSPECTIVE_SHADOW")["status"], "RECORDED")
        self.assertEqual(stage(ch, "WALK_FORWARD")["status"], "NOT_RECORDED")

    def test_d_promotion_and_rollback_are_recorded_only_from_the_consumers_own_events(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        self.fusion_candidate("cand-001", {"min_edge": [0.02, 0.015]}, origin="PROPOSAL", proposal=PROD)
        for i, st in enumerate(("DISCOVERED", "UNDER_REVIEW", "ACCEPTED_FOR_EXPERIMENT", "BACKTESTING", "SHADOW_TESTING", "INDEPENDENT_REVIEW", "PROMOTED", "ROLLED_BACK")):
            self.fusion_event(PROD, st, NOW0 + i + 1)
        L.sync(eng, NOW0 + 50)
        ch = L.chain(eng, PROD)
        self.assertEqual(stage(ch, "PROMOTION_OR_REJECTION")["status"], "RECORDED")
        self.assertEqual(stage(ch, "ROLLBACK_OR_CORRECTION")["status"], "RECORDED")
        self.assertEqual(ch["standing"], "ROLLED_BACK")
        self.assertIsNone(ch["rejection_reason"], "a rollback is not a rejection")
        self.assertEqual(stage(ch, "POST_PROMOTION")["status"], "NOT_RECORDED", "post-promotion evidence lives in the promotion controller")

    def test_e_two_corrections_from_one_mistake_have_separate_chains_sharing_the_mistake(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        self.seed(eng, pid="C-second0000000001", changes={"min_edge": [0.02, 0.018]})
        L.sync(eng, NOW0)
        a, b = L.chain(eng, PROD), L.chain(eng, "C-second0000000001")
        self.assertEqual(stage(a, "MISTAKE")["evidence"][0]["pattern_id"], stage(b, "MISTAKE")["evidence"][0]["pattern_id"])
        self.assertNotEqual(stage(a, "CORRECTION_PROPOSAL")["evidence"][0]["proposal_id"], stage(b, "CORRECTION_PROPOSAL")["evidence"][0]["proposal_id"])

    def test_f_the_published_document_carries_the_chain_is_json_safe_and_writes_nothing(self):
        eng = self.engine(NOW0)
        self.seed(eng)
        L.sync(eng, NOW0)
        before = eng.db.execute("SELECT count(*) FROM lineage_links").fetchone()[0], eng.db.execute("SELECT count(*) FROM proposal_events").fetchone()[0]
        doc = publish.lineage_doc(eng)
        json.dumps(doc)
        self.assertEqual(doc["chain_stages"], L.CHAIN_STAGES)
        self.assertEqual(doc["items"][0]["chain"]["proposal_id"], PROD)
        after = eng.db.execute("SELECT count(*) FROM lineage_links").fetchone()[0], eng.db.execute("SELECT count(*) FROM proposal_events").fetchone()[0]
        self.assertEqual(before, after)

    def test_g_an_unknown_proposal_has_no_chain(self):
        eng = self.engine(NOW0)
        self.assertIsNone(L.chain(eng, "C-does-not-exist"))


if __name__ == "__main__":
    import unittest
    unittest.main()
