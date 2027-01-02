"""Replay -> shadow hand-off and decision-effect classification (pure, derived). WRITTEN, NOT RUN: the testing freeze is in force."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from promotionlab.evolution import contract as K  # noqa: E402


class DecisionEffect(unittest.TestCase):
    def test_missing_field_is_unresolved_never_no_effect(self):
        self.assertEqual(K.decision_effect({"forecast_changed": True}), "UNRESOLVED")
        self.assertEqual(K.decision_effect(None), "UNRESOLVED")

    def test_forecast_change_alone_is_not_a_decision_change(self):
        r = dict(forecast_changed=True, uncertainty_changed=False, action_changed=False, risk_changed=False, execution_changed=False)
        self.assertEqual(K.decision_effect(r), "FORECAST_EFFECT_ONLY")

    def test_action_outranks_everything(self):
        r = dict(forecast_changed=True, uncertainty_changed=True, action_changed=True, risk_changed=True, execution_changed=True)
        self.assertEqual(K.decision_effect(r), "ACTION_CHANGED")

    def test_existing_vocabulary_is_read_not_replaced(self):
        self.assertEqual(K.decision_effect({"effect": "NO_DECISION_EFFECT"}), "NO_DECISION_EFFECT")
        self.assertEqual(K.decision_effect({"effect": "DECISION_EFFECT_CONFIRMED"}), "ACTION_CHANGED")


class Handoff(unittest.TestCase):
    base = dict(experiment_done=True, effect="ACTION_CHANGED", screen_passed=True)

    def test_no_experiment_has_no_state(self):
        self.assertIsNone(K.handoff_state({})["state"])

    def test_no_decision_effect_is_not_eligible(self):
        r = K.handoff_state(dict(self.base, effect="NO_DECISION_EFFECT"))
        self.assertEqual(r["state"], "EFFECT_CLASSIFIED")
        self.assertFalse(r["eligible"])

    def test_replay_success_alone_never_reaches_collecting(self):
        r = K.handoff_state(dict(self.base))
        self.assertEqual(r["state"], "SHADOW_ELIGIBLE")

    def test_collecting_and_complete_need_prospective_records(self):
        c = dict(self.base, shadow_requested=True, shadow_accepted=True)
        self.assertEqual(K.handoff_state(c)["state"], "SHADOW_ACCEPTED")
        self.assertEqual(K.handoff_state(dict(c, shadow_records=3, shadow_floor=100))["state"], "SHADOW_COLLECTING")
        self.assertEqual(K.handoff_state(dict(c, shadow_records=100, shadow_floor=100))["state"], "SHADOW_COMPLETE")


if __name__ == "__main__":
    unittest.main()


class PublishedHandoff(unittest.TestCase):
    """publish.handoff derives the reading from lifecycle history only. Written, not run."""
    def test_waiting_for_shadow_is_requested_not_collecting(self):
        from promotionlab import publish as P
        # The decision effect is not stored in the controller, so it is reported unknown; the reading refuses to claim a shadow request it cannot support (see KNOWN_LIMITATIONS: effect not yet fed in).
        r = P.handoff("AWAITING_PROSPECTIVE_SHADOW", ["CANDIDATE_CREATED", "HISTORICAL_SCREENING", "WALK_FORWARD_TESTING"], [], None)
        self.assertEqual(r["state"], "EXPERIMENT_COMPLETED")
        self.assertFalse(r["effect_known"])

    def test_running_without_a_fusion_candidate_is_not_accepted(self):
        from promotionlab import publish as P
        r = P.handoff("PROSPECTIVE_SHADOW_RUNNING", ["HISTORICAL_SCREENING", "WALK_FORWARD_TESTING", "AWAITING_PROSPECTIVE_SHADOW"], [], None)
        self.assertEqual(r["state"], "EXPERIMENT_COMPLETED")          # never SHADOW_ACCEPTED or later without a registered Fusion candidate
        self.assertFalse(r["effect_known"])

    def test_a_behavioural_no_effect_failure_is_not_eligible(self):
        from promotionlab import publish as P
        r = P.handoff("HISTORICAL_REJECTED", ["HISTORICAL_SCREENING"], [{"classification": "NO_BEHAVIORAL_EFFECT"}], None)
        self.assertEqual(r["state"], "EFFECT_CLASSIFIED")
        self.assertFalse(r["eligible"])


class KnowledgeReceipts(unittest.TestCase):
    """Receipts live in the existing ev_memory store. Written, not run."""
    def test_chain_is_contiguous_and_rejection_ends_it(self):
        from promotionlab.evolution import knowledge as KN
        self.assertEqual(KN.consumption_stage({"STORED", "DELIVERED", "READ", "ACCEPTED"}), ("ACCEPTED", []))
        stage, gaps = KN.consumption_stage({"STORED", "READ"})
        self.assertEqual(stage, "READ")
        self.assertTrue(any("DELIVERED" in g for g in gaps))
        self.assertEqual(KN.consumption_stage({"STORED", "DELIVERED", "READ", "REJECTED"}), ("REJECTED", []))

    def test_unlisted_kind_is_never_routed(self):
        from promotionlab.evolution import knowledge as KN
        self.assertIsNone(KN.route_of("SOMETHING_NEW"))
        self.assertEqual(KN.route_of("SPECIALIST_FEEDBACK"), "rehabilitation-lab")

    def test_unknown_stage_is_refused(self):
        from promotionlab.evolution import knowledge as KN
        with self.assertRaises(ValueError):
            KN.receipt(None, 1, "k", "DONE", "c", "r")


class LeverageIntake(unittest.TestCase):
    """Leverage research is read only behind the operator switch, counts independent opportunities and quarantines empty examples. Written, not run."""
    def _paths(self, root, flag):
        import types
        p = types.SimpleNamespace(leverage_db=Path(root) / "leverage.db", leverage_flag=Path(root) / "flag")
        if flag:
            p.leverage_flag.write_text("1")
        return p

    def test_absent_switch_reads_nothing(self):
        import tempfile
        from promotionlab import intake as I
        with tempfile.TemporaryDirectory() as t:
            out, st = I.leverage(self._paths(t, False))
        self.assertEqual((out, st["state"]), ([], "ABSENT"))

    def test_counts_opportunities_not_scenarios_and_quarantines_empty(self):
        import sqlite3
        import tempfile
        from promotionlab import intake as I
        with tempfile.TemporaryDirectory() as t:
            p = self._paths(t, True)
            db = sqlite3.connect(str(p.leverage_db))
            db.execute("CREATE TABLE leverage_learning_examples(opportunity_id TEXT, independent INTEGER, cells TEXT)")
            db.execute("CREATE TABLE leverage_learning_supplements(scenario_id TEXT, opportunity_id TEXT, cells TEXT)")
            db.execute("CREATE TABLE leverage_evaluations(evaluation_id INTEGER PRIMARY KEY, at_ms INTEGER, window TEXT, subject TEXT, versus TEXT, question TEXT, conclusion TEXT, body TEXT)")
            db.executemany("INSERT INTO leverage_learning_examples VALUES(?,?,?)", [("a", 1, '{"x":1}'), ("b", 1, "{}"), ("c", 1, '{"y":2}')])
            db.execute("INSERT INTO leverage_evaluations VALUES(1,1,'w','s','v','q','NOT_BETTER','{}')")
            db.commit()
            db.close()
            out, st = I.leverage(p)
        self.assertEqual(st["independent_opportunities"], 2)
        self.assertEqual(st["quarantined_empty"], 1)
        self.assertIn("INCOMPLETE_EVIDENCE", out[0]["flags"])
        self.assertEqual(out[0]["category"], "LEVERAGE_SELECTION")
