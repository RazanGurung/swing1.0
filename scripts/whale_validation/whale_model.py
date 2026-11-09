"""Pure Python reference implementation of institutional whale marker detection.

Matches web/src/chart/whale-markers.js exactly for cross-language validation
and offline backtesting/auditing.
"""

import math
from typing import Any, Dict, List, Optional

DEFAULT_WHALE_LOOKBACK = 60
DEFAULT_SWING_WINDOW = 15
DEFAULT_ACTIVITY_THRESHOLD = 2.0
DEFAULT_CLUSTER_RADIUS = 3
DEFAULT_MIN_BAR_DISTANCE = 2


def normalize_timestamp(raw_t: Any) -> int:
    t = float(raw_t) if raw_t is not None else 0.0
    if t > 1e11:
        return int(t // 1000)
    return int(t)


def compute_whale_markers(
    candles: List[Dict[str, Any]],
    min_notional: float = 0.0,
    lookback: int = DEFAULT_WHALE_LOOKBACK,
    swing_window: int = DEFAULT_SWING_WINDOW,
    activity_threshold: float = DEFAULT_ACTIVITY_THRESHOLD,
    min_rvol: float = 0.0,
    cluster_radius: int = DEFAULT_CLUSTER_RADIUS,
    min_bar_distance: int = DEFAULT_MIN_BAR_DISTANCE,
) -> List[Dict[str, Any]]:
    if not candles:
        return []

    candidates = []

    for i, candle in enumerate(candles):
        if not candle:
            continue

        time = normalize_timestamp(candle.get("t") if "t" in candle else candle.get("time"))
        o_val = candle.get("o") if "o" in candle else candle.get("open")
        h_val = candle.get("h") if "h" in candle else candle.get("high")
        l_val = candle.get("l") if "l" in candle else candle.get("low")
        c_val = candle.get("c") if "c" in candle else candle.get("close")
        v_val = candle.get("v") if "v" in candle else candle.get("volume")

        o = float(o_val) if o_val is not None else None
        h = float(h_val) if h_val is not None else None
        l = float(l_val) if l_val is not None else None
        c = float(c_val) if c_val is not None else None
        v = float(v_val) if v_val is not None else None

        if time <= 0 or c is None or not math.isfinite(c) or v is None or v <= 0:
            continue

        notional = v * c
        if notional < min_notional:
            continue

        price = (h + l + c) / 3.0 if (h is not None and l is not None and c is not None) else c
        bar_range = max(0.0, (h if h is not None else c) - (l if l is not None else c))
        body_top = max(o if o is not None else c, c)
        body_bottom = min(o if o is not None else c, c)
        upper_wick_ratio = (h - body_top) / bar_range if bar_range > 0 else 0.0
        lower_wick_ratio = (body_bottom - l) / bar_range if bar_range > 0 else 0.0

        cvd_delta = float(candle["cvdDelta"]) if candle.get("cvdDelta") is not None else None
        is_buy = (cvd_delta >= 0) if (cvd_delta is not None and math.isfinite(cvd_delta)) else (c >= (o if o is not None else c))

        start_idx = max(0, i - lookback)
        window_bars = candles[start_idx:i]

        activity_score = 1.0
        rvol = 1.0
        volume_z_score = 0.0
        trade_size_ratio = 1.0
        tape_speed_ratio = 1.0
        is_important_level = False
        level_type = "standard"
        grade = 1
        qualifies = False

        if len(window_bars) >= 4:
            sum_notional = 0.0
            sum_trade_size = 0.0
            valid_trade_count = 0
            notionals = []

            for b in window_bars:
                bn = (float(b.get("v") or 0.0)) * (float(b.get("c") or 0.0))
                sum_notional += bn
                notionals.append(bn)
                bn_n = float(b.get("n") or 0.0)
                if bn_n > 0:
                    sum_trade_size += bn / bn_n
                    valid_trade_count += 1

            avg_notional = sum_notional / len(window_bars)
            rvol = notional / avg_notional if avg_notional > 0 else 1.0
            if rvol < min_rvol:
                continue

            variance = sum((n_val - avg_notional) ** 2 for n_val in notionals)
            std_dev_notional = math.sqrt(variance / len(notionals)) if variance > 0 else (avg_notional * 0.4)
            volume_z_score = (notional - avg_notional) / std_dev_notional if std_dev_notional > 0 else 0.0

            trade_count = float(candle.get("n") or 0.0)
            if trade_count > 0:
                avg_n = sum(float(b.get("n") or 0.0) for b in window_bars) / len(window_bars)
                tape_speed_ratio = trade_count / avg_n if avg_n > 0 else rvol
                if valid_trade_count > 0:
                    avg_trade_size = notional / trade_count
                    baseline_avg_trade_size = sum_trade_size / valid_trade_count
                    if baseline_avg_trade_size > 0:
                        trade_size_ratio = avg_trade_size / baseline_avg_trade_size
            else:
                tape_speed_ratio = rvol

            activity_score = max(rvol, tape_speed_ratio)

            swing_start = max(0, i - swing_window)
            swing_bars = candles[swing_start:i]
            prior_high = max(float(b.get("h") or b.get("c") or 0.0) for b in swing_bars) if swing_bars else 0.0
            prior_low = min(float(b.get("l") or b.get("c") or float("inf")) for b in swing_bars) if swing_bars else float("inf")

            avg_range = sum(
                max(0.0, float(b.get("h") or b.get("c") or 0.0) - float(b.get("l") or b.get("c") or 0.0))
                for b in window_bars
            ) / len(window_bars)

            is_sweep_high = h is not None and prior_high > 0 and h > prior_high and c < prior_high
            is_sweep_low = l is not None and prior_low < float("inf") and l < prior_low and c > prior_low
            is_absorption = (
                (upper_wick_ratio >= 0.35 and prior_high > 0 and h >= prior_high * 0.995) or
                (lower_wick_ratio >= 0.35 and prior_low < float("inf") and l <= prior_low * 1.005) or
                (cvd_delta is not None and ((cvd_delta > 0 and c < o) or (cvd_delta < 0 and c > o)))
            )
            is_breakout = avg_range > 0 and bar_range >= 1.4 * avg_range and (c > prior_high or c < prior_low)
            is_effort_vs_result = bar_range > 0 and avg_range > 0 and bar_range <= 0.75 * avg_range and (rvol >= 2.0 or volume_z_score >= 2.0)
            is_spread_compression = bar_range > 0 and avg_range > 0 and bar_range <= 0.85 * avg_range and (rvol >= 1.8 or volume_z_score >= 1.8)
            is_delta_divergence = cvd_delta is not None and ((cvd_delta > 0 and c < o) or (cvd_delta < 0 and c > o))

            is_structural_action = is_sweep_high or is_sweep_low or is_absorption or is_breakout or is_effort_vs_result or is_spread_compression or is_delta_divergence
            is_important_level = is_structural_action

            level_type = (
                "sweep" if (is_sweep_high or is_sweep_low)
                else "absorption" if (is_absorption or is_delta_divergence)
                else "effort-result" if is_effort_vs_result
                else "breakout" if is_breakout
                else "compression" if is_spread_compression
                else "climax"
            )

            # Contextual Order Flow Polarity:
            if is_sweep_low or (lower_wick_ratio >= 0.35 and (l <= prior_low * 1.01 if prior_low < float("inf") else True)):
                is_buy = True
            elif is_sweep_high or (upper_wick_ratio >= 0.35 and (h >= prior_high * 0.99 if prior_high > 0 else True)):
                is_buy = False
            elif cvd_delta is not None and len(candles) >= 10:
                if cvd_delta > 0 and (c < (o if o is not None else c) or (upper_wick_ratio >= 0.40 and upper_wick_ratio > lower_wick_ratio * 1.5)):
                    is_buy = False
                elif cvd_delta < 0 and (c > (o if o is not None else c) or (lower_wick_ratio >= 0.40 and lower_wick_ratio > upper_wick_ratio * 1.5)):
                    is_buy = True

            # Graded Qualification:
            if (volume_z_score >= 4.2 and rvol >= 4.0) or (volume_z_score >= 3.6 and rvol >= 3.4 and (is_sweep_high or is_sweep_low or is_absorption or is_breakout)):
                qualifies = True
                grade = 3
            elif (volume_z_score >= 2.8 and rvol >= 2.8 and is_structural_action) or (volume_z_score >= 3.2 and rvol >= 3.0):
                qualifies = True
                grade = 2
            elif (
                is_structural_action and (
                    (volume_z_score >= 2.0 and rvol >= 1.8) or
                    (rvol >= 2.2) or
                    (tape_speed_ratio >= activity_threshold and rvol >= 1.8) or
                    (trade_size_ratio >= 1.4 and rvol >= 1.8)
                )
            ) or (volume_z_score >= 2.5 and rvol >= 2.4):
                qualifies = True
                grade = 1
        else:
            if len(candles) < 10:
                qualifies = True
                grade = 3 if notional >= 1_000_000 else 2 if notional >= 250_000 else 1
                level_type = "early"

        if qualifies:
            peak_score = (
                (grade * 1000) +
                (volume_z_score * 50) +
                (rvol * 25) +
                (30 if is_important_level else 0) +
                min(20.0, rvol * 2.0) +
                (math.log10(max(10.0, notional)) * 0.1 if notional > 0 else 0.0)
            )
            candidates.append({
                "index": i,
                "time": time,
                "price": price,
                "notional": notional,
                "is_buy": is_buy,
                "grade": grade,
                "activity_score": activity_score,
                "rvol": rvol,
                "volume_z_score": volume_z_score,
                "tape_speed_ratio": tape_speed_ratio,
                "trade_size_ratio": trade_size_ratio,
                "level_type": level_type,
                "peak_score": peak_score,
            })

    if cluster_radius <= 0 or len(candidates) <= 1:
        return candidates

    # Step A: Local dominant peak within cluster_radius
    dominant = []
    for k, cand in enumerate(candidates):
        is_dominant_peak = True
        for j, other in enumerate(candidates):
            if j == k:
                continue
            if abs(other["index"] - cand["index"]) <= cluster_radius:
                if other["peak_score"] > cand["peak_score"] or (
                    math.isclose(other["peak_score"], cand["peak_score"]) and other["index"] < cand["index"]
                ):
                    is_dominant_peak = False
                    break
        if is_dominant_peak:
            dominant.append(cand)

    # Step B: Enforce minimum bar spacing
    min_dist = max(1, min(cluster_radius, min_bar_distance))
    final_result = []
    for cand in dominant:
        if final_result:
            prev = final_result[-1]
            if cand["index"] - prev["index"] < min_dist:
                if cand["peak_score"] > prev["peak_score"]:
                    final_result[-1] = cand
                continue
        final_result.append(cand)

    return final_result


TIMEFRAME_SECONDS = {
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
    "1w": 604800,
    "1M": 2592000,
}


def get_timeframe_seconds(tf: str = "") -> int:
    s = str(tf or "").strip()
    if s in TIMEFRAME_SECONDS:
        return TIMEFRAME_SECONDS[s]
    import re
    m = re.match(r"^(\d+)([mhdM])$", s)
    if m:
        val = int(m.group(1))
        unit = m.group(2)
        if unit == "m":
            return val * 60
        if unit == "h":
            return val * 3600
        if unit == "d":
            return val * 86400
        if unit == "M":
            return val * 2592000
    return 14400


def find_first_candle_index_at_or_after(candles: List[Dict[str, Any]], target_time: int) -> int:
    if not candles:
        return 0
    low = 0
    high = len(candles) - 1
    result = len(candles)
    while low <= high:
        mid = (low + high) // 2
        c = candles[mid]
        t = normalize_timestamp(c.get("t") if "t" in c else c.get("time"))
        if t >= target_time:
            result = mid
            high = mid - 1
        else:
            low = mid + 1
    return result


def find_enclosing_candle(
    candles: List[Dict[str, Any]],
    m_time: int,
    disp_sec: int,
    display_timeframe: str = "",
) -> Optional[Dict[str, Any]]:
    if not candles:
        return None
    idx = find_first_candle_index_at_or_after(candles, m_time)
    if idx < len(candles):
        c = candles[idx]
        t = normalize_timestamp(c.get("t") if "t" in c else c.get("time"))
        if t == m_time:
            return c
    if idx > 0:
        candidate = candles[idx - 1]
        bt = normalize_timestamp(candidate.get("t") if "t" in candidate else candidate.get("time"))
        if idx < len(candles):
            next_c = candles[idx]
            b_end = normalize_timestamp(next_c.get("t") if "t" in next_c else next_c.get("time"))
        elif display_timeframe == "1M":
            import datetime
            dt = datetime.datetime.fromtimestamp(bt, tz=datetime.timezone.utc)
            year = dt.year + (1 if dt.month == 12 else 0)
            month = 1 if dt.month == 12 else dt.month + 1
            next_month = datetime.datetime(year, month, 1, tzinfo=datetime.timezone.utc)
            b_end = int(next_month.timestamp())
        else:
            b_end = bt + disp_sec
        if bt <= m_time < b_end:
            return candidate
    return None


def project_markers_to_display(
    markers: List[Dict[str, Any]],
    source_candles: List[Dict[str, Any]] = None,
    source_timeframe: str = "4h",
    display_candles: List[Dict[str, Any]] = None,
    display_timeframe: str = "4h",
) -> List[Dict[str, Any]]:
    if not markers:
        return []
    if not display_candles:
        return markers

    src_sec = get_timeframe_seconds(source_timeframe)
    disp_sec = get_timeframe_seconds(display_timeframe)

    if disp_sec == src_sec:
        return markers

    if disp_sec < src_sec:
        result = []
        for m in markers:
            t_start = normalize_timestamp(m.get("anchorTime") or m.get("time"))
            t_end = t_start + src_sec
            start_idx = find_first_candle_index_at_or_after(display_candles, t_start)
            best_bar = None
            max_v = -float("inf")

            for i in range(start_idx, len(display_candles)):
                b = display_candles[i]
                bt = normalize_timestamp(b.get("t") if "t" in b else b.get("time"))
                if bt >= t_end:
                    break
                if bt >= t_start:
                    bv = float(b.get("v") if "v" in b else b.get("volume") or 0.0)
                    if bv > max_v:
                        max_v = bv
                        best_bar = b

            if best_bar:
                bt = normalize_timestamp(best_bar.get("t") if "t" in best_bar else best_bar.get("time"))
                bh_val = best_bar.get("h") if "h" in best_bar else best_bar.get("high")
                bl_val = best_bar.get("l") if "l" in best_bar else best_bar.get("low")
                bc_val = best_bar.get("c") if "c" in best_bar else best_bar.get("close")
                bh = float(bh_val) if bh_val is not None else None
                bl = float(bl_val) if bl_val is not None else None
                bc = float(bc_val) if bc_val is not None else None
                bp = (bh + bl + bc) / 3.0 if (bh is not None and bl is not None and bc is not None) else (bc if bc is not None else m.get("price"))
                out = dict(m)
                out["time"] = bt
                out["price"] = bp
                out["anchorTime"] = t_start
                out["anchorPrice"] = m.get("anchorPrice") or m.get("price")
                result.append(out)
            else:
                out = dict(m)
                out["anchorTime"] = t_start
                out["anchorPrice"] = m.get("anchorPrice") or m.get("price")
                result.append(out)
        return result

    # disp_sec > src_sec: Higher macro display timeframe
    result = []
    for m in markers:
        m_time = normalize_timestamp(m.get("anchorTime") or m.get("time"))
        enclosing = find_enclosing_candle(display_candles, m_time, disp_sec, display_timeframe)
        if enclosing:
            bt = normalize_timestamp(enclosing.get("t") if "t" in enclosing else enclosing.get("time"))
            out = dict(m)
            out["time"] = bt
            out["price"] = m.get("price")
            out["anchorTime"] = m_time
            out["anchorPrice"] = m.get("anchorPrice") or m.get("price")
            result.append(out)
        else:
            out = dict(m)
            out["anchorTime"] = m_time
            out["anchorPrice"] = m.get("anchorPrice") or m.get("price")
            result.append(out)
    strongest_by_time = {}
    for marker in result:
        current = strongest_by_time.get(marker["time"])
        score = float(marker.get("peakScore") or marker.get("peak_score") or 0)
        current_score = float(current.get("peakScore") or current.get("peak_score") or 0) if current else 0
        if current is None or score > current_score or (score == current_score and marker.get("grade", 0) > current.get("grade", 0)):
            strongest_by_time[marker["time"]] = marker
    return list(strongest_by_time.values())
