"""Unit tests and cross-language parity validation for the scanner model."""

import json
import math
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from scanner_model import (
    Archetypes,
    SignalStages,
    classify_signal_stage,
    compute_anchored_vwaps,
    compute_ext_score,
    compute_liq_score,
    compute_vol_score,
    compute_fund_score,
    compute_vwap_metrics,
    compute_scaled_score,
    compute_macro_range,
    compute_vwap_from_candles,
    compute_volume_profile_from_candles,
    compute_vp_score,
    compute_liquidity_pool_score,
    compute_compression_metrics,
    classify_opportunity,
    evaluate_market_universe,
    clear_scanner_setup_history,
)


class ScannerModelUnitTests(unittest.TestCase):
    def test_monthly_support_does_not_require_seven_day_vwap(self):
        for vwap7d in (110, None):
            result = classify_opportunity(coin="AUDIT", current_px=101, change_24h=0,
                active_indicators={"vwap7d": vwap7d, "avwapMonth": 100, "avwapWeek": 120,
                    "avwapQuarter": 120, "avwapYear": 120, "avwapHigh": 120, "avwapLow": 120})
            self.assertEqual(result["triggerTag"], "AVWAP Mo support")
            self.assertIn("Monthly Open Anchored VWAP support", result["tacticalGuidance"])

    @staticmethod
    def compression_bars(now, width=0.5):
        return [{"t": now // 14_400_000 * 14_400_000 - (31-i) * 14_400_000,
            "o": 100, "c": 100, "h": 100 + (2 if i < 25 else width),
            "l": 100 - (2 if i < 25 else width), "v": 10} for i in range(31)]

    def test_compression_requires_recent_contiguous_closed_candles(self):
        now = 1_800_000_000_000
        bars = ScannerModelUnitTests.compression_bars(now)
        self.assertTrue(compute_compression_metrics(bars, now)["isCompressed"])
        self.assertFalse(compute_compression_metrics(ScannerModelUnitTests.compression_bars(now, 2), now)["isCompressed"])
        self.assertFalse(compute_compression_metrics(bars[:-1], now)["isCompressed"])
        bars[15]["t"] -= 14_400_000
        self.assertFalse(compute_compression_metrics(bars, now)["isCompressed"])

    def test_retail_and_unrelated_news_are_excluded_and_duplicates_count_once(self):
        from scanner_model import compute_news_score
        now = 1_800_000_000_000
        titles = ["Samsung 65-inch TV price drops", "Bitcoin ETF inflows rise",
            "Samsung earnings rise - Reuters", "Samsung earnings rise - Bloomberg"]
        result = compute_news_score([dict(title=title, publishedAt=now-60_000, sentiment="bullish") for title in titles], now, "xyz:SMSN")
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["excludedCount"], 2)
        self.assertEqual(result["duplicateCount"], 1)

    def test_overextension_math(self):
        self.assertEqual(compute_ext_score(0), 0)
        self.assertGreaterEqual(compute_ext_score(5), 40)
        self.assertGreaterEqual(compute_ext_score(10), 70)
        self.assertGreaterEqual(compute_ext_score(-15), 85)
        self.assertEqual(compute_ext_score(50), 100)

    def test_liquidation_math(self):
        now = 1_000_000_000
        empty = compute_liq_score([], 10_000_000, now)
        self.assertEqual(empty["score"], 0)
        self.assertEqual(empty["dominantSide"], "none")

        long_liqs = [
            {"time": now - 60_000, "side": "Sell", "value": 200_000},
            {"time": now - 120_000, "side": "Sell", "value": 300_000},
        ]
        res = compute_liq_score(long_liqs, 5_000_000, now)
        self.assertGreaterEqual(res["score"], 60)
        self.assertEqual(res["dominantSide"], "longs")
        self.assertEqual(res["val15m"], 500_000)

    def test_volume_turnover_math(self):
        self.assertEqual(compute_vol_score(0, 1_000_000), 0)
        low = compute_vol_score(1_000_000, 10_000_000)
        high = compute_vol_score(50_000_000, 5_000_000)
        self.assertGreater(high, low)
        self.assertGreaterEqual(high, 60)
        self.assertLess(compute_vol_score(5_000_000, 0), 50)

    def test_funding_stress_math(self):
        self.assertEqual(compute_fund_score(0), 0)
        self.assertLess(compute_fund_score(0.005), 30)
        self.assertGreaterEqual(compute_fund_score(0.03), 70)
        self.assertGreaterEqual(compute_fund_score(-0.06), 90)

    def test_vwap_metrics_math(self):
        at_vwap = compute_vwap_metrics(current_px=100, vwap=100, vwap_bands={"upperOuter": 105, "lowerOuter": 95})
        self.assertEqual(at_vwap["distPct"], 0.0)
        self.assertEqual(at_vwap["bandRatio"], 0.0)
        self.assertEqual(at_vwap["score"], 0)
        self.assertFalse(at_vwap["isBreach"])

        breach = compute_vwap_metrics(current_px=106, vwap=100, vwap_bands={"upperOuter": 105, "lowerOuter": 95})
        self.assertEqual(breach["distPct"], 6.0)
        self.assertAlmostEqual(breach["bandRatio"], 1.2, places=3)
        self.assertTrue(breach["isBreach"])
        self.assertTrue(breach["isOverbought"])

    def test_scaling_weights_and_confluence(self):
        single = compute_scaled_score(ext_score=70, liq_score=0, vol_score=10, fund_score=0, vwap_score=10)
        self.assertGreaterEqual(single, 45)
        self.assertLessEqual(single, 65)

        confluence = compute_scaled_score(ext_score=80, liq_score=10, vol_score=70, fund_score=75, vwap_score=20)
        self.assertGreater(confluence, single)
        self.assertGreaterEqual(confluence, 75)
        self.assertLessEqual(compute_scaled_score(news_score=100), 3)

    def test_macro_range_math(self):
        # SUI setup: px=1.1674, ath=5.48, atl=0.82
        dist_ath, dist_atl, range_pct, is_low, is_high = compute_macro_range(
            current_px=1.1674, ath=5.48, atl=0.82
        )
        self.assertAlmostEqual(dist_ath, -78.697, places=1)
        self.assertAlmostEqual(dist_atl, 42.366, places=1)
        self.assertAlmostEqual(range_pct, 7.455, places=1)
        self.assertTrue(is_low)
        self.assertFalse(is_high)

    def test_bottom_reversal_classification_sui(self):
        now = 1_000_000_000
        opp = classify_opportunity(
            coin="SUI",
            change_24h=14.94,
            current_px=1.1674,
            mark_px=1.1674,
            day_ntl_vlm=85_000_000,
            oi=60_000_000,
            funding=0.005,
            ath=5.48,
            atl=0.82,
            now_ms=now,
        )
        self.assertEqual(opp["archetype"], Archetypes.BOTTOM_REV)
        self.assertTrue(opp["isMacroLowRange"])
        self.assertFalse(opp["isMacroHighRange"])
        self.assertIn("-79% ATH (+14.9%)", opp["triggerTag"])

    def test_bottom_reversal_classification_sei(self):
        now = 1_000_000_000
        opp = classify_opportunity(
            coin="SEI",
            change_24h=18.83,
            current_px=0.0740,
            mark_px=0.0740,
            day_ntl_vlm=4_870_000,
            oi=5_270_000,
            funding=0.006,
            ath=1.1449,
            atl=0.038195,
            now_ms=now,
        )
        self.assertEqual(opp["archetype"], Archetypes.BOTTOM_REV)
        self.assertTrue(opp["isMacroLowRange"])
        self.assertAlmostEqual(opp["rangePercentile"], 3.23, places=1)
        self.assertIn("-94% ATH (+18.8%)", opp["triggerTag"])

    def test_news_sentiment_adjusts_only_toward_or_against_directional_setup(self):
        now = 1_000_000_000
        args = dict(
            coin="SUI", change_24h=14.94, current_px=1.1674, mark_px=1.1674,
            day_ntl_vlm=85_000_000, oi=60_000_000, funding=0.005,
            ath=5.48, atl=0.82, now_ms=now,
        )
        bullish = classify_opportunity(**args, news_items=[{
            "title": "SUI protocol upgrade", "sentiment": "bullish", "publishedAt": now - 60_000,
        }])
        bearish = classify_opportunity(**args, news_items=[{
            "title": "SUI protocol exploit", "sentiment": "bearish", "publishedAt": now - 60_000,
        }])
        self.assertEqual(bullish["archetype"], Archetypes.BOTTOM_REV)
        self.assertEqual(bearish["archetype"], Archetypes.BOTTOM_REV)
        self.assertGreater(bullish["newsData"]["directionalAdjustment"], 0)
        self.assertLess(bearish["newsData"]["directionalAdjustment"], 0)

    def test_opposing_news_cluster_marks_long_candidate_contested(self):
        now = 1_800_000_000_000
        args = dict(coin="NEAR", change_24h=-6.19, current_px=4.8894, mark_px=4.8894,
            day_ntl_vlm=372_000_000, oi=336_000_000, funding=0.0013, now_ms=now,
            active_jev_signal={"coin": "NEAR", "action": "BUY", "conviction": 0.95})
        stories = [
            {"title": "NEAR protocol exploit reported", "sentiment": "bearish", "publishedAt": now - 60_000},
            {"title": "NEAR token drops after hack", "sentiment": "bearish", "publishedAt": now - 120_000},
        ]
        single = classify_opportunity(**args, news_items=stories[:1])
        cluster = classify_opportunity(**args, news_items=stories)
        self.assertEqual(cluster["archetype"], Archetypes.EXTENDED)
        self.assertEqual(cluster["setupDirection"], "long")
        self.assertTrue(cluster["setupEvidence"]["hasConflict"])
        self.assertIn("opposing news sentiment", cluster["setupEvidence"]["conflicts"])
        self.assertIn("Opposing news sentiment", cluster["tacticalGuidance"])
        self.assertNotIn("opposing news sentiment", single["setupEvidence"]["conflicts"])

    def test_aligned_weekly_cvd_trend_opposes_shorter_horizon_reversal(self):
        now = 1_800_000_000_000
        long = classify_opportunity(coin="NEAR", change_24h=-7.39, current_px=4.919,
            mark_px=4.919, day_ntl_vlm=377e6, oi=339e6, cvd_value=0.572, now_ms=now,
            weekly_cvd={"currCvd": -30.62e6, "prevCvd": -29.56e6,
                "priceChangeWowPct": -8.76, "trend": "bearish", "isBullDiv": False, "isBearDiv": False})
        self.assertEqual(long["archetype"], Archetypes.CVD_LONG)
        self.assertTrue(long["cvdData"]["isBullishDiv"])
        self.assertEqual(long["cvdData"]["weeklyTrend"], "bearish")
        self.assertIn("opposing weekly CVD trend", long["setupEvidence"]["conflicts"])
        self.assertTrue(long["setupEvidence"]["hasConflict"])
        self.assertIn("Opposing weekly CVD trend", long["tacticalGuidance"])

        short = classify_opportunity(coin="OPPOSING_WEEK", change_24h=5, current_px=100,
            mark_px=100, day_ntl_vlm=50e6, oi=60e6, cvd_value=-0.572, now_ms=now,
            weekly_cvd={"currCvd": 30.62e6, "prevCvd": 29.56e6,
                "priceChangeWowPct": 8.76, "trend": "bullish", "isBullDiv": False, "isBearDiv": False})
        self.assertEqual(short["setupDirection"], "short")
        self.assertIn("opposing weekly CVD trend", short["setupEvidence"]["conflicts"])

    def test_positive_oscillator_with_flat_price_is_follow_through_candidate(self):
        opp = classify_opportunity(coin="ETH", change_24h=0.03,
            current_px=2689.6, mark_px=2689.6, day_ntl_vlm=1e9, oi=3.2e9,
            cvd_value=0.442, active_indicators={"vwap7d": 2689.1}, now_ms=1_800_000_000_000)
        self.assertEqual(opp["archetype"], Archetypes.CVD_LONG)
        self.assertIn("Heuristic upside follow-through candidate", opp["tacticalGuidance"])
        self.assertNotIn("Heuristic reversal candidate", opp["tacticalGuidance"])

    def test_bull_stack_prioritizes_vwap_support_over_oscillator_proxy(self):
        opp = classify_opportunity(
            coin="WTI",
            current_px=103.04,
            change_24h=-0.23,
            cvd_value=0.637,
            day_ntl_vlm=164e6,
            oi=199e6,
            active_indicators={"vwap7d": 102.04, "vwap30d": 96.48, "vwap90d": 90.55},
            now_ms=1_800_000_000_000,
        )
        self.assertEqual(opp["archetype"], Archetypes.VWAP_SUPPORT)
        self.assertEqual(opp["setupDirection"], "long")

    def test_bear_stack_blocks_cvd_long_when_weekly_cvd_bearish_aligned(self):
        opp = classify_opportunity(
            coin="GOLD",
            current_px=3883.3,
            change_24h=-2.76,
            cvd_value=-0.891,
            day_ntl_vlm=70e6,
            oi=307e6,
            ath=5600.0,
            atl=3800.0,
            active_indicators={"vwap7d": 3997.3, "vwap30d": 4096.2, "vwap90d": 4296.6},
            weekly_cvd={"currCvd": -8700, "prevCvd": -9910, "priceChangeWowPct": -2.93,
                        "trend": "Bearish aligned", "isBullDiv": False, "isBearDiv": False},
            now_ms=1_800_000_000_000,
        )
        self.assertNotEqual(opp["archetype"], Archetypes.CVD_LONG)

    def test_moderate_ena_pullback_above_recent_value_is_not_climax_bottom(self):
        base = dict(coin="ENA", current_px=0.249, mark_px=0.249,
            day_ntl_vlm=64.7e6, oi=138e6, ath=1.5, atl=0.04,
            cvd_value=0.544, active_indicators={"vwap7d": 0.261, "vwap30d": 0.205},
            monthly_vp={"vahPrice": 0.235, "pocPrice": 0.166, "valPrice": 0.135},
            now_ms=1_800_000_000_000)
        pullback = classify_opportunity(**base, change_24h=-8.97)
        capitulation = classify_opportunity(**base, change_24h=-16)
        self.assertTrue(pullback["isMacroLowRange"])
        self.assertEqual(pullback["archetype"], Archetypes.CVD_LONG)
        self.assertFalse(pullback["activeIndicators"]["isDownsideClimax"])
        self.assertEqual(capitulation["archetype"], Archetypes.CLIMAX_BOTTOM)

    def test_climax_top_aero(self):
        now = 1_000_000_000
        opp = classify_opportunity(
            coin="AERO",
            change_24h=27.92,
            current_px=0.892,
            mark_px=0.892,
            day_ntl_vlm=22_000_000,
            oi=38_000_000,
            funding=0.012,
            active_indicators={
                "vwap30d": 0.599,
                "vwap7d": 0.720,
                "lastWhaleMarker": {
                    "time": now - 120_000,
                    "price": 0.930,
                    "isBuy": False,
                    "notional": 1_200_000,
                },
            },
            now_ms=now,
        )
        self.assertEqual(opp["archetype"], Archetypes.CLIMAX_TOP)
        self.assertIn("Whale sell (+27.9%)", opp["triggerTag"])

    def test_mid_range_climax_guidance_does_not_claim_macro_lows(self):
        opp = classify_opportunity(
            coin="LIT", change_24h=-14.1, current_px=3.85, mark_px=3.85,
            day_ntl_vlm=210_000_000, oi=199_000_000,
            ath=5.586, atl=0.78, now_ms=1_000_000_000,
        )
        self.assertEqual(opp["archetype"], Archetypes.CLIMAX_BOTTOM)
        self.assertFalse(opp["isMacroLowRange"])
        self.assertIn("from the middle historical range", opp["tacticalGuidance"])
        self.assertNotIn("macro lows", opp["tacticalGuidance"])

    def test_vwap_low_zone_without_range_does_not_claim_historical_range(self):
        opp = classify_opportunity(
            coin="DUMP", change_24h=-22.5, current_px=10.0, mark_px=10.0,
            day_ntl_vlm=30_000_000, oi=15_000_000, funding=-0.04,
            active_indicators={"vwap30d": 14.5, "vwap7d": 12.0, "vwap365d": 20.0},
            now_ms=1_000_000_000,
        )
        self.assertEqual(opp["archetype"], Archetypes.CLIMAX_BOTTOM)
        self.assertTrue(opp["isMacroLowRange"])
        self.assertIn("historical range unavailable", opp["tacticalGuidance"])

    def test_top_breakdown(self):
        now = 1_000_000_000
        opp = classify_opportunity(
            coin="PEAK",
            change_24h=-10.0,
            current_px=90.0,
            mark_px=90.0,
            day_ntl_vlm=30_000_000,
            oi=20_000_000,
            ath=100.0,
            atl=20.0,
            active_indicators={"vwap30d": 95},
            monthly_vp={"pocPrice": 98, "vahPrice": 110, "valPrice": 80},
            now_ms=now,
        )
        self.assertEqual(opp["archetype"], Archetypes.TOP_BREAKDOWN)
        self.assertTrue(opp["isMacroHighRange"])
        self.assertIn("Below levels (-10.0%)", opp["triggerTag"])

    def test_recovery_and_pullback_labels_require_recent_level_context(self):
        now = 1_800_000_000_000
        aave = classify_opportunity(coin="AAVE", current_px=167.83, change_24h=13.68,
            day_ntl_vlm=39.7e6, oi=85.7e6, ath=666.8, atl=25.887, cvd_value=1,
            active_indicators={"vwap7d": 152.5, "vwap30d": 138.89, "vwap90d": 113.32},
            monthly_vp={"pocPrice": 125.29, "vahPrice": 149.18, "valPrice": 123.04}, now_ms=now)
        self.assertEqual(aave["archetype"], Archetypes.RECOVERY_RALLY)
        zec = dict(coin="ZEC", current_px=1392.3, change_24h=-8.96,
            day_ntl_vlm=796e6, oi=667e6, ath=1695, atl=30.42,
            monthly_vp={"pocPrice": 1494.2, "vahPrice": 1695, "valPrice": 1124.9}, now_ms=now)
        pullback = classify_opportunity(**zec, active_indicators={"vwap30d": 1269.5})
        below = classify_opportunity(**zec, active_indicators={"vwap30d": 1450})
        self.assertEqual(pullback["archetype"], Archetypes.TOP_PULLBACK)
        self.assertEqual(below["archetype"], Archetypes.TOP_BREAKDOWN)
        self.assertEqual(pullback["setupEvidence"]["levelState"], "pullback")
        self.assertEqual(below["setupEvidence"]["levelState"], "below-references")

    def test_letter_grades(self):
        from scanner_model import compute_letter_grade, LetterGrades
        self.assertEqual(compute_letter_grade(95), LetterGrades.A_PLUS)
        self.assertEqual(compute_letter_grade(90), LetterGrades.A_PLUS)
        self.assertEqual(compute_letter_grade(85), LetterGrades.A)
        self.assertEqual(compute_letter_grade(78), LetterGrades.A)
        self.assertEqual(compute_letter_grade(65), LetterGrades.B)
        self.assertEqual(compute_letter_grade(50), LetterGrades.C)
        self.assertEqual(compute_letter_grade(30), LetterGrades.D)

    def test_cvd_score_math(self):
        from scanner_model import compute_cvd_score
        none_cvd = compute_cvd_score(None, 0.0)
        self.assertEqual(none_cvd["score"], 0)
        self.assertFalse(none_cvd["isBullishDiv"])

        bull_div = compute_cvd_score(0.65, -0.5)
        self.assertTrue(bull_div["isBullishDiv"])
        self.assertGreaterEqual(bull_div["score"], 75)

        bear_div = compute_cvd_score(-0.55, 6.0)
        self.assertTrue(bear_div["isBearishDiv"])
        self.assertGreaterEqual(bear_div["score"], 75)

    def test_whale_flow_score_math(self):
        from scanner_model import compute_whale_flow_score
        res = compute_whale_flow_score(
            whale_flow_entry={"buyVol": 2_000_000, "sellVol": 200_000}
        )
        self.assertEqual(res["dominantSide"], "buyers")
        self.assertGreaterEqual(res["score"], 60)
        mixed = compute_whale_flow_score(
            whale_flow_entry={"buyVol": 0, "sellVol": 445_540},
            active_whale_marker={"price": 91.583, "isBuy": True, "notional": 300_000},
        )
        self.assertEqual(mixed["dominantSide"], "sellers")
        self.assertEqual(mixed["flowSide"], "sellers")
        self.assertEqual(mixed["markerSide"], "buyers")
        self.assertEqual(mixed["whaleImbalance"], -1)

    def test_news_score_math(self):
        from scanner_model import compute_news_score
        now = 1_000_000_000
        items = [
            {"title": "Fed announces rate cut", "sentiment": "bullish", "publishedAt": now - 3600_000},
            {"title": "Major ETF inflows hit record", "sentiment": "bullish", "publishedAt": now - 1800_000},
        ]
        res = compute_news_score(items, now)
        self.assertEqual(res["dominantSentiment"], "bullish")
        self.assertGreaterEqual(res["score"], 60)
        numeric_res = compute_news_score([
            {"title": "ETF inflows rise", "sentiment": 0.8, "publishedAt": now - 3600_000},
        ], now)
        self.assertEqual(numeric_res["dominantSentiment"], "bullish")

    def test_absorption_archetypes(self):
        now = 1_000_000_000
        long_opp = classify_opportunity(
            coin="BTC",
            change_24h=0.2,
            current_px=64_100,
            mark_px=64_000,
            day_ntl_vlm=800_000_000,
            oi=450_000_000,
            cvd_value=0.65,
            active_indicators={"vwap7d": 63_900},
            now_ms=now,
        )
        self.assertEqual(long_opp["archetype"], Archetypes.CVD_LONG)
        self.assertIn("CVD candidate (+0.2%)", long_opp["triggerTag"])

        short_opp = classify_opportunity(
            coin="SOL",
            change_24h=5.5,
            current_px=155,
            mark_px=155,
            day_ntl_vlm=300_000_000,
            oi=200_000_000,
            cvd_value=-0.55,
            active_indicators={"vwap30d": 158},
            now_ms=now,
        )
        self.assertEqual(short_opp["archetype"], Archetypes.CVD_SHORT)
        self.assertIn("CVD candidate (+5.5%)", short_opp["triggerTag"])

    def test_volume_profile_from_candles(self):
        now = 1_000_000_000
        candles = []
        for i in range(60):
            is_center = i % 2 == 0
            candles.append({
                "t": now - (60 - i) * 14_400_000,
                "o": 99.0 if is_center else 92.0,
                "h": 102.0 if is_center else 108.0,
                "l": 98.0 if is_center else 91.0,
                "c": 101.0 if is_center else 107.0,
                "v": 50_000.0 if is_center else 10_000.0,
            })

        vp = compute_volume_profile_from_candles(candles, 60, 70, 0.70)
        self.assertIsNotNone(vp)
        self.assertGreater(vp["pocPrice"], 90.0)
        self.assertLess(vp["pocPrice"], 110.0)
        self.assertGreaterEqual(vp["vahPrice"], vp["pocPrice"])
        self.assertLessEqual(vp["valPrice"], vp["pocPrice"])
        self.assertGreaterEqual(vp["valPrice"], vp["lo"])
        self.assertLessEqual(vp["vahPrice"], vp["hi"])
        self.assertEqual(vp["period"], 60)

        self.assertIsNone(compute_volume_profile_from_candles([{"h": 10, "l": 9, "v": 100}]))
        self.assertIsNone(compute_volume_profile_from_candles([]))

    def test_volume_profile_excludes_invalid_ohlcv_and_clamps_settings(self):
        candles = [
            {"h": 12, "l": 10, "c": 11, "v": 1},
            {"h": 14, "l": 12, "c": 13, "v": 1},
            {"h": 16, "l": 14, "c": 15, "v": 1},
            {"h": 18, "l": 16, "c": 17, "v": 1},
            {"h": 100, "l": 90, "c": 110, "v": 1},
        ]
        vp = compute_volume_profile_from_candles(candles, 5, 0, 0)
        self.assertEqual(vp["totalVol"], 4)
        self.assertEqual(vp["lo"], 10)
        self.assertEqual(vp["hi"], 18)
        self.assertGreaterEqual(vp["pocPrice"], vp["lo"])

    def test_vp_score_math(self):
        vp = {"pocPrice": 100.0, "vahPrice": 105.0, "valPrice": 95.0, "lo": 90.0, "hi": 110.0}

        # VAH Breakout
        vah_break = compute_vp_score(current_px=106.0, change_24h=3.5, monthly_vp=vp)
        self.assertTrue(vah_break["isVahBreak"])
        self.assertGreaterEqual(vah_break["score"], 85)

        # VAL Breakdown
        val_break = compute_vp_score(current_px=94.0, change_24h=-3.5, monthly_vp=vp)
        self.assertTrue(val_break["isValBreak"])
        self.assertGreaterEqual(val_break["score"], 85)

        # Testing VAH
        testing_vah = compute_vp_score(current_px=104.5, change_24h=1.5, monthly_vp=vp)
        self.assertTrue(testing_vah["isTestingVah"])
        self.assertGreaterEqual(testing_vah["score"], 75)

        # Testing VAL
        testing_val = compute_vp_score(current_px=95.5, change_24h=-1.0, monthly_vp=vp)
        self.assertTrue(testing_val["isTestingVal"])
        self.assertGreaterEqual(testing_val["score"], 75)

        # POC overextension
        extended = compute_vp_score(current_px=115.0, change_24h=1.0, monthly_vp=vp)
        self.assertTrue(extended["isPocExtended"])
        self.assertGreaterEqual(extended["score"], 70)

        # POC reclaim
        reclaim = compute_vp_score(current_px=100.8, change_24h=2.5, monthly_vp=vp)
        self.assertTrue(reclaim["isPocReclaim"])
        self.assertGreaterEqual(reclaim["score"], 65)

    def test_liquidity_pool_score_math(self):
        now = 1_000_000_000
        # Overhead short stops magnet
        overhead = [
            {"price": 102.5, "notional": 350_000, "side": "short", "cleared": False},
            {"price": 103.0, "notional": 150_000, "side": "short", "cleared": False},
        ]
        magnet = compute_liquidity_pool_score(current_px=100.0, change_24h=2.0, clusters=overhead, now_ms=now)
        self.assertTrue(magnet["isMagnetPull"])
        self.assertEqual(magnet["magnetSide"], "shorts_overhead")
        self.assertGreaterEqual(magnet["score"], 75)

        # Downside long stops cascade
        downside = [
            {"price": 97.5, "notional": 400_000, "side": "long", "cleared": False},
        ]
        cascade = compute_liquidity_pool_score(current_px=100.0, change_24h=-1.5, clusters=downside, now_ms=now)
        self.assertTrue(cascade["isCascadeRisk"])
        self.assertEqual(cascade["magnetSide"], "longs_below")
        self.assertGreaterEqual(cascade["score"], 75)

        # Cleared sweep reversal
        cleared = [
            {"price": 102.0, "notional": 500_000, "side": "short", "cleared": True, "clearTime": now - 300_000},
        ]
        sweep = compute_liquidity_pool_score(current_px=100.5, change_24h=-1.0, clusters=cleared, now_ms=now)
        self.assertTrue(sweep["isSweepReversal"])
        self.assertGreaterEqual(sweep["score"], 85)

        # Empty or zero price
        self.assertEqual(compute_liquidity_pool_score(current_px=0)["score"], 0)
        self.assertEqual(compute_liquidity_pool_score(current_px=100, clusters=[])["score"], 0)

    def test_liquidity_sweep_requires_matching_side_and_comparable_price(self):
        now = 1_000_000_000
        cleared = {"price": 102, "notional": 500_000, "side": "long",
                   "cleared": True, "clearTime": now - 60_000}
        self.assertFalse(compute_liquidity_pool_score(
            current_px=100, clusters=[cleared], now_ms=now)["isSweepReversal"])
        self.assertTrue(compute_liquidity_pool_score(
            current_px=100, clusters=[{**cleared, "side": "short"}], now_ms=now)["isSweepReversal"])
        proxy = {"px": 102, "value": 350_000, "time": now - 60_000,
                 "side": "BUY", "priceComparable": False}
        self.assertFalse(compute_liquidity_pool_score(
            current_px=100, liquidations=[proxy], now_ms=now)["isSweepReversal"])
        self.assertTrue(compute_liquidity_pool_score(
            current_px=100, liquidations=[{**proxy, "priceComparable": True}], now_ms=now)["isSweepReversal"])

    def test_vp_breakout_and_fade_archetypes(self):
        now = 1_000_000_000
        vp = {"pocPrice": 100.0, "vahPrice": 105.0, "valPrice": 95.0}

        # VAH breakout
        vah_opp = classify_opportunity(
            coin="VAH_COIN",
            change_24h=3.5,
            current_px=106.5,
            mark_px=106.5,
            day_ntl_vlm=25_000_000,
            oi=15_000_000,
            funding=0.001,
            monthly_vp=vp,
            now_ms=now,
        )
        self.assertEqual(vah_opp["archetype"], Archetypes.VP_VAH_BREAK)
        self.assertEqual(vah_opp["triggerTag"], "Above VAH (+1.4% vs VAH)")
        self.assertIn("Value Area High", vah_opp["tacticalGuidance"])

        # VAL breakdown
        val_opp = classify_opportunity(
            coin="VAL_COIN",
            change_24h=-3.5,
            current_px=93.5,
            mark_px=93.5,
            day_ntl_vlm=25_000_000,
            oi=15_000_000,
            funding=-0.001,
            monthly_vp=vp,
            now_ms=now,
        )
        self.assertEqual(val_opp["archetype"], Archetypes.VP_VAL_BREAK)
        self.assertEqual(val_opp["triggerTag"], "Below VAL (-1.6% vs VAL)")
        self.assertIn("Value Area Low", val_opp["tacticalGuidance"])

        # VAH resistance test; no observed rejection yet.
        fade_opp = classify_opportunity(
            coin="FADE_VAH",
            change_24h=0.8,
            current_px=105.1,
            mark_px=105.1,
            day_ntl_vlm=20_000_000,
            oi=15_000_000,
            funding=0.001,
            cvd_value=-0.65,
            monthly_vp=vp,
            now_ms=now,
        )
        self.assertEqual(fade_opp["archetype"], Archetypes.VP_RANGE_FADE)
        self.assertEqual(fade_opp["triggerTag"], "Testing VAH")
        self.assertIn("Testing Value Area High resistance", fade_opp["tacticalGuidance"])
        self.assertIn("remain unconfirmed", fade_opp["tacticalGuidance"])

        # Multi-timeframe confluence: trapped under Quarterly VAH
        monthly_vp = {"pocPrice": 547.14, "vahPrice": 581.16, "valPrice": 520.1}
        quarterly_vp = {"pocPrice": 542.99, "vahPrice": 613.79, "valPrice": 472.19}
        trapped_opp = classify_opportunity(
            coin="TRAPPED",
            change_24h=3.5,
            current_px=600.0,
            mark_px=600.0,
            day_ntl_vlm=25_000_000,
            oi=15_000_000,
            funding=0.001,
            monthly_vp=monthly_vp,
            quarterly_vp=quarterly_vp,
            now_ms=now,
        )
        self.assertNotEqual(trapped_opp["archetype"], Archetypes.VP_VAH_BREAK)

        # XMR reproduction scenario: rejected false long candidate into multi-month resistance
        xmr_opp = classify_opportunity(
            coin="XMR",
            change_24h=3.98,
            current_px=620.15,
            mark_px=619.1,
            day_ntl_vlm=59_738_323,
            oi=83_804_551,
            funding=0.0096,
            ath=800.87,
            atl=232.28,
            monthly_vp=monthly_vp,
            quarterly_vp=quarterly_vp,
            active_indicators={
                "vwap30d": 565.31,
                "vwap7d": 583.65,
                "vwap90d": 504.68,
                "avwapYear": 446.87,
                "avwapQuarter": 565.72,
                "avwapMonth": 565.72,
                "avwapWeek": 604.88,
            },
            flow_entry={
                "buyVol": 67_510,
                "sellVol": 93_610,
                "sampleCount": 500,
            },
            active_copilot_signal={
                "coin": "XMR",
                "action": "HOLD",
                "conviction": 0.65,
            },
            now_ms=now,
        )
        self.assertNotEqual(xmr_opp["archetype"], Archetypes.VP_VAH_BREAK)
        self.assertFalse(xmr_opp["setupEvidence"].get("presentation") == "candidate" and xmr_opp["setupDirection"] == "long")

    def test_oscillator_sign_does_not_invent_volume_opposition_on_level_tests(self):
        for direction, value, conflict in [
            ("long", -0.35, False), ("long", -0.349, False), ("long", None, False),
            ("short", 0.35, False), ("short", 0.349, False), ("short", -0.65, False),
        ]:
            with self.subTest(direction=direction, cvd=value):
                is_long = direction == "long"
                result = classify_opportunity(coin="AUDIT", current_px=95.2 if is_long else 105.1,
                    change_24h=-0.8 if is_long else 0.8, day_ntl_vlm=20e6, oi=30e6,
                    cvd_value=value, monthly_vp={"pocPrice": 102 if is_long else 98,
                        "vahPrice": 105, "valPrice": 95}, now_ms=1_800_000_000_000)
                self.assertEqual(result["archetype"], Archetypes.VP_RANGE_FADE)
                self.assertEqual(result["setupEvidence"]["levelState"], "testing")
                self.assertEqual(result["setupEvidence"]["confirmation"], "candidate")
                self.assertEqual(result["setupEvidence"]["hasConflict"], conflict)

    def test_liquidity_sweep_and_magnet_archetypes(self):
        now = 1_000_000_000
        # Cleared cluster within 20m -> LIQ_SWEEP_REV
        sweep_clusters = [
            {"price": 102.5, "notional": 600_000, "side": "short", "cleared": True, "clearTime": now - 180_000},
        ]
        sweep_opp = classify_opportunity(
            coin="SWEEP_COIN",
            change_24h=-1.2,
            current_px=100.8,
            mark_px=100.8,
            day_ntl_vlm=30_000_000,
            oi=20_000_000,
            funding=0.001,
            liquidity_clusters=sweep_clusters,
            now_ms=now,
        )
        self.assertEqual(sweep_opp["archetype"], Archetypes.LIQ_SWEEP_REV)
        self.assertIn("Short candidate", sweep_opp["triggerTag"])
        self.assertEqual(sweep_opp["setupDirection"], "short")
        self.assertIn("Bearish rejection candidate", sweep_opp["tacticalGuidance"])

        # Dense overhead short pool -> LIQ_MAGNET
        magnet_clusters = [
            {"price": 102.0, "notional": 450_000, "cleared": False},
        ]
        magnet_opp = classify_opportunity(
            coin="MAGNET_COIN",
            change_24h=1.8,
            current_px=100.0,
            mark_px=100.0,
            day_ntl_vlm=30_000_000,
            oi=20_000_000,
            funding=0.001,
            liquidity_clusters=magnet_clusters,
            now_ms=now,
        )
        self.assertEqual(magnet_opp["archetype"], Archetypes.LIQ_MAGNET)
        self.assertIn("Liq magnet", magnet_opp["triggerTag"])
        self.assertIn("Dense resting short liquidation pool", magnet_opp["tacticalGuidance"])

    def test_multi_horizon_vwap_confluence(self):
        now = 1_000_000_000
        # Bullish stack: P > 7D > 30D > 90D
        bull_stack = classify_opportunity(
            coin="BULL_STACK",
            change_24h=2.5,
            current_px=110.0,
            mark_px=110.0,
            day_ntl_vlm=30_000_000,
            oi=20_000_000,
            funding=0.001,
            active_indicators={"vwap7d": 105.0, "vwap30d": 100.0, "vwap90d": 95.0},
            now_ms=now,
        )
        self.assertTrue(bull_stack["activeIndicators"]["isMacroBullStack"])
        self.assertGreaterEqual(bull_stack["vwapScore"], 8)

        # Bearish stack: P < 7D < 30D < 90D
        bear_stack = classify_opportunity(
            coin="BEAR_STACK",
            change_24h=-2.5,
            current_px=90.0,
            mark_px=90.0,
            day_ntl_vlm=30_000_000,
            oi=20_000_000,
            funding=0.001,
            active_indicators={"vwap7d": 95.0, "vwap30d": 100.0, "vwap90d": 105.0},
            now_ms=now,
        )
        self.assertTrue(bear_stack["activeIndicators"]["isMacroBearStack"])
        self.assertGreaterEqual(bear_stack["vwapScore"], 8)

        # 90D VWAP resistance
        resist_90d = classify_opportunity(
            coin="RESIST_90D",
            change_24h=2.0,
            current_px=99.5,
            mark_px=99.5,
            day_ntl_vlm=25_000_000,
            oi=15_000_000,
            funding=0.001,
            active_indicators={"vwap90d": 100.0},
            now_ms=now,
        )
        self.assertTrue(resist_90d["activeIndicators"]["isTesting90dResist"])
        self.assertEqual(resist_90d["archetype"], Archetypes.VWAP_RESIST)
        self.assertEqual(resist_90d["triggerTag"], "Raw 90D resist")

        # 90D VWAP support
        support_90d = classify_opportunity(
            coin="SUPPORT_90D",
            change_24h=-2.0,
            current_px=100.5,
            mark_px=100.5,
            day_ntl_vlm=25_000_000,
            oi=15_000_000,
            funding=0.001,
            active_indicators={"vwap90d": 100.0},
            now_ms=now,
        )
        self.assertTrue(support_90d["activeIndicators"]["isTesting90dSupport"])
        self.assertEqual(support_90d["archetype"], Archetypes.VWAP_SUPPORT)
        self.assertEqual(support_90d["triggerTag"], "Raw 90D support")

    def test_jev_opposing_friction(self):
        from scanner_model import evaluate_market_universe
        now = 1_000_000_000
        snapshots = {
            "BTC": {"change": "5.0", "dayNtlVlm": 900_000_000, "oi": 300_000_000, "funding": 0.001, "markPx": 84000},
        }
        res_normal = evaluate_market_universe(snapshots, min_score=10, now_ms=now)
        res_friction = evaluate_market_universe(
            snapshots,
            active_jev_signal={"coin": "BTC", "action": "SELL", "conviction": 0.83},
            min_score=10,
            now_ms=now,
        )
        self.assertEqual(len(res_normal), 1)
        self.assertEqual(len(res_friction), 1)
        self.assertLess(res_friction[0]["score"], res_normal[0]["score"])
        self.assertIn("Sell friction (83%)", res_friction[0]["triggerTag"])


class CrossLanguageParityTests(unittest.TestCase):
    def test_parity_with_javascript_engine(self):
        """Executes web/src/services/scanner-service.js via node and verifies 100% parity."""
        test_cases = [
            {
                "coin": "SUI",
                "change24h": 14.94,
                "currentPx": 1.1674,
                "markPx": 1.1674,
                "dayNtlVlm": 85_000_000,
                "oi": 60_000_000,
                "funding": 0.005,
                "ath": 5.48,
                "atl": 0.82,
            },
            {
                "coin": "AERO",
                "change24h": 27.92,
                "currentPx": 0.892,
                "markPx": 0.892,
                "dayNtlVlm": 22_000_000,
                "oi": 38_000_000,
                "funding": 0.012,
                "activeIndicators": {
                    "vwap30d": 0.599,
                    "vwap7d": 0.720,
                    "lastWhaleMarker": {
                        "time": 999_880_000,
                        "price": 0.930,
                        "isBuy": False,
                        "notional": 1_200_000,
                    },
                },
            },
            {
                "coin": "NEAR",
                "change24h": 9.29,
                "currentPx": 4.9139,
                "markPx": 4.9139,
                "dayNtlVlm": 343_000_000,
                "oi": 379_000_000,
                "funding": 0.001,
            },
            {
                "coin": "PEAK",
                "change24h": -10.0,
                "currentPx": 90.0,
                "markPx": 90.0,
                "dayNtlVlm": 30_000_000,
                "oi": 20_000_000,
                "ath": 100.0,
                "atl": 20.0,
            },
            {
                "coin": "BTC",
                "change24h": 0.2,
                "currentPx": 64_100,
                "markPx": 64_000,
                "dayNtlVlm": 800_000_000,
                "oi": 450_000_000,
                "cvdValue": 0.65,
                "activeIndicators": {
                    "vwap7d": 63_900,
                },
            },
            {
                "coin": "SOL",
                "change24h": 5.5,
                "currentPx": 155,
                "markPx": 155,
                "dayNtlVlm": 300_000_000,
                "oi": 200_000_000,
                "cvdValue": -0.55,
                "activeIndicators": {
                    "vwap30d": 158,
                },
            },
            {
                "coin": "AVWAP_RESIST_HIGH",
                "change24h": 2.0,
                "currentPx": 100.0,
                "markPx": 100.0,
                "dayNtlVlm": 100_000_000,
                "oi": 80_000_000,
                "activeIndicators": {
                    "avwapHigh": 101.0,
                },
            },
            {
                "coin": "AVWAP_BREAK_HIGH",
                "change24h": 3.0,
                "currentPx": 102.0,
                "markPx": 102.0,
                "dayNtlVlm": 120_000_000,
                "oi": 90_000_000,
                "activeIndicators": {
                    "avwapHigh": 100.0,
                },
            },
            {
                "coin": "AVWAP_SUPP_LOW",
                "change24h": 0.5,
                "currentPx": 101.0,
                "markPx": 101.0,
                "dayNtlVlm": 90_000_000,
                "oi": 70_000_000,
                "activeIndicators": {
                    "avwapLow": 100.0,
                },
            },
            {
                "coin": "AVWAP_BULL_STACK",
                "change24h": 4.0,
                "currentPx": 110.0,
                "markPx": 110.0,
                "dayNtlVlm": 150_000_000,
                "oi": 100_000_000,
                "activeIndicators": {
                    "avwapWeek": 108.0,
                    "avwapMonth": 105.0,
                    "avwapQuarter": 100.0,
                    "avwapYear": 90.0,
                },
            },
        ]

        js_script = f"""
        import {{ classifyOpportunity }} from '{ROOT / "web" / "src" / "services" / "scanner-service.js"}';
        const cases = {json.dumps(test_cases)};
        const results = cases.map(c => {{
            c.now = 1000000000;
            return classifyOpportunity(c);
        }});
        console.log(JSON.stringify(results));
        """

        node_cmd = ["node", "--input-type=module", "-e", js_script]
        proc = subprocess.run(node_cmd, capture_output=True, text=True, cwd=str(ROOT / "web"))
        self.assertEqual(proc.returncode, 0, f"Node script error: {proc.stderr}")

        js_results = json.loads(proc.stdout)
        self.assertEqual(len(js_results), len(test_cases))

        for i, js_res in enumerate(js_results):
            tc = test_cases[i]
            py_res = classify_opportunity(
                coin=tc["coin"],
                change_24h=tc["change24h"],
                current_px=tc["currentPx"],
                mark_px=tc["markPx"],
                day_ntl_vlm=tc.get("dayNtlVlm", 0),
                oi=tc.get("oi", 0),
                funding=tc.get("funding", 0),
                ath=tc.get("ath"),
                atl=tc.get("atl"),
                cvd_value=tc.get("cvdValue"),
                active_indicators=tc.get("activeIndicators"),
                now_ms=1_000_000_000,
            )

            self.assertEqual(py_res["archetype"], js_res["archetype"], f"Archetype mismatch on {tc['coin']}")
            self.assertEqual(py_res["score"], js_res["score"], f"Score mismatch on {tc['coin']}: py={py_res['score']} js={js_res['score']}")
            self.assertEqual(py_res["triggerTag"], js_res["triggerTag"], f"Trigger tag mismatch on {tc['coin']}")
            self.assertEqual(py_res["letterGrade"], js_res["letterGrade"], f"Letter grade mismatch on {tc['coin']}")
            for field in ("setupDirection", "setupEvidence", "whaleData"):
                self.assertEqual(py_res[field], js_res[field], f"{field} mismatch on {tc['coin']}")

    def test_clean_watch_and_vol_surge_trigger_tag(self):
        watch_res = classify_opportunity(
            coin="XYZ100",
            change_24h=-0.08,
            current_px=30000.0,
            mark_px=30000.0,
            day_ntl_vlm=108_000_000,
            oi=183_000_000,
            funding=0.0001,
            now_ms=1_000_000_000,
        )
        self.assertEqual(watch_res["archetype"], Archetypes.WATCH)
        self.assertEqual(watch_res["triggerTag"], "")

        surge_res = classify_opportunity(
            coin="SURGE",
            change_24h=3.5,
            current_px=100.0,
            mark_px=100.0,
            day_ntl_vlm=200_000_000,
            oi=10_000_000,
            funding=0.0001,
            now_ms=1_000_000_000,
        )
        self.assertEqual(surge_res["archetype"], Archetypes.VOL_SPIKE)
        self.assertEqual(surge_res["triggerTag"], "High turnover")


class ScannerRobustnessAndEdgeCases(unittest.TestCase):
    """Verifies edge case handling, non-finite protection, and mathematical bounds."""

    def test_overextension_edge_cases(self):
        self.assertEqual(compute_ext_score(None), 0)
        self.assertEqual(compute_ext_score(0.0), 0)
        self.assertEqual(compute_ext_score(float("nan")), 0)
        self.assertEqual(compute_ext_score(float("inf")), 0)
        self.assertEqual(compute_ext_score("invalid"), 0)
        # Verify symmetry
        self.assertEqual(compute_ext_score(12.5), compute_ext_score(-12.5))
        # Verify monotonicity
        self.assertLess(compute_ext_score(5.0), compute_ext_score(10.0))
        self.assertLess(compute_ext_score(10.0), compute_ext_score(20.0))

    def test_liquidation_edge_cases(self):
        now = 1_000_000_000
        # Empty list
        empty = compute_liq_score([], 10_000_000, now)
        self.assertEqual(empty["score"], 0)
        self.assertEqual(empty["dominantSide"], "none")

        # Future timestamp (clock skew > 60s) ignored
        future_liqs = [{"time": now + 120_000, "side": "Sell", "value": 500_000}]
        res_future = compute_liq_score(future_liqs, 10_000_000, now)
        self.assertEqual(res_future["score"], 0)

        # Slight clock skew (e.g. 5s in future) within 60s window allowed
        skew_liqs = [{"time": now + 5_000, "side": "Sell", "value": 500_000}]
        res_skew = compute_liq_score(skew_liqs, 10_000_000, now)
        self.assertGreater(res_skew["score"], 0)

        # Stale liquidations (> 60m old) ignored
        stale_liqs = [{"time": now - (61 * 60 * 1000), "side": "Sell", "value": 500_000}]
        res_stale = compute_liq_score(stale_liqs, 10_000_000, now)
        self.assertEqual(res_stale["score"], 0)

        # Malformed entries handled gracefully
        malformed = [{"time": now - 1000, "value": None, "sz": "abc", "px": 0}, None, {}]
        res_mal = compute_liq_score(malformed, 10_000_000, now)
        self.assertEqual(res_mal["score"], 0)

    def test_volume_score_edge_cases(self):
        self.assertEqual(compute_vol_score(float("nan"), 1_000_000), 0)
        self.assertEqual(compute_vol_score(10_000_000, float("nan")), compute_vol_score(10_000_000, 0))
        self.assertEqual(compute_vol_score(-100, 1_000_000), 0)
        # Giant volume capped at 100
        self.assertEqual(compute_vol_score(10_000_000_000, 100_000_000), 100)

    def test_funding_score_edge_cases(self):
        self.assertEqual(compute_fund_score(None), 0)
        self.assertEqual(compute_fund_score(float("nan")), 0)
        self.assertEqual(compute_fund_score(0.0), 0)
        self.assertEqual(compute_fund_score(0.05), compute_fund_score(-0.05))

    def test_vwap_metrics_division_by_zero_prevention(self):
        # -100% change test
        res = compute_vwap_metrics(current_px=10.0, mark_px=10.0, change_24h=-100.0)
        self.assertTrue(math.isfinite(res["vwap"]))
        self.assertTrue(math.isfinite(res["score"]))

        # Zero price test
        res_zero = compute_vwap_metrics(current_px=0.0, mark_px=0.0)
        self.assertEqual(res_zero["score"], 0)
        self.assertEqual(res_zero["vwap"], 0.0)

    def test_scaled_score_clamping(self):
        # Negative scores clamped to 0 without domain error
        score_neg = compute_scaled_score(ext_score=-20, liq_score=-50, vol_score=50)
        self.assertGreaterEqual(score_neg, 0)
        self.assertLessEqual(score_neg, 100)

        # Overflow scores clamped to 100
        score_over = compute_scaled_score(ext_score=200, liq_score=300, vol_score=200, fund_score=200, vwap_score=200)
        self.assertEqual(score_over, 100)
        score_partial = compute_scaled_score(ext_score=200, liq_score=300)
        self.assertGreaterEqual(score_partial, 70)
        self.assertLessEqual(score_partial, 100)


class ScannerAllArchetypesVerification(unittest.TestCase):
    """Verifies that each tactical trading archetype triggers cleanly under canonical market setups."""

    def test_top_breakdown_severe_dump(self):
        # Token at 80% of the stored range and below both available references.
        now = 1_000_000_000
        opp = classify_opportunity(
            coin="PEAK_DUMP",
            change_24h=-16.0,
            current_px=84.0,
            mark_px=84.0,
            day_ntl_vlm=40_000_000,
            oi=30_000_000,
            funding=0.001,
            ath=100.0,
            atl=20.0,
            active_indicators={"vwap30d": 92},
            monthly_vp={"pocPrice": 95, "vahPrice": 110, "valPrice": 75},
            now_ms=now,
        )
        self.assertTrue(opp["isMacroHighRange"])
        self.assertEqual(opp["archetype"], Archetypes.TOP_BREAKDOWN)
        self.assertIn("Below levels (-16.0%)", opp["triggerTag"])

    def test_liq_flush_balanced_cascade(self):
        # Balanced long & short liquidations with score >= 50 should trigger LIQ_FLUSH
        now = 1_000_000_000
        liqs = [
            {"time": now - 30_000, "side": "Sell", "value": 400_000},
            {"time": now - 30_000, "side": "Buy", "value": 400_000},
        ]
        opp = classify_opportunity(
            coin="FLUSH_BAL",
            change_24h=-1.5,
            current_px=50.0,
            mark_px=50.0,
            day_ntl_vlm=10_000_000,
            oi=8_000_000,
            funding=0.001,
            liquidations=liqs,
            now_ms=now,
        )
        self.assertEqual(opp["liqData"]["dominantSide"], "balanced")
        self.assertGreaterEqual(opp["liqScore"], 50)
        self.assertEqual(opp["archetype"], Archetypes.LIQ_FLUSH)

    def test_breakout_long_vs_momentum_long(self):
        now = 1_000_000_000
        # Clean 30D VWAP cross (+2% above 30D VWAP, +6% 24h change, volScore >= 40)
        breakout = classify_opportunity(
            coin="BREAKER",
            change_24h=6.0,
            current_px=102.0,
            mark_px=102.0,
            day_ntl_vlm=50_000_000,
            oi=20_000_000,
            funding=0.002,
            active_indicators={"vwap30d": 100.0},
            now_ms=now,
        )
        self.assertEqual(breakout["archetype"], Archetypes.BREAKOUT_LONG)
        self.assertIn("30D break (+2.0%)", breakout["triggerTag"])

        # Steady momentum without 30D VWAP proximity
        momentum = classify_opportunity(
            coin="TRENDER",
            change_24h=6.0,
            current_px=100.0,
            mark_px=100.0,
            day_ntl_vlm=60_000_000,
            oi=15_000_000,
            funding=0.001,
            now_ms=now,
        )
        self.assertEqual(momentum["archetype"], Archetypes.MOMENTUM_LONG)
        self.assertIn("Trend (+6.0%)", momentum["triggerTag"])

        # Fresh 30D VWAP breakdown
        breakdown = classify_opportunity(
            coin="BLEEDER",
            change_24h=-5.5,
            current_px=29.4,
            mark_px=29.4,
            day_ntl_vlm=40_000_000,
            oi=12_000_000,
            funding=-0.002,
            active_indicators={"vwap30d": 30.0, "vwap7d": 30.5},
            now_ms=now,
        )
        self.assertEqual(breakdown["archetype"], Archetypes.BREAKDOWN_SHORT)
        self.assertEqual(breakdown["setupDirection"], "short")
        self.assertIn("30D break (-2.0%)", breakdown["triggerTag"])

        # Steady downward momentum past fresh breakdown zone (-7% vs 30D VWAP)
        momentum_short = classify_opportunity(
            coin="DUMPER",
            change_24h=-6.5,
            current_px=14.88,
            mark_px=14.88,
            day_ntl_vlm=25_000_000,
            oi=10_000_000,
            funding=-0.002,
            active_indicators={"vwap30d": 16.0},
            now_ms=now,
        )
        self.assertEqual(momentum_short["archetype"], Archetypes.MOMENTUM_SHORT)
        self.assertEqual(momentum_short["setupDirection"], "short")
        self.assertIn("Trend (-6.5%)", momentum_short["triggerTag"])

    def test_vol_squeeze_compression(self):
        now = 1_000_000_000
        squeeze = classify_opportunity(
            coin="SQZ",
            change_24h=0.2,
            current_px=100.0,
            mark_px=100.0,
            day_ntl_vlm=80_000_000,
            oi=10_000_000,
            funding=0.001,
            vwap_bands={"upperOuter": 102.0, "lowerOuter": 98.0},
            compression_candles=ScannerModelUnitTests.compression_bars(now),
            now_ms=now,
        )
        self.assertEqual(squeeze["archetype"], Archetypes.VOL_SQUEEZE)
        self.assertIn("Compression", squeeze["triggerTag"])

    def test_funding_squeeze_archetypes(self):
        now = 1_000_000_000
        # Short squeeze: negative funding + upward price drift
        short_sqz = classify_opportunity(
            coin="SQZ_SHORT",
            change_24h=4.0,
            current_px=100.0,
            mark_px=100.0,
            day_ntl_vlm=15_000_000,
            oi=20_000_000,
            funding=-0.035,
            now_ms=now,
        )
        self.assertEqual(short_sqz["archetype"], Archetypes.SHORT_SQUEEZE)

        # Long squeeze: heavy positive funding + downward price drift
        long_sqz = classify_opportunity(
            coin="SQZ_LONG",
            change_24h=-3.5,
            current_px=100.0,
            mark_px=100.0,
            day_ntl_vlm=15_000_000,
            oi=20_000_000,
            funding=0.03,
            now_ms=now,
        )
        self.assertEqual(long_sqz["archetype"], Archetypes.LONG_SQUEEZE)

    def test_mispricing_arb_archetype(self):
        now = 1_000_000_000
        opp = classify_opportunity(
            coin="xyz:TSLA",
            change_24h=1.0,
            current_px=220.0,
            mark_px=220.0,
            day_ntl_vlm=20_000_000,
            oi=15_000_000,
            mispricing_deviation=2.4,
            now_ms=now,
        )
        self.assertEqual(opp["archetype"], Archetypes.MISPRICING_ARB)
        self.assertIn("+2.4% HL gap", opp["triggerTag"])


class ScannerUniverseAndFilterTests(unittest.TestCase):
    """Verifies universe filtering, liquidity floor, and case insensitivity."""

    def test_case_insensitive_cache_matching(self):
        from scanner_model import evaluate_market_universe
        now = 1_000_000_000
        snapshots = {
            "kPEPE": {"markPx": 0.00001, "change": -2.0, "dayNtlVlm": 80_000_000, "oi": 60_000_000, "funding": 0.001},
        }
        liq_cache = {"KPEPE": [{"time": now - 30_000, "side": "Sell", "value": 600_000}]}
        cvd_map = {"KPEPE": {"value": 0.55}}
        flow_map = {"KPEPE": {"whaleBuyVol": 2_000_000, "whaleSellVol": 500_000}}

        results = evaluate_market_universe(
            asset_snapshots=snapshots,
            liquidation_cache=liq_cache,
            cvd_readings=cvd_map,
            flow_cache=flow_map,
            min_score=0,
            now_ms=now,
        )
        self.assertEqual(len(results), 1)
        self.assertGreater(results[0]["liqScore"], 50)
        self.assertGreater(results[0]["cvdScore"], 60)
        self.assertGreater(results[0]["whaleScore"], 40)

    def test_liquidity_floor_enforcement(self):
        from scanner_model import evaluate_market_universe
        now = 1_000_000_000
        snapshots = {
            "HIGH_LIQ": {"change": 5.0, "dayNtlVlm": 60_000_000, "oi": 50_000_000, "markPx": 10},
            "HIGH_VOL_LOW_OI": {"change": 5.0, "dayNtlVlm": 250_000_000, "oi": 11_000_000, "markPx": 10},
            "HIGH_OI_LOW_VOL": {"change": 5.0, "dayNtlVlm": 9_000_000, "oi": 60_000_000, "markPx": 10},
            "MICRO_CAP": {"change": 15.0, "dayNtlVlm": 1_000_000, "oi": 500_000, "markPx": 1},
        }
        # Default $50M floor
        res = evaluate_market_universe(snapshots, min_score=0, now_ms=now)
        coins = [r["coin"] for r in res]
        self.assertIn("HIGH_LIQ", coins)
        self.assertNotIn("HIGH_VOL_LOW_OI", coins)
        self.assertNotIn("HIGH_OI_LOW_VOL", coins)
        self.assertNotIn("MICRO_CAP", coins)

        # Selecting a market does not bypass the OI floor.
        selected = evaluate_market_universe(snapshots, current_coin="HIGH_VOL_LOW_OI", min_score=0, now_ms=now)
        self.assertNotIn("HIGH_VOL_LOW_OI", [r["coin"] for r in selected])

    def test_compute_weekly_cvd(self):
        from scanner_model import compute_weekly_cvd, compute_cvd_score
        # Choose a Wednesday: 2026-09-30 12:00:00 UTC = 1790769600000 ms
        # Monday 2026-09-28 00:00:00 UTC = 1790553600000 ms
        # Prev Monday 2026-09-21 00:00:00 UTC = 1789948800000 ms
        now_ms = 1790769600000
        prev_mon_ms = 1789948800000
        curr_mon_ms = 1790553600000
        four_hours_ms = 4 * 3600 * 1000

        # Construct candles across prev and curr week
        candles = []
        # Previous week candles: price 100, buy delta +10,000 each
        t = prev_mon_ms
        while t < curr_mon_ms:
            candles.append({"t": t, "o": 99.0, "h": 101.0, "l": 98.0, "c": 100.0, "v": 20000.0, "cvdDelta": 10000.0})
            t += four_hours_ms

        # Current week candles: price 105 (+5% WoW), sell delta -5,000 each (Bear Div)
        while t <= now_ms:
            candles.append({"t": t, "o": 104.0, "h": 106.0, "l": 103.0, "c": 105.0, "v": 15000.0, "cvdDelta": -5000.0})
            t += four_hours_ms

        weekly = compute_weekly_cvd(candles, now_ms, current_px=105.0)
        self.assertIsNotNone(weekly)
        self.assertTrue(weekly["isBearDiv"])
        self.assertFalse(weekly["isBullDiv"])
        self.assertAlmostEqual(weekly["prevClose"], 100.0)
        self.assertAlmostEqual(weekly["currPrice"], 105.0)
        self.assertAlmostEqual(weekly["priceChangeWowPct"], 5.0)
        self.assertLess(weekly["currCvd"], 0)
        self.assertGreater(weekly["prevCvd"], 0)
        self.assertEqual(weekly["weekStartMs"], curr_mon_ms)
        self.assertIsNone(compute_weekly_cvd(candles[:42], curr_mon_ms + 5 * 60 * 1000, current_px=105.0))
        sparse = candles[39:42] + candles[42:44]
        self.assertIsNone(compute_weekly_cvd(sparse, curr_mon_ms + 8 * four_hours_ms, current_px=105.0))

        # CVD score elevation
        cvd_score_bear = compute_cvd_score(None, 2.0, weekly)
        self.assertGreaterEqual(cvd_score_bear["score"], 75)
        self.assertTrue(cvd_score_bear["isBearishDiv"])
        self.assertTrue(cvd_score_bear["isWeeklyBearDiv"])

        # Replicates DRAM / ZEC scenario: prev week was heavily negative, curr week delta is improving
        from scanner_model import reprice_weekly_cvd
        recovery = reprice_weekly_cvd(
            {"currCvd": -88000.0, "prevCvd": -826000.0, "prevClose": 46.48, "currentPrice": 48.48, "weekStartMs": curr_mon_ms},
            current_px=48.48,
            now_ms=now_ms,
        )
        self.assertIsNotNone(recovery)
        self.assertFalse(recovery["isBearDiv"])

        # But deteriorating sell bleed on higher price DOES trigger bear div
        bleed = reprice_weekly_cvd(
            {"currCvd": -150000.0, "prevCvd": -50000.0, "prevClose": 100.0, "currentPrice": 105.0, "weekStartMs": curr_mon_ms},
            current_px=105.0,
            now_ms=now_ms,
        )
        self.assertIsNotNone(bleed)
        self.assertTrue(bleed["isBearDiv"])


class ExhaustiveCrossLanguageParityTests(unittest.TestCase):
    """Runs a 30+ scenario cross-language parity suite against web/src/services/scanner-service.js."""

    def test_exhaustive_cross_language_parity(self):
        now = 1_000_000_000
        cases = [
            # 1. SUI deep discount bottom reversal
            {"coin": "SUI", "change24h": 14.94, "currentPx": 1.1674, "markPx": 1.1674, "dayNtlVlm": 85_000_000, "oi": 60_000_000, "funding": 0.005, "ath": 5.48, "atl": 0.82},
            # 2. AERO parabolic blow-off climax into whale distribution
            {"coin": "AERO", "change24h": 27.92, "currentPx": 0.892, "markPx": 0.892, "dayNtlVlm": 22_000_000, "oi": 38_000_000, "funding": 0.012, "activeIndicators": {"vwap30d": 0.599, "vwap7d": 0.720, "lastWhaleMarker": {"time": now - 120_000, "price": 0.930, "isBuy": False, "notional": 1_200_000}}},
            # 3. PEAK distribution breakdown from ATH
            {"coin": "PEAK", "change24h": -10.0, "currentPx": 90.0, "markPx": 90.0, "dayNtlVlm": 30_000_000, "oi": 20_000_000, "ath": 100.0, "atl": 20.0},
            # 4. PEAK severe dump from ATH (-16%) maintaining TOP_BREAKDOWN
            {"coin": "PEAK_CRASH", "change24h": -16.0, "currentPx": 84.0, "markPx": 84.0, "dayNtlVlm": 40_000_000, "oi": 30_000_000, "ath": 100.0, "atl": 20.0},
            # 5. Bullish CVD absorption
            {"coin": "BTC", "change24h": 0.2, "currentPx": 64_100, "markPx": 64_000, "dayNtlVlm": 800_000_000, "oi": 450_000_000, "cvdValue": 0.65, "activeIndicators": {"vwap7d": 63_900}},
            # 6. Bearish CVD absorption into resistance
            {"coin": "SOL", "change24h": 5.5, "currentPx": 155, "markPx": 155, "dayNtlVlm": 300_000_000, "oi": 200_000_000, "cvdValue": -0.55, "activeIndicators": {"vwap30d": 158}},
            # 7. Short squeeze dynamics
            {"coin": "SHORT_SQZ", "change24h": 4.5, "currentPx": 25.0, "markPx": 25.0, "dayNtlVlm": 20_000_000, "oi": 30_000_000, "funding": -0.035},
            # 8. Long squeeze dynamics
            {"coin": "LONG_SQZ", "change24h": -4.0, "currentPx": 50.0, "markPx": 50.0, "dayNtlVlm": 25_000_000, "oi": 40_000_000, "funding": 0.03},
            {"coin": "SMSN_RISK", "change24h": 5.09, "currentPx": 203.26, "markPx": 203.26, "dayNtlVlm": 103_000_000, "oi": 55_960_000, "funding": -0.01748935},
            {"coin": "SHORT_EXEC", "change24h": 4.5, "currentPx": 100, "markPx": 100, "dayNtlVlm": 20_000_000, "oi": 30_000_000, "funding": 0.017, "liquidations": [{"time": now - 60_000, "side": "Buy", "value": 400_000}]},
            {"coin": "LONG_EXEC", "change24h": -4.5, "currentPx": 100, "markPx": 100, "dayNtlVlm": 20_000_000, "oi": 30_000_000, "funding": 0.017, "liquidations": [{"time": now - 60_000, "side": "Sell", "value": 400_000}]},
            {"coin": "OLD_EXEC", "change24h": 4.5, "currentPx": 100, "markPx": 100, "dayNtlVlm": 20_000_000, "oi": 30_000_000, "funding": 0, "liquidations": [{"time": now - 16 * 60_000, "side": "Buy", "value": 400_000}]},
            {"coin": "WRONG_MOVE", "change24h": -4.5, "currentPx": 100, "markPx": 100, "dayNtlVlm": 20_000_000, "oi": 30_000_000, "funding": 0, "liquidations": [{"time": now - 60_000, "side": "Buy", "value": 400_000}]},
            {"coin": "FUTURE_EXEC", "change24h": 4.5, "currentPx": 100, "markPx": 100, "dayNtlVlm": 20_000_000, "oi": 30_000_000, "funding": 0, "liquidations": [{"time": now + 30_000, "side": "Buy", "value": 400_000}]},
            # 9. Fresh 30D VWAP breakout
            {"coin": "BREAKOUT", "change24h": 6.5, "currentPx": 103.0, "markPx": 103.0, "dayNtlVlm": 50_000_000, "oi": 30_000_000, "funding": 0.002, "activeIndicators": {"vwap30d": 100.0}},
            # 10. 7D VWAP support test
            {"coin": "SUPPORT", "change24h": -0.8, "currentPx": 50.5, "markPx": 50.5, "dayNtlVlm": 15_000_000, "oi": 10_000_000, "funding": 0.001, "activeIndicators": {"vwap30d": 55.0, "vwap7d": 50.0}},
            # 11. 30D VWAP resistance test with positive carry
            {"coin": "RESIST", "change24h": 4.5, "currentPx": 98.5, "markPx": 98.5, "dayNtlVlm": 40_000_000, "oi": 25_000_000, "funding": 0.02, "activeIndicators": {"vwap30d": 100.0}},
            # 12. Balanced liquidation flush
            {"coin": "FLUSH", "change24h": -1.5, "currentPx": 30.0, "markPx": 30.0, "dayNtlVlm": 15_000_000, "oi": 10_000_000, "funding": 0.001, "liquidations": [{"time": now - 30_000, "side": "Sell", "value": 300_000}, {"time": now - 30_000, "side": "Buy", "value": 300_000}]},
            # 13. Institutional whale block accumulation
            {"coin": "WHALE_IN", "change24h": 2.0, "currentPx": 10.0, "markPx": 10.0, "dayNtlVlm": 30_000_000, "oi": 20_000_000, "funding": 0.001, "whaleFlowEntry": {"buyVol": 3_000_000, "sellVol": 200_000}},
            # 14. Institutional whale block distribution
            {"coin": "WHALE_OUT", "change24h": -1.0, "currentPx": 10.0, "markPx": 10.0, "dayNtlVlm": 30_000_000, "oi": 20_000_000, "funding": 0.001, "ath": 12.0, "atl": 2.0, "whaleFlowEntry": {"buyVol": 200_000, "sellVol": 3_500_000}},
            # 15. Volatility squeeze compression
            {"coin": "VOL_SQZ", "change24h": 0.1, "currentPx": 200.0, "markPx": 200.0, "dayNtlVlm": 90_000_000, "oi": 12_000_000, "funding": 0.001, "vwapBands": {"upperOuter": 202.0, "lowerOuter": 198.0}},
            {"coin": "COMPRESSION", "change24h": 0.1, "currentPx": 100, "markPx": 100, "dayNtlVlm": 90_000_000, "oi": 12_000_000, "compressionCandles": ScannerModelUnitTests.compression_bars(now)},
            {"coin": "UNCOMPRESSED", "change24h": 0.1, "currentPx": 100, "markPx": 100, "dayNtlVlm": 90_000_000, "oi": 12_000_000, "compressionCandles": ScannerModelUnitTests.compression_bars(now, 2)},
            {"coin": "xyz:SMSN", "change24h": 5.09, "currentPx": 203.26, "markPx": 203.26, "dayNtlVlm": 103_000_000, "oi": 55_960_000, "funding": -0.01748935, "newsItems": [{"title": "Samsung TV price discount", "publishedAt": now - 60_000}, {"title": "Samsung earnings rise - Reuters", "publishedAt": now - 60_000}, {"title": "Samsung earnings rise - Bloomberg", "publishedAt": now - 60_000}]},
            # 16. Volume spike ignition
            {"coin": "VOL_IGNITE", "change24h": 3.0, "currentPx": 15.0, "markPx": 15.0, "dayNtlVlm": 250_000_000, "oi": 15_000_000, "funding": 0.001},
            # 17. Extreme capitulation dump
            {"coin": "CAPITULATION", "change24h": -22.0, "currentPx": 8.0, "markPx": 8.0, "dayNtlVlm": 50_000_000, "oi": 20_000_000, "funding": -0.04, "activeIndicators": {"vwap30d": 13.0, "vwap7d": 10.5}},
            # 18. Stock synthetic equity mispricing
            {"coin": "xyz:NVDA", "change24h": 1.2, "currentPx": 120.0, "markPx": 120.0, "dayNtlVlm": 35_000_000, "oi": 25_000_000, "funding": 0.001, "mispricingDeviation": 2.8},
            # 19. High funding trigger tag
            {"coin": "FUND_HIGH", "change24h": 1.0, "currentPx": 5.0, "markPx": 5.0, "dayNtlVlm": 20_000_000, "oi": 15_000_000, "funding": 0.018},
            # 20. Clean neutral WATCH token
            {"coin": "WATCH_ME", "change24h": -0.1, "currentPx": 50.0, "markPx": 50.0, "dayNtlVlm": 20_000_000, "oi": 30_000_000, "funding": 0.0005},
            # 21. Volume Profile VAH Breakout
            {"coin": "VP_VAH", "change24h": 3.5, "currentPx": 106.5, "markPx": 106.5, "dayNtlVlm": 25_000_000, "oi": 15_000_000, "funding": 0.001, "monthlyVp": {"pocPrice": 100.0, "vahPrice": 105.0, "valPrice": 95.0}},
            # 22. Volume Profile VAL Breakdown
            {"coin": "VP_VAL", "change24h": -3.5, "currentPx": 93.5, "markPx": 93.5, "dayNtlVlm": 25_000_000, "oi": 15_000_000, "funding": -0.001, "monthlyVp": {"pocPrice": 100.0, "vahPrice": 105.0, "valPrice": 95.0}},
            # 23. Volume Profile Range Fade (VAH resistance reject)
            {"coin": "VP_FADE", "change24h": 0.8, "currentPx": 105.1, "markPx": 105.1, "dayNtlVlm": 20_000_000, "oi": 15_000_000, "funding": 0.001, "cvdValue": -0.65, "monthlyVp": {"pocPrice": 100.0, "vahPrice": 105.0, "valPrice": 95.0}},
            # Recent label examples: recovery, pullback, level test, whale sample.
            {"coin": "AAVE", "change24h": 13.68, "currentPx": 167.83, "markPx": 167.83, "dayNtlVlm": 39.7e6, "oi": 85.7e6, "ath": 666.8, "atl": 25.887, "cvdValue": 1, "activeIndicators": {"vwap7d": 152.5, "vwap30d": 138.89, "vwap90d": 113.32}, "monthlyVp": {"pocPrice": 125.29, "vahPrice": 149.18, "valPrice": 123.04}},
            {"coin": "ZEC", "change24h": -8.96, "currentPx": 1392.3, "markPx": 1392.3, "dayNtlVlm": 796e6, "oi": 667e6, "ath": 1695, "atl": 30.42, "cvdValue": 0.11, "activeIndicators": {"vwap30d": 1269.5, "vwap90d": 928.72}, "monthlyVp": {"pocPrice": 1494.2, "vahPrice": 1695, "valPrice": 1124.9}},
            {"coin": "xyz:CL", "change24h": -2.81, "currentPx": 90.264, "markPx": 90.264, "dayNtlVlm": 301e6, "oi": 140e6, "cvdValue": -0.505, "whaleFlowEntry": {"buyVol": 0, "sellVol": 395e3}, "monthlyVp": {"pocPrice": 91.013, "vahPrice": 97.535, "valPrice": 89.565}, "activeIndicators": {"vwap7d": 92.873, "vwap30d": 93.861, "vwap90d": 85.193}, "activeJevSignal": {"coin": "xyz:CL", "action": "SELL", "conviction": 0.92}},
            {"coin": "xyz:SMSN", "change24h": 4.05, "currentPx": 203.35, "markPx": 203.35, "dayNtlVlm": 95.7e6, "oi": 55.9e6, "cvdValue": 0.695, "monthlyVp": {"pocPrice": 183.2, "vahPrice": 199.57, "valPrice": 179.17}, "activeIndicators": {"vwap7d": 201.58, "vwap30d": 193.75, "vwap90d": 182.15}},
            # Level tests with opposing CVD, even when Jev agrees with the direction.
            {"coin": "xyz:SILVER", "change24h": -1.01, "currentPx": 60.916, "markPx": 60.916, "dayNtlVlm": 110e6, "oi": 157.87e6, "funding": 0.0006, "ath": 122, "atl": 54.817, "cvdValue": -0.499, "monthlyVp": {"pocPrice": 61.229, "vahPrice": 65.897, "valPrice": 60.249}, "activeIndicators": {"vwap7d": 62.997, "vwap30d": 64.555, "vwap90d": 62.461}, "activeJevSignal": {"coin": "xyz:SILVER", "action": "BUY", "conviction": 0.65}},
            {"coin": "VAH_CVD", "change24h": 0.8, "currentPx": 105.1, "markPx": 105.1, "dayNtlVlm": 20e6, "oi": 30e6, "cvdValue": 0.65, "monthlyVp": {"pocPrice": 98, "vahPrice": 105, "valPrice": 95}, "activeJevSignal": {"coin": "VAH_CVD", "action": "SELL", "conviction": 0.65}},
            # 24. Liquidity Sweep Reversal
            {"coin": "LIQ_SWEEP", "change24h": -1.2, "currentPx": 100.8, "markPx": 100.8, "dayNtlVlm": 30_000_000, "oi": 20_000_000, "funding": 0.001, "liquidityClusters": [{"price": 102.5, "notional": 600_000, "side": "short", "cleared": True, "clearTime": now - 180_000}]},
            # 25. Liquidity Pool Magnet Pull
            {"coin": "LIQ_PULL", "change24h": 1.8, "currentPx": 100.0, "markPx": 100.0, "dayNtlVlm": 30_000_000, "oi": 20_000_000, "funding": 0.001, "liquidityClusters": [{"price": 102.0, "notional": 450_000, "cleared": False}]},
            # 26. Multi-Horizon VWAP Bullish Stack
            {"coin": "VWAP_BULL", "change24h": 2.5, "currentPx": 110.0, "markPx": 110.0, "dayNtlVlm": 30_000_000, "oi": 20_000_000, "funding": 0.001, "activeIndicators": {"vwap7d": 105.0, "vwap30d": 100.0, "vwap90d": 95.0}},
            # 27. Multi-Horizon VWAP Bearish Stack
            {"coin": "VWAP_BEAR", "change24h": -2.5, "currentPx": 90.0, "markPx": 90.0, "dayNtlVlm": 30_000_000, "oi": 20_000_000, "funding": 0.001, "activeIndicators": {"vwap7d": 95.0, "vwap30d": 100.0, "vwap90d": 105.0}},
            # 28. 90D Quarterly VWAP Resistance Test
            {"coin": "VWAP_90D_RES", "change24h": 2.0, "currentPx": 99.5, "markPx": 99.5, "dayNtlVlm": 25_000_000, "oi": 15_000_000, "funding": 0.001, "activeIndicators": {"vwap90d": 100.0}},
            # 29. 90D Quarterly VWAP Support Test
            {"coin": "VWAP_90D_SUP", "change24h": -2.0, "currentPx": 100.5, "markPx": 100.5, "dayNtlVlm": 25_000_000, "oi": 15_000_000, "funding": 0.001, "activeIndicators": {"vwap90d": 100.0}},
            # 30. News Catalyst Sentiment with ISO String
            {"coin": "NEWS_COIN", "change24h": 3.0, "currentPx": 50.0, "markPx": 50.0, "dayNtlVlm": 40_000_000, "oi": 20_000_000, "funding": 0.001, "newsItems": [{"title": "NEWS_COIN Mainnet Launch", "publishedAt": "2026-09-26T18:30:00Z", "sentiment": "bullish"}]},
            {"coin": "NEAR", "change24h": -7.39, "currentPx": 4.919, "markPx": 4.919, "dayNtlVlm": 377_000_000, "oi": 339_000_000, "funding": 0.0013, "cvdValue": 0.572, "weeklyCvd": {"currCvd": -30.62e6, "prevCvd": -29.56e6, "priceChangeWowPct": -8.76, "trend": "bearish", "isBullDiv": False, "isBearDiv": False}, "newsItems": [{"title": "NEAR protocol exploit reported", "publishedAt": now - 60_000, "sentiment": "bearish"}, {"title": "NEAR token drops after hack", "publishedAt": now - 120_000, "sentiment": "bearish"}], "activeJevSignal": {"coin": "NEAR", "action": "BUY", "conviction": 0.95}},
            {"coin": "ETH", "change24h": 0.03, "currentPx": 2689.6, "markPx": 2689.6, "dayNtlVlm": 1e9, "oi": 3.2e9, "cvdValue": 0.442, "activeIndicators": {"vwap7d": 2689.1}},
            {"coin": "ENA", "change24h": -8.97, "currentPx": 0.249, "markPx": 0.249, "dayNtlVlm": 64.7e6, "oi": 138e6, "ath": 1.5, "atl": 0.04, "cvdValue": 0.544, "activeIndicators": {"vwap7d": 0.261, "vwap30d": 0.205}, "monthlyVp": {"vahPrice": 0.235, "pocPrice": 0.166, "valPrice": 0.135}},
            # 31. General Order Flow Fallback when Whale Block Vol is Zero
            {"coin": "GEN_FLOW", "change24h": 1.5, "currentPx": 30.0, "markPx": 30.0, "dayNtlVlm": 25_000_000, "oi": 15_000_000, "flowEntry": {"buyVol": 8_000_000, "sellVol": 2_000_000}},
            # 32. Liquidity Sweep Reversal Fallback from Raw Liquidations
            {"coin": "LIQ_SWEEP_FALLBACK", "change24h": -0.5, "currentPx": 100.5, "markPx": 100.5, "dayNtlVlm": 35_000_000, "oi": 20_000_000, "liquidations": [{"px": 102.0, "value": 300_000, "time": now - 300_000, "side": "BUY"}]},
            # 33. Jev Directional Buy Confluence with VAH Break
            {"coin": "JEV_VAH_CONFLUENCE", "change24h": 4.0, "currentPx": 102.0, "markPx": 102.0, "dayNtlVlm": 50_000_000, "oi": 25_000_000, "monthlyVp": {"pocPrice": 95.0, "vahPrice": 100.0, "valPrice": 90.0}, "activeJevSignal": {"coin": "JEV_VAH_CONFLUENCE", "action": "BUY", "conviction": 0.85}},
            # 34. Tactical Guidance for Synthetic Mispricing Arb
            {"coin": "MISPRICE_TACTICAL", "change24h": -0.5, "currentPx": 250.0, "markPx": 250.0, "dayNtlVlm": 30_000_000, "oi": 20_000_000, "mispricingDeviation": 3.5},
            # 35. Weekly CVD Bull Divergence
            {
                "coin": "WEEKLY_BULL_DIV",
                "change24h": -1.2,
                "currentPx": 60000.0,
                "markPx": 60000.0,
                "dayNtlVlm": 500_000_000,
                "oi": 300_000_000,
                "cvdValue": 0.65,
                "activeIndicators": {"vwap7d": 59800.0},
                "weeklyCvd": {
                    "currCvd": 5000000.0,
                    "prevCvd": -2000000.0,
                    "priceChangeWowPct": -4.5,
                    "isBullDiv": True,
                    "isBearDiv": False,
                    "trend": "bullish",
                },
            },
            # 36. Weekly CVD Bear Divergence
            {
                "coin": "WEEKLY_BEAR_DIV",
                "change24h": 4.5,
                "currentPx": 155.0,
                "markPx": 155.0,
                "dayNtlVlm": 300_000_000,
                "oi": 200_000_000,
                "cvdValue": -0.55,
                "activeIndicators": {"vwap30d": 158.0},
                "weeklyCvd": {
                    "currCvd": -4000000.0,
                    "prevCvd": 3000000.0,
                    "priceChangeWowPct": 6.2,
                    "isBullDiv": False,
                    "isBearDiv": True,
                    "trend": "bearish",
                },
            },
            # 37. Opposing Weekly CVD Bear Divergence against Long Breakout
            {
                "coin": "OPPOSING_WEEKLY_BEAR",
                "change24h": 6.5,
                "currentPx": 103.0,
                "markPx": 103.0,
                "dayNtlVlm": 50_000_000,
                "oi": 30_000_000,
                "funding": 0.002,
                "activeIndicators": {"vwap30d": 100.0},
                "weeklyCvd": {
                    "currCvd": -2500000.0,
                    "prevCvd": 1000000.0,
                    "priceChangeWowPct": 5.0,
                    "isBullDiv": False,
                    "isBearDiv": True,
                    "trend": "bearish",
                },
            },
            # 38. Opposing Weekly CVD Bull Divergence against Short Breakdown
            {
                "coin": "OPPOSING_WEEKLY_BULL",
                "change24h": -10.0,
                "currentPx": 90.0,
                "markPx": 90.0,
                "dayNtlVlm": 30_000_000,
                "oi": 20_000_000,
                "ath": 100.0,
                "atl": 20.0,
                "weeklyCvd": {
                    "currCvd": 3200000.0,
                    "prevCvd": -1000000.0,
                    "priceChangeWowPct": -7.5,
                    "isBullDiv": True,
                    "isBearDiv": False,
                    "trend": "bullish",
                },
            },
        ]

        base = {"coin": "REPAIR", "change24h": 1.0, "currentPx": 100.0, "markPx": 100.0, "dayNtlVlm": 80_000_000, "oi": 60_000_000}
        for vwap7d in (110, None):
            cases.append({**base, "coin": "MONTH_SUPPORT", "currentPx": 101, "markPx": 101,
                "change24h": 0, "activeIndicators": {"vwap7d": vwap7d, "avwapMonth": 100,
                    "avwapWeek": 120, "avwapQuarter": 120, "avwapYear": 120,
                    "avwapHigh": 120, "avwapLow": 120}})
        cases.extend([
            {**base, "coin": "SWEEP_LONG_CONFLICT", "liquidations": [{"px": 99, "value": 198920, "side": "Sell", "time": now - 120000}], "whaleFlowEntry": {"buyVol": 0, "sellVol": 3200000}},
            {**base, "coin": "SWEEP_SHORT_NEWS", "change24h": 0.5, "liquidations": [{"px": 101, "value": 300000, "side": "Buy", "time": now - 60000}], "newsItems": [{"title": "Bullish catalyst", "publishedAt": now - 1000, "sentiment": "bullish"}], "activeJevSignal": {"coin": "SWEEP_SHORT_NEWS", "action": "BUY", "conviction": 0.85}},
            {**base, "coin": "SWEEP_MIXED", "change24h": 0, "liquidations": [{"px": 99, "value": 200000, "side": "A", "time": now - 180000}, {"px": 101, "value": 300000, "side": "B", "time": now - 60000}]},
            {**base, "coin": "CL_CONFLICT", "whaleFlowEntry": {"buyVol": 300006, "sellVol": 1632213}, "activeIndicators": {"lastWhaleMarker": {"price": 100, "notional": 100000, "isBuy": True}}},
            {**base, "coin": "BTC_CONFLICT", "whaleFlowEntry": {"buyVol": 32810785, "sellVol": 9991569}, "activeIndicators": {"lastWhaleMarker": {"price": 100, "notional": 107534, "isBuy": False}}},
            {**base, "coin": "PRINT_WINS", "whaleFlowEntry": {"buyVol": 100000}, "activeIndicators": {"lastWhaleMarker": {"price": 100, "notional": 2000000, "isBuy": True}}},
            {**base, "coin": "PROXY_ABSORPTION", "flowEntry": {"buyVol": 5000000, "sellVol": 1000000}, "activeIndicators": {"lastWhaleMarker": {"price": 99, "notional": 100000, "isBuy": False}}},
            {**base, "coin": "PROXY_ABSORPTION_SHORT", "flowEntry": {"buyVol": 1000000, "sellVol": 5000000}, "activeIndicators": {"lastWhaleMarker": {"price": 101, "notional": 150000, "isBuy": True}}},
            {"coin": "SILVER_BELOW_AVWAP", "change24h": 0.65, "currentPx": 60.718, "markPx": 60.718,
             "dayNtlVlm": 175650000, "oi": 171150000, "funding": 0.00006, "ath": 128, "atl": 58,
             "activeIndicators": {"avwapQuarter": 60.835, "avwapMonth": 60.835, "avwapWeek": 61.107,
                                   "vwap7d": 61.668, "vwap30d": 63.986, "vwap90d": 62.438}},
            {"coin": "SILVER_ABOVE_AVWAP", "change24h": 0.65, "currentPx": 60.9, "markPx": 60.9,
             "dayNtlVlm": 175650000, "oi": 171150000, "funding": 0.00006, "ath": 128, "atl": 58,
             "activeIndicators": {"avwapQuarter": 60.835, "avwapMonth": 60.835, "avwapWeek": 61.107,
                                   "vwap7d": 61.668, "vwap30d": 63.986, "vwap90d": 62.438}},
        ])

        js_script = f"""
        import {{ classifyOpportunity }} from '{ROOT / "web" / "src" / "services" / "scanner-service.js"}';
        const cases = {json.dumps(cases)};
        const results = cases.map(c => {{
            c.now = 1000000000;
            return classifyOpportunity(c);
        }});
        console.log(JSON.stringify(results));
        """

        node_cmd = ["node", "--input-type=module", "-e", js_script]
        proc = subprocess.run(node_cmd, capture_output=True, text=True, cwd=str(ROOT / "web"))
        self.assertEqual(proc.returncode, 0, f"Node script error: {proc.stderr}")

        js_results = json.loads(proc.stdout)
        self.assertEqual(len(js_results), len(cases))

        for i, js_res in enumerate(js_results):
            tc = cases[i]
            py_res = classify_opportunity(
                coin=tc["coin"],
                change_24h=tc["change24h"],
                current_px=tc["currentPx"],
                mark_px=tc["markPx"],
                day_ntl_vlm=tc.get("dayNtlVlm", 0),
                oi=tc.get("oi", 0),
                funding=tc.get("funding", 0),
                ath=tc.get("ath"),
                atl=tc.get("atl"),
                liquidations=tc.get("liquidations"),
                vwap_bands=tc.get("vwapBands"),
                mispricing_deviation=tc.get("mispricingDeviation"),
                cvd_value=tc.get("cvdValue"),
                whale_flow_entry=tc.get("whaleFlowEntry"),
                flow_entry=tc.get("flowEntry"),
                news_items=tc.get("newsItems"),
                active_jev_signal=tc.get("activeJevSignal"),
                active_indicators=tc.get("activeIndicators"),
                monthly_vp=tc.get("monthlyVp"),
                quarterly_vp=tc.get("quarterlyVp"),
                liquidity_clusters=tc.get("liquidityClusters"),
                cvd_oscillator_value=tc.get("cvdOscillatorValue"),
                session_vwap=tc.get("sessionVwap"),
                compression_candles=tc.get("compressionCandles"),
                weekly_cvd=tc.get("weeklyCvd"),
                now_ms=now,
            )

            self.assertEqual(py_res["archetype"], js_res["archetype"], f"Archetype mismatch on {tc['coin']}: py={py_res['archetype']} js={js_res['archetype']}")
            self.assertEqual(py_res["score"], js_res["score"], f"Score mismatch on {tc['coin']}: py={py_res['score']} js={js_res['score']}")
            self.assertEqual(py_res["triggerTag"], js_res["triggerTag"], f"Trigger tag mismatch on {tc['coin']}: py={py_res['triggerTag']} js={js_res['triggerTag']}")
            self.assertEqual(py_res["letterGrade"], js_res["letterGrade"], f"Letter grade mismatch on {tc['coin']}")
            self.assertEqual(py_res["tacticalGuidance"], js_res["tacticalGuidance"], f"Tactical guidance mismatch on {tc['coin']}")
            self.assertEqual(py_res["setupDirection"], js_res["setupDirection"], f"Direction mismatch on {tc['coin']}")
            self.assertEqual(py_res["setupEvidence"], js_res["setupEvidence"], f"Evidence mismatch on {tc['coin']}")
            self.assertEqual(py_res["poolData"], js_res["poolData"], f"Pool data mismatch on {tc['coin']}")
            self.assertEqual(py_res["newsData"], js_res["newsData"], f"News data mismatch on {tc['coin']}")
            for key in ("status", "isCompressed", "sampleBars"):
                self.assertEqual(py_res["compressionData"][key], js_res["compressionData"][key], f"Compression mismatch on {tc['coin']}: {key}")

    def test_compute_vwap_from_candles(self):
        """Tests pure candle-based VWAP calculation."""
        # Flat prices with equal volume
        candles = [{"h": 105, "l": 95, "c": 100, "v": 10} for _ in range(10)]
        vwap = compute_vwap_from_candles(candles, lookback_bars=10)
        self.assertAlmostEqual(vwap, 100.0)

        # Volume weighted
        candles = [
            {"h": 11, "l": 9, "c": 10, "v": 100},  # typ = 10, v = 100 -> pv = 1000
            {"h": 21, "l": 19, "c": 20, "v": 100}, # typ = 20, v = 100 -> pv = 2000
        ] * 3
        vwap = compute_vwap_from_candles(candles, lookback_bars=6)
        self.assertAlmostEqual(vwap, 15.0)

    def test_active_vs_universe_consistency_zec(self):
        """
        Verifies that ZEC (macro high range, +97.5% above Monthly POC, +7% 24h pump)
        evaluates consistently as CLIMAX TOP (fade/short) whether inspected directly
        as the active coin or evaluated in the universe list.
        """
        zec_snap = {
            "markPx": 1648.0,
            "change": 7.0,
            "dayNtlVlm": 324_000_000,
            "oi": 850_000_000,
            "funding": 0.001,
            "ath": 1695.0,
            "atl": 30.42,
        }
        monthly_vp = {
            "pocPrice": 834.31,
            "vahPrice": 1458.5,
            "valPrice": 775.18,
        }

        # 1. Direct classification with active indicators (as on active chart)
        opp_active = classify_opportunity(
            coin="ZEC",
            change_24h=7.0,
            current_px=1648.0,
            mark_px=1648.0,
            day_ntl_vlm=324_000_000,
            oi=850_000_000,
            ath=1695.0,
            atl=30.42,
            monthly_vp=monthly_vp,
            active_indicators={
                "vwap30d": 1199.4,
                "vwap7d": 1435.5,
                "monthlyVp": monthly_vp,
            },
        )
        self.assertEqual(opp_active["archetype"], Archetypes.CLIMAX_TOP)
        self.assertIn("exhaustion", opp_active["tacticalGuidance"].lower())
        self.assertGreaterEqual(opp_active["score"], 80)

        # 2. Classification without active indicators (background universe token with VP)
        opp_universe = classify_opportunity(
            coin="ZEC",
            change_24h=7.0,
            current_px=1648.0,
            mark_px=1648.0,
            day_ntl_vlm=324_000_000,
            oi=850_000_000,
            ath=1695.0,
            atl=30.42,
            monthly_vp=monthly_vp,
        )
        self.assertEqual(opp_universe["archetype"], Archetypes.CLIMAX_TOP)
        self.assertIn("exhaustion", opp_universe["tacticalGuidance"].lower())
        self.assertGreaterEqual(opp_universe["score"], 60)

    def test_selection_symmetry_and_indicator_cache(self):
        """Verifies that unselected tickers evaluate accurately to macro archetypes and do not jump from WATCH when clicked."""
        now = 1_000_000_000
        snapshots = {
            "ZEC": {
                "markPx": 1648.0,
                "change": 6.6,
                "dayNtlVlm": 324_000_000,
                "oi": 850_000_000,
                "funding": 0.001,
                "ath": 1695.0,
                "atl": 30.42,
            },
            "SEI": {
                "markPx": 0.28,
                "change": 5.5,
                "dayNtlVlm": 60_000_000,
                "oi": 70_000_000,
                "funding": 0.001,
                "ath": 1.14,
                "atl": 0.15,
            },
        }

        # 1. Evaluate universe while ETH is the active coin (ZEC and SEI are unselected background tickers)
        universe_unselected = evaluate_market_universe(
            asset_snapshots=snapshots,
            current_coin="ETH",
            min_score=10,
            now_ms=now,
        )

        zec_unselected = next((o for o in universe_unselected if o["coin"] == "ZEC"), None)
        sei_unselected = next((o for o in universe_unselected if o["coin"] == "SEI"), None)

        self.assertIsNotNone(zec_unselected)
        # Prior to logic hardening, ZEC defaulted to WATCH (score 32). It MUST be CLIMAX_TOP immediately from snapshot!
        self.assertEqual(zec_unselected["archetype"], Archetypes.CLIMAX_TOP)
        self.assertGreaterEqual(zec_unselected["score"], 45)

        self.assertIsNotNone(sei_unselected)
        # Prior to logic hardening, SEI in bottom range with +5.5% defaulted to WATCH. It MUST be BOTTOM_REV!
        self.assertEqual(sei_unselected["archetype"], Archetypes.BOTTOM_REV)
        self.assertGreaterEqual(sei_unselected["score"], 45)

        # 2. Evaluate with cached indicators and Jev signals (simulating user selecting or clicking)
        coin_ind_cache = {
            "ZEC": {"vwap30d": 1199.4, "vwap7d": 1435.5, "monthlyVp": {"pocPrice": 834.31, "vahPrice": 1458.5, "valPrice": 775.18}},
        }
        jev_signals_by_coin = {
            "ZEC": {"coin": "ZEC", "action": "SELL", "conviction": 0.85},
        }

        universe_with_cache = evaluate_market_universe(
            asset_snapshots=snapshots,
            current_coin="ZEC",
            active_indicators=coin_ind_cache.get("ZEC"),
            coin_indicator_cache=coin_ind_cache,
            jev_signals_by_coin=jev_signals_by_coin,
            min_score=10,
            now_ms=now,
        )

        zec_selected = next((o for o in universe_with_cache if o["coin"] == "ZEC"), None)
        self.assertIsNotNone(zec_selected)
        self.assertEqual(zec_selected["archetype"], Archetypes.CLIMAX_TOP)
        self.assertGreaterEqual(zec_selected["score"], zec_unselected["score"])

    def test_signal_stage_classification_early_dca_vs_confirmed(self):
        # 1. Acute Dislocations: EARLY_DCA (Tranche 1)
        climax_btm = classify_signal_stage(
            coin="BTC", archetype=Archetypes.CLIMAX_BOTTOM, setup_direction="long",
            current_px=75000, change_24h=-15.2, resolved_atl=74000
        )
        self.assertEqual(climax_btm["stage"], SignalStages.EARLY_DCA)
        self.assertEqual(climax_btm["stageLabel"], "EARLY DCA")
        self.assertFalse(climax_btm["isConfirmed"])
        self.assertTrue(climax_btm["isEarlyDca"])
        self.assertAlmostEqual(climax_btm["invalidationPrice"], 74000 * 0.95, places=1)
        self.assertIn("knife is moving without verified support base", climax_btm["reason"])
        self.assertIn("Early DCA: Acute momentum dislocation", climax_btm["tacticalPlay"])

        climax_top = classify_signal_stage(
            coin="DOGE", archetype=Archetypes.CLIMAX_TOP, setup_direction="short",
            current_px=0.40, change_24h=22.0, resolved_ath=0.42
        )
        self.assertEqual(climax_top["stage"], SignalStages.EARLY_DCA)
        self.assertEqual(climax_top["stageLabel"], "EARLY DCA")
        self.assertTrue(climax_top["isEarlyDca"])
        self.assertAlmostEqual(climax_top["invalidationPrice"], 0.42 * 1.05, places=3)

        liq_flush = classify_signal_stage(
            coin="SUI", archetype=Archetypes.LIQ_FLUSH, setup_direction="long",
            current_px=3.2, change_24h=-8.5
        )
        self.assertEqual(liq_flush["stage"], SignalStages.EARLY_DCA)
        self.assertTrue(liq_flush["isEarlyDca"])

        # 2. Pullback Level Tests: MID_DCA (Tranche 2)
        vwap_supp = classify_signal_stage(
            coin="ETH", archetype=Archetypes.VWAP_SUPPORT, setup_direction="long",
            current_px=2500, vwap7d=2490
        )
        self.assertEqual(vwap_supp["stage"], SignalStages.MID_DCA)
        self.assertEqual(vwap_supp["stageLabel"], "MID DCA")
        self.assertTrue(vwap_supp["isEarlyDca"])
        self.assertFalse(vwap_supp["isConfirmed"])
        self.assertIn("hold and bounce unconfirmed", vwap_supp["reason"])
        self.assertIn("Mid DCA: Level test or decelerating extension", vwap_supp["tacticalPlay"])

        # 3. Base Formation & Absorption: LATE_DCA (Tranche 3)
        bottom_rev = classify_signal_stage(
            coin="AVAX", archetype=Archetypes.BOTTOM_REV, setup_direction="long",
            current_px=22.0, change_24h=1.2, vol_score=35
        )
        self.assertEqual(bottom_rev["stage"], SignalStages.LATE_DCA)
        self.assertEqual(bottom_rev["stageLabel"], "LATE DCA")
        self.assertTrue(bottom_rev["isEarlyDca"])
        self.assertFalse(bottom_rev["isConfirmed"])
        self.assertIn("Base formation in macro lower range", bottom_rev["reason"])
        self.assertIn("Late DCA: Base formation / absorption in progress", bottom_rev["tacticalPlay"])

        # 4. Defended Structural Pivots: EARLY_CONFIRM
        liq_sweep = classify_signal_stage(
            coin="LINK", archetype=Archetypes.LIQ_SWEEP_REV, setup_direction="long",
            current_px=18.5, pool_data={"isSweepReversal": True, "sweepPrice": 17.8}
        )
        self.assertEqual(liq_sweep["stage"], SignalStages.EARLY_CONFIRM)
        self.assertEqual(liq_sweep["stageLabel"], "EARLY CONFIRM")
        self.assertTrue(liq_sweep["isConfirmed"])
        self.assertFalse(liq_sweep["isEarlyDca"])
        self.assertAlmostEqual(liq_sweep["invalidationPrice"], 17.8 * 0.99, places=2)
        self.assertIn("Confirmed liquidity sweep reversal", liq_sweep["reason"])
        self.assertIn("Early Confirm: Initial reversal pivot", liq_sweep["tacticalPlay"])

        climax_top_rej = classify_signal_stage(
            coin="SOL", archetype=Archetypes.CLIMAX_TOP, setup_direction="short",
            current_px=195, resolved_ath=205,
            active_candle={"open": 202, "close": 195, "high": 205, "low": 194}
        )
        self.assertEqual(climax_top_rej["stage"], SignalStages.EARLY_CONFIRM)
        self.assertEqual(climax_top_rej["stageLabel"], "EARLY CONFIRM")
        self.assertTrue(climax_top_rej["isConfirmed"])
        self.assertIn("bearish rejection candle printed", climax_top_rej["reason"])

        # 5. Breakout / Breakdown: MID_CONFIRM
        breakout = classify_signal_stage(
            coin="BTC", archetype=Archetypes.BREAKOUT_LONG, setup_direction="long",
            current_px=95000, change_24h=3.5, vwap30d=92000
        )
        self.assertEqual(breakout["stage"], SignalStages.MID_CONFIRM)
        self.assertEqual(breakout["stageLabel"], "MID CONFIRM")
        self.assertTrue(breakout["isConfirmed"])
        self.assertFalse(breakout["isEarlyDca"])
        self.assertAlmostEqual(breakout["invalidationPrice"], 92000 * 0.99, places=1)
        self.assertIn("Confirmed breakout above 30D rolling VWAP", breakout["reason"])
        self.assertIn("Mid Confirm: Structural breakout/breakdown", breakout["tacticalPlay"])

        breakdown = classify_signal_stage(
            coin="ETH", archetype=Archetypes.BREAKDOWN_SHORT, setup_direction="short",
            current_px=2600, change_24h=-3.8, vwap30d=2750
        )
        self.assertEqual(breakdown["stage"], SignalStages.MID_CONFIRM)
        self.assertEqual(breakdown["stageLabel"], "MID CONFIRM")
        self.assertTrue(breakdown["isConfirmed"])
        self.assertFalse(breakdown["isEarlyDca"])
        self.assertAlmostEqual(breakdown["invalidationPrice"], 2750 * 1.01, places=1)

        top_bd = classify_signal_stage(
            coin="SOL", archetype=Archetypes.TOP_BREAKDOWN, setup_direction="short",
            current_px=180, vwap30d=195
        )
        self.assertEqual(top_bd["stage"], SignalStages.MID_CONFIRM)
        self.assertTrue(top_bd["isConfirmed"])

        # 6. Mature Trend & Multi-Horizon Stacks: LATE_CONFIRM
        momentum = classify_signal_stage(
            coin="NEAR", archetype=Archetypes.MOMENTUM_LONG, setup_direction="long",
            current_px=6.5, change_24h=8.2, vwap7d=6.1
        )
        self.assertEqual(momentum["stage"], SignalStages.LATE_CONFIRM)
        self.assertEqual(momentum["stageLabel"], "LATE CONFIRM")
        self.assertTrue(momentum["isConfirmed"])
        self.assertAlmostEqual(momentum["invalidationPrice"], 6.1 * 0.985, places=2)
        self.assertIn("Confirmed upward trend momentum (+8.2% 24h)", momentum["reason"])
        self.assertIn("Late Confirm: Mature trend expansion", momentum["tacticalPlay"])

        avwap_stack = classify_signal_stage(
            coin="ARB", archetype=Archetypes.BREAKOUT_LONG, setup_direction="long",
            current_px=1.15, change_24h=3.0, vwap30d=1.05,
            is_avwap_bull_stack=True
        )
        self.assertEqual(avwap_stack["stage"], SignalStages.LATE_CONFIRM)
        self.assertEqual(avwap_stack["stageLabel"], "LATE CONFIRM")
        self.assertTrue(avwap_stack["isConfirmed"])
        self.assertIn("multi-horizon stack alignment", avwap_stack["reason"])

        # 7. Neutral Watch
        watch = classify_signal_stage(
            coin="BTC", archetype=Archetypes.WATCH, setup_direction="neutral"
        )
        self.assertEqual(watch["stage"], SignalStages.NEUTRAL_WATCH)
        self.assertEqual(watch["stageLabel"], "WATCH")
        self.assertFalse(watch["isConfirmed"])
        self.assertFalse(watch["isEarlyDca"])
        self.assertIsNone(watch["invalidationPrice"])

        # 8. Integration with classify_opportunity
        opp = classify_opportunity(
            coin="TEST_CONFIRMED",
            change_24h=5.5,
            current_px=105.0,
            day_ntl_vlm=50_000_000,
            oi=20_000_000,
            funding=0.001,
            active_indicators={"vwap30d": 98.0, "vwap7d": 101.0},
            now_ms=1_800_000_000_000,
        )
        self.assertEqual(opp["signalStage"], SignalStages.LATE_CONFIRM)
        self.assertEqual(opp["signalStageLabel"], "LATE CONFIRM")
        self.assertTrue(opp["isConfirmed"])
        self.assertFalse(opp["isEarlyDca"])
        self.assertIsNotNone(opp["invalidationPrice"])
        self.assertEqual(opp["setupEvidence"]["stage"], SignalStages.LATE_CONFIRM)
        self.assertEqual(opp["setupEvidence"]["stageLabel"], "LATE CONFIRM")

    def test_btc_clustered_avwap_straddle_prevents_flip_flop(self):
        indicators = {
            "avwapQuarter": 81926.0,
            "avwapMonth": 77973.0,
            "avwapWeek": 78262.0,
            "vwap30d": 81678.0,
            "vwap7d": 79164.0,
            "vwap90d": 78212.0,
        }

        # Price at $78,290 (just +$28 / +0.0357% above Weekly AVWAP $78,262)
        state_b = classify_opportunity(
            coin="BTC",
            current_px=78290.0,
            change_24h=0.81,
            day_ntl_vlm=1_000_000_000.0,
            oi=3_100_000_000.0,
            funding=0.005,
            active_indicators=indicators,
            now_ms=1_800_000_000_000,
        )

        self.assertTrue(state_b["activeIndicators"]["isStraddlingVwap"])
        self.assertEqual(state_b["archetype"], Archetypes.WATCH)
        self.assertIn("straddle", state_b["triggerTag"])

    def test_young_monthly_vwap_sample_maturity_hierarchy(self):
        now_ms = 1_800_000_000_000
        # Month started 2 days ago
        month_anchor_ms = now_ms - 2 * 86_400_000

        # 1. Immature Monthly AVWAP does NOT trigger false deadband straddle
        opp = classify_opportunity(
            coin="ETH",
            current_px=3000.5,
            change_24h=0.5,
            day_ntl_vlm=80e6,
            oi=60e6,
            active_indicators={
                "avwapMonth": 3000.0,
                "monthAnchorMs": month_anchor_ms,
                "vwap30d": 2900.0,
                "vwap7d": 2950.0,
            },
            now_ms=now_ms,
        )
        self.assertNotEqual(opp["archetype"], Archetypes.WATCH)
        self.assertNotIn("Level straddle", str(opp.get("triggerTag") or ""))

        # 2. Prioritizes mature 30D rolling VWAP over immature Monthly AVWAP in support
        opp2 = classify_opportunity(
            coin="SOL",
            current_px=151.0,
            change_24h=0.5,
            day_ntl_vlm=80e6,
            oi=60e6,
            active_indicators={
                "vwap30d": 150.0,
                "avwapMonth": 150.2,
                "monthAnchorMs": month_anchor_ms,
            },
            now_ms=now_ms,
        )
        self.assertEqual(opp2["archetype"], Archetypes.VWAP_SUPPORT)
        self.assertEqual(opp2["supportResistanceLevel"], 150.0)
        self.assertIn("Raw 30D support", opp2["triggerTag"])

        # 3. Permits mature Monthly AVWAP (>= 5 days) to attain full monthly rank
        mature_month_anchor_ms = now_ms - 10 * 86_400_000
        opp3 = classify_opportunity(
            coin="SOL",
            current_px=151.0,
            change_24h=0.5,
            day_ntl_vlm=80e6,
            oi=60e6,
            active_indicators={
                "vwap30d": 150.0,
                "avwapMonth": 150.2,
                "monthAnchorMs": mature_month_anchor_ms,
            },
            now_ms=now_ms,
        )
        self.assertEqual(opp3["archetype"], Archetypes.VWAP_SUPPORT)
        self.assertEqual(opp3["supportResistanceLevel"], 150.2)
        self.assertEqual(opp3["triggerTag"], "AVWAP Mo support")

    def test_vwap_resist_proximity_ranking_selects_closest_ceiling(self):
        # BTC scenario from live audit: current_px = 77,866
        # 90D VWAP = 78,438 (-0.73% overhead)
        # Anchor High AVWAP = 79,372 (-1.90% overhead)
        # 30D VWAP = 81,375, 7D VWAP = 78,562 (7D < 30D macro bear structure)
        now_ms = 1_800_000_000_000
        opp = classify_opportunity(
            coin="BTC",
            current_px=77866,
            change_24h=1.4,
            day_ntl_vlm=2.13e9,
            oi=3.25e9,
            active_indicators={
                "vwap90d": 78438,
                "avwapHigh": 79372,
                "avwapHighBars": 2359,
                "avwapLow": 87431,
                "vwap7d": 78562,
                "vwap30d": 81375,
                "avwapMonth": 77470,
                "avwapWeek": 77383,
                "avwapYear": 73427,
            },
            now_ms=now_ms,
        )

        self.assertEqual(opp["archetype"], Archetypes.VWAP_RESIST)
        # Closer 90D VWAP takes priority over further Anchor High
        self.assertEqual(opp["supportResistanceLevel"], 78438)
        self.assertEqual(opp["triggerTag"], "Raw 90D resist")
        self.assertIn("90D Quarterly VWAP resistance ($78438)", opp["tacticalGuidance"])

    def test_vwap_resist_rejection_proximity_gate(self):
        # Resistance is at 78,438.
        # Candle 1: High only reached 78,000 (0.56% below resistance, high < 78438 * 0.995).
        unconfirmed = classify_signal_stage(
            coin="BTC",
            archetype=Archetypes.VWAP_RESIST,
            setup_direction="short",
            setup_evidence={"kind": "candle-levels"},
            current_px=77866,
            active_vwap_resist_level=78438,
            active_candle={"open": 77900, "close": 77700, "high": 78000, "low": 77600},
        )
        self.assertFalse(unconfirmed["isConfirmed"])
        self.assertEqual(unconfirmed["stage"], SignalStages.MID_DCA)
        self.assertIn("rejection unconfirmed", unconfirmed["reason"])

        # Candle 2: High touches 78,450 (tested resistance within 50 bps) and closes weak.
        confirmed = classify_signal_stage(
            coin="BTC",
            archetype=Archetypes.VWAP_RESIST,
            setup_direction="short",
            setup_evidence={"kind": "candle-levels"},
            current_px=77866,
            active_vwap_resist_level=78438,
            active_candle={"open": 78350, "close": 77866, "high": 78450, "low": 77800},
        )
        self.assertTrue(confirmed["isConfirmed"])
        self.assertEqual(confirmed["stage"], SignalStages.EARLY_CONFIRM)
        self.assertIn("bearish reaction candle printed off", confirmed["reason"])
        self.assertGreater(confirmed["invalidationPrice"], 78438)
        self.assertLessEqual(confirmed["invalidationPrice"], 78438 * 1.05)
        self.assertGreaterEqual(confirmed["invalidationPrice"], 78438 * 1.01)

    def test_macro_cycle_lookback_bounded_to_rolling_365_days(self):
        now_ms = 1_800_000_000_000
        bars = []
        bar_ms = 4 * 3600 * 1000
        for i in range(2500):
            t = now_ms - (2500 - i) * bar_ms
            p = 70.0
            if i == 100:
                p = 10.0  # Ancient low outside 2,190 bars
            elif i == 2200:
                p = 100.0  # Cycle peak
            elif i == 2300:
                p = 50.0  # Rolling 365-day low
            bars.append({"t": t, "o": p, "h": p * 1.01, "l": p * 0.99, "c": p, "v": 1000})

        avwaps = compute_anchored_vwaps(bars, now_ms)
        self.assertEqual(avwaps["lowPrice"], 49.5)
        self.assertGreater(avwaps["lowPrice"], 10)
        self.assertEqual(avwaps["highPrice"], 101.0)
        self.assertLessEqual(avwaps["lowBars"], 2190)
        self.assertLessEqual(avwaps["highBars"], 2190)
        self.assertGreater(avwaps["avwapHigh"], 0)
        self.assertGreater(avwaps["avwapLow"], 0)

    def test_prioritizes_higher_tier_overhead_resistance_over_immature_monthly_support(self):
        # BTC screenshot scenario:
        # Price = 77,756
        # Overhead: 90D VWAP = 78,438 (+0.87% overhead, tier 3)
        # Overhead: 7D VWAP = 78,562 (+1.03% overhead, tier 6)
        # Overhead: 30D VWAP = 81,375 (+4.45% overhead)
        # Underlying: Immature Monthly AVWAP (2.5 days old) = 77,478 (0.36% below, tier 5)
        now_ms = 1_800_000_000_000
        month_anchor_ms = now_ms - int(2.5 * 86_400_000)
        opp = classify_opportunity(
            coin="BTC",
            current_px=77756,
            change_24h=0.8,
            day_ntl_vlm=2.13e9,
            oi=3.25e9,
            active_indicators={
                "vwap90d": 78438,
                "vwap7d": 78562,
                "vwap30d": 81375,
                "avwapHigh": 79372,
                "avwapMonth": 77478,
                "monthAnchorMs": month_anchor_ms,
            },
            now_ms=now_ms,
        )

        self.assertEqual(opp["archetype"], Archetypes.VWAP_RESIST)
        self.assertEqual(opp["supportResistanceLevel"], 78438)
        self.assertEqual(opp["triggerTag"], "Raw 90D resist")

    def test_established_candidate_hysteresis_against_watch_flipping(self):
        clear_scanner_setup_history()
        base_now = 1_700_000_000_000
        vwap30d = 74_000
        snapshot = {
            "markPx": 74_100,
            "change": 0.8,
            "dayNtlVlm": 800_000_000,
            "oi": 300_000_000,
            "funding": 0.0001,
            "ath": 100_000,
            "atl": 30_000,
        }
        active_indicators = {
            "vwap7d": 75_000,
            "vwap30d": vwap30d,
            "vwap90d": 70_000,
        }
        candles = [
            {"t": base_now - (600 - i) * 14_400_000, "o": 74_000, "h": 74_500, "l": 73_500, "c": 74_000, "v": 100}
            for i in range(600)
        ]
        candle_cache = {"BTC:4h": candles}

        # Tick 1: Price is +0.135% above 30D VWAP. Establishes VWAP_SUPPORT candidate.
        r1 = evaluate_market_universe(
            asset_snapshots={"BTC": snapshot},
            all_mids={"BTC": 74_100},
            candle_cache=candle_cache,
            coin_indicator_cache={"BTC": active_indicators},
            min_score=0,
            now_ms=base_now,
        )[0]
        self.assertEqual(r1["archetype"], Archetypes.VWAP_SUPPORT)
        self.assertEqual(r1["setupDirection"], "long")

        # Tick 2 (1s later): Price dips to 74_040 (+0.054% above VWAP -> inside deadband).
        # Raw classifier would drop to WATCH (straddle), but state machine MUST hold established candidate!
        r2 = evaluate_market_universe(
            asset_snapshots={"BTC": {**snapshot, "markPx": 74_040}},
            all_mids={"BTC": 74_040},
            candle_cache=candle_cache,
            coin_indicator_cache={"BTC": active_indicators},
            min_score=0,
            now_ms=base_now + 1000,
        )[0]
        self.assertEqual(r2["archetype"], Archetypes.VWAP_SUPPORT)
        self.assertEqual(r2["setupDirection"], "long")

        # Tick 3 (2s later): Price moves to 74_010 (+0.013% above VWAP -> deep inside deadband).
        r3 = evaluate_market_universe(
            asset_snapshots={"BTC": {**snapshot, "markPx": 74_010}},
            all_mids={"BTC": 74_010},
            candle_cache=candle_cache,
            coin_indicator_cache={"BTC": active_indicators},
            min_score=0,
            now_ms=base_now + 2000,
        )[0]
        self.assertEqual(r3["archetype"], Archetypes.VWAP_SUPPORT)
        self.assertEqual(r3["setupDirection"], "long")

        # Tick 4: Price decisively crashes > 0.50% below 30D VWAP (73_400 is -0.81% below 74_000).
        # Must decisively invalidate and drop.
        r4 = evaluate_market_universe(
            asset_snapshots={"BTC": {**snapshot, "markPx": 73_400}},
            all_mids={"BTC": 73_400},
            candle_cache=candle_cache,
            coin_indicator_cache={"BTC": active_indicators},
            min_score=0,
            now_ms=base_now + 3000,
        )[0]
        self.assertNotEqual(r4["archetype"], Archetypes.VWAP_SUPPORT)

    def test_prevents_retail_taker_flow_noise_from_demoting_breakout_in_python(self):
        clear_scanner_setup_history()
        test_now = 1_700_000_000_000
        opp = classify_opportunity(
            coin="SOL",
            current_px=160.0,
            mark_px=160.0,
            change_24h=5.5,
            day_ntl_vlm=500_000_000,
            oi=200_000_000,
            funding=0.0001,
            active_indicators={
                "vwap7d": 155.0,
                "vwap30d": 153.0,
                "vwap90d": 140.0,
            },
            flow_entry={
                "buyVol": 10_000,
                "sellVol": 15_000,
                "sampleCount": 150,
            },
            now_ms=test_now,
        )
        self.assertEqual(opp["archetype"], Archetypes.BREAKOUT_LONG)
        self.assertEqual(opp["setupDirection"], "long")
        self.assertNotEqual(opp["setupEvidence"].get("presentation"), "watch")

    def test_btc_resistance_test_not_flipped_by_whale_buy_flow(self):
        clear_scanner_setup_history()
        base_now = 1_700_000_000_000
        snapshot = {
            "markPx": 80617.0,
            "change": 3.73,
            "dayNtlVlm": 5_000_000_000.0,
            "oi": 3_300_000_000.0,
            "funding": 0.0001,
            "ath": 120_000.0,
            "atl": 40_000.0,
        }
        indicators = {
            "vwap30d": 81265.0,
            "vwap7d": 75145.0,
            "vwap90d": 78424.0,
        }
        candles = [
            {"t": base_now - (180 - idx) * 4 * 3600 * 1000, "o": 81200.0, "h": 81500.0, "l": 81000.0, "c": 81265.0, "v": 500.0}
            for idx in range(180)
        ]
        candle_cache = {"BTC:4h": candles}

        # Step 1: Establish 30D resistance test
        r1 = evaluate_market_universe(
            asset_snapshots={"BTC": snapshot},
            all_mids={"BTC": 80617.0},
            candle_cache=candle_cache,
            coin_indicator_cache={"BTC": indicators},
            min_score=0,
            now_ms=base_now,
        )[0]
        self.assertEqual(r1["archetype"], Archetypes.VWAP_RESIST)
        self.assertEqual(r1["setupDirection"], "short")

        # Step 2: Next tick with large whale buy and opposing news sentiment
        r2 = evaluate_market_universe(
            asset_snapshots={"BTC": snapshot},
            all_mids={"BTC": 80617.0},
            candle_cache=candle_cache,
            coin_indicator_cache={"BTC": {
                **indicators,
                "lastWhaleMarker": {"price": 80615.0, "isBuy": True, "value": 13_300_000.0, "time": base_now + 1000},
            }},
            whale_flow_cache={"BTC": {"buyVol": 14_910_000.0, "sellVol": 1_530_000.0, "lastUpdated": base_now + 1000}},
            news_by_coin={"BTC": [{"title": "Fed hawkish signals trigger regulatory concerns", "publishedAt": base_now + 500, "sentiment": "bearish"}]},
            min_score=0,
            now_ms=base_now + 1000,
        )[0]

        # Must remain stably SHORT on 30D resistance and NOT flip to long
        self.assertEqual(r2["archetype"], Archetypes.VWAP_RESIST)
        self.assertEqual(r2["setupDirection"], "short")


if __name__ == "__main__":
    unittest.main()
