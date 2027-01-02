"""Paired-replay claim consumer and activation-stage registry (pure). WRITTEN, NOT RUN: the testing freeze is in force."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from promotionlab.evolution import paired as PR  # noqa: E402


class Claim(unittest.TestCase):
    def test_only_participation_central_or_fusion_cells_are_claimed(self):
        self.assertTrue(PR.handles({"scan": "PARTICIPATION", "cell": [["engine", "CENTRAL"]]}))
        self.assertTrue(PR.handles({"scan": "PARTICIPATION", "cell": [["policy", "primary@1"]]}))
        self.assertFalse(PR.handles({"scan": "PARTICIPATION", "cell": [["engine", "OTHER"]]}))
        self.assertFalse(PR.handles({"scan": "CALIBRATION", "cell": [["engine", "CENTRAL"]]}))

    def test_off_without_the_switch_and_only_when_it_is_the_declared_owner(self):
        with tempfile.TemporaryDirectory() as d:
            p = SimpleNamespace(state=d)
            self.assertEqual(PR.owner(p), "LEGACY_PRIVATE")          # no owner file: the deployed private workspace keeps ownership
            self.assertFalse(PR.enabled(p))
            (Path(d) / PR.SWITCH).write_text("")
            self.assertFalse(PR.enabled(p))                          # the switch alone never hands ownership over
            (Path(d) / PR.OWNER_FILE).write_text("INTEGRATED")
            self.assertTrue(PR.enabled(p))                           # declared owner AND switch
            (Path(d) / PR.OWNER_FILE).write_text("SOMETHING-ELSE")
            self.assertEqual(PR.owner(p), "DISABLED")                # an ambiguous owner runs nothing
            self.assertFalse(PR.enabled(p))

    def test_ambiguous_identity_is_refused(self):
        rows = [{"asset": "BTC", "slot": 1}, {"asset": "BTC", "slot": 1}]
        with self.assertRaises(ValueError):
            PR.unique(rows)


if __name__ == "__main__":
    unittest.main()
