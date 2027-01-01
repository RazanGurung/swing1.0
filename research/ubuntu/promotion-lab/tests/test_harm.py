"""A correction that helps one asset and hurts another is not carried forward on its average."""
import random
import unittest

from promotionlab.evolution import harm as H
from promotionlab.evolution import improvement as IMP


def noisy(mean, n, seed, sd=0.01):
    g = random.Random(seed)
    return [g.gauss(mean, sd) for _ in range(n)]


class Assess(unittest.TestCase):
    def test_btc_gain_cannot_hide_an_eth_loss(self):
        btc, eth = noisy(0.02, 40, 1), noisy(-0.012, 40, 2)
        r = H.assess({"BTC": btc, "ETH": eth}, btc + eth)
        self.assertEqual(r["groups"]["ETH"]["verdict"], H.HARM)
        self.assertEqual(r["groups"]["BTC"]["verdict"], H.BENEFIT)
        self.assertTrue(r["masked_harm"])                                  # the pooled mean is positive
        self.assertTrue(r["blocks_global_promotion"])
        self.assertEqual(r["deployment"], "SUPPORTED_BUT_NOT_DEPLOYABLE")
        self.assertIn("cannot apply a correction to one asset", r["reason"])

    def test_a_scoped_form_is_deployable_only_when_the_receiver_can_consume_it(self):
        btc, eth = noisy(0.02, 40, 1), noisy(-0.012, 40, 2)
        r = H.assess({"BTC": btc, "ETH": eth}, btc + eth, scoped_consumable=True)
        self.assertEqual(r["deployment"], "SCOPED_DEPLOYABLE:BTC")
        self.assertIn("BTC", r["scoped_options"])
        self.assertTrue(r["scoped_options"]["BTC"]["others_unchanged"])

    def test_harm_everywhere_is_globally_harmful(self):
        a, b = noisy(-0.02, 40, 3), noisy(-0.015, 40, 4)
        self.assertEqual(H.assess({"BTC": a, "ETH": b}, a + b)["deployment"], "GLOBAL_HARMFUL")

    def test_a_consistent_gain_is_supported_for_every_subgroup(self):
        a, b = noisy(0.02, 40, 5), noisy(0.018, 40, 6)
        r = H.assess({"BTC": a, "ETH": b}, a + b)
        self.assertEqual((r["deployment"], r["harmed"], r["blocks_global_promotion"], r["masked_harm"]), ("GLOBAL_SUPPORTED", [], False, False))

    def test_a_subgroup_without_enough_evidence_is_untested_not_safe(self):
        a, b = noisy(0.02, 40, 7), noisy(-0.05, 4, 8)
        r = H.assess({"BTC": a, "ETH": b}, a + b)
        self.assertEqual(r["groups"]["ETH"]["verdict"], H.INSUFF)
        self.assertEqual(r["untested"], ["ETH"])
        self.assertEqual(r["deployment"], "GLOBAL_SUPPORTED_SUBGROUPS_UNTESTED")
        self.assertIn("absence of evidence", r["reason"])

    def test_noise_is_not_reported_as_harm_or_benefit(self):
        a, b = noisy(0.0, 40, 9), noisy(0.0, 40, 10)
        r = H.assess({"BTC": a, "ETH": b}, a + b)
        self.assertEqual([r["groups"][k]["verdict"] for k in ("BTC", "ETH")], [H.NOTDIST, H.NOTDIST])
        self.assertEqual(r["deployment"], "NO_SUPPORTED_CORRECTION")

    def test_the_judgement_is_deterministic(self):
        a, b = noisy(0.02, 30, 11), noisy(-0.01, 30, 12)
        self.assertEqual(H.assess({"BTC": a, "ETH": b}, a + b), H.assess({"BTC": a, "ETH": b}, a + b))


class Wired(unittest.TestCase):
    """The existing adaptive-learning summary carries the harm verdict and will not forward a correction that harms an asset."""

    def blocks(self, btc_gain, eth_gain, n=24):
        g = random.Random(5)
        inc, sel = {}, {}
        for b in range(n):
            ib, ie = 0.25 + g.gauss(0, .004), 0.25 + g.gauss(0, .004)
            inc[b] = dict(n=50, brier=(ib + ie) / 2, brier_BTC=ib, brier_ETH=ie)
            sb, se = ib - btc_gain + g.gauss(0, .002), ie - eth_gain + g.gauss(0, .002)
            sel[b] = dict(n=50, brier=(sb + se) / 2, brier_BTC=sb, brier_ETH=se)
        return {"incumbent": inc, "__selector__": sel}, list(range(n)), {b: dict(method="x", n_train=100) for b in range(n)}

    def test_an_asset_loss_downgrades_the_next_action(self):
        by, blocks, commits = self.blocks(0.03, -0.02)
        out = IMP.summarize(by, blocks, commits, {}, "HISTORICAL_WALK_FORWARD")
        self.assertEqual(out["asset_harm"]["groups"]["ETH"]["verdict"], H.HARM)
        self.assertEqual(out["next"], "RETAIN_INCUMBENT")

    def test_a_gain_on_both_assets_is_not_blocked(self):
        by, blocks, commits = self.blocks(0.03, 0.025)
        out = IMP.summarize(by, blocks, commits, {}, "HISTORICAL_WALK_FORWARD")
        self.assertEqual(out["asset_harm"]["harmed"], [])
        self.assertFalse(out["promotion_eligible"])                       # historical evidence never makes a correction promotable


if __name__ == "__main__":
    unittest.main()
