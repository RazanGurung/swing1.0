"""Full-loop causality and input-integrity tests for the historical simulator."""
import copy
import gzip
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backtest_scanner import (run_backtest_for_coin, load_snapshot_histories, shared_holdout_start,
                             aggregate_performance, calibration_stats, generate_markdown_report)
from scanner_model import Archetypes, compute_vwap_from_candles

BAR = 7_200_000
START = 1_700_006_400_000


def candles(count=500):
    return [dict(t=START+i*BAR, o=100+i, h=101+i, l=99+i, c=100+i,
                 v=1000+i, T=START+(i+1)*BAR-1) for i in range(count)]


def candidate(**inputs):
    return dict(archetype=Archetypes.BREAKOUT_LONG, score=75,
                rangePercentile=50, distFromAthPct=-10)


class BacktestSimulationTests(unittest.TestCase):
    def run_model(self, bars, **kwargs):
        return run_backtest_for_coin("TEST", bars, as_of_ms=START+10_000*BAR, **kwargs)

    def test_short_histories_have_no_evaluable_decision(self):
        for size in (0, 359, 360, 361, 395, 396):
            with self.subTest(size=size):
                self.assertEqual(self.run_model(candles(size)), [])

    @patch("backtest_scanner.classify_opportunity", side_effect=candidate)
    def test_minimum_history_evaluates_one_complete_72h_outcome(self, classifier):
        rows = self.run_model(candles(397))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["outcomeEndTime"]-rows[0]["time"], 72*3_600_000)
        self.assertEqual(classifier.call_count, 1)

    @patch("backtest_scanner.classify_opportunity", side_effect=candidate)
    def test_rolling_windows_match_exact_time_intervals(self, classifier):
        bars = candles()
        bars[300]["h"] += 9  # A skewed range distinguishes HLC3 from close-only VWAP.
        self.run_model(bars, holdout_start_ms=START)
        args = classifier.call_args_list[0].kwargs
        self.assertAlmostEqual(args["day_ntl_vlm"], sum(b["c"]*b["v"] for b in bars[349:361]))
        for name, start in (("vwap30d", 1), ("vwap7d", 277)):
            window = bars[start:361]
            expected = compute_vwap_from_candles(window, lookback_bars=len(window))
            self.assertAlmostEqual(args["active_indicators"][name], expected)
        self.assertAlmostEqual(args["change_24h"], (bars[360]["c"]/bars[348]["c"]-1)*100)

    @patch("backtest_scanner.classify_opportunity", side_effect=candidate)
    def test_decision_and_forward_returns_use_close_times(self, classifier):
        bars = candles()
        row = self.run_model(bars, holdout_start_ms=START)[0]
        self.assertEqual(row["time"], bars[360]["T"]+1)
        self.assertEqual(classifier.call_args_list[0].kwargs["now_ms"], row["time"])
        for hours in (12, 24, 48, 72):
            expected = (bars[360+hours//2]["c"]-bars[360]["c"])/bars[360]["c"]*100-0.1
            self.assertAlmostEqual(row[f"ret{hours}h"], expected)

    @patch("backtest_scanner.classify_opportunity", side_effect=candidate)
    def test_future_price_mutation_changes_labels_not_earlier_features(self, classifier):
        bars = candles()
        original = self.run_model(bars, holdout_start_ms=START)[0]
        earlier_inputs = copy.deepcopy(classifier.call_args_list[0].kwargs)
        for bar in bars[361:]:
            for key in ("o", "h", "l", "c"):
                bar[key] *= 10
        classifier.reset_mock()
        changed = self.run_model(bars, holdout_start_ms=START)[0]
        self.assertEqual(earlier_inputs, classifier.call_args_list[0].kwargs)
        for key in ("time", "price", "score", "archetype", "direction"):
            self.assertEqual(original[key], changed[key])
        self.assertNotEqual(original["ret72h"], changed["ret72h"])

    @patch("backtest_scanner.classify_opportunity", side_effect=candidate)
    def test_development_labels_are_purged_at_shared_holdout_boundary(self, classifier):
        cutoff = START+440*BAR
        rows = self.run_model(candles(), holdout_start_ms=cutoff)
        dev = [row for row in rows if row["split"] == "development"]
        holdout = [row for row in rows if row["split"] == "holdout"]
        self.assertTrue(dev and holdout)
        self.assertTrue(all(row["outcomeEndTime"] < cutoff for row in dev))
        self.assertTrue(all(row["time"] >= cutoff for row in holdout))
        self.assertEqual(holdout[0]["time"], cutoff)

    @patch("backtest_scanner.classify_opportunity", side_effect=candidate)
    def test_cooldown_is_exactly_12h(self, classifier):
        rows = self.run_model(candles(), holdout_start_ms=START)
        self.assertTrue(all(b["time"]-a["time"] == 6*BAR for a, b in zip(rows, rows[1:])))

    def test_excursions_include_the_entry_as_zero_reference_on_both_sides(self):
        for archetype, multiplier in ((Archetypes.BREAKOUT_LONG, 2), (Archetypes.TOP_BREAKDOWN, 0.5)):
            with self.subTest(archetype=archetype):
                bars = candles()
                for bar in bars[361:]:
                    for key in ("o", "h", "l", "c"):
                        bar[key] *= multiplier
                result = candidate()
                result["archetype"] = archetype
                with patch("backtest_scanner.classify_opportunity", return_value=result):
                    first = self.run_model(bars, holdout_start_ms=START)[0]
                self.assertGreater(first["mfe48h"], 0)
                self.assertEqual(first["mae48h"], 0)

    def test_shared_cutoff_uses_intersection_of_market_dates(self):
        a, b = candles(), candles()[12:]
        start = b[360]["t"]+BAR
        end = a[-37]["t"]+BAR
        self.assertEqual(shared_holdout_start({"A": a, "B": b}), int(start+(end-start)*0.8))
        with self.assertRaisesRegex(ValueError, "no common"):
            shared_holdout_start({"A": candles(397), "B": candles(500)[100:]})

    def test_snapshot_reader_filters_intervals_and_handles_both_formats(self):
        bars = candles(397)
        for version in (1, 2):
            with self.subTest(version=version), tempfile.TemporaryDirectory(prefix="pez-scanner-fixture-") as directory:
                path = Path(directory)/"snapshot.gz"
                row = dict(coin="TEST", interval="2h")
                if version == 1:
                    row["candles"] = bars
                else:
                    row.update({key: [bar[key] for bar in bars] for key in bars[0]})
                as_of = bars[-1]["t"]+BAR-1
                header = dict(version=version, savedAtMs=as_of)
                ignored = dict(coin="TEST", interval="4h", candles=[])
                with gzip.open(path, "wt") as stream:
                    stream.write("\n".join(json.dumps(value) for value in (header, ignored, row)))
                histories, timestamp = load_snapshot_histories(path, ["TEST"])
                self.assertEqual(timestamp, as_of)
                self.assertEqual(len(histories["TEST"]), 396)

    def test_no_losses_are_reported_as_unbounded_not_arbitrary_profit_factor(self):
        row = dict(archetype=Archetypes.BREAKOUT_LONG, split="holdout", score=75,
                   ret12h=1, ret24h=1, ret48h=1, ret72h=1, mfe48h=2, mae48h=0)
        stats = aggregate_performance([row])
        self.assertEqual(stats[Archetypes.BREAKOUT_LONG]["profitFactor"], float("inf"))
        self.assertEqual(calibration_stats([row])["70-79"]["profitFactor"], float("inf"))
        report = generate_markdown_report(stats, 1, ["TEST"], stats, 1, [row])
        self.assertIn("∞", report)
        self.assertNotIn("999", report)
        row["ret48h"] = 0
        self.assertIsNone(aggregate_performance([row])[Archetypes.BREAKOUT_LONG]["profitFactor"])

    @patch("backtest_scanner.classify_opportunity", side_effect=candidate)
    def test_forming_outcome_candle_is_excluded(self, classifier):
        bars = candles(397)
        self.assertEqual(run_backtest_for_coin("TEST", bars, as_of_ms=bars[-1]["t"]+BAR-1), [])
        self.assertEqual(len(run_backtest_for_coin("TEST", bars, as_of_ms=bars[-1]["t"]+BAR)), 1)

    def test_invalid_history_is_rejected_instead_of_fabricating_horizons(self):
        mutations = {
            "gap": lambda b: b.pop(370),
            "duplicate": lambda b: b.insert(370, copy.deepcopy(b[370])),
            "unsorted": lambda b: b.reverse(),
            "zero-price": lambda b: b[370].update(c=0),
            "nan": lambda b: b[370].update(c=float("nan")),
            "infinity": lambda b: b[370].update(v=float("inf")),
            "negative-volume": lambda b: b[370].update(v=-1),
            "invalid-range": lambda b: b[370].update(h=1),
            "missing-volume": lambda b: b[370].pop("v"),
            "bad-close-time": lambda b: b[370].update(T=b[370]["t"]),
        }
        for name, mutate in mutations.items():
            with self.subTest(name=name):
                bars = candles()
                mutate(bars)
                with self.assertRaisesRegex(ValueError, "TEST candle"):
                    self.run_model(bars)

    @patch("backtest_scanner.classify_opportunity", side_effect=candidate)
    def test_zero_volume_is_valid_and_vwap_falls_back_to_current_price(self, classifier):
        bars = candles()
        for bar in bars:
            bar["v"] = 0
        self.run_model(bars, holdout_start_ms=START)
        args = classifier.call_args_list[0].kwargs
        self.assertEqual(args["day_ntl_vlm"], 0)
        self.assertEqual(args["active_indicators"], {"vwap30d": 460, "vwap7d": 460})


if __name__ == "__main__":
    unittest.main()
