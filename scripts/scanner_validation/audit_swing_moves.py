#!/usr/bin/env python3
"""Deep Backtesting Audit: Multi-Week Swing Capture & 2R-3R Risk/Reward Analysis.
Evaluates historical 4h candle data directly from server cache across 10 target coins.
Optimized for capturing 5-10% moves with 2R-3R risk-reward across horizons:
- 1 Day (24h)
- 2 Days (48h)
- 3 Days (72h)
- 1 Week (7d)
- 2 Weeks (14d)  [Core Sweet Spot]
- 1 Month (30d)
- 2 Months (60d)
- 3 Months (90d)  [Max Horizon]
"""

import json
import math
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

HERE = Path(__file__).resolve().parent
DATA_DIR = HERE / "data" / "server_4h_candles"
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from scanner_model import (
    Archetypes,
    SignalStages,
    classify_opportunity,
    DEFAULT_MIN_SCANNER_OI,
    DEFAULT_MIN_SCANNER_VOL,
)
from deep_backtest_server import (
    validate_candles,
    WARMUP_BARS,
    ROUND_TRIP_COST_BPS,
    TARGET_COINS,
)

HORIZONS = {
    "24h": 6,     # 1 Day (6 * 4h)
    "48h": 12,    # 2 Days (12 * 4h)
    "72h": 18,    # 3 Days (18 * 4h)
    "7d":  42,    # 1 Week (42 * 4h)
    "14d": 84,    # 2 Weeks (84 * 4h)
    "30d": 180,   # 1 Month (180 * 4h)
    "60d": 360,   # 2 Months (360 * 4h)
    "90d": 540,   # 3 Months (540 * 4h)
}
MAX_FORWARD_BARS = 540


def run_swing_capture_audit():
    print("=" * 115)
    print("DEEP BACKTESTING AUDIT: 5-10% SWING MOVE CAPTURE & 2R-3R R:R OPTIMIZATION")
    print(f"Target Coins: {', '.join(TARGET_COINS)} | OI Cutoff: ${DEFAULT_MIN_SCANNER_OI / 1e6:.0f}M | Fee: {ROUND_TRIP_COST_BPS:.0f} bps")
    print("=" * 115)

    coin_candles = {}
    for coin in TARGET_COINS:
        cache_file = DATA_DIR / f"{coin}_4h.json"
        if not cache_file.exists():
            continue
        with open(cache_file, "r") as f:
            data = json.load(f)
        coin_candles[coin] = validate_candles(data)

    results = {
        h: {
            "signals": 0,
            "wins": 0,
            "returns": [],
            "mfes": [],
            "maes": [],
            "mfe_5pct_hits": 0,
            "mfe_10pct_hits": 0,
            "target_2r_hits": 0,
            "target_3r_hits": 0,
            "stopped_out": 0,
        }
        for h in HORIZONS
    }

    archetype_breakdown = {}

    flips = 0
    rapid_flips = 0
    last_dir = {}
    last_flip_idx = {}

    for coin, candles in coin_candles.items():
        n = len(candles)
        if n < WARMUP_BARS + MAX_FORWARD_BARS:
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

        for i in range(WARMUP_BARS, n - MAX_FORWARD_BARS):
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
                now_ms=bar["t"] + 4 * 3600 * 1000,
            )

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

            arch = opp.get("archetype", "UNKNOWN")
            arch_stat = archetype_breakdown.setdefault(
                arch,
                {
                    "signals": 0,
                    "wins_14d": 0,
                    "mfe_5pct_14d": 0,
                    "mfe_10pct_14d": 0,
                    "target_2r_14d": 0,
                    "target_3r_14d": 0,
                    "returns_14d": [],
                    "returns_30d": [],
                },
            )
            arch_stat["signals"] += 1

            inv_price = opp.get("invalidationPrice")
            target_2r = opp.get("targetPrice2R") or opp.get("targetPrice")
            target_3r = opp.get("targetPrice3R")

            # Fallback structural stop sizing if not explicitly output
            if not inv_price or inv_price <= 0:
                inv_price = px * 0.975 if direction > 0 else px * 1.025
            if not target_2r or target_2r <= 0:
                risk = abs(px - inv_price)
                target_2r = px + 2.0 * risk if direction > 0 else max(0.0, px - 2.0 * risk)
            if not target_3r or target_3r <= 0:
                risk = abs(px - inv_price)
                target_3r = px + 3.0 * risk if direction > 0 else max(0.0, px - 3.0 * risk)

            for h_name, f_bars in HORIZONS.items():
                future_bar = candles[i + f_bars]
                exit_px = future_bar["c"]
                ret = ((exit_px - px) / px) * 100.0 * direction - (ROUND_TRIP_COST_BPS / 100.0)

                window_bars = candles[i + 1:i + f_bars + 1]

                # MFE / MAE
                if direction > 0:
                    mfe = max(((c["h"] - px) / px) * 100.0 for c in window_bars)
                    mae = min(((c["l"] - px) / px) * 100.0 for c in window_bars)
                    # Stop out check
                    stopped = any(c["l"] <= inv_price for c in window_bars)
                    # 2R / 3R target check before stop
                    hit_2r_before_stop = False
                    hit_3r_before_stop = False
                    for c in window_bars:
                        if c["l"] <= inv_price:
                            break
                        if c["h"] >= target_2r:
                            hit_2r_before_stop = True
                        if c["h"] >= target_3r:
                            hit_3r_before_stop = True
                else:
                    mfe = max(((px - c["l"]) / px) * 100.0 for c in window_bars)
                    mae = min(((px - c["h"]) / px) * 100.0 for c in window_bars)
                    stopped = any(c["h"] >= inv_price for c in window_bars)
                    hit_2r_before_stop = False
                    hit_3r_before_stop = False
                    for c in window_bars:
                        if c["h"] >= inv_price:
                            break
                        if c["l"] <= target_2r:
                            hit_2r_before_stop = True
                        if c["l"] <= target_3r:
                            hit_3r_before_stop = True

                stat = results[h_name]
                stat["signals"] += 1
                stat["returns"].append(ret)
                stat["mfes"].append(mfe)
                stat["maes"].append(mae)
                if ret > 0:
                    stat["wins"] += 1
                if mfe >= 5.0:
                    stat["mfe_5pct_hits"] += 1
                if mfe >= 10.0:
                    stat["mfe_10pct_hits"] += 1
                if hit_2r_before_stop:
                    stat["target_2r_hits"] += 1
                if hit_3r_before_stop:
                    stat["target_3r_hits"] += 1
                if stopped:
                    stat["stopped_out"] += 1

                if h_name == "14d":
                    arch_stat["returns_14d"].append(ret)
                    if ret > 0:
                        arch_stat["wins_14d"] += 1
                    if mfe >= 5.0:
                        arch_stat["mfe_5pct_14d"] += 1
                    if mfe >= 10.0:
                        arch_stat["mfe_10pct_14d"] += 1
                    if hit_2r_before_stop:
                        arch_stat["target_2r_14d"] += 1
                    if hit_3r_before_stop:
                        arch_stat["target_3r_14d"] += 1
                elif h_name == "30d":
                    arch_stat["returns_30d"].append(ret)

    # 1. Performance Table Across Horizons
    print("\n" + "=" * 115)
    print(f"{'Horizon':<15} | {'Signals':<8} | {'Win Rate':<10} | {'Mean Ret':<10} | {'Prof Fact':<10} | {'5% Move':<10} | {'10% Move':<10} | {'2R Hit':<10} | {'3R Hit':<10} | {'Stop-out':<10}")
    print("=" * 115)

    horizon_labels = [
        ("24h", "1 Day (24h)"),
        ("48h", "2 Days (48h)"),
        ("72h", "3 Days (72h)"),
        ("7d",  "1 Week (7d)"),
        ("14d", "2 Weeks (14d)*"),
        ("30d", "1 Month (30d)"),
        ("60d", "2 Months (60d)"),
        ("90d", "3 Months (90d)"),
    ]

    for h_name, label in horizon_labels:
        s = results[h_name]
        n = s["signals"]
        if n == 0:
            continue
        wr = (s["wins"] / n) * 100.0
        mean_ret = sum(s["returns"]) / n
        gw = sum(r for r in s["returns"] if r > 0)
        gl = abs(sum(r for r in s["returns"] if r < 0))
        pf = (gw / gl) if gl > 0 else float("inf")
        pct_5 = (s["mfe_5pct_hits"] / n) * 100.0
        pct_10 = (s["mfe_10pct_hits"] / n) * 100.0
        pct_2r = (s["target_2r_hits"] / n) * 100.0
        pct_3r = (s["target_3r_hits"] / n) * 100.0
        stop_rate = (s["stopped_out"] / n) * 100.0

        print(
            f"{label:<15} | {n:<8} | {wr:>8.2f}% | {mean_ret:>+8.2f}% | {pf:>10.2f} | {pct_5:>8.1f}% | {pct_10:>8.1f}% | {pct_2r:>8.1f}% | {pct_3r:>8.1f}% | {stop_rate:>8.1f}%"
        )
    print("=" * 115)
    print("* Core swing target window: 1 Day to 2 Weeks (up to 3 Months max).")

    # 2. Archetype Hierarchy Breakdown (evaluated at 2 Weeks Core Horizon)
    print("\n" + "=" * 115)
    print("SIGNAL HIERARCHY AUDIT (2-WEEK SWING PERFORMANCE BREAKDOWN)")
    print("=" * 115)
    print(f"{'Archetype':<22} | {'Count':<7} | {'Win Rate':<10} | {'Mean Ret':<10} | {'5% Capture':<12} | {'10% Capture':<12} | {'2R Win Rate':<12} | {'3R Win Rate':<12}")
    print("-" * 115)

    # Sort archetypes by count descending
    sorted_archs = sorted(archetype_breakdown.items(), key=lambda kv: kv[1]["signals"], reverse=True)
    for arch, st in sorted_archs:
        cnt = st["signals"]
        if cnt < 20:
            continue
        wr14 = (st["wins_14d"] / cnt) * 100.0
        mret14 = sum(st["returns_14d"]) / cnt if cnt else 0.0
        c5 = (st["mfe_5pct_14d"] / cnt) * 100.0
        c10 = (st["mfe_10pct_14d"] / cnt) * 100.0
        hit2r = (st["target_2r_14d"] / cnt) * 100.0
        hit3r = (st["target_3r_14d"] / cnt) * 100.0
        print(f"{arch:<22} | {cnt:<7} | {wr14:>8.2f}% | {mret14:>+8.2f}% | {c5:>10.1f}% | {c10:>10.1f}% | {hit2r:>10.1f}% | {hit3r:>10.1f}%")
    print("=" * 115)

    print(f"\nTotal Flips: {flips} | Rapid Whipsaws (1-2 bars): {rapid_flips}")


if __name__ == "__main__":
    run_swing_capture_audit()
