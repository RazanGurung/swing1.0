"""Timing semantics reconciled from the deployed observe-only release (9769c56-observe2).

An opportunity that had already matured when the engine first imported it is historical, however long the engine has been running. An estimate
counts as prospective only if it was issued after the engine started, after the opportunity was registered and before the target bar closed.
"""
import json
import unittest

from harness import Lab, B

from economicslab.engine import timely


class Timely(unittest.TestCase):
    D = {"provenance": "PROSPECTIVE_SHADOW", "registered_ms": 1_000, "target_ms": 2_000}

    def test_requires_registration_after_the_engine_started_and_issue_before_the_target(self):
        self.assertTrue(timely(self.D, 900, 1_500))
        self.assertTrue(timely(self.D, 1_000, 1_000))            # boundary: registered at start, issued at registration
        self.assertFalse(timely(self.D, 1_100, 1_500))           # registered before the engine existed
        self.assertFalse(timely(self.D, 900, 2_000))             # issued when the target bar has closed
        self.assertFalse(timely(self.D, 900, 2_500))             # issued after the outcome could be known
        self.assertFalse(timely(self.D, 900, 900))               # issued before the opportunity was registered

    def test_only_prospective_shadow_provenance_can_qualify(self):
        for prov in ("HISTORICAL_RECONSTRUCTION", "", None):
            self.assertFalse(timely(dict(self.D, provenance=prov), 900, 1_500))


class AlreadyMaturedOnImport(unittest.TestCase):
    def test_an_opportunity_matured_before_import_is_historical_and_never_prospective(self):
        lab = Lab()
        try:
            lab.decide(0.7, slot=100)
            lab.clock.t = max(lab.clock.t, (100 + 2) * B + 3 * B)    # the target has closed before the economics engine ever runs
            lab.eco.tick()
            rows = lab.eco.db.execute("SELECT body FROM eco_estimates WHERE policy='economics_calibrated'").fetchall()
            self.assertTrue(rows)
            for (body,) in rows:
                self.assertEqual(json.loads(body)["evidence"], "HISTORICAL_RECONSTRUCTION")
            prospective = lab.eco.db.execute("SELECT count(*) FROM eco_comparisons WHERE evidence_class='PROSPECTIVE_SHADOW_LEVEL1' AND matched>0").fetchone()[0]
            self.assertEqual(prospective, 0)
        finally:
            lab.close()


if __name__ == "__main__":
    unittest.main()
