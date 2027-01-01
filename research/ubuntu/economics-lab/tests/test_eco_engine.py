import unittest

from harness import Lab, B, START


class EngineSmoke(unittest.TestCase):
    def test_tick_over_a_real_fusion_database(self):
        lab = Lab()
        try:
            rec = lab.decide(0.7, slot=100)
            lab.clock.t = max(lab.clock.t, (100 + 2) * B + 3 * B)
            r = lab.eco.tick()
            self.assertEqual(r["status"], "OK", r)
            self.assertEqual(r["fusion"], "OK")
            self.assertGreaterEqual(r["opportunities_new"], 1)
            self.assertTrue((lab.eco.paths.publish / "manifest.json").is_file())
        finally:
            lab.close()


if __name__ == "__main__":
    unittest.main()
