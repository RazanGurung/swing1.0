"""Deterministic unit tests and cross-language parity validation for whale markers."""

import gzip
import json
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from whale_model import compute_whale_markers, project_markers_to_display


class WhaleMarkerLogicTests(unittest.TestCase):
    def test_lower_wick_absorption_polarity_is_cyan_buy(self):
        """At capitulation bottoms, negative CVD (retail panic) must be marked BUY due to limit absorption."""
        candles = []
        for i in range(15):
            candles.append({
                "t": 1700000000 + (i * 60),
                "o": 100, "h": 102, "l": 98, "c": 100,
                "v": 1000, "n": 50,
            })

        # Capitulation bottom with 78% lower wick and heavy negative cvdDelta
        candles.append({
            "t": 1700000000 + (15 * 60),
            "o": 96, "h": 99, "l": 85, "c": 98,
            "v": 6000, "n": 400,
            "cvdDelta": -5000,
        })

        markers = compute_whale_markers(candles, min_notional=100_000, cluster_radius=0)
        marker = next((m for m in markers if m["time"] == 1700000000 + (15 * 60)), None)
        self.assertIsNotNone(marker)
        self.assertTrue(marker["is_buy"], "Capitulation bottom absorption must be classified as Bullish (cyan)")

    def test_upper_wick_distribution_polarity_is_red_sell(self):
        """At blow-off tops, positive CVD (retail FOMO) must be marked SELL due to limit distribution."""
        candles = []
        for i in range(15):
            candles.append({
                "t": 1700000000 + (i * 60),
                "o": 100, "h": 102, "l": 98, "c": 100,
                "v": 1000, "n": 50,
            })

        # Blow-off top with 86% upper wick and positive cvdDelta
        candles.append({
            "t": 1700000000 + (15 * 60),
            "o": 102, "h": 115, "l": 100, "c": 101,
            "v": 6000, "n": 400,
            "cvdDelta": 5000,
        })

        markers = compute_whale_markers(candles, min_notional=100_000, cluster_radius=0)
        marker = next((m for m in markers if m["time"] == 1700000000 + (15 * 60)), None)
        self.assertIsNotNone(marker)
        self.assertFalse(marker["is_buy"], "Blow-off top distribution must be classified as Bearish (red)")

    def test_climax_cluster_suppression_prevents_bead_necklace(self):
        """Multi-bar volume cascades collapse to the single dominant climax bar."""
        candles = []
        for i in range(10):
            candles.append({
                "t": 1700000000 + (i * 60),
                "o": 100, "h": 101, "l": 99, "c": 100,
                "v": 1000, "n": 50,
            })

        # 3 consecutive breakout bars
        candles.append({"t": 1700000000 + (10 * 60), "o": 100, "h": 104, "l": 100, "c": 103, "v": 3000, "n": 120})
        candles.append({"t": 1700000000 + (11 * 60), "o": 103, "h": 110, "l": 102, "c": 109, "v": 8000, "n": 350})
        candles.append({"t": 1700000000 + (12 * 60), "o": 109, "h": 111, "l": 107, "c": 108, "v": 4500, "n": 220})

        # With cluster_radius=2, only the dominant apex bar (index 11) is retained
        clustered = compute_whale_markers(candles, min_notional=100_000, cluster_radius=2)
        times = [m["time"] for m in clustered]
        self.assertIn(1700000000 + (11 * 60), times)
        self.assertNotIn(1700000000 + (10 * 60), times)
        self.assertNotIn(1700000000 + (12 * 60), times)

    def test_cross_language_parity_with_javascript(self):
        """Cross-validates Python implementation against JavaScript engine on real BTC 4H snapshot data."""
        snapshot_path = ROOT / "data" / "candle-snapshot.json.gz"
        if not snapshot_path.exists():
            self.skipTest("candle-snapshot.json.gz not available")

        # Load BTC 4h candles
        with gzip.open(snapshot_path, "rt") as f:
            for line in f:
                if not line.strip():
                    continue
                obj = json.loads(line)
                if obj.get("coin") == "BTC" and obj.get("interval") == "4h":
                    btc_4h = obj
                    break

        candles = []
        for i in range(len(btc_4h["t"])):
            candles.append({
                "t": btc_4h["t"][i],
                "o": float(btc_4h["o"][i]),
                "h": float(btc_4h["h"][i]),
                "l": float(btc_4h["l"][i]),
                "c": float(btc_4h["c"][i]),
                "v": float(btc_4h["v"][i]),
                "n": float(btc_4h["n"][i]) if "n" in btc_4h else 0,
            })

        recent = candles[-200:]
        py_markers = compute_whale_markers(recent)

        # Run JS computeWhaleMarkers on identical input
        js_code = f"""
        const {{ computeWhaleMarkers }} = require('./web/src/chart/whale-markers.js');
        const candles = {json.dumps(recent)};
        const markers = computeWhaleMarkers(candles);
        process.stdout.write(JSON.stringify(markers));
        """
        proc = subprocess.run(["node", "-e", js_code], cwd=str(ROOT), capture_output=True, text=True, check=True)
        js_markers = json.loads(proc.stdout)

        self.assertEqual(len(py_markers), len(js_markers), "Python and JavaScript marker count must match exactly")
        for pm, jm in zip(py_markers, js_markers):
            self.assertEqual(pm["time"], jm["time"])
            self.assertEqual(pm["grade"], jm["grade"])
            self.assertEqual(pm["is_buy"], jm["isBuy"])
            self.assertAlmostEqual(pm["price"], jm["price"], places=4)
            self.assertAlmostEqual(pm["rvol"], jm["rvol"], places=4)

    def test_project_markers_to_display_lower_and_higher_timeframes(self):
        day_start = 1700006400  # Nov 14 00:00:00 UTC
        # 4H marker at 04:00 Nov 14
        marker_4h = [{
            "time": day_start + 14400,
            "price": 52000.0,
            "notional": 2500000.0,
            "grade": 3,
        }]

        # Daily display candles
        daily_candles = [
            {"t": day_start, "o": 50000, "h": 53000, "l": 49500, "c": 52500, "v": 500000},
            {"t": day_start + 86400, "o": 52500, "h": 54000, "l": 52000, "c": 53500, "v": 400000},
        ]

        # 1D projection: must map to day_start (00:00), NOT next day
        proj_daily = project_markers_to_display(marker_4h, [], "4h", daily_candles, "1d")
        self.assertEqual(len(proj_daily), 1)
        self.assertEqual(proj_daily[0]["time"], day_start)
        self.assertEqual(proj_daily[0]["price"], 52000.0)
        self.assertEqual(proj_daily[0]["anchorTime"], day_start + 14400)

        # 8H projection: 04:00 falls into 00:00-08:00
        candles_8h = [
            {"t": day_start, "v": 200000},
            {"t": day_start + 28800, "v": 180000},
        ]
        proj_8h = project_markers_to_display(marker_4h, [], "4h", candles_8h, "8h")
        self.assertEqual(len(proj_8h), 1)
        self.assertEqual(proj_8h[0]["time"], day_start)
        self.assertEqual(proj_8h[0]["price"], 52000.0)

        # 15M projection: finds peak climax bar in [04:00, 08:00)
        t_4h = day_start + 14400
        candles_15m = []
        for i in range(16):
            candles_15m.append({
                "t": t_4h + (i * 900),
                "o": 50000, "h": 50500 if i == 5 else 50100,
                "l": 49900, "c": 50400 if i == 5 else 50000,
                "v": 80000 if i == 5 else 2000,
            })
        proj_15m = project_markers_to_display(marker_4h, [], "4h", candles_15m, "15m")
        self.assertEqual(len(proj_15m), 1)
        self.assertEqual(proj_15m[0]["time"], t_4h + (5 * 900))
        self.assertAlmostEqual(proj_15m[0]["price"], (50500 + 49900 + 50400) / 3.0, places=4)
        self.assertEqual(proj_15m[0]["anchorTime"], t_4h)

        # Cross-language parity verification against JavaScript
        js_code = f"""
        const {{ projectMarkersToDisplay }} = require('./web/src/chart/whale-markers.js');
        const marker = {json.dumps(marker_4h)};
        const daily = {json.dumps(daily_candles)};
        const c15m = {json.dumps(candles_15m)};
        const outDaily = projectMarkersToDisplay(marker, [], '4h', daily, '1d');
        const out15m = projectMarkersToDisplay(marker, [], '4h', c15m, '15m');
        process.stdout.write(JSON.stringify({{ daily: outDaily, c15m: out15m }}));
        """
        proc = subprocess.run(["node", "-e", js_code], cwd=str(ROOT), capture_output=True, text=True, check=True)
        js_out = json.loads(proc.stdout)
        self.assertEqual(proj_daily[0]["time"], js_out["daily"][0]["time"])
        self.assertEqual(proj_daily[0]["price"], js_out["daily"][0]["price"])
        self.assertEqual(proj_15m[0]["time"], js_out["c15m"][0]["time"])
        self.assertAlmostEqual(proj_15m[0]["price"], js_out["c15m"][0]["price"], places=4)

    def test_project_markers_keeps_strongest_signal_per_week(self):
        week_start = 1700438400
        markers = [
            {"time": week_start + 14400, "price": 100, "grade": 1, "peak_score": 1100},
            {"time": week_start + 86400, "price": 110, "grade": 3, "peak_score": 3200},
            {"time": week_start + 2 * 86400, "price": 120, "grade": 2, "peak_score": 2300},
        ]
        weeks = [{"t": week_start}]

        projected = project_markers_to_display(markers, [], "4h", weeks, "1w")
        self.assertEqual(len(projected), 1)
        self.assertEqual(projected[0]["anchorTime"], markers[1]["time"])
        self.assertEqual(projected[0]["price"], 110)


if __name__ == "__main__":
    unittest.main()
