#!/usr/bin/env python3
"""Deep Backtesting Harness for PEZ Terminal Scanner Implementation.
Evaluates historical 4h candle data directly from http://localhost:5001/api/chart-candles.
Tests the recommendations from the quantitative audit across retail holding horizons:
24h (1d), 48h (2d), 72h (3d), 7d (1w), 14d (2w), and 30d (1mo).
"""

import copy
import json
import math
import os
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Optional, Tuple
import urllib.request

HERE = Path(__file__).resolve().parent
DATA_DIR = HERE / "data" / "server_4h_candles"
DATA_DIR.mkdir(parents=True, exist_ok=True)

if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from scanner_model import (
    Archetypes,
    SignalStages,
    classify_opportunity,
    compute_letter_grade,
    compute_vwap_from_candles,
    compute_anchored_vwaps,
    compute_volume_profile_from_candles,
    compute_compression_metrics,
    VWAP_DEADBAND_PCT,
)

SERVER_URL = "http://localhost:5001/api/chart-candles"
TARGET_COINS = ["BTC", "ETH", "SOL", "SUI", "AERO", "NEAR", "AVAX", "ENA", "DOGE", "ARB"]
ROUND_TRIP_COST_BPS = 10.0
BAR_MS = 4 * 3600 * 1000  # 4h = 14,400,000 ms

HORIZONS = {
    "24h": 6,     # 6 bars of 4h = 24h
    "48h": 12,    # 12 bars of 4h = 48h
    "72h": 18,    # 18 bars of 4h = 72h
    "7d":  42,    # 42 bars of 4h = 7 days
    "14d": 84,    # 84 bars of 4h = 14 days
    "30d": 180,   # 180 bars of 4h = 30 days
}

WARMUP_BARS = 180  # 30 days warmup for baseline indicators
MAX_FORWARD_BARS = 180


def fetch_4h_candles_from_server(coin: str, days: int = 400) -> List[Dict[str, Any]]:
    """Fetches 4h candles from localhost:5001 or cached file."""
    cache_file = DATA_DIR / f"{coin}_4h.json"
    if cache_file.exists():
        try:
            with open(cache_file, "r") as f:
                data = json.load(f)
                if isinstance(data, list) and len(data) >= 500:
                    return data
        except Exception:
            pass

    now_ms = int(time.time() * 1000)
    start_ms = now_ms - (days * 86400 * 1000)
    body = json.dumps({
        "coin": coin,
        "interval": "4h",
        "startTime": start_ms,
        "endTime": now_ms,
    }).encode("utf-8")

    req = urllib.request.Request(
        SERVER_URL,
        data=body,
        headers={"Content-Type": "application/json"}
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.load(resp)
            if isinstance(data, list) and len(data) > 0:
                with open(cache_file, "w") as f:
                    json.dump(data, f)
                return data
    except Exception as e:
        print(f"Warning: Failed to fetch from server for {coin}: {e}")

    # Fallback to candle-snapshot if available
    snapshot_gz = HERE.parent.parent / "data" / "candle-snapshot.json.gz"
    if snapshot_gz.exists():
        try:
            import gzip
            with gzip.open(snapshot_gz, "rt") as stream:
                _ = json.loads(next(stream))
                for line in stream:
                    row = json.loads(line)
                    if row.get("coin") == coin and row.get("interval") == "4h":
                        columns = ["t", "o", "h", "l", "c", "v"]
                        count = len(row.get("t", []))
                        candles = [{k: row[k][i] for k in columns} for i in range(count)]
                        with open(cache_file, "w") as f:
                            json.dump(candles, f)
                        return candles
        except Exception:
            pass

    return []


def validate_candles(candles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    valid = []
    prev_t = None
    for c in candles:
        t = int(c.get("t") or c.get("time") or 0)
        h = float(c.get("h") or c.get("high") or 0.0)
        l = float(c.get("l") or c.get("low") or 0.0)
        cl = float(c.get("c") or c.get("close") or 0.0)
        o = float(c.get("o") or c.get("open") or 0.0)
        v = float(c.get("v") or c.get("volume") or 0.0)
        if t <= 0 or not all(math.isfinite(x) for x in [h, l, cl, o, v]) or min(h, l, cl, o) <= 0:
            continue
        if prev_t is not None and t <= prev_t:
            continue
        prev_t = t
        valid.append({"t": t, "o": o, "h": h, "l": l, "c": cl, "v": v})
    return valid


def evaluate_opp_custom(
    coin: str,
    bar: Dict[str, Any],
    candles_history: List[Dict[str, Any]],
    indicators: Dict[str, Any],
    variant: str = "baseline",
    ath: float = 0.0,
    atl: float = 0.0,
) -> Dict[str, Any]:
    """Evaluates opportunity using specified variant modifications."""
    px = bar["c"]
    change_24h = ((bar["c"] / candles_history[-7]["c"]) - 1.0) * 100.0 if len(candles_history) >= 7 else 0.0
    vol_24h = sum(c["c"] * c["v"] for c in candles_history[-6:])
    
    # 1. Base classification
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
        compression_candles=candles_history[-31:],
        now_ms=bar["t"] + BAR_MS,
    )

    if variant == "baseline":
        return opp

    # Custom variant logic
    v7 = indicators.get("vwap7d")
    v30 = indicators.get("vwap30d")
    v90 = indicators.get("vwap90d")
    avwap_month = indicators.get("avwapMonth")
    dist7 = ((px - v7) / v7 * 100.0) if (v7 and px > 0) else None
    dist30 = ((px - v30) / v30 * 100.0) if (v30 and px > 0) else None
    dist90 = ((px - v90) / v90 * 100.0) if (v90 and px > 0) else None

    is_bull_stack = bool(v7 and v30 and v90 and v7 > v30 > v90 and px > v30)
    is_bear_stack = bool(v7 and v30 and v90 and v7 < v30 < v90 and px < v30)

    # VARIANT 1: Fix 30D & 90D Support / Resistance Gating
    if variant in ["v1_gating", "v2_bounce", "v3_stops", "v4_pocket", "v5_vcp", "v6_comprehensive"]:
        # Remediated 30D support: remove dist_to_7d_pct < -0.5 blockage, use 2.5% window
        fixed_30d_support = bool(
            dist30 is not None
            and VWAP_DEADBAND_PCT <= dist30 <= 2.5
            and change_24h < 2.0
            and not is_bear_stack
        )
        # Symmetrized 30D resist: use 2.5% window
        fixed_30d_resist = bool(
            dist30 is not None
            and -2.5 <= dist30 <= -VWAP_DEADBAND_PCT
            and change_24h > -2.0
            and not is_bull_stack
        )
        # Remediated 90D support: remove dist_to_7d_pct < -0.5 and dist_to_30d_pct < -0.5
        fixed_90d_support = bool(
            v90 and px > 0
            and VWAP_DEADBAND_PCT <= ((px - v90) / v90 * 100.0) <= 2.5
            and change_24h < 2.0
            and not is_bear_stack
        )
        # Remediated 90D resist
        fixed_90d_resist = bool(
            v90 and px > 0
            and -2.5 <= ((px - v90) / v90 * 100.0) <= -VWAP_DEADBAND_PCT
            and change_24h > -2.0
            and not is_bull_stack
        )

        if fixed_30d_support or fixed_90d_support:
            if opp["archetype"] in [Archetypes.WATCH, Archetypes.EXTENDED, Archetypes.HIGH_TURNOVER]:
                opp["archetype"] = Archetypes.VWAP_SUPPORT
                opp["setupDirection"] = "long"
                opp["score"] = max(opp["score"], 68)
        elif fixed_30d_resist or fixed_90d_resist:
            if opp["archetype"] in [Archetypes.WATCH, Archetypes.EXTENDED, Archetypes.HIGH_TURNOVER]:
                opp["archetype"] = Archetypes.VWAP_RESIST
                opp["setupDirection"] = "short"
                opp["score"] = max(opp["score"], 68)

    # VARIANT 2: "Touch vs. Bounce" Confirmation
    if variant in ["v2_bounce", "v3_stops", "v4_pocket", "v5_vcp", "v6_comprehensive"]:
        # If testing support and current candle closed green (close > open), upgrade to EARLY_CONFIRM
        if opp["archetype"] == Archetypes.VWAP_SUPPORT and bar["c"] > bar["o"]:
            opp["signalStage"] = SignalStages.EARLY_CONFIRM
            opp["signalStageLabel"] = "EARLY CONFIRM"
            opp["isConfirmed"] = True
            opp["isEarlyDca"] = False
            opp["score"] = min(100, opp["score"] + 6)
            support_level = v30 if (dist30 and abs(dist30) <= 2.5) else v7
            opp["invalidationPrice"] = min(support_level * 0.985, bar["l"] * 0.995) if support_level else bar["l"] * 0.99
        elif opp["archetype"] == Archetypes.VWAP_RESIST and bar["c"] < bar["o"]:
            opp["signalStage"] = SignalStages.EARLY_CONFIRM
            opp["signalStageLabel"] = "EARLY CONFIRM"
            opp["isConfirmed"] = True
            opp["isEarlyDca"] = False
            opp["score"] = min(100, opp["score"] + 6)
            resist_level = v30 if (dist30 and abs(dist30) <= 2.5) else v7
            opp["invalidationPrice"] = max(resist_level * 1.015, bar["h"] * 1.005) if resist_level else bar["h"] * 1.01

    # VARIANT 4: 7D/30D Value Pocket Classification
    if variant in ["v4_pocket", "v5_vcp", "v6_comprehensive"]:
        is_in_value_pocket = bool(
            is_bull_stack
            and dist30 is not None and 1.5 < dist30 < 6.0
            and dist7 is not None and dist7 < -0.5
            and change_24h > -3.5
        )
        if is_in_value_pocket and opp["archetype"] == Archetypes.WATCH:
            opp["archetype"] = Archetypes.VWAP_SUPPORT
            opp["setupDirection"] = "long"
            opp["score"] = max(opp["score"], 65)
            opp["signalStage"] = SignalStages.MID_DCA
            opp["signalStageLabel"] = "MID DCA (VALUE POCKET)"

    # VARIANT 5: Directional Volatility Squeeze (VCP)
    if variant in ["v5_vcp", "v6_comprehensive"]:
        if opp["archetype"] == Archetypes.VOL_SQUEEZE:
            if is_bull_stack and dist30 is not None and dist30 >= -0.5:
                opp["setupDirection"] = "long"
                opp["score"] = max(opp["score"], 70)
                opp["signalStage"] = SignalStages.EARLY_DCA
                opp["signalStageLabel"] = "BULL VCP"
            elif is_bear_stack and dist30 is not None and dist30 <= 0.5:
                opp["setupDirection"] = "short"
                opp["score"] = max(opp["score"], 70)
                opp["signalStage"] = SignalStages.EARLY_DCA
                opp["signalStageLabel"] = "BEAR SQUEEZE"

    # VARIANT 3 & 6: Structural Swing Stops Sizing
    if variant in ["v3_stops", "v6_comprehensive"]:
        # Provide volatility-cushioned structural invalidation
        atr_window = [c["h"] - c["l"] for c in candles_history[-14:]]
        atr = sum(atr_window) / len(atr_window) if atr_window else 0.02 * px
        if opp["setupDirection"] == "long":
            ref = opp.get("supportResistanceLevel") or v30 or (px - atr * 1.5)
            opp["invalidationPrice"] = min(px - atr * 1.5, ref * 0.985)
        elif opp["setupDirection"] == "short":
            ref = opp.get("supportResistanceLevel") or v30 or (px + atr * 1.5)
            opp["invalidationPrice"] = max(px + atr * 1.5, ref * 1.015)

    return opp


def run_backtest_simulation(
    coin_data: Dict[str, List[Dict[str, Any]]],
    variant: str = "baseline",
    min_score: int = 60,
) -> Dict[str, Any]:
    """Runs causal bar-by-bar backtest across all coins."""
    results = {h: {"signals": 0, "wins": 0, "returns": [], "mfes": [], "maes": [], "stopped_out": 0} for h in HORIZONS}
    archetype_stats = {}
    flips = 0
    rapid_flips = 0
    last_dir = {}
    last_flip_idx = {}

    for coin, candles in coin_data.items():
        n_bars = len(candles)
        if n_bars < WARMUP_BARS + MAX_FORWARD_BARS:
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

        for i in range(WARMUP_BARS, n_bars - MAX_FORWARD_BARS):
            bar = candles[i]
            ath = max(ath, bar["h"])
            atl = min(atl, bar["l"])
            px = bar["c"]

            indicators = {
                "vwap7d": get_vwap(i, 42),
                "vwap30d": get_vwap(i, 180),
                "vwap90d": get_vwap(i, 540),
            }

            opp = evaluate_opp_custom(
                coin=coin,
                bar=bar,
                candles_history=candles[max(0, i - 180):i + 1],
                indicators=indicators,
                variant=variant,
                ath=ath,
                atl=atl,
            )

            score = opp.get("score", 0)
            if score < min_score:
                continue

            direction = 1 if opp["setupDirection"] == "long" else -1 if opp["setupDirection"] == "short" else 0
            if direction == 0:
                continue

            curr_dir = "long" if direction > 0 else "short"
            if last_dir[coin] and last_dir[coin] != curr_dir:
                flips += 1
                if i - last_flip_idx[coin] <= 2:
                    rapid_flips += 1
                last_flip_idx[coin] = i
            last_dir[coin] = curr_dir

            arch = opp["archetype"]
            arch_stat = archetype_stats.setdefault(arch, {"count": 0, "wins48h": 0, "ret48h": [], "ret7d": [], "ret14d": []})
            arch_stat["count"] += 1

            inv_price = opp.get("invalidationPrice")

            for h_name, f_bars in HORIZONS.items():
                future_bar = candles[i + f_bars]
                exit_px = future_bar["c"]
                ret = ((exit_px - px) / px) * 100.0 * direction - (ROUND_TRIP_COST_BPS / 100.0)

                # Track MFE and MAE across the hold window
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
                    stat["stopped_out"] += 1

                if h_name == "48h":
                    if ret > 0:
                        arch_stat["wins48h"] += 1
                    arch_stat["ret48h"].append(ret)
                elif h_name == "7d":
                    arch_stat["ret7d"].append(ret)
                elif h_name == "14d":
                    arch_stat["ret14d"].append(ret)

    # Compute aggregates
    summary = {
        "variant": variant,
        "flips": flips,
        "rapid_flips": rapid_flips,
        "horizons": {},
        "archetypes": archetype_stats,
    }

    for h_name, stat in results.items():
        n = stat["signals"]
        if n == 0:
            summary["horizons"][h_name] = {"n": 0}
            continue
        wr = (stat["wins"] / n) * 100.0
        mean_ret = sum(stat["returns"]) / n
        avg_mfe = sum(stat["mfes"]) / n
        avg_mae = sum(stat["maes"]) / n
        asym = abs(avg_mfe / avg_mae) if avg_mae != 0 else float("inf")
        gw = sum(r for r in stat["returns"] if r > 0)
        gl = abs(sum(r for r in stat["returns"] if r < 0))
        pf = (gw / gl) if gl > 0 else float("inf")
        stop_rate = (stat["stopped_out"] / n) * 100.0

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

    return summary


def main():
    print("=" * 80)
    print("PEZ SCANNER: HISTORICAL 4H CANDLE BACKTEST ON LOCAL PORT 5001")
    print("=" * 80)

    coin_candles = {}
    for coin in TARGET_COINS:
        print(f"Loading 4h candles for {coin} from server...")
        raw = fetch_4h_candles_from_server(coin, days=450)
        valid = validate_candles(raw)
        coin_candles[coin] = valid
        print(f" -> {coin}: {len(valid)} valid contiguous 4h candles ({len(valid)*4/24:.1f} days)")

    variants = [
        ("baseline", "Variant 0: Current Live Baseline"),
        ("v1_gating", "Variant 1: 30D/90D Support Gating Fix"),
        ("v2_bounce", "Variant 2: Gating Fix + 'Touch vs Bounce' Confirmation"),
        ("v3_stops", "Variant 3: Variant 2 + Structural Swing Stops Sizing"),
        ("v4_pocket", "Variant 4: Variant 3 + 7D/30D Value Pocket Classification"),
        ("v5_vcp", "Variant 5: Variant 4 + Directional Volatility Squeeze (VCP)"),
        ("v6_comprehensive", "Variant 6: Full Comprehensive Hierarchy Model"),
    ]

    all_results = []
    for var_id, var_name in variants:
        print(f"\nRunning simulation: {var_name}...")
        res = run_backtest_simulation(coin_candles, variant=var_id, min_score=60)
        all_results.append((var_name, res))

    # Print Comparative Matrix Across All Holding Horizons
    print("\n" + "=" * 120)
    print("COMPARATIVE PERFORMANCE ACROSS RETAIL HOLDING HORIZONS (1 DAY TO 1 MONTH)")
    print("=" * 120)

    for h_name in ["24h", "48h", "72h", "7d", "14d", "30d"]:
        print(f"\n--- HOLDING HORIZON: {h_name.upper()} ---")
        print(f"{'Variant':<50} | {'Signals':<8} | {'WinRate':<7} | {'MeanNetRet':<11} | {'PF':<6} | {'MFE/MAE':<7} | {'StopOut%':<8}")
        print("-" * 120)
        for var_name, res in all_results:
            h = res["horizons"].get(h_name, {})
            if not h or h.get("n", 0) == 0:
                continue
            print(f"{var_name:<50} | {h['n']:<8} | {h['win_rate']:<6}% | {h['mean_ret']:<+9}% | {h['profit_factor']:<6} | {h['asymmetry']:<6}x | {h['stop_out_rate']:<7}%")

    # Print Stability & False Flips Comparison
    print("\n" + "=" * 90)
    print("SIGNAL STABILITY & DIRECTIONAL FLIP COMPARISON")
    print("=" * 90)
    print(f"{'Variant':<50} | {'Total Flips':<12} | {'Rapid Flips (1-2 bars)':<20}")
    print("-" * 90)
    for var_name, res in all_results:
        print(f"{var_name:<50} | {res['flips']:<12} | {res['rapid_flips']:<20}")

    # Output detailed report as JSON for documentation
    report_file = HERE / "deep_backtest_results.json"
    serializable = []
    for var_name, res in all_results:
        serializable.append({
            "name": var_name,
            "flips": res["flips"],
            "rapid_flips": res["rapid_flips"],
            "horizons": res["horizons"],
        })
    with open(report_file, "w") as f:
        json.dump(serializable, f, indent=2)
    print(f"\nDetailed JSON results saved to: {report_file}")


if __name__ == "__main__":
    main()
