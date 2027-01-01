"""Candle-bounded outcomes: intervals, never point estimates; conservative <= optimistic; never confirmable. Synthetic bars."""
import unittest

import synth
from replaylab import bounded as BD
from replaylab import config as C

PROTO, _ = C.load_protocol()
B = synth.B
T = synth.EPOCH_4H


def bars(*ohlc, gap=False):
    return [dict(open_ms=T + (i + (2 if gap and i else 0)) * B, o=o, h=h, l=l, c=c) for i, (o, h, l, c) in enumerate(ohlc)]


class Bounded(unittest.TestCase):
    def test_a_quiet_winner_has_equal_bounds_and_pays_both_fees(self):
        r = BD.estimate(1, 5, 500.0, 40, bars((100, 101, 99.8, 100.5), (100.5, 102, 100.4, 102)), PROTO)
        self.assertTrue(r.resolved)
        self.assertEqual(r.conservative, r.optimistic)
        gross = 500 * 5 * (102 / 100 - 1)
        self.assertLess(r.conservative, gross)                      # fees and slippage were charged
        self.assertGreater(r.conservative, 0)
        self.assertIn("FUNDING_NOT_OBSERVED", r.flags)
        self.assertEqual(r.evidence, "CANDLE_BOUNDED_ESTIMATE")

    def test_a_wick_to_the_liquidation_price_splits_the_bounds(self):
        r = BD.estimate(1, 10, 500.0, 40, bars((100, 100.2, 88.0, 99.0), (99.0, 101, 98.5, 100.5)), PROTO)
        self.assertEqual(r.conservative, -500.0)
        self.assertGreater(r.optimistic, -500.0)
        self.assertLess(r.conservative, r.optimistic)
        self.assertIn("LIQUIDATION_DEPENDS_ON_INTRABAR_PATH", r.flags)

    def test_a_close_beyond_liquidation_is_liquidated_in_both_bounds(self):
        r = BD.estimate(1, 20, 500.0, 40, bars((100, 100, 90, 92), (92, 93, 85, 86)), PROTO)
        self.assertEqual((r.conservative, r.optimistic), (-500.0, -500.0))

    def test_shorts_mirror_longs(self):
        up = BD.estimate(1, 3, 500.0, 40, bars((100, 103, 99.9, 102), (102, 104, 101, 103)), PROTO)
        dn = BD.estimate(-1, 3, 500.0, 40, bars((100, 100.1, 97, 98), (98, 99, 96, 97)), PROTO)
        self.assertGreater(up.conservative, 0)
        self.assertGreater(dn.conservative, 0)

    def test_the_loss_never_exceeds_the_margin(self):
        r = BD.estimate(1, 1, 500.0, 40, bars((100, 100, 1, 1), (1, 1, 1, 1)), PROTO)
        self.assertGreaterEqual(r.conservative, -500.0)

    def test_an_incomplete_or_gapped_horizon_is_unresolved_not_guessed(self):
        one = BD.estimate(1, 3, 500.0, 40, bars((100, 101, 99, 100)), PROTO)
        self.assertEqual(one.status, "UNRESOLVED")
        self.assertIsNone(one.conservative)
        gap = BD.estimate(1, 3, 500.0, 40, bars((100, 101, 99, 100), (100, 101, 99, 100), gap=True), PROTO)
        self.assertEqual(gap.status, "UNRESOLVED")
        self.assertIn("PATH_COVERAGE_GAP", gap.flags)

    def test_leverage_above_the_ceiling_is_refused_not_clamped(self):
        with self.assertRaises(Exception):
            BD.estimate(1, 21, 500.0, 40, bars((100, 101, 99, 100), (100, 101, 99, 100)), PROTO)

    def test_the_conservative_bound_never_exceeds_the_optimistic_bound(self):
        import random
        rnd = random.Random(3)
        for _ in range(300):
            o = 100.0
            b = []
            for _ in range(2):
                c = o * (1 + rnd.uniform(-0.08, 0.08))
                b.append((o, max(o, c) * (1 + rnd.uniform(0, 0.05)), min(o, c) * (1 - rnd.uniform(0, 0.05)), c))
                o = c
            for lev in (1, 3, 10, 20):
                r = BD.estimate(rnd.choice((1, -1)), lev, 500.0, 40, bars(*b), PROTO)
                self.assertLessEqual(r.conservative, r.optimistic + 1e-9)


if __name__ == "__main__":
    unittest.main()
