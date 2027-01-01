"""Specialist identity, attribution and lifecycle helpers (pure). WRITTEN, NOT RUN: the testing freeze is in force; verification belongs to an independent run."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import synth  # noqa: E402,F401
from evolution import feedback as FB  # noqa: E402

REG = {"lr_v1": {"1", "2"}, "gbm": {"7"}}


class Identity(unittest.TestCase):
    def test_registered_member_is_one_specialist_in_two_roles(self):
        r = FB.identify({"id": "lr_v1", "version": "2"}, REG, members=("lr_v1",))
        self.assertEqual(r["status"], FB.MAPPED)
        self.assertEqual(set(r["roles"]), {"REGISTERED_MODEL", "FUSION_MEMBER"})
        self.assertEqual(r["version"], "2")

    def test_unknown_version_stays_unknown(self):
        r = FB.identify({"id": "lr_v1", "version": "9"}, REG)
        self.assertEqual(r["status"], FB.MAPPED)
        self.assertIsNone(r["version"])
        self.assertFalse(r["version_known"])

    def test_unknown_name_is_not_routed(self):
        self.assertEqual(FB.identify("ghost", REG)["status"], FB.UNMAPPED)
        self.assertEqual(FB.identify(None, REG)["status"], FB.UNMAPPED)

    def test_benchmark_plus_another_role_is_ambiguous(self):
        r = FB.identify("central", {"central": {"1"}}, benchmarks=("central",))
        self.assertEqual(r["status"], FB.AMBIGUOUS)
        self.assertIsNone(r["model_id"])


class Attribution(unittest.TestCase):
    def test_right_but_ignored_is_a_fusion_finding(self):
        self.assertEqual(FB.attribute(0.8, True, False), (True, "SPECIALIST_RIGHT_FUSION_IGNORED"))

    def test_wrong_and_followed_is_a_specialist_finding(self):
        self.assertEqual(FB.attribute(0.8, False, True), (False, "SPECIALIST_WRONG_FUSION_FOLLOWED"))

    def test_no_direction_and_unknown_are_never_counted(self):
        self.assertEqual(FB.attribute(0.5, True, True), (None, "NO_DIRECTION"))
        self.assertEqual(FB.attribute(None, True, True), (None, "UNKNOWN"))


class Lifecycle(unittest.TestCase):
    def test_steps_in_order_only(self):
        self.assertEqual(FB.advance("CREATED", "ROUTED"), "ROUTED")
        self.assertEqual(FB.advance("CREATED", "SHADOW_TESTING"), "CREATED")  # a skipped step is not inferred
        self.assertEqual(FB.advance("CREATED", "bogus"), "CREATED")

    def test_terminal_never_moves(self):
        self.assertEqual(FB.advance("EXCLUDED", "ROUTED"), "EXCLUDED")
        self.assertEqual(FB.advance("CONSUMED", "EXPIRED"), "EXPIRED")

    def test_replacement_keeps_lineage_and_is_never_automatic(self):
        r = FB.replacement_lineage("lr_v1", "lr_v2")
        self.assertTrue(r["inherits_feedback"])
        self.assertFalse(r["replaced_automatically"])


if __name__ == "__main__":
    unittest.main()
