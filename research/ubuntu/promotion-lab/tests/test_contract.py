"""The shared lifecycle vocabulary covers every state word the components really use, and the failure-memory contract is filled from real records (UNAVAILABLE where a record carries nothing)."""
import ast
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evo_harness import EvoLab  # noqa: E402

from promotionlab import lifecycle as LC  # noqa: E402
from promotionlab.evolution import contract as K, taxonomy as TX  # noqa: E402

UBUNTU = Path(__file__).resolve().parents[2]


def _de_states():
    """The Decision Evaluation proposal lifecycle, read from its source without importing it (its module names collide with other labs')."""
    tree = ast.parse((UBUNTU / "decision-evaluation" / "lineage.py").read_text(encoding="utf-8"))
    consts = {}
    for n in tree.body:
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and n.targets[0].id in ("TRANSITIONS", "TERMINAL"):
            consts[n.targets[0].id] = ast.literal_eval(n.value)
    return set(consts["TRANSITIONS"]) | {t for v in consts["TRANSITIONS"].values() for t in v} | set(consts["TERMINAL"])


def _fusion_proposal_states():
    """The proposal state words Fusion's receiver can emit: every string literal in its correction module that is also a word of the shared proposal lifecycle."""
    import re
    text = (UBUNTU / "fusion-lab" / "correction.py").read_text(encoding="utf-8") + (UBUNTU / "fusion-lab" / "receiver.py").read_text(encoding="utf-8")
    return {w for w in re.findall(r'"([A-Z][A-Z_]{5,})"', text) if w in _de_states()}


class Vocabulary(unittest.TestCase):
    def test_every_phase_and_outcome_named_by_the_map_is_in_the_vocabulary(self):
        for (system, state), (phase, outcome) in K.MAP.items():
            self.assertIn(phase, K.PHASES, (system, state))
            self.assertTrue(outcome is None or outcome in K.OUTCOMES, (system, state, outcome))

    def test_every_candidate_lifecycle_state_is_mapped(self):
        self.assertEqual([s for s in LC.STATES if ("PM_CANDIDATE", s) not in K.MAP], [])

    def test_every_decision_evaluation_proposal_state_is_mapped(self):
        self.assertEqual(sorted(s for s in _de_states() if ("DE_PROPOSAL", s) not in K.MAP), [])

    def test_every_research_disposition_is_mapped(self):
        self.assertEqual([d for d in TX.DISPOSITIONS if ("EV_DISPOSITION", d) not in K.MAP], [])

    def test_fusions_own_proposal_words_are_mapped_when_it_publishes_them(self):
        st = _fusion_proposal_states()
        self.assertIn("REJECTED_WITH_REASON", st)                  # the scan really found the receiver's words
        self.assertEqual(sorted(s for s in st if ("FUSION_PROPOSAL", s) not in K.MAP), [])

    def test_an_unknown_word_is_unmapped_never_guessed(self):
        self.assertEqual(K.read("DE_PROPOSAL", "SOMETHING_NEW")["phase"], "UNMAPPED")
        self.assertEqual(K.read("DE_PROPOSAL", "REJECTED_WITH_REASON")["outcome"], "REJECTED")

    def test_the_rejection_the_consumer_recorded_reads_the_same_in_every_component(self):
        self.assertEqual(K.read("DE_PROPOSAL", "REJECTED_WITH_REASON")["phase"], K.read("FUSION_PROPOSAL", "REJECTED_WITH_REASON")["phase"])
        self.assertEqual(K.read("DE_PROPOSAL", "REJECTED_WITH_REASON")["outcome"], K.read("FUSION_PROPOSAL", "REJECTED_WITH_REASON")["outcome"])


class FailureMemory(unittest.TestCase):
    def setUp(self):
        self.lab = EvoLab()
        self.lab.rejected_proposals()
        self.lab.calibrated_world(26, settled=False)
        self.lab.tick()
        self.db = self.lab.ctl.db

    def tearDown(self):
        self.lab.close()

    def test_every_failure_has_every_contract_field(self):
        rows = K.failure_memory(self.db)
        self.assertEqual(len(rows), 12)
        need = {"failure_id", "research_question_id", "proposal_id", "candidate_id_if_available", "parent_failure_id", "engine", "policy_version", "experiment_family", "parameter_changes",
                "direction_of_change", "target_behavior", "observed_behavior", "first_binding_blocker", "remaining_blockers", "failure_classification", "evidence_digest",
                "independent_opportunity_count", "market_context", "economic_impact", "diagnosis", "alternative_explanations", "follow_up_type", "follow_up_reference", "retry_eligibility",
                "evidence_required_to_reopen"}
        for r in rows:
            self.assertEqual(need - set(r), set())

    def test_a_behavioural_failure_is_distinguished_from_a_worsening_one_and_the_missing_fields_say_why(self):
        r = K.failure_memory(self.db)[0]
        self.assertEqual(r["failure_kind"], "EXECUTED_BUT_CHANGED_NOTHING")
        self.assertEqual(r["failure_classification"], "NO_BEHAVIORAL_EFFECT")
        self.assertEqual(r["economic_impact"]["status"], K.UNAVAILABLE)         # no settled result exists for a behavioural failure: never a zero
        self.assertEqual(r["market_context"]["status"], K.UNAVAILABLE)
        self.assertTrue(r["direction_of_change"] and all(v in (-1, 1) for v in r["direction_of_change"].values()))
        self.assertEqual(K.KINDS["FAILED_WALK_FORWARD"], "CHANGED_BEHAVIOUR_AND_WORSENED")
        self.assertEqual(K.KINDS["MISSING_MARKET_DATA"], "DATA_UNAVAILABLE")
        self.assertEqual(K.KINDS["INSUFFICIENT_EVIDENCE"], "INSUFFICIENT_EVIDENCE")

    def test_the_view_is_read_only_and_repeatable(self):
        before = self.db.execute("SELECT count(*) FROM pm_failures").fetchone()[0]
        a = json.dumps(K.failure_memory(self.db), sort_keys=True, default=str)
        b = json.dumps(K.failure_memory(self.db), sort_keys=True, default=str)
        self.assertEqual(a, b)
        self.assertEqual(before, self.db.execute("SELECT count(*) FROM pm_failures").fetchone()[0])

    def test_a_failure_with_no_follow_up_says_so_instead_of_leaving_a_null(self):
        for r in K.failure_memory(self.db):
            ref = r["follow_up_reference"]
            self.assertTrue(isinstance(ref, str) or ref.get("status") == K.UNAVAILABLE)


class Origins(unittest.TestCase):
    def test_an_autonomous_follow_up_chain_is_classified_and_a_manual_step_breaks_full_autonomy(self):
        lab = EvoLab()
        try:
            lab.rejected_proposals()
            lab.calibrated_world(160, settled=True)
            lab.set_mode("SHADOW_ONLY")
            lab.tick()
            db = lab.ctl.db
            rids = [r[0] for r in db.execute("SELECT research_id FROM ev_lineage WHERE parent_research_id IS NOT NULL")]
            self.assertTrue(rids)
            o = K.origin_of(db, rids[0])
            self.assertEqual(o["kind"], "AUTONOMOUS_FAILURE_FOLLOW_UP")
            self.assertTrue(o["fully_autonomous"])
            self.assertEqual(K.origin_of(db, "no-such-id")["kind"], None)
            self.assertEqual(set(K.ORIGINS) - set(K.origin_of(db, "no-such-id")["candidates"]), set())
        finally:
            lab.close()


if __name__ == "__main__":
    unittest.main()
