"""Financial calculations: liquidation geometry against Central's own function, candidate arithmetic, margin rules, drawdown states, capital reservation."""
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import configuration as C  # noqa: E402
from adapters import mechanics  # noqa: E402
from allocation import joint  # noqa: E402
from drawdown import state as dd  # noqa: E402
from leverage import candidates as cand, liquidation as liq  # noqa: E402
from risk_budget.limits import Limits, validate_decision  # noqa: E402
from sizing import margin as sizing  # noqa: E402
from tests import synth  # noqa: E402

H = 3_600_000
PROTO, _ = C.load_protocol()


def build_feed(paths, start_ms, end_ms, maximum=40, rate=0.0):
    paths.paper_feed_db.parent.mkdir(parents=True, exist_ok=True)
    paths.books_db.parent.mkdir(parents=True, exist_ok=True)
    f = sqlite3.connect(paths.paper_feed_db)
    f.executescript("create table marks(c,t,mark,oracle,maximum);create table rates(c,h,source,seen,rate);")
    for coin in C.ASSETS:
        f.executemany("insert into marks values(?,?,?,?,?)", [(coin, t, 100.0, 100.0, maximum) for t in range(start_ms, end_ms + 1, 30_000)])
        for h in range(start_ms // H * H - 2 * H, end_ms // H * H + 3 * H, H):
            f.execute("insert into rates values(?,?,?,?,?)", (coin, h, h, h, rate))
    f.commit()
    f.close()
    b = sqlite3.connect(paths.books_db)
    b.execute("create table books(coin,bucket,t,seen,bid,ask,depth)")
    b.commit()
    b.close()


class LiquidationMatchesCentral(unittest.TestCase):
    def test_closed_form_equals_central_margin_evaluate(self):
        h = synth.Harness()
        try:
            at = 1_000_000_000
            build_feed(h.paths, at - 60_000, at + 600_000, maximum=40)
            mech = mechanics.load(h.paths, PROTO["mechanics_sha256"])
            rate, approx = liq.maintenance_rate(40)
            self.assertFalse(approx)
            self.assertAlmostEqual(rate, 0.0125)
            with mechanics.public_feeds(h.paths) as (feed, books):
                for side in (1, -1):
                    for lev in (1, 2, 3, 5, 10, 15, 20):
                        qty = lev * 500 / 100.0
                        e = dict(at=at, px=100.0, margin=500)
                        r = mech["margin"].evaluate(feed, books, "BTC", e, side, qty, at + 300_000, 0.0005)
                        self.assertIsNotNone(r["liquidation_px"], (side, lev))
                        ours = liq.liquidation_price(side, 100.0, lev, 0.0005, rate)
                        self.assertAlmostEqual(r["liquidation_px"], max(0, ours), places=9, msg=f"side {side} lev {lev}")
        finally:
            h.close()

    def test_unknown_venue_leverage_is_flagged_approximate(self):
        r, approx = liq.maintenance_rate(None)
        self.assertTrue(approx)
        self.assertEqual(r, 0.5 / liq.DEFAULT_MAX_VENUE_LEVERAGE)

    def test_distance_shrinks_with_leverage_and_is_direction_symmetric_in_sign(self):
        rate = 0.0125
        ds = [liq.liquidation_distance(1, l, 0.0005, rate) for l in range(1, 21)]
        self.assertTrue(all(a > b for a, b in zip(ds, ds[1:])))
        self.assertTrue(all(liq.liquidation_distance(-1, l, 0.0005, rate) > 0 for l in range(1, 21)))


class CandidateArithmetic(unittest.TestCase):
    def ctx(self, **kw):
        c = dict(side=1, entry_px=50000.0, bid=49999.5, ask=50000.5, capacity=100.0, budget_usd=60.0, stress=0.012)
        c.update(kw)
        return c

    def test_exposure_identities_hold_for_every_leverage(self):
        lim = Limits(PROTO, 10000)
        cs = cand.candidates(self.ctx(), lambda l: 400.0, lim)
        for c in cs[1:]:
            self.assertAlmostEqual(c["notional_usd"], 400.0 * c["leverage"])
            self.assertAlmostEqual(c["quantity"], c["notional_usd"] / 50000.0)
            self.assertAlmostEqual(c["cost_usd"], c["notional_usd"] * (2 * 0.0005 + 2 * 0.0001 + (50000.5 / 49999.5 - 1)), places=9)
        self.assertEqual((cs[0]["margin_usd"], cs[0]["notional_usd"], cs[0]["quantity"]), (0.0, 0.0, 0.0))     # zero exposure is a first-class action

    def test_risk_budget_and_liquidity_reasons_match_central_formula(self):
        lim = Limits(PROTO, 10000)
        c = self.ctx(budget_usd=24.0, stress=0.012)                       # 500*l*0.012 <= 24  ->  l <= 4
        cs = cand.candidates(c, lambda l: 500.0, lim)
        self.assertEqual(cand.max_feasible(cs), 4)
        self.assertIn("RISK_BUDGET_EXCEEDED", cs[5]["rejections"])
        self.assertEqual(cand.margin_scaled_cap(24.0, 0.012, 100.0, 50000.0, 500.0), 4)
        thin = cand.candidates(self.ctx(capacity=0.02, budget_usd=1000), lambda l: 500.0, lim)      # 0.02 coin = 1000 USD of liquidity
        self.assertIn("INSUFFICIENT_LIQUIDITY", thin[3]["rejections"])
        self.assertEqual(cand.max_feasible(thin), 2)

    def test_stale_data_and_integrity_failure_remove_every_trade(self):
        lim = Limits(PROTO, 10000)
        for flag, code in (("stale", "STALE_MARKET_DATA"), ("integrity_failure", "MODEL_INTEGRITY_FAILURE")):
            cs = cand.candidates(self.ctx(**{flag: True}), lambda l: 100.0, lim)
            self.assertEqual(cand.max_feasible(cs), 0)
            self.assertTrue(all(code in c["rejections"] for c in cs[1:]))

    def test_funding_is_unknown_not_zero_when_no_rate_is_available(self):
        lim = Limits(PROTO, 10000)
        cs = cand.candidates(self.ctx(), lambda l: 100.0, lim)
        self.assertIsNone(cs[3]["funding_usd"])
        paid = cand.candidates(self.ctx(funding_rate_hourly=0.0001), lambda l: 100.0, lim)[3]["funding_usd"]
        received = cand.candidates(self.ctx(side=-1, funding_rate_hourly=0.0001), lambda l: 100.0, lim)[3]["funding_usd"]
        self.assertAlmostEqual(paid, -300 * 0.0001 * 8)                   # longs pay a positive rate
        self.assertAlmostEqual(received, 300 * 0.0001 * 8)                # shorts receive it

    def test_short_and_long_both_have_liquidation_distances(self):
        lim = Limits(PROTO, 10000)
        for side in (1, -1):
            cs = cand.candidates(self.ctx(side=side, max_venue_leverage=40), lambda l: 100.0, lim)
            self.assertTrue(all(c["liquidation_distance"] > 0 for c in cs[1:]))
            self.assertFalse(cs[5]["liquidation_approximate"])


class MarginAndLimits(unittest.TestCase):
    def test_every_margin_rule_is_clamped_to_the_hard_ceiling(self):
        lim = Limits(PROTO, 10000)
        ctx = dict(budget_usd=100.0, stress=0.001, range_1h=0.0001)
        for rule in sizing.RULES:
            m = sizing.margin_for(rule, ctx, 3, lim, dict(usd=99999, fraction=0.9), PROTO, kelly_usd=99999)
            self.assertLessEqual(m, lim.margin_ceiling() + 1e-9, rule)
            self.assertGreaterEqual(m, 0)
        self.assertLessEqual(lim.margin_ceiling(), 10000 * PROTO["hard_limits"]["max_margin_fraction_of_equity"])

    def test_risk_budget_sizing_holds_exposure_constant_across_leverage(self):
        lim = Limits(PROTO, 100000)
        ctx = dict(budget_usd=50.0, stress=0.01)
        n = [sizing.risk_budget(ctx, l, lim, {}) * l for l in (1, 2, 4, 5)]
        self.assertTrue(all(abs(x - n[0]) < 1e-9 for x in n), n)           # notional = budget / stress for every leverage

    def test_volatility_scaling_only_reduces(self):
        lim = Limits(PROTO, 10000)
        calm = sizing.volatility_scaled(dict(range_1h=0.001), 2, lim, dict(usd=500), PROTO["volatility"])
        wild = sizing.volatility_scaled(dict(range_1h=0.04), 2, lim, dict(usd=500), PROTO["volatility"])
        self.assertEqual(calm, 500)
        self.assertAlmostEqual(wild, 500 * PROTO["volatility"]["min_scale"])

    def test_limits_shrink_with_equity_and_committed_exposure(self):
        a, b = Limits(PROTO, 10000), Limits(PROTO, 10000, committed_margin=2500, committed_notional=39000, open_positions=2)
        self.assertGreater(a.margin_ceiling(), b.margin_ceiling())
        self.assertEqual(b.slots_left, 0)
        self.assertTrue(validate_decision(3, 100.0, b))
        self.assertEqual(Limits(PROTO, 0).margin_ceiling(), 0)

    def test_effective_portfolio_leverage_is_bounded_below_the_single_position_ceiling(self):
        self.assertLess(PROTO["hard_limits"]["max_aggregate_notional_to_equity"], C.MAX_LEVERAGE)


class Drawdown(unittest.TestCase):
    def test_states_escalate_and_recover_through_recovery(self):
        eq = [10000] * 3 + [9890, 9700, 9400, 9100, 9300, 9500, 9800, 9900, 9970, 10000, 10040, 10080, 10120, 10160, 10200]
        states, _ = dd.replay(list(enumerate(eq)), PROTO)
        seq = [s[1] for s in states]
        self.assertEqual(seq[0], "NORMAL")
        self.assertIn("CAUTION", seq)
        self.assertEqual(seq[eq.index(9100)], "CAPITAL_PRESERVATION")
        self.assertIn("RECOVERY", seq)
        self.assertEqual(seq[-1], "NORMAL")
        for _, s, d, why in states:
            self.assertTrue(why)

    def test_every_state_only_reduces_exposure(self):
        for s in PROTO["drawdown"]["states"]:
            self.assertLessEqual(PROTO["drawdown"]["exposure_multiplier"][s], 1.0)
            self.assertLessEqual(PROTO["drawdown"]["leverage_ceiling"][s], C.MAX_LEVERAGE)
        self.assertEqual(Limits(PROTO, 10000, state="CAPITAL_PRESERVATION").margin_ceiling(), 0)
        self.assertEqual(Limits(PROTO, 10000, state="DEFENSIVE").max_leverage, 2)

    def test_state_is_a_pure_function_of_equity_history(self):
        eq = list(enumerate([10000, 9800, 9500, 9700, 9900, 10000]))
        self.assertEqual(dd.replay(eq, PROTO), dd.replay(eq, PROTO))


class Reservations(unittest.TestCase):
    def test_second_opportunity_cannot_spend_the_same_capital(self):
        r = joint.Reservations(PROTO, 10000, 0, 0, 0, "NORMAL")
        first = r.available_before()
        a = r.reserve("BTC", 1000, 4000)
        b = r.reserve("ETH", 1000, 4000)
        self.assertEqual(a["available_before_usd"], first)
        self.assertAlmostEqual(b["available_before_usd"], first - 1000)
        self.assertAlmostEqual(b["available_after_usd"], first - 2000)
        self.assertEqual(r.limits().slots_left, 0)

    def test_correlated_same_direction_positions_are_scaled_down_but_hedges_are_not(self):
        same = joint.correlation_scale(1, 1000, 1, 1000, 0.8)
        hedge = joint.correlation_scale(1, 1000, -1, 1000, 0.8)
        self.assertLess(same, 1.0)
        self.assertEqual(hedge, 1.0)
        self.assertAlmostEqual(joint.combined_risk((1000, 1000), 0.8) * same, 1000 * 2 ** 0.5, places=6)     # reduced to the independent-pair risk, no further
        self.assertEqual(joint.correlation_scale(1, 1000, 1, 1000, 0.0), 1.0)                              # uncorrelated: nothing to reduce
        self.assertLess(joint.correlation_scale(1, 1000, 1, 1000, 1.0), joint.correlation_scale(1, 1000, 1, 1000, 0.5))

    def test_processing_order_is_deterministic(self):
        items = [dict(asset="ETH", priority=1.0), dict(asset="BTC", priority=1.0), dict(asset="SOL", priority=2.0)]
        self.assertEqual([i["asset"] for i in joint.order_for_allocation(items)], ["SOL", "BTC", "ETH"])


if __name__ == "__main__":
    unittest.main()
