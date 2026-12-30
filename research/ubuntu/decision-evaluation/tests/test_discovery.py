"""Generic discovery on blind synthetic worlds: a planted interaction nobody names is found, a world with no structure yields nothing (and says how much it looked), the past-only binning cannot see
the future, and an action the system never takes is found as a participation gap."""
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import discovery as DS  # noqa: E402

SLOT_MS = 4 * 3600 * 1000
T0 = 1_760_000_000_000


def world(n=1500, seed=1, interaction=None, long_only=False, trade_rate=0.5):
    """n independent opportunities. `interaction` = (regime, forecast direction, shift in return on margin for TRADES). Everything else is noise."""
    rnd = random.Random(seed)
    rows = []
    for i in range(n):
        p = 0.35 + rnd.random() * 0.30
        regime = rnd.choice(["R1", "R2", "R3", "R4"])
        fdir = "LONG_FORECAST" if p > 0.5 else "SHORT_FORECAST"
        trade = rnd.random() < trade_rate and (not long_only or p > 0.5)
        shift = 0.0
        if interaction and regime == interaction[0] and fdir == interaction[1]:
            shift = interaction[2]
        elif interaction and regime == interaction[0] and fdir != interaction[1]:
            shift = -interaction[2]                      # cancels the regime's marginal effect, so neither dimension alone shows it
        ret = rnd.gauss(0, 0.03) + shift
        rows.append(dict(review_id=f"R{i:05d}", source_engine="FUSION", portfolio_id="fusion-primary", policy_id="primary@1", asset="ETH" if i % 2 else "BTC", slot=i // 2, target_ms=T0 + (i // 2) * SLOT_MS,
                         action="TRADE" if trade else "NO_TRADE", side=1 if trade and p > 0.5 else -1 if trade else None, leverage=2 if trade else 0, margin_usd=500.0, regime=regime, p_fused=p,
                         uncertainty=rnd.random() * 0.5, realized_net_usd=ret * 500 if trade else None, alt_net_usd=None if trade else rnd.gauss(0, 0.03) * 500, alt_margin_usd=None if trade else 500.0,
                         first_stop=None if trade else "NEGATIVE_EXPECTED_VALUE", financial_outcome="PROFIT"))
    return rows


def cands(res):
    return [(tuple(c["dims"]), c["effect"]) for c in res["candidates"]]


class Discovery(unittest.TestCase):
    def test_an_unnamed_interaction_is_found_without_being_told_where_to_look(self):
        out = DS.run_all(world(interaction=("R2", "LONG_FORECAST", -0.05)))
        found = cands(out["trades"])
        self.assertTrue(found, out["trades"])
        top_dims, effect = found[0]
        self.assertEqual(set(top_dims), {"regime", "forecast_direction"})
        self.assertLess(effect, 0)
        self.assertEqual(out["trades"]["candidates"][0]["evidence_class"], "ASSOCIATION")        # an association, never a cause
        self.assertGreaterEqual(len(out["trades"]["candidates"][0]["reviews"]), 1)

    def test_a_world_with_no_structure_yields_nothing_and_records_how_much_was_examined(self):
        for seed in (1, 2, 3, 4):
            out = DS.run_all(world(seed=seed))
            for k in ("trades", "abstentions", "participation"):
                self.assertEqual(out[k]["candidates"], [], (seed, k, out[k]["candidates"][:1]))
                self.assertGreater(out[k]["tested_cells"], 100)                 # it looked, widely, and abstained
                self.assertIsNotNone(out[k]["null_threshold"])
            self.assertEqual(out["trades"]["status"], "NOTHING_RELIABLE_FOUND")

    def test_an_action_the_system_never_takes_is_found_as_a_participation_gap(self):
        out = DS.run_all(world(long_only=True, trade_rate=0.7))
        found = cands(out["participation"])
        self.assertTrue(found)
        self.assertIn("forecast_direction", found[0][0])
        top = out["participation"]["candidates"][0]
        self.assertEqual(top["cell"], [["forecast_direction", "SHORT_FORECAST"]])      # reported once, from the side that is unusual
        self.assertLess(top["effect"], 0)                                          # SHORT forecasts take part far less than the rest

    def test_participation_is_not_explained_by_descriptors_of_the_result(self):
        out = DS.run_all(world(trade_rate=0.5))
        for c in out["participation"]["candidates"]:
            self.assertFalse({"leverage_bucket", "first_stop"} & set(c["dims"]))

    def test_the_search_is_deterministic(self):
        w = world(interaction=("R3", "SHORT_FORECAST", 0.05))
        a, b = DS.run_all(w), DS.run_all(w)
        self.assertEqual(a["trades"]["candidates"], b["trades"]["candidates"])
        self.assertEqual(a["trades"]["null_threshold"], b["trades"]["null_threshold"])

    def test_numeric_bins_use_only_earlier_decisions(self):
        w = world(n=400)
        before = {r["review_id"]: dict(r["_dims"]) for r in DS.annotate([dict(r) for r in w])}
        changed = [dict(r) for r in w]
        for r in changed:
            if r["target_ms"] >= T0 + 150 * SLOT_MS:
                r["uncertainty"] = 99.0                                          # a wild future
                r["p_fused"] = 0.99
        after = {r["review_id"]: dict(r["_dims"]) for r in DS.annotate(changed)}
        early = [k for k, r in zip([x["review_id"] for x in w], w) if r["target_ms"] < T0 + 150 * SLOT_MS]
        self.assertEqual([before[k] for k in early], [after[k] for k in early])

    def test_too_little_history_leaves_a_numeric_dimension_out_instead_of_filling_it(self):
        rows = DS.annotate(world(n=100))
        first = rows[0]["_dims"]
        self.assertNotIn("uncertainty", first)
        self.assertIn("asset", first)

    def test_a_tiny_sample_is_insufficient_evidence_not_a_finding(self):
        out = DS.run_all(world(n=30, interaction=("R2", "LONG_FORECAST", -0.2)))
        self.assertEqual(out["trades"]["candidates"], [])
        self.assertIn(out["trades"]["status"], ("INSUFFICIENT_EVIDENCE", "NO_GROUPS_LARGE_ENOUGH", "NOTHING_RELIABLE_FOUND"))

    def test_an_effect_that_holds_in_only_one_half_of_time_is_not_reported(self):
        w = world(n=1600)
        for r in w:                                                              # a loss pattern present only in the first half
            if r["regime"] == "R2" and r["p_fused"] > 0.5 and r["action"] == "TRADE" and r["target_ms"] < T0 + 400 * SLOT_MS:
                r["realized_net_usd"] -= 0.08 * 500
        out = DS.run_all(w)
        for c in out["trades"]["candidates"]:
            self.assertGreater(min(c["halves"][0] * c["effect"], c["halves"][1] * c["effect"]), 0)


if __name__ == "__main__":
    unittest.main()
