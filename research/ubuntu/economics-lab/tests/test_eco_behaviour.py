import sqlite3
import unittest

from harness import Lab, B

from economicslab import actions as ACT
from economicslab import calibration as CAL
from economicslab import db as DB


class Behaviour(unittest.TestCase):
    def test_tick_is_idempotent(self):
        lab = Lab()
        try:
            lab.decide(0.7, slot=100)
            lab.clock.t += 20 * B
            a = lab.eco.tick()
            n1 = lab.eco.db.execute("SELECT (SELECT count(*) FROM eco_opportunities)+(SELECT count(*) FROM eco_estimates)+(SELECT count(*) FROM eco_snapshots)").fetchone()[0]
            lab.clock.t += 1000
            b = lab.eco.tick()
            n2 = lab.eco.db.execute("SELECT (SELECT count(*) FROM eco_opportunities)+(SELECT count(*) FROM eco_estimates)+(SELECT count(*) FROM eco_snapshots)").fetchone()[0]
            self.assertEqual((a["status"], b["status"]), ("OK", "OK"))
            self.assertEqual(n1, n2)
            self.assertEqual(b["opportunities_new"], 0)
        finally:
            lab.close()

    def test_missing_fusion_database_is_an_incident_not_a_crash_or_a_guess(self):
        lab = Lab()
        try:
            lab.fusion.db.close()
            lab.eco.paths.fusion_db.unlink()
            r = lab.eco.tick()
            self.assertEqual(r["fusion"], "UNAVAILABLE")
            self.assertEqual(lab.eco.db.execute("SELECT count(*) FROM eco_opportunities").fetchone()[0], 0)
            self.assertGreaterEqual(lab.eco.db.execute("SELECT count(*) FROM eco_incidents WHERE kind='FUSION_UNAVAILABLE'").fetchone()[0], 1)
        finally:
            lab.close()

    def test_records_cannot_be_rewritten(self):
        lab = Lab()
        try:
            lab.decide(0.7, slot=100)
            lab.clock.t += 20 * B
            lab.eco.tick()
            with self.assertRaises(sqlite3.DatabaseError):
                lab.eco.db.execute("UPDATE eco_estimates SET body='{}'")
            with self.assertRaises(sqlite3.DatabaseError):
                lab.eco.db.execute("DELETE FROM eco_opportunities")
        finally:
            lab.close()

    def test_frozen_protocol_change_is_refused(self):
        lab = Lab()
        try:
            lab.eco.db.execute("PRAGMA writable_schema=OFF")
            with DB.tx(lab.eco.db):
                pass
            from economicslab import config as CFG
            with self.assertRaises(Exception):
                lab.eco.db.execute("UPDATE eco_protocols SET sha256='x'")
        finally:
            lab.close()

    def test_leverage_never_exceeds_20_and_weak_edge_abstains(self):
        weak = dict(p_adj=0.5088, sigma_8h=0.01119, cost=0.0012816, move_per_sigma=0.8)
        r = ACT.best(weak, 10_000.0)
        self.assertEqual(r["best"]["action"], "NO_TRADE")
        self.assertFalse(r["any_positive_ev"])
        strong = dict(p_adj=0.9, sigma_8h=0.02, cost=0.0005, move_per_sigma=0.8)
        for c in ACT.enumerate_actions(strong, 10_000.0, exchange_cap=50):
            self.assertLessEqual(c.get("leverage", 0), 20)

    def test_calibration_with_too_few_samples_keeps_identity(self):
        import random
        rnd = random.Random(1)
        data = [(i, rnd.random(), rnd.randint(0, 1)) for i in range(30)]
        from economicslab import config as CFG
        proto, _ = CFG.load_protocol()
        out = CAL.select(data, proto["calibration"], 14_400_000)
        self.assertEqual(out["status"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(out["model"]["method"], "IDENTITY")

    def test_candle_outcome_is_never_interpolated(self):
        from economicslab import adapters as AD
        lab = Lab()
        try:
            lab.candles.set("BTC", 1000 * B, 100, 101)
            self.assertIsNone(AD.candle_outcome(lab.candles, "BTC", 1000 * B, 2, B))      # second bar missing
            lab.candles.set("BTC", 1001 * B, 101, 103)
            self.assertAlmostEqual(AD.candle_outcome(lab.candles, "BTC", 1000 * B, 2, B)["ret"], 0.03)
        finally:
            lab.close()


if __name__ == "__main__":
    unittest.main()


class Maturity(unittest.TestCase):
    def test_outcome_is_recorded_from_candles_and_marked_incomplete_without_execution_evidence(self):
        lab = Lab()
        try:
            lab.decide(0.7, slot=100)
            lab.candles.set("BTC", 102 * B, 100.0, 100.5)
            lab.candles.set("BTC", 103 * B, 100.5, 101.0)
            lab.candles.set("ETH", 102 * B, 100.0, 100.5)
            lab.candles.set("ETH", 103 * B, 100.5, 101.0)
            lab.clock.t = 110 * B
            r = lab.eco.tick()
            self.assertEqual(r["status"], "OK", r)
            rows = lab.eco.db.execute("SELECT r_dir,complete,evidence FROM eco_outcomes").fetchall()
            self.assertGreaterEqual(len(rows), 1)
            for row in rows:
                self.assertEqual(row["complete"], 0)                  # candle evidence is Level 1: direction only, never a confirmed execution outcome
                self.assertEqual(row["evidence"], "LEVEL_1_CANDLE")
        finally:
            lab.close()
