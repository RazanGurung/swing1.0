import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from scanner_model import classify_opportunity, Archetypes
from backtest_scanner import load_snapshot_histories, validated_candles, net_directional_return

coins = ["AERO", "ENA", "BTC", "SOL", "SUI", "NEAR"]
snapshot_path = HERE.parent.parent / "data" / "candle-snapshot.json.gz"
histories, as_of_ms = load_snapshot_histories(snapshot_path, coins)

WARMUP = 360

def run_simulation(use_hierarchy=False, deadband_pct=0.0):
    total_signals = 0
    flips = 0
    rapid_flips = 0
    returns = []
    wins = 0
    last_dir = {}
    last_flip_idx = {}

    for coin in coins:
        candles = validated_candles(coin, histories[coin], as_of_ms)
        pv_prefix, volume_prefix, notional_prefix = [0.0], [0.0], [0.0]
        for bar in candles:
            typical_price = (bar["h"] + bar["l"] + bar["c"]) / 3.0
            pv_prefix.append(pv_prefix[-1] + typical_price * bar["v"])
            volume_prefix.append(volume_prefix[-1] + bar["v"])
            notional_prefix.append(notional_prefix[-1] + bar["c"] * bar["v"])

        def window_sum(prefix, end_index, bars):
            return prefix[end_index + 1] - prefix[end_index + 1 - bars]

        ath = max(b["h"] for b in candles[:WARMUP])
        atl = min(b["l"] for b in candles[:WARMUP])
        last_dir[coin] = None
        last_flip_idx[coin] = -999

        for i in range(WARMUP, len(candles) - 24):
            bar = candles[i]
            ath, atl = max(ath, bar["h"]), min(atl, bar["l"])
            px = bar["c"]
            px_24h_ago = candles[i - 12]["c"]
            change_24h = (px / px_24h_ago - 1.0) * 100.0
            indicators = {}
            for name, b_count in (("vwap30d", 360), ("vwap7d", 84)):
                vol = window_sum(volume_prefix, i, b_count)
                indicators[name] = window_sum(pv_prefix, i, b_count) / vol if vol > 0 else px
            vol_24h = window_sum(notional_prefix, i, 12)
            opp = classify_opportunity(coin=coin, change_24h=change_24h, current_px=px, mark_px=px,
                                       day_ntl_vlm=vol_24h, oi=vol_24h * 1.5, funding=0.005, ath=ath, atl=atl,
                                       active_indicators=indicators, now_ms=bar["t"] + 7200000)
            arch = opp["archetype"]
            score = opp["score"]
            if score < 60:
                continue

            direction = 1 if opp["setupDirection"] == "long" else -1 if opp["setupDirection"] == "short" else 0

            if use_hierarchy:
                dist7 = opp["activeIndicators"]["distTo7dPct"]
                dist30 = opp["activeIndicators"]["distTo30dPct"]
                dist = dist7 if dist7 is not None else dist30
                if arch in (Archetypes.VWAP_SUPPORT, Archetypes.VWAP_RESIST):
                    if dist is not None and abs(dist) < deadband_pct:
                        direction = 0
                    vwap7 = indicators["vwap7d"]
                    vwap30 = indicators["vwap30d"]
                    if vwap7 > vwap30 and arch == Archetypes.VWAP_RESIST:
                        direction = 0
                    elif vwap7 < vwap30 and arch == Archetypes.VWAP_SUPPORT:
                        direction = 0

            if direction != 0:
                curr_d = "long" if direction > 0 else "short"
                if last_dir[coin] and last_dir[coin] != curr_d:
                    flips += 1
                    if i - last_flip_idx[coin] <= 2:
                        rapid_flips += 1
                    last_flip_idx[coin] = i
                last_dir[coin] = curr_d

                ret48 = net_directional_return(px, candles[i + 24]["c"], direction)
                returns.append(ret48)
                if ret48 > 0:
                    wins += 1
                total_signals += 1

    n = len(returns)
    wr = (wins / n * 100) if n else 0
    mean_ret = (sum(returns) / n) if n else 0
    gw = sum(r for r in returns if r > 0)
    gl = abs(sum(r for r in returns if r < 0))
    pf = (gw / gl) if gl > 0 else float("inf")
    return {
        "N": total_signals,
        "Flips": flips,
        "RapidFlips": rapid_flips,
        "WinRate": wr,
        "MeanRet": mean_ret,
        "ProfitFactor": pf,
    }

if __name__ == "__main__":
    b = run_simulation(False, 0.0)
    print("1. Baseline (Raw Zero-Crossing, No Hierarchy):")
    print(f"   Signals: {b['N']} | Flips: {b['Flips']} | Rapid (1-2 bars): {b['RapidFlips']} | Win Rate: {b['WinRate']:.2f}% | Mean Ret: {b['MeanRet']:.3f}% | Profit Factor: {b['ProfitFactor']:.3f}")

    h15 = run_simulation(True, 0.15)
    print("\n2. With 0.15% Deadband + Tier 1 Macro Hierarchy:")
    print(f"   Signals: {h15['N']} | Flips: {h15['Flips']} | Rapid (1-2 bars): {h15['RapidFlips']} | Win Rate: {h15['WinRate']:.2f}% | Mean Ret: {h15['MeanRet']:.3f}% | Profit Factor: {h15['ProfitFactor']:.3f}")

    h20 = run_simulation(True, 0.20)
    print("\n3. With 0.20% Deadband + Tier 1 Macro Hierarchy:")
    print(f"   Signals: {h20['N']} | Flips: {h20['Flips']} | Rapid (1-2 bars): {h20['RapidFlips']} | Win Rate: {h20['WinRate']:.2f}% | Mean Ret: {h20['MeanRet']:.3f}% | Profit Factor: {h20['ProfitFactor']:.3f}")
