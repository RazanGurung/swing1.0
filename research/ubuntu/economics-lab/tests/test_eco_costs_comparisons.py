import json
import random
import unittest

from harness import Lab, B

from economicslab import accounting as ACC
from economicslab import config as CFG
from economicslab import costs as COST
from economicslab import economics_core as EC
from economicslab import evaluate as EVAL

PROTO, _ = CFG.load_protocol()


def pairs(n, factor, seed=3):
    rnd = random.Random(seed)
    out = []
    for _ in range(n):
        spread = 0.0002 + rnd.random() * 0.0002
        pred = COST.predicted_explicit(spread)
        notional = 500 * 5
        real = pred * factor * notional                     # fees+slippage in USD
        p = COST.pair(pred + 0.0001, spread, real * 0.8, real * 0.2, 500, 5)
        out.append(p)
    return out


class CostEstimation(unittest.TestCase):
    def test_too_few_pairs_keeps_the_incumbent_estimate(self):
        e = COST.estimate(pairs(5, 2.0), PROTO)
        self.assertEqual((e["status"], e["scale"], e["bias"]), ("INSUFFICIENT_EVIDENCE", 1.0, 0.0))

    def test_systematic_underestimate_is_detected_shrunk_and_bounded(self):
        e = COST.estimate(pairs(40, 1.5), PROTO)
        self.assertEqual(e["status"], "COST_BIAS_DETECTED")
        self.assertGreater(e["scale"], 1.0)
        lo, hi = EC.BOUNDS["cost_scale"]
        self.assertTrue(lo <= e["scale"] <= hi)
        self.assertLess(e["scale"], 1.5 + 0.2)                  # shrinkage and the explicit part only: never beyond the realised ratio

    def test_a_correct_estimate_is_not_rejected(self):
        e = COST.estimate(pairs(40, 1.0), PROTO)
        self.assertEqual((e["status"], e["scale"]), ("INCUMBENT_COST_NOT_REJECTED", 1.0))

    def test_missing_inputs_are_never_imputed(self):
        self.assertIsNone(COST.pair(0.001, 0.0002, None, 1.0, 500, 5))
        self.assertIsNone(COST.pair(0.001, 0.0002, 1.0, 1.0, 0, 5))

    def test_funding_is_carried_through_not_calibrated(self):
        p = COST.pair(0.0020, 0.0003, 0.0, 0.0, 500, 5)         # free execution, predicted total 0.2%
        self.assertAlmostEqual(p["realised_equivalent_total"], 0.0020 - COST.predicted_explicit(0.0003))


class Accounting(unittest.TestCase):
    def test_missed_value_and_avoided_loss(self):
        a = ACC.missed_value([dict(r_dir=0.01, cost=0.001), dict(r_dir=-0.01, cost=0.001), dict(r_dir=None, cost=0.001)])
        self.assertEqual((a["would_have_gained"], a["would_have_lost"], a["rejected_matured"]), (1, 1, 2))
        self.assertAlmostEqual(a["missed_value_usd"], 500 * 0.009)
        self.assertAlmostEqual(a["avoided_loss_usd"], 500 * 0.011)
        self.assertEqual(a["evidence_class"], "LEVEL_1_CANDLE")

    def test_empty_is_stated_not_zero_gain(self):
        self.assertEqual(ACC.missed_value([])["verdict"], "NO_MATURED_REJECTIONS")

    def test_a_policy_that_does_not_trade_earns_exactly_zero(self):
        self.assertEqual(ACC.policy_row(1, False, 0.05, 0.001)["pnl_usd"], 0.0)

    def test_level1_matched_comparison_can_never_be_validated(self):
        rnd = random.Random(1)
        inc = {i: dict(time=i, pnl_usd=0.0, traded=False, notional_usd=0.0, margin_usd=0.0, liquidated=False) for i in range(300)}
        chal = {i: ACC.policy_row(i, True, 0.01 + rnd.random() * 0.001, 0.001) for i in range(300)}
        rep = EVAL.compare(inc, chal, PROTO, "PROSPECTIVE_SHADOW_LEVEL1", prospective_weeks=52)
        self.assertNotEqual(rep["verdict"], "VALIDATED_IMPROVEMENT")
        self.assertEqual(rep["verdict"], "PRELIMINARY_IMPROVEMENT")


class TickWiring(unittest.TestCase):
    def test_tick_scores_actions_compares_policies_and_publishes_accounting(self):
        lab = Lab()
        try:
            for sl in range(100, 140):
                lab.decide(0.52 + (sl % 9) * 0.04, slot=sl)
                for a in ("BTC", "ETH"):
                    lab.candles.set(a, (sl + 2) * B, 100.0, 100.0 + (sl % 5 - 2) * 0.1)
                    lab.candles.set(a, (sl + 3) * B, 100.0, 100.0 + (sl % 5 - 2) * 0.2)
            lab.clock.t = 300 * B
            r = lab.eco.tick()
            self.assertEqual(r["status"], "OK", r)
            self.assertGreater(r["actions_new"], 0)
            self.assertGreater(r["comparisons_new"], 0)
            pub = lab.eco.paths.publish
            acts = json.loads((pub / "actions.json").read_text())["data"]["rows"]
            self.assertTrue(acts)
            for a in acts:
                self.assertLessEqual(a["best"].get("leverage", 0), 20)
            comps = json.loads((pub / "comparisons.json").read_text())["data"]["rows"]
            self.assertTrue(all(c["verdict"] != "VALIDATED_IMPROVEMENT" for c in comps))
            self.assertIn("accounting", json.loads((pub / "abstentions.json").read_text())["data"])
            n = lab.eco.db.execute("SELECT count(*) FROM eco_actions").fetchone()[0]
            lab.clock.t += 1000
            lab.eco.tick()
            self.assertEqual(lab.eco.db.execute("SELECT count(*) FROM eco_actions").fetchone()[0], n)      # idempotent
            self.assertEqual(lab.eco.mode(), "OBSERVE_ONLY")
            self.assertFalse(list((pub / "research-inbox").glob("*.json")) if (pub / "research-inbox").exists() else [])   # observe-only writes no proposal
        finally:
            lab.close()


if __name__ == "__main__":
    unittest.main()
