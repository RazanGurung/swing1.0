#!/usr/bin/env python3
"""Deep Backtesting of Standard Deviation & Volatility Bands.
Investigates whether utilizing volume-weighted standard deviation (σ)
and moving average bands (Bollinger/RVWAP bands) enhances signal quality,
win rate, net returns, and stop-out survivability across 1d to 60d retail holds.
"""

import json
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
DATA_DIR = HERE / "data" / "server_4h_candles"
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from scanner_model import (
    Archetypes,
    SignalStages,
    classify_opportunity,
    VWAP_DEADBAND_PCT,
)
from deep_backtest_server import (
    validate_candles,
    WARMUP_BARS,
    HORIZONS,
    ROUND_TRIP_COST_BPS,
    BAR_MS,
    TARGET_COINS,
)

HORIZONS_EXT = dict(HORIZONS)
HORIZONS_EXT["60d"] = 360  # 360 bars = 60 days (2 months)
MAX_FWD = 360


def run_standard_deviation_backtest():
    print("=" * 110)
    print("STANDARD DEVIATION & MOVING AVERAGE BANDS: DEEP BACKTESTING VERIFICATION")
    print("Dataset: 45,000+ Continuous 4H Candles from Local Server (Port 5001) across 10 Markets")
    print("=" * 110)

    coin_candles = {}
    for coin in TARGET_COINS:
        cache_file = DATA_DIR / f"{coin}_4h.json"
        if not cache_file.exists():
            continue
        with open(cache_file, "r") as f:
            data = json.load(f)
        coin_candles[coin] = validate_candles(data)

    # Define the comparative models
    variants = [
        ("v0_baseline", "Variant 0: Current Live Baseline (Static % & Heuristic)", False, False, False, False, False),
        ("v1_stabilized", "Variant 1: Stabilized Swing Architecture (Fixed 2.5% Window + Macro Gating)", True, False, False, False, False),
        ("v2_sigma_gating", "Variant 2: σ-Normalized Level Retests (Z-score: 0.05σ to 0.75σ)", True, True, False, False, False),
        ("v3_sigma_stops", "Variant 3: σ-Adaptive Invalidation Stops (Level ± 0.6σ)", True, False, True, False, False),
        ("v4_band_walk", "Variant 4: +1σ Bullish Band Walk Entries in Macro Bull Stack", True, False, False, True, False),
        ("v5_sigma_climax", "Variant 5: Multi-Sigma Climax Mean-Reversion (±2.0σ Exhaustion)", True, False, False, False, True),
        ("v6_full_sigma", "Variant 6: Fully Integrated σ-Enhanced System (Z-gating + σ-stops + Band Walk + Climax)", True, True, True, True, True),
    ]

    all_summaries = []

    for var_id, var_name, use_stabilized, use_sigma_gating, use_sigma_stops, use_band_walk, use_sigma_climax in variants:
        results = {h: {"signals": 0, "wins": 0, "returns": [], "mfes": [], "maes": [], "stopped": 0} for h in HORIZONS_EXT}
        flips = 0
        rapid_flips = 0
        last_dir = {}
        last_flip_idx = {}

        for coin, candles in coin_candles.items():
            n = len(candles)
            if n < WARMUP_BARS + MAX_FWD:
                continue

            # Precalculate prefix sums for O(1) Rolling VWAP, Variance, and σ
            # S_v: sum of volume
            # S_pv: sum of typical_price * volume
            # S_p2v: sum of typical_price^2 * volume
            pv_prefix = [0.0]
            p2v_prefix = [0.0]
            v_prefix = [0.0]
            c_prefix = [0.0]
            c2_prefix = [0.0]

            for c in candles:
                typ = (c["h"] + c["l"] + c["c"]) / 3.0
                vol = c["v"]
                cl = c["c"]
                pv_prefix.append(pv_prefix[-1] + typ * vol)
                p2v_prefix.append(p2v_prefix[-1] + (typ ** 2) * vol)
                v_prefix.append(v_prefix[-1] + vol)
                c_prefix.append(c_prefix[-1] + cl)
                c2_prefix.append(c2_prefix[-1] + (cl ** 2))

            def get_vwap_and_sigma(end_idx: int, lookback: int):
                start_idx = max(0, end_idx + 1 - lookback)
                vol = v_prefix[end_idx + 1] - v_prefix[start_idx]
                if vol <= 0:
                    px = candles[end_idx]["c"]
                    return px, 0.0, 0.0
                pv = pv_prefix[end_idx + 1] - pv_prefix[start_idx]
                p2v = p2v_prefix[end_idx + 1] - p2v_prefix[start_idx]
                vwap = pv / vol
                var = max(0.0, (p2v / vol) - (vwap ** 2))
                sigma = math.sqrt(var)
                sigma_pct = (sigma / vwap * 100.0) if vwap > 0 else 0.0
                return vwap, sigma, sigma_pct

            ath = max(c["h"] for c in candles[:WARMUP_BARS])
            atl = min(c["l"] for c in candles[:WARMUP_BARS])
            last_dir[coin] = None
            last_flip_idx[coin] = -999

            for i in range(WARMUP_BARS, n - MAX_FWD):
                bar = candles[i]
                ath = max(ath, bar["h"])
                atl = min(atl, bar["l"])
                px = bar["c"]

                v7, sig7, sig7_pct = get_vwap_and_sigma(i, 42)
                v30, sig30, sig30_pct = get_vwap_and_sigma(i, 180)
                v90, sig90, sig90_pct = get_vwap_and_sigma(i, 540)

                indicators = {
                    "vwap7d": v7,
                    "vwap30d": v30,
                    "vwap90d": v90,
                }

                change_24h = ((px / candles[i - 6]["c"]) - 1.0) * 100.0
                vol_24h = sum(c["c"] * c["v"] for c in candles[i - 5:i + 1])

                # Pass explicit 30D VWAP Bands if standard deviations are active
                vwap_bands_param = None
                if use_sigma_gating or use_sigma_stops or use_band_walk or use_sigma_climax:
                    vwap_bands_param = {
                        "upperInner": v30 + sig30,
                        "lowerInner": v30 - sig30,
                        "upperOuter": v30 + 2.0 * sig30,
                        "lowerOuter": v30 - 2.0 * sig30,
                    }

                opp = classify_opportunity(
                    coin=coin,
                    change_24h=change_24h,
                    current_px=px,
                    mark_px=px,
                    day_ntl_vlm=vol_24h,
                    oi=vol_24h * 1.5,
                    funding=0.005,
                    ath=ath,
                    atl=atl,
                    active_indicators=indicators,
                    compression_candles=candles[max(0, i - 30):i + 1],
                    vwap_bands=vwap_bands_param,
                    now_ms=bar["t"] + BAR_MS,
                )

                if use_stabilized:
                    dist7 = ((px - v7) / v7 * 100.0) if v7 else 0.0
                    dist30 = ((px - v30) / v30 * 100.0) if v30 else 0.0
                    dist90 = ((px - v90) / v90 * 100.0) if v90 else 0.0
                    is_bull_stack = bool(v7 > v30 > v90 and px > v30)
                    is_bear_stack = bool(v7 < v30 < v90 and px < v30)

                    # Compute Z-scores relative to rolling standard deviation
                    z30 = ((px - v30) / sig30) if sig30 > 0 else 0.0
                    z7 = ((px - v7) / sig7) if sig7 > 0 else 0.0

                    if use_sigma_gating:
                        # Gating using Volatility-Normalized Z-scores
                        # Instead of rigid ±2.5%, we use [0.05σ, 0.85σ]
                        is_testing_30d_sup = bool(0.05 <= z30 <= 0.85 and change_24h < 2.5 and not is_bear_stack)
                        is_testing_30d_res = bool(-0.85 <= z30 <= -0.05 and change_24h > -2.5 and not is_bull_stack)
                        is_testing_90d_sup = bool(v90 and sig90 > 0 and 0.05 <= ((px - v90) / sig90) <= 0.85 and change_24h < 2.5 and not is_bear_stack)
                        is_testing_90d_res = bool(v90 and sig90 > 0 and -0.85 <= ((px - v90) / sig90) <= -0.05 and change_24h > -2.5 and not is_bull_stack)
                    else:
                        # Fixed percentage window
                        is_testing_30d_sup = bool(0.15 <= dist30 <= 2.5 and change_24h < 2.0 and not is_bear_stack)
                        is_testing_30d_res = bool(-2.5 <= dist30 <= -0.15 and change_24h > -2.0 and not is_bull_stack)
                        is_testing_90d_sup = bool(v90 and 0.15 <= dist90 <= 2.5 and change_24h < 2.0 and not is_bear_stack)
                        is_testing_90d_res = bool(v90 and -2.5 <= dist90 <= -0.15 and change_24h > -2.0 and not is_bull_stack)

                    # Macro Trend Gating: Reject standalone counter-trend signals
                    if v7 < v30 and opp["archetype"] == Archetypes.VWAP_SUPPORT and not is_testing_90d_sup:
                        opp["setupDirection"] = "neutral"
                    elif v7 > v30 and opp["archetype"] == Archetypes.VWAP_RESIST and not is_testing_90d_res:
                        opp["setupDirection"] = "neutral"

                    # Cluster Straddle Filter: When 7D and 30D are entangled (< 0.35% spread), neutral
                    if abs(v7 - v30) / v30 < 0.0035 and opp["archetype"] in (Archetypes.VWAP_SUPPORT, Archetypes.VWAP_RESIST):
                        opp["setupDirection"] = "neutral"

                    # Activate 30D / 90D support & resistance when qualified
                    if is_testing_30d_sup or is_testing_90d_sup:
                        if opp["archetype"] in (Archetypes.WATCH, Archetypes.EXTENDED, Archetypes.HIGH_TURNOVER):
                            opp["archetype"] = Archetypes.VWAP_SUPPORT
                            opp["setupDirection"] = "long"
                            opp["score"] = max(opp["score"], 70)
                    elif is_testing_30d_res or is_testing_90d_res:
                        if opp["archetype"] in (Archetypes.WATCH, Archetypes.EXTENDED, Archetypes.HIGH_TURNOVER):
                            opp["archetype"] = Archetypes.VWAP_RESIST
                            opp["setupDirection"] = "short"
                            opp["score"] = max(opp["score"], 70)

                    # Touch vs. Bounce Confirmation check
                    if opp["archetype"] == Archetypes.VWAP_SUPPORT and bar["c"] > bar["o"] and opp["setupDirection"] == "long":
                        opp["isConfirmed"] = True
                        opp["signalStage"] = SignalStages.EARLY_CONFIRM
                        opp["score"] = min(100, opp["score"] + 6)
                        ref = v30 if abs(dist30) <= 2.5 else v7
                        if use_sigma_stops and sig30 > 0:
                            # Invalidation placed 0.65σ beneath defended level
                            opp["invalidationPrice"] = min(ref - (0.65 * sig30), bar["l"] * 0.995)
                        else:
                            opp["invalidationPrice"] = min(ref * 0.985, bar["l"] * 0.995)
                    elif opp["archetype"] == Archetypes.VWAP_RESIST and bar["c"] < bar["o"] and opp["setupDirection"] == "short":
                        opp["isConfirmed"] = True
                        opp["signalStage"] = SignalStages.EARLY_CONFIRM
                        opp["score"] = min(100, opp["score"] + 6)
                        ref = v30 if abs(dist30) <= 2.5 else v7
                        if use_sigma_stops and sig30 > 0:
                            opp["invalidationPrice"] = max(ref + (0.65 * sig30), bar["h"] * 1.005)
                        else:
                            opp["invalidationPrice"] = max(ref * 1.015, bar["h"] * 1.005)

                    # +1σ Bullish Band Walk Entry (Variant 4 & 6)
                    # In a macro bull stack, test of +1.0σ band (v30 + sig30) serves as dynamic support
                    if use_band_walk and is_bull_stack:
                        upper_1sig = v30 + sig30
                        dist_to_1sig = ((px - upper_1sig) / upper_1sig) * 100.0
                        # Price resting right on top of +1σ band (+0.1% to +1.2%)
                        if 0.10 <= dist_to_1sig <= 1.2 and bar["c"] > bar["o"] and opp["setupDirection"] in ("neutral", "long"):
                            opp["archetype"] = Archetypes.VWAP_SUPPORT
                            opp["setupDirection"] = "long"
                            opp["score"] = max(opp["score"], 72)
                            opp["signalStage"] = SignalStages.MID_CONFIRM
                            if use_sigma_stops:
                                opp["invalidationPrice"] = min(upper_1sig - (0.5 * sig30), bar["l"] * 0.995)
                            else:
                                opp["invalidationPrice"] = min(upper_1sig * 0.985, bar["l"] * 0.995)

                    # Multi-Sigma Climax Mean-Reversion (Variant 5 & 6)
                    # If price extends >= 2.2σ away from 30D VWAP with an exhaustion reversal candle
                    if use_sigma_climax:
                        if z30 <= -2.2 and bar["c"] > bar["o"] and bar["l"] == min(c["l"] for c in candles[max(0, i - 12):i + 1]):
                            opp["archetype"] = Archetypes.CLIMAX_BOTTOM
                            opp["setupDirection"] = "long"
                            opp["score"] = max(opp["score"], 76)
                            opp["signalStage"] = SignalStages.EARLY_DCA
                            opp["invalidationPrice"] = bar["l"] * 0.985
                        elif z30 >= 2.2 and bar["c"] < bar["o"] and bar["h"] == max(c["h"] for c in candles[max(0, i - 12):i + 1]):
                            opp["archetype"] = Archetypes.CLIMAX_TOP
                            opp["setupDirection"] = "short"
                            opp["score"] = max(opp["score"], 76)
                            opp["signalStage"] = SignalStages.EARLY_DCA
                            opp["invalidationPrice"] = bar["h"] * 1.015

                    # Value Pocket recognition (30D < Price < 7D in Bull Stack)
                    if is_bull_stack and 1.5 <= dist30 <= 5.5 and dist7 <= -0.5 and change_24h > -3.0 and opp["setupDirection"] == "neutral":
                        opp["archetype"] = Archetypes.VWAP_SUPPORT
                        opp["setupDirection"] = "long"
                        opp["score"] = max(opp["score"], 66)
                        opp["signalStage"] = SignalStages.MID_DCA

                score = opp.get("score", 0)
                if score < 60:
                    continue

                direction = 1 if opp.get("setupDirection") == "long" else -1 if opp.get("setupDirection") == "short" else 0
                if direction == 0:
                    continue

                curr_dir = "long" if direction > 0 else "short"
                if last_dir[coin] and last_dir[coin] != curr_dir:
                    flips += 1
                    if i - last_flip_idx[coin] <= 2:
                        rapid_flips += 1
                    last_flip_idx[coin] = i
                last_dir[coin] = curr_dir

                inv_price = opp.get("invalidationPrice")

                for h_name, f_bars in HORIZONS_EXT.items():
                    exit_px = candles[i + f_bars]["c"]
                    ret = ((exit_px - px) / px) * 100.0 * direction - (ROUND_TRIP_COST_BPS / 100.0)

                    window_bars = candles[i + 1:i + f_bars + 1]
                    if direction > 0:
                        mfe = max(((c["h"] - px) / px) * 100.0 for c in window_bars)
                        mae = min(((c["l"] - px) / px) * 100.0 for c in window_bars)
                        stopped = bool(inv_price and any(c["l"] <= inv_price for c in window_bars))
                    else:
                        mfe = max(((px - c["l"]) / px) * 100.0 for c in window_bars)
                        mae = min(((px - c["h"]) / px) * 100.0 for c in window_bars)
                        stopped = bool(inv_price and any(c["h"] >= inv_price for c in window_bars))

                    stat = results[h_name]
                    stat["signals"] += 1
                    stat["returns"].append(ret)
                    stat["mfes"].append(mfe)
                    stat["maes"].append(mae)
                    if ret > 0:
                        stat["wins"] += 1
                    if stopped:
                        stat["stopped"] += 1

            # End of coin loop

        summary = {"id": var_id, "name": var_name, "flips": flips, "rapid_flips": rapid_flips, "horizons": {}}
        for h_name, stat in results.items():
            n = stat["signals"]
            if n == 0:
                continue
            wr = (stat["wins"] / n) * 100.0
            mean_ret = sum(stat["returns"]) / n
            gw = sum(r for r in stat["returns"] if r > 0)
            gl = abs(sum(r for r in stat["returns"] if r < 0))
            pf = (gw / gl) if gl > 0 else float("inf")
            avg_mfe = sum(stat["mfes"]) / n
            avg_mae = sum(stat["maes"]) / n
            asym = abs(avg_mfe / avg_mae) if avg_mae != 0 else float("inf")
            stop_rate = (stat["stopped"] / n) * 100.0

            summary["horizons"][h_name] = {
                "n": n,
                "win_rate": round(wr, 2),
                "mean_ret": round(mean_ret, 3),
                "profit_factor": round(pf, 3),
                "mfe_mae_ratio": round(asym, 2),
                "stop_out_rate": round(stop_rate, 2),
            }
        all_summaries.append(summary)

    # Output detailed comparative table across 14d, 30d, 60d
    print("\n" + "=" * 115)
    print(f"{'Model Variant':<45} | {'Horizon':<6} | {'Signals':<7} | {'Win Rate':<8} | {'Mean Net Ret':<12} | {'PF':<6} | {'Stop-Out':<8}")
    print("=" * 115)

    key_horizons = ["7d", "14d", "30d", "60d"]
    for summary in all_summaries:
        print(f"--- {summary['name']} ---")
        for h in key_horizons:
            data = summary["horizons"].get(h, {})
            print(f"{'':<45} | {h:<6} | {data.get('n', 0):<7} | {data.get('win_rate', 0):>6.2f}% | {data.get('mean_ret', 0):>+10.3f}% | {data.get('profit_factor', 0):>5.3f} | {data.get('stop_out_rate', 0):>6.2f}%")
        print("-" * 115)

    # Save to JSON
    out_file = HERE / "standard_deviation_backtest_results.json"
    with open(out_file, "w") as f:
        json.dump(all_summaries, f, indent=2)
    print(f"\nDetailed JSON results saved to: {out_file}")


if __name__ == "__main__":
    run_standard_deviation_backtest()
