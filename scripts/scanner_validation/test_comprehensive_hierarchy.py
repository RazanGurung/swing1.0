import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from scanner_model import classify_opportunity, Archetypes
from backtest_scanner import load_snapshot_histories, validated_candles, net_directional_return

snapshot_path = HERE.parent.parent / "data" / "candle-snapshot.json.gz"
test_coins = ["BTC", "ETH", "SOL", "SUI", "AERO", "ENA", "NEAR", "xyz:SILVER", "xyz:SKHX", "xyz:GOOGL"]
histories, as_of_ms = load_snapshot_histories(snapshot_path, test_coins)

WARMUP = 360

def run_backtest_variant(mode="baseline", deadband_pct=0.0, filter_counter_trend=False, cluster_filter=False):
    total_signals = 0
    flips = 0
    rapid_flips = 0
    returns = []
    wins = 0
    last_dir = {}
    last_flip_idx = {}

    for coin in test_coins:
        if coin not in histories:
            continue
        candles = validated_candles(coin, histories[coin], as_of_ms)
        if len(candles) <= WARMUP + 24:
            continue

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
            for name, b_count in (("vwap30d", 360), ("vwap7d", 84), ("vwap90d", 1080)):
                vol = window_sum(volume_prefix, i, b_count)
                indicators[name] = window_sum(pv_prefix, i, b_count) / vol if vol > 0 else px
            vol_24h = window_sum(notional_prefix, i, 12)
            
            opp = classify_opportunity(
                coin=coin, change_24h=change_24h, current_px=px, mark_px=px,
                day_ntl_vlm=vol_24h, oi=vol_24h * 1.5, funding=0.005, ath=ath, atl=atl,
                active_indicators=indicators, now_ms=bar["t"] + 7200000
            )
            arch = opp["archetype"]
            score = opp["score"]
            if score < 60:
                continue

            direction = 1 if opp["setupDirection"] == "long" else -1 if opp["setupDirection"] == "short" else 0

            # Apply candidate filters
            if deadband_pct > 0.0:
                dist7 = opp["activeIndicators"]["distTo7dPct"]
                dist30 = opp["activeIndicators"]["distTo30dPct"]
                dist90 = opp["activeIndicators"]["distTo90dPct"]
                dists = [d for d in [dist7, dist30, dist90] if d is not None]
                if arch in (Archetypes.VWAP_SUPPORT, Archetypes.VWAP_RESIST):
                    # If price is within deadband of any tested level, demote to neutral
                    if any(abs(d) < deadband_pct for d in dists):
                        direction = 0

            if cluster_filter and arch in (Archetypes.VWAP_SUPPORT, Archetypes.VWAP_RESIST):
                # If 7d and 30d are within 0.40% of each other, it's a tight squeeze zone
                v7 = indicators["vwap7d"]
                v30 = indicators["vwap30d"]
                if v7 > 0 and v30 > 0:
                    spread = abs(v7 - v30) / v30 * 100.0
                    if spread < 0.35:
                        direction = 0

            if filter_counter_trend:
                v7 = indicators["vwap7d"]
                v30 = indicators["vwap30d"]
                # In downtrend (v7 < v30), reject standalone long VWAP support
                if v7 < v30 and arch == Archetypes.VWAP_SUPPORT:
                    direction = 0
                # In uptrend (v7 > v30), reject standalone short VWAP resist
                elif v7 > v30 and arch == Archetypes.VWAP_RESIST:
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
        "mode": mode,
        "signals": total_signals,
        "flips": flips,
        "rapid_flips_1_2_bars": rapid_flips,
        "win_rate_pct": round(wr, 2),
        "mean_net_ret_48h_pct": round(mean_ret, 4),
        "profit_factor": round(pf, 3),
    }

if __name__ == "__main__":
    variants = [
        ("A: Baseline (Raw)", 0.0, False, False),
        ("B: Deadband 0.10%", 0.10, False, False),
        ("C: Deadband 0.15%", 0.15, False, False),
        ("D: Deadband 0.10% + Macro Trend Gating", 0.10, True, False),
        ("E: Deadband 0.15% + Macro Trend Gating", 0.15, True, False),
        ("F: Deadband 0.15% + Macro Gating + Cluster Straddle (<0.35%)", 0.15, True, True),
    ]
    print(f"{'Variant':<45} | {'Signals':<8} | {'Flips':<6} | {'Rapid':<6} | {'WinRate':<7} | {'MeanRet':<9} | {'PF':<6}")
    print("-" * 100)
    for name, db, tr, cl in variants:
        res = run_backtest_variant(mode=name, deadband_pct=db, filter_counter_trend=tr, cluster_filter=cl)
        print(f"{res['mode']:<45} | {res['signals']:<8} | {res['flips']:<6} | {res['rapid_flips_1_2_bars']:<6} | {res['win_rate_pct']:<6}% | {res['mean_net_ret_48h_pct']:<8}% | {res['profit_factor']:<6}")
