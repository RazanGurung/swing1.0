import json
import unittest

from harness import Lab, START

import correction as CR  # fusion-lab
from economicslab import research as RES


class FusionConsumesEconomicsProposals(unittest.TestCase):
    def test_proposal_written_by_economics_is_reviewed_by_real_fusion(self):
        lab = Lab()
        try:
            h = dict(family="CALIBRATED_PROBABILITY", changes=dict(calib_slope=[1.0, 0.8]), question="is the forecast over-confident?", pattern="OVERCONFIDENCE", causal_stage="EXPECTED_VALUE", mechanism="shrinks stated confidence toward 50%")
            spec = RES.challenger_spec(h, "primary@1", "d" * 64, dict(pattern="OVERCONFIDENCE"), START, lab.eco.proto)
            doc = RES.proposal_document(spec, 40, START)
            d = lab.eco.paths.publish / "research-inbox"
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{doc['proposal_id']}.json").write_text(json.dumps(doc))
            self.assertEqual(lab.fusion.paths.economics_inbox_dir, d)
            out = CR.consume(lab.fusion, lab.clock())
            self.assertGreaterEqual(out["seen"], 1, out)
            self.assertIsNotNone(CR.proposal_state(lab.fusion.db, doc["proposal_id"]))
            # whatever the verdict, the incumbent policy parameters are untouched
            self.assertNotIn("calib_slope", lab.fusion.params("primary@1"))
        finally:
            lab.close()

    def test_economics_never_writes_fusion_state(self):
        lab = Lab()
        try:
            lab.decide(0.7, slot=100)
            before = lab.fusion.db.execute("SELECT count(*) FROM fusion_decisions").fetchone()[0]
            lab.clock.t += 20 * 14_400_000
            lab.eco.tick()
            self.assertEqual(lab.fusion.db.execute("SELECT count(*) FROM fusion_decisions").fetchone()[0], before)
        finally:
            lab.close()

    def test_unsupported_automatic_modes_before_track_a_end(self):
        lab = Lab()
        try:
            lab.clock.t = 1798737840799 - 1000
            with self.assertRaises(PermissionError):
                lab.eco.set_mode("CANARY_PAPER", "t", "x", True, True)
            lab.clock.t = 1798737840799 + 1000
            with self.assertRaises(PermissionError):
                lab.eco.set_mode("CANARY_PAPER", "t", "date alone", False, False)
            self.assertEqual(lab.eco.mode(), "OBSERVE_ONLY")
        finally:
            lab.close()


if __name__ == "__main__":
    unittest.main()
