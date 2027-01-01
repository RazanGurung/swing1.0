from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from backtest_scanner import (
    aggregate_performance,
    calibration_stats,
    directional_return,
    generate_markdown_report,
    net_directional_return,
    signal_direction,
    threshold_sweep,
)
from scanner_model import Archetypes


class DirectionalBacktestTests(unittest.TestCase):
    def test_signal_directions_match_archetype_semantics(self):
        self.assertEqual(signal_direction(Archetypes.BOTTOM_REV, 5.0), 1)
        self.assertEqual(signal_direction(Archetypes.CLIMAX_TOP, 5.0), -1)
        self.assertEqual(signal_direction(Archetypes.TOP_BREAKDOWN, -8.0), -1)
        self.assertEqual(signal_direction(Archetypes.EXTENDED, 8.0), -1)
        self.assertEqual(signal_direction(Archetypes.EXTENDED, -8.0), 1)

    def test_short_return_is_positive_when_price_falls(self):
        self.assertAlmostEqual(directional_return(100.0, 95.0, -1), 5.0)
        self.assertAlmostEqual(directional_return(100.0, 105.0, -1), -5.0)

    def test_round_trip_cost_is_subtracted_from_net_return(self):
        self.assertAlmostEqual(net_directional_return(100.0, 101.0, 1), 0.9)
        self.assertAlmostEqual(net_directional_return(100.0, 99.0, -1), 0.9)

    def test_invalid_entry_and_direction_are_neutral(self):
        self.assertEqual(directional_return(0.0, 95.0, -1), 0.0)
        self.assertEqual(directional_return(100.0, 95.0, 0), 0.0)

    def test_reports_worst_trade_excursion_not_portfolio_drawdown(self):
        rows = [
            {"archetype": Archetypes.CLIMAX_TOP, "ret12h": 1, "ret24h": 2, "ret48h": 3,
             "ret72h": 4, "mfe48h": 5, "mae48h": -2},
            {"archetype": Archetypes.CLIMAX_TOP, "ret12h": -1, "ret24h": -2, "ret48h": -3,
             "ret72h": -4, "mfe48h": 2, "mae48h": -6},
        ]
        stats = aggregate_performance(rows)[Archetypes.CLIMAX_TOP]
        self.assertEqual(stats["worstAdverseExcursion"], -6)
        self.assertNotIn("maxDrawdown", stats)

    def test_aggregate_can_isolate_chronological_holdout(self):
        rows = [
            {"archetype": Archetypes.BOTTOM_REV, "split": "development", "ret12h": 1, "ret24h": 1,
             "ret48h": 1, "ret72h": 1, "mfe48h": 1, "mae48h": -1},
            {"archetype": Archetypes.BOTTOM_REV, "split": "holdout", "ret12h": -1, "ret24h": -1,
             "ret48h": -1, "ret72h": -1, "mfe48h": 1, "mae48h": -2},
        ]
        stats = aggregate_performance(rows, split="holdout")[Archetypes.BOTTOM_REV]
        self.assertEqual(stats["count"], 1)
        self.assertEqual(stats["avgRet48h"], -1)

    def test_calibration_reports_score_bands_and_split_separately(self):
        rows = [
            {"score": 65, "split": "development", "ret24h": 1.0, "ret48h": 2.0},
            {"score": 82, "split": "development", "ret24h": -1.0, "ret48h": -2.0},
            {"score": 91, "split": "holdout", "ret24h": 3.0, "ret48h": 4.0},
        ]
        development = calibration_stats(rows, split="development")
        holdout = calibration_stats(rows, split="holdout")

        self.assertEqual(development["60-69"]["count"], 1)
        self.assertEqual(development["60-69"]["avgRet48h"], 2.0)
        self.assertEqual(holdout["90-100"]["count"], 1)
        self.assertEqual(holdout["90-100"]["winRate48h"], 100.0)

    def test_threshold_sweep_is_cumulative_and_never_selects_a_cutoff(self):
        rows = [
            {"score": 61, "split": "development", "ret24h": 1.0, "ret48h": 2.0},
            {"score": 79, "split": "development", "ret24h": -1.0, "ret48h": -2.0},
            {"score": 91, "split": "holdout", "ret24h": 3.0, "ret48h": 4.0},
        ]
        development = threshold_sweep(rows, split="development")
        holdout = threshold_sweep(rows, split="holdout")

        self.assertEqual(development[60]["count"], 2)
        self.assertEqual(development[75]["count"], 1)
        self.assertEqual(holdout[90]["count"], 1)
        self.assertNotIn("selectedThreshold", development)

    def test_report_formats_missing_development_or_holdout_rows(self):
        row = {
            "score": 65,
            "split": "development",
            "archetype": Archetypes.BOTTOM_REV,
            "ret12h": 0.5,
            "ret24h": 1.0,
            "ret48h": 2.0,
            "ret72h": 3.0,
            "mfe48h": 4.0,
            "mae48h": -1.0,
        }
        report = generate_markdown_report({}, 0, [], all_signals=[row])

        self.assertIn("| 60-69 | 1 | 100.0% | +2.00% | 0 | — | — |", report)
        self.assertIn("| 60 | 1 | 100.0% | +2.00% | 0 | — | — |", report)


if __name__ == "__main__":
    unittest.main()
