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
