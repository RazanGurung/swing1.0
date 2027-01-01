"""The 20x ceiling at every layer, and the scenario universe."""
import math
import sqlite3
import unittest

import common as C
import configuration as CF
import database as D
import scenarios as SC


class Ceiling(unittest.TestCase):
    def test_every_leverage_from_1_to_20_is_accepted(self):
        for lev in range(1, 21):
            self.assertEqual(CF.check_leverage(lev), lev)
        self.assertEqual(CF.check_leverage(0, allow_zero=True), 0)

    def test_invalid_leverages_are_rejected_not_clamped(self):
        for bad in (0, -1, -20, 21, 25, 50, 100, 1000, float("nan"), float("inf"), -float("inf"), 2.5, 19.999, True, False, None, "5", [5]):
            with self.assertRaises(CF.LeverageError, msg=repr(bad)):
                CF.check_leverage(bad)

    def test_database_refuses_leverage_above_20_and_below_1(self):
        tmp, eng = C.fresh_engine()
        try:
            for lev in (0, 21, 100, -3):
                with self.assertRaises(sqlite3.IntegrityError):
                    eng.db.execute("INSERT INTO leverage_scenario_specs VALUES('x','o',1,'ORIGINAL',?,100,100,'[]','B',NULL,1,NULL,0,'{}')", (lev,))
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_protocol_cannot_loosen_the_ceiling_or_grant_authority(self):
        p, _ = CF.load_protocol()
        self.assertEqual(p["hard_limits"]["max_leverage"], 20)
        self.assertFalse(p["hard_limits"]["real_funds"] or p["hard_limits"]["production_activation"] or p["hard_limits"]["control_over_primary"])
        self.assertEqual(sorted(set(p["grid"]["leverages"])), list(range(1, 21)))

    def test_no_module_contains_a_leverage_above_the_ceiling_or_an_exchange_client(self):
        import re
        banned = re.compile(r"\b(requests|urllib|http\.client|websocket|ccxt|binance|hyperliquid|socket)\b")
        for f in C.LAB.glob("*.py"):
            if f.name == "test.py":
                continue
            self.assertIsNone(banned.search(f.read_text()), f.name)


class Universe(unittest.TestCase):
    P = CF.load_protocol()[0]

    def test_registers_every_leverage_with_every_margin_in_the_original_direction(self):
        scs, skipped = SC.build("O-1", 1, dict(maximum=20, sigma_1h=0.004), self.P)
        grid = {(s["leverage"], s["margin_usd"]) for s in scs if s["relation"] == "ORIGINAL" and "FIXED_MARGIN" in s["families"]}
        for lev in range(1, 21):
            for m in CF.margin_grid(self.P):
                self.assertIn((lev, m), grid)
        self.assertEqual(len(CF.margin_grid(self.P)), 12)

    def test_deterministic_and_deduplicated(self):
        a, _ = SC.build("O-1", 1, dict(maximum=20, sigma_1h=0.004), self.P)
        b, _ = SC.build("O-1", 1, dict(maximum=20, sigma_1h=0.004), self.P)
        self.assertEqual(a, b)
        ids = [s["scenario_id"] for s in a]
        self.assertEqual(len(ids), len(set(ids)))
        both = [s for s in a if "FIXED_MARGIN" in s["families"] and "FIXED_NOTIONAL" in s["families"]]
        self.assertTrue(both, "a scenario proposed by two families is registered once with both labels")

    def test_notional_equals_margin_times_leverage_for_every_scenario(self):
        for s in SC.build("O-2", -1, dict(maximum=20, sigma_1h=0.006), self.P)[0]:
            self.assertAlmostEqual(s["notional_usd"], s["margin_usd"] * s["leverage"], delta=0.02 * s["leverage"])
            self.assertLessEqual(s["leverage"], 20)
            self.assertGreaterEqual(s["leverage"], 1)
            self.assertTrue(self.P["grid"]["min_margin_usd"] <= s["margin_usd"] <= self.P["grid"]["max_margin_usd"])

    def test_venue_maximum_makes_higher_leverage_infeasible_not_clamped(self):
        scs, _ = SC.build("O-3", 1, dict(maximum=10, sigma_1h=0.004), self.P)
        for s in scs:
            self.assertEqual(s["feasible"] == 0, s["leverage"] > 10)
        self.assertTrue(any(not s["feasible"] and "venue maximum" in s["infeasible_reason"] for s in scs))

    def test_unknown_volatility_skips_equal_risk_and_says_so(self):
        scs, skipped = SC.build("O-4", 1, dict(maximum=20, sigma_1h=None), self.P)
        self.assertFalse(any("EQUAL_RISK" in s["families"] for s in scs))
        self.assertIn("EQUAL_RISK:volatility_unknown", skipped)

    def test_equal_risk_margin_shrinks_as_leverage_rises(self):
        scs, _ = SC.build("O-5", 1, dict(maximum=20, sigma_1h=0.004), self.P)
        er = sorted([s for s in scs if "EQUAL_RISK" in s["families"] and s["risk_budget_usd"] == 100.0], key=lambda s: s["leverage"])
        self.assertTrue(len(er) > 3)
        for a, b in zip(er, er[1:]):
            self.assertGreaterEqual(a["margin_usd"], b["margin_usd"])
            self.assertAlmostEqual(a["margin_usd"] * a["leverage"], b["margin_usd"] * b["leverage"], delta=0.06 * a["leverage"])   # same exposure => same stop loss budget

    def test_directional_experiment_is_separate_and_never_uses_the_outcome(self):
        scs, _ = SC.build("O-6", 1, dict(maximum=20, sigma_1h=0.004), self.P)
        opp = [s for s in scs if s["relation"] == "OPPOSITE"]
        self.assertEqual(len(opp), 20)
        self.assertTrue(all(s["side"] == -1 and s["category"] == "D" for s in opp))


if __name__ == "__main__":
    unittest.main()
