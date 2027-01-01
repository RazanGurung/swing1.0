#!/usr/bin/env python3
"""Optimized Multi-Week Swing Architecture Backtest.
Evaluates the stabilized hierarchy model against the live baseline across:
24h, 48h, 72h, 7d, 14d, 30d, and 60d (2 months).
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
    MAX_FORWARD_BARS,
    HORIZONS,
    ROUND_TRIP_COST_BPS,
    BAR_MS,
    TARGET_COINS,
)

HORIZONS_EXT = dict(HORIZONS)
HORIZONS_EXT["60d"] = 360  # 360 bars of 4h = 60 days (2 months)
MAX_FWD = 360


def run_stabilized_swing_comparison():
    print("=" * 100)
    print("OPTIMIZED MULTI-WEEK SWING ARCHITECTURE: LIVE SERVER 4H CANDLES BACKTEST")
    print("=" * 100)

    coin_candles = {}
    for coin in TARGET_COINS:
        cache_file = DATA_DIR / f"{coin}_4h.json"
        if not cache_file.exists():
            continue
        with open(cache_file, "r") as f:
            data = json.load(f)
        coin_candles[coin] = validate_candles(data)

    models = [
        ("baseline", "Variant 0: Current Live Baseline"),
        ("stabilized_swing", "Variant 7: Stabilized Swing Architecture (Hierarchy + Gating + Confirmation)"),
    ]

    summaries = []

    for model_id, model_name in models:
        results = {h: {"signals": 0, "wins": 0, "returns": [], "mfes": [], "maes": [], "stopped": 0} for h in HORIZONS_EXT}
        flips = 0
        rapid_flips = 0
        last_dir = {}
        last_flip_idx = {}

        for coin, candles in coin_candles.items():
            n = len(candles)
            if n < WARMUP_BARS + MAX_FWD:
                continue

            pv_prefix = [0.0]
            v_prefix = [0.0]
            for c in candles:
                typ = (c["h"] + c["l"] + c["c"]) / 3.0
                pv_prefix.append(pv_prefix[-1] + typ * c["v"])
                v_prefix.append(v_prefix[-1] + c["v"])

            def get_vwap(end_idx: int, lookback: int) -> float:
                start_idx = max(0, end_idx + 1 - lookback)
                vol = v_prefix[end_idx + 1] - v_prefix[start_idx]
                pv = pv_prefix[end_idx + 1] - pv_prefix[start_idx]
                return (pv / vol) if vol > 0 else candles[end_idx]["c"]

            ath = max(c["h"] for c in candles[:WARMUP_BARS])
            atl = min(c["l"] for c in candles[:WARMUP_BARS])
            last_dir[coin] = None
            last_flip_idx[coin] = -999

            for i in range(WARMUP_BARS, n - MAX_FWD):
                bar = candles[i]
                ath = max(ath, bar["h"])
                atl = min(atl, bar["l"])
                px = bar["c"]

                v7 = get_vwap(i, 42)
                v30 = get_vwap(i, 180)
                v90 = get_vwap(i, 540)
                indicators = {
                    "vwap7d": v7,
                    "vwap30d": v30,
                    "vwap90d": v90,
                }

                change_24h = ((px / candles[i - 6]["c"]) - 1.0) * 100.0
                vol_24h = sum(c["c"] * c["v"] for c in candles[i - 5:i + 1])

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
                    now_ms=bar["t"] + BAR_MS,
                )

                if model_id == "stabilized_swing":
                    dist7 = ((px - v7) / v7 * 100.0) if v7 else 0.0
                    dist30 = ((px - v30) / v30 * 100.0) if v30 else 0.0
                    dist90 = ((px - v90) / v90 * 100.0) if v90 else 0.0
                    is_bull_stack = bool(v7 > v30 > v90 and px > v30)
                    is_bear_stack = bool(v7 < v30 < v90 and px < v30)

                    # 1. Remediate 30D & 90D Support / Resistance (Obstacle removed, 2.5% symmetric window)
                    is_testing_30d_sup = bool(0.15 <= dist30 <= 2.5 and change_24h < 2.0 and not is_bear_stack)
                    is_testing_30d_res = bool(-2.5 <= dist30 <= -0.15 and change_24h > -2.0 and not is_bull_stack)
                    is_testing_90d_sup = bool(v90 and 0.15 <= dist90 <= 2.5 and change_24h < 2.0 and not is_bear_stack)
                    is_testing_90d_res = bool(v90 and -2.5 <= dist90 <= -0.15 and change_24h > -2.0 and not is_bull_stack)

                    # 2. Macro Trend Gating: Reject standalone counter-trend signals (don't buy support in a bear stack, don't short resist in a bull stack)
                    if v7 < v30 and opp["archetype"] == Archetypes.VWAP_SUPPORT and not is_testing_90d_sup:
                        opp["setupDirection"] = "neutral"
                    elif v7 > v30 and opp["archetype"] == Archetypes.VWAP_RESIST and not is_testing_90d_res:
                        opp["setupDirection"] = "neutral"

                    # 3. Cluster Straddle Filter: When 7D and 30D are entangled (< 0.35% spread), do not emit directional trades
                    if abs(v7 - v30) / v30 < 0.0035 and opp["archetype"] in (Archetypes.VWAP_SUPPORT, Archetypes.VWAP_RESIST):
                        opp["setupDirection"] = "neutral"

                    # 4. Activate 30D / 90D support & resistance when qualified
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

                    # 5. "Touch vs. Bounce" Confirmation check
                    if opp["archetype"] == Archetypes.VWAP_SUPPORT and bar["c"] > bar["o"] and opp["setupDirection"] == "long":
                        opp["isConfirmed"] = True
                        opp["signalStage"] = SignalStages.EARLY_CONFIRM
                        opp["score"] = min(100, opp["score"] + 6)
                        ref = v30 if abs(dist30) <= 2.5 else v7
                        opp["invalidationPrice"] = min(ref * 0.985, bar["l"] * 0.995)
                    elif opp["archetype"] == Archetypes.VWAP_RESIST and bar["c"] < bar["o"] and opp["setupDirection"] == "short":
                        opp["isConfirmed"] = True
                        opp["signalStage"] = SignalStages.EARLY_CONFIRM
                        opp["score"] = min(100, opp["score"] + 6)
                        ref = v30 if abs(dist30) <= 2.5 else v7
                        opp["invalidationPrice"] = max(ref * 1.015, bar["h"] * 1.005)

                    # 6. Value Pocket recognition (30D < Price < 7D in Bull Stack)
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
        
        summary = {"name": model_name, "flips": flips, "rapid_flips": rapid_flips, "horizons": {}}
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
                "avg_mfe": round(avg_mfe, 2),
                "avg_mae": round(avg_mae, 2),
                "asymmetry": round(asym, 2),
                "stop_out_rate": round(stop_rate, 2),
            }
        summaries.append(summary)

    # Print Side-by-Side Summary
    print("\n" + "=" * 125)
    print(f"{'Holding Horizon':<18} | {'Metric':<16} | {'Baseline (Variant 0)':<25} | {'Stabilized Swing (Variant 7)':<30} | {'Delta / Improvement':<20}")
    print("=" * 125)

    base = summaries[0]["horizons"]
    stab = summaries[1]["horizons"]

    for h_name, h_label in [
        ("24h", "1 Day (24h)"),
        ("48h", "2 Days (48h)"),
        ("72h", "3 Days (72h)"),
        ("7d", "1 Week (7d)"),
        ("14d", "2 Weeks (14d)"),
        ("30d", "1 Month (30d)"),
        ("60d", "2 Months (60d)"),
    ]:
        b = base.get(h_name, {})
        s = stab.get(h_name, {})
        if not b or not s:
            continue
        print(f"[{h_label}]")
        print(f"  {'Signals':<16} | {b['n']:<25} | {s['n']:<30} | {s['n'] - b['n']:+d} ({((s['n']-b['n'])/b['n'])*100:+.1f}%)")
        print(f"  {'Win Rate':<16} | {b['win_rate']:<24}% | {s['win_rate']:<29}% | {s['win_rate'] - b['win_rate']:+.2f}%")
        print(f"  {'Mean Net Return':<16} | {b['mean_ret']:<+24}% | {s['mean_ret']:<+29}% | {s['mean_ret'] - b['mean_ret']:+.3f}%")
        print(f"  {'Profit Factor':<16} | {b['profit_factor']:<25} | {s['profit_factor']:<30} | {s['profit_factor'] - b['profit_factor']:+.3f}")
        print(f"  {'MFE / MAE Asym':<16} | {b['asymmetry']:<24}x | {s['asymmetry']:<29}x | {s['asymmetry'] - b['asymmetry']:+.2f}x")
        print(f"  {'Stop-out Rate':<16} | {b['stop_out_rate']:<24}% | {s['stop_out_rate']:<29}% | {s['stop_out_rate'] - b['stop_out_rate']:+.2f}%")
        print("-" * 125)

    print("\n" + "=" * 90)
    print("SIGNAL STABILITY & DIRECTIONAL FLIPS")
    print("=" * 90)
    print(f"Baseline Flips:       {summaries[0]['flips']} total | {summaries[0]['rapid_flips']} rapid whipsaws (1-2 bars)")
    print(f"Stabilized Flips:     {summaries[1]['flips']} total | {summaries[1]['rapid_flips']} rapid whipsaws (1-2 bars)")
    rapid_delta = summaries[1]['rapid_flips'] - summaries[0]['rapid_flips']
    rapid_pct = (rapid_delta / summaries[0]['rapid_flips']) * 100.0 if summaries[0]['rapid_flips'] else 0.0
    print(f"Rapid Whipsaw Delta:  {rapid_delta:+d} ({rapid_pct:+.1f}%)")


if __name__ == "__main__":
    run_stabilized_swing_comparison()
