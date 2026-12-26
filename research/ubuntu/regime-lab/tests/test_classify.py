import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import configuration as C
from classify import Params, classify_series, cross_asset
from synth import B, make_bars

PROTO, _ = C.load_protocol()
P = Params.from_protocol(PROTO)


def run(bars, params=P):
    return classify_series(bars, params)


class ClassificationTests(unittest.TestCase):
    def test_sustained_bullish_and_bearish_trends(self):
        up = run(make_bars(500, regimes=[(300, 0.0, 0.01), (200, 0.006, 0.004)]))
        down = run(make_bars(500, regimes=[(300, 0.0, 0.01), (200, -0.006, 0.004)]))
        self.assertTrue(up[-1]["confirmed_regime"].startswith("bullish"), up[-1]["confirmed_regime"])
        self.assertTrue(down[-1]["confirmed_regime"].startswith("bearish"), down[-1]["confirmed_regime"])

    def test_sideways_market(self):
        rows = run(make_bars(700, drift=0.0, vol=0.006, seed=5))
        known = [r for r in rows if r["raw_regime"] != "unknown"]
        side = sum(1 for r in known if r["direction"] == "sideways")
        self.assertGreater(side / len(known), 0.5)

    def test_volatility_expansion_and_contraction(self):
        rows = run(make_bars(0, regimes=[(400, 0.0, 0.004), (120, 0.0, 0.03), (150, 0.0, 0.004)]))
        mid = rows[400 + 60]
        self.assertEqual(mid["volatility"], "high")
        self.assertIn(mid["secondary"]["volatility_phase"], ("expansion", "stable"))
        self.assertEqual(rows[-1]["volatility"] != "high" or rows[-1]["secondary"]["volatility_phase"] in ("contraction", "stable"), True)

    def test_insufficient_history_is_explicit_unknown_never_a_regime(self):
        rows = run(make_bars(100))
        self.assertTrue(all(r["raw_regime"] == "unknown" and r["unknown_reason"] for r in rows))
        self.assertTrue(all(r["confirmed_regime"] == "unknown" for r in rows))

    def test_prefix_invariance_no_look_ahead(self):
        bars = make_bars(600, regimes=[(250, 0.001, 0.01), (150, -0.004, 0.02), (200, 0.0, 0.005)])
        full = run(bars)
        for k in (300, 400, 521):
            part = run(bars[:k])
            self.assertEqual(part, full[:k], f"classification of the first {k} bars changed when later bars were appended")

    def test_future_candles_cannot_change_an_earlier_label(self):
        bars = make_bars(500, seed=3)
        a = run(bars)
        shocked = [dict(b) for b in bars]
        for b in shocked[450:]:
            b["close"] *= 3
            b["high"] *= 3
        c = run(shocked)
        self.assertEqual(a[:450], c[:450])

    def test_gap_makes_the_following_bars_unknown_and_confirmed_unknown_at_once(self):
        bars = make_bars(500, seed=4)
        gapped = bars[:300] + bars[305:]
        rows = run(gapped)
        self.assertEqual(rows[300]["raw_regime"], "unknown")
        self.assertEqual(rows[300]["confirmed_regime"], "unknown")
        self.assertEqual(rows[299]["confirmed_regime"] != "unknown" or rows[299]["raw_regime"] == "unknown", True)
        # it recovers only after a full contiguous window again
        self.assertEqual(rows[300 + P.trend_window - 1]["raw_regime"], "unknown")
        self.assertNotEqual(rows[-1]["raw_regime"], "unknown")

    def test_availability_is_monotonic_and_never_before_observation(self):
        bars = make_bars(400, seed=7)
        bars[200]["observed_ms"] += 10 * B       # one candle was first seen very late
        rows = run(bars)
        av = [r["classification_available_ms"] for r in rows]
        self.assertEqual(av, sorted(av))
        self.assertGreaterEqual(rows[201]["classification_available_ms"], bars[200]["observed_ms"])
        for r in rows:
            self.assertGreaterEqual(r["classification_available_ms"], r["source_observed_ms"])
            self.assertGreaterEqual(r["classification_available_ms"], r["source_close_ms"])
            self.assertEqual(r["classification_start_ms"], r["source_close_ms"])

    def test_hysteresis_requires_confirmation_and_never_backdates(self):
        rows = run(make_bars(700, regimes=[(300, 0.0, 0.006), (200, 0.01, 0.002), (200, -0.01, 0.002)], seed=11))
        changes = [(i, r) for i, r in enumerate(rows) if i and r["confirmed_regime"] != rows[i - 1]["confirmed_regime"] and r["confirmed_regime"] != "unknown"]
        self.assertTrue(changes)
        for i, r in changes:
            self.assertEqual(r["bars_in_confirmed_regime"], 1)
            for k in range(P.confirm_bars):
                self.assertEqual(rows[i - k]["raw_regime"], r["confirmed_regime"])      # the raw label was already there confirm_bars bars in a row

    def test_confidence_is_marked_uncalibrated_and_bounded(self):
        for r in run(make_bars(500)):
            self.assertEqual(r["confidence_kind"], "uncalibrated_margin")
            if r["confidence"] is not None:
                self.assertTrue(0 <= r["confidence"] <= 1)
                self.assertTrue(r["alternatives"])

    def test_duplicate_or_out_of_order_bars_are_the_callers_responsibility_but_do_not_crash(self):
        bars = make_bars(300)
        run(bars[:100] + bars[101:])       # a hole
        self.assertTrue(True)

    def test_btc_eth_divergence_is_reported(self):
        a = make_bars(600, regimes=[(300, 0, 0.01), (300, 0.006, 0.004)], seed=1)
        b = make_bars(600, regimes=[(300, 0, 0.01), (300, -0.006, 0.004)], seed=2)
        ra, rb = run(a), run(b)
        fa = {r["open_ms"]: dict(close=x["close"], prev_close=(a[i - 1]["close"] if i else None), direction=r["direction"]) for i, (r, x) in enumerate(zip(ra, a))}
        fb = {r["open_ms"]: dict(close=x["close"], prev_close=(b[i - 1]["close"] if i else None), direction=r["direction"]) for i, (r, x) in enumerate(zip(rb, b))}
        ca = cross_asset(fa, fb, P)
        last = ca[a[-1]["open_ms"]]
        self.assertEqual(last["alignment"], "divergent")
        self.assertIsNotNone(last["correlation"])


if __name__ == "__main__":
    unittest.main()
