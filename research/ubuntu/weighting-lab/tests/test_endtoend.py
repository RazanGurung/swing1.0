"""One long end-to-end run through the real engine against a synthetic Central ledger: shadow registration, settlement, fixed-window
independent reviews, research memory, champion logic and published reports - with no manual steps and no peeking at outcomes."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import configuration as C  # noqa: E402
from tests import synth  # noqa: E402

B = C.B


class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.ledger, cls.clock, cls.paths, cls.tmp = synth.make_engine(synth.Market(seed=33, signal=0.0))
        synth.run_slots(cls.eng, cls.ledger, cls.clock, 1000, 260, step_min=240)

    @classmethod
    def tearDownClass(cls):
        cls.ledger.close()
        cls.eng.close()

    def test_reviews_finalize_on_a_fixed_window_and_are_immutable(self):
        reviews = self.eng.db.execute("SELECT * FROM statistical_reviews").fetchall()
        self.assertGreater(len(reviews), 0, "challengers created on day one must complete their fixed window")
        for r in reviews:
            body = json.loads(r["body"])
            self.assertIn(r["verdict"], C.TERMINAL + (C.V_REJECTED, C.V_INCONCLUSIVE))
            w = body["summary"]["window"]
            self.assertEqual(w["end_block"] - w["first_block"], self.eng.proto["review"]["min_blocks"])
            self.assertEqual(body["summary"]["financial"]["status"], "SUPPLEMENTARY")
        n = self.eng.db.execute("SELECT count(*) FROM statistical_reviews").fetchone()[0]
        self.eng.run("cycle", True, "timer")
        self.assertEqual(n, self.eng.db.execute("SELECT count(*) FROM statistical_reviews").fetchone()[0], "a finished review is never repeated")

    def test_no_signal_market_yields_no_accepted_policy_and_honest_conclusion(self):
        self.assertEqual(self.eng.db.execute("SELECT count(*) FROM policy_status WHERE verdict='RESEARCH_ACCEPTED'").fetchone()[0], 0)
        perf = json.loads((self.paths.publish / "performance.json").read_text())["data"]
        self.assertIn(perf["conclusion"], ("NO_CONFIRMED_IMPROVEMENT", "DYNAMIC_WEIGHTING_UNDERPERFORMING"))
        self.assertEqual(self.eng.db.execute("SELECT count(*) FROM champion_history").fetchone()[0], 0)
        integ = json.loads((self.paths.publish / "integration" / "central-weighting-shadow.json").read_text())["data"]
        self.assertIsNone(integ["champion"])
        self.assertFalse(integ["production_activation"])

    def test_every_failed_experiment_is_remembered_with_its_evidence(self):
        finals = self.eng.db.execute("SELECT count(*) FROM policy_status WHERE verdict IN ('NO_MEASURABLE_IMPROVEMENT','DEGRADED','RESEARCH_REJECTED')").fetchone()[0]
        mem = self.eng.db.execute("SELECT * FROM research_memory").fetchall()
        self.assertEqual(finals, len(mem))
        for m in mem:
            self.assertGreater(m["evidence_n"], 100)
            self.assertIn("paired Brier gain", m["finding"])

    def test_every_decision_precedes_its_target_and_reproduces_the_incumbent(self):
        bad = self.eng.db.execute("SELECT count(*) FROM shadow_decisions WHERE registered_ms >= (slot+2)*?", (B,)).fetchone()[0]
        self.assertEqual(bad, 0)
        rows = self.eng.db.execute("SELECT s.p_combined sp, o.central_p cp FROM shadow_decisions s JOIN observations o USING(asset,slot) WHERE s.policy_id='central_replica@1'").fetchall()
        self.assertGreater(len(rows), 300)
        self.assertTrue(all(r["sp"] == r["cp"] for r in rows))
        self.assertEqual(self.eng.db.execute("SELECT count(*) FROM incidents WHERE kind='replica_mismatch'").fetchone()[0], 0)

    def test_reliability_correlation_and_deterioration_snapshots_exist_and_are_honest(self):
        rel = json.loads((self.paths.publish / "reliability.json").read_text())["data"]
        life = [x for x in rel["assets"]["BTC"] if x["window"] == "lifetime" and x["member"] == "price"][0]
        self.assertGreater(life["n"], 100)
        self.assertLessEqual(life["effective_n"], life["n"])
        corr = json.loads((self.paths.publish / "correlations.json").read_text())["data"]["assets"]["BTC"]
        self.assertTrue(any(p["forecast_correlation"] is not None for p in corr["pairs"]))
        self.assertTrue(rel["deterioration"]["BTC"])
        pol = json.loads((self.paths.publish / "policies.json").read_text())["items"]
        self.assertTrue(any(p["role"] == "incumbent" for p in pol))
        self.assertTrue(all(p["interim"]["note"] for p in pol))

    def test_historical_reconstruction_is_separate_from_prospective_evidence(self):
        cmp_ = json.loads((self.paths.publish / "comparisons.json").read_text())["data"]
        self.assertTrue(cmp_["historical_reconstruction"])
        for h in cmp_["historical_reconstruction"]:
            self.assertEqual(h["provenance"], "HISTORICAL_RECONSTRUCTION")
        hist = json.loads((self.paths.publish / "history" / "BTC.json").read_text())["data"]
        self.assertEqual(hist["provenance"], "PROSPECTIVE_SHADOW")


if __name__ == "__main__":
    unittest.main()
