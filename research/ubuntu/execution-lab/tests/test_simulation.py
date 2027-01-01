import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from simulation import (Exit, InvariantError, LeverageError, PositionBook, PositionSpec, Reduce, check_leverage, evidence as EV, lifecycle, simulate)  # noqa: E402
from simulation.portfolio import Account, CapitalError  # noqa: E402
from simulation.reconciliation import replay_central_order  # noqa: E402
from tests.synthmarket import B, H, MIN, T0, Market, flat, piecewise, ramp  # noqa: E402

HORIZON = T0 + 2 * B


class Hold:
    def decide(self, ctx):
        return None


class StopPct:
    def __init__(self, pct):
        self.pct = pct

    def decide(self, ctx):
        return Exit("stop") if ctx.pnl_pct <= -self.pct else None


class ReduceOnce:
    def __init__(self, at_pct, frac):
        self.at, self.frac, self.done = at_pct, frac, False

    def decide(self, ctx):
        if not self.done and ctx.pnl_pct >= self.at:
            self.done = True
            return Reduce(self.frac, "take partial profit")


def spec(lev=3, margin=500.0, side=1, asset="BTC", decision=T0, entry=T0 + MIN, **kw):
    return PositionSpec("pf", "pol", "v1", "opp1", asset, side, lev, margin, decision, entry, **kw)


def run(m, s, rule=None, now=HORIZON + 10 * MIN, horizon=HORIZON, tr=None, **kw):
    return simulate(s, m.md, tr or [dict(t_ms=s.entry_ms, fraction=1.0)], rule or Hold(), horizon, now, **kw)


class LeverageCeiling(unittest.TestCase):
    def test_rejects_everything_above_twenty_or_invalid(self):
        for bad in (21, 40, 100, -1, 1.5, float("nan"), float("inf"), True, None, "5", [3]):
            with self.assertRaises(LeverageError):
                check_leverage(bad)
        for ok in range(0, 21):
            self.assertEqual(check_leverage(ok), ok)
        with self.assertRaises(LeverageError):
            check_leverage(0, allow_zero=False)

    def test_position_spec_cannot_exceed_twenty(self):
        for bad in (21, 40, 0):
            with self.assertRaises(LeverageError):
                spec(lev=bad)
        self.assertEqual(spec(lev=20).notional_usd, 10_000)


class Invariants(unittest.TestCase):
    def test_book_invariants(self):
        b = PositionBook(spec())
        b.fill(1.0, 100.0, 1)
        with self.assertRaises(InvariantError):
            b.close(1.5, 101, 2, "x")                 # closed quantity cannot exceed filled quantity
        b.close(0.4, 101, 2, "partial")
        self.assertAlmostEqual(b.open_qty(), 0.6)
        b.close(0.6, 101, 3, "rest")
        self.assertTrue(b.finished)
        with self.assertRaises(InvariantError):
            b.close(0.1, 101, 4, "again")             # a settled position cannot settle twice
        with self.assertRaises(InvariantError):
            b.fill(1, 100, 5)

    def test_liquidated_position_cannot_recover(self):
        b = PositionBook(spec())
        b.fill(1.0, 100.0, 1)
        b.liquidate(2)
        for fn in (lambda: b.close(1, 120, 3, "x"), lambda: b.fill(1, 100, 3), lambda: b.liquidate(4)):
            with self.assertRaises(InvariantError):
                fn()

    def test_released_margin_is_not_profit(self):
        b = PositionBook(spec(lev=4))
        b.fill(2.0, 100.0, 1)
        b.close(1.0, 100.0, 2, "flat")
        self.assertAlmostEqual(b.released_margin_usd(), 25.0)              # 1 * 100 / 4
        self.assertLess(b.realized_trading_usd(), 0)                       # flat price: only fees, never the released margin

    def test_capital_never_reserved_or_settled_twice(self):
        a = Account(1000)
        a.reserve("p1", 400)
        with self.assertRaises(CapitalError):
            a.reserve("p1", 100)
        with self.assertRaises(CapitalError):
            a.reserve("p2", 700)
        a.release("p1", 25.0, 1)
        self.assertAlmostEqual(a.equity(), 1025.0)
        with self.assertRaises(CapitalError):
            a.release("p1", 25.0, 2)
        with self.assertRaises(CapitalError):
            a.reserve("p1", 1)                                              # a settled id is never reused

    def test_lifecycle(self):
        lifecycle.check(None, "OPPORTUNITY_DETECTED")
        lifecycle.check("OPEN", "CLOSED")
        for prev, new in (("CLOSED", "OPEN"), ("LIQUIDATED", "POSITION_MONITORING"), ("EXPIRED", "OPEN"), ("OPEN", "OPPORTUNITY_DETECTED")):
            with self.assertRaises(lifecycle.TransitionError):
                lifecycle.check(prev, new)
        with self.assertRaises(lifecycle.TransitionError):
            lifecycle.check(None, "OPEN")


class Settlement(unittest.TestCase):
    def test_uptrend_long_matches_central_funding_and_formula(self):
        m = Market({"BTC": ramp(50_000, 0.002)})
        try:
            s = spec(lev=3)
            r = run(m, s)
            self.assertEqual(r.status, "SETTLED")
            self.assertEqual(r.evidence, EV.POSITION_SPECIFIC_SIMULATION)
            self.assertFalse(r.approximate)
            fee = m.mech["fee"]
            e = dict(at=r.entry_ms, px=r.entry_px, margin=r.qty * r.entry_px / 3)
            funding = m.mech["margin"].evaluate(m.feed, m.books, "BTC", e, 1, r.qty, r.exit_ms, fee)["funding_usd"]
            expect = r.qty * (1 * (r.exit_px - r.entry_px) - fee * (r.exit_px + r.entry_px)) + funding
            self.assertAlmostEqual(r.net_pnl_usd, expect, places=6)
            self.assertAlmostEqual(r.funding_usd, funding, places=8)
            self.assertAlmostEqual(r.notional_usd, 1500)
            self.assertGreater(r.net_pnl_usd, 0)
            self.assertGreater(r.mfe_usd, 0)
        finally:
            m.close()

    def test_short_in_uptrend_loses(self):
        m = Market({"BTC": ramp(50_000, 0.002)})
        try:
            self.assertLess(run(m, spec(lev=2, side=-1)).net_pnl_usd, 0)
        finally:
            m.close()

    def test_liquidation_is_final_even_if_price_recovers(self):
        # -6% crash then full recovery: 20x isolated long is liquidated (threshold ~ -3.7%) and cannot earn the recovery.
        f = piecewise([(T0, 50_000), (T0 + 1 * H, 47_000), (T0 + 2 * H, 50_000), (T0 + 2 * B, 56_000)])
        m = Market({"BTC": f})
        try:
            r = run(m, spec(lev=20))
            self.assertEqual(r.status, "LIQUIDATED")
            self.assertTrue(r.liquidated)
            self.assertLessEqual(r.net_pnl_usd, 0)
            self.assertGreaterEqual(r.net_pnl_usd, -500.0 - 1e-6)
            low = run(m, spec(lev=2))                                       # the same path at 2x survives and profits
            self.assertEqual(low.status, "SETTLED")
            self.assertGreater(low.net_pnl_usd, 0)
        finally:
            m.close()

    def test_different_leverage_changes_execution_price_with_depth(self):
        # thin book: a bigger position walks deeper levels, so its average fill is worse than the 1x fill
        m = Market({"BTC": flat(50_000)}, book_size=0.013)
        try:
            small = run(m, spec(lev=1, margin=200))
            big = run(m, spec(lev=5, margin=200))
            self.assertGreater(big.entry_px, small.entry_px)
            self.assertGreater(big.slippage_usd, small.slippage_usd)
        finally:
            m.close()

    def test_insufficient_liquidity_is_not_filled_never_zero_pnl_claim(self):
        m = Market({"BTC": flat(50_000)}, book_size=0.0125, depth_levels=1)    # 0.0125 BTC at the top only: far below a 20x 500 USD order
        try:
            r = run(m, spec(lev=20))
            self.assertEqual(r.status, "NOT_FILLED")
            self.assertIn("NO_EXPOSURE", r.flags)
        finally:
            m.close()

    def test_entry_requires_a_quote_observed_after_the_decision(self):
        m = Market({"BTC": flat(50_000)}, t_end=T0 + 5 * MIN)
        try:
            r = run(m, spec(decision=T0 + 10 * MIN, entry=T0 + 11 * MIN), now=T0 + 20 * MIN, horizon=T0 + 30 * MIN)
            self.assertEqual(r.status, "UNRESOLVED")                       # nothing observable after the decision: missing evidence, never a zero result
            self.assertIsNone(r.net_pnl_usd)
        finally:
            m.close()

    def test_stop_executes_at_a_later_quote_not_the_trigger_price(self):
        f = piecewise([(T0, 50_000), (T0 + 30 * MIN, 50_000), (T0 + 31 * MIN, 49_000), (T0 + 2 * H, 49_000), (T0 + 2 * B, 50_000)])
        m = Market({"BTC": f})
        try:
            r = run(m, spec(lev=2), StopPct(0.01))
            self.assertEqual(r.exit_reason, "stop")
            trigger = next(x["t"] for x in r.timeline if x["event"] == "EXIT_TRIGGER")
            self.assertGreater(r.exit_ms, trigger)
            self.assertLess(r.exit_px, r.entry_px * 0.991)      # filled near the stop distance, after a latency, not at a favourable price
            self.assertLess(r.net_pnl_usd, 0)
        finally:
            m.close()

    def test_no_future_information_reaches_the_rule(self):
        seen = []

        class Spy:
            def decide(self, ctx):
                seen.append(ctx.now)

        m = Market({"BTC": ramp(50_000, 0.001)})
        try:
            now = T0 + 2 * H
            r = run(m, spec(), Spy(), now=now, horizon=HORIZON)
            self.assertEqual(r.status, "OPEN")                               # not yet resolvable at `now`
            self.assertTrue(seen and max(seen) <= now)
            self.assertIsNone(r.net_pnl_usd)                                  # an open position is never reported as a result
        finally:
            m.close()

    def test_partial_exit_updates_quantity_and_costs(self):
        m = Market({"BTC": ramp(50_000, 0.004)})
        try:
            r = run(m, spec(lev=3), ReduceOnce(0.005, 0.5))
            self.assertEqual(r.status, "SETTLED")
            self.assertEqual(sum(1 for x in r.timeline if x["event"] == "EXIT_FILL"), 2)
            whole = run(m, spec(lev=3))
            self.assertNotAlmostEqual(r.net_pnl_usd, whole.net_pnl_usd, places=3)
            self.assertGreater(r.fees_usd, whole.fees_usd * 0.99)
        finally:
            m.close()

    def test_staged_entry_blends_prices_and_flags_approximation(self):
        m = Market({"BTC": ramp(50_000, 0.002)})
        try:
            s = spec(lev=3)
            r = run(m, s, tr=[dict(t_ms=s.entry_ms, fraction=0.5), dict(t_ms=s.entry_ms + 30 * MIN, fraction=0.5)])
            self.assertEqual(r.status, "SETTLED")
            self.assertIn("TRANCHE_ISOLATED_MARGIN", r.flags)
            self.assertTrue(r.approximate)
            self.assertAlmostEqual(r.notional_usd, 1500)
        finally:
            m.close()

    def test_missing_marks_during_position_are_never_assumed_harmless(self):
        m = Market({"BTC": ramp(50_000, 0.002)}, drop_marks=[(T0 + 2 * H, T0 + 3 * H)])
        try:
            r = run(m, spec(lev=3))
            self.assertIn(r.status, ("SETTLED", "UNRESOLVED"))
            if r.status == "SETTLED":
                self.assertEqual(r.evidence, EV.INCOMPLETE_EVIDENCE)
                self.assertIn("PATH_COVERAGE_GAP", r.flags)
                self.assertEqual(r.bounds["lower_usd"], -500.0)
            self.assertFalse(EV.confirmable(r.evidence))
        finally:
            m.close()

    def test_funding_can_eliminate_profit(self):
        m = Market({"BTC": ramp(50_000, 0.0001)}, rate=0.003)                 # 0.3% per hour: huge funding paid by longs
        try:
            r = run(m, spec(lev=10))
            self.assertLess(r.funding_usd, 0)
            self.assertLess(r.net_pnl_usd, 0)
        finally:
            m.close()

    def test_unresolved_when_funding_rates_missing(self):
        m = Market({"BTC": ramp(50_000, 0.002)}, funding=False)
        try:
            r = run(m, spec())
            self.assertEqual(r.status, "UNRESOLVED")
            self.assertIsNone(r.net_pnl_usd)
            self.assertEqual(r.evidence, EV.UNRESOLVED)
        finally:
            m.close()

    def test_prospective_provenance_label(self):
        m = Market({"BTC": ramp(50_000, 0.002)})
        try:
            self.assertEqual(run(m, spec(), provenance="PROSPECTIVE").evidence, EV.PROSPECTIVE_SHADOW_EXECUTION)
        finally:
            m.close()

    def test_scaled_estimate_is_labelled_and_not_confirmable(self):
        est = EV.scaled_margin_estimate(10.0, 250.0)
        self.assertEqual(est["net_pnl_usd"], 5.0)
        self.assertTrue(est["approximate"])
        self.assertFalse(EV.confirmable(est["evidence"]))

    def test_deterministic(self):
        m = Market({"BTC": ramp(50_000, 0.002)})
        try:
            a, b = run(m, spec()), run(m, spec())
            self.assertEqual(a.to_dict(), b.to_dict())
            self.assertEqual(spec().simulation_id, spec().simulation_id)
            self.assertNotEqual(spec(lev=3).simulation_id, spec(lev=4).simulation_id)
        finally:
            m.close()


class Reconciliation(unittest.TestCase):
    def central_order(self, m, pnl_shift=0.0, px_exit=None):
        e = dict(at=T0 + MIN, px=50_000.0, margin=500, notional=1500, leverage=3)
        exit_at = HORIZON + MIN
        px_exit = px_exit or 50_400.0
        side = 1
        qty = 1500 / 50_000.0
        fee = m.mech["fee"]
        risk = m.mech["margin"].evaluate(m.feed, m.books, "BTC", e, side, qty, exit_at, fee)
        pnl = round(max(-500, qty * (side * (px_exit - e["px"]) - fee * (px_exit + e["px"])) + risk["funding_usd"]), 8)
        return dict(asset="BTC", start=T0, p=0.6, status="closed", entry=e, exit=dict(at=exit_at, px=px_exit, reason="target", settlement=risk), pnl=pnl + pnl_shift)

    def test_exact_replay(self):
        m = Market({"BTC": ramp(50_000, 0.002)})
        try:
            self.assertEqual(replay_central_order(self.central_order(m), m.md)["classification"], "EXACT_REPLAY")
        finally:
            m.close()

    def test_accounting_mismatch_is_reported_not_hidden(self):
        m = Market({"BTC": ramp(50_000, 0.002)})
        try:
            self.assertEqual(replay_central_order(self.central_order(m, pnl_shift=0.5), m.md)["classification"], "ACCOUNTING_MISMATCH")
            self.assertEqual(replay_central_order(self.central_order(m, pnl_shift=5e-6), m.md)["classification"], "WITHIN_ROUNDING_TOLERANCE")
        finally:
            m.close()

    def test_missing_funding_is_classified(self):
        m = Market({"BTC": ramp(50_000, 0.002)}, funding=False)
        try:
            o = self.central_order(m) if False else dict(asset="BTC", start=T0, p=0.6, status="closed", entry=dict(at=T0 + MIN, px=50_000.0, margin=500, notional=1500),
                                                           exit=dict(at=HORIZON + MIN, px=50_400.0, reason="target"), pnl=1.0)
            self.assertIn(replay_central_order(o, m.md)["classification"], ("MISSING_FUNDING", "INCOMPLETE_MARKET_PATH"))
        finally:
            m.close()

    def test_open_order_is_unresolved(self):
        m = Market({"BTC": flat(50_000)})
        try:
            self.assertEqual(replay_central_order(dict(asset="BTC", start=T0, p=0.6, status="open", entry="{}", exit=None, pnl=None), m.md)["classification"], "UNRESOLVED")
        finally:
            m.close()


if __name__ == "__main__":
    unittest.main()
