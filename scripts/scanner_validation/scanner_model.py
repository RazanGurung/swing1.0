"""Python reference model for the PEZ Terminal real-time opportunity scanner.

Reference for core scoring and classification in web/src/services/scanner-service.js.
Cross-language fixtures cover the classifier. The offline universe adapter is a
reduced simulation; it does not reproduce browser cache freshness or hydration.
"""

import math
import json
import re
from pathlib import Path
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional, Tuple, Any

NEWS_POLICY = json.loads((Path(__file__).resolve().parents[2] / "web/src/services/scanner-news-policy.json").read_text())


def _relevant_news_title(title, coin):
    if not re.search(NEWS_POLICY["marketPattern"], title, re.I):
        return False
    if re.search(NEWS_POLICY["retailPattern"], title, re.I) and not re.search(NEWS_POLICY["fundamentalPattern"], title, re.I):
        return False
    if not coin:
        return True
    ticker = re.sub(r"^xyz:", "", coin, flags=re.I).upper()
    text = " " + re.sub(r"[^a-z0-9]+", " ", title.lower()) + " "
    return (any(" " + re.sub(r"[^a-z0-9]+", " ", alias.lower()) + " " in text for alias in NEWS_POLICY["aliases"].get(ticker, []))
        or (len(ticker) >= 2 and bool(re.search(r"\b" + re.escape(ticker) + r"\b", title))))


def _parse_time_ms(val: Any) -> int:
    if val is None:
        return 0
    if isinstance(val, (int, float)):
        return int(val)
    s = str(val).strip()
    if not s:
        return 0
    try:
        return int(float(s))
    except ValueError:
        pass
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return int(dt.timestamp() * 1000)
    except Exception:
        return 0


def _event_time_ms(value: Any, now: int) -> int:
    time = _parse_time_ms(value)
    return time * 1000 if now >= 100_000_000_000 and 0 < time < 100_000_000_000 else time


class Archetypes:
    BOTTOM_REV = "BOTTOM REV"
    RECOVERY_RALLY = "RECOVERY RALLY"
    TOP_PULLBACK = "TOP PULLBACK"
    CLIMAX_TOP = "CLIMAX TOP"
    CLIMAX_BOTTOM = "CLIMAX BOTTOM"
    TOP_BREAKDOWN = "TOP BREAKDOWN"
    BREAKOUT_LONG = "BREAKOUT LONG"
    BREAKDOWN_SHORT = "BREAKDOWN SHORT"
    MOMENTUM_LONG = "MOMENTUM LONG"
    MOMENTUM_SHORT = "MOMENTUM SHORT"
    VWAP_RESIST = "VWAP RESIST"
    VWAP_SUPPORT = "VWAP SUPPORT"
    SHORT_SQUEEZE = "SHORT SQUEEZE"
    LONG_SQUEEZE = "LONG SQUEEZE"
    LIQ_FLUSH = "LIQ FLUSH"
    ABSORPTION_LONG = "ABSORPTION LONG"
    ABSORPTION_SHORT = "ABSORPTION SHORT"
    CVD_LONG = "CVD LONG"
    CVD_SHORT = "CVD SHORT"
    WHALE_ACCUMULATION = "WHALE ACCUMULATION"
    WHALE_DISTRIBUTION = "WHALE DISTRIBUTION"
    VOL_SQUEEZE = "VOL SQUEEZE"
    HIGH_TURNOVER = "HIGH TURNOVER"
    LIQ_MAGNET = "LIQ MAGNET"
    LIQUIDITY_MAGNET = "LIQ MAGNET"
    LIQ_SWEEP_REV = "LIQ SWEEP REV"
    VP_VAH_BREAK = "VP VAH BREAK"
    VP_VAL_BREAK = "VP VAL BREAK"
    VP_RANGE_FADE = "VP RANGE FADE"
    VOL_SPIKE = "VOL SPIKE"
    EXTENDED = "EXTENDED"
    MISPRICING_ARB = "MISPRICING ARB"
    WATCH = "WATCH"


VWAP_DEADBAND_PCT = 0.10  # Schmitt-trigger deadband (±10 bps) prevents tick-level flip-flop across levels


class SignalStages:
    EARLY_DCA = "EARLY_DCA"
    MID_DCA = "MID_DCA"
    LATE_DCA = "LATE_DCA"
    EARLY_CONFIRM = "EARLY_CONFIRM"
    MID_CONFIRM = "MID_CONFIRM"
    LATE_CONFIRM = "LATE_CONFIRM"
    NEUTRAL_WATCH = "NEUTRAL_WATCH"
    # Backward compatibility alias
    CONFIRMED = "MID_CONFIRM"


class LetterGrades:
    A_PLUS = "A+"
    A = "A"
    B = "B"
    C = "C"
    D = "D"


def compute_letter_grade(score: int = 0) -> str:
    s = int(score or 0)
    if s >= 90:
        return LetterGrades.A_PLUS
    if s >= 78:
        return LetterGrades.A
    if s >= 60:
        return LetterGrades.B
    if s >= 45:
        return LetterGrades.C
    return LetterGrades.D


DEFAULT_MIN_SCANNER_OI = 25_000_000
DEFAULT_MIN_SCANNER_VOL = 10_000_000

THREE_MIN_MS = 3 * 60 * 1000
FIFTEEN_MIN_MS = 15 * 60 * 1000
SIXTY_MIN_MS = 60 * 60 * 1000


def compute_ext_score(change_24h: Optional[float] = 0.0) -> int:
    """Computes price overextension sub-score [0, 100].

    Normalized via hyperbolic tangent: |change24h| of 10% yields ~76, 15% yields ~90.
    """
    if change_24h is None:
        return 0
    try:
        abs_chg = abs(float(change_24h))
    except (ValueError, TypeError):
        return 0
    if not math.isfinite(abs_chg) or abs_chg <= 0:
        return 0
    return min(100, round(100.0 * math.tanh(abs_chg / 10.0)))


def compute_liq_score(
    liquidations: Optional[List[Dict[str, Any]]] = None,
    day_ntl_vlm: float = 0.0,
    now_ms: Optional[int] = None,
) -> Dict[str, Any]:
    """Computes liquidation velocity and volume stress sub-score [0, 100]."""
    rows = liquidations if isinstance(liquidations, list) else []
    if not rows:
        return {
            "score": 0, "val3m": 0.0, "val15m": 0.0, "totalVal": 0.0,
            "dominantSide": "none", "longVal": 0.0, "shortVal": 0.0, "maxSingleVal": 0.0,
        }

    now = now_ms if now_ms is not None else 0
    if now <= 0 and rows:
        valid_times = []
        for l in rows:
            if isinstance(l, dict):
                try:
                    valid_times.append(int(l.get("time") or 0))
                except (ValueError, TypeError):
                    pass
        now = max(valid_times) if valid_times else 0

    val3m = 0.0
    val15m = 0.0
    total_val = 0.0
    long_val = 0.0
    short_val = 0.0
    max_single_val = 0.0

    for item in rows:
        if not item or not isinstance(item, dict):
            continue
        try:
            t = _event_time_ms(item.get("time"), now)
        except (ValueError, TypeError):
            t = 0

        try:
            if item.get("value") is not None:
                val = float(item["value"])
            else:
                sz = float(item.get("sz") or 0.0)
                px = float(item.get("px") or 0.0)
                val = sz * px
        except (ValueError, TypeError):
            val = 0.0

        if not math.isfinite(val) or val <= 0:
            continue

        age = now - t
        if -60000 <= age <= SIXTY_MIN_MS:
            total_val += val
            if val > max_single_val:
                max_single_val = val

            s = str(item.get("side") or "").upper()
            is_long_liq = s in ("SELL", "S", "A")
            is_short_liq = s in ("BUY", "B")

            if is_long_liq:
                long_val += val
            elif is_short_liq:
                short_val += val

            if age <= FIFTEEN_MIN_MS:
                val15m += val
            if age <= THREE_MIN_MS:
                val3m += val

    if total_val <= 0:
        return {
            "score": 0, "val3m": 0.0, "val15m": 0.0, "totalVal": 0.0,
            "dominantSide": "none", "longVal": 0.0, "shortVal": 0.0, "maxSingleVal": 0.0,
        }

    expected_vol_15m = max(10000.0, (float(day_ntl_vlm) or 0.0) / 96.0)
    liq_ratio = (val15m if val15m > 0 else total_val * 0.25) / expected_vol_15m
    abs_notional_bonus = min(40.0, (total_val / 500000.0) * 20.0)

    burst_bonus = min(25.0, (val3m / 200000.0) * 20.0) if val3m > 0 else 0.0
    whale_bonus = min(20.0, (max_single_val / 500000.0) * 20.0) if max_single_val >= 100000 else 0.0

    base_score = min(100.0, 100.0 * math.tanh(liq_ratio / 1.5)) * 0.65 + abs_notional_bonus * 0.55
    score = min(100, round(base_score + burst_bonus + whale_bonus))

    if long_val > short_val * 1.2:
        dominant_side = "longs"
    elif short_val > long_val * 1.2:
        dominant_side = "shorts"
    else:
        dominant_side = "balanced"

    return {
        "score": score,
        "val3m": val3m,
        "val15m": val15m,
        "totalVal": total_val,
        "dominantSide": dominant_side,
        "longVal": long_val,
        "shortVal": short_val,
        "maxSingleVal": max_single_val,
    }


def compute_vol_score(day_ntl_vlm: float = 0.0, oi: float = 0.0) -> int:
    """Computes volume turnover velocity sub-score [0, 100]."""
    try:
        vol = float(day_ntl_vlm) if day_ntl_vlm else 0.0
        resting_oi = float(oi) if oi else 0.0
    except (ValueError, TypeError):
        return 0
    if not math.isfinite(vol) or vol <= 0:
        return 0
    if not math.isfinite(resting_oi):
        resting_oi = 0.0

    has_valid_oi = resting_oi >= 500_000
    turnover = (vol / resting_oi) if has_valid_oi else 0.0
    abs_vol_bonus = min(45.0, (vol / 50_000_000.0) * 35.0)
    turnover_score = min(100.0, 100.0 * math.tanh(turnover / 4.0)) if has_valid_oi else 0.0

    return min(100, round((turnover_score * 0.7 if has_valid_oi else 0.0) + abs_vol_bonus * (0.75 if has_valid_oi else 1.4)))


def compute_fund_score(funding: float = 0.0) -> int:
    """Computes funding stress sub-score [0, 100]."""
    try:
        abs_fund = abs(float(funding)) if funding else 0.0
    except (ValueError, TypeError):
        return 0
    if not math.isfinite(abs_fund) or abs_fund <= 0:
        return 0
    return min(100, round(100.0 * math.tanh(abs_fund / 0.03)))


def compute_vwap_metrics(
    current_px: float = 0.0,
    mark_px: float = 0.0,
    change_24h: float = 0.0,
    vwap: Optional[float] = None,
    vwap_bands: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """Computes VWAP and band distance metrics [0, 100]."""
    px = float(current_px or mark_px or 0.0)
    if px <= 0:
        return {"score": 0, "vwap": 0.0, "distPct": 0.0, "bandRatio": 0.0, "isBreach": False, "isOverbought": False, "isOversold": False}

    has_explicit_vwap = vwap is not None and float(vwap) > 0
    resolved_vwap = float(vwap) if has_explicit_vwap else None
    if resolved_vwap is None:
        chg = float(change_24h or 0.0)
        denom = 1.0 + chg / 100.0
        open_px = (px / denom) if denom > 1e-6 else px
        resolved_vwap = (open_px + 2.0 * px) / 3.0

    if resolved_vwap <= 0 or not math.isfinite(resolved_vwap):
        return {"score": 0, "vwap": px, "distPct": 0.0, "bandRatio": 0.0, "isBreach": False, "isOverbought": False, "isOversold": False}

    dist_pct = ((px - resolved_vwap) / resolved_vwap) * 100.0

    upper_outer = float(vwap_bands.get("upperOuter", 0.0)) if vwap_bands else 0.0
    lower_outer = float(vwap_bands.get("lowerOuter", 0.0)) if vwap_bands else 0.0

    if upper_outer > resolved_vwap and 0 < lower_outer < resolved_vwap:
        if px >= resolved_vwap:
            band_ratio = (px - resolved_vwap) / (upper_outer - resolved_vwap)
        else:
            band_ratio = (resolved_vwap - px) / (resolved_vwap - lower_outer)
    else:
        chg = abs(float(change_24h or 0.0))
        effective_dist_pct = abs(dist_pct) if has_explicit_vwap else chg / 3.0
        est_band_width_pct = max(2.0, 1.5 + 0.15 * chg)
        band_ratio = effective_dist_pct / est_band_width_pct

    is_breach = band_ratio >= 1.0
    score = min(100, round(100.0 * math.tanh(band_ratio / 1.2)))

    is_overbought = dist_pct > 0 and (dist_pct >= 1.0 or band_ratio >= 0.5)
    is_oversold = dist_pct < 0 and (dist_pct <= -1.0 or band_ratio >= 0.5)

    return {
        "score": score,
        "vwap": resolved_vwap,
        "distPct": dist_pct,
        "bandRatio": band_ratio,
        "isBreach": is_breach,
        "isOverbought": is_overbought,
        "isOversold": is_oversold,
    }


def compute_weekly_cvd(
    candles: Optional[List[Dict[str, Any]]] = None,
    now_ms: Optional[int] = None,
    current_px: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    """Computes weekly cumulative volume delta for previous and current week, detecting bull/bear divergences."""
    rows = candles if isinstance(candles, list) else []
    if len(rows) < 5:
        return None

    valid_rows = []
    for c in rows:
        t = c.get("t") or c.get("time") or 0
        try:
            cl = float(c.get("c") or c.get("close") or 0)
            v = float(c.get("v") or c.get("volume") or 0)
        except (ValueError, TypeError):
            continue
        if t > 0 and math.isfinite(cl) and cl > 0:
            raw_delta = c.get("cvdDelta")
            if raw_delta is not None:
                try:
                    delta = float(raw_delta)
                except (ValueError, TypeError):
                    delta = 0.0
            else:
                try:
                    o = float(c.get("o") or c.get("open") or 0)
                    delta = v if cl > o else (-v if cl < o else 0.0)
                except (ValueError, TypeError):
                    delta = 0.0
            valid_rows.append({"t": t, "c": cl, "v": v, "delta": delta})

    if len(valid_rows) < 5:
        return None
    valid_rows.sort(key=lambda r: r["t"])

    now = int(now_ms) if now_ms is not None else 0
    dt = datetime.fromtimestamp(now / 1000.0, tz=timezone.utc)
    days_since_mon = dt.weekday()
    curr_week_dt = datetime(dt.year, dt.month, dt.day, tzinfo=timezone.utc) - timedelta(days=days_since_mon)
    curr_week_start_ms = int(curr_week_dt.timestamp() * 1000)
    prev_week_start_ms = curr_week_start_ms - 7 * 24 * 3600 * 1000

    prev_cvd = 0.0
    curr_cvd = 0.0
    prev_close = None
    curr_price_from_candles = None
    prev_bars = 0
    curr_bars = 0
    first_prev_ms = 0
    last_prev_ms = 0

    for bar in valid_rows:
        bt = bar["t"]
        if prev_week_start_ms <= bt < curr_week_start_ms:
            if prev_bars == 0:
                first_prev_ms = bt
            last_prev_ms = bt
            prev_cvd += bar["delta"]
            prev_close = bar["c"]
            prev_bars += 1
        elif curr_week_start_ms <= bt <= now + 60000:
            curr_cvd += bar["delta"]
            curr_price_from_candles = bar["c"]
            curr_bars += 1

    day_ms = 24 * 3600 * 1000
    if (prev_bars < 3 or curr_bars == 0 or first_prev_ms > prev_week_start_ms + day_ms
            or last_prev_ms < curr_week_start_ms - day_ms or prev_close is None or prev_close <= 0):
        return None

    effective_current_px = float(current_px) if current_px is not None and current_px > 0 else (
        curr_price_from_candles or valid_rows[-1]["c"] or prev_close
    )

    return reprice_weekly_cvd(
        {
            "currCvd": curr_cvd,
            "prevCvd": prev_cvd,
            "prevClose": prev_close,
            "currPrice": curr_price_from_candles or valid_rows[-1]["c"] or prev_close,
            "weekStartMs": curr_week_start_ms,
        },
        current_px=effective_current_px,
        now_ms=now,
    )


def reprice_weekly_cvd(
    reading: Optional[Dict[str, Any]],
    current_px: Optional[float] = None,
    now_ms: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    if not reading:
        return None
    curr_cvd = float(reading.get("currCvd") or reading.get("currentCvd") or 0.0)
    prev_cvd = float(reading.get("prevCvd") or reading.get("previousCvd") or 0.0)
    prev_close = float(reading.get("prevClose") or reading.get("previousClose") or 0.0)
    price = float(current_px) if current_px is not None and current_px > 0 else float(reading.get("currPrice") or reading.get("currentPrice") or 0.0)
    if prev_close <= 0 or price <= 0:
        return None

    now = int(now_ms or time.time() * 1000)
    week_start = int(reading.get("weekStartMs") or 0)
    if not week_start:
        return None

    price_change_wow_pct = ((price - prev_close) / prev_close) * 100.0
    cvd_diff = curr_cvd - prev_cvd

    elapsed_ms = max(3600 * 1000.0, float(now - week_start))
    week_duration_ms = 7 * 24 * 3600 * 1000.0
    elapsed_fraction = min(1.0, elapsed_ms / week_duration_ms)
    projected_cvd = curr_cvd / elapsed_fraction

    is_higher_price = price_change_wow_pct >= 0.2
    is_lower_price = price_change_wow_pct <= -0.2

    is_bear_div = is_higher_price and (
        (prev_cvd > 0 and (curr_cvd < 0 or (projected_cvd < prev_cvd * 0.5 and elapsed_fraction >= 0.25)))
        or (prev_cvd <= 0 and (curr_cvd <= prev_cvd or (projected_cvd <= prev_cvd and elapsed_fraction >= 0.25)))
    )
    is_bull_div = is_lower_price and (
        (prev_cvd < 0 and (curr_cvd > 0 or (projected_cvd > prev_cvd * 0.5 and elapsed_fraction >= 0.25)))
        or (prev_cvd >= 0 and (curr_cvd >= prev_cvd or (projected_cvd >= prev_cvd and elapsed_fraction >= 0.25)))
    )

    bullish_pace = (prev_cvd >= 0 and (curr_cvd >= prev_cvd or (elapsed_fraction >= 0.15 and projected_cvd >= prev_cvd))) or (
        prev_cvd < 0 and (curr_cvd >= abs(prev_cvd) * 0.25 or (elapsed_fraction >= 0.15 and projected_cvd >= abs(prev_cvd) * 0.5))
    )
    bearish_pace = (prev_cvd <= 0 and (curr_cvd <= prev_cvd or (elapsed_fraction >= 0.15 and projected_cvd <= prev_cvd))) or (
        prev_cvd > 0 and (curr_cvd <= -abs(prev_cvd) * 0.25 or (elapsed_fraction >= 0.15 and projected_cvd <= -abs(prev_cvd) * 0.5))
    )

    trend = "neutral"
    if is_higher_price and curr_cvd > 0 and bullish_pace:
        trend = "bullish"
    elif is_lower_price and curr_cvd < 0 and bearish_pace:
        trend = "bearish"

    return {
        "weekStartMs": week_start,
        "currCvd": curr_cvd,
        "prevCvd": prev_cvd,
        "prevClose": prev_close,
        "currPrice": price,
        "priceChangeWowPct": price_change_wow_pct,
        "cvdDiff": cvd_diff,
        "isBullDiv": is_bull_div,
        "isBearDiv": is_bear_div,
        "trend": trend,
        "divergence": "bearish" if is_bear_div else ("bullish" if is_bull_div else "none"),
        "elapsedFraction": elapsed_fraction,
        "isLateWeek": elapsed_fraction >= 0.55,
    }


def compute_cvd_score(
    cvd_value: Optional[float] = None,
    change_24h: float = 0.0,
    weekly_cvd: Optional[Dict[str, Any]] = None,
    now_ms: Optional[int] = None,
) -> Dict[str, Any]:
    """Computes CVD oscillator sub-score [0, 100] and directional divergence."""
    v = None
    if cvd_value is not None:
        try:
            parsed = float(cvd_value)
            if math.isfinite(parsed) and abs(parsed) <= 1.0:
                v = parsed
        except (ValueError, TypeError):
            pass

    is_weekly_bull = bool(weekly_cvd and weekly_cvd.get("isBullDiv"))
    is_weekly_bear = bool(weekly_cvd and weekly_cvd.get("isBearDiv"))

    if v is None and not weekly_cvd:
        return {
            "score": 0,
            "cvdValue": None,
            "isBullishDiv": False,
            "isBearishDiv": False,
            "isExtreme": False,
            "isExtremeFloor": False,
            "isExtremeCeiling": False,
            "isLateWeek": False,
            "isConfluenceCounterLong": False,
            "isConfluenceCounterShort": False,
            "weeklyCvd": None,
            "isWeeklyBullDiv": False,
            "isWeeklyBearDiv": False,
            "weeklyTrend": "neutral",
        }

    abs_val = abs(v) if v is not None else 0.0
    is_extreme = abs_val >= 0.80
    is_extreme_floor = v is not None and v <= -0.80
    is_extreme_ceiling = v is not None and v >= 0.80

    elapsed_fraction = (
        float(weekly_cvd.get("elapsedFraction"))
        if weekly_cvd and "elapsedFraction" in weekly_cvd and weekly_cvd["elapsedFraction"] is not None
        else (
            min(1.0, max(0.0, float(now_ms - weekly_cvd["weekStartMs"]) / (7 * 24 * 3600 * 1000.0)))
            if (weekly_cvd and "weekStartMs" in weekly_cvd and weekly_cvd["weekStartMs"] is not None and now_ms and now_ms > weekly_cvd["weekStartMs"])
            else 0.0
        )
    )
    is_late_week = bool(weekly_cvd.get("isLateWeek", elapsed_fraction >= 0.55)) if weekly_cvd else False
    is_confluence_counter_long = bool(is_weekly_bull and is_late_week and is_extreme_floor)
    is_confluence_counter_short = bool(is_weekly_bear and is_late_week and is_extreme_ceiling)

    # Bullish divergence: price flat/down while CVD is heavily positive, or direct extreme floor, or weekly bull div
    is_bullish_div = (change_24h <= 1.0 and v is not None and v >= 0.35) or is_extreme_floor or is_weekly_bull
    # Bearish divergence: price up while CVD is negative, or direct extreme ceiling, or weekly bear div
    is_bearish_div = (change_24h >= 4.0 and v is not None and v <= -0.35) or is_extreme_ceiling or is_weekly_bear

    base_score = min(100, round(100.0 * math.tanh(abs_val / 0.65))) if v is not None else 0
    if is_confluence_counter_long or is_confluence_counter_short:
        base_score = max(base_score, 95)
    elif is_extreme:
        base_score = max(base_score, min(98, round(85 + 13 * ((abs_val - 0.80) / 0.20))))
    elif is_weekly_bull or is_weekly_bear or is_bullish_div or is_bearish_div:
        base_score = max(base_score, 75)

    return {
        "score": base_score,
        "cvdValue": v,
        "isBullishDiv": is_bullish_div,
        "isBearishDiv": is_bearish_div,
        "isExtreme": is_extreme,
        "isExtremeFloor": is_extreme_floor,
        "isExtremeCeiling": is_extreme_ceiling,
        "isLateWeek": is_late_week,
        "isConfluenceCounterLong": is_confluence_counter_long,
        "isConfluenceCounterShort": is_confluence_counter_short,
        "weeklyCvd": weekly_cvd if weekly_cvd else None,
        "isWeeklyBullDiv": is_weekly_bull,
        "isWeeklyBearDiv": is_weekly_bear,
        "weeklyTrend": weekly_cvd.get("trend", "neutral") if weekly_cvd else "neutral",
    }


def compute_whale_flow_score(
    flow_entry: Optional[Dict[str, Any]] = None,
    whale_flow_entry: Optional[Dict[str, Any]] = None,
    active_whale_marker: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Computes whale trade flow sub-score [0, 100] and accumulation/distribution state."""
    marker = active_whale_marker or None
    whale_buy = float((whale_flow_entry.get("buyVol") if whale_flow_entry else (flow_entry.get("whaleBuyVol") if flow_entry else 0.0)) or 0.0)
    whale_sell = float((whale_flow_entry.get("sellVol") if whale_flow_entry else (flow_entry.get("whaleSellVol") if flow_entry else 0.0)) or 0.0)
    total_whale = whale_buy + whale_sell

    score = 0
    dominant_side = "balanced"
    flow_side = "balanced"
    whale_imbalance = 0.0

    if total_whale > 0:
        whale_imbalance = (whale_buy - whale_sell) / total_whale
        if whale_buy > whale_sell * 1.25:
            flow_side = "buyers"
        elif whale_sell > whale_buy * 1.25:
            flow_side = "sellers"
        dominant_side = flow_side

        vol_mag = min(50, round((total_whale / 2_000_000.0) * 40.0))
        imb_score = round(50.0 * abs(whale_imbalance))
        score = min(100, vol_mag + imb_score)
    general_buy = max(0.0, float((flow_entry or {}).get("buyVol") or 0.0))
    general_sell = max(0.0, float((flow_entry or {}).get("sellVol") or 0.0))
    general_flow = {"buyVol": general_buy, "sellVol": general_sell,
        "sampleCount": max(0, float((flow_entry or {}).get("sampleCount") or 0)),
        "sampleCapacity": max(0, float((flow_entry or {}).get("sampleCapacity") or 0)),
        "oldestTimeMs": max(0, float((flow_entry or {}).get("oldestTimeMs") or 0)),
        "newestTimeMs": max(0, float((flow_entry or {}).get("newestTimeMs") or 0)),
        "side": "buyers" if general_buy > general_sell * 1.25 else "sellers" if general_sell > general_buy * 1.25 else "balanced"}

    flow_score = score
    marker_score = 0
    evidence_source = "none" if flow_side == "balanced" else "whale-flow"
    directional_notional = whale_buy if flow_side == "buyers" else whale_sell if flow_side == "sellers" else 0
    if isinstance(directional_notional, float) and directional_notional.is_integer():
        directional_notional = int(directional_notional)

    if marker and float(marker.get("price", 0.0) or 0.0) > 0:
        notional = float((marker.get("notional") if marker.get("notional") is not None else marker.get("value")) or 0.0)
        grade = int(marker.get("grade") or (3 if notional >= 1_000_000 else (2 if notional >= 250_000 else 1)))
        grade_score = 85 if grade == 3 else (70 if grade == 2 else 55)
        marker_score = grade_score
        marker_side = "buyers" if bool(marker.get("isBuy")) else "sellers"
        if flow_side == "balanced":
            score = grade_score
            dominant_side = marker_side
            evidence_source = "print"
            directional_notional = notional
        elif flow_side == marker_side and grade_score > score:
            score = grade_score
            evidence_source = "print"
            directional_notional = notional

    return {
        "score": score,
        "flowScore": flow_score,
        "generalFlow": general_flow,
        "markerScore": marker_score,
        "evidenceSource": evidence_source,
        "directionalNotional": directional_notional,
        "hasConflict": bool(marker and flow_side != "balanced" and flow_side != ("buyers" if marker.get("isBuy") else "sellers")),
        "totalWhale": total_whale,
        "whaleBuy": whale_buy,
        "whaleSell": whale_sell,
        "dominantSide": dominant_side,
        "flowSide": flow_side,
        "markerSide": ("buyers" if bool(marker.get("isBuy")) else "sellers") if marker else "none",
        "whaleImbalance": whale_imbalance,
        "hasWhaleMarker": bool(marker),
    }


def compute_news_score(
    news_items: Optional[List[Dict[str, Any]]] = None,
    now_ms: Optional[int] = None,
    coin: str = "",
) -> Dict[str, Any]:
    """Computes news catalyst sentiment sub-score [0, 100]."""
    items = news_items if isinstance(news_items, list) else []
    if not items:
        return {"score": 0, "count": 0, "latestTitle": "", "dominantSentiment": "neutral", "sentimentConfidence": 0, "excludedCount": 0, "duplicateCount": 0}

    now = now_ms if now_ms is not None else 0
    count_recent = 0
    pos_count = 0
    neg_count = 0
    latest_title = ""
    latest_time = 0
    excluded_count = 0
    duplicate_count = 0
    seen_titles = set()

    SIX_HOURS_MS = 6 * 60 * 60 * 1000
    TWO_HOURS_MS = 2 * 60 * 60 * 1000

    for item in sorted(items, key=lambda item: _event_time_ms(item.get("publishedAt") or item.get("time") or item.get("ingestedAt") or 0, now) if item else 0, reverse=True):
        if not item:
            continue
        raw_t = item.get("publishedAt") or item.get("time") or item.get("ingestedAt") or 0
        t = _parse_time_ms(raw_t)
        if now > 100_000_000_000 and 0 < t < 100_000_000_000:
            t *= 1000
        age = now - t
        if t > 0 and age >= -60000 and age <= SIX_HOURS_MS:
            title = str(item.get("title") or item.get("headline") or "")
            if not _relevant_news_title(title, coin):
                excluded_count += 1
                continue
            key = re.sub(r"[^a-z0-9]+", " ", re.sub(r"\s(?:-|\|)\s[^|]+$", "", title.lower())).strip()
            if key in seen_titles:
                duplicate_count += 1
                continue
            seen_titles.add(key)
            count_recent += 1
            if t > latest_time:
                latest_time = t
                latest_title = str(item.get("title") or item.get("headline") or "")
            raw_sentiment = item.get("sentiment")
            numeric_sentiment = None
            if isinstance(raw_sentiment, (int, float)) and not isinstance(raw_sentiment, bool):
                if math.isfinite(float(raw_sentiment)):
                    numeric_sentiment = float(raw_sentiment)
            elif isinstance(raw_sentiment, str):
                try:
                    parsed_sentiment = float(raw_sentiment)
                    if math.isfinite(parsed_sentiment):
                        numeric_sentiment = parsed_sentiment
                except ValueError:
                    pass
            if numeric_sentiment is not None:
                if numeric_sentiment > 0.05:
                    pos_count += 1
                elif numeric_sentiment < -0.05:
                    neg_count += 1
            else:
                sent = str(raw_sentiment or "").lower()
                if "bull" in sent or "pos" in sent:
                    pos_count += 1
                elif "bear" in sent or "neg" in sent:
                    neg_count += 1

    if count_recent == 0:
        return {"score": 0, "count": 0, "latestTitle": "", "dominantSentiment": "neutral", "sentimentConfidence": 0, "excludedCount": excluded_count, "duplicateCount": duplicate_count}

    age_latest = now - latest_time
    is_fresh = age_latest <= TWO_HOURS_MS
    base_score = min(80, count_recent * 25 + (30 if is_fresh else 10))

    dominant_sentiment = "bullish" if pos_count > neg_count else ("bearish" if neg_count > pos_count else "neutral")
    sentiment_confidence = abs(pos_count - neg_count) / (pos_count + neg_count) if pos_count + neg_count else 0.0
    return {
        "score": min(100, base_score),
        "count": count_recent,
        "latestTitle": latest_title,
        "dominantSentiment": dominant_sentiment,
        "sentimentConfidence": sentiment_confidence,
        "excludedCount": excluded_count,
        "duplicateCount": duplicate_count,
    }


def compute_compression_metrics(candles=None, now_ms=0):
    unavailable = {"status": "unavailable", "isCompressed": False, "atrRatio": None, "rangeRatio": None, "sampleBars": 0}
    four_hours = 14_400_000
    rows = [row for row in (candles or []) if row and 0 < _event_time_ms(row.get("t", row.get("time")), now_ms) <= now_ms - four_hours][-31:]
    if len(rows) < 31:
        return unavailable
    values = []
    times = []
    try:
        for row in rows:
            o, h, l, c, v = [float(row.get(short, row.get(long, 0))) for short, long in zip("ohlcv", ["open", "high", "low", "close", "volume"])]
            if not all(math.isfinite(value) for value in (o, h, l, c, v)) or not (0 < l <= o <= h and l <= c <= h and v > 0):
                return unavailable
            values.append(dict(h=h, l=l, c=c))
            times.append(_event_time_ms(row.get("t", row.get("time")), now_ms))
    except (TypeError, ValueError):
        return unavailable
    if times[-1] != now_ms // four_hours * four_hours - four_hours or any(times[i] - times[i-1] != four_hours for i in range(1, len(times))):
        return unavailable
    ranges = [max(row["h"] - row["l"], abs(row["h"] - values[i]["c"]), abs(row["l"] - values[i]["c"])) / values[i]["c"] for i, row in enumerate(values[1:])]
    def mean(numbers):
        return sum(numbers) / len(numbers)
    def width(block):
        return (max(row["h"] for row in block) - min(row["l"] for row in block)) / mean([row["c"] for row in block])
    baseline_atr = mean(ranges[:24])
    baseline_width = mean([width(values[i+1:i+7]) for i in (0, 6, 12, 18)])
    if baseline_atr <= 0 or baseline_width <= 0:
        return unavailable
    atr_ratio = mean(ranges[-6:]) / baseline_atr
    range_ratio = width(values[-6:]) / baseline_width
    return {"status": "measured", "isCompressed": atr_ratio <= 0.65 and range_ratio <= 0.70 and max(ranges[-6:]) <= baseline_atr * 1.25,
        "atrRatio": atr_ratio, "rangeRatio": range_ratio, "sampleBars": 30}


def compute_vwap_and_sigma_from_candles(
    candles: Optional[List[Dict[str, Any]]] = None,
    lookback_bars: int = 180,
) -> Optional[Dict[str, float]]:
    """Computes VWAP and volume-weighted standard deviation from an array of candles."""
    rows = candles if isinstance(candles, list) else []
    if len(rows) < 5:
        return None
    slice_rows = rows[-lookback_bars:]
    sum_pv = 0.0
    sum_p2v = 0.0
    sum_v = 0.0
    for c in slice_rows:
        try:
            h = float(c.get("h", c.get("high", 0.0)))
            l = float(c.get("l", c.get("low", 0.0)))
            cl = float(c.get("c", c.get("close", 0.0)))
            v = float(c.get("v", c.get("volume", 0.0)))
        except (ValueError, TypeError):
            continue
        if all(math.isfinite(x) for x in (h, l, cl, v)) and h >= l > 0 and l <= cl <= h and v > 0:
            typ = (h + l + cl) / 3.0
            sum_pv += typ * v
            sum_p2v += typ * typ * v
            sum_v += v
    if sum_v <= 0:
        return None
    vwap = sum_pv / sum_v
    variance = max(0.0, (sum_p2v / sum_v) - (vwap * vwap))
    sigma = math.sqrt(variance)
    sigma_pct = (sigma / vwap * 100.0) if vwap > 0 else 0.0
    return {
        "vwap": vwap,
        "sigma": sigma,
        "sigmaPct": sigma_pct,
        "upperInner": vwap + sigma,
        "lowerInner": vwap - sigma,
        "upperOuter": vwap + 2.0 * sigma,
        "lowerOuter": vwap - 2.0 * sigma,
    }


def compute_vwap_from_candles(
    candles: Optional[List[Dict[str, Any]]] = None,
    lookback_bars: int = 180,
) -> Optional[float]:
    """Computes VWAP from an array of candles over the specified lookback."""
    rows = candles if isinstance(candles, list) else []
    if len(rows) < 5:
        return None
    slice_rows = rows[-lookback_bars:]
    sum_pv = 0.0
    sum_v = 0.0
    for c in slice_rows:
        try:
            h = float(c.get("h", c.get("high", 0.0)))
            l = float(c.get("l", c.get("low", 0.0)))
            cl = float(c.get("c", c.get("close", 0.0)))
            v = float(c.get("v", c.get("volume", 0.0)))
        except (ValueError, TypeError):
            continue
        if all(math.isfinite(x) for x in (h, l, cl, v)) and h >= l > 0 and l <= cl <= h and v > 0:
            sum_pv += ((h + l + cl) / 3.0) * v
            sum_v += v
    return (sum_pv / sum_v) if sum_v > 0 else None


def compute_anchored_vwaps(
    candles: Optional[List[Dict[str, Any]]] = None,
    now: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """Computes multi-horizon Anchored Volume-Weighted Average Prices (AVWAPs) from an array of candles:
    - Yearly Open (YTD AVWAP): Resets at Jan 1 00:00:00 UTC of current year
    - Quarterly Open (QTD AVWAP): Resets at start of current UTC quarter (Jan 1, Apr 1, Jul 1, Oct 1)
    - Monthly Open (MTD AVWAP): Resets at 1st of current UTC month 00:00:00
    - Weekly Open (WTD AVWAP): Resets on Monday 00:00:00 UTC (ISO week)
    - Significant High AVWAP (Anchor High): Anchored at the macro/cycle peak candle
    - Significant Low AVWAP (Anchor Low): Anchored at the macro/cycle trough candle
    """
    rows = candles if isinstance(candles, list) else []
    if len(rows) < 5:
        return None
    now_ms = int(now) if now is not None else int(datetime.now(timezone.utc).timestamp() * 1000)

    valid_rows = []
    for c in rows:
        t = _parse_time_ms(c.get("t") if "t" in c else c.get("time"))
        t_ms = t * 1000 if now_ms >= 100_000_000_000 and 0 < t < 100_000_000_000 else t
        try:
            h = float(c.get("h") if "h" in c else c.get("high", 0))
            l = float(c.get("l") if "l" in c else c.get("low", 0))
            cl = float(c.get("c") if "c" in c else c.get("close", 0))
            v = float(c.get("v") if "v" in c else c.get("volume", 0))
        except (ValueError, TypeError):
            continue
        if t_ms > 0 and math.isfinite(h) and math.isfinite(l) and math.isfinite(cl) and math.isfinite(v):
            if h >= l > 0 and h >= cl >= l and v > 0:
                valid_rows.append({"t": t_ms, "h": h, "l": l, "c": cl, "v": v, "typical": (h + l + cl) / 3.0})

    if len(valid_rows) < 5:
        return None

    if any(valid_rows[i]["t"] < valid_rows[i - 1]["t"] for i in range(1, len(valid_rows))):
        valid_rows.sort(key=lambda r: r["t"])

    dt = datetime.fromtimestamp(now_ms / 1000.0, tz=timezone.utc)
    year = dt.year
    month = dt.month - 1  # 0..11
    quarter_month = (month // 3) * 3 + 1  # 1-based month for datetime

    year_anchor_dt = datetime(year, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    quarter_anchor_dt = datetime(year, quarter_month, 1, 0, 0, 0, tzinfo=timezone.utc)
    month_anchor_dt = datetime(year, dt.month, 1, 0, 0, 0, tzinfo=timezone.utc)

    days_since_monday = dt.weekday()
    monday_date = dt.date() - timedelta(days=days_since_monday)
    week_anchor_dt = datetime(monday_date.year, monday_date.month, monday_date.day, 0, 0, 0, tzinfo=timezone.utc)

    year_anchor_ms = int(year_anchor_dt.timestamp() * 1000)
    quarter_anchor_ms = int(quarter_anchor_dt.timestamp() * 1000)
    month_anchor_ms = int(month_anchor_dt.timestamp() * 1000)
    week_anchor_ms = int(week_anchor_dt.timestamp() * 1000)

    def vwap_from_index(start_idx: int) -> Optional[float]:
        if start_idx < 0 or start_idx >= len(valid_rows):
            return None
        sum_pv = sum(r["typical"] * r["v"] for r in valid_rows[start_idx:])
        sum_v = sum(r["v"] for r in valid_rows[start_idx:])
        return sum_pv / sum_v if sum_v > 0 else None

    def find_anchor_index(anchor_ms: int) -> int:
        if valid_rows[0]["t"] >= anchor_ms:
            return 0
        for i, r in enumerate(valid_rows):
            if r["t"] >= anchor_ms:
                return i
        return -1

    cycle_lookback = 2190  # 365 days of 4H bars (6 bars/day * 365)
    cycle_start_idx = max(0, len(valid_rows) - cycle_lookback)
    peak_idx = cycle_start_idx
    max_high = -float("inf")
    trough_idx = cycle_start_idx
    min_low = float("inf")

    for i in range(cycle_start_idx, len(valid_rows)):
        r = valid_rows[i]
        if r["h"] > max_high:
            max_high = r["h"]
            peak_idx = i
        if r["l"] < min_low:
            min_low = r["l"]
            trough_idx = i

    idx_year = find_anchor_index(year_anchor_ms)
    idx_quarter = find_anchor_index(quarter_anchor_ms)
    idx_month = find_anchor_index(month_anchor_ms)
    idx_week = find_anchor_index(week_anchor_ms)

    ytd_peak_idx = -1
    ytd_max_high = -float("inf")
    ytd_trough_idx = -1
    ytd_min_low = float("inf")

    if idx_year >= 0:
        for i in range(idx_year, len(valid_rows)):
            r = valid_rows[i]
            if r["h"] > ytd_max_high:
                ytd_max_high = r["h"]
                ytd_peak_idx = i
            if r["l"] < ytd_min_low:
                ytd_min_low = r["l"]
                ytd_trough_idx = i

    avwap_year = vwap_from_index(idx_year)
    avwap_quarter = vwap_from_index(idx_quarter)
    avwap_month = vwap_from_index(idx_month)
    avwap_week = vwap_from_index(idx_week)
    avwap_high = vwap_from_index(peak_idx)
    avwap_low = vwap_from_index(trough_idx)

    # Guard against inverted cycle anchors (e.g. an ancient listing trough before a major cycle top).
    # Align the counterpart extreme to the active post-inflection regime so avwap_high >= avwap_low.
    if avwap_low is not None and avwap_high is not None and avwap_low > avwap_high:
        if trough_idx < peak_idx:
            post_peak_trough_idx = peak_idx
            min_post_peak = float("inf")
            for i in range(peak_idx, len(valid_rows)):
                if valid_rows[i]["l"] < min_post_peak:
                    min_post_peak = valid_rows[i]["l"]
                    post_peak_trough_idx = i
            adjusted_low_vwap = vwap_from_index(post_peak_trough_idx)
            if adjusted_low_vwap is not None and adjusted_low_vwap <= avwap_high:
                trough_idx = post_peak_trough_idx
                min_low = min_post_peak
                avwap_low = adjusted_low_vwap
        else:
            post_trough_peak_idx = trough_idx
            max_post_trough = -float("inf")
            for i in range(trough_idx, len(valid_rows)):
                if valid_rows[i]["h"] > max_post_trough:
                    max_post_trough = valid_rows[i]["h"]
                    post_trough_peak_idx = i
            adjusted_high_vwap = vwap_from_index(post_trough_peak_idx)
            if adjusted_high_vwap is not None and adjusted_high_vwap >= avwap_low:
                peak_idx = post_trough_peak_idx
                max_high = max_post_trough
                avwap_high = adjusted_high_vwap

    avwap_ytd_high = vwap_from_index(ytd_peak_idx) if ytd_peak_idx >= 0 else avwap_high
    avwap_ytd_low = vwap_from_index(ytd_trough_idx) if ytd_trough_idx >= 0 else avwap_low

    if avwap_ytd_low is not None and avwap_ytd_high is not None and avwap_ytd_low > avwap_ytd_high and idx_year >= 0:
        if ytd_trough_idx < ytd_peak_idx:
            post_peak_trough_idx = ytd_peak_idx
            min_post_peak = float("inf")
            for i in range(ytd_peak_idx, len(valid_rows)):
                if valid_rows[i]["l"] < min_post_peak:
                    min_post_peak = valid_rows[i]["l"]
                    post_peak_trough_idx = i
            adjusted_low_vwap = vwap_from_index(post_peak_trough_idx)
            if adjusted_low_vwap is not None and adjusted_low_vwap <= avwap_ytd_high:
                ytd_trough_idx = post_peak_trough_idx
                ytd_min_low = min_post_peak
                avwap_ytd_low = adjusted_low_vwap
        else:
            post_trough_peak_idx = ytd_trough_idx
            max_post_trough = -float("inf")
            for i in range(ytd_trough_idx, len(valid_rows)):
                if valid_rows[i]["h"] > max_post_trough:
                    max_post_trough = valid_rows[i]["h"]
                    post_trough_peak_idx = i
            adjusted_high_vwap = vwap_from_index(post_trough_peak_idx)
            if adjusted_high_vwap is not None and adjusted_high_vwap >= avwap_ytd_low:
                ytd_peak_idx = post_trough_peak_idx
                ytd_max_high = max_post_trough
                avwap_ytd_high = adjusted_high_vwap

    return {
        "avwapYear": avwap_year,
        "avwapQuarter": avwap_quarter,
        "avwapMonth": avwap_month,
        "avwapWeek": avwap_week,
        "avwapHigh": avwap_high,
        "avwapLow": avwap_low,
        "avwapYtdHigh": avwap_ytd_high,
        "avwapYtdLow": avwap_ytd_low,
        "yearAnchorMs": year_anchor_ms,
        "quarterAnchorMs": quarter_anchor_ms,
        "monthAnchorMs": month_anchor_ms,
        "weekAnchorMs": week_anchor_ms,
        "highAnchorMs": valid_rows[peak_idx]["t"],
        "highPrice": valid_rows[peak_idx]["h"],
        "highBars": len(valid_rows) - peak_idx,
        "lowAnchorMs": valid_rows[trough_idx]["t"],
        "lowPrice": valid_rows[trough_idx]["l"],
        "lowBars": len(valid_rows) - trough_idx,
        "ytdHighAnchorMs": valid_rows[ytd_peak_idx]["t"] if ytd_peak_idx >= 0 else valid_rows[peak_idx]["t"],
        "ytdHighPrice": valid_rows[ytd_peak_idx]["h"] if ytd_peak_idx >= 0 else valid_rows[peak_idx]["h"],
        "ytdHighBars": (len(valid_rows) - ytd_peak_idx) if ytd_peak_idx >= 0 else (len(valid_rows) - peak_idx),
        "ytdLowAnchorMs": valid_rows[ytd_trough_idx]["t"] if ytd_trough_idx >= 0 else valid_rows[trough_idx]["t"],
        "ytdLowPrice": valid_rows[ytd_trough_idx]["l"] if ytd_trough_idx >= 0 else valid_rows[trough_idx]["l"],
        "ytdLowBars": (len(valid_rows) - ytd_trough_idx) if ytd_trough_idx >= 0 else (len(valid_rows) - trough_idx),
    }


def compute_volume_profile_from_candles(
    candles: Optional[List[Dict[str, Any]]] = None,
    lookback_bars: int = 180,
    bins: int = 70,
    value_area_pct: float = 0.70,
) -> Optional[Dict[str, Any]]:
    """Computes a pure discrete volume profile from candle dicts."""
    rows = candles if isinstance(candles, list) else []
    if len(rows) < 5:
        return None
    bins = max(1, int(bins or 70))
    value_area_pct = min(1.0, max(0.0, float(value_area_pct)))
    slice_rows = rows[-lookback_bars:]
    lo = float("inf")
    hi = float("-inf")
    for c in slice_rows:
        try:
            h = float(c.get("h", c.get("high", 0.0)))
            l = float(c.get("l", c.get("low", 0.0)))
            cl = float(c.get("c", c.get("close", 0.0)))
            v = float(c.get("v", c.get("volume", 0.0)) or 0.0)
        except (ValueError, TypeError):
            continue
        if all(math.isfinite(value) for value in (h, l, cl, v)) and v > 0 and h >= l > 0 and l <= cl <= h:
            if l < lo:
                lo = l
            if h > hi:
                hi = h
    if not math.isfinite(lo) or not math.isfinite(hi) or hi <= lo:
        return None

    bin_h = (hi - lo) / float(bins)
    vols = [0.0] * bins
    total_vol = 0.0

    for c in slice_rows:
        try:
            v = float(c.get("v", c.get("volume", 0.0)) or 0.0)
            h = float(c.get("h", c.get("high", 0.0)))
            l = float(c.get("l", c.get("low", 0.0)))
            cl = float(c.get("c", c.get("close", 0.0)))
        except (ValueError, TypeError):
            continue
        if not all(math.isfinite(value) for value in (v, h, l, cl)) or v <= 0 or l <= 0 or h < l or not l <= cl <= h:
            continue
        typical = (h + l + cl) / 3.0
        for price, weight in ((l, 0.25), (typical, 0.5), (h, 0.25)):
            b = max(0, min(bins - 1, int(math.floor((price - lo) / bin_h))))
            vols[b] += v * weight
        total_vol += v

    if total_vol <= 0:
        return None

    max_vol = 0.0
    poc_idx = 0
    for b in range(bins):
        if vols[b] > max_vol:
            max_vol = vols[b]
            poc_idx = b

    target_va_vol = total_vol * value_area_pct
    va_vol = vols[poc_idx]
    va_upper = poc_idx
    va_lower = poc_idx

    while va_vol < target_va_vol and (va_upper < bins - 1 or va_lower > 0):
        next_up = vols[va_upper + 1] if va_upper + 1 < bins else -1.0
        next_down = vols[va_lower - 1] if va_lower - 1 >= 0 else -1.0
        if next_up >= next_down:
            va_upper += 1
            va_vol += next_up
        else:
            va_lower -= 1
            va_vol += next_down

    poc_price = lo + (poc_idx + 0.5) * bin_h
    vah_price = lo + (va_upper + 1) * bin_h
    val_price = lo + va_lower * bin_h

    return {
        "pocPrice": poc_price,
        "vahPrice": vah_price,
        "valPrice": val_price,
        "lo": lo,
        "hi": hi,
        "barCount": len(slice_rows),
        "period": len(slice_rows),
        "totalVol": total_vol,
    }


def compute_vp_score(
    current_px: float = 0.0,
    change_24h: float = 0.0,
    monthly_vp: Optional[Dict[str, Any]] = None,
    quarterly_vp: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Computes Volume Profile (Monthly 30D / Quarterly 90D) interaction sub-score [0, 100]."""
    try:
        px = float(current_px or 0.0)
        chg = float(change_24h or 0.0)
    except (ValueError, TypeError):
        px, chg = 0.0, 0.0

    m_vp = monthly_vp or {}
    q_vp = quarterly_vp or {}

    m_poc = float(m_vp.get("pocPrice") or m_vp.get("poc") or 0.0)
    m_vah = float(m_vp.get("vahPrice") or m_vp.get("vah") or 0.0)
    m_val = float(m_vp.get("valPrice") or m_vp.get("val") or 0.0)
    has_monthly = m_poc > 0 and m_vah >= m_poc and m_val > 0 and m_poc >= m_val

    q_poc = float(q_vp.get("pocPrice") or q_vp.get("poc") or 0.0)
    q_vah = float(q_vp.get("vahPrice") or q_vp.get("vah") or 0.0)
    q_val = float(q_vp.get("valPrice") or q_vp.get("val") or 0.0)
    has_quarterly = q_poc > 0 and q_vah >= q_poc and q_val > 0 and q_poc >= q_val

    poc = m_poc if has_monthly else q_poc
    vah = m_vah if has_monthly else q_vah
    val = m_val if has_monthly else q_val

    if not all(math.isfinite(x) for x in (px, poc, vah, val)) or px <= 0 or val <= 0 or poc < val or vah < poc:
        return {
            "score": 0, "poc": 0.0, "vah": 0.0, "val": 0.0,
            "distToPocPct": 0.0, "distToVahPct": 0.0, "distToValPct": 0.0,
            "isVahBreak": False, "isValBreak": False,
            "isTestingVah": False, "isTestingVal": False,
            "isPocExtended": False, "isPocReclaim": False,
        }

    dist_to_poc_pct = ((px - poc) / poc) * 100.0
    dist_to_vah_pct = ((px - vah) / vah) * 100.0 if vah > 0 else 0.0
    dist_to_val_pct = ((px - val) / val) * 100.0 if val > 0 else 0.0
    dist_to_quarterly_vah_pct = ((px - q_vah) / q_vah) * 100.0 if (has_quarterly and q_vah > 0) else 0.0
    dist_to_quarterly_val_pct = ((px - q_val) / q_val) * 100.0 if (has_quarterly and q_val > 0) else 0.0

    macro_vah = max(vah, q_vah) if (has_quarterly and q_vah > 0) else vah
    macro_val = min(val, q_val) if (has_quarterly and q_val > 0) else val
    dist_to_macro_vah_pct = ((px - macro_vah) / macro_vah) * 100.0 if macro_vah > 0 else dist_to_vah_pct
    dist_to_macro_val_pct = ((px - macro_val) / macro_val) * 100.0 if macro_val > 0 else dist_to_val_pct

    is_vah_break = bool(macro_vah > 0 and (macro_vah * 1.002 <= px <= macro_vah * 1.08) and chg > 1.0)
    is_val_break = bool(macro_val > 0 and (macro_val * 0.92 <= px <= macro_val * 0.998) and chg < -1.0)
    is_testing_monthly_vah = bool(vah > 0 and -2.5 <= dist_to_vah_pct <= 0.6 and chg > 0.5)
    is_testing_quarterly_vah = bool(has_quarterly and q_vah > 0 and -2.5 <= dist_to_quarterly_vah_pct <= 1.2 and chg > 0.5)
    is_testing_vah = is_testing_monthly_vah or is_testing_quarterly_vah
    is_testing_monthly_val = bool(val > 0 and -0.6 <= dist_to_val_pct <= 2.5 and chg < -0.5)
    is_testing_quarterly_val = bool(has_quarterly and q_val > 0 and -1.2 <= dist_to_quarterly_val_pct <= 2.5 and chg < -0.5)
    is_testing_val = is_testing_monthly_val or is_testing_quarterly_val
    is_poc_extended = abs(dist_to_poc_pct) >= 8.0
    is_poc_reclaim = abs(dist_to_poc_pct) <= 1.2 and abs(chg) >= 2.0

    effective_vah = q_vah if (has_quarterly and q_vah > vah and (px >= q_vah * 0.975 or is_vah_break)) else vah
    effective_val = q_val if (has_quarterly and q_val < val and (px <= q_val * 1.025 or is_val_break)) else val
    effective_dist_to_vah_pct = ((px - effective_vah) / effective_vah) * 100.0 if effective_vah > 0 else dist_to_vah_pct
    effective_dist_to_val_pct = ((px - effective_val) / effective_val) * 100.0 if effective_val > 0 else dist_to_val_pct

    base_score = min(70, round(100.0 * math.tanh(abs(dist_to_poc_pct) / 12.0)))
    if is_vah_break or is_val_break:
        base_score = max(base_score, 85)
    elif is_testing_vah or is_testing_val:
        base_score = max(base_score, 75)
    elif is_poc_extended:
        base_score = max(base_score, 70)
    elif is_poc_reclaim:
        base_score = max(base_score, 65)

    return {
        "score": min(100, max(0, base_score)),
        "poc": poc,
        "vah": effective_vah,
        "val": effective_val,
        "distToPocPct": dist_to_poc_pct,
        "distToVahPct": effective_dist_to_vah_pct,
        "distToValPct": effective_dist_to_val_pct,
        "isVahBreak": is_vah_break,
        "isValBreak": is_val_break,
        "isTestingVah": is_testing_vah,
        "isTestingVal": is_testing_val,
        "isPocExtended": is_poc_extended,
        "isPocReclaim": is_poc_reclaim,
    }


def compute_liquidity_pool_score(
    current_px: float = 0.0,
    change_24h: float = 0.0,
    clusters: Optional[List[Dict[str, Any]]] = None,
    liquidations: Optional[List[Dict[str, Any]]] = None,
    cvd_value: float = 0.0,
    now_ms: Optional[int] = None,
) -> Dict[str, Any]:
    """Computes Liquidity Cluster / Resting Pool Magnet sub-score [0, 100]."""
    try:
        px = float(current_px or 0.0)
        chg = float(change_24h or 0.0)
    except (ValueError, TypeError):
        px, chg = 0.0, 0.0

    rows = clusters if isinstance(clusters, list) else []
    liqs = liquidations if isinstance(liquidations, list) else []

    if px <= 0 or (not rows and not liqs):
        return {
            "score": 0, "magnetSide": "none", "poolNotional": 0.0,
            "overheadNotional": 0.0, "downsideNotional": 0.0,
            "nearestDistPct": 0.0, "isMagnetPull": False,
            "isCascadeRisk": False, "isSweepReversal": False,
            "sweepSide": "none", "sweepNotional": 0, "sweepPrice": None,
            "sweepTime": None, "sweepAgeMs": None, "sweepRejectionPct": None,
            "sweepSource": None, "sweepHasConflict": False,
        }

    now = now_ms if now_ms is not None else 0
    overhead_notional = 0.0
    downside_notional = 0.0
    nearest_overhead_pct = math.inf
    nearest_downside_pct = -math.inf
    is_sweep_reversal = False
    sweep = None
    sweep_sides = set()

    def time_ms(time):
        return time * 1000 if now > 100_000_000_000 and 0 < time < 100_000_000_000 else time

    def record_sweep(side, price, notional, time, source):
        nonlocal sweep, is_sweep_reversal
        is_sweep_reversal = True
        sweep_sides.add(side)
        if sweep is None or time > sweep["time"] or (time == sweep["time"] and notional > sweep["notional"]):
            sweep = dict(side=side, price=price, notional=notional, time=time, source=source)

    SIXTY_MIN_MS = 60 * 60 * 1000

    if rows:
        for c in rows:
            if not c or not isinstance(c, dict):
                continue
            try:
                c_px = float(c.get("price") or 0.0)
                notional = float(c.get("notional") or 0.0)
            except (ValueError, TypeError):
                continue
            if not math.isfinite(c_px) or c_px <= 0 or not math.isfinite(notional) or notional <= 0:
                continue

            dist_pct = ((c_px - px) / px) * 100.0
            abs_dist = abs(dist_pct)

            if c.get("cleared"):
                clear_time = time_ms(int(c.get("clearTime") or 0))
                side = str(c.get("side") or "").lower()
                rejected_above = px <= c_px * 0.998 and chg < 1 and side == "short"
                rejected_below = px >= c_px * 1.002 and chg > -1 and side == "long"
                if clear_time > 0 and 0 <= now - clear_time <= 20 * 60 * 1000 and abs_dist <= 2.5 and (rejected_above or rejected_below):
                    record_sweep("shorts" if rejected_above else "longs", c_px, notional, clear_time, "cleared-cluster")
                continue

            if 0.2 <= dist_pct <= 4.5:
                overhead_notional += notional
                nearest_overhead_pct = min(nearest_overhead_pct, dist_pct)
            elif -4.5 <= dist_pct <= -0.2:
                downside_notional += notional
                nearest_downside_pct = max(nearest_downside_pct, dist_pct)
    if liqs:
        for item in liqs:
            if not item or not isinstance(item, dict):
                continue
            try:
                c_px = float(item.get("px") or item.get("price") or 0.0)
                notional = float(item.get("value") or (float(item.get("sz", 0.0)) * float(item.get("px", 0.0))) or 0.0)
            except (ValueError, TypeError):
                continue
            if not math.isfinite(c_px) or c_px <= 0 or not math.isfinite(notional) or notional <= 0:
                continue

            t = int(item.get("time") or 0)
            t_ms = time_ms(t)
            age = now - t_ms
            if age < -60000 or age > SIXTY_MIN_MS:
                continue

            dist_pct = ((c_px - px) / px) * 100.0
            abs_dist = abs(dist_pct)

            s = str(item.get("side") or "").upper()
            is_long_liq = s in ("SELL", "S", "A")
            is_short_liq = s in ("BUY", "B")

            venue = str(item.get("venue") or "").lower()
            price_kind = str(item.get("priceKind") or "").lower()
            native_execution = (not venue or venue == "hyperliquid") and (not price_kind or price_kind == "execution")
            if native_execution and item.get("priceComparable") is not False and t_ms > 0 and 0 <= age <= 20 * 60 * 1000 and abs_dist <= 2.5 and notional >= 100_000:
                if is_short_liq and px <= c_px * 0.998 and chg < 1.0:
                    record_sweep("shorts", c_px, notional, t_ms, "executed-liquidation")
                elif is_long_liq and px >= c_px * 1.002 and chg > -1.0:
                    record_sweep("longs", c_px, notional, t_ms, "executed-liquidation")

            # Executed liquidations cannot supply resting stop-pool notional.

    is_magnet_pull = overhead_notional >= 250_000 and chg > 0.5
    is_cascade_risk = downside_notional >= 250_000 and chg < -0.5
    dominant_notional = max(overhead_notional, downside_notional)
    pool_notional = overhead_notional if is_magnet_pull else downside_notional if is_cascade_risk else dominant_notional

    magnet_side = "none"
    if is_magnet_pull:
        magnet_side = "shorts_overhead"
    elif is_cascade_risk:
        magnet_side = "longs_below"
    elif overhead_notional > downside_notional * 1.3:
        magnet_side = "shorts_overhead"
    elif downside_notional > overhead_notional * 1.3:
        magnet_side = "longs_below"
    elif dominant_notional > 0:
        magnet_side = "balanced"

    selected_overhead = is_magnet_pull or (not is_cascade_risk and overhead_notional >= downside_notional)
    nearest_dist_pct = nearest_overhead_pct if selected_overhead else nearest_downside_pct
    notional_score = min(65.0, (pool_notional / 1_000_000.0) * 45.0)
    if abs(nearest_dist_pct) <= 2.0:
        notional_score += 15.0

    if is_sweep_reversal:
        notional_score = max(notional_score, 85.0)
    elif is_magnet_pull or is_cascade_risk:
        notional_score = max(notional_score, 75.0)

    return {
        "score": min(100, round(notional_score)),
        "magnetSide": magnet_side,
        "poolNotional": pool_notional,
        "overheadNotional": overhead_notional,
        "downsideNotional": downside_notional,
        "nearestDistPct": nearest_dist_pct if math.isfinite(nearest_dist_pct) else 0.0,
        "isMagnetPull": is_magnet_pull,
        "isCascadeRisk": is_cascade_risk,
        "isSweepReversal": is_sweep_reversal,
        "sweepSide": sweep["side"] if sweep else "none",
        "sweepNotional": sweep["notional"] if sweep else 0,
        "sweepPrice": sweep["price"] if sweep else None,
        "sweepTime": sweep["time"] if sweep else None,
        "sweepAgeMs": now - sweep["time"] if sweep else None,
        "sweepRejectionPct": ((px - sweep["price"]) / sweep["price"]) * 100 if sweep else None,
        "sweepSource": sweep["source"] if sweep else None,
        "sweepHasConflict": len(sweep_sides) > 1,
    }


def compute_scaled_score(
    ext_score: int = 0,
    liq_score: int = 0,
    vol_score: int = 0,
    fund_score: int = 0,
    vwap_score: int = 0,
    cvd_score: int = 0,
    whale_score: int = 0,
    news_score: int = 0,
    mispricing_score: int = 0,
    vp_score: int = 0,
    pool_score: int = 0,
    is_testing_resist: bool = False,
    high_carry_friction: bool = False,
    is_absorption: bool = False,
    is_vp_breakout: bool = False,
    is_pool_magnet: bool = False,
    is_cvd_extreme: bool = False,
) -> int:
    """Non-linear scaling weights engine with confluence multipliers matching JS."""
    clamp = lambda v: max(0.0, min(100.0, float(v or 0.0)))
    c_ext = clamp(ext_score)
    c_liq = clamp(liq_score)
    c_vol = clamp(vol_score)
    c_fund = clamp(fund_score)
    c_vwap = clamp(vwap_score)
    c_cvd = clamp(cvd_score)
    c_whale = clamp(whale_score)
    c_news = clamp(news_score)
    c_mis = clamp(mispricing_score)
    c_vp = clamp(vp_score)
    c_pool = clamp(pool_score)

    w_vwap = 0.24 * (1.0 + math.pow(c_vwap / 100.0, 1.5))
    w_ext = 0.20 * (1.0 + math.pow(c_ext / 100.0, 1.5))
    w_vol = 0.20 * (1.0 + math.pow(c_vol / 100.0, 1.5))
    w_fund = 0.16 * (1.0 + math.pow(c_fund / 100.0, 1.5))
    w_liq = 0.15 * (1.0 + 0.6 * math.pow(c_liq / 100.0, 1.5))
    w_cvd = (0.22 * (1.0 + math.pow(c_cvd / 100.0, 1.5))) if c_cvd > 0 else 0.0
    w_whale = (0.12 * (1.0 + (0.9 if c_whale >= 65 else 0.6) * math.pow(c_whale / 100.0, 1.5))) if c_whale > 0 else 0.0
    w_news = (0.03 * (1.0 + math.pow(c_news / 100.0, 1.5))) if c_news > 0 else 0.0
    w_mis = (0.18 * (1.0 + math.pow(c_mis / 100.0, 1.5))) if c_mis > 0 else 0.0
    w_vp = (0.18 * (1.0 + math.pow(c_vp / 100.0, 1.5))) if c_vp > 0 else 0.0
    w_pool = (0.12 * (1.0 + 0.6 * math.pow(c_pool / 100.0, 1.5))) if c_pool > 0 else 0.0

    if is_testing_resist:
        w_vwap *= 1.8
        if high_carry_friction:
            w_fund *= 1.6
    if is_absorption or is_cvd_extreme:
        if w_cvd > 0:
            w_cvd *= 1.8
        if is_absorption and w_whale > 0:
            w_whale *= 1.35
    if is_vp_breakout and w_vp > 0:
        w_vp *= 1.8
    if is_pool_magnet and w_pool > 0:
        w_pool *= 1.25

    total_weight = w_ext + w_liq + w_vol + w_fund + w_vwap + w_cvd + w_whale + w_news + w_mis + w_vp + w_pool
    weighted = (
        w_ext * c_ext
        + w_liq * c_liq
        + w_vol * c_vol
        + w_fund * c_fund
        + w_vwap * c_vwap
        + w_cvd * c_cvd
        + w_whale * c_whale
        + w_news * c_news
        + w_mis * c_mis
        + w_vp * c_vp
        + w_pool * c_pool
    ) / total_weight

    all_scores = [c_ext, c_liq, c_vol, c_fund, c_vwap, c_cvd, c_whale, c_mis, c_vp, c_pool]
    price_active = sum(1 for s in (c_ext, c_vwap, c_vp) if s >= 45)
    non_price_active = sum(1 for s in (c_liq, c_vol, c_fund, c_cvd, c_whale, c_mis, c_pool) if s >= 45)
    active_factors = non_price_active + (price_active if non_price_active > 0 else min(2, price_active))

    confluence_mult = 1.0
    if active_factors >= 5:
        confluence_mult = 1.25
    elif active_factors == 4:
        confluence_mult = 1.18
    elif active_factors == 3:
        confluence_mult = 1.10
    elif active_factors == 2:
        confluence_mult = 1.05

    structural_peak = max(c_ext, c_liq, c_vol, c_fund, c_vwap, c_cvd, c_mis, c_vp)
    flow_peak = max(c_whale, c_pool)
    max_factor = (
        structural_peak
        if flow_peak <= structural_peak
        else round(structural_peak + min(26.0, (flow_peak - structural_peak) * 0.55))
    )
    composite = (0.50 * max_factor + 0.50 * weighted) * confluence_mult
    return min(100, round(composite))


def compute_macro_range(
    current_px: float,
    ath: Optional[float] = None,
    atl: Optional[float] = None,
    vwap_365d: Optional[float] = None,
    dist_to_avwap_year_pct: Optional[float] = None,
) -> Tuple[Optional[float], Optional[float], Optional[float], bool, bool]:
    dist_from_ath_pct = None
    dist_from_atl_pct = None
    range_percentile = None

    if ath is not None and ath > 0 and current_px > 0:
        dist_from_ath_pct = ((current_px - ath) / ath) * 100.0
    if atl is not None and atl > 0 and current_px > 0:
        dist_from_atl_pct = ((current_px - atl) / atl) * 100.0
    if ath is not None and atl is not None and ath > atl and current_px > 0:
        range_percentile = max(0.0, min(100.0, ((current_px - atl) / (ath - atl)) * 100.0))

    if range_percentile is not None:
        is_macro_low = range_percentile <= 35.0 or (dist_from_ath_pct is not None and dist_from_ath_pct <= -50.0)
        is_macro_high = (not is_macro_low) and (
            range_percentile >= 70.0
            or (dist_from_ath_pct is not None and dist_from_ath_pct >= -20.0)
            or (dist_to_avwap_year_pct is not None and dist_to_avwap_year_pct >= 25.0 and range_percentile >= 60.0)
        )
    elif vwap_365d is not None and vwap_365d > 0 and current_px > 0:
        is_macro_low = current_px < vwap_365d * 0.75
        is_macro_high = (not is_macro_low) and (current_px > vwap_365d * 1.25)
    elif dist_to_avwap_year_pct is not None and current_px > 0:
        is_macro_low = False
        is_macro_high = dist_to_avwap_year_pct >= 25.0
    else:
        is_macro_low = False
        is_macro_high = False

    return dist_from_ath_pct, dist_from_atl_pct, range_percentile, is_macro_low, is_macro_high


def _fmt_vol(n: float) -> str:
    n = float(n or 0.0)
    abs_n = abs(n)
    sign = "-" if n < 0 else ""
    if abs_n >= 1e9:
        return f"{sign}{abs_n / 1e9:.2f}B"
    if abs_n >= 1e6:
        return f"{sign}{abs_n / 1e6:.2f}M"
    if abs_n >= 1e3:
        return f"{sign}{abs_n / 1e3:.2f}K"
    return f"{sign}{abs_n:.2f}"


def _fmt_price(n: float, coin: str = "") -> str:
    val = float(n or 0.0)
    if val == 0.0:
        return "0.00"
    if val < 0:
        return "0"
    log10 = math.floor(math.log10(val))
    decimals = max(0, min(3, 4 - log10))
    s = f"{val:.{decimals}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def classify_signal_stage(
    coin: str = "",
    archetype: str = Archetypes.WATCH,
    setup_direction: str = "neutral",
    setup_evidence: Optional[Dict[str, Any]] = None,
    current_px: float = 0.0,
    change_24h: float = 0.0,
    ext_score: float = 0.0,
    vol_score: float = 0.0,
    fund_score: float = 0.0,
    vwap_metrics: Optional[Dict[str, Any]] = None,
    vp_data: Optional[Dict[str, Any]] = None,
    cvd_data: Optional[Dict[str, Any]] = None,
    pool_data: Optional[Dict[str, Any]] = None,
    whale_data: Optional[Dict[str, Any]] = None,
    active_indicators: Optional[Dict[str, Any]] = None,
    is_upside_climax: bool = False,
    is_downside_climax: bool = False,
    is_bottom_reversal: bool = False,
    is_extended_recovery: bool = False,
    is_top_breakdown: bool = False,
    is_top_pullback: bool = False,
    is_breaking_out_30d: bool = False,
    is_breaking_down_30d: bool = False,
    is_healthy_momentum: bool = False,
    is_healthy_momentum_short: bool = False,
    is_vp_vah_break: bool = False,
    is_vp_val_break: bool = False,
    is_liq_sweep_reversal: bool = False,
    is_whale_absorption: bool = False,
    is_whale_absorption_short: bool = False,
    has_short_squeeze_execution: bool = False,
    has_long_squeeze_execution: bool = False,
    is_testing_30d_resist: bool = False,
    is_testing_90d_resist: bool = False,
    is_testing_7d_support: bool = False,
    is_testing_90d_support: bool = False,
    is_testing_avwap_high: bool = False,
    is_reclaiming_avwap_high: bool = False,
    is_testing_avwap_low: bool = False,
    is_losing_avwap_low: bool = False,
    has_avwap_resist: bool = False,
    resolved_ath: Optional[float] = None,
    resolved_atl: Optional[float] = None,
    vwap30d: Optional[float] = None,
    vwap7d: Optional[float] = None,
    avwap_high: Optional[float] = None,
    avwap_low: Optional[float] = None,
    active_candle: Optional[Dict[str, Any]] = None,
    is_avwap_bull_stack: bool = False,
    is_avwap_bear_stack: bool = False,
    is_macro_bull_stack: bool = False,
    is_macro_bear_stack: bool = False,
    active_vwap_support_level: Optional[float] = None,
    active_vwap_resist_level: Optional[float] = None,
) -> Dict[str, Any]:
    setup_evidence = setup_evidence or {}
    vwap_metrics = vwap_metrics or {}
    vp_data = vp_data or {}
    cvd_data = cvd_data or {}
    pool_data = pool_data or {}
    whale_data = whale_data or {}
    active_indicators = active_indicators or {}

    has_conflict = bool(
        setup_evidence.get("hasConflict") is True
        or setup_evidence.get("confirmation") == "contested"
        or setup_evidence.get("presentation") == "watch"
    )

    if setup_direction == "neutral" or archetype == Archetypes.WATCH or has_conflict:
        reason = "Market structure is developing or evidence is contested; directional confirmation is pending."
        if has_conflict:
            conflicts = setup_evidence.get("conflicts", [])
            reason = f"Contested/conflicting evidence: {'; '.join(conflicts) if conflicts else 'opposing orderflow/signals'}."
        elif archetype == Archetypes.VOL_SQUEEZE:
            reason = "Volatility compression squeeze; direction and breakout confirmation pending."
        elif archetype == Archetypes.HIGH_TURNOVER:
            reason = "Elevated volume turnover without net directional breakout; direction pending."
        watch_level = (active_vwap_resist_level if archetype == Archetypes.VWAP_RESIST else (active_vwap_support_level if archetype == Archetypes.VWAP_SUPPORT else None))
        return {
            "stage": SignalStages.NEUTRAL_WATCH,
            "stageLabel": "WATCH",
            "reason": reason,
            "invalidationPrice": None,
            "supportResistanceLevel": watch_level,
            "tacticalPlay": "Stand aside or monitor for a confirmed directional break / structural defense.",
            "isConfirmed": False,
            "isEarlyDca": False,
            "executionProfile": {
                "stage": SignalStages.NEUTRAL_WATCH,
                "type": "watch",
                "invalidationPrice": None,
                "supportResistanceLevel": watch_level,
                "guidance": reason,
            },
        }

    # Multi-horizon stack helpers
    is_multi_horizon_long = (
        bool(active_indicators.get("isAvwapBullStack"))
        or is_avwap_bull_stack is True
        or bool(active_indicators.get("isMacroBullStack"))
        or is_macro_bull_stack is True
        or is_reclaiming_avwap_high is True
    )
    is_multi_horizon_short = (
        bool(active_indicators.get("isAvwapBearStack"))
        or is_avwap_bear_stack is True
        or bool(active_indicators.get("isMacroBearStack"))
        or is_macro_bear_stack is True
        or is_losing_avwap_low is True
    )

    # 1. CONFIRMED DIRECTIONAL PIPELINE (Early Confirm -> Mid Confirm -> Late Confirm)
    is_base_confirmed = False
    confirm_level = "mid"  # 'early', 'mid', or 'late'
    confirmed_reason = ""
    invalidation_price = None
    support_resistance_level = None
    has_cvd_headwind = bool(setup_evidence.get("hasCvdHeadwind")) if setup_evidence else False

    if archetype == Archetypes.BREAKOUT_LONG:
        is_base_confirmed = True
        sigma30d = float(active_indicators.get("sigma30d", 0.0)) if active_indicators and active_indicators.get("sigma30d") else None
        support_resistance_level = avwap_high if is_reclaiming_avwap_high else vwap30d
        sigma_buffer = (0.60 * sigma30d) if sigma30d else ((support_resistance_level * 0.01) if support_resistance_level else (current_px * 0.01))
        invalidation_price = min(support_resistance_level - sigma_buffer, current_px * 0.97) if support_resistance_level else (current_px * 0.97)
        if is_multi_horizon_long:
            confirm_level = "late"
            confirmed_reason = f"Confirmed macro breakout with multi-horizon stack alignment above ${_fmt_price(support_resistance_level, coin)}."
        else:
            confirm_level = "mid"
            confirmed_reason = (
                f"Confirmed reclaim of Anchor High VWAP (${_fmt_price(avwap_high, coin)}) with sustained bullish expansion."
                if is_reclaiming_avwap_high
                else f"Confirmed breakout above 30D rolling VWAP (${_fmt_price(vwap30d, coin)}) with volume confirmation."
            )
    elif archetype == Archetypes.BREAKDOWN_SHORT:
        is_base_confirmed = True
        sigma30d = float(active_indicators.get("sigma30d", 0.0)) if active_indicators and active_indicators.get("sigma30d") else None
        support_resistance_level = avwap_low if is_losing_avwap_low else vwap30d
        sigma_buffer = (0.60 * sigma30d) if sigma30d else ((support_resistance_level * 0.01) if support_resistance_level else (current_px * 0.01))
        invalidation_price = max(support_resistance_level + sigma_buffer, current_px * 1.03) if support_resistance_level else (current_px * 1.03)
        if is_multi_horizon_short:
            confirm_level = "late"
            confirmed_reason = f"Confirmed macro breakdown with multi-horizon stack alignment below ${_fmt_price(support_resistance_level, coin)}."
        else:
            confirm_level = "mid"
            confirmed_reason = (
                f"Confirmed breakdown below Anchor Low VWAP (${_fmt_price(avwap_low, coin)}) with downward expansion."
                if is_losing_avwap_low
                else f"Confirmed breakdown below 30D rolling VWAP (${_fmt_price(vwap30d, coin)}) with volume confirmation."
            )
    elif archetype == Archetypes.TOP_BREAKDOWN:
        is_base_confirmed = True
        confirm_level = "mid"
        sigma30d = float(active_indicators.get("sigma30d", 0.0)) if active_indicators and active_indicators.get("sigma30d") else None
        support_resistance_level = vp_data.get("poc") if float(vp_data.get("poc", 0.0) or 0.0) > 0 else (vwap30d if float(vwap30d or 0.0) > 0 else None)
        sigma_buffer = (0.60 * sigma30d) if sigma30d else ((support_resistance_level * 0.01) if support_resistance_level else (current_px * 0.01))
        invalidation_price = max(support_resistance_level + sigma_buffer, current_px * 1.03) if support_resistance_level else (current_px * 1.03)
        confirmed_reason = "Confirmed structural breakdown below 30D VWAP and Value Area POC from macro cycle highs."
    elif archetype == Archetypes.VP_VAH_BREAK:
        is_base_confirmed = True
        confirm_level = "late" if is_multi_horizon_long else "mid"
        sigma30d = float(active_indicators.get("sigma30d", 0.0)) if active_indicators and active_indicators.get("sigma30d") else None
        support_resistance_level = vp_data.get("vah")
        sigma_buffer = (0.60 * sigma30d) if sigma30d else ((support_resistance_level * 0.01) if support_resistance_level else (current_px * 0.01))
        invalidation_price = min(support_resistance_level - sigma_buffer, current_px * 0.97) if support_resistance_level else (current_px * 0.97)
        confirmed_reason = f"Confirmed auction expansion above Value Area High (${_fmt_price(vp_data.get('vah'), coin)})."
    elif archetype == Archetypes.VP_VAL_BREAK:
        is_base_confirmed = True
        confirm_level = "late" if is_multi_horizon_short else "mid"
        sigma30d = float(active_indicators.get("sigma30d", 0.0)) if active_indicators and active_indicators.get("sigma30d") else None
        support_resistance_level = vp_data.get("val")
        sigma_buffer = (0.60 * sigma30d) if sigma30d else ((support_resistance_level * 0.01) if support_resistance_level else (current_px * 0.01))
        invalidation_price = max(support_resistance_level + sigma_buffer, current_px * 1.03) if support_resistance_level else (current_px * 1.03)
        confirmed_reason = f"Confirmed auction failure and breakdown below Value Area Low (${_fmt_price(vp_data.get('val'), coin)})."
    elif archetype == Archetypes.MOMENTUM_LONG:
        is_base_confirmed = True
        confirm_level = "late" if (abs(change_24h) >= 4.0 or is_multi_horizon_long) else "mid"
        support_resistance_level = vwap7d if float(vwap7d or 0.0) > 0 else None
        invalidation_price = min(current_px * 0.985, support_resistance_level * 0.985) if support_resistance_level else (current_px * 0.96)
        confirmed_reason = f"Confirmed upward trend momentum (+{change_24h:.1f}% 24h) with strong volume turnover."
    elif archetype == Archetypes.MOMENTUM_SHORT:
        is_base_confirmed = True
        confirm_level = "late" if (abs(change_24h) >= 4.0 or is_multi_horizon_short) else "mid"
        support_resistance_level = vwap7d if float(vwap7d or 0.0) > 0 else None
        invalidation_price = max(current_px * 1.015, support_resistance_level * 1.015) if support_resistance_level else (current_px * 1.04)
        confirmed_reason = f"Confirmed downward trend momentum ({change_24h:.1f}% 24h) with strong volume turnover."
    elif archetype == Archetypes.ABSORPTION_LONG:
        is_base_confirmed = True
        confirm_level = "early"
        support_resistance_level = float((active_indicators.get("lastWhaleMarker") or {}).get("price", 0.0) or 0.0) or None
        invalidation_price = min(current_px * 0.985, support_resistance_level * 0.985) if support_resistance_level else (current_px * 0.97)
        confirmed_reason = f"Confirmed sell-print absorption: buyer taker flow pushed price above qualifying large print (${_fmt_price(support_resistance_level, coin)})."
    elif archetype == Archetypes.ABSORPTION_SHORT:
        is_base_confirmed = True
        confirm_level = "early"
        support_resistance_level = float((active_indicators.get("lastWhaleMarker") or {}).get("price", 0.0) or 0.0) or None
        invalidation_price = max(current_px * 1.015, support_resistance_level * 1.015) if support_resistance_level else (current_px * 1.03)
        confirmed_reason = f"Confirmed buy-print absorption: seller taker flow pushed price below qualifying large print (${_fmt_price(support_resistance_level, coin)})."
    elif archetype == Archetypes.LIQ_SWEEP_REV and pool_data.get("isSweepReversal"):
        is_base_confirmed = True
        confirm_level = "early"
        support_resistance_level = pool_data.get("sweepPrice")
        invalidation_price = (
            (min(current_px * 0.985, support_resistance_level * 0.99) if support_resistance_level else current_px * 0.98)
            if setup_direction == "long"
            else (max(current_px * 1.015, support_resistance_level * 1.01) if support_resistance_level else current_px * 1.02)
        )
        confirmed_reason = f"Confirmed liquidity sweep reversal: resting stops swept at ${_fmt_price(pool_data.get('sweepPrice'), coin)} with immediate directional rejection."
    elif archetype in (Archetypes.SHORT_SQUEEZE, Archetypes.LONG_SQUEEZE) and (has_short_squeeze_execution or has_long_squeeze_execution):
        is_base_confirmed = True
        confirm_level = "mid"
        support_resistance_level = (current_px * 0.97 if setup_direction == "long" else current_px * 1.03) if current_px > 0 else None
        invalidation_price = support_resistance_level
        side_label = "short" if setup_direction == "long" else "long"
        confirmed_reason = f"Confirmed {side_label} squeeze: recent executed liquidation burst verified forced covering."
    elif archetype == Archetypes.BOTTOM_REV and (vol_score >= 45 or is_whale_absorption or (vwap30d and current_px > vwap30d)):
        is_base_confirmed = True
        confirm_level = "early"
        c_low = float(active_candle.get("low", 0) or 0) if active_candle else 0.0
        support_resistance_level = c_low if (c_low > 0 and c_low < current_px) else (resolved_atl or (current_px * 0.95))
        invalidation_price = max(current_px * 0.93, min(current_px * 0.98, support_resistance_level * 0.985))
        confirmed_reason = "Confirmed bottom reversal: strong volume expansion off macro lows with base defense."
    elif archetype == Archetypes.RECOVERY_RALLY and (vol_score >= 45 or is_whale_absorption or (vwap30d and current_px > vwap30d)):
        is_base_confirmed = True
        confirm_level = "mid"
        support_resistance_level = (vp_data.get("vah") if vp_data else None) or vwap30d
        invalidation_price = max(current_px * 0.93, min(current_px * 0.98, support_resistance_level * 0.97)) if support_resistance_level else (current_px * 0.94)
        confirmed_reason = "Confirmed recovery rally: sustained expansion above recent value with active volume support."
    elif archetype == Archetypes.CLIMAX_TOP and active_candle and float(active_candle.get("close", 0) or 0) < float(active_candle.get("open", 0) or 0):
        is_base_confirmed = True
        confirm_level = "early"
        c_high = float(active_candle.get("high", 0) or 0)
        support_resistance_level = max(c_high, current_px) if c_high > 0 else current_px
        invalidation_price = max(current_px * 1.015, min(current_px * 1.08, c_high * 1.005)) if c_high > 0 else (current_px * 1.02)
        confirmed_reason = "Confirmed exhaustion top: bearish rejection candle printed off highs."
    elif archetype == Archetypes.CLIMAX_BOTTOM and active_candle and float(active_candle.get("close", 0) or 0) > float(active_candle.get("open", 0) or 0):
        is_base_confirmed = True
        confirm_level = "early"
        c_low = float(active_candle.get("low", 0) or 0)
        support_resistance_level = min(c_low, current_px) if c_low > 0 else current_px
        invalidation_price = min(current_px * 0.985, max(current_px * 0.92, c_low * 0.995)) if c_low > 0 else (current_px * 0.98)
        confirmed_reason = "Confirmed capitulation bottom: bullish reversal candle printed off lows."
    elif archetype == Archetypes.VWAP_SUPPORT and active_candle and float(active_candle.get("close", 0) or 0) > float(active_candle.get("open", 0) or 0) and setup_direction == "long":
        ref = active_vwap_support_level or vwap30d or vwap7d or current_px
        c_low = float(active_candle.get("low", 0) or 0)
        has_tested_support = (c_low <= ref * 1.005) if c_low > 0 else (current_px <= ref * 1.005)
        if has_tested_support:
            is_base_confirmed = True
            confirm_level = "early"
            sigma30d = float(active_indicators.get("sigma30d", 0.0)) if active_indicators and active_indicators.get("sigma30d") else None
            support_resistance_level = ref
            sigma_buffer = (0.60 * sigma30d) if sigma30d else (ref * 0.015)
            raw_inv = min(ref - sigma_buffer, (c_low * 0.995) if c_low > 0 else (current_px * 0.97))
            invalidation_price = min(current_px * 0.99, max(current_px * 0.95, raw_inv))
            confirmed_reason = f"Confirmed VWAP support bounce: bullish reaction candle printed off {'30D' if support_resistance_level == vwap30d else '7D'} VWAP (${_fmt_price(support_resistance_level, coin)})."
    elif archetype == Archetypes.VWAP_RESIST and active_candle and float(active_candle.get("close", 0) or 0) < float(active_candle.get("open", 0) or 0) and setup_direction == "short":
        ref = active_vwap_resist_level or vwap30d or vwap7d or current_px
        c_high = float(active_candle.get("high", 0) or 0)
        has_tested_resist = (c_high >= ref * 0.995) if c_high > 0 else (current_px >= ref * 0.995)
        if has_tested_resist:
            is_base_confirmed = True
            confirm_level = "early"
            sigma30d = float(active_indicators.get("sigma30d", 0.0)) if active_indicators and active_indicators.get("sigma30d") else None
            support_resistance_level = ref
            sigma_buffer = (0.60 * sigma30d) if sigma30d else (ref * 0.015)
            raw_inv = max(ref + sigma_buffer, (c_high * 1.005) if c_high > 0 else (current_px * 1.03))
            invalidation_price = max(current_px * 1.01, min(current_px * 1.05, raw_inv))
            confirmed_reason = f"Confirmed VWAP resistance rejection: bearish reaction candle printed off {'30D' if support_resistance_level == vwap30d else '7D'} VWAP (${_fmt_price(support_resistance_level, coin)})."

    if has_cvd_headwind:
        is_base_confirmed = False
        support_resistance_level = None
        invalidation_price = None

    if is_base_confirmed:
        stage = (
            SignalStages.LATE_CONFIRM if confirm_level == "late"
            else SignalStages.EARLY_CONFIRM if confirm_level == "early"
            else SignalStages.MID_CONFIRM
        )
        stage_label = (
            "LATE CONFIRM" if confirm_level == "late"
            else "EARLY CONFIRM" if confirm_level == "early"
            else "MID CONFIRM"
        )
        inv_str = f"${_fmt_price(invalidation_price, coin)}" if invalidation_price else "structural invalidation"
        tactical_play = (
            f"Late Confirm: Mature trend expansion with multi-horizon stack alignment. Ride continuation with trailing stop along 7D VWAP ({inv_str})."
            if confirm_level == "late"
            else f"Early Confirm: Initial reversal pivot / level defense verified by orderflow. Enter with tight stop anchored behind pivot ({inv_str})."
            if confirm_level == "early"
            else f"Mid Confirm: Structural breakout/breakdown confirmed with volume expansion. Enter with technical stop anchored behind broken level ({inv_str})."
        )

        return {
            "stage": stage,
            "stageLabel": stage_label,
            "reason": confirmed_reason,
            "invalidationPrice": invalidation_price,
            "supportResistanceLevel": support_resistance_level,
            "tacticalPlay": tactical_play,
            "isConfirmed": True,
            "isEarlyDca": False,
            "executionProfile": {
                "stage": stage,
                "type": "confirmed_directional",
                "invalidationPrice": invalidation_price,
                "supportResistanceLevel": support_resistance_level,
                "guidance": f"Confirmed directional trade. Place stop-loss around {inv_str}.",
            },
        }

    # 2. DCA SCALE-IN PIPELINE (Early DCA -> Mid DCA -> Late DCA)
    dca_level = "early"  # 'early', 'mid', or 'late'
    early_reason = ""
    dca_boundary_price = None

    cvd_val = cvd_data.get("cvdValue")
    is_floor = cvd_data.get("isExtremeFloor") or (cvd_val is not None and cvd_val <= -0.80)
    is_ceil = cvd_data.get("isExtremeCeiling") or (cvd_val is not None and cvd_val >= 0.80)

    if archetype == Archetypes.CLIMAX_BOTTOM:
        dca_level = "early"
        early_reason = f"Capitulation flush ({change_24h:.1f}% 24h); knife is moving without verified support base. Scale-in Tranche 1."
        near_atl = resolved_atl if (resolved_atl and resolved_atl >= current_px * 0.85) else None
        dca_boundary_price = max(current_px * 0.88, min(current_px * 0.94, near_atl * 0.95) if near_atl else (current_px * 0.90))
    elif archetype == Archetypes.CLIMAX_TOP:
        dca_level = "early"
        early_reason = f"Parabolic blow-off pump (+{change_24h:.1f}% 24h); upside exhaustion anticipation without confirmed bearish reversal bar. Short ladder Tranche 1."
        near_ath = resolved_ath if (resolved_ath and resolved_ath <= current_px * 1.15) else None
        dca_boundary_price = min(current_px * 1.12, max(current_px * 1.06, near_ath * 1.05) if near_ath else (current_px * 1.10))
    elif archetype == Archetypes.LIQ_FLUSH:
        dca_level = "early"
        early_reason = f"Liquidation waterfall cascade ({change_24h:.1f}% 24h); orderbook under stress; rebound unconfirmed. Scale-in Tranche 1."
        dca_boundary_price = current_px * 0.92
    elif archetype == Archetypes.EXTENDED and (abs(change_24h) >= 15.0 or ext_score >= 80):
        dca_level = "early"
        early_reason = f"Acute multi-sigma baseline displacement ({'+' if change_24h >= 0 else ''}{change_24h:.1f}%); mean-reversion anticipation. Scale-in Tranche 1."
        dca_boundary_price = (current_px * 1.08) if change_24h > 0 else (current_px * 0.92)
    elif archetype in (Archetypes.CVD_LONG, Archetypes.CVD_SHORT) and (is_floor or is_ceil):
        dca_level = "early"
        ext_desc = "extreme CVD discount floor" if is_floor else "extreme CVD premium ceiling"
        early_reason = f"Acute statistical price/volume dislocation ({ext_desc}); reversal unconfirmed. Scale-in Tranche 1."
        dca_boundary_price = (current_px * 0.93) if setup_direction == "long" else (current_px * 1.07)
    elif archetype == Archetypes.BOTTOM_REV:
        dca_level = "late"
        early_reason = f"Base formation in macro lower range ({'+' if change_24h >= 0 else ''}{change_24h:.1f}% 24h); volume expansion pending. Scale-in Tranche 3."
        c_low = float(active_candle.get("low", 0) or 0) if active_candle else 0.0
        near_atl = resolved_atl if (resolved_atl and resolved_atl >= current_px * 0.85) else None
        support_resistance_level = c_low if (c_low > 0 and c_low < current_px and c_low >= current_px * 0.85) else near_atl
        ref_level = support_resistance_level or (current_px * 0.95)
        dca_boundary_price = max(current_px * 0.90, min(current_px * 0.95, ref_level * 0.97))
    elif archetype == Archetypes.RECOVERY_RALLY:
        dca_level = "late"
        early_reason = f"Extended recovery rally in lower historical range (+{change_24h:.1f}% 24h); pullback to recent value/VWAP unconfirmed. Scale-in Tranche 3 near value support."
        support_resistance_level = (vp_data.get("vah") if vp_data else None) or vwap30d
        ref_level = support_resistance_level or (current_px * 0.95)
        dca_boundary_price = max(current_px * 0.88, min(current_px * 0.95, ref_level * 0.96))
    elif archetype == Archetypes.LIQ_MAGNET:
        dca_level = "late"
        early_reason = "Price magnetizing toward resting stop pool; sweep anticipation near inflection. Scale-in Tranche 3."
        support_resistance_level = pool_data.get("nearestPoolPrice")
        dca_boundary_price = (current_px * 0.95) if setup_direction == "long" else (current_px * 1.05)
    elif archetype in (Archetypes.CVD_LONG, Archetypes.CVD_SHORT) and abs(change_24h) <= 2.5:
        dca_level = "late"
        early_reason = f"Absorption / divergence consolidating near support/resistance ({'+' if change_24h >= 0 else ''}{change_24h:.1f}% 24h); base ripening. Scale-in Tranche 3."
        dca_boundary_price = (current_px * 0.95) if setup_direction == "long" else (current_px * 1.05)
    elif archetype == Archetypes.VWAP_SUPPORT:
        dca_level = "mid"
        sigma30d = float(active_indicators.get("sigma30d", 0.0)) if active_indicators and active_indicators.get("sigma30d") else None
        support_resistance_level = active_vwap_support_level or vwap7d or vwap30d or None
        ref = support_resistance_level or current_px
        sigma_buffer = (0.60 * sigma30d) if sigma30d else (ref * 0.015)
        dca_boundary_price = min(ref - sigma_buffer, current_px * 0.97)
        early_reason = (
            f"Testing VWAP support in macro trend; weekly CVD trend is lagging. Scale-in Tranche 2 into support (${_fmt_price(ref, coin)}); await confirmation candle."
            if has_cvd_headwind
            else f"Testing VWAP support {'on pullback' if change_24h <= 0 else 'on consolidation'}; hold and bounce unconfirmed. Scale-in Tranche 2 into support."
        )
    elif archetype == Archetypes.VWAP_RESIST:
        dca_level = "mid"
        sigma30d = float(active_indicators.get("sigma30d", 0.0)) if active_indicators and active_indicators.get("sigma30d") else None
        support_resistance_level = active_vwap_resist_level or vwap30d or vwap7d or None
        ref = support_resistance_level or current_px
        sigma_buffer = (0.60 * sigma30d) if sigma30d else (ref * 0.015)
        dca_boundary_price = max(ref + sigma_buffer, current_px * 1.03)
        early_reason = (
            f"Testing VWAP resistance in macro trend; weekly CVD trend is lagging. Short ladder Tranche 2 into resistance (${_fmt_price(ref, coin)}); await confirmation candle."
            if has_cvd_headwind
            else f"Testing VWAP resistance {'on rally' if change_24h >= 0 else 'from below'}; rejection unconfirmed. Short ladder Tranche 2 into resistance."
        )
    elif archetype == Archetypes.VP_RANGE_FADE:
        dca_level = "mid"
        testing_level = "VAH" if vp_data.get("isTestingVah") else "VAL"
        early_reason = f"Testing Value Area edge ({testing_level}); mean-reversion fade unconfirmed. Scale-in Tranche 2."
        support_resistance_level = vp_data.get("vah") if vp_data.get("isTestingVah") else vp_data.get("val")
        if vp_data.get("isTestingVah"):
            dca_boundary_price = max(current_px * 1.02, vp_data.get("vah") * 1.03) if vp_data.get("vah") else (current_px * 1.03)
        else:
            dca_boundary_price = min(current_px * 0.98, vp_data.get("val") * 0.97) if vp_data.get("val") else (current_px * 0.97)
    elif archetype in (Archetypes.SHORT_SQUEEZE, Archetypes.LONG_SQUEEZE):
        dca_level = "mid"
        funding_rate = setup_evidence.get("funding")
        fund_text = f"{funding_rate * 100:.3f}%/h" if funding_rate is not None else "high"
        early_reason = f"Squeeze risk from extreme predicted funding ({fund_text if fund_score >= 30 else 'high'}); liquidation burst unconfirmed. Tranche 2."
        dca_boundary_price = (current_px * 0.95) if setup_direction == "long" else (current_px * 1.05)
    elif archetype == Archetypes.TOP_PULLBACK:
        dca_level = "mid"
        early_reason = f"Pullback from upper range ({change_24h:.1f}% 24h); structural levels unbroken. Scale-in Tranche 2."
        dca_boundary_price = current_px * 1.04
    elif archetype == Archetypes.EXTENDED:
        dca_level = "mid"
        early_reason = f"Moderate baseline extension ({'+' if change_24h >= 0 else ''}{change_24h:.1f}%); mean-reversion anticipation. Scale-in Tranche 2."
        dca_boundary_price = (current_px * 1.06) if change_24h > 0 else (current_px * 0.94)
    elif archetype in (Archetypes.CVD_LONG, Archetypes.CVD_SHORT):
        dca_level = "mid"
        early_reason = "CVD divergence developing; directional reversal unconfirmed. Scale-in Tranche 2."
        dca_boundary_price = (current_px * 0.94) if setup_direction == "long" else (current_px * 1.06)
    elif archetype in (Archetypes.WHALE_ACCUMULATION, Archetypes.WHALE_DISTRIBUTION):
        dca_level = "late"
        is_acc = archetype == Archetypes.WHALE_ACCUMULATION
        is_print = whale_data.get("evidenceSource") == "print"
        src_label = ("large buy print" if is_print else "buy-dominant flow") if is_acc else ("large sell print" if is_print else "sell-dominant flow")
        early_reason = (
            f"Whale accumulation in progress ({src_label}); breakout unconfirmed. Scale-in Tranche 3."
            if is_acc
            else f"Whale distribution in progress ({src_label}); breakdown unconfirmed. Short ladder Tranche 3."
        )
        last_marker = active_indicators.get("lastWhaleMarker") if isinstance(active_indicators, dict) else None
        support_resistance_level = float(last_marker.get("price")) if last_marker and last_marker.get("price") else None
        if setup_direction == "long":
            dca_boundary_price = min(current_px * 0.95, support_resistance_level * 0.96) if support_resistance_level else (current_px * 0.95)
        else:
            dca_boundary_price = max(current_px * 1.05, support_resistance_level * 1.04) if support_resistance_level else (current_px * 1.05)
    else:
        dca_level = "mid"
        early_reason = f"Developing tactical opportunity ({'+' if change_24h >= 0 else ''}{change_24h:.1f}% 24h); structural confirmation pending. Scale-in Tranche 2."
        dca_boundary_price = (current_px * 0.94) if setup_direction == "long" else (current_px * 1.06)

    stage = (
        SignalStages.LATE_DCA if dca_level == "late"
        else SignalStages.MID_DCA if dca_level == "mid"
        else SignalStages.EARLY_DCA
    )
    stage_label = (
        "LATE DCA" if dca_level == "late"
        else "MID DCA" if dca_level == "mid"
        else "EARLY DCA"
    )
    dca_str = f"${_fmt_price(dca_boundary_price, coin)}" if dca_boundary_price else "predefined risk budget"
    tactical_play = (
        f"Early DCA: Acute momentum dislocation without stabilization. Scale in with initial tranche (25-30%); prepare safety order grid capped at {dca_str}."
        if dca_level == "early"
        else f"Mid DCA: Level test or decelerating extension. Deploy secondary safety order tranche (Tranche 2); boundary at {dca_str}."
        if dca_level == "mid"
        else f"Late DCA: Base formation / absorption in progress near inflection point. Position final scaling tranche (Tranche 3); boundary at {dca_str}."
    )

    return {
        "stage": stage,
        "stageLabel": stage_label,
        "reason": early_reason,
        "invalidationPrice": dca_boundary_price,
        "supportResistanceLevel": support_resistance_level,
        "tacticalPlay": tactical_play,
        "isConfirmed": False,
        "isEarlyDca": True,
        "executionProfile": {
            "stage": stage,
            "type": "dca_scale",
            "invalidationPrice": dca_boundary_price,
            "supportResistanceLevel": support_resistance_level,
            "guidance": f"DCA scaling setup ({stage_label}). Deploy safety order grid or wait for base formation. Invalidation/exhaustion threshold: {dca_str}.",
        },
    }


def classify_opportunity(
    coin: str,
    change_24h: float = 0.0,
    current_px: float = 0.0,
    mark_px: float = 0.0,
    day_ntl_vlm: float = 0.0,
    oi: float = 0.0,
    funding: float = 0.0,
    ath: Optional[float] = None,
    atl: Optional[float] = None,
    liquidations: Optional[List[Dict[str, Any]]] = None,
    vwap: Optional[float] = None,
    vwap_bands: Optional[Dict[str, float]] = None,
    active_indicators: Optional[Dict[str, Any]] = None,
    mispricing_deviation: Optional[float] = None,
    cvd_value: Optional[float] = None,
    flow_entry: Optional[Dict[str, Any]] = None,
    whale_flow_entry: Optional[Dict[str, Any]] = None,
    news_items: Optional[List[Dict[str, Any]]] = None,
    active_copilot_signal: Optional[Dict[str, Any]] = None,
    active_jev_signal: Optional[Dict[str, Any]] = None,
    monthly_vp: Optional[Dict[str, Any]] = None,
    quarterly_vp: Optional[Dict[str, Any]] = None,
    liquidity_clusters: Optional[List[Dict[str, Any]]] = None,
    cvd_oscillator_value: Optional[float] = None,
    session_vwap: Optional[float] = None,
    compression_candles: Optional[List[Dict[str, Any]]] = None,
    weekly_cvd: Optional[Dict[str, Any]] = None,
    now_ms: Optional[int] = None,
) -> Dict[str, Any]:
    effective_copilot_signal = active_copilot_signal or active_jev_signal
    ext_score = compute_ext_score(change_24h)
    liq_data = compute_liq_score(liquidations, day_ntl_vlm, now_ms)
    vol_score = compute_vol_score(day_ntl_vlm, oi)
    fund_score = compute_fund_score(funding)

    ind = active_indicators or {}
    active_monthly_vp = monthly_vp or ind.get("monthlyVp") or ind.get("volumeProfile")
    active_quarterly_vp = quarterly_vp or ind.get("quarterlyVp")
    active_clusters = (
        liquidity_clusters
        if (isinstance(liquidity_clusters, list) and len(liquidity_clusters) > 0)
        else (ind.get("liquidationClusters") if isinstance(ind.get("liquidationClusters"), list) else [])
    )
    active_cvd_osc = (
        float(cvd_oscillator_value)
        if cvd_oscillator_value is not None
        else (float(ind.get("cvdOscillatorValue")) if ind.get("cvdOscillatorValue") is not None else None)
    )
    active_session_vwap = (
        float(session_vwap)
        if session_vwap is not None
        else (float(ind.get("sessionVwapDaily")) if ind.get("sessionVwapDaily") is not None else None)
    )
    active_weekly_cvd = weekly_cvd or (ind.get("weeklyCvd") if isinstance(ind, dict) else None)

    effective_vwap = vwap if (vwap is not None) else active_session_vwap
    vwap_metrics = compute_vwap_metrics(current_px, mark_px, change_24h, effective_vwap, vwap_bands)

    vp_data = compute_vp_score(
        current_px=current_px,
        change_24h=change_24h,
        monthly_vp=active_monthly_vp,
        quarterly_vp=active_quarterly_vp,
    )

    effective_cvd_val = cvd_value if (cvd_value is not None) else active_cvd_osc
    cvd_data = compute_cvd_score(effective_cvd_val, change_24h, active_weekly_cvd, now_ms)

    pool_data = compute_liquidity_pool_score(
        current_px=current_px,
        change_24h=change_24h,
        clusters=active_clusters,
        liquidations=liquidations,
        cvd_value=effective_cvd_val,
        now_ms=now_ms,
    )

    resolved_ath = float(ath) if (ath and ath > 0) else (float(ind.get("ath") or 0.0) or None)
    resolved_atl = float(atl) if (atl and atl > 0) else (float(ind.get("atl") or 0.0) or None)
    vwap365d = float(ind.get("vwap365d") or 0.0) or None
    vwap30d = float(ind.get("vwap30d") or 0.0) or None
    vwap7d = float(ind.get("vwap7d") or 0.0) or None
    vwap90d = float(ind.get("vwap90d") or 0.0) or None
    cvd_delta = ind.get("cvdDelta")
    last_whale_marker = ind.get("lastWhaleMarker")

    # Evaluate multi-horizon Anchored VWAP levels (Year, Quarter, Month, Week, High, Low, YTD High, YTD Low)
    avwap_year = float(ind.get("avwapYear") or 0.0) or None
    avwap_quarter = float(ind.get("avwapQuarter") or 0.0) or None
    avwap_month = float(ind.get("avwapMonth") or 0.0) or None
    avwap_week = float(ind.get("avwapWeek") or 0.0) or None
    avwap_high = float(ind.get("avwapHigh") or 0.0) or None
    avwap_low = float(ind.get("avwapLow") or 0.0) or None
    avwap_ytd_high = float(ind.get("avwapYtdHigh") or (ind.get("avwaps") or {}).get("avwapYtdHigh") or 0.0) or avwap_high
    avwap_ytd_low = float(ind.get("avwapYtdLow") or (ind.get("avwaps") or {}).get("avwapYtdLow") or 0.0) or avwap_low
    high_bars = int(ind.get("highBars")) if (ind and ind.get("highBars") is not None) else None
    low_bars = int(ind.get("lowBars")) if (ind and ind.get("lowBars") is not None) else None

    dist_to_avwap_year_pct = (((current_px - avwap_year) / avwap_year) * 100.0) if (avwap_year and current_px > 0) else None
    dist_to_avwap_quarter_pct = (((current_px - avwap_quarter) / avwap_quarter) * 100.0) if (avwap_quarter and current_px > 0) else None
    dist_to_avwap_month_pct = (((current_px - avwap_month) / avwap_month) * 100.0) if (avwap_month and current_px > 0) else None
    dist_to_avwap_week_pct = (((current_px - avwap_week) / avwap_week) * 100.0) if (avwap_week and current_px > 0) else None
    dist_to_avwap_high_pct = (((current_px - avwap_high) / avwap_high) * 100.0) if (avwap_high and current_px > 0) else None
    dist_to_avwap_low_pct = (((current_px - avwap_low) / avwap_low) * 100.0) if (avwap_low and current_px > 0) else None
    dist_to_avwap_ytd_high_pct = (((current_px - avwap_ytd_high) / avwap_ytd_high) * 100.0) if (avwap_ytd_high and current_px > 0) else None
    dist_to_avwap_ytd_low_pct = (((current_px - avwap_ytd_low) / avwap_ytd_low) * 100.0) if (avwap_ytd_low and current_px > 0) else None

    effective_month_anchor_ms = float(ind.get("monthAnchorMs") or (ind.get("avwaps") or {}).get("monthAnchorMs") or 0.0)
    if not effective_month_anchor_ms and now_ms:
        dt = datetime.fromtimestamp(now_ms / 1000.0, tz=timezone.utc)
        month_dt = datetime(dt.year, dt.month, 1, tzinfo=timezone.utc)
        effective_month_anchor_ms = month_dt.timestamp() * 1000.0
    month_age_days = ((now_ms - effective_month_anchor_ms) / 86_400_000.0) if (now_ms and effective_month_anchor_ms > 0) else 0.0
    is_month_mature = month_age_days >= 5.0

    effective_week_anchor_ms = float(ind.get("weekAnchorMs") or (ind.get("avwaps") or {}).get("weekAnchorMs") or 0.0)
    if not effective_week_anchor_ms and now_ms:
        dt = datetime.fromtimestamp(now_ms / 1000.0, tz=timezone.utc)
        diff = -dt.weekday()
        week_dt = datetime(dt.year, dt.month, dt.day, tzinfo=timezone.utc) + timedelta(days=diff)
        effective_week_anchor_ms = week_dt.timestamp() * 1000.0
    week_age_days = ((now_ms - effective_week_anchor_ms) / 86_400_000.0) if (now_ms and effective_week_anchor_ms > 0) else 0.0
    is_week_mature = week_age_days >= 2.0

    whale_data = compute_whale_flow_score(
        flow_entry=flow_entry,
        whale_flow_entry=whale_flow_entry,
        active_whale_marker=last_whale_marker,
    )
    news_data = compute_news_score(news_items, now_ms, coin)
    compression_data = compute_compression_metrics(compression_candles, now_ms or 0)

    # Evaluate structural 365d candle extremes vs multi-year ATH/ATL
    candle_365_high = float(ind.get("highPrice") or (ind.get("avwaps") or {}).get("highPrice") or 0.0) or None
    candle_365_low = float(ind.get("lowPrice") or (ind.get("avwaps") or {}).get("lowPrice") or 0.0) or None
    cycle_high = candle_365_high or resolved_ath
    cycle_low = candle_365_low or resolved_atl

    dist_from_cycle_high_pct = (((current_px - cycle_high) / cycle_high) * 100.0) if (current_px > 0 and cycle_high and cycle_high > 0) else None
    dist_from_cycle_low_pct = (((current_px - cycle_low) / cycle_low) * 100.0) if (current_px > 0 and cycle_low and cycle_low > 0) else None
    cycle_range_percentile = (((current_px - cycle_low) / (cycle_high - cycle_low)) * 100.0) if (current_px > 0 and cycle_high and cycle_low and cycle_high > cycle_low) else None

    dist_from_ath_pct, dist_from_atl_pct, range_percentile, is_macro_low, is_macro_high = compute_macro_range(
        current_px, resolved_ath, resolved_atl, vwap365d, dist_to_avwap_year_pct
    )

    dist_to_90d_pct = None
    if vwap90d and vwap90d > 0 and current_px > 0:
        dist_to_90d_pct = ((current_px - vwap90d) / vwap90d) * 100.0

    dist_to_30d_pct = None
    if vwap30d and vwap30d > 0 and current_px > 0:
        dist_to_30d_pct = ((current_px - vwap30d) / vwap30d) * 100.0

    dist_to_7d_pct = None
    if vwap7d and vwap7d > 0 and current_px > 0:
        dist_to_7d_pct = ((current_px - vwap7d) / vwap7d) * 100.0

    whale_marker_px = float(last_whale_marker.get("price", 0.0) or 0.0) if last_whale_marker else 0.0
    is_whale_sell_marker = bool(last_whale_marker and not last_whale_marker.get("isBuy", True) and whale_marker_px > 0)
    is_whale_buy_marker = bool(last_whale_marker and last_whale_marker.get("isBuy", True) and whale_marker_px > 0)

    is_holding_below_whale_sell = bool(
        is_whale_sell_marker
        and current_px > 0
        and (current_px <= whale_marker_px * 1.005 or change_24h < 0)
        and abs(current_px - whale_marker_px) / whale_marker_px <= 0.08
    )

    is_whale_absorption = bool(
        is_whale_sell_marker
        and current_px > 0
        and current_px > whale_marker_px * 1.005
        and change_24h > 0
        and whale_data["generalFlow"]["side"] == "buyers"
        and whale_data["flowSide"] != "sellers"
        and abs(current_px - whale_marker_px) / whale_marker_px <= 0.08
    )

    is_whale_absorption_short = bool(
        is_whale_buy_marker
        and current_px > 0
        and current_px < whale_marker_px * 0.995
        and change_24h < 0
        and whale_data["generalFlow"]["side"] == "sellers"
        and whale_data["flowSide"] != "buyers"
        and abs(current_px - whale_marker_px) / whale_marker_px <= 0.08
    )

    is_whale_distribution = bool(
        (is_holding_below_whale_sell and not whale_data["hasConflict"])
        or (whale_data["score"] >= 65 and whale_data["dominantSide"] == "sellers" and not is_macro_low)
    )
    is_whale_accumulation = bool(
        (is_whale_buy_marker and not whale_data["hasConflict"] and current_px > 0
         and (current_px >= whale_marker_px * 0.995 or change_24h > 0)
         and abs(current_px - whale_marker_px) / whale_marker_px <= 0.08)
        or (whale_data["score"] >= 65 and whale_data["dominantSide"] == "buyers")
    )

    # Multi-Horizon VWAP & AVWAP Macro Stacks (Tier 1 Macro Trend Alignment)
    is_macro_bull_stack = bool(
        current_px > 0 and vwap7d and vwap30d and vwap90d
        and vwap7d > vwap30d and vwap30d > vwap90d
        and current_px > vwap30d
    )
    is_macro_bear_stack = bool(
        current_px > 0 and vwap7d and vwap30d and vwap90d
        and vwap7d < vwap30d and vwap30d < vwap90d
        and current_px < vwap30d
    )
    effective_month_vwap = (avwap_month if is_month_mature else (vwap30d or avwap_month))
    effective_week_vwap = (avwap_week if is_week_mature else (vwap7d or avwap_week))
    is_avwap_bull_stack = bool(
        current_px > 0 and effective_week_vwap and effective_month_vwap and avwap_quarter
        and effective_week_vwap > effective_month_vwap > avwap_quarter
        and (not avwap_year or avwap_quarter > avwap_year)
        and current_px > effective_month_vwap
    )
    is_avwap_bear_stack = bool(
        current_px > 0 and effective_week_vwap and effective_month_vwap and avwap_quarter
        and effective_week_vwap < effective_month_vwap < avwap_quarter
        and (not avwap_year or avwap_quarter < avwap_year)
        and current_px < effective_month_vwap
    )

    # Volatility-Calibrated Proximity Window for HTF Levels (7D, 30D, 90D):
    # Dynamically calibrated via 0.55 * sigma30d_pct, bounded between 1.2% (precision on BTC) and 2.5% (high-beta stability)
    sigma30d = float(active_indicators.get("sigma30d", 0.0)) if active_indicators and active_indicators.get("sigma30d") else None
    sigma30d_pct = float(active_indicators.get("sigma30dPct", 0.0)) if active_indicators and active_indicators.get("sigma30dPct") else (
        (sigma30d / vwap30d * 100.0) if (sigma30d and vwap30d and vwap30d > 0) else None
    )
    vwap_proximity_window_pct = max(1.2, min(2.5, 0.55 * sigma30d_pct)) if sigma30d_pct else 2.5
    vwap_resist_proximity_window_pct = max(2.0, min(4.0, 0.85 * sigma30d_pct)) if sigma30d_pct else 3.5

    is_testing_30d_resist = bool(
        dist_to_30d_pct is not None
        and -vwap_resist_proximity_window_pct <= dist_to_30d_pct <= -VWAP_DEADBAND_PCT
        and change_24h > -2.0
        and not is_macro_bull_stack
        and not is_avwap_bull_stack
    )

    is_testing_30d_support = bool(
        dist_to_30d_pct is not None
        and VWAP_DEADBAND_PCT <= dist_to_30d_pct <= vwap_proximity_window_pct
        and change_24h < 2.0
        and not is_macro_bear_stack
        and not is_avwap_bear_stack
    )

    is_testing_7d_support = bool(
        dist_to_7d_pct is not None
        and VWAP_DEADBAND_PCT <= dist_to_7d_pct <= vwap_proximity_window_pct
        and change_24h < 2.0
        and not is_macro_bear_stack
        and not is_avwap_bear_stack
    )

    is_testing_7d_resist = bool(
        dist_to_7d_pct is not None
        and -vwap_proximity_window_pct <= dist_to_7d_pct <= -VWAP_DEADBAND_PCT
        and change_24h > -2.0
        and not is_macro_bull_stack
        and not is_avwap_bull_stack
    )

    is_testing_90d_resist = bool(
        vwap90d and current_px > 0
        and ((current_px - vwap90d) / vwap90d >= -vwap_proximity_window_pct / 100.0)
        and ((current_px - vwap90d) / vwap90d <= -VWAP_DEADBAND_PCT / 100.0)
        and change_24h > -2.0
        and not is_macro_bull_stack
        and not is_avwap_bull_stack
    )
    is_testing_90d_support = bool(
        vwap90d and current_px > 0
        and ((current_px - vwap90d) / vwap90d <= (min(0.020, vwap_proximity_window_pct / 100.0) if sigma30d_pct else 0.020))
        and ((current_px - vwap90d) / vwap90d >= VWAP_DEADBAND_PCT / 100.0)
        and change_24h < 2.0
        and not is_macro_bear_stack
        and not is_avwap_bear_stack
    )

    is_bottom_reversal = is_macro_low and (
        change_24h >= 8.0
        or (change_24h >= 3.5 and (vol_score >= 40 or (range_percentile is not None and range_percentile <= 20.0) or (dist_from_ath_pct is not None and dist_from_ath_pct <= -60.0) or (dist_to_30d_pct is not None and dist_to_30d_pct > 10.0) or cvd_data["score"] >= 65 or is_whale_absorption))
    )
    is_extended_recovery = bool(is_bottom_reversal and (
        (vp_data["vah"] > 0 and current_px > vp_data["vah"] * 1.08)
        or (dist_to_30d_pct is not None and dist_to_30d_pct > 15.0)
    ))

    is_upside_climax = (not is_macro_low or change_24h >= 20.0 or (dist_from_ath_pct is not None and dist_from_ath_pct >= -20.0)) and (
        (is_macro_high and change_24h >= 5.0 and (ext_score >= 45 or (range_percentile is not None and range_percentile >= 80.0) or (dist_from_ath_pct is not None and dist_from_ath_pct >= -10.0)))
        or (range_percentile is not None and range_percentile >= 85.0 and change_24h >= 4.0)
        or (is_macro_high and change_24h >= 10.0 and ext_score >= 65)
        or (is_macro_high and dist_to_30d_pct is not None and dist_to_30d_pct > 12.0 and change_24h >= 5.0)
        or (is_macro_high and vp_data["poc"] > 0 and ((current_px - vp_data["poc"]) / vp_data["poc"]) > 0.20 and change_24h >= 5.0)
        or (is_macro_high and vp_data["poc"] > 0 and ((current_px - vp_data["poc"]) / vp_data["poc"]) > 0.35 and change_24h >= 2.0)
        or (is_whale_distribution and change_24h >= 6.0 and (is_macro_high or range_percentile is None or range_percentile >= 40.0))
        or (vwap_metrics["isBreach"] and vwap_metrics["bandRatio"] >= 1.35 and vwap_metrics["isOverbought"] and change_24h >= 15.0 and not is_testing_30d_resist)
        or (change_24h >= 25.0 and ext_score >= 80 and not is_testing_30d_resist)
        or ((is_macro_high or (range_percentile is not None and range_percentile >= 60.0)) and change_24h >= 4.0 and cvd_data["isExtremeCeiling"])
    )

    is_above_recent_value = bool(
        (vp_data["vah"] > 0 and current_px > vp_data["vah"] * 1.03)
        or (dist_to_30d_pct is not None and dist_to_30d_pct > 10.0)
    )
    is_downside_climax = not is_macro_high and (
        (change_24h <= -14.0)
        or (not is_above_recent_value and (
            (change_24h <= -8.0 and (is_macro_low or range_percentile is None or (range_percentile is not None and range_percentile <= 25.0)) and ext_score >= 55)
            or (dist_to_30d_pct is not None and dist_to_30d_pct < -12.0 and change_24h <= -5.0 and is_macro_low)
            or (is_macro_low and vp_data["poc"] > 0 and ((current_px - vp_data["poc"]) / vp_data["poc"]) < -0.20 and change_24h <= -5.0)
            or (is_macro_low and vp_data["poc"] > 0 and ((current_px - vp_data["poc"]) / vp_data["poc"]) < -0.35 and change_24h <= -2.0)
            or (vwap_metrics["isBreach"] and vwap_metrics["bandRatio"] >= 1.35 and vwap_metrics["isOversold"] and change_24h <= -6.0)
            or (change_24h <= -6.0 and cvd_data["isExtremeFloor"])
        ))
    )

    has_top_pullback = is_macro_high and (change_24h <= -8.0 or (change_24h <= -5.0 and vol_score >= 50))
    has_top_reference = bool((vwap30d and vwap30d > 0) or vp_data["poc"] > 0)
    is_top_breakdown = bool(has_top_pullback and has_top_reference
        and (not vwap30d or current_px < vwap30d * 0.995)
        and (vp_data["poc"] <= 0 or current_px < vp_data["poc"] * 0.995))
    is_top_pullback = bool(has_top_pullback and not is_top_breakdown)

    is_breaking_out_30d = (
        not is_upside_climax
        and not is_bottom_reversal
        and dist_to_30d_pct is not None
        and 0.5 < dist_to_30d_pct <= 6.0
        and 3.0 <= change_24h <= 12.0
        and vol_score >= 40
    )

    is_breaking_down_30d = (
        not is_downside_climax
        and not is_top_breakdown
        and dist_to_30d_pct is not None
        and -6.0 <= dist_to_30d_pct < -0.5
        and -12.0 <= change_24h <= -3.0
        and vol_score >= 40
    )

    is_healthy_momentum = (
        not is_upside_climax
        and not is_bottom_reversal
        and 4.0 <= change_24h <= 10.0
        and vol_score >= 45
        and (dist_to_30d_pct is None or dist_to_30d_pct <= 8.0)
    )

    is_healthy_momentum_short = (
        not is_downside_climax
        and not is_top_breakdown
        and -10.0 <= change_24h <= -4.0
        and vol_score >= 45
        and dist_to_30d_pct is not None
        and -14.0 <= dist_to_30d_pct < 0
    )

    high_carry_friction = (is_testing_7d_resist or is_testing_30d_resist or is_upside_climax) and funding > 0.015
    is_absorption = cvd_data["isBullishDiv"] or cvd_data["isBearishDiv"] or (whale_data["score"] >= 60)

    effective_vwap_score = vwap_metrics["score"]

    is_fresh_high_anchor = high_bars is not None and high_bars < 12
    is_fresh_low_anchor = low_bars is not None and low_bars < 12

    # Anchored VWAP Proximity & Inflection Tests
    is_testing_avwap_high = bool(
        (avwap_high and current_px > 0 and dist_to_avwap_high_pct is not None and -2.0 <= dist_to_avwap_high_pct <= -VWAP_DEADBAND_PCT and change_24h > 1.0 and not is_fresh_high_anchor and not is_macro_bull_stack and not is_avwap_bull_stack)
        or (avwap_ytd_high and current_px > 0 and dist_to_avwap_ytd_high_pct is not None and -2.0 <= dist_to_avwap_ytd_high_pct <= -VWAP_DEADBAND_PCT and change_24h > 1.0 and not is_fresh_high_anchor and not is_macro_bull_stack and not is_avwap_bull_stack)
    )
    is_reclaiming_avwap_high = bool(
        (avwap_high and current_px > 0 and dist_to_avwap_high_pct is not None and 0.6 < dist_to_avwap_high_pct <= 3.5 and change_24h > 2.0 and not is_fresh_high_anchor)
        or (avwap_ytd_high and current_px > 0 and dist_to_avwap_ytd_high_pct is not None and 0.6 < dist_to_avwap_ytd_high_pct <= 3.5 and change_24h > 2.0 and not is_fresh_high_anchor)
    )
    is_testing_avwap_low = bool(
        (avwap_low and current_px > 0 and dist_to_avwap_low_pct is not None and VWAP_DEADBAND_PCT <= dist_to_avwap_low_pct <= 2.0 and change_24h < 1.5 and not is_fresh_low_anchor and not is_macro_bear_stack and not is_avwap_bear_stack)
        or (avwap_ytd_low and current_px > 0 and dist_to_avwap_ytd_low_pct is not None and VWAP_DEADBAND_PCT <= dist_to_avwap_ytd_low_pct <= 2.0 and change_24h < 1.5 and not is_fresh_low_anchor and not is_macro_bear_stack and not is_avwap_bear_stack)
    )
    is_losing_avwap_low = bool(
        (avwap_low and current_px > 0 and dist_to_avwap_low_pct is not None and -6.0 <= dist_to_avwap_low_pct < -0.6 and change_24h < -1.5 and not is_fresh_low_anchor)
        or (avwap_ytd_low and current_px > 0 and dist_to_avwap_ytd_low_pct is not None and -6.0 <= dist_to_avwap_ytd_low_pct < -0.6 and change_24h < -1.5 and not is_fresh_low_anchor)
    )
    is_testing_avwap_year_resist = bool(
        avwap_year and current_px > 0
        and dist_to_avwap_year_pct is not None
        and -2.0 <= dist_to_avwap_year_pct <= -VWAP_DEADBAND_PCT
        and change_24h > 1.0
        and not is_macro_bull_stack
        and not is_avwap_bull_stack
    )
    is_testing_avwap_year_support = bool(
        avwap_year and current_px > 0
        and dist_to_avwap_year_pct is not None
        and VWAP_DEADBAND_PCT <= dist_to_avwap_year_pct <= 2.0
        and change_24h < 2.0
        and not is_macro_bear_stack
        and not is_avwap_bear_stack
    )
    is_testing_avwap_quarter_resist = bool(
        avwap_quarter and current_px > 0
        and dist_to_avwap_quarter_pct is not None
        and -2.0 <= dist_to_avwap_quarter_pct <= -VWAP_DEADBAND_PCT
        and change_24h > 1.0
        and not is_macro_bull_stack
        and not is_avwap_bull_stack
    )
    is_testing_avwap_quarter_support = bool(
        avwap_quarter and current_px > 0
        and dist_to_avwap_quarter_pct is not None
        and VWAP_DEADBAND_PCT <= dist_to_avwap_quarter_pct <= 2.0
        and change_24h < 2.0
        and not is_macro_bear_stack
        and not is_avwap_bear_stack
    )
    is_testing_avwap_month_resist = bool(
        avwap_month and current_px > 0
        and dist_to_avwap_month_pct is not None
        and -1.5 <= dist_to_avwap_month_pct <= -VWAP_DEADBAND_PCT
        and change_24h > -1.0
        and not is_macro_bull_stack
        and not is_avwap_bull_stack
    )
    is_testing_avwap_month_support = bool(
        avwap_month and current_px > 0
        and dist_to_avwap_month_pct is not None
        and VWAP_DEADBAND_PCT <= dist_to_avwap_month_pct <= 1.5
        and change_24h < 2.0
        and not is_macro_bear_stack
        and not is_avwap_bear_stack
    )
    is_testing_avwap_week_resist = bool(
        avwap_week and current_px > 0
        and dist_to_avwap_week_pct is not None
        and -1.5 <= dist_to_avwap_week_pct <= -VWAP_DEADBAND_PCT
        and change_24h > -1.0
        and not is_macro_bull_stack
        and not is_avwap_bull_stack
    )
    is_testing_avwap_week_support = bool(
        avwap_week and current_px > 0
        and dist_to_avwap_week_pct is not None
        and VWAP_DEADBAND_PCT <= dist_to_avwap_week_pct <= 1.5
        and change_24h < 2.0
        and not is_macro_bear_stack
        and not is_avwap_bear_stack
    )

    # Deadband Level Straddle Detection: price hovering within ±0.10% of a major structural line
    is_straddling_vwap = bool(
        (dist_to_30d_pct is not None and abs(dist_to_30d_pct) < VWAP_DEADBAND_PCT)
        or (dist_to_7d_pct is not None and abs(dist_to_7d_pct) < VWAP_DEADBAND_PCT)
        or (dist_to_90d_pct is not None and abs(dist_to_90d_pct) < VWAP_DEADBAND_PCT)
        or (is_month_mature and dist_to_avwap_month_pct is not None and abs(dist_to_avwap_month_pct) < VWAP_DEADBAND_PCT)
        or (is_week_mature and dist_to_avwap_week_pct is not None and abs(dist_to_avwap_week_pct) < VWAP_DEADBAND_PCT)
        or (dist_to_avwap_quarter_pct is not None and abs(dist_to_avwap_quarter_pct) < VWAP_DEADBAND_PCT)
        or (dist_to_avwap_year_pct is not None and abs(dist_to_avwap_year_pct) < VWAP_DEADBAND_PCT)
    )

    has_avwap_resist = bool(
        is_testing_avwap_high or is_testing_avwap_year_resist or is_testing_avwap_quarter_resist
        or is_testing_avwap_month_resist or is_testing_avwap_week_resist
    )
    has_avwap_support = bool(
        is_testing_avwap_low or is_testing_avwap_year_support or is_testing_avwap_quarter_support
        or is_testing_avwap_month_support or is_testing_avwap_week_support
    )

    # Proximity-Ranked Active Level Selection (Single Source of Truth)
    resist_candidates = []
    if is_testing_avwap_high:
        lvl = avwap_high if (dist_to_avwap_high_pct is not None and abs(dist_to_avwap_high_pct) <= 2.0) else (avwap_ytd_high or avwap_high)
        d = abs(dist_to_avwap_high_pct) if dist_to_avwap_high_pct is not None else (abs((lvl - current_px) / lvl) * 100 if lvl > 0 else float("inf"))
        bar_str = f" ({high_bars} bars ago)" if (high_bars and high_bars > 0) else ""
        resist_candidates.append({
            "level": lvl,
            "dist": d,
            "tier": 1,
            "tag": "AVWAP High resist",
            "guidance": f"Tactical: Testing major Anchor High VWAP resistance (${_fmt_price(lvl, coin)}) from the cycle peak{bar_str}. Trapped overhead supply test; watch for rejection or confirmed reclaim.",
        })
    if is_testing_avwap_year_resist and avwap_year:
        resist_candidates.append({
            "level": avwap_year,
            "dist": abs(dist_to_avwap_year_pct),
            "tier": 1,
            "tag": "AVWAP Year resist",
            "guidance": f"Tactical: Testing Yearly Open Anchored VWAP resistance (${_fmt_price(avwap_year, coin)}). Major year-to-date transition level (anchored Jan 1 00:00 UTC open); watch for rejection or confirmed breakout.",
        })
    if is_testing_avwap_quarter_resist and avwap_quarter:
        resist_candidates.append({
            "level": avwap_quarter,
            "dist": abs(dist_to_avwap_quarter_pct),
            "tier": 2,
            "tag": "AVWAP Qtr resist",
            "guidance": f"Tactical: Testing Quarterly Open Anchored VWAP resistance (${_fmt_price(avwap_quarter, coin)}). QTD benchmark test (anchored quarter open 00:00 UTC); watch for rejection or confirmed breakout.",
        })
    if is_testing_avwap_month_resist and avwap_month:
        resist_candidates.append({
            "level": avwap_month,
            "dist": abs(dist_to_avwap_month_pct),
            "tier": 3 if is_month_mature else 5,
            "tag": "AVWAP Mo resist",
            "guidance": f"Tactical: Testing Monthly Open Anchored VWAP resistance (${_fmt_price(avwap_month, coin)}). MTD benchmark test (anchored 1st of month 00:00 UTC open); watch for rejection or confirmed breakout.",
        })
    if is_testing_90d_resist and vwap90d:
        d = abs(dist_to_90d_pct) if dist_to_90d_pct is not None else (abs((vwap90d - current_px) / vwap90d) * 100 if vwap90d > 0 else float("inf"))
        resist_candidates.append({
            "level": vwap90d,
            "dist": d,
            "tier": 3,
            "tag": "Raw 90D resist",
            "guidance": f"Tactical: Testing major 90D Quarterly VWAP resistance (${_fmt_price(vwap90d, coin)}). 90-day rolling macro transition level; watch for rejection or confirmed breakout.",
        })
    if is_testing_30d_resist and vwap30d:
        resist_candidates.append({
            "level": vwap30d,
            "dist": abs(dist_to_30d_pct),
            "tier": 4,
            "tag": f"Raw 30D resist ({'+' if dist_to_30d_pct >= 0 else ''}{dist_to_30d_pct:.1f}%)",
            "guidance": f"Tactical: Testing major 30D VWAP resistance (${_fmt_price(vwap30d, coin)}). 30-day rolling monthly benchmark; watch for rejection or confirmed breakout before entering.",
        })
    if is_testing_avwap_week_resist and avwap_week:
        resist_candidates.append({
            "level": avwap_week,
            "dist": abs(dist_to_avwap_week_pct),
            "tier": 5 if is_week_mature else 7,
            "tag": "AVWAP Wk resist",
            "guidance": f"Tactical: Testing Weekly Open Anchored VWAP resistance (${_fmt_price(avwap_week, coin)}). WTD benchmark test (anchored Monday 00:00 UTC open); watch for rejection or confirmed breakout.",
        })
    if is_testing_7d_resist and vwap7d:
        resist_candidates.append({
            "level": vwap7d,
            "dist": abs(dist_to_7d_pct),
            "tier": 6,
            "tag": f"Raw 7D resist ({'+' if dist_to_7d_pct is not None and dist_to_7d_pct >= 0 else ''}{dist_to_7d_pct:.1f}%)" if dist_to_7d_pct is not None else "Raw 7D resist",
            "guidance": f"Tactical: Testing 7D Weekly VWAP resistance (${_fmt_price(vwap7d, coin)}). 7-day rolling fast tactical rejection zone; watch for stall or breakout.",
        })

    def select_active_vwap_candidate(candidates, default_level, default_tag, default_guidance):
        if not candidates:
            return {"level": default_level, "tag": default_tag, "guidance": default_guidance, "dist": float("inf")}
        sorted_c = sorted(candidates, key=lambda c: c["dist"])
        if len(sorted_c) > 1 and abs(sorted_c[1]["dist"] - sorted_c[0]["dist"]) <= 0.35:
            if sorted_c[1]["tier"] < sorted_c[0]["tier"]:
                return sorted_c[1]
        return sorted_c[0]

    active_resist_candidate = select_active_vwap_candidate(
        resist_candidates,
        vwap30d or None,
        f"Raw 30D resist ({'+' if dist_to_30d_pct is not None and dist_to_30d_pct >= 0 else ''}{dist_to_30d_pct:.1f}%)" if dist_to_30d_pct is not None else "Raw 30D resist",
        f"Tactical: Testing major 30D VWAP resistance (${_fmt_price(vwap30d, coin)}). 30-day rolling monthly benchmark; watch for rejection or confirmed breakout before entering."
    )
    active_vwap_resist_level = active_resist_candidate["level"]

    is_value_pocket_long = bool(
        (is_macro_bull_stack or (vwap7d and vwap30d and vwap7d > vwap30d))
        and dist_to_30d_pct is not None and 1.2 <= dist_to_30d_pct <= 5.5
        and dist_to_7d_pct is not None and dist_to_7d_pct <= -0.5
        and change_24h > -3.0
    )

    support_candidates = []
    if is_value_pocket_long and vwap30d:
        support_candidates.append({
            "level": vwap30d,
            "dist": abs(dist_to_30d_pct),
            "tier": 2,
            "tag": f"Value pocket 7D-30D ({'+' if dist_to_30d_pct is not None and dist_to_30d_pct >= 0 else ''}{dist_to_30d_pct:.1f}%)" if dist_to_30d_pct is not None else "Value pocket 7D-30D",
            "guidance": f"Tactical: Pullback consolidation in value pocket between 7D rolling VWAP (${_fmt_price(vwap7d, coin)}) and 30D rolling VWAP (${_fmt_price(vwap30d, coin)}). Scale-in Tranche 2 into multi-week support.",
        })
    if is_testing_avwap_low and (not avwap_high or avwap_low <= avwap_high or current_px >= avwap_low):
        lvl = avwap_low if (dist_to_avwap_low_pct is not None and abs(dist_to_avwap_low_pct) <= 2.0) else (avwap_ytd_low or avwap_low)
        d = abs(dist_to_avwap_low_pct) if dist_to_avwap_low_pct is not None else (abs((current_px - lvl) / lvl) * 100 if lvl > 0 else float("inf"))
        bar_str = f" ({low_bars} bars ago)" if low_bars and low_bars > 0 else ""
        support_candidates.append({
            "level": lvl,
            "dist": d,
            "tier": 1,
            "tag": "AVWAP Low support",
            "guidance": f"Tactical: Holding major Anchor Low VWAP support (${_fmt_price(lvl, coin)}) from the cycle trough{bar_str}. Multi-month structural accumulation demand floor.",
        })
    if is_testing_avwap_year_support and avwap_year:
        support_candidates.append({
            "level": avwap_year,
            "dist": abs(dist_to_avwap_year_pct),
            "tier": 1,
            "tag": "AVWAP Year support",
            "guidance": f"Tactical: Holding Yearly Open Anchored VWAP support (${_fmt_price(avwap_year, coin)}). Year-to-date volume-weighted price reference (anchored Jan 1 00:00 UTC open); monitor a sustained hold.",
        })
    if is_testing_avwap_quarter_support and avwap_quarter:
        support_candidates.append({
            "level": avwap_quarter,
            "dist": abs(dist_to_avwap_quarter_pct),
            "tier": 2,
            "tag": "AVWAP Qtr support",
            "guidance": f"Tactical: Holding Quarterly Open Anchored VWAP support (${_fmt_price(avwap_quarter, coin)}). Quarter-to-date volume-weighted price reference (anchored quarter open 00:00 UTC); monitor a sustained hold.",
        })
    if is_testing_avwap_month_support and avwap_month:
        support_candidates.append({
            "level": avwap_month,
            "dist": abs(dist_to_avwap_month_pct),
            "tier": 3 if is_month_mature else 5,
            "tag": "AVWAP Mo support",
            "guidance": f"Tactical: Testing Monthly Open Anchored VWAP support (${_fmt_price(avwap_month, coin)}). A support hold and upward follow-through remain unconfirmed.",
        })
    if is_testing_90d_support and vwap90d:
        d = abs(dist_to_90d_pct) if dist_to_90d_pct is not None else (abs((current_px - vwap90d) / vwap90d) * 100 if vwap90d > 0 else float("inf"))
        support_candidates.append({
            "level": vwap90d,
            "dist": d,
            "tier": 3,
            "tag": "Raw 90D support",
            "guidance": f"Tactical: Holding major 90D Quarterly VWAP support (${_fmt_price(vwap90d, coin)}). 90-day rolling multi-month structural demand floor; monitor a sustained hold.",
        })
    if is_testing_30d_support and vwap30d:
        support_candidates.append({
            "level": vwap30d,
            "dist": abs(dist_to_30d_pct),
            "tier": 4,
            "tag": f"Raw 30D support ({'+' if dist_to_30d_pct is not None and dist_to_30d_pct >= 0 else ''}{dist_to_30d_pct:.1f}%)" if dist_to_30d_pct is not None else "Raw 30D support",
            "guidance": f"Tactical: Holding major 30D Monthly VWAP support (${_fmt_price(vwap30d, coin)}). 30-day rolling multi-week structural demand floor; watch for bounce confirmation.",
        })
    if is_testing_avwap_week_support and avwap_week:
        support_candidates.append({
            "level": avwap_week,
            "dist": abs(dist_to_avwap_week_pct),
            "tier": 5 if is_week_mature else 7,
            "tag": "AVWAP Wk support",
            "guidance": f"Tactical: Holding Weekly Open Anchored VWAP support (${_fmt_price(avwap_week, coin)}). Current week volume-weighted demand floor (anchored Monday 00:00 UTC open); monitor a sustained hold.",
        })
    if is_testing_7d_support and vwap7d:
        support_candidates.append({
            "level": vwap7d,
            "dist": abs(dist_to_7d_pct),
            "tier": 6,
            "tag": f"Raw 7D support ({'+' if dist_to_7d_pct >= 0 else ''}{dist_to_7d_pct:.1f}%)",
            "guidance": f"Tactical: Holding 7D VWAP support (${_fmt_price(vwap7d, coin)}). 7-day rolling fast demand floor; watch for bounce confirmation.",
        })

    active_support_candidate = select_active_vwap_candidate(
        support_candidates,
        vwap7d or None,
        f"Raw 7D support ({'+' if dist_to_7d_pct is not None and dist_to_7d_pct >= 0 else ''}{dist_to_7d_pct:.1f}%)" if dist_to_7d_pct is not None else "Raw 7D support",
        f"Tactical: Holding 7D VWAP support (${_fmt_price(vwap7d, coin)}). 7-day rolling fast demand floor; watch for bounce confirmation."
    )
    active_vwap_support_level = active_support_candidate["level"]

    if is_macro_bull_stack and change_24h > 0:
        effective_vwap_score = min(100, effective_vwap_score + 8)
    elif is_macro_bear_stack and change_24h < 0:
        effective_vwap_score = min(100, effective_vwap_score + 8)
    elif is_avwap_bull_stack and change_24h > 0:
        effective_vwap_score = min(100, effective_vwap_score + 8)
    elif is_avwap_bear_stack and change_24h < 0:
        effective_vwap_score = min(100, effective_vwap_score + 8)

    if is_testing_avwap_high:
        effective_vwap_score = max(effective_vwap_score, 85)
    elif is_testing_avwap_year_resist:
        effective_vwap_score = max(effective_vwap_score, 82)
    elif is_testing_avwap_quarter_resist:
        effective_vwap_score = max(effective_vwap_score, 78)
    elif is_testing_90d_resist:
        effective_vwap_score = max(effective_vwap_score, 80)
    elif is_testing_avwap_month_resist or is_testing_avwap_week_resist:
        effective_vwap_score = max(effective_vwap_score, 62 if (is_testing_avwap_month_resist and not is_month_mature) else 68)

    if is_testing_avwap_low:
        effective_vwap_score = max(effective_vwap_score, 80)
    elif is_testing_avwap_year_support:
        effective_vwap_score = max(effective_vwap_score, 78)
    elif is_testing_avwap_quarter_support:
        effective_vwap_score = max(effective_vwap_score, 75)
    elif is_testing_90d_support:
        effective_vwap_score = max(effective_vwap_score, 75)
    elif is_testing_avwap_month_support or is_testing_avwap_week_support:
        effective_vwap_score = max(effective_vwap_score, 62 if (is_testing_avwap_month_support and not is_month_mature) else 68)

    if (is_testing_30d_resist or is_testing_30d_support) and dist_to_30d_pct is not None:
        max_dist = 4.0 if is_testing_30d_resist else 2.0
        prox = max(0.0, 1.0 - abs(dist_to_30d_pct) / max_dist)
        effective_vwap_score = max(effective_vwap_score, round(70.0 + 25.0 * prox))
    elif dist_to_30d_pct is not None and abs(dist_to_30d_pct) > 12.0:
        effective_vwap_score = max(effective_vwap_score, min(95, round(70.0 + abs(dist_to_30d_pct))))
    elif (is_testing_7d_support or is_testing_7d_resist) and dist_to_7d_pct is not None:
        prox = 1.0 - abs(dist_to_7d_pct) / 2.0
        effective_vwap_score = max(effective_vwap_score, round(65.0 + 20.0 * prox))

    misprice_score = 0
    if mispricing_deviation and abs(mispricing_deviation) >= 1.0:
        misprice_score = min(100, round(100.0 * math.tanh(abs(mispricing_deviation) / 2.0)))

    is_liq_sweep_reversal = bool(pool_data["isSweepReversal"])
    is_vp_vah_break = bool(
        vp_data["isVahBreak"]
        and not is_upside_climax
        and not has_avwap_resist
        and not is_testing_90d_resist
        and not is_testing_30d_resist
        and not is_testing_7d_resist
        and not vp_data["isTestingVah"]
        and abs(vp_data["distToPocPct"]) <= 18.0
        and (dist_to_30d_pct is None or dist_to_30d_pct <= 15.0)
    )
    is_vp_val_break = bool(
        vp_data["isValBreak"]
        and not is_downside_climax
        and not is_testing_avwap_low
        and not is_testing_90d_support
        and not is_testing_30d_support
        and not is_testing_7d_support
        and not vp_data["isTestingVal"]
        and abs(vp_data["distToPocPct"]) <= 18.0
        and (dist_to_30d_pct is None or dist_to_30d_pct >= -15.0)
    )
    is_vp_range_fade = bool(
        (vp_data["isTestingVah"] or vp_data["isTestingVal"])
        and (whale_data["score"] >= 50 or cvd_data["score"] >= 50 or abs(vp_data["distToPocPct"]) >= 5.0)
    )
    is_liquidity_magnet = bool(
        (pool_data["isMagnetPull"] or pool_data["isCascadeRisk"])
        and not is_upside_climax
        and not is_downside_climax
    )

    composite_score = compute_scaled_score(
        ext_score=ext_score,
        liq_score=liq_data["score"],
        vol_score=vol_score,
        fund_score=fund_score,
        vwap_score=effective_vwap_score,
        cvd_score=cvd_data["score"],
        whale_score=whale_data["score"],
        news_score=news_data["score"],
        mispricing_score=misprice_score,
        vp_score=vp_data["score"],
        pool_score=pool_data["score"],
        is_testing_resist=is_testing_30d_resist or is_testing_7d_resist or is_testing_90d_resist or has_avwap_resist,
        high_carry_friction=high_carry_friction,
        is_absorption=is_absorption,
        is_vp_breakout=is_vp_vah_break or is_vp_val_break,
        is_pool_magnet=pool_data["isMagnetPull"] or pool_data["isCascadeRisk"] or is_liq_sweep_reversal,
        is_cvd_extreme=cvd_data["isExtreme"],
    )

    letter_grade = compute_letter_grade(composite_score)

    can_execute_squeeze = liq_data["val15m"] > 0 and abs(change_24h) > 2.0
    squeeze_liq_data = compute_liq_score([
        row for row in (liquidations or [])
        if row and 0 < _event_time_ms(row.get("time"), now_ms) <= now_ms
        and now_ms - _event_time_ms(row.get("time"), now_ms) <= FIFTEEN_MIN_MS
    ], day_ntl_vlm, now_ms) if can_execute_squeeze else {"score": 0, "dominantSide": "none", "shortVal": 0.0, "longVal": 0.0}
    has_short_squeeze_execution = (squeeze_liq_data["score"] >= 50
        and squeeze_liq_data["dominantSide"] == "shorts" and change_24h > 2.0)
    has_long_squeeze_execution = (squeeze_liq_data["score"] >= 50
        and squeeze_liq_data["dominantSide"] == "longs" and change_24h < -2.0 and funding > 0.015)

    is_weekly_bear_trend = "bearish" in str(cvd_data.get("weeklyTrend") or "").lower()
    is_weekly_bull_trend = "bullish" in str(cvd_data.get("weeklyTrend") or "").lower()

    can_trigger_cvd_long = bool(
        cvd_data.get("isConfluenceCounterLong")
        or (
            cvd_data["isBullishDiv"]
            and not ((is_macro_bear_stack or is_avwap_bear_stack) and is_weekly_bear_trend and not cvd_data.get("isWeeklyBullDiv"))
            and (
                is_macro_low
                or vwap_metrics["isOversold"]
                or ((is_testing_7d_support or (dist_to_7d_pct is not None and -0.5 <= dist_to_7d_pct <= 3.5)) and (not (is_macro_bull_stack or is_avwap_bull_stack) or cvd_data.get("isWeeklyBullDiv")))
            )
        )
    )

    can_trigger_cvd_short = bool(
        cvd_data.get("isConfluenceCounterShort")
        or (
            cvd_data["isBearishDiv"]
            and not ((is_macro_bull_stack or is_avwap_bull_stack) and is_weekly_bull_trend and not cvd_data.get("isWeeklyBearDiv"))
            and (
                is_macro_high
                or vwap_metrics["isOverbought"]
                or ((is_testing_7d_resist or is_testing_30d_resist or (dist_to_7d_pct is not None and -3.5 <= dist_to_7d_pct <= 0.5)) and (not (is_macro_bear_stack or is_avwap_bear_stack) or cvd_data.get("isWeeklyBearDiv")))
            )
        )
    )

    archetype = Archetypes.WATCH
    if is_liq_sweep_reversal:
        archetype = Archetypes.LIQ_SWEEP_REV
    elif has_long_squeeze_execution or (funding > 0.015 and change_24h < -2.0):
        archetype = Archetypes.LONG_SQUEEZE
    elif has_short_squeeze_execution or (funding < -0.015 and change_24h > 2.0):
        archetype = Archetypes.SHORT_SQUEEZE
    elif liq_data["val15m"] > 0 and liq_data["score"] >= 50 and (liq_data["dominantSide"] == "longs" or liq_data["dominantSide"] == "balanced") and change_24h <= 2.0 and not is_bottom_reversal and not is_upside_climax:
        archetype = Archetypes.LIQ_FLUSH
    elif is_bottom_reversal:
        archetype = Archetypes.RECOVERY_RALLY if is_extended_recovery else Archetypes.BOTTOM_REV
    elif is_upside_climax:
        archetype = Archetypes.CLIMAX_TOP
    elif is_downside_climax:
        archetype = Archetypes.CLIMAX_BOTTOM
    elif is_top_breakdown:
        archetype = Archetypes.TOP_BREAKDOWN
    elif is_top_pullback:
        archetype = Archetypes.TOP_PULLBACK
    elif is_vp_vah_break:
        archetype = Archetypes.VP_VAH_BREAK
    elif is_vp_val_break:
        archetype = Archetypes.VP_VAL_BREAK
    elif is_breaking_out_30d or is_reclaiming_avwap_high:
        archetype = Archetypes.BREAKOUT_LONG
    elif is_breaking_down_30d or is_losing_avwap_low:
        archetype = Archetypes.BREAKDOWN_SHORT
    elif is_whale_absorption:
        archetype = Archetypes.ABSORPTION_LONG
    elif is_whale_absorption_short:
        archetype = Archetypes.ABSORPTION_SHORT
    elif can_trigger_cvd_long:
        archetype = Archetypes.CVD_LONG
    elif can_trigger_cvd_short:
        archetype = Archetypes.CVD_SHORT
    elif vol_score >= 50 and ext_score <= 25 and abs(change_24h) <= 2.5 and vwap_metrics["bandRatio"] <= 0.6 and compression_data["isCompressed"]:
        archetype = Archetypes.VOL_SQUEEZE
    elif is_vp_range_fade:
        archetype = Archetypes.VP_RANGE_FADE
    elif not is_straddling_vwap and (is_testing_7d_resist or is_testing_30d_resist or is_testing_90d_resist or has_avwap_resist) and (is_testing_7d_support or is_testing_30d_support or is_testing_90d_support or has_avwap_support):
        min_resist_dist = active_resist_candidate["dist"]
        min_support_dist = active_support_candidate["dist"]

        is_bear_trend = is_macro_bear_stack or is_avwap_bear_stack or (vwap7d and vwap30d and vwap7d < vwap30d and current_px < vwap30d)
        is_bull_trend = is_macro_bull_stack or is_avwap_bull_stack or (vwap7d and vwap30d and vwap7d > vwap30d and current_px > vwap30d)

        if abs(min_support_dist - min_resist_dist) < 0.25:
            if is_bull_trend:
                archetype = Archetypes.VWAP_SUPPORT
            elif is_bear_trend:
                archetype = Archetypes.VWAP_RESIST
            else:
                archetype = Archetypes.VWAP_SUPPORT if min_support_dist < min_resist_dist else Archetypes.VWAP_RESIST
        elif is_bear_trend and active_support_candidate["tier"] > active_resist_candidate["tier"] and (vwap7d and current_px < vwap7d):
            archetype = Archetypes.VWAP_RESIST
        elif is_bull_trend and active_resist_candidate["tier"] > active_support_candidate["tier"] and (vwap7d and current_px > vwap7d):
            archetype = Archetypes.VWAP_SUPPORT
        else:
            archetype = Archetypes.VWAP_SUPPORT if min_support_dist < min_resist_dist else Archetypes.VWAP_RESIST
    elif not is_straddling_vwap and (is_testing_7d_resist or is_testing_30d_resist or is_testing_90d_resist or has_avwap_resist):
        if active_resist_candidate["tier"] >= 5 and (is_macro_bull_stack or is_avwap_bull_stack or (vwap7d and vwap30d and vwap7d > vwap30d and current_px > vwap7d)):
            archetype = Archetypes.WATCH
        else:
            archetype = Archetypes.VWAP_RESIST
    elif not is_straddling_vwap and (is_testing_7d_support or is_testing_30d_support or is_testing_90d_support or has_avwap_support):
        if active_support_candidate["tier"] >= 5 and (is_macro_bear_stack or is_avwap_bear_stack or (vwap7d and vwap30d and vwap7d < vwap30d and current_px < vwap7d)):
            archetype = Archetypes.WATCH
        else:
            archetype = Archetypes.VWAP_SUPPORT
    elif whale_data["score"] >= 65 and whale_data["dominantSide"] == "buyers" and not is_upside_climax and not is_macro_bear_stack and not is_avwap_bear_stack and not is_testing_30d_resist and not is_testing_90d_resist and not has_avwap_resist and not is_macro_high:
        archetype = Archetypes.WHALE_ACCUMULATION
    elif whale_data["score"] >= 65 and whale_data["dominantSide"] == "sellers" and not is_downside_climax and not is_macro_low and not is_macro_bull_stack and not is_avwap_bull_stack and not is_testing_30d_support and not is_testing_90d_support and not has_avwap_support:
        archetype = Archetypes.WHALE_DISTRIBUTION
    elif is_liquidity_magnet:
        archetype = Archetypes.LIQ_MAGNET
    elif is_healthy_momentum:
        archetype = Archetypes.MOMENTUM_LONG
    elif is_healthy_momentum_short:
        archetype = Archetypes.MOMENTUM_SHORT
    elif vol_score >= 50 and ext_score <= 25 and abs(change_24h) <= 2.5 and vwap_metrics["bandRatio"] <= 0.6:
        archetype = Archetypes.HIGH_TURNOVER
    elif vol_score >= 65:
        archetype = Archetypes.VOL_SPIKE
    elif ext_score >= 50 or vwap_metrics["isBreach"]:
        archetype = Archetypes.EXTENDED
    elif misprice_score >= 60:
        archetype = Archetypes.MISPRICING_ARB

    bullish_news_archetypes = {
        Archetypes.BOTTOM_REV, Archetypes.RECOVERY_RALLY, Archetypes.CLIMAX_BOTTOM, Archetypes.BREAKOUT_LONG,
        Archetypes.MOMENTUM_LONG, Archetypes.ABSORPTION_LONG, Archetypes.CVD_LONG, Archetypes.WHALE_ACCUMULATION,
        Archetypes.SHORT_SQUEEZE, Archetypes.VP_VAH_BREAK, Archetypes.VWAP_SUPPORT,
    }
    bearish_news_archetypes = {
        Archetypes.CLIMAX_TOP, Archetypes.TOP_BREAKDOWN, Archetypes.TOP_PULLBACK, Archetypes.VWAP_RESIST,
        Archetypes.ABSORPTION_SHORT, Archetypes.CVD_SHORT, Archetypes.WHALE_DISTRIBUTION, Archetypes.LONG_SQUEEZE,
        Archetypes.VP_VAL_BREAK, Archetypes.BREAKDOWN_SHORT, Archetypes.MOMENTUM_SHORT,
    }
    setup_sentiment = "bullish" if archetype in bullish_news_archetypes else (
        "bearish" if archetype in bearish_news_archetypes else "neutral"
    )
    if archetype == Archetypes.EXTENDED:
        setup_sentiment = "bearish" if change_24h > 0 else "bullish"
    elif archetype == Archetypes.VP_RANGE_FADE:
        setup_sentiment = "bearish" if vp_data["isTestingVah"] else "bullish"
    if archetype == Archetypes.LIQ_MAGNET:
        setup_sentiment = "bearish" if pool_data["isCascadeRisk"] else "bullish"
    if archetype == Archetypes.LIQ_SWEEP_REV:
        setup_sentiment = "bearish" if pool_data.get("sweepSide") == "shorts" else "bullish" if pool_data.get("sweepSide") == "longs" else "neutral"
    setup_direction = "long" if setup_sentiment == "bullish" else "short" if setup_sentiment == "bearish" else "neutral"
    evidence_kind = (whale_data["evidenceSource"] if archetype in (Archetypes.WHALE_ACCUMULATION, Archetypes.WHALE_DISTRIBUTION)
        else "sell-print-and-trade-flow" if archetype == Archetypes.ABSORPTION_LONG
        else "buy-print-and-trade-flow" if archetype == Archetypes.ABSORPTION_SHORT
        else ("weekly-cvd-candidate" if ((archetype == Archetypes.CVD_LONG and cvd_data["isWeeklyBullDiv"]) or (archetype == Archetypes.CVD_SHORT and cvd_data["isWeeklyBearDiv"])) else "cvd-oscillator-candidate") if archetype in (Archetypes.CVD_LONG, Archetypes.CVD_SHORT)
        else pool_data["sweepSource"] if archetype == Archetypes.LIQ_SWEEP_REV
        else "candle-levels" if archetype.startswith("VP ") or archetype.startswith("VWAP ") or archetype in (Archetypes.BREAKOUT_LONG, Archetypes.BREAKDOWN_SHORT)
        else "closed-candle-contraction" if archetype == Archetypes.VOL_SQUEEZE
        else "volume-activity" if archetype in (Archetypes.HIGH_TURNOVER, Archetypes.VOL_SPIKE)
        else "liquidation-or-funding" if archetype.startswith("LIQ ") or archetype in (Archetypes.SHORT_SQUEEZE, Archetypes.LONG_SQUEEZE) else "market-snapshot")
    setup_evidence = {"reasonId": archetype.lower().replace(" ", "_"), "kind": evidence_kind,
        "direction": setup_direction, "confirmation": "candidate", "notional": pool_data["sweepNotional"] if archetype == Archetypes.LIQ_SWEEP_REV else whale_data["directionalNotional"] if evidence_kind == whale_data["evidenceSource"] else None,
        "hasConflict": False if archetype in (Archetypes.ABSORPTION_LONG, Archetypes.ABSORPTION_SHORT) else whale_data["hasConflict"]}
    if archetype == Archetypes.LIQ_SWEEP_REV:
        setup_evidence.update(price=pool_data["sweepPrice"], time=pool_data["sweepTime"])
        setup_evidence["hasConflict"] = (pool_data["sweepHasConflict"] or whale_data["hasConflict"]
            or (setup_direction == "long" and whale_data["dominantSide"] == "sellers")
            or (setup_direction == "short" and whale_data["dominantSide"] == "buyers"))
    is_squeeze = archetype in (Archetypes.SHORT_SQUEEZE, Archetypes.LONG_SQUEEZE)
    has_squeeze_execution = has_short_squeeze_execution if archetype == Archetypes.SHORT_SQUEEZE else has_long_squeeze_execution
    if is_squeeze:
        setup_evidence["kind"] = "executed-liquidation" if has_squeeze_execution else "funding-pressure"
        setup_evidence["hasExecutedLiquidations"] = has_squeeze_execution
        setup_evidence["notional"] = (squeeze_liq_data["shortVal"] if setup_direction == "long" else squeeze_liq_data["longVal"]) if has_squeeze_execution else None
        setup_evidence["funding"] = funding
    if archetype == Archetypes.VP_RANGE_FADE:
        setup_evidence["levelState"] = "testing"
        setup_evidence["level"] = "VAH" if vp_data["isTestingVah"] else "VAL"
        setup_evidence["price"] = vp_data["vah"] if vp_data["isTestingVah"] else vp_data["val"]
    elif archetype in (Archetypes.VP_VAH_BREAK, Archetypes.VP_VAL_BREAK):
        setup_evidence["levelState"] = "above" if archetype == Archetypes.VP_VAH_BREAK else "below"
        setup_evidence["level"] = "VAH" if archetype == Archetypes.VP_VAH_BREAK else "VAL"
        setup_evidence["price"] = vp_data["vah"] if archetype == Archetypes.VP_VAH_BREAK else vp_data["val"]
    elif archetype in (Archetypes.TOP_PULLBACK, Archetypes.TOP_BREAKDOWN):
        setup_evidence["levelState"] = "pullback" if archetype == Archetypes.TOP_PULLBACK else "below-references"
    news_aligned = setup_sentiment != "neutral" and news_data["dominantSentiment"] != "neutral"
    news_adjustment = 0
    if news_aligned:
        magnitude = math.floor(2 * news_data["sentimentConfidence"] * min(news_data["score"] / 80.0, 1.0) + 0.5)
        news_adjustment = magnitude if setup_sentiment == news_data["dominantSentiment"] else -magnitude
    score_before_news = composite_score
    if news_adjustment:
        composite_score = max(0, min(100, composite_score + news_adjustment))
        letter_grade = compute_letter_grade(composite_score)
    news_data["directionalAdjustment"] = news_adjustment
    news_data["appliedAdjustment"] = composite_score - score_before_news

    trigger_tag = ""
    if archetype == Archetypes.BOTTOM_REV:
        if dist_from_ath_pct is not None and dist_from_ath_pct <= -40.0:
            trigger_tag = f"{dist_from_ath_pct:.0f}% ATH ({'+' if change_24h >= 0 else ''}{change_24h:.1f}%)"
        else:
            trigger_tag = f"Bottom rev ({'+' if change_24h >= 0 else ''}{change_24h:.1f}%)"
    elif archetype == Archetypes.RECOVERY_RALLY:
        trigger_tag = f"Recovery (+{change_24h:.1f}%)"
    elif archetype == Archetypes.ABSORPTION_LONG and is_whale_absorption:
        trigger_tag = f"Whale absorb ({'+' if change_24h >= 0 else ''}{change_24h:.1f}%)"
    elif archetype == Archetypes.ABSORPTION_SHORT and is_whale_absorption_short:
        trigger_tag = f"Whale absorb ({change_24h:.1f}%)"
    elif archetype == Archetypes.CLIMAX_TOP and is_whale_distribution and change_24h >= 4.0:
        trigger_tag = f"Whale sell ({'+' if change_24h >= 0 else ''}{change_24h:.1f}%)"
    elif archetype == Archetypes.CLIMAX_TOP:
        trigger_tag = f"{'+' if change_24h >= 0 else ''}{change_24h:.1f}% climax"
    elif archetype == Archetypes.CLIMAX_BOTTOM:
        trigger_tag = f"{change_24h:.1f}% climax"
    elif archetype == Archetypes.TOP_BREAKDOWN:
        trigger_tag = f"Below levels ({change_24h:.1f}%)"
    elif archetype == Archetypes.TOP_PULLBACK:
        trigger_tag = f"Top pullback ({change_24h:.1f}%)"
    elif archetype == Archetypes.LIQ_SWEEP_REV:
        trigger_tag = f"{'Long' if setup_direction == 'long' else 'Short'} candidate · ${_fmt_vol(pool_data['sweepNotional'])} liq"
    elif archetype == Archetypes.VP_VAH_BREAK:
        trigger_tag = f"Above VAH (+{vp_data['distToVahPct']:.1f}% vs VAH)"
    elif archetype == Archetypes.VP_VAL_BREAK:
        trigger_tag = f"Below VAL ({vp_data['distToValPct']:.1f}% vs VAL)"
    elif archetype == Archetypes.VP_RANGE_FADE:
        trigger_tag = "Testing VAH" if vp_data["isTestingVah"] else "Testing VAL"
    elif archetype == Archetypes.CVD_LONG:
        weekly_wow_pct = (cvd_data.get("weeklyCvd") or {}).get("priceChangeWowPct")
        weekly_wow_label = f" ({'+' if weekly_wow_pct >= 0 else ''}{weekly_wow_pct:.1f}% WoW)" if isinstance(weekly_wow_pct, (int, float)) and math.isfinite(weekly_wow_pct) else ""
        if cvd_data.get("isConfluenceCounterLong"):
            trigger_tag = f"Late-week bull counter{weekly_wow_label}"
        elif cvd_data.get("isWeeklyBullDiv"):
            trigger_tag = f"Weekly bull div{weekly_wow_label}"
        else:
            trigger_tag = f"CVD candidate ({'+' if change_24h >= 0 else ''}{change_24h:.1f}%)"
    elif archetype == Archetypes.CVD_SHORT:
        weekly_wow_pct = (cvd_data.get("weeklyCvd") or {}).get("priceChangeWowPct")
        weekly_wow_label = f" ({'+' if weekly_wow_pct >= 0 else ''}{weekly_wow_pct:.1f}% WoW)" if isinstance(weekly_wow_pct, (int, float)) and math.isfinite(weekly_wow_pct) else ""
        if cvd_data.get("isConfluenceCounterShort"):
            trigger_tag = f"Late-week bear counter{weekly_wow_label}"
        elif cvd_data.get("isWeeklyBearDiv"):
            trigger_tag = f"Weekly bear div{weekly_wow_label}"
        else:
            trigger_tag = f"CVD candidate ({'+' if change_24h >= 0 else ''}{change_24h:.1f}%)"
    elif archetype == Archetypes.WHALE_ACCUMULATION:
        w_tot = whale_data["directionalNotional"]
        trigger_tag = f"Whale buy ({'$' + _fmt_vol(w_tot) if w_tot > 0 else whale_data['evidenceSource']})"
    elif archetype == Archetypes.WHALE_DISTRIBUTION:
        w_tot = whale_data["directionalNotional"]
        trigger_tag = f"Whale sell ({'$' + _fmt_vol(w_tot) if w_tot > 0 else whale_data['evidenceSource']})"
    elif archetype == Archetypes.VOL_SQUEEZE:
        trigger_tag = f"Compression · TR {compression_data['atrRatio'] * 100:.0f}% of baseline"
    elif archetype == Archetypes.HIGH_TURNOVER:
        trigger_tag = f"Turnover · {'+' if change_24h >= 0 else ''}{change_24h:.1f}% net"
    elif archetype == Archetypes.VWAP_RESIST:
        trigger_tag = active_resist_candidate["tag"]
    elif archetype == Archetypes.BREAKOUT_LONG:
        if is_reclaiming_avwap_high:
            trigger_tag = "AVWAP High reclaim"
        else:
            trigger_tag = f"Raw 30D break ({'+' if dist_to_30d_pct >= 0 else ''}{dist_to_30d_pct:.1f}%)"
    elif archetype == Archetypes.VWAP_SUPPORT:
        trigger_tag = active_support_candidate["tag"]
    elif archetype == Archetypes.BREAKDOWN_SHORT:
        if is_losing_avwap_low:
            trigger_tag = "AVWAP Low break"
        else:
            trigger_tag = f"Raw 30D break ({'+' if dist_to_30d_pct >= 0 else ''}{dist_to_30d_pct:.1f}%)"
    elif archetype == Archetypes.LIQ_MAGNET:
        trigger_tag = f"Liq magnet (${_fmt_vol(pool_data['poolNotional'])})"
    elif is_squeeze:
        trigger_tag = (f"{'Shorts' if setup_direction == 'long' else 'Longs'} liquidated · ${_fmt_vol(setup_evidence['notional'])}"
            if has_squeeze_execution else f"Squeeze risk · {'+' if funding >= 0 else ''}{funding:.4f}%/h funding")
    elif misprice_score >= 50:
        trigger_tag = f"{'+' if mispricing_deviation >= 0 else ''}{mispricing_deviation:.1f}% HL gap"
    elif liq_data["val15m"] > 0 or liq_data["totalVal"] > 0:
        disp_val = liq_data["val15m"] if liq_data["val15m"] > 0 else liq_data["totalVal"]
        trigger_tag = f"${_fmt_vol(disp_val)} liq"
    elif vwap_metrics["isBreach"]:
        trigger_tag = f"{'+' if vwap_metrics['distPct'] >= 0 else ''}{vwap_metrics['distPct']:.1f}% vwap"
    elif archetype == Archetypes.MOMENTUM_LONG:
        trigger_tag = f"Trend (+{change_24h:.1f}%)"
    elif archetype == Archetypes.MOMENTUM_SHORT:
        trigger_tag = f"Trend ({change_24h:.1f}%)"
    elif archetype == Archetypes.LIQ_FLUSH:
        trigger_tag = f"Liq flush ({change_24h:.1f}%)"
    elif abs(change_24h) >= 6.0:
        trigger_tag = f"{'+' if change_24h >= 0 else ''}{change_24h:.1f}% ext"
    elif abs(funding) >= 0.01:
        trigger_tag = f"{'+' if funding >= 0 else ''}{funding:.3f}% fund"
    elif archetype == Archetypes.VOL_SPIKE or vol_score >= 60:
        trigger_tag = "High turnover"

    # Tactical risk/reward guidance for hover tooltips and trader telemetry
    tactical_guidance = ""
    if archetype == Archetypes.BOTTOM_REV:
        ath_context = f"{dist_from_ath_pct:.1f}% from ATH" if dist_from_ath_pct is not None else "deep discount"
        range_context = f", {range_percentile:.1f}% range" if range_percentile is not None else ""
        tactical_guidance = f"Tactical: Upside rebound in the lower available-history range ({ath_context}{range_context}). A recent-base hold and trend reversal remain unconfirmed."
    elif archetype == Archetypes.RECOVERY_RALLY:
        v30_str = f"30D rolling VWAP (${_fmt_price(vwap30d, coin)})" if vwap30d is not None and math.isfinite(vwap30d) else "VWAP"
        tactical_guidance = f"Tactical: Extended recovery within the lower historical range (+{change_24h:.1f}% in 24h). Price has moved well beyond recent value or {v30_str} references; this is no longer a fresh bottom test. Continuation requires confirmation."
    elif archetype == Archetypes.CLIMAX_TOP:
        range_context = f" ({range_percentile:.1f}% range)" if range_percentile is not None else ""
        if vwap7d is not None and math.isfinite(vwap7d):
            retest_target = f"retest of 7D rolling VWAP (${_fmt_price(vwap7d, coin)})"
        elif vwap30d is not None and math.isfinite(vwap30d):
            retest_target = f"retest of 30D rolling VWAP (${_fmt_price(vwap30d, coin)})"
        elif vwap_metrics.get("vwap") is not None and math.isfinite(vwap_metrics["vwap"]):
            retest_target = f"retest of 24h baseline VWAP (${_fmt_price(vwap_metrics['vwap'], coin)})"
        else:
            retest_target = "VWAP retest"
        tactical_guidance = f"Tactical: Extreme upside extension near macro highs{range_context} ({'+' if change_24h >= 0 else ''}{change_24h:.1f}%). Dangerous to chase long; watch for exhaustion fade or {retest_target}."
    elif archetype == Archetypes.CLIMAX_BOTTOM:
        range_context = f" ({range_percentile:.1f}% range)" if range_percentile is not None else ""
        location = ("with historical range unavailable" if range_percentile is None else
                    "into the lower historical range" if is_macro_low else
                    "from the middle historical range")
        tactical_guidance = f"Tactical: Sharp selloff {location}{range_context} ({change_24h:.1f}%). A bounce or mean reversion remains unconfirmed."
    elif archetype == Archetypes.TOP_BREAKDOWN:
        v30_str = f" (${_fmt_price(vwap30d, coin)})" if vwap30d is not None and math.isfinite(vwap30d) else ""
        poc_str = f" (${_fmt_price(vp_data['poc'], coin)})" if vp_data.get("poc") is not None and math.isfinite(vp_data["poc"]) else ""
        ref_detail = f" (30D rolling VWAP{v30_str}; monthly POC{poc_str})" if (v30_str or poc_str) else ""
        tactical_guidance = f"Tactical: Sharp pullback from the upper stored range ({change_24h:.1f}%) with price below all available 30D VWAP and monthly POC references{ref_detail}. Sustained downside follow-through remains unconfirmed."
    elif archetype == Archetypes.TOP_PULLBACK:
        v30_str = f" (${_fmt_price(vwap30d, coin)})" if vwap30d is not None and math.isfinite(vwap30d) else ""
        poc_str = f" (${_fmt_price(vp_data['poc'], coin)})" if vp_data.get("poc") is not None and math.isfinite(vp_data["poc"]) else ""
        ref_detail = f" (30D rolling VWAP{v30_str}; monthly POC{poc_str})" if (v30_str or poc_str) else ""
        reference_context = f"Price has not broken all available 30D VWAP and monthly POC references{ref_detail}." if has_top_reference else "Structural VWAP and profile references are unavailable."
        tactical_guidance = f"Tactical: Sharp pullback from the upper stored range ({change_24h:.1f}%). {reference_context} A level breakdown remains unconfirmed."
    elif archetype == Archetypes.LIQ_SWEEP_REV:
        is_long = setup_direction == "long"
        level = f"${_fmt_price(pool_data['sweepPrice'], coin)}"
        age = "<1m" if pool_data["sweepAgeMs"] < 60_000 else f"{pool_data['sweepAgeMs'] // 60_000}m"
        event = "cleared cluster" if pool_data["sweepSource"] == "cleared-cluster" else "executed liquidation"
        cause = f"a {'long' if is_long else 'short'}-side cluster cleared" if pool_data["sweepSource"] == "cleared-cluster" else f"{pool_data['sweepSide']} liquidated"
        tactical_guidance = (
            f"Tactical: {'Bullish bounce' if is_long else 'Bearish rejection'} candidate after {cause}. "
            f"Latest qualifying {event}: ${_fmt_vol(pool_data['sweepNotional'])} at {level}, {age} ago. "
            f"Price is {abs(pool_data['sweepRejectionPct']):.2f}% {'above' if is_long else 'below'} that level. "
            f"Watch for price to hold {'above' if is_long else 'below'} {level} and continue {'higher' if is_long else 'lower'}; "
            f"a move back {'below' if is_long else 'above'} {level} invalidates the rejection. Evidence expires after 20m."
        )
        if pool_data["sweepHasConflict"]:
            tactical_guidance += " Mixed evidence: both long and short liquidation rejections qualify; direction follows the latest event."
        if (is_long and whale_data["dominantSide"] == "sellers") or (not is_long and whale_data["dominantSide"] == "buyers"):
            tactical_guidance += f" Opposing whale flow: ${_fmt_vol(whale_data['directionalNotional'])} {whale_data['dominantSide']}."
    elif archetype == Archetypes.VP_VAH_BREAK:
        tactical_guidance = f"Tactical: Price is above Value Area High (${_fmt_price(vp_data['vah'], coin)}). A sustained hold above VAH and bullish continuation remain unconfirmed."
    elif archetype == Archetypes.VP_VAL_BREAK:
        tactical_guidance = f"Tactical: Price is below Value Area Low (${_fmt_price(vp_data['val'], coin)}). A sustained hold below VAL and bearish continuation remain unconfirmed."
    elif archetype == Archetypes.VP_RANGE_FADE:
        tactical_guidance = (
            f"Tactical: Testing Value Area High resistance (${_fmt_price(vp_data['vah'], coin)}). Possible mean reversion toward POC (${_fmt_price(vp_data['poc'], coin)}); rejection and downward follow-through remain unconfirmed."
            if vp_data["isTestingVah"]
            else f"Tactical: Testing Value Area Low support (${_fmt_price(vp_data['val'], coin)}). Possible mean reversion toward POC (${_fmt_price(vp_data['poc'], coin)}); a support hold and upward follow-through remain unconfirmed."
        )
    elif archetype == Archetypes.BREAKOUT_LONG:
        if is_reclaiming_avwap_high:
            bar_str = f" ({high_bars} bars ago)" if high_bars and high_bars > 0 else ""
            tactical_guidance = f"Tactical: Reclaiming Anchor High VWAP (${_fmt_price(avwap_high, coin)}) from the cycle peak{bar_str}. Price reclaimed the cycle-peak anchored reference; watch for sustained continuation."
        else:
            tactical_guidance = f"Tactical: Fresh breakout above 30D VWAP ({'+' if dist_to_30d_pct >= 0 else ''}{dist_to_30d_pct:.1f}% above 30D rolling VWAP at ${_fmt_price(vwap30d, coin)}). Watch for sustained continuation and a defined entry/stop."
    elif archetype == Archetypes.BREAKDOWN_SHORT:
        if is_losing_avwap_low:
            bar_str = f" ({low_bars} bars ago)" if low_bars and low_bars > 0 else ""
            tactical_guidance = f"Tactical: Breakdown below Anchor Low VWAP (${_fmt_price(avwap_low, coin)}) from the cycle trough{bar_str}. Price lost the cycle-trough anchored demand reference; watch for downside continuation."
        else:
            tactical_guidance = f"Tactical: Fresh breakdown below 30D VWAP ({'+' if dist_to_30d_pct >= 0 else ''}{dist_to_30d_pct:.1f}% below 30D rolling VWAP at ${_fmt_price(vwap30d, coin)}). Watch for sustained downside continuation and defined risk."
    elif archetype == Archetypes.MOMENTUM_LONG:
        tactical_guidance = f"Tactical: Steady upward momentum ({'+' if change_24h >= 0 else ''}{change_24h:.1f}%). Solid trend without parabolic exhaustion."
    elif archetype == Archetypes.MOMENTUM_SHORT:
        tactical_guidance = f"Tactical: Steady downward momentum ({change_24h:.1f}%). Solid downtrend without panic capitulation exhaustion."
    elif archetype == Archetypes.ABSORPTION_LONG:
        tactical_guidance = "Tactical: Possible sell-print absorption. Price is above a recent sell print with buyer-dominant trade flow; confirm sustained recovery."
    elif archetype == Archetypes.ABSORPTION_SHORT:
        tactical_guidance = "Tactical: Possible buy-print absorption. Price is below a recent buy print with seller-dominant trade flow; confirm sustained breakdown."
    elif archetype == Archetypes.CVD_LONG:
        w_info = cvd_data.get("weeklyCvd") or {}
        p_wow = w_info.get("priceChangeWowPct")
        p_str = f"{p_wow:.1f}%" if isinstance(p_wow, (int, float)) and math.isfinite(p_wow) else "0.0%"
        if cvd_data.get("isConfluenceCounterLong"):
            cvd_val = cvd_data.get("cvdValue")
            val_str = f"{cvd_val:.2f}" if isinstance(cvd_val, (int, float)) and math.isfinite(cvd_val) else "-0.80+"
            tactical_guidance = f"Tactical: Late-week weekly CVD bull divergence with extreme price discount floor ({val_str}). High-conviction counter-trend long candidate; price is lower WoW ({p_str}) while structural volume delta accumulates."
        elif cvd_data.get("isWeeklyBullDiv"):
            tactical_guidance = f"Tactical: Weekly CVD bull divergence. Price is lower WoW ({p_str}) while weekly CVD shows positive/accumulating buying volume delta; watch for reversal confirmation."
        else:
            candidate = "reversal" if change_24h <= -0.2 else "upside follow-through"
            tactical_guidance = f"Tactical: Positive CVD oscillator distance with flat or falling 24h price. Heuristic {candidate} candidate; the OHLCV oscillator does not measure signed taker buying."
    elif archetype == Archetypes.CVD_SHORT:
        w_info = cvd_data.get("weeklyCvd") or {}
        p_wow = w_info.get("priceChangeWowPct")
        p_str = f"{'+' if p_wow is not None and p_wow >= 0 else ''}{p_wow:.1f}%" if isinstance(p_wow, (int, float)) and math.isfinite(p_wow) else "0.0%"
        if cvd_data.get("isConfluenceCounterShort"):
            cvd_val = cvd_data.get("cvdValue")
            val_str = f"+{cvd_val:.2f}" if isinstance(cvd_val, (int, float)) and math.isfinite(cvd_val) else "+0.80+"
            tactical_guidance = f"Tactical: Late-week weekly CVD bear divergence with extreme price premium ceiling ({val_str}). High-conviction counter-trend short candidate; price pushed higher WoW ({p_str}) without structural volume delta support."
        elif cvd_data.get("isWeeklyBearDiv"):
            tactical_guidance = f"Tactical: Weekly CVD bear divergence. Price is higher WoW ({p_str}) while weekly CVD is negative or deteriorating; watch for rejection and exhaustion."
        else:
            tactical_guidance = "Tactical: Negative CVD oscillator distance despite a positive 24h price move. Heuristic reversal candidate; watch for rejection. The OHLCV oscillator does not measure signed taker selling."
    elif archetype == Archetypes.WHALE_ACCUMULATION:
        tactical_guidance = ("Tactical: Recent qualifying large buy print. Broader accumulation and follow-through remain unconfirmed."
            if whale_data["evidenceSource"] == "print" else "Tactical: Large public-trade buy volume dominates the qualifying sample. Trader identity and sustained accumulation remain unconfirmed.")
    elif archetype == Archetypes.WHALE_DISTRIBUTION:
        tactical_guidance = ("Tactical: Recent qualifying large sell print. Broader distribution and follow-through remain unconfirmed."
            if whale_data["evidenceSource"] == "print" else "Tactical: Large public-trade sell volume dominates the qualifying sample. Trader identity and sustained distribution remain unconfirmed.")
    elif archetype == Archetypes.VOL_SQUEEZE:
        tactical_guidance = f"Tactical: Closed 4h candles show contraction: recent mean true range is {compression_data['atrRatio'] * 100:.0f}% and trading-range width is {compression_data['rangeRatio'] * 100:.0f}% of the prior baseline. Elevated turnover; breakout direction remains unconfirmed."
    elif archetype == Archetypes.HIGH_TURNOVER:
        tactical_guidance = f"Tactical: Elevated volume turnover with a small net 24h move. Volatility contraction is {'not established by recent closed 4h candles' if compression_data['status'] == 'measured' else 'unavailable without sufficient recent closed 4h candles'}; directional confirmation is pending."
    elif archetype == Archetypes.VWAP_RESIST:
        tactical_guidance = active_resist_candidate["guidance"]
    elif archetype == Archetypes.VWAP_SUPPORT:
        tactical_guidance = active_support_candidate["guidance"]
    elif archetype == Archetypes.LIQ_MAGNET:
        tactical_guidance = (
            f"Tactical: Dense resting short liquidation pool directly overhead (${_fmt_vol(pool_data['poolNotional'])}). Price magnetically drawn to trigger stops; short squeeze fuel."
            if pool_data["isMagnetPull"]
            else f"Tactical: Concentrated resting long liquidation pool directly below (${_fmt_vol(pool_data['poolNotional'])}). Elevated cascade risk if support fails."
        )
    elif is_squeeze:
        side = "Short" if setup_direction == "long" else "Long"
        move = f"{'+' if change_24h >= 0 else ''}{change_24h:.1f}%"
        fund = f"{'+' if funding >= 0 else ''}{funding:.4f}%/h"
        tactical_guidance = (f"Tactical: {side} squeeze candidate: ${_fmt_vol(setup_evidence['notional'])} of {side.lower()}s liquidated in the last 15m with a {move} 24h move. Current predicted funding: {fund}. Watch for continued {'upside' if setup_direction == 'long' else 'downside'} pressure; confirmation is pending."
            if has_squeeze_execution else f"Tactical: {side} squeeze risk from {fund} current predicted funding and a {move} 24h move. Funding indicates positioning pressure; no qualifying recent {side.lower()} liquidation burst confirms a squeeze. Watch for forced {'buying' if setup_direction == 'long' else 'selling'} and continued {'upside' if setup_direction == 'long' else 'downside'} movement.")
    elif archetype == Archetypes.MISPRICING_ARB:
        dev_str = f"{'+' if mispricing_deviation >= 0 else ''}{mispricing_deviation:.2f}%" if mispricing_deviation is not None else ""
        tactical_guidance = f"Tactical: Hyperliquid closed-session gap ({dev_str}) versus this instrument's Hyperliquid close at the underlying venue's closing time. This is not a measured cash-market basis or an executable arbitrage quote."
    elif archetype == Archetypes.LIQ_FLUSH:
        disp_val = liq_data["val15m"] if liq_data["val15m"] > 0 else liq_data["totalVal"]
        tactical_guidance = f"Tactical: Forced long liquidation cascade (${_fmt_vol(disp_val)}). High orderbook stress; wait for liquidation exhaustion before considering mean-reversion."
    elif archetype == Archetypes.VOL_SPIKE:
        tactical_guidance = f"Tactical: Elevated volume turnover (${_fmt_vol(day_ntl_vlm)} 24h vol). A spike versus historical volume is not measured; monitor price structure and directional follow-through."
    elif archetype == Archetypes.EXTENDED:
        if vwap7d is not None and math.isfinite(vwap7d):
            vwap_target = f"7D rolling VWAP (${_fmt_price(vwap7d, coin)})"
        elif vwap30d is not None and math.isfinite(vwap30d):
            vwap_target = f"30D rolling VWAP (${_fmt_price(vwap30d, coin)})"
        elif vwap_metrics.get("vwap") is not None and math.isfinite(vwap_metrics["vwap"]):
            vwap_target = f"24h baseline VWAP (${_fmt_price(vwap_metrics['vwap'], coin)})"
        else:
            vwap_target = "VWAP"
        tactical_guidance = f"Tactical: Extended from 24h baseline ({'+' if change_24h >= 0 else ''}{change_24h:.1f}%). Elevated risk of mean reversion toward {vwap_target}; avoid chasing without price consolidation."
    elif archetype == Archetypes.WATCH:
        if is_straddling_vwap:
            straddle_candidates = [
                *([{"name": "Weekly Open Anchored VWAP (WTD)", "price": avwap_week, "dist": dist_to_avwap_week_pct}] if is_week_mature else []),
                *([{"name": "Monthly Open Anchored VWAP (MTD)", "price": avwap_month, "dist": dist_to_avwap_month_pct}] if is_month_mature else []),
                {"name": "Quarterly Open Anchored VWAP (QTD)", "price": avwap_quarter, "dist": dist_to_avwap_quarter_pct},
                {"name": "Yearly Open Anchored VWAP (YTD)", "price": avwap_year, "dist": dist_to_avwap_year_pct},
                {"name": "Anchor High AVWAP (cycle peak)", "price": avwap_high, "dist": dist_to_avwap_high_pct},
                {"name": "Anchor Low AVWAP (cycle trough)", "price": avwap_low, "dist": dist_to_avwap_low_pct},
                {"name": "7D rolling VWAP", "price": vwap7d, "dist": dist_to_7d_pct},
                {"name": "30D rolling VWAP", "price": vwap30d, "dist": dist_to_30d_pct},
                {"name": "90D rolling VWAP", "price": vwap90d, "dist": dist_to_90d_pct},
            ]
            valid_straddles = [
                c for c in straddle_candidates
                if c["price"] is not None and math.isfinite(c["price"])
                and c["dist"] is not None and abs(c["dist"]) < VWAP_DEADBAND_PCT
            ]
            valid_straddles.sort(key=lambda c: abs(c["dist"]))
            closest = valid_straddles[0] if valid_straddles else None

            trigger_tag = f"Level straddle (±{int(round(VWAP_DEADBAND_PCT * 100))}bps)"
            if closest:
                dist_str = f"{'+' if closest['dist'] >= 0 else ''}{closest['dist']:.2f}%"
                tactical_guidance = f"Tactical: Straddling {closest['name']} (${_fmt_price(closest['price'], coin)}, {dist_str}) within the ±{int(round(VWAP_DEADBAND_PCT * 100))}bps deadband. Contested level without directional clearance; wait for a confirmed hold above or rejection below {closest['name']} (${_fmt_price(closest['price'], coin)}) before establishing directional bias."
            else:
                tactical_guidance = f"Tactical: Straddling structural VWAP within the ±{int(round(VWAP_DEADBAND_PCT * 100))}bps deadband. Contested level without directional clearance; wait for a confirmed hold above or rejection below before establishing directional bias."
        else:
            tactical_guidance = "Tactical: Neutral developing market structure. No urgent catalyst imbalance; monitor for emerging volume or momentum triggers."

    # Confluence integration with Copilot Signal
    copilot_signal = None
    is_toxic_halted = False
    has_copilot_friction = False
    score_before_copilot = composite_score

    if effective_copilot_signal and effective_copilot_signal.get("coin") and str(coin).upper() == str(effective_copilot_signal.get("coin")).upper():
        copilot_signal = effective_copilot_signal
        is_toxic = bool(effective_copilot_signal.get("isToxicHalted") or ("Toxic flow" in str(effective_copilot_signal.get("reason") or "")))
        if is_toxic:
            is_toxic_halted = True
            composite_score = max(0, composite_score - 15)
            letter_grade = compute_letter_grade(composite_score)
            trigger_tag = "⚠️ Toxic halt"
            halt_sec = effective_copilot_signal.get("toxicHaltRemainingSeconds") or 15
            tactical_guidance = f"Tactical: Copilot toxic flow halt active ({halt_sec}s cooldown). Microstructure sweep detected — adverse orderbook risk."
        else:
            act = str(effective_copilot_signal.get("action") or "HOLD").upper()
            conv = max(0.0, min(1.0, float(effective_copilot_signal.get("conviction") or 0.0)))
            conv_pct = round(conv * 100)
            is_bullish = setup_direction == "long"
            is_bearish = setup_direction == "short"
            if act == "BUY" and is_bullish:
                bonus = round(conv * 15)
                composite_score = min(100, composite_score + bonus)
                letter_grade = compute_letter_grade(composite_score)
                trigger_tag = f"⚡ Copilot Buy ({conv_pct}%)"
                tactical_guidance = (tactical_guidance + " " if tactical_guidance else "") + f"Confluence: Copilot aligns BUY with {conv_pct}% conviction."
            elif act == "SELL" and is_bearish:
                bonus = round(conv * 15)
                composite_score = min(100, composite_score + bonus)
                letter_grade = compute_letter_grade(composite_score)
                trigger_tag = f"⚡ Copilot Sell ({conv_pct}%)"
                tactical_guidance = (tactical_guidance + " " if tactical_guidance else "") + f"Confluence: Copilot aligns SELL with {conv_pct}% conviction."
            elif act == "SELL" and is_bullish and conv >= 0.65:
                has_copilot_friction = True
                penalty = round(conv * 12)
                composite_score = max(0, composite_score - penalty)
                letter_grade = compute_letter_grade(composite_score)
                trigger_tag = f"⚠️ Sell friction ({conv_pct}%)"
                tactical_guidance = (tactical_guidance + " " if tactical_guidance else "") + f"⚠️ Orderflow Friction: Copilot detects opposing SELL pressure ({conv_pct}% conviction). Setup is fighting live DOM selling."
            elif act == "BUY" and is_bearish and conv >= 0.65:
                has_copilot_friction = True
                penalty = round(conv * 12)
                composite_score = max(0, composite_score - penalty)
                letter_grade = compute_letter_grade(composite_score)
                trigger_tag = f"⚠️ Buy friction ({conv_pct}%)"
                tactical_guidance = (tactical_guidance + " " if tactical_guidance else "") + f"⚠️ Orderflow Friction: Copilot detects opposing BUY pressure ({conv_pct}% conviction). Setup is fighting live DOM bids."

    copilot_adjustment = composite_score - score_before_copilot
    whale_direction = whale_data["flowSide"] if archetype in (Archetypes.ABSORPTION_LONG, Archetypes.ABSORPTION_SHORT) else whale_data["dominantSide"]
    opposing_whale = ((setup_direction == "long" and whale_direction == "sellers" and (float(whale_data.get("directionalNotional", 0) or 0) >= 250_000 or float(whale_data.get("score", 0) or 0) >= 60))
        or (setup_direction == "short" and whale_direction == "buyers" and (float(whale_data.get("directionalNotional", 0) or 0) >= 250_000 or float(whale_data.get("score", 0) or 0) >= 60)))
    general_flow = whale_data.get("generalFlow") or {}
    general_buy = max(0.0, float(general_flow.get("buyVol", 0) or 0))
    general_sell = max(0.0, float(general_flow.get("sellVol", 0) or 0))
    general_total = general_buy + general_sell
    opposing_taker_flow = bool(
        float(general_flow.get("sampleCount", 0) or 0) >= 100
        and (general_total >= 250_000 or (general_buy > 0 and general_sell > 0 and (general_sell / general_buy >= 2.0 or general_buy / general_sell >= 2.0)))
        and (
            (setup_direction == "long" and general_sell > general_buy * 1.5)
            or (setup_direction == "short" and general_buy > general_sell * 1.5)
        )
    )
    opposing_weekly_cvd = bool(
        (setup_direction == "long" and cvd_data.get("isWeeklyBearDiv"))
        or (setup_direction == "short" and cvd_data.get("isWeeklyBullDiv"))
    )
    opposing_weekly_trend = bool(
        (setup_direction == "long" and is_weekly_bear_trend)
        or (setup_direction == "short" and is_weekly_bull_trend)
    )
    opposing_news = bool(
        setup_sentiment != "neutral" and news_data["dominantSentiment"] != "neutral"
        and setup_sentiment != news_data["dominantSentiment"]
        and news_data["count"] >= 2 and news_data["score"] >= 70
        and news_data["sentimentConfidence"] >= 0.6
    )
    setup_evidence["conflicts"] = ((["opposing whale flow"] if opposing_whale else [])
        + ([f"opposing weekly CVD {'bear' if setup_direction == 'long' else 'bull'} divergence"] if opposing_weekly_cvd else [])
        + (["opposing weekly CVD trend"] if opposing_weekly_trend else [])
        + (["opposing news sentiment"] if opposing_news else [])
        + (["opposing Copilot pressure"] if has_copilot_friction else [])
        + (["mixed whale or sweep evidence"] if setup_evidence["hasConflict"] and not opposing_whale else []))

    is_tier1_macro_long = setup_direction == "long" and (is_macro_bull_stack or is_avwap_bull_stack) and not opposing_whale and not opposing_news and not has_copilot_friction
    is_tier1_macro_short = setup_direction == "short" and (is_macro_bear_stack or is_avwap_bear_stack) and not opposing_whale and not opposing_news and not has_copilot_friction
    is_tier1_macro_stack = (is_tier1_macro_long or is_tier1_macro_short) and composite_score >= 55

    has_hard_conflict = bool(
        opposing_whale
        or opposing_news
        or has_copilot_friction
        or (setup_evidence.get("hasConflict") and not opposing_weekly_cvd and not opposing_weekly_trend)
    )

    setup_evidence["hasConflict"] = bool(
        has_hard_conflict or (not is_tier1_macro_stack and (opposing_weekly_cvd or opposing_weekly_trend))
    )
    setup_evidence["hasCvdHeadwind"] = bool((opposing_weekly_cvd or opposing_weekly_trend) and is_tier1_macro_stack)
    if opposing_news:
        tactical_guidance += f" Opposing news sentiment: {news_data['dominantSentiment']} sentiment dominates {news_data['count']} recent relevant stories against the {setup_direction.upper()} candidate. Directional confirmation is pending."
    if opposing_weekly_cvd and cvd_data.get("weeklyCvd"):
        w = cvd_data["weeklyCvd"]
        p_wow = float(w.get("priceChangeWowPct", 0.0) or 0.0)
        c_cvd = float(w.get("currCvd", 0.0) or 0.0)
        p_cvd = float(w.get("prevCvd", 0.0) or 0.0)
        c_state = "negative" if c_cvd < 0 else "diverging"
        tactical_guidance += f" Opposing weekly CVD {'bear' if setup_direction == 'long' else 'bull'} divergence: price moved {'+' if p_wow >= 0 else ''}{p_wow:.1f}% WoW while weekly CVD is {c_state} ({'+' if c_cvd >= 0 else ''}{_fmt_vol(c_cvd)} vs prev {'+' if p_cvd >= 0 else ''}{_fmt_vol(p_cvd)})."
    if opposing_weekly_trend:
        trend_clean = re.sub(r"\s+aligned$", "", str(cvd_data.get("weeklyTrend") or ""), flags=re.IGNORECASE).lower()
        tactical_guidance += f" Opposing weekly CVD trend: price and volume delta are {trend_clean} aligned against the {setup_direction.upper()} candidate. Weekly confirmation is pending."
    if archetype == Archetypes.VP_RANGE_FADE and sum((opposing_whale, opposing_weekly_cvd or opposing_weekly_trend, has_copilot_friction)) >= 2:
        setup_evidence["confirmation"] = "contested"
        setup_evidence["presentation"] = "watch"
        trigger_tag += " · watch"
        tactical_guidance += " Multiple observed signals oppose this value-area fade; watch for a level hold or rejection before directional confirmation."
    if archetype in (Archetypes.VP_VAH_BREAK, Archetypes.VP_VAL_BREAK, Archetypes.BREAKOUT_LONG, Archetypes.BREAKDOWN_SHORT):
        if opposing_taker_flow or opposing_whale or has_copilot_friction:
            setup_evidence["confirmation"] = "contested"
            setup_evidence["presentation"] = "watch"
            if "watch" not in trigger_tag:
                trigger_tag += " · watch"
            tactical_guidance += f" Opposing live orderflow: order flow is {'seller' if setup_direction == 'long' else 'buyer'}-dominated at this breakout reference. Breakout continuation is unconfirmed; watch for absorption before entry."

    signal_stage_info = classify_signal_stage(
        coin=coin,
        archetype=archetype,
        setup_direction=setup_direction,
        setup_evidence=setup_evidence,
        current_px=current_px,
        change_24h=change_24h,
        ext_score=ext_score,
        vol_score=vol_score,
        fund_score=fund_score,
        vwap_metrics=vwap_metrics,
        vp_data=vp_data,
        cvd_data=cvd_data,
        pool_data=pool_data,
        whale_data=whale_data,
        active_indicators=active_indicators,
        is_upside_climax=is_upside_climax,
        is_downside_climax=is_downside_climax,
        is_bottom_reversal=is_bottom_reversal,
        is_extended_recovery=is_extended_recovery,
        is_top_breakdown=is_top_breakdown,
        is_top_pullback=is_top_pullback,
        is_breaking_out_30d=is_breaking_out_30d,
        is_breaking_down_30d=is_breaking_down_30d,
        is_healthy_momentum=is_healthy_momentum,
        is_healthy_momentum_short=is_healthy_momentum_short,
        is_vp_vah_break=is_vp_vah_break,
        is_vp_val_break=is_vp_val_break,
        is_liq_sweep_reversal=is_liq_sweep_reversal,
        is_whale_absorption=is_whale_absorption,
        is_whale_absorption_short=is_whale_absorption_short,
        has_short_squeeze_execution=has_short_squeeze_execution,
        has_long_squeeze_execution=has_long_squeeze_execution,
        is_testing_30d_resist=is_testing_30d_resist,
        is_testing_90d_resist=is_testing_90d_resist,
        is_testing_7d_support=is_testing_7d_support,
        is_testing_90d_support=is_testing_90d_support,
        is_testing_avwap_high=is_testing_avwap_high,
        is_reclaiming_avwap_high=is_reclaiming_avwap_high,
        is_testing_avwap_low=is_testing_avwap_low,
        is_losing_avwap_low=is_losing_avwap_low,
        has_avwap_resist=has_avwap_resist,
        resolved_ath=resolved_ath,
        resolved_atl=resolved_atl,
        vwap30d=vwap30d,
        vwap7d=vwap7d,
        avwap_high=avwap_high,
        avwap_low=avwap_low,
        is_avwap_bull_stack=is_avwap_bull_stack,
        is_avwap_bear_stack=is_avwap_bear_stack,
        is_macro_bull_stack=is_macro_bull_stack,
        is_macro_bear_stack=is_macro_bear_stack,
        active_vwap_support_level=active_vwap_support_level,
        active_vwap_resist_level=active_vwap_resist_level,
    )

    setup_evidence["stage"] = signal_stage_info["stage"]
    setup_evidence["stageLabel"] = signal_stage_info["stageLabel"]
    sr_level = signal_stage_info.get("supportResistanceLevel")
    if not setup_evidence.get("price") and sr_level is not None and sr_level > 0:
        setup_evidence["price"] = sr_level

    target_price = None
    target_price_2r = None
    target_price_3r = None
    risk_reward_ratio = None

    inv_price = signal_stage_info.get("invalidationPrice")
    if current_px > 0 and inv_price is not None and inv_price > 0 and setup_direction != "neutral":
        if setup_direction == "long" and current_px > inv_price:
            risk = current_px - inv_price
            target_price_2r = current_px + 2.0 * risk
            target_price_3r = current_px + 3.0 * risk
            target_price = target_price_2r
            risk_reward_ratio = 2.0
        elif setup_direction == "short" and current_px < inv_price:
            risk = inv_price - current_px
            target_price_2r = max(0.0, current_px - 2.0 * risk)
            target_price_3r = max(0.0, current_px - 3.0 * risk)
            target_price = target_price_2r
            risk_reward_ratio = 2.0

    return {
        "signalStage": signal_stage_info["stage"],
        "signalStageLabel": signal_stage_info["stageLabel"],
        "signalStageReason": signal_stage_info["reason"],
        "invalidationPrice": signal_stage_info["invalidationPrice"],
        "supportResistanceLevel": signal_stage_info["supportResistanceLevel"],
        "targetPrice": target_price,
        "targetPrice2R": target_price_2r,
        "targetPrice3R": target_price_3r,
        "riskRewardRatio": risk_reward_ratio,
        "executionProfile": signal_stage_info["executionProfile"],
        "isConfirmed": signal_stage_info["isConfirmed"],
        "isEarlyDca": signal_stage_info["isEarlyDca"],
        "setupDirection": setup_direction,
        "setupEvidence": setup_evidence,
        "coin": coin,
        "displayCoin": str(coin).replace("/USDC", "").replace("xyz:", ""),
        "score": composite_score,
        "intensityScore": max(0, min(10, round(composite_score / 10))),
        "intensity": max(0, min(10, round(composite_score / 10))),
        "letterGrade": letter_grade,
        "archetype": archetype,
        "triggerTag": trigger_tag,
        "tacticalGuidance": tactical_guidance,
        "copilotSignal": copilot_signal,
        "copilotAdjustment": copilot_adjustment,
        "hasCopilotFriction": has_copilot_friction,
        "jevSignal": copilot_signal,
        "jevAdjustment": copilot_adjustment,
        "hasJevFriction": has_copilot_friction,
        "isToxicHalted": is_toxic_halted,
        "currentPx": current_px,
        "change24h": change_24h,
        "dayNtlVlm": day_ntl_vlm,
        "oi": oi,
        "funding": funding,
        "ath": resolved_ath,
        "atl": resolved_atl,
        "distFromAthPct": dist_from_ath_pct,
        "distFromAtlPct": dist_from_atl_pct,
        "rangePercentile": range_percentile,
        "isMacroLowRange": is_macro_low,
        "isMacroHighRange": is_macro_high,
        "extScore": ext_score,
        "liqScore": liq_data["score"],
        "volScore": vol_score,
        "fundScore": fund_score,
        "vwapScore": effective_vwap_score,
        "cvdScore": cvd_data["score"],
        "whaleScore": whale_data["score"],
        "newsScore": news_data["score"],
        "vpScore": vp_data["score"],
        "poolScore": pool_data["score"],
        "vwapMetrics": vwap_metrics,
        "liqData": liq_data,
        "cvdData": cvd_data,
        "whaleData": whale_data,
        "newsData": news_data,
        "vpData": vp_data,
        "poolData": pool_data,
        "compressionData": compression_data,
        "mispricingDeviation": mispricing_deviation or 0.0,
        "activeIndicators": {
            "vwap30d": vwap30d,
            "vwap7d": vwap7d,
            "vwap90d": vwap90d,
            "vwap365d": vwap365d,
            "distTo30dPct": dist_to_30d_pct,
            "distTo7dPct": dist_to_7d_pct,
            "distTo90dPct": dist_to_90d_pct,
            "cvdDelta": cvd_delta,
            "lastWhaleMarker": last_whale_marker,
            "isWhaleDistribution": is_whale_distribution,
            "isWhaleAccumulation": is_whale_accumulation,
            "isWhaleAbsorption": is_whale_absorption,
            "isWhaleAbsorptionShort": is_whale_absorption_short,
            "isTesting30dResist": is_testing_30d_resist,
            "isTesting7dResist": is_testing_7d_resist,
            "isBreakingOut30d": is_breaking_out_30d,
            "isBreakingDown30d": is_breaking_down_30d,
            "isTesting7dSupport": is_testing_7d_support,
            "isTesting30dSupport": is_testing_30d_support,
            "isTesting90dResist": is_testing_90d_resist,
            "isTesting90dSupport": is_testing_90d_support,
            "isMacroBullStack": is_macro_bull_stack,
            "isMacroBearStack": is_macro_bear_stack,
            "avwapYear": avwap_year,
            "avwapQuarter": avwap_quarter,
            "avwapMonth": avwap_month,
            "avwapWeek": avwap_week,
            "avwapHigh": avwap_high,
            "avwapLow": avwap_low,
            "avwapYtdHigh": avwap_ytd_high,
            "avwapYtdLow": avwap_ytd_low,
            "distToAvwapYearPct": dist_to_avwap_year_pct,
            "distToAvwapQuarterPct": dist_to_avwap_quarter_pct,
            "distToAvwapMonthPct": dist_to_avwap_month_pct,
            "distToAvwapWeekPct": dist_to_avwap_week_pct,
            "distToAvwapHighPct": dist_to_avwap_high_pct,
            "distToAvwapLowPct": dist_to_avwap_low_pct,
            "distToAvwapYtdHighPct": dist_to_avwap_ytd_high_pct,
            "distToAvwapYtdLowPct": dist_to_avwap_ytd_low_pct,
            "isAvwapBullStack": is_avwap_bull_stack,
            "isAvwapBearStack": is_avwap_bear_stack,
            "isTestingAvwapHigh": is_testing_avwap_high,
            "isReclaimingAvwapHigh": is_reclaiming_avwap_high,
            "isTestingAvwapLow": is_testing_avwap_low,
            "isLosingAvwapLow": is_losing_avwap_low,
            "isTestingAvwapYearResist": is_testing_avwap_year_resist,
            "isTestingAvwapYearSupport": is_testing_avwap_year_support,
            "isTestingAvwapQuarterResist": is_testing_avwap_quarter_resist,
            "isTestingAvwapQuarterSupport": is_testing_avwap_quarter_support,
            "isTestingAvwapMonthResist": is_testing_avwap_month_resist,
            "isTestingAvwapMonthSupport": is_testing_avwap_month_support,
            "isTestingAvwapWeekResist": is_testing_avwap_week_resist,
            "isTestingAvwapWeekSupport": is_testing_avwap_week_support,
            "isStraddlingVwap": is_straddling_vwap,
            "avwaps": active_indicators.get("avwaps") if isinstance(active_indicators, dict) else None,
            "isUpsideClimax": is_upside_climax,
            "isDownsideClimax": is_downside_climax,
            "isBottomReversal": is_bottom_reversal,
            "isTopBreakdown": is_top_breakdown,
            "isHealthyMomentum": is_healthy_momentum,
            "isHealthyMomentumShort": is_healthy_momentum_short,
            "monthlyVp": active_monthly_vp,
            "quarterlyVp": active_quarterly_vp,
            "liquidationClusters": active_clusters,
            "sessionVwapDaily": active_session_vwap,
            "weeklyCvd": cvd_data.get("weeklyCvd"),
            "ath": resolved_ath,
            "atl": resolved_atl,
        } if active_indicators else None,
    }


_scanner_setup_history = {}
_scanner_established_candidate = {}
_last_scanner_rankings = {}

def clear_scanner_setup_history():
    _scanner_setup_history.clear()
    _scanner_established_candidate.clear()
    _last_scanner_rankings.clear()

def evaluate_market_universe(
    asset_snapshots: Dict[str, Any],
    all_mids: Optional[Dict[str, Any]] = None,
    liquidation_cache: Optional[Any] = None,
    stock_mispricing: Optional[List[Dict[str, Any]]] = None,
    vwap_data: Optional[Dict[str, Any]] = None,
    current_coin: str = "",
    active_indicators: Optional[Dict[str, Any]] = None,
    coin_indicator_cache: Optional[Any] = None,
    active_copilot_signal: Optional[Dict[str, Any]] = None,
    copilot_signals_by_coin: Optional[Any] = None,
    active_jev_signal: Optional[Dict[str, Any]] = None,
    jev_signals_by_coin: Optional[Any] = None,
    cvd_readings: Optional[Any] = None,
    flow_cache: Optional[Any] = None,
    whale_flow_cache: Optional[Any] = None,
    large_trade_cache: Optional[Any] = None,
    news_by_coin: Optional[Any] = None,
    rvwap_source_cache: Optional[Any] = None,
    candle_cache: Optional[Any] = None,
    is_hide_listed: Optional[Any] = None,
    min_score: int = 20,
    min_oi: float = DEFAULT_MIN_SCANNER_OI,
    min_day_vol: float = DEFAULT_MIN_SCANNER_VOL,
    now_ms: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Evaluates the full asset universe with separate OI and volume floors."""
    results = []
    mids = all_mids or {}
    now = now_ms or 0
    effective_active_copilot_signal = active_copilot_signal or active_jev_signal
    effective_copilot_signals_by_coin = copilot_signals_by_coin or jev_signals_by_coin

    def get_candles_for_coin(c_name: str, u_name: str) -> Optional[List[Dict[str, Any]]]:
        if rvwap_source_cache and hasattr(rvwap_source_cache, "get"):
            rows = rvwap_source_cache.get(c_name) or rvwap_source_cache.get(u_name)
            if isinstance(rows, list) and len(rows) > 0:
                return rows
        if candle_cache and hasattr(candle_cache, "get"):
            for tf in ("4h", "1h", "2h", "1d"):
                c = candle_cache.get(f"{u_name}:{tf}") or candle_cache.get(f"{c_name}:{tf}")
                if isinstance(c, list) and len(c) > 0:
                    return c
        return None

    mispricing_map = {}
    if isinstance(stock_mispricing, list):
        for item in stock_mispricing:
            c = item.get("coin")
            if c:
                mispricing_map[str(c).upper()] = float(item.get("deviationPct", 0.0) or 0.0)

    for coin, snap in (asset_snapshots or {}).items():
        if not coin or not snap:
            continue
        if callable(is_hide_listed) and is_hide_listed(coin):
            continue

        mark_px = float(snap.get("markPx") or 0.0)
        mid_val = mids.get(coin) or mids.get(str(coin).upper())
        try:
            current_px = float(mid_val) if mid_val is not None and float(mid_val) > 0 else mark_px
        except (ValueError, TypeError):
            current_px = mark_px

        change_24h = float(snap.get("change") or 0.0)
        day_ntl_vlm = float(snap.get("dayNtlVlm") or 0.0)
        oi = float(snap.get("oi") or 0.0)
        funding = float(snap.get("funding") or 0.0)

        is_current = bool(current_coin and str(coin).upper() == str(current_coin).upper())
        if oi < min_oi or day_ntl_vlm < min_day_vol:
            continue

        upper_coin = str(coin).upper()

        # Cache extractions supporting dict or map with case-insensitivity
        liqs = []
        if isinstance(liquidation_cache, dict):
            liqs = liquidation_cache.get(coin) or liquidation_cache.get(upper_coin) or []
        elif hasattr(liquidation_cache, "get"):
            liqs = liquidation_cache.get(coin) or liquidation_cache.get(upper_coin) or []

        explicit_vwap = None
        explicit_bands = None
        if is_current and vwap_data:
            v_val = float(vwap_data.get("vwap") or 0.0)
            if v_val > 0:
                explicit_vwap = v_val
                explicit_bands = vwap_data.get("bands")

        coin_cvd = None
        if isinstance(cvd_readings, dict):
            entry = cvd_readings.get(coin) or cvd_readings.get(upper_coin)
            if isinstance(entry, dict):
                coin_cvd = entry.get("value")
            elif isinstance(entry, (int, float)):
                coin_cvd = float(entry)
        elif hasattr(cvd_readings, "get"):
            entry = cvd_readings.get(coin) or cvd_readings.get(upper_coin)
            if isinstance(entry, dict):
                coin_cvd = entry.get("value")
            elif isinstance(entry, (int, float)):
                coin_cvd = float(entry)

        coin_flow = None
        if hasattr(flow_cache, "get"):
            coin_flow = flow_cache.get(coin) or flow_cache.get(upper_coin)

        coin_whale_flow = None
        if hasattr(whale_flow_cache, "get"):
            coin_whale_flow = whale_flow_cache.get(coin) or whale_flow_cache.get(upper_coin)

        # Extract whale trade marker (from coin indicators or large trade cache)
        cached_ind = None
        if hasattr(coin_indicator_cache, "get"):
            cached_ind = coin_indicator_cache.get(upper_coin) or coin_indicator_cache.get(coin)
        elif isinstance(coin_indicator_cache, dict):
            cached_ind = coin_indicator_cache.get(upper_coin) or coin_indicator_cache.get(coin)

        coin_ind = active_indicators if is_current else cached_ind
        coin_whale_marker = coin_ind.get("lastWhaleMarker") if coin_ind else None
        if not coin_whale_marker and large_trade_cache and hasattr(large_trade_cache, "get"):
            trades = large_trade_cache.get(coin) or large_trade_cache.get(upper_coin)
            if isinstance(trades, list) and len(trades) > 0:
                latest_trade = trades[0]
                trade_px = float(latest_trade.get("px") or latest_trade.get("price") or 0.0)
                if trade_px > 0:
                    s_side = str(latest_trade.get("side") or "").upper()
                    is_buy = s_side in ("B", "BUY") or bool(latest_trade.get("isBuy"))
                    trade_notional = float((latest_trade.get("value") if latest_trade.get("value") is not None else latest_trade.get("notional")) or 0.0)
                    coin_whale_marker = {
                        "price": trade_px,
                        "isBuy": is_buy,
                        "time": int(latest_trade.get("time") or (now or 0)),
                        "value": trade_notional,
                        "notional": trade_notional,
                    }

        coin_news = []
        if hasattr(news_by_coin, "get"):
            coin_news = news_by_coin.get(coin) or news_by_coin.get(upper_coin) or []

        misprice_dev = mispricing_map.get(upper_coin, 0.0)

        coin_ath = float(snap.get("ath") or 0.0) or None
        coin_atl = float(snap.get("atl") or 0.0) or None
        if (not coin_ath or not coin_atl) and coin_ind:
            coin_ath = coin_ind.get("ath") or coin_ath
            coin_atl = coin_ind.get("atl") or coin_atl

        if not coin_ath or not coin_atl:
            rows = get_candles_for_coin(coin, upper_coin)
            if rows:
                max_h = 0.0
                min_l = float("inf")
                for r in rows:
                    h = float(r.get("h", r.get("high", 0.0)))
                    l = float(r.get("l", r.get("low", 0.0)))
                    if h > max_h:
                        max_h = h
                    if 0 < l < min_l:
                        min_l = l
                if max_h > 0 and min_l < float("inf") and max_h >= min_l:
                    if not coin_ath:
                        coin_ath = max_h
                    if not coin_atl:
                        coin_atl = min_l

        coin_monthly_vp = None
        coin_quarterly_vp = None
        coin_vwap7d = None
        coin_vwap30d = None
        coin_vwap90d = None
        coin_avwaps = None
        coin_clusters = []
        coin_weekly_cvd = None

        if coin_ind:
            coin_monthly_vp = coin_ind.get("monthlyVp") or coin_ind.get("volumeProfile")
            coin_quarterly_vp = coin_ind.get("quarterlyVp")
            coin_clusters = coin_ind.get("liquidationClusters") or []
            coin_vwap7d = coin_ind.get("vwap7d") or coin_ind.get("rvwap7d")
            coin_vwap30d = coin_ind.get("vwap30d") or coin_ind.get("rvwap30d")
            coin_vwap90d = coin_ind.get("vwap90d") or coin_ind.get("rvwap90d")
            coin_avwaps = coin_ind.get("avwaps")
            coin_weekly_cvd = coin_ind.get("weeklyCvd")

        if not coin_weekly_cvd and isinstance(cvd_readings, dict):
            entry = cvd_readings.get(coin) or cvd_readings.get(upper_coin)
            if isinstance(entry, dict):
                coin_weekly_cvd = entry.get("weeklyCvd")
        elif not coin_weekly_cvd and hasattr(cvd_readings, "get"):
            entry = cvd_readings.get(coin) or cvd_readings.get(upper_coin)
            if isinstance(entry, dict):
                coin_weekly_cvd = entry.get("weeklyCvd")

        if not coin_monthly_vp or not coin_vwap30d or not coin_avwaps or not coin_weekly_cvd:
            rows = get_candles_for_coin(coin, upper_coin)
            if isinstance(rows, list) and len(rows) >= 5:
                if not coin_monthly_vp:
                    coin_monthly_vp = compute_volume_profile_from_candles(rows, 180)
                if not coin_quarterly_vp:
                    coin_quarterly_vp = compute_volume_profile_from_candles(rows, 540)
                if not coin_vwap7d:
                    coin_vwap7d = compute_vwap_from_candles(rows, 42)
                if not coin_vwap30d:
                    coin_vwap30d = compute_vwap_from_candles(rows, 180)
                if not coin_vwap90d:
                    coin_vwap90d = compute_vwap_from_candles(rows, 540)
                if not coin_avwaps:
                    coin_avwaps = compute_anchored_vwaps(rows, now)
                if not coin_weekly_cvd:
                    coin_weekly_cvd = compute_weekly_cvd(rows, now, current_px)
            if coin_indicator_cache is not None and hasattr(coin_indicator_cache, "__setitem__"):
                existing = coin_indicator_cache.get(upper_coin) or {}
                coin_indicator_cache[upper_coin] = {
                    **existing,
                    "vwap7d": coin_vwap7d,
                    "vwap30d": coin_vwap30d,
                    "vwap90d": coin_vwap90d,
                    "monthlyVp": coin_monthly_vp,
                    "quarterlyVp": coin_quarterly_vp,
                    "avwaps": coin_avwaps,
                    "avwapYear": coin_avwaps.get("avwapYear") if isinstance(coin_avwaps, dict) else None,
                    "avwapQuarter": coin_avwaps.get("avwapQuarter") if isinstance(coin_avwaps, dict) else None,
                    "avwapMonth": coin_avwaps.get("avwapMonth") if isinstance(coin_avwaps, dict) else None,
                    "avwapWeek": coin_avwaps.get("avwapWeek") if isinstance(coin_avwaps, dict) else None,
                    "avwapHigh": coin_avwaps.get("avwapHigh") if isinstance(coin_avwaps, dict) else None,
                    "avwapLow": coin_avwaps.get("avwapLow") if isinstance(coin_avwaps, dict) else None,
                    "highBars": coin_avwaps.get("highBars") if isinstance(coin_avwaps, dict) else None,
                    "lowBars": coin_avwaps.get("lowBars") if isinstance(coin_avwaps, dict) else None,
                    "weeklyCvd": coin_weekly_cvd,
                }

        # Resolve Copilot signal for this coin
        coin_copilot_signal = None
        if hasattr(effective_copilot_signals_by_coin, "get"):
            coin_copilot_signal = effective_copilot_signals_by_coin.get(upper_coin) or effective_copilot_signals_by_coin.get(coin)
        elif isinstance(effective_copilot_signals_by_coin, dict):
            coin_copilot_signal = effective_copilot_signals_by_coin.get(upper_coin) or effective_copilot_signals_by_coin.get(coin)
        if not coin_copilot_signal and effective_active_copilot_signal and effective_active_copilot_signal.get("coin") and upper_coin == str(effective_active_copilot_signal.get("coin")).upper():
            coin_copilot_signal = effective_active_copilot_signal

        if not coin_monthly_vp and coin_copilot_signal:
            poc = float(coin_copilot_signal.get("poc") or 0.0)
            vah = float(coin_copilot_signal.get("vah") or 0.0)
            val = float(coin_copilot_signal.get("val") or 0.0)
            if poc > 0 and vah > 0 and val > 0:
                coin_monthly_vp = {
                    "pocPrice": poc,
                    "vahPrice": vah,
                    "valPrice": val,
                }

        final_ind = dict(coin_ind) if coin_ind else None
        if not final_ind and (coin_vwap30d or coin_vwap7d or coin_vwap90d or coin_monthly_vp or coin_quarterly_vp or coin_whale_marker or coin_avwaps or coin_weekly_cvd):
            final_ind = {
                "vwap7d": coin_vwap7d,
                "vwap30d": coin_vwap30d,
                "vwap90d": coin_vwap90d,
                "monthlyVp": coin_monthly_vp,
                "quarterlyVp": coin_quarterly_vp,
                "lastWhaleMarker": coin_whale_marker,
                "avwaps": coin_avwaps,
                "avwapYear": coin_avwaps.get("avwapYear") if isinstance(coin_avwaps, dict) else None,
                "avwapQuarter": coin_avwaps.get("avwapQuarter") if isinstance(coin_avwaps, dict) else None,
                "avwapMonth": coin_avwaps.get("avwapMonth") if isinstance(coin_avwaps, dict) else None,
                "avwapWeek": coin_avwaps.get("avwapWeek") if isinstance(coin_avwaps, dict) else None,
                "avwapHigh": coin_avwaps.get("avwapHigh") if isinstance(coin_avwaps, dict) else None,
                "avwapLow": coin_avwaps.get("avwapLow") if isinstance(coin_avwaps, dict) else None,
                "highBars": coin_avwaps.get("highBars") if isinstance(coin_avwaps, dict) else None,
                "lowBars": coin_avwaps.get("lowBars") if isinstance(coin_avwaps, dict) else None,
                "weeklyCvd": coin_weekly_cvd,
            }
        elif final_ind:
            if not final_ind.get("lastWhaleMarker") and coin_whale_marker:
                final_ind["lastWhaleMarker"] = coin_whale_marker
            if coin_avwaps and not final_ind.get("avwaps"):
                final_ind["avwaps"] = coin_avwaps
                final_ind["avwapYear"] = coin_avwaps.get("avwapYear") if isinstance(coin_avwaps, dict) else None
                final_ind["avwapQuarter"] = coin_avwaps.get("avwapQuarter") if isinstance(coin_avwaps, dict) else None
                final_ind["avwapMonth"] = coin_avwaps.get("avwapMonth") if isinstance(coin_avwaps, dict) else None
                final_ind["avwapWeek"] = coin_avwaps.get("avwapWeek") if isinstance(coin_avwaps, dict) else None
                final_ind["avwapHigh"] = coin_avwaps.get("avwapHigh") if isinstance(coin_avwaps, dict) else None
                final_ind["avwapLow"] = coin_avwaps.get("avwapLow") if isinstance(coin_avwaps, dict) else None
                final_ind["highBars"] = coin_avwaps.get("highBars") if isinstance(coin_avwaps, dict) else None
                final_ind["lowBars"] = coin_avwaps.get("lowBars") if isinstance(coin_avwaps, dict) else None
            if coin_weekly_cvd and not final_ind.get("weeklyCvd"):
                final_ind["weeklyCvd"] = coin_weekly_cvd

        opp = classify_opportunity(
            coin=coin,
            change_24h=change_24h,
            current_px=current_px,
            mark_px=mark_px,
            day_ntl_vlm=day_ntl_vlm,
            oi=oi,
            funding=funding,
            ath=coin_ath,
            atl=coin_atl,
            liquidations=liqs,
            vwap=explicit_vwap,
            vwap_bands=explicit_bands,
            mispricing_deviation=misprice_dev,
            active_indicators=final_ind,
            cvd_value=coin_cvd,
            weekly_cvd=coin_weekly_cvd,
            flow_entry=coin_flow,
            whale_flow_entry=coin_whale_flow,
            news_items=coin_news,
            active_copilot_signal=coin_copilot_signal,
            active_jev_signal=coin_copilot_signal,
            monthly_vp=coin_monthly_vp,
            quarterly_vp=coin_quarterly_vp,
            liquidity_clusters=coin_clusters,
            now_ms=now,
        )

        prev_setup = _scanner_setup_history.get(upper_coin)
        established_candidate = _scanner_established_candidate.get(upper_coin)

        is_opp_candidate = (
            opp.get("setupDirection") in ("long", "short")
            and opp.get("archetype")
            and opp["archetype"] != Archetypes.WATCH
            and opp.get("score", 0) >= 45
            and not opp.get("isToxicHalted")
        )

        is_urgent_regime_shift = opp.get("archetype") in (
            Archetypes.VP_VAH_BREAK, Archetypes.VP_VAL_BREAK,
            Archetypes.BREAKOUT_LONG, Archetypes.BREAKDOWN_SHORT,
            Archetypes.CLIMAX_TOP, Archetypes.CLIMAX_BOTTOM,
            Archetypes.LIQ_FLUSH, Archetypes.TOP_BREAKDOWN,
            Archetypes.LIQ_SWEEP_REV, Archetypes.SHORT_SQUEEZE,
            Archetypes.LONG_SQUEEZE
        )

        held_candidate = None

        if opp.get("isToxicHalted"):
            _scanner_established_candidate.pop(upper_coin, None)
        elif established_candidate and now >= established_candidate.get("lastConfirmedAt", 0) and (now - established_candidate.get("lastConfirmedAt", 0) < 45_000):
            est_px = established_candidate.get("currentPx", 0.0) or 0.0
            price_delta_pct = abs((current_px - est_px) / est_px) * 100.0 if est_px > 0 else 0.0
            is_within_zone = price_delta_pct < 3.5

            est_inv = float(established_candidate.get("invalidationPrice") or 0.0)
            est_sr = float(established_candidate.get("supportResistanceLevel") or 0.0)

            is_long_breached = established_candidate.get("setupDirection") == "long" and (
                (est_inv > 0 and current_px < est_inv * 0.995)
                or (est_sr > 0 and current_px < est_sr * 0.995)
            )
            is_short_breached = established_candidate.get("setupDirection") == "short" and (
                (est_inv > 0 and current_px > est_inv * 1.005)
                or (est_sr > 0 and current_px > est_sr * 1.005)
            )
            is_decisively_breached = is_long_breached or is_short_breached

            is_opp_contested = bool(
                opp.get("hasCopilotFriction")
                or (isinstance(opp.get("setupEvidence", {}).get("conflicts"), list) and len(opp["setupEvidence"]["conflicts"]) > 0)
                or opp.get("signalStage") == SignalStages.NEUTRAL_WATCH
                or opp.get("archetype") == Archetypes.WATCH
            )
            is_opposing_direction = bool(
                is_opp_candidate
                and not is_opp_contested
                and opp.get("setupDirection") in ("long", "short")
                and opp.get("setupDirection") != established_candidate.get("setupDirection")
            )
            is_terminating_regime_shift = is_opposing_direction or (is_urgent_regime_shift and (
                opp.get("archetype") in (Archetypes.CLIMAX_TOP, Archetypes.CLIMAX_BOTTOM, Archetypes.LIQ_FLUSH, Archetypes.TOP_BREAKDOWN)
            ))

            if is_decisively_breached or is_opposing_direction or is_terminating_regime_shift or not is_within_zone:
                _scanner_established_candidate.pop(upper_coin, None)
            elif opp.get("archetype") == established_candidate.get("archetype") and opp.get("setupDirection") == established_candidate.get("setupDirection"):
                _scanner_established_candidate[upper_coin] = {
                    **opp,
                    "currentPx": current_px,
                    "establishedAt": established_candidate.get("establishedAt", now),
                    "lastConfirmedAt": now,
                }
            elif is_opp_candidate and opp.get("setupDirection") == established_candidate.get("setupDirection"):
                challenger_is_decisive = not is_opp_contested and (opp.get("score", 0) - established_candidate.get("score", 0)) >= 8
                if challenger_is_decisive:
                    _scanner_established_candidate[upper_coin] = {
                        **opp,
                        "currentPx": current_px,
                        "establishedAt": established_candidate.get("establishedAt", now),
                        "lastConfirmedAt": now,
                    }
                else:
                    held_candidate = established_candidate
                    established_candidate["lastConfirmedAt"] = now
            else:
                held_candidate = established_candidate

        if held_candidate:
            opp["archetype"] = held_candidate["archetype"]
            opp["setupDirection"] = held_candidate["setupDirection"]
            if not opp.get("hasCopilotFriction") and not opp.get("isToxicHalted"):
                opp["triggerTag"] = held_candidate.get("triggerTag", "")
                opp["tacticalGuidance"] = held_candidate.get("tacticalGuidance", "")
            if held_candidate.get("signalStage"):
                opp["signalStage"] = held_candidate["signalStage"]
            if held_candidate.get("signalStageLabel"):
                opp["signalStageLabel"] = held_candidate["signalStageLabel"]
            if held_candidate.get("signalStageReason"):
                opp["signalStageReason"] = held_candidate["signalStageReason"]
            if held_candidate.get("invalidationPrice") is not None:
                opp["invalidationPrice"] = held_candidate["invalidationPrice"]
            if held_candidate.get("supportResistanceLevel") is not None:
                opp["supportResistanceLevel"] = held_candidate["supportResistanceLevel"]
            if held_candidate.get("targetPrice") is not None:
                opp["targetPrice"] = held_candidate["targetPrice"]
            if held_candidate.get("targetPrice2R") is not None:
                opp["targetPrice2R"] = held_candidate["targetPrice2R"]
            if held_candidate.get("targetPrice3R") is not None:
                opp["targetPrice3R"] = held_candidate["targetPrice3R"]
            if held_candidate.get("riskRewardRatio") is not None:
                opp["riskRewardRatio"] = held_candidate["riskRewardRatio"]
            if held_candidate.get("executionProfile"):
                opp["executionProfile"] = dict(held_candidate["executionProfile"])
            if held_candidate.get("tacticalPlay"):
                opp["tacticalPlay"] = held_candidate["tacticalPlay"]
            if held_candidate.get("setupEvidence"):
                opp["setupEvidence"].update(held_candidate["setupEvidence"])
                opp["setupEvidence"]["presentation"] = "candidate"
                opp["setupEvidence"]["confirmation"] = held_candidate["setupEvidence"].get("confirmation", "candidate")
            if opp.get("score", 0) < held_candidate.get("score", 0) - 10 and not opp.get("hasCopilotFriction"):
                opp["score"] = round(0.6 * held_candidate.get("score", 0) + 0.4 * opp.get("score", 0))
                opp["intensityScore"] = max(0, min(10, round(opp["score"] / 10)))
                opp["intensity"] = opp["intensityScore"]
                opp["letterGrade"] = compute_letter_grade(opp["score"])
        elif is_opp_candidate and not opp.get("isToxicHalted"):
            _scanner_established_candidate[upper_coin] = {
                "archetype": opp["archetype"],
                "setupDirection": opp["setupDirection"],
                "score": opp["score"],
                "currentPx": current_px,
                "supportResistanceLevel": opp.get("supportResistanceLevel"),
                "invalidationPrice": opp.get("invalidationPrice"),
                "targetPrice": opp.get("targetPrice"),
                "targetPrice2R": opp.get("targetPrice2R"),
                "targetPrice3R": opp.get("targetPrice3R"),
                "riskRewardRatio": opp.get("riskRewardRatio"),
                "signalStage": opp.get("signalStage"),
                "signalStageLabel": opp.get("signalStageLabel"),
                "signalStageReason": opp.get("signalStageReason"),
                "triggerTag": opp.get("triggerTag"),
                "tacticalGuidance": opp.get("tacticalGuidance"),
                "setupEvidence": dict(opp.get("setupEvidence", {})),
                "executionProfile": dict(opp["executionProfile"]) if opp.get("executionProfile") else None,
                "tacticalPlay": opp.get("tacticalPlay"),
                "establishedAt": now,
                "lastConfirmedAt": now,
            }

        if prev_setup and prev_setup.get("smoothedScore") is not None and now > prev_setup.get("evaluatedAt", 0) and now - prev_setup.get("evaluatedAt", 0) < 60_000:
            score_diff = abs(opp["score"] - prev_setup["smoothedScore"])
            alpha = 0.75 if (is_urgent_regime_shift or score_diff >= 12) else 0.25
            opp["score"] = round(alpha * opp["score"] + (1.0 - alpha) * prev_setup["smoothedScore"])
            opp["intensityScore"] = max(0, min(10, round(opp["score"] / 10)))
            opp["intensity"] = opp["intensityScore"]
            opp["letterGrade"] = compute_letter_grade(opp["score"])

        _scanner_setup_history[upper_coin] = {
            "archetype": opp["archetype"],
            "setupDirection": opp["setupDirection"],
            "currentPx": current_px,
            "score": opp["score"],
            "smoothedScore": opp["score"],
            "triggerTag": opp["triggerTag"],
            "tacticalGuidance": opp["tacticalGuidance"],
            "setupEvidence": dict(opp["setupEvidence"]),
            "signalStage": opp.get("signalStage"),
            "signalStageLabel": opp.get("signalStageLabel"),
            "signalStageReason": opp.get("signalStageReason"),
            "invalidationPrice": opp.get("invalidationPrice"),
            "supportResistanceLevel": opp.get("supportResistanceLevel"),
            "executionProfile": dict(opp["executionProfile"]) if opp.get("executionProfile") else None,
            "tacticalPlay": opp.get("tacticalPlay"),
            "evaluatedAt": now,
        }

        if opp["score"] >= min_score:
            results.append(opp)

    results.sort(key=lambda x: (-x["score"], -x["dayNtlVlm"], str(x["coin"])))
    return results
