"""
Reference Mathematical Model for On-Chart Liquidation Clusters.

Faithfully implements the dual-engine architecture:
1. Structural swing pivots & estimated leverage liquidation pools (50x, 25x, 10x)
   derived from volume accumulation nodes, with exponential time decay and mitigation tracking.
2. Confirmed real-time exchange liquidations with high-conviction weighting.
3. Spatial density clustering with marginal rate saturation.
4. Balanced top-N ladder partitioning (resistance above, support below).
5. Cumulative liquidity heatmap profile.

Stdlib-only (Python 3.9+).
"""

import math
from typing import Any, Dict, List, Optional, Tuple, Union

DEFAULT_CLUSTER_OPTIONS = {
    "clusterThresholdPct": 0.003,      # 0.3% price grouping tolerance
    "maxClusters": 10,                 # Up to 5 resistance & 5 support
    "minNotional": 5000.0,             # Minimum USD notional floor
    "swingRadius": 4,                  # Pivot detection radius (bars on each side)
    "lookbackBars": 120,               # Fallback bars window
    "lookbackHorizonSec": 21 * 86400,  # 21 days fixed lookback horizon
    "includeEstimated": True,          # Estimate leverage liquidations from volume structure
    "includeConfirmed": True,          # Merge real-time confirmed exchange liquidations
    "includeSwept": True,              # Retain swept zones with clearTime
    "leverageTiers": (50, 25, 10),     # Standard crypto perp leverage tiers
    "showHeatmap": True,
}

LEVERAGE_DISTANCES = {
    50: 0.018,  # ~1.8% distance for 50x
    25: 0.038,  # ~3.8% distance for 25x
    10: 0.095,  # ~9.5% distance for 10x
}

LEVERAGE_SHARE = {
    50: 0.15,  # 15% high leverage near price
    25: 0.30,  # 30% intermediate leverage
    10: 0.55,  # 55% macro structural leverage
}

TURNOVER_TO_OI_RATIO = 0.05       # 5% of candle turnover represents resting open interest
POSITION_HALF_LIFE_SEC = 72 * 3600  # 72 hours half-life position decay


def normalize_timestamp(time_val: Any) -> int:
    """Normalizes any unix timestamp (seconds or milliseconds) to integer seconds."""
    try:
        raw = float(time_val or 0)
    except (TypeError, ValueError):
        return 0
    if not math.isfinite(raw) or raw <= 0:
        return 0
    return int(raw // 1000) if raw >= 100_000_000_000 else int(raw)


def position_time_decay(candle_time: Any, reference_time: Any) -> float:
    """
    Computes exponential half-life decay of open interest over time.
    Half-life: 72 hours (259,200s). Clamped between asymptotic floor of 0.05 and 1.0.
    """
    c_time = normalize_timestamp(candle_time)
    r_time = normalize_timestamp(reference_time)
    if c_time <= 0 or r_time <= 0 or r_time <= c_time:
        return 1.0
    age_sec = r_time - c_time
    decay = math.exp((-0.69315 * age_sec) / POSITION_HALF_LIFE_SEC)
    return max(0.05, min(1.0, decay))


def infer_bar_seconds_from_candles(candles: List[Dict[str, Any]], timeframe: str = "") -> int:
    """Infers candle duration in seconds from candle timestamps, falling back to timeframe string."""
    tf_map = {
        "1m": 60,
        "3m": 180,
        "5m": 300,
        "15m": 900,
        "30m": 1800,
        "1h": 3600,
        "2h": 7200,
        "4h": 14400,
        "8h": 28800,
        "12h": 43200,
        "1d": 86400,
        "1D": 86400,
        "1w": 604800,
        "1W": 604800,
        "1M": 2592000,
    }
    if isinstance(candles, list) and len(candles) >= 2:
        last = normalize_timestamp(candles[-1].get("t"))
        prev = normalize_timestamp(candles[-2].get("t"))
        if last > prev:
            return last - prev
    return tf_map.get(timeframe, 7200)


def resample_candles_to_2h(candles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Resamples candles with resolution <= 2h into canonical 2-hour OHLCV buckets.
    Guarantees cross-timeframe invariance.
    """
    rows = [b for b in candles if isinstance(b, dict)]
    if not rows:
        return []
    bar_sec = infer_bar_seconds_from_candles(rows)
    if bar_sec >= 7200:
        return rows

    buckets: Dict[int, Dict[str, Any]] = {}
    for b in rows:
        t_sec = normalize_timestamp(b.get("t"))
        if t_sec <= 0:
            continue
        try:
            o = float(b.get("o"))
            h = float(b.get("h"))
            l = float(b.get("l"))
            c = float(b.get("c"))
            v = float(b.get("v") or 0.0)
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(o) and math.isfinite(h) and math.isfinite(l) and math.isfinite(c)):
            continue

        bucket_open = (t_sec // 7200) * 7200
        if bucket_open not in buckets:
            buckets[bucket_open] = {
                "t": bucket_open * 1000,
                "T": (bucket_open + 7200) * 1000 - 1,
                "i": "2h",
                "o": o,
                "h": h,
                "l": l,
                "c": c,
                "v": v,
                "firstT": t_sec,
                "lastT": t_sec,
            }
        else:
            b_obj = buckets[bucket_open]
            if t_sec < b_obj["firstT"]:
                b_obj["o"] = o
                b_obj["firstT"] = t_sec
            if t_sec >= b_obj["lastT"]:
                b_obj["c"] = c
                b_obj["lastT"] = t_sec
            b_obj["h"] = max(b_obj["h"], h)
            b_obj["l"] = min(b_obj["l"], l)
            b_obj["v"] += v

    return sorted(buckets.values(), key=lambda x: x["t"])


def format_notional_compact(val: Union[int, float]) -> str:
    """Formats USD notional into compact readable string badge: $500, $25k, $12.4M, $2.5B."""
    try:
        n = float(val or 0)
    except (TypeError, ValueError):
        return "$0"
    if not math.isfinite(n) or n <= 0:
        return "$0"
    if n >= 1_000_000_000:
        b = n / 1_000_000_000
        return f"${round(b)}B" if b >= 100 else f"${b:.1f}B"
    if n >= 1_000_000:
        m = n / 1_000_000
        return f"${round(m)}M" if m >= 100 else f"${m:.1f}M"
    if n >= 1_000:
        return f"${round(n / 1_000)}k"
    return f"${round(n)}"


def select_closed_candles(
    candles: List[Dict[str, Any]], timeframe: str = "", now_ms: Optional[float] = None
) -> List[Dict[str, Any]]:
    """Returns only closed candles strictly omitting the live forming bar."""
    if not candles:
        return []
    tf_ms = {
        "1m": 60_000,
        "3m": 180_000,
        "5m": 300_000,
        "15m": 900_000,
        "30m": 1800_000,
        "1h": 3600_000,
        "2h": 7200_000,
        "4h": 14400_000,
        "8h": 28800_000,
        "12h": 43200_000,
        "1d": 86400_000,
        "1D": 86400_000,
        "1w": 604800_000,
        "1W": 604800_000,
        "1M": 2592000_000,
    }

    if now_ms is not None:
        now = float(now_ms)
        closed = []
        for c in candles:
            t = float(c.get("t", 0))
            t_close = float(c.get("T", 0))
            if t_close <= 0:
                dur = tf_ms.get(timeframe or c.get("i", ""), 7200_000)
                t_close = t + dur
            if t_close <= now:
                closed.append(c)
        return closed

    # If no explicit now_ms provided, omit the last candle as the live forming candle
    return candles[:-1] if len(candles) > 1 else candles


def select_balanced_ladder(
    cluster_list: List[Dict[str, Any]],
    max_count: int = 5,
    cur_px: float = 0.0,
    is_short: bool = True,
) -> List[Dict[str, Any]]:
    """
    Selects balanced leverage ladder avoiding tier crowding.
    Prioritizes:
    1. Top confirmed execution or structural swing pool
    2. Nearest 50x (immediate cascade risk)
    3. Nearest 25x (mid leverage)
    4. Highest remaining notional
    5. Most recent swept/cleared levels if slots remain
    """
    lst = list(cluster_list) if isinstance(cluster_list, list) else []
    if len(lst) <= max_count:
        return sorted(lst, key=lambda c: (1 if c.get("cleared") else 0, -c.get("notional", 0)))

    active = [c for c in lst if not c.get("cleared")]
    cleared = [c for c in lst if c.get("cleared")]

    # Sort active clusters by distance from current price
    active.sort(key=lambda c: (c.get("price", 0) - cur_px) if is_short else (cur_px - c.get("price", 0)))

    selected: List[Dict[str, Any]] = []
    selected_ids = set()

    # 1. Prioritize top confirmed execution or structural swing pool
    pool_or_conf = next((c for c in active if c.get("confirmed") or c.get("isPool")), None)
    if pool_or_conf:
        selected.append(pool_or_conf)
        selected_ids.add(pool_or_conf["id"])

    # 2. Select nearest 50x
    nearest_50 = next((c for c in active if c.get("leverageTier") == 50 and c["id"] not in selected_ids), None)
    if nearest_50:
        selected.append(nearest_50)
        selected_ids.add(nearest_50["id"])

    # 3. Select nearest 25x
    nearest_25 = next((c for c in active if c.get("leverageTier") == 25 and c["id"] not in selected_ids), None)
    if nearest_25:
        selected.append(nearest_25)
        selected_ids.add(nearest_25["id"])

    # 4. Fill remaining active slots by highest notional
    remaining_active = [c for c in active if c["id"] not in selected_ids]
    remaining_active.sort(key=lambda c: -c.get("notional", 0))
    for c in remaining_active:
        if len(selected) >= max_count:
            break
        selected.append(c)
        selected_ids.add(c["id"])

    # 5. If slots remain, fill with most recent cleared clusters
    if len(selected) < max_count:
        cleared.sort(key=lambda c: -(c.get("clearTime") or 0))
        for c in cleared:
            if len(selected) >= max_count:
                break
            selected.append(c)
            selected_ids.add(c["id"])

    return sorted(selected, key=lambda c: (1 if c.get("cleared") else 0, -c.get("notional", 0)))


def compute_liquidation_clusters(
    liquidations: Optional[List[Dict[str, Any]]] = None,
    coin: str = "",
    options: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """
    Main clustering calculation engine.
    Matches web/src/chart/liquidation-clusters.js exactly.
    """
    opts = dict(DEFAULT_CLUSTER_OPTIONS)
    if options:
        opts.update(options)

    target_coin = str(coin or "").upper()
    candidates: List[Dict[str, Any]] = []

    # --- 1. Confirmed Live Liquidation Events ---
    if opts.get("includeConfirmed", True) and isinstance(liquidations, list) and liquidations:
        for liq in liquidations:
            if not isinstance(liq, dict):
                continue
            c = str(liq.get("coin", "")).upper()
            if target_coin and c != target_coin:
                continue

            try:
                px = float(liq.get("px", 0))
            except (TypeError, ValueError):
                continue
            if not math.isfinite(px) or px <= 0:
                continue

            sz = float(liq.get("sz") or 0.0)
            raw_val = float(liq.get("value") or 0.0)
            notional = raw_val if (math.isfinite(raw_val) and raw_val > 0) else (px * sz)

            side_raw = str(liq.get("side", "")).upper()
            # 'B' / 'BUY' = forced buy-to-close = short liquidation
            # 'A' / 'SELL' / 'S' = forced sell-to-close = long liquidation
            is_short = side_raw in ("B", "BUY")

            candidates.append({
                "price": px,
                "notional": max(float(opts["minNotional"]), notional),
                "side": "short" if is_short else "long",
                "count": 1,
                "confirmed": True,
                "isPool": False,
                "leverageTier": None,
                "time": normalize_timestamp(liq.get("time")),
                "clearTime": None,
                "cleared": False,
                "source": "execution",
            })

    # --- 2. Market Structure & Estimated Leverage Liquidation Pools ---
    raw_candles = opts.get("candles") or []
    working_candles = raw_candles
    working_tf = opts.get("timeframe", "")

    if opts.get("canonicalCandles") and len(opts["canonicalCandles"]) > 0:
        working_candles = opts["canonicalCandles"]
        working_tf = "2h"
    elif opts.get("resample", True) and len(raw_candles) >= 40:
        bar_sec = infer_bar_seconds_from_candles(raw_candles, opts.get("timeframe", ""))
        if 0 < bar_sec < 7200:
            working_candles = resample_candles_to_2h(raw_candles)
            working_tf = "2h"

    closed_candles = []
    if working_candles:
        closed_candles = select_closed_candles(
            working_candles, working_tf or opts.get("timeframe", ""), opts.get("nowMs")
        )
        if not closed_candles:
            closed_candles = working_candles[:-1] if len(working_candles) > 1 else working_candles

    cur_px = float(opts.get("currentPrice") or 0.0)
    if not (cur_px > 0) and raw_candles:
        cur_px = float(raw_candles[-1].get("c", 0.0))
    if not (cur_px > 0) and closed_candles:
        cur_px = float(closed_candles[-1].get("c", 0.0))

    cur_time = normalize_timestamp(opts.get("referenceTime"))
    if not (cur_time > 0) and working_candles:
        cur_time = normalize_timestamp(working_candles[-1].get("t"))
    elif not (cur_time > 0) and raw_candles:
        cur_time = normalize_timestamp(raw_candles[-1].get("t"))
    elif not (cur_time > 0) and closed_candles:
        cur_time = normalize_timestamp(closed_candles[-1].get("t"))

    threshold_pct = opts["clusterThresholdPct"]

    if len(closed_candles) >= 5:
        horizon_sec = float(opts.get("lookbackHorizonSec") or (21 * 86400))
        window_bars = closed_candles
        if cur_time > 0 and horizon_sec > 0 and len(closed_candles) > 20:
            cutoff = cur_time - horizon_sec
            horizon_bars = [b for b in closed_candles if normalize_timestamp(b.get("t")) >= cutoff]
            if len(horizon_bars) >= 10:
                window_bars = horizon_bars
            else:
                lookback = min(len(closed_candles), max(20, int(opts.get("lookbackBars") or 120)))
                window_bars = closed_candles[-lookback:]
        else:
            lookback = min(len(closed_candles), max(20, int(opts.get("lookbackBars") or 120)))
            window_bars = closed_candles[-lookback:]

        sweep_check_bars = raw_candles if raw_candles else closed_candles

        bar_sec = infer_bar_seconds_from_candles(window_bars, working_tf or opts.get("timeframe", ""))
        duration_ratio = (bar_sec / 7200.0) if bar_sec > 7200 else 1.0

        # Volatility (ATR) and Volume statistics
        atr_sum = 0.0
        atr_period = min(20, len(window_bars) - 1)
        for i in range(len(window_bars) - atr_period, len(window_bars)):
            b = window_bars[i]
            prev_c = float(window_bars[i - 1].get("c") or b.get("o"))
            tr = max(
                float(b.get("h")) - float(b.get("l")),
                abs(float(b.get("h")) - prev_c),
                abs(float(b.get("l")) - prev_c),
            )
            atr_sum += tr

        atr = (atr_sum / atr_period) if atr_period > 0 else (cur_px * 0.01)
        vol_pct = (atr / cur_px) if cur_px > 0 else 0.01
        adaptive_threshold = max(0.0015, min(0.008, vol_pct * 0.35))

        if options is None or options.get("clusterThresholdPct") is None:
            threshold_pct = adaptive_threshold

        total_vol_notional = sum(
            float(b.get("v") or 0.0) * float(b.get("c") or cur_px) for b in window_bars
        )
        avg_bar_notional = (total_vol_notional / len(window_bars)) if window_bars else 50000.0

        # A. Structural Swing Highs & Lows (Resting Stop Liquidity Pools)
        r = max(2, min(8, int(opts.get("swingRadius") or 4)))
        for i in range(r, len(window_bars) - r):
            bar = window_bars[i]
            bar_h = float(bar.get("h", 0))
            bar_l = float(bar.get("l", 0))
            bar_v = float(bar.get("v") or 0.0)
            bar_time = normalize_timestamp(bar.get("t"))
            bar_notional = (bar_v * float(bar.get("c") or cur_px)) or avg_bar_notional

            # 1. Swing High: Buy-Side Liquidity (BSL) / Short Stops
            is_swing_high = True
            for j in range(i - r, i + r + 1):
                if j != i and float(window_bars[j].get("h", 0)) >= bar_h:
                    is_swing_high = False
                    break

            if is_swing_high and bar_h > cur_px * 0.999:
                bar_end_time = bar_time + bar_sec
                clear_time = None
                for sk in sweep_check_bars:
                    if not sk:
                        continue
                    sk_t = normalize_timestamp(sk.get("t"))
                    if sk_t < bar_end_time:
                        continue
                    if float(sk.get("h", 0)) >= bar_h:
                        clear_time = sk_t
                        break
                if clear_time is None and cur_px >= bar_h:
                    clear_time = cur_time or bar_time

                if clear_time is None or opts.get("includeSwept", True):
                    pool_base = (avg_bar_notional / duration_ratio) * TURNOVER_TO_OI_RATIO * 1.5
                    ratio = (bar_notional / duration_ratio) / ((avg_bar_notional / duration_ratio) or 1.0)
                    multiplier = min(3.0, max(0.8, ratio))
                    pool_notional = max(float(opts["minNotional"]), pool_base * multiplier)

                    candidates.append({
                        "price": bar_h,
                        "notional": pool_notional,
                        "side": "short",
                        "count": 1,
                        "confirmed": False,
                        "isPool": True,
                        "leverageTier": None,
                        "time": bar_time,
                        "clearTime": clear_time,
                        "cleared": clear_time is not None,
                        "source": "swing_high",
                    })

            # 2. Swing Low: Sell-Side Liquidity (SSL) / Long Stops
            is_swing_low = True
            for j in range(i - r, i + r + 1):
                if j != i and float(window_bars[j].get("l", 0)) <= bar_l:
                    is_swing_low = False
                    break

            if is_swing_low and bar_l < cur_px * 1.001:
                bar_end_time = bar_time + bar_sec
                clear_time = None
                for sk in sweep_check_bars:
                    if not sk:
                        continue
                    sk_t = normalize_timestamp(sk.get("t"))
                    if sk_t < bar_end_time:
                        continue
                    if float(sk.get("l", 0)) <= bar_l:
                        clear_time = sk_t
                        break
                if clear_time is None and cur_px <= bar_l:
                    clear_time = cur_time or bar_time

                if clear_time is None or opts.get("includeSwept", True):
                    pool_base = (avg_bar_notional / duration_ratio) * TURNOVER_TO_OI_RATIO * 1.5
                    ratio = (bar_notional / duration_ratio) / ((avg_bar_notional / duration_ratio) or 1.0)
                    multiplier = min(3.0, max(0.8, ratio))
                    pool_notional = max(float(opts["minNotional"]), pool_base * multiplier)

                    candidates.append({
                        "price": bar_l,
                        "notional": pool_notional,
                        "side": "long",
                        "count": 1,
                        "confirmed": False,
                        "isPool": True,
                        "leverageTier": None,
                        "time": bar_time,
                        "clearTime": clear_time,
                        "cleared": clear_time is not None,
                        "source": "swing_low",
                    })

        # B. Estimated Leverage Liquidation Bands (50x, 25x, 10x)
        if opts.get("includeEstimated", True):
            tiers = opts.get("leverageTiers") or DEFAULT_CLUSTER_OPTIONS["leverageTiers"]
            vol_threshold = (avg_bar_notional / duration_ratio) * 1.1

            for bar in window_bars:
                bar_time = normalize_timestamp(bar.get("t"))
                bar_end_time = bar_time + bar_sec
                bar_notional = (float(bar.get("v") or 0.0) * float(bar.get("c") or cur_px)) / duration_ratio
                if bar_notional < vol_threshold:
                    continue

                entry_px = float(bar.get("c") or cur_px)
                if entry_px <= 0:
                    continue

                decay = position_time_decay(bar_time, cur_time)
                base_oi = bar_notional * TURNOVER_TO_OI_RATIO * decay

                for tier in tiers:
                    dist_pct = LEVERAGE_DISTANCES.get(tier, 0.9 / tier)
                    share = LEVERAGE_SHARE.get(tier, 0.9 / tier)
                    tier_notional = max(float(opts["minNotional"]), base_oi * share)

                    # Long positions: liquidation sits BELOW entry
                    long_liq_px = entry_px * (1.0 - dist_pct)
                    if long_liq_px < cur_px:
                        clear_time = None
                        for sk in sweep_check_bars:
                            if not sk:
                                continue
                            sk_t = normalize_timestamp(sk.get("t"))
                            if sk_t < bar_end_time:
                                continue
                            if float(sk.get("l", 0)) <= long_liq_px:
                                clear_time = sk_t
                                break
                        if clear_time is None and cur_px <= long_liq_px:
                            clear_time = cur_time or bar_time

                        if clear_time is None or opts.get("includeSwept", True):
                            candidates.append({
                                "price": long_liq_px,
                                "notional": tier_notional,
                                "side": "long",
                                "count": 1,
                                "confirmed": False,
                                "isPool": False,
                                "leverageTier": tier,
                                "time": bar_time,
                                "clearTime": clear_time,
                                "cleared": clear_time is not None,
                                "source": "leverage_tier",
                            })

                    # Short positions: liquidation sits ABOVE entry
                    short_liq_px = entry_px * (1.0 + dist_pct)
                    if short_liq_px > cur_px:
                        clear_time = None
                        for sk in sweep_check_bars:
                            if not sk:
                                continue
                            sk_t = normalize_timestamp(sk.get("t"))
                            if sk_t < bar_end_time:
                                continue
                            if float(sk.get("h", 0)) >= short_liq_px:
                                clear_time = sk_t
                                break
                        if clear_time is None and cur_px >= short_liq_px:
                            clear_time = cur_time or bar_time

                        if clear_time is None or opts.get("includeSwept", True):
                            candidates.append({
                                "price": short_liq_px,
                                "notional": tier_notional,
                                "side": "short",
                                "count": 1,
                                "confirmed": False,
                                "isPool": False,
                                "leverageTier": tier,
                                "time": bar_time,
                                "clearTime": clear_time,
                                "cleared": clear_time is not None,
                                "source": "leverage_tier",
                            })

    if not candidates:
        return []

    # --- 3. Spatial Aggregation & Density Clustering ---
    candidates.sort(key=lambda a: (
        1 if a.get("cleared") else 0,
        0 if a.get("confirmed") else 1,
        -(a.get("time") or 0)
    ))

    clusters: List[Dict[str, Any]] = []
    grouping_tolerance = float(threshold_pct) if threshold_pct else DEFAULT_CLUSTER_OPTIONS["clusterThresholdPct"]

    for candidate in candidates:
        matched_cluster = None
        for cluster in clusters:
            if (cluster["side"] == candidate["side"] and
                    bool(cluster.get("cleared")) == bool(candidate.get("cleared"))):
                diff_pct = abs(cluster["price"] - candidate["price"]) / cluster["price"]
                if diff_pct <= grouping_tolerance:
                    matched_cluster = cluster
                    break

        if matched_cluster:
            is_estimated = not candidate.get("confirmed") and not candidate.get("isPool")
            marginal_rate = (0.35 if matched_cluster["notional"] > 50_000_000 else 0.70) if is_estimated else 1.0
            inc_notional = candidate["notional"] * marginal_rate
            total_notional = matched_cluster["notional"] + inc_notional

            matched_cluster["price"] = (
                (matched_cluster["price"] * matched_cluster["notional"] + candidate["price"] * inc_notional) / total_notional
                if total_notional > 0 else (matched_cluster["price"] + candidate["price"]) / 2.0
            )
            matched_cluster["minPrice"] = min(matched_cluster["minPrice"], candidate["price"])
            matched_cluster["maxPrice"] = max(matched_cluster["maxPrice"], candidate["price"])
            matched_cluster["notional"] = total_notional
            matched_cluster["count"] += candidate["count"]

            cand_time = candidate.get("time") or 0
            if cand_time > 0:
                matched_cluster["startTime"] = (
                    min(matched_cluster["startTime"], cand_time)
                    if matched_cluster.get("startTime", 0) > 0 else cand_time
                )
                matched_cluster["latestTime"] = max(matched_cluster.get("latestTime", 0), cand_time)

            if matched_cluster.get("cleared") and candidate.get("clearTime"):
                matched_cluster["clearTime"] = max(
                    matched_cluster.get("clearTime") or 0, candidate["clearTime"]
                )

            if candidate.get("confirmed"):
                matched_cluster["confirmed"] = True
            if candidate.get("isPool"):
                matched_cluster["isPool"] = True
            if candidate.get("leverageTier"):
                matched_cluster["leverageTier"] = max(
                    matched_cluster.get("leverageTier") or 0, candidate["leverageTier"]
                )
        else:
            cand_p = candidate["price"]
            cand_time = candidate.get("time") or 0
            clusters.append({
                "id": f"liq-{candidate['side']}-{'cleared-' if candidate.get('cleared') else ''}{cand_p:.2f}-{len(clusters)}",
                "price": cand_p,
                "minPrice": cand_p,
                "maxPrice": cand_p,
                "startTime": cand_time,
                "clearTime": candidate.get("clearTime"),
                "cleared": bool(candidate.get("cleared")),
                "side": candidate["side"],
                "notional": candidate["notional"],
                "count": candidate["count"],
                "confirmed": bool(candidate.get("confirmed")),
                "isPool": bool(candidate.get("isPool")),
                "leverageTier": candidate.get("leverageTier"),
                "latestTime": cand_time,
            })

    # Calculate 2D price area boundaries for each cluster cloud
    for cluster in clusters:
        half_band = cluster["price"] * (grouping_tolerance * 0.75)
        cluster["priceLow"] = min(cluster["minPrice"], cluster["price"] - half_band)
        cluster["priceHigh"] = max(cluster["maxPrice"], cluster["price"] + half_band)

    # --- 4. Balanced Top-N Partitioning (Resistance above & Support below) ---
    max_limit = max(2, int(opts.get("maxClusters") or DEFAULT_CLUSTER_OPTIONS["maxClusters"]))

    if cur_px > 0 and closed_candles:
        half = max_limit // 2
        short_max = math.ceil(max_limit / 2.0)

        shorts_pool = [c for c in clusters if c["side"] == "short" and (c["price"] >= cur_px * 0.9995 if not c.get("cleared") else True)]
        longs_pool = [c for c in clusters if c["side"] == "long" and (c["price"] <= cur_px * 1.0005 if not c.get("cleared") else True)]

        shorts = select_balanced_ladder(shorts_pool, short_max, cur_px, True)
        longs = select_balanced_ladder(longs_pool, half, cur_px, False)

        combined = shorts + longs
        return sorted(combined, key=lambda c: (1 if c.get("cleared") else 0, -c.get("notional", 0)))

    # Fallback for raw liquidations without candle context
    return sorted(clusters, key=lambda c: (1 if c.get("cleared") else 0, -c.get("notional", 0)))[:max_limit]


def calculate_cumulative_heatmap(
    clusters: List[Dict[str, Any]], cur_px: float = 0.0
) -> Dict[str, Any]:
    """
    Computes cumulative notional profile for active clusters radiating outward from market price.
    Returns cumulative profiles and balance metrics.
    """
    active_items = [c for c in clusters if not c.get("cleared")]
    active_shorts = [c for c in active_items if c["side"] == "short"]
    active_longs = [c for c in active_items if c["side"] == "long"]

    # Shorts sorted ascending by price from current price upwards
    active_shorts.sort(key=lambda c: c["price"])
    # Longs sorted descending by price from current price downwards
    active_longs.sort(key=lambda c: -c["price"])

    cum_short = 0.0
    for s in active_shorts:
        cum_short += s["notional"]
        s["cumNotional"] = cum_short

    cum_long = 0.0
    for l in active_longs:
        cum_long += l["notional"]
        l["cumNotional"] = cum_long

    max_cum = max(cum_short, cum_long, 1.0)
    for item in active_shorts + active_longs:
        item["cumRatio"] = min(1.0, item["cumNotional"] / max_cum)

    total_pool = cum_short + cum_long
    imbalance = (cum_short - cum_long) / total_pool if total_pool > 0 else 0.0

    return {
        "cumShort": cum_short,
        "cumLong": cum_long,
        "maxCum": max_cum,
        "imbalance": imbalance,
        "shorts": active_shorts,
        "longs": active_longs,
    }
