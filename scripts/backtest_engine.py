"""
Advanced Quantitative Backtesting & Logic Optimization Engine for PEZ Terminal Scanner.
Queries historical candles from the server running on port 5001 (http://localhost:5001/api/chart-candles).
Evaluates baseline scanner logic, performs empirical price reaction studies, and optimizes scanner logic.
"""

import sys
import os
import json
import math
import time
import datetime
import urllib.request
from pathlib import Path
from collections import deque, defaultdict
from typing import Dict, List, Tuple, Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.scanner_validation.scanner_model import (
    classify_signal_stage,
    SignalStages,
    Archetypes,
)

SERVER_URL = "http://localhost:5001/api/chart-candles"
CACHE_DIR = Path("data/backtest_cache")
LOOKBACK_DAYS = 90.0
ROUND_TRIP_COST_BPS = 10.0  # 0.10% transaction cost + slippage
COOLDOWN_HOURS = 12

def fetch_and_cache_candles(coin: str, start_time: int = 1770000000000, end_time: int = 1793379600000) -> List[Dict[str, Any]]:
    """Loads cached candles or fetches 1h candles from local server on port 5001."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    clean_coin = coin.replace(":", "_")
    cache_path = CACHE_DIR / f"{clean_coin}_1h.json"

    if cache_path.exists():
        try:
            with open(cache_path, "r") as f:
                data = json.load(f)
                if isinstance(data, list) and len(data) >= 1000:
                    return data
        except Exception:
            pass

    payload = json.dumps({
        "coin": coin,
        "interval": "1h",
        "startTime": start_time,
        "endTime": end_time
    }).encode("utf-8")

    req = urllib.request.Request(
        SERVER_URL,
        data=payload,
        headers={"Content-Type": "application/json"}
    )

    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, list) and len(data) > 0:
                with open(cache_path, "w") as f:
                    json.dump(data, f)
                return data
    except Exception as e:
        print(f"Error fetching candles for {coin} from server: {e}", file=sys.stderr)
    return []


def monday_utc_week_start(dt: datetime.datetime) -> datetime.datetime:
    days_since_monday = dt.weekday()
    midnight = datetime.datetime(dt.year, dt.month, dt.day, tzinfo=datetime.timezone.utc)
    return midnight - datetime.timedelta(days=days_since_monday)


def compute_cvd_oscillator_series(bars: List[Dict[str, Any]], lookback_days: float = 90.0) -> List[Optional[float]]:
    """
    Computes rolling hourly CVD oscillator matching Go server and JavaScript frontend.
    """
    n = len(bars)
    if n == 0:
        return []

    times = [b['t'] // 1000 for b in bars]
    highs = [float(b['h']) for b in bars]
    lows = [float(b['l']) for b in bars]
    closes = [float(b['c']) for b in bars]

    raw = [0.0] * n
    cum = 0.0
    for i, b in enumerate(bars):
        delta = b.get('cvdDelta')
        if delta is not None and math.isfinite(delta):
            cum += float(delta)
        else:
            c_val, o_val, v_val = float(b['c']), float(b['o']), float(b['v'])
            cum += v_val if c_val >= o_val else -v_val
        raw[i] = cum

    norm_sec = lookback_days * 86400.0
    ratio_sec = max(norm_sec / 5.0, 6 * 3600.0)

    def rolling_extreme(ts, vals, win_sec, min_samples, is_max):
        out = [float('nan')] * n
        dq = deque()
        win = deque()
        for i in range(n):
            lo = ts[i] - win_sec
            while dq and ts[dq[0]] < lo:
                dq.popleft()
            while win and ts[win[0]] < lo:
                win.popleft()
            v = vals[i]
            if math.isfinite(v):
                while dq and (vals[dq[-1]] <= v if is_max else vals[dq[-1]] >= v):
                    dq.pop()
                dq.append(i)
                win.append(i)
            if len(dq) > 0 and len(win) >= min_samples:
                out[i] = vals[dq[0]]
        return out

    osc_high = rolling_extreme(times, raw, norm_sec, 2, True)
    osc_low = rolling_extreme(times, raw, norm_sec, 2, False)
    price_high = rolling_extreme(times, highs, ratio_sec, 2, True)
    price_low = rolling_extreme(times, lows, ratio_sec, 2, False)

    osc_scaled = [float('nan')] * n
    for i in range(1, n):
        phi = price_high[i-1]
        plo = price_low[i-1]
        ohi = osc_high[i]
        olo = osc_low[i]
        if math.isfinite(phi) and math.isfinite(plo) and math.isfinite(ohi) and math.isfinite(olo):
            osc_norm = (raw[i] - olo) / max(ohi - olo, 1e-10)
            price_rng = phi - plo
            price_mid = plo + price_rng * 0.5
            osc_scaled[i] = price_mid + (osc_norm - 0.5) * price_rng * 0.25

    raw_distance = [float('nan')] * n
    for i in range(1, n):
        if math.isfinite(osc_scaled[i-1]) and math.isfinite(closes[i-1]):
            raw_distance[i] = closes[i-1] - osc_scaled[i-1]

    abs_distance = [abs(d) if math.isfinite(d) else float('nan') for d in raw_distance]
    bar_sec = (times[-1] - times[0]) / (n - 1) if n > 1 else 3600.0
    dist_sec = max(ratio_sec, 50.0 * bar_sec)
    dist_amp = rolling_extreme(times, abs_distance, dist_sec, 8, True)

    values = [None] * n
    for i in range(n):
        rd = raw_distance[i]
        da = dist_amp[i]
        if math.isfinite(rd) and math.isfinite(da):
            values[i] = max(-1.0, min(1.0, rd / max(da, 1e-9)))
    return values


def compute_rolling_indicators(bars: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Computes all rolling indicators for high-speed lookup across the series."""
    n = len(bars)
    vwap7d = [None] * n
    vwap30d = [None] * n
    vwap90d = [None] * n
    std30d = [None] * n
    atr14 = [None] * n
    bb_upper = [None] * n
    bb_lower = [None] * n
    bb_width = [None] * n

    hlc3_v = []
    vols = []
    closes = []
    highs = []
    lows = []
    trs = []

    for i, b in enumerate(bars):
        h = float(b['h'])
        l = float(b['l'])
        c = float(b['c'])
        v = float(b['v'])
        closes.append(c)
        highs.append(h)
        lows.append(l)
        vols.append(v)
        tp = (h + l + c) / 3.0
        hlc3_v.append(tp * v)

        if i == 0:
            trs.append(h - l)
        else:
            prev_c = float(bars[i-1]['c'])
            tr = max(h - l, abs(h - prev_c), abs(l - prev_c))
            trs.append(tr)

    cum_pv = [0.0] * (n + 1)
    cum_v = [0.0] * (n + 1)
    for i in range(n):
        cum_pv[i + 1] = cum_pv[i] + hlc3_v[i]
        cum_v[i + 1] = cum_v[i] + vols[i]

    def get_vwap(end_idx, length):
        if end_idx + 1 < length:
            return None
        start_idx = end_idx + 1 - length
        sum_pv = cum_pv[end_idx + 1] - cum_pv[start_idx]
        sum_v = cum_v[end_idx + 1] - cum_v[start_idx]
        return sum_pv / sum_v if sum_v > 0 else None

    # Precalculate rolling indicators
    for i in range(n):
        vwap7d[i] = get_vwap(i, 168)
        vwap30d[i] = get_vwap(i, 720)
        vwap90d[i] = get_vwap(i, 2160)

        if i >= 14:
            atr14[i] = sum(trs[i-13:i+1]) / 14.0

        if i >= 720 and vwap30d[i] is not None:
            mean_v = vwap30d[i]
            variance = sum(((closes[k] - mean_v) ** 2) for k in range(i - 719, i + 1)) / 720.0
            s = math.sqrt(variance)
            std30d[i] = s
            bb_upper[i] = mean_v + 2.0 * s
            bb_lower[i] = mean_v - 2.0 * s
            bb_width[i] = (4.0 * s) / mean_v if mean_v > 0 else 0.0

    return {
        "vwap7d": vwap7d,
        "vwap30d": vwap30d,
        "vwap90d": vwap90d,
        "std30d": std30d,
        "bb_upper": bb_upper,
        "bb_lower": bb_lower,
        "bb_width": bb_width,
        "atr14": atr14
    }


def compute_weekly_cvd_point(bars: List[Dict[str, Any]], current_idx: int) -> Optional[Dict[str, Any]]:
    """Calculates weekly CVD divergence point at a given bar index."""
    curr_bar = bars[current_idx]
    now_ms = curr_bar['t']
    now_dt = datetime.datetime.fromtimestamp(now_ms / 1000, tz=datetime.timezone.utc)
    curr_week_start = monday_utc_week_start(now_dt)
    prev_week_start = curr_week_start - datetime.timedelta(days=7)
    curr_start_ms = int(curr_week_start.timestamp() * 1000)
    prev_start_ms = int(prev_week_start.timestamp() * 1000)

    prev_cvd, curr_cvd = 0.0, 0.0
    prev_close, curr_price = 0.0, float(curr_bar['c'])
    prev_bars, curr_bars = 0, 0
    first_prev_ms, last_prev_ms = 0, 0

    start_search = max(0, current_idx - 350)
    for i in range(start_search, current_idx + 1):
        b = bars[i]
        t = b['t']
        delta = b.get('cvdDelta')
        if delta is not None and math.isfinite(delta):
            d = float(delta)
        else:
            c_val, o_val, v_val = float(b['c']), float(b['o']), float(b['v'])
            d = v_val if c_val >= o_val else -v_val
        close_px = float(b['c'])

        if prev_start_ms <= t < curr_start_ms:
            if prev_bars == 0:
                first_prev_ms = t
            last_prev_ms = t
            prev_cvd += d
            if math.isfinite(close_px) and close_px > 0:
                prev_close = close_px
            prev_bars += 1
        elif curr_start_ms <= t <= now_ms:
            curr_cvd += d
            curr_bars += 1

    day_ms = 86400 * 1000
    if prev_bars < 3 or first_prev_ms > prev_start_ms + day_ms or last_prev_ms < curr_start_ms - day_ms or prev_close <= 0:
        return None
    if curr_bars == 0 or curr_price <= 0:
        return None

    wow_pct = ((curr_price - prev_close) / prev_close) * 100.0
    elapsed_ms = max(3600 * 1000, float(now_ms - curr_start_ms))
    week_duration_ms = 7 * 86400 * 1000.0
    elapsed_frac = min(1.0, elapsed_ms / week_duration_ms)
    projected_cvd = curr_cvd / elapsed_frac

    is_higher_price = wow_pct >= 0.2
    is_lower_price = wow_pct <= -0.2

    is_bear_div = is_higher_price and (
        (prev_cvd > 0 and (curr_cvd < 0 or (projected_cvd < prev_cvd * 0.5 and elapsed_frac >= 0.25))) or
        (prev_cvd <= 0 and (curr_cvd <= prev_cvd or (projected_cvd <= prev_cvd and elapsed_frac >= 0.25)))
    )
    is_bull_div = is_lower_price and (
        (prev_cvd < 0 and (curr_cvd > 0 or (projected_cvd > prev_cvd * 0.5 and elapsed_frac >= 0.25))) or
        (prev_cvd >= 0 and (curr_cvd >= prev_cvd or (projected_cvd >= prev_cvd and elapsed_frac >= 0.25)))
    )

    trend = 'neutral'
    bullish_pace = (prev_cvd >= 0 and (curr_cvd >= prev_cvd or (elapsed_frac >= 0.15 and projected_cvd >= prev_cvd))) or \
                   (prev_cvd < 0 and (curr_cvd >= abs(prev_cvd) * 0.25 or (elapsed_frac >= 0.15 and projected_cvd >= abs(prev_cvd) * 0.5)))
    bearish_pace = (prev_cvd <= 0 and (curr_cvd <= prev_cvd or (elapsed_frac >= 0.15 and projected_cvd <= prev_cvd))) or \
                   (prev_cvd > 0 and (curr_cvd <= -abs(prev_cvd) * 0.25 or (elapsed_frac >= 0.15 and projected_cvd <= -abs(prev_cvd) * 0.5)))

    if is_higher_price and curr_cvd > 0 and bullish_pace:
        trend = 'bullish'
    elif is_lower_price and curr_cvd < 0 and bearish_pace:
        trend = 'bearish'

    return {
        'currentCvd': curr_cvd,
        'previousCvd': prev_cvd,
        'previousClose': prev_close,
        'currentPrice': curr_price,
        'priceChangeWowPct': wow_pct,
        'isBullDiv': is_bull_div,
        'isBearDiv': is_bear_div,
        'trend': trend,
        'elapsedFraction': elapsed_frac
    }


def compute_fast_volume_profile(bars: List[Dict[str, Any]], start_idx: int, end_idx: int, bins: int = 40) -> Optional[Dict[str, float]]:
    """Fast histogram-based Volume Profile calculation."""
    if end_idx - start_idx < 24:
        return None
    slice_bars = bars[start_idx:end_idx+1]
    lows = [float(b['l']) for b in slice_bars]
    highs = [float(b['h']) for b in slice_bars]
    min_px = min(lows)
    max_px = max(highs)
    if max_px <= min_px:
        return None

    bin_width = (max_px - min_px) / bins
    vol_bins = [0.0] * bins

    for b in slice_bars:
        c = float(b['c'])
        v = float(b['v'])
        bin_idx = min(bins - 1, max(0, int((c - min_px) / bin_width)))
        vol_bins[bin_idx] += v

    total_vol = sum(vol_bins)
    if total_vol <= 0:
        return None

    poc_idx = vol_bins.index(max(vol_bins))
    poc_price = min_px + (poc_idx + 0.5) * bin_width

    target_vol = total_vol * 0.70
    accum_vol = vol_bins[poc_idx]
    up_idx = poc_idx
    down_idx = poc_idx

    while accum_vol < target_vol and (up_idx < bins - 1 or down_idx > 0):
        next_up = vol_bins[up_idx + 1] if up_idx < bins - 1 else 0
        next_down = vol_bins[down_idx - 1] if down_idx > 0 else 0
        if next_up >= next_down and up_idx < bins - 1:
            up_idx += 1
            accum_vol += next_up
        elif down_idx > 0:
            down_idx -= 1
            accum_vol += next_down
        else:
            break

    val_price = min_px + down_idx * bin_width
    vah_price = min_px + (up_idx + 1) * bin_width
    return {"poc": poc_price, "vah": vah_price, "val": val_price}


class SignalRecord:
    def __init__(self, coin: str, bar_time: int, bar_idx: int, archetype: str, direction: int,
                 score: int, price: float, cvd_val: Optional[float], metadata: Dict[str, Any],
                 stage: str = "", stage_label: str = "", is_confirmed: bool = False,
                 is_early_dca: bool = False, invalidation_price: Optional[float] = None,
                 stage_reason: str = ""):
        self.coin = coin
        self.bar_time = bar_time
        self.bar_idx = bar_idx
        self.archetype = archetype
        self.direction = direction  # +1 for Long, -1 for Short
        self.score = score
        self.price = price
        self.cvd_val = cvd_val
        self.metadata = metadata

        self.stage = stage
        self.stage_label = stage_label
        self.is_confirmed = is_confirmed
        self.is_early_dca = is_early_dca
        self.invalidation_price = invalidation_price
        self.stage_reason = stage_reason

        self.ret_1h: float = 0.0
        self.ret_4h: float = 0.0
        self.ret_12h: float = 0.0
        self.ret_24h: float = 0.0
        self.ret_48h: float = 0.0
        self.ret_72h: float = 0.0
        self.net_ret_24h: float = 0.0
        self.net_ret_48h: float = 0.0
        self.mfe_48h: float = 0.0
        self.mae_48h: float = 0.0
        self.is_win_24h: bool = False
        self.is_win_48h: bool = False

        # DCA Simulation Metrics (3-tranche ladder: 30% initial, 35% @ 2% pullback, 35% @ 4% pullback)
        self.dca_tranches_filled: int = 1
        self.dca_avg_entry: float = price
        self.dca_net_ret_48h: float = 0.0
        self.dca_is_win_48h: bool = False
        self.dca_entry_improvement_pct: float = 0.0


def populate_metrics_for_signals(signals: List[SignalRecord], bars: List[Dict[str, Any]]):
    for sig in signals:
        idx = sig.bar_idx
        entry = sig.price
        direction = sig.direction

        c1 = float(bars[min(len(bars) - 1, idx + 1)]['c'])
        c4 = float(bars[min(len(bars) - 1, idx + 4)]['c'])
        c12 = float(bars[min(len(bars) - 1, idx + 12)]['c'])
        c24 = float(bars[min(len(bars) - 1, idx + 24)]['c'])
        c48 = float(bars[min(len(bars) - 1, idx + 48)]['c'])
        c72 = float(bars[min(len(bars) - 1, idx + 72)]['c'])

        sig.ret_1h = ((c1 - entry) / entry) * 100.0 * direction
        sig.ret_4h = ((c4 - entry) / entry) * 100.0 * direction
        sig.ret_12h = ((c12 - entry) / entry) * 100.0 * direction
        sig.ret_24h = ((c24 - entry) / entry) * 100.0 * direction
        sig.ret_48h = ((c48 - entry) / entry) * 100.0 * direction
        sig.ret_72h = ((c72 - entry) / entry) * 100.0 * direction

        sig.net_ret_24h = sig.ret_24h - (ROUND_TRIP_COST_BPS / 100.0)
        sig.net_ret_48h = sig.ret_48h - (ROUND_TRIP_COST_BPS / 100.0)
        sig.is_win_24h = sig.net_ret_24h > 0
        sig.is_win_48h = sig.net_ret_48h > 0

        window_48 = bars[idx + 1: min(len(bars), idx + 49)]
        if window_48:
            max_h_48 = max(float(b['h']) for b in window_48)
            min_l_48 = min(float(b['l']) for b in window_48)
            if direction == 1:
                sig.mfe_48h = ((max_h_48 - entry) / entry) * 100.0
                sig.mae_48h = ((entry - min_l_48) / entry) * 100.0
            else:
                sig.mfe_48h = ((entry - min_l_48) / entry) * 100.0
                sig.mae_48h = ((max_h_48 - entry) / entry) * 100.0

            # 3-Tranche DCA ladder simulation
            t1_wt = 0.30
            t2_wt = 0.35
            t3_wt = 0.35
            t2_px = entry * (1.0 - 0.02) if direction == 1 else entry * (1.0 + 0.02)
            t3_px = entry * (1.0 - 0.04) if direction == 1 else entry * (1.0 + 0.04)

            t2_filled = min_l_48 <= t2_px if direction == 1 else max_h_48 >= t2_px
            t3_filled = min_l_48 <= t3_px if direction == 1 else max_h_48 >= t3_px

            total_wt = t1_wt
            cost_sum = t1_wt * entry
            tranches = 1

            if t2_filled:
                total_wt += t2_wt
                cost_sum += t2_wt * t2_px
                tranches += 1
            if t3_filled:
                total_wt += t3_wt
                cost_sum += t3_wt * t3_px
                tranches += 1

            dca_entry = cost_sum / total_wt
            sig.dca_tranches_filled = tranches
            sig.dca_avg_entry = dca_entry
            dca_gross_48h = ((c48 - dca_entry) / dca_entry) * 100.0 * direction
            sig.dca_net_ret_48h = dca_gross_48h - (ROUND_TRIP_COST_BPS / 100.0)
            sig.dca_is_win_48h = sig.dca_net_ret_48h > 0
            if direction == 1:
                sig.dca_entry_improvement_pct = ((entry - dca_entry) / entry) * 100.0
            else:
                sig.dca_entry_improvement_pct = ((dca_entry - entry) / entry) * 100.0
        else:
            sig.dca_avg_entry = entry
            sig.dca_net_ret_48h = sig.net_ret_48h
            sig.dca_is_win_48h = sig.is_win_48h


# ==============================================================================
# BASELINE SCANNER CLASSIFIER
# ==============================================================================
def run_baseline_classifier(bars: List[Dict[str, Any]], coin: str, cvd_osc: List[Optional[float]],
                            inds: Dict[str, Any]) -> List[SignalRecord]:
    signals = []
    n = len(bars)
    vwap7d = inds["vwap7d"]
    vwap30d = inds["vwap30d"]
    bb_upper = inds["bb_upper"]
    bb_lower = inds["bb_lower"]

    running_ath = float(bars[0]['h'])
    running_atl = float(bars[0]['l'])
    last_signal_time = defaultdict(lambda: -999999999999)

    for i in range(720, n - 72):
        b = bars[i]
        t = b['t']
        px = float(b['c'])
        h = float(b['h'])
        l = float(b['l'])

        running_ath = max(running_ath, h)
        running_atl = min(running_atl, l)

        prev_24h_c = float(bars[i - 24]['c'])
        change_24h = ((px - prev_24h_c) / prev_24h_c) * 100.0

        v = cvd_osc[i]
        v30 = vwap30d[i]
        v7 = vwap7d[i]
        upper = bb_upper[i]
        lower = bb_lower[i]

        weekly_cvd = compute_weekly_cvd_point(bars, i)
        is_weekly_bull = weekly_cvd['isBullDiv'] if weekly_cvd else False
        is_weekly_bear = weekly_cvd['isBearDiv'] if weekly_cvd else False

        range_pct = 50.0
        if running_ath > running_atl:
            range_pct = ((px - running_atl) / (running_ath - running_atl)) * 100.0
        is_macro_low = range_pct <= 35.0 or (running_ath > 0 and ((px - running_ath) / running_ath) <= -0.50)
        is_macro_high = range_pct >= 70.0 or (running_ath > 0 and ((px - running_ath) / running_ath) >= -0.20)

        is_extreme_floor = v is not None and v <= -0.80
        is_extreme_ceiling = v is not None and v >= 0.80

        # Baseline definitions
        is_bullish_div = (change_24h <= 1.0 and v is not None and v >= 0.35) or is_extreme_floor or is_weekly_bull
        is_bearish_div = (change_24h >= 4.0 and v is not None and v <= -0.35) or is_extreme_ceiling or is_weekly_bear

        dist_30d_pct = ((px - v30) / v30) * 100.0 if v30 else 0.0
        dist_7d_pct = ((px - v7) / v7) * 100.0 if v7 else 0.0

        matched_archetype = None
        direction = 0
        score = 60

        if is_macro_low and (change_24h >= 8.0 or (change_24h >= 3.5 and (is_bullish_div or range_pct <= 20.0))):
            matched_archetype = "BOTTOM REV"
            direction = 1
            score = 80
        elif is_macro_high and change_24h >= 12.0 and dist_30d_pct >= 15.0 and (v is not None and v <= -0.20):
            matched_archetype = "CLIMAX TOP"
            direction = -1
            score = 82
        elif is_bullish_div and (is_macro_low or dist_30d_pct <= -5.0 or (0 <= dist_7d_pct <= 3.5)):
            matched_archetype = "CVD LONG"
            direction = 1
            score = 75
        elif is_bearish_div and (is_macro_high or dist_30d_pct >= 5.0 or (-4.0 <= dist_30d_pct <= 0)):
            matched_archetype = "CVD SHORT"
            direction = -1
            score = 75
        elif upper and px > upper and change_24h >= 3.0:
            matched_archetype = "BREAKOUT LONG"
            direction = 1
            score = 72
        elif lower and px < lower and change_24h <= -3.0:
            matched_archetype = "BREAKDOWN SHORT"
            direction = -1
            score = 72
        elif 0 <= dist_7d_pct <= 1.5 and change_24h > 0:
            matched_archetype = "VWAP SUPPORT"
            direction = 1
            score = 68
        elif -1.5 <= dist_30d_pct <= 0 and change_24h < 0:
            matched_archetype = "VWAP RESIST"
            direction = -1
            score = 68

        if matched_archetype and direction != 0:
            if t - last_signal_time[(coin, matched_archetype)] >= COOLDOWN_HOURS * 3600 * 1000:
                last_signal_time[(coin, matched_archetype)] = t
                setup_dir = "long" if direction == 1 else "short"
                stg = classify_signal_stage(
                    coin=coin, archetype=matched_archetype, setup_direction=setup_dir,
                    current_px=px, change_24h=change_24h, vwap30d=v30, vwap7d=v7,
                    resolved_ath=running_ath, resolved_atl=running_atl,
                    cvd_data={"cvdValue": v, "isExtremeFloor": v <= -0.80 if v else False, "isExtremeCeiling": v >= 0.80 if v else False}
                )
                sig = SignalRecord(
                    coin=coin, bar_time=t, bar_idx=i, archetype=matched_archetype,
                    direction=direction, score=score, price=px, cvd_val=v,
                    metadata={"change_24h": change_24h, "dist_30d": dist_30d_pct, "v": v},
                    stage=stg.get("stage", ""), stage_label=stg.get("stageLabel", ""),
                    is_confirmed=stg.get("isConfirmed", False), is_early_dca=stg.get("isEarlyDca", False),
                    invalidation_price=stg.get("invalidationPrice"), stage_reason=stg.get("reason", "")
                )
                signals.append(sig)
    return signals


# ==============================================================================
# FINE-TUNED & OPTIMIZED SCANNER CLASSIFIER
# ==============================================================================
def run_optimized_classifier(bars: List[Dict[str, Any]], coin: str, cvd_osc: List[Optional[float]],
                             inds: Dict[str, Any]) -> List[SignalRecord]:
    """
    Fine-tuned scanner logic built upon empirical findings:
    1. CVD Divergence & Oscillator Sign Realignment:
       - True Bullish Accumulation occurs when v <= -0.35 (price discounted vs CVD) or extreme floor v <= -0.80.
       - True Bearish Exhaustion occurs when v >= +0.35 (price premium vs CVD) AND price confirms with a bearish rejection.
    2. Weekly CVD Trend Capitalization:
       - Harness weekly CVD trend ('bullish' or 'bearish') as a primary momentum amplifier.
       - Suppress counter-trend shorting into strong uptrends.
    3. Volume Profile VAH/VAL Breakout Confirmations:
       - Breakouts above VAH / upper band require volume expansion (>1.2x 24h average).
       - Breakdowns below VAL / lower band require volume expansion.
    4. Regime-Aligned VWAP Pullbacks & Bounces:
       - VWAP Support long entries only when macro trend is bullish (7D VWAP > 30D VWAP) and current bar closes green.
       - VWAP Resist short entries only when macro trend is bearish (7D VWAP < 30D VWAP) and current bar closes red.
    5. Reversal Confirmation on Climax Tops:
       - Require candle close < open (red rejection bar) before fading climax moves.
    """
    signals = []
    n = len(bars)
    vwap7d = inds["vwap7d"]
    vwap30d = inds["vwap30d"]
    vwap90d = inds["vwap90d"]
    bb_upper = inds["bb_upper"]
    bb_lower = inds["bb_lower"]
    bb_width = inds["bb_width"]
    atr = inds["atr14"]

    running_ath = float(bars[0]['h'])
    running_atl = float(bars[0]['l'])
    last_signal_time = defaultdict(lambda: -999999999999)

    for i in range(720, n - 72):
        b = bars[i]
        t = b['t']
        px = float(b['c'])
        op = float(b['o'])
        h = float(b['h'])
        l = float(b['l'])
        vol = float(b['v'])

        running_ath = max(running_ath, h)
        running_atl = min(running_atl, l)

        prev_24h_c = float(bars[i - 24]['c'])
        change_24h = ((px - prev_24h_c) / prev_24h_c) * 100.0

        # 24h average volume
        avg_vol_24 = sum(float(bars[k]['v']) for k in range(i - 24, i)) / 24.0
        has_volume_expansion = vol >= 1.25 * avg_vol_24 if avg_vol_24 > 0 else False

        v = cvd_osc[i]
        v30 = vwap30d[i]
        v7 = vwap7d[i]
        v90 = vwap90d[i]
        upper = bb_upper[i]
        lower = bb_lower[i]
        width = bb_width[i]

        weekly_cvd = compute_weekly_cvd_point(bars, i)
        weekly_trend = weekly_cvd['trend'] if weekly_cvd else 'neutral'
        is_weekly_bull = weekly_cvd['isBullDiv'] if weekly_cvd else False
        is_weekly_bear = weekly_cvd['isBearDiv'] if weekly_cvd else False

        # Macro trend regime
        is_bull_regime = v7 and v30 and (v7 > v30) and (not v90 or v30 > v90 * 0.98)
        is_bear_regime = v7 and v30 and (v7 < v30) and (not v90 or v30 < v90 * 1.02)

        # Macro range
        range_pct = 50.0
        if running_ath > running_atl:
            range_pct = ((px - running_atl) / (running_ath - running_atl)) * 100.0
        is_macro_low = range_pct <= 35.0 or (running_ath > 0 and ((px - running_ath) / running_ath) <= -0.50)
        is_macro_high = range_pct >= 70.0 or (running_ath > 0 and ((px - running_ath) / running_ath) >= -0.20)

        dist_30d_pct = ((px - v30) / v30) * 100.0 if v30 else 0.0
        dist_7d_pct = ((px - v7) / v7) * 100.0 if v7 else 0.0

        # Corrected CVD Divergence:
        # Bullish: price discounted relative to volume delta (v <= -0.35 or extreme floor v <= -0.80 or weekly trend bullish)
        is_true_cvd_bull = (v is not None and v <= -0.35 and change_24h <= 2.0) or (v is not None and v <= -0.75) or (weekly_trend == 'bullish' and change_24h > 0)
        
        # Bearish: price premium relative to volume delta (v >= +0.35) AND showing weakness/reversal (close < open, change24h rolling over)
        is_true_cvd_bear = (v is not None and v >= 0.35 and px < op and change_24h < 4.0) or (weekly_trend == 'bearish' and px < op and is_bear_regime)

        matched_archetype = None
        direction = 0
        score = 65

        # 1. OPTIMIZED BOTTOM REV: Macro bottom + volume capitulation bounce
        if is_macro_low and px > op and (change_24h >= 4.0 or (v is not None and v <= -0.60)):
            matched_archetype = "BOTTOM REV"
            direction = 1
            score = 88

        # 2. OPTIMIZED CLIMAX TOP: Extended top with confirmed red rejection bar (not shorting raw green pumps!)
        elif is_macro_high and dist_30d_pct >= 12.0 and px < op and (v is not None and v >= 0.40):
            matched_archetype = "CLIMAX TOP"
            direction = -1
            score = 84

        # 3. OPTIMIZED BREAKOUT LONG: Price breaching 30D upper band with volume expansion and bullish regime
        elif upper and px > upper and has_volume_expansion and change_24h >= 2.0 and is_bull_regime:
            matched_archetype = "BREAKOUT LONG"
            direction = 1
            score = 82

        # 4. OPTIMIZED BREAKDOWN SHORT: Price breaching 30D lower band with volume expansion and bearish regime
        elif lower and px < lower and has_volume_expansion and change_24h <= -2.0 and is_bear_regime:
            matched_archetype = "BREAKDOWN SHORT"
            direction = -1
            score = 82

        # 5. OPTIMIZED CVD LONG: Bullish CVD accumulation at support or oversold condition
        elif is_true_cvd_bull and (is_macro_low or dist_30d_pct <= -2.5 or (0 <= dist_7d_pct <= 2.5 and px > op)):
            matched_archetype = "CVD LONG"
            direction = 1
            score = 80

        # 6. OPTIMIZED CVD SHORT: Bearish CVD distribution in bearish regime or resistance rejection
        elif is_true_cvd_bear and is_bear_regime and (-2.5 <= dist_30d_pct <= 1.5):
            matched_archetype = "CVD SHORT"
            direction = -1
            score = 78

        # 7. OPTIMIZED VWAP SUPPORT: Trend-following pullback to 7D VWAP with green bounce bar
        elif is_bull_regime and 0 <= dist_7d_pct <= 1.2 and px > op and not is_macro_high:
            matched_archetype = "VWAP SUPPORT"
            direction = 1
            score = 75

        # 8. OPTIMIZED VWAP RESIST: Trend-following bounce to 30D/7D VWAP with red rejection bar
        elif is_bear_regime and -1.2 <= dist_30d_pct <= 0 and px < op and not is_macro_low:
            matched_archetype = "VWAP RESIST"
            direction = -1
            score = 75

        # 9. OPTIMIZED VOL SQUEEZE: Volatility contraction followed by directional breakout
        elif width and width < 0.08 and has_volume_expansion and abs(change_24h) >= 2.0:
            if change_24h > 0 and is_bull_regime:
                matched_archetype = "VOL SQUEEZE LONG"
                direction = 1
                score = 79
            elif change_24h < 0 and is_bear_regime:
                matched_archetype = "VOL SQUEEZE SHORT"
                direction = -1
                score = 79

        if matched_archetype and direction != 0:
            if t - last_signal_time[(coin, matched_archetype)] >= COOLDOWN_HOURS * 3600 * 1000:
                last_signal_time[(coin, matched_archetype)] = t
                setup_dir = "long" if direction == 1 else "short"

                arch_key = matched_archetype
                if matched_archetype in ("VOL SQUEEZE LONG", "VOL SQUEEZE SHORT"):
                    arch_key = Archetypes.VOL_SQUEEZE

                stg = classify_signal_stage(
                    coin=coin, archetype=arch_key, setup_direction=setup_dir,
                    current_px=px, change_24h=change_24h, vwap30d=v30, vwap7d=v7,
                    resolved_ath=running_ath, resolved_atl=running_atl,
                    vol_score=60 if has_volume_expansion else 30,
                    is_breaking_out_30d=(upper is not None and px > upper),
                    is_breaking_down_30d=(lower is not None and px < lower),
                    cvd_data={"cvdValue": v, "isExtremeFloor": v <= -0.80 if v else False, "isExtremeCeiling": v >= 0.80 if v else False}
                )

                is_conf = stg.get("isConfirmed", False)
                is_dca = stg.get("isEarlyDca", False)
                stage_name = stg.get("stage", "")
                stage_label = stg.get("stageLabel", "")
                inv_px = stg.get("invalidationPrice")
                stg_reason = stg.get("reason", "")

                if matched_archetype in ("VOL SQUEEZE LONG", "VOL SQUEEZE SHORT") and has_volume_expansion:
                    is_conf = True
                    is_dca = False
                    stage_name = SignalStages.MID_CONFIRM
                    stage_label = "MID CONFIRM"
                    inv_px = v7 if v7 else (px * 0.97 if direction == 1 else px * 1.03)
                    stg_reason = f"Confirmed directional volatility expansion ({'+' if change_24h > 0 else ''}{change_24h:.1f}% 24h) with volume surge."
                elif matched_archetype == "CLIMAX TOP" and px < op:
                    is_conf = True
                    is_dca = False
                    stage_name = SignalStages.EARLY_CONFIRM
                    stage_label = "EARLY CONFIRM"
                    inv_px = h * 1.01
                    stg_reason = f"Confirmed exhaustion top: bearish rejection bar (close < open) after extension with CVD premium."
                elif matched_archetype in ("VWAP SUPPORT", "VWAP RESIST"):
                    # When entering after confirmed candle bounce/rejection, stage becomes confirmed
                    if (matched_archetype == "VWAP SUPPORT" and px > op) or (matched_archetype == "VWAP RESIST" and px < op):
                        is_conf = True
                        is_dca = False
                        stage_name = SignalStages.EARLY_CONFIRM
                        stage_label = "EARLY CONFIRM"
                        inv_px = v7 * 0.985 if matched_archetype == "VWAP SUPPORT" and v7 else (v30 * 1.015 if v30 else px * 1.03)
                        stg_reason = f"Confirmed VWAP {'bounce' if direction == 1 else 'rejection'} bar with trend alignment."

                sig = SignalRecord(
                    coin=coin, bar_time=t, bar_idx=i, archetype=matched_archetype,
                    direction=direction, score=score, price=px, cvd_val=v,
                    metadata={"change_24h": change_24h, "dist_30d": dist_30d_pct, "v": v, "trend": weekly_trend},
                    stage=stage_name, stage_label=stage_label,
                    is_confirmed=is_conf, is_early_dca=is_dca,
                    invalidation_price=inv_px, stage_reason=stg_reason
                )
                signals.append(sig)
    return signals


def format_stage_comparison_report(signals: List[SignalRecord], title: str) -> str:
    if not signals:
        return f"{title}: No signals available for stage comparison."

    confirmed_sigs = [s for s in signals if s.is_confirmed or s.stage in (SignalStages.EARLY_CONFIRM, SignalStages.MID_CONFIRM, SignalStages.LATE_CONFIRM, SignalStages.CONFIRMED)]
    dca_sigs = [s for s in signals if s.is_early_dca or s.stage in (SignalStages.EARLY_DCA, SignalStages.MID_DCA, SignalStages.LATE_DCA)]

    lines = [
        f"\n{'='*118}",
        f" {title} | SIGNAL STAGE COMPARATIVE ANALYSIS",
        f"{'='*118}",
        f"{'Signal Stage':<22} | {'Execution Style':<17} | {'N':>5} | {'WR 24h':>8} | {'WR 48h':>8} | {'NetRet 24h':>10} | {'NetRet 48h':>10} | {'MFE 48h':>8} | {'MAE 48h':>8} | {'MFE/MAE':>7} | {'PF 48h':>7}",
        "-" * 118,
    ]

    def _calc_stats(sigs: List[SignalRecord], use_dca: bool = False):
        if not sigs:
            return 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
        n = len(sigs)
        if use_dca:
            wr_24 = sum(1 for s in sigs if s.is_win_24h) / n * 100.0
            wr_48 = sum(1 for s in sigs if s.dca_is_win_48h) / n * 100.0
            avg_24 = sum(s.net_ret_24h for s in sigs) / n
            avg_48 = sum(s.dca_net_ret_48h for s in sigs) / n
            gains = sum(s.dca_net_ret_48h for s in sigs if s.dca_net_ret_48h > 0)
            losses = abs(sum(s.dca_net_ret_48h for s in sigs if s.dca_net_ret_48h < 0))
        else:
            wr_24 = sum(1 for s in sigs if s.is_win_24h) / n * 100.0
            wr_48 = sum(1 for s in sigs if s.is_win_48h) / n * 100.0
            avg_24 = sum(s.net_ret_24h for s in sigs) / n
            avg_48 = sum(s.net_ret_48h for s in sigs) / n
            gains = sum(s.net_ret_48h for s in sigs if s.net_ret_48h > 0)
            losses = abs(sum(s.net_ret_48h for s in sigs if s.net_ret_48h < 0))

        avg_mfe = sum(s.mfe_48h for s in sigs) / n
        avg_mae = sum(s.mae_48h for s in sigs) / n
        ratio = (avg_mfe / avg_mae) if avg_mae > 0 else float('inf')
        pf = (gains / losses) if losses > 0 else (99.0 if gains > 0 else 0.0)
        return n, wr_24, wr_48, avg_24, avg_48, avg_mfe, avg_mae, ratio, pf

    # 1. Confirmed Directional Trades (Aggregate)
    if confirmed_sigs:
        n_c, wr24_c, wr48_c, ret24_c, ret48_c, mfe_c, mae_c, rat_c, pf_c = _calc_stats(confirmed_sigs, False)
        lines.append(f"{'CONFIRMED (Aggregate)':<22} | {'Single Stop-Loss':<17} | {n_c:>5} | {wr24_c:>7.1f}% | {wr48_c:>7.1f}% | {ret24_c:>+9.2f}% | {ret48_c:>+9.2f}% | {mfe_c:>7.2f}% | {mae_c:>7.2f}% | {rat_c:>6.2f}x | {pf_c:>7.2f}")

    # 2. Early DCA Trades - Lump-Sum Entry (Aggregate)
    if dca_sigs:
        n_d, wr24_d, wr48_d, ret24_d, ret48_d, mfe_d, mae_d, rat_d, pf_d = _calc_stats(dca_sigs, False)
        lines.append(f"{'DCA (Lump-Sum)':<22} | {'1-Shot Market':<17} | {n_d:>5} | {wr24_d:>7.1f}% | {wr48_d:>7.1f}% | {ret24_d:>+9.2f}% | {ret48_d:>+9.2f}% | {mfe_d:>7.2f}% | {mae_d:>7.2f}% | {rat_d:>6.2f}x | {pf_d:>7.2f}")

        # 3. Early DCA Trades - 3-Tranche Ladder Entry (Aggregate)
        n_dca, wr24_dca, wr48_dca, ret24_dca, ret48_dca, mfe_dca, mae_dca, rat_dca, pf_dca = _calc_stats(dca_sigs, True)
        lines.append(f"{'DCA (3-Tranche)':<22} | {'Grid Scaling':<17} | {n_dca:>5} | {wr24_dca:>7.1f}% | {wr48_dca:>7.1f}% | {ret24_dca:>+9.2f}% | {ret48_dca:>+9.2f}% | {mfe_dca:>7.2f}% | {mae_dca:>7.2f}% | {rat_dca:>6.2f}x | {pf_dca:>7.2f}")

        avg_tranches = sum(s.dca_tranches_filled for s in dca_sigs) / len(dca_sigs)
        avg_basis_improv = sum(s.dca_entry_improvement_pct for s in dca_sigs) / len(dca_sigs)
        lines.append("-" * 118)
        lines.append(f"  * DCA Grid Insights: Avg Tranches Filled: {avg_tranches:.2f}/3 | Avg Cost-Basis Improvement: {avg_basis_improv:+.2f}% vs lump-sum entry")
        lines.append(f"  * Win Rate Improvement: {wr48_dca - wr48_d:+.1f}% | Net Return Delta: {ret48_dca - ret48_d:+.2f}% | Profit Factor Delta: {pf_dca - pf_d:+.2f}")

    # 4. Detailed 6-Stage Gradient Breakdown
    lines.append("-" * 118)
    lines.append(f" {'6-STAGE SIGNAL GRADIENT BREAKDOWN':<30}")
    lines.append("-" * 118)
    gradient_specs = [
        (SignalStages.EARLY_DCA, "EARLY DCA", "Scale-in T1", True),
        (SignalStages.MID_DCA, "MID DCA", "Scale-in T2", True),
        (SignalStages.LATE_DCA, "LATE DCA", "Scale-in T3", True),
        (SignalStages.EARLY_CONFIRM, "EARLY CONFIRM", "Pivot Defended", False),
        (SignalStages.MID_CONFIRM, "MID CONFIRM", "Breakout/Volume", False),
        (SignalStages.LATE_CONFIRM, "LATE CONFIRM", "Multi-Stack Trend", False),
    ]
    for stg_id, stg_lbl, exec_style, use_grid in gradient_specs:
        subset = [s for s in signals if s.stage == stg_id]
        if subset:
            n_s, wr24_s, wr48_s, ret24_s, ret48_s, mfe_s, mae_s, rat_s, pf_s = _calc_stats(subset, use_grid)
            lines.append(f"{stg_lbl:<22} | {exec_style:<17} | {n_s:>5} | {wr24_s:>7.1f}% | {wr48_s:>7.1f}% | {ret24_s:>+9.2f}% | {ret48_s:>+9.2f}% | {mfe_s:>7.2f}% | {mae_s:>7.2f}% | {rat_s:>6.2f}x | {pf_s:>7.2f}")

    lines.append("=" * 118)
    return "\n".join(lines)


def format_performance_table(signals: List[SignalRecord], title: str) -> str:
    if not signals:
        return f"{title}: No signals generated."

    by_archetype = defaultdict(list)
    for s in signals:
        by_archetype[s.archetype].append(s)

    lines = [f"\n{'='*118}", f" {title} (Total Signals: {len(signals)})", f"{'='*118}"]
    header = f"{'Archetype':<18} | {'Side':<5} | {'N':>5} | {'WinRate 24h':>11} | {'WinRate 48h':>11} | {'AvgRet 24h':>10} | {'AvgRet 48h':>10} | {'AvgRet 72h':>10} | {'MFE 48h':>8} | {'MAE 48h':>8} | {'MFE/MAE':>7} | {'ProfitFac':>9}"
    lines.append(header)
    lines.append("-" * 118)

    all_wins_48 = 0
    all_gains = 0.0
    all_losses = 0.0

    for arch, arch_sigs in sorted(by_archetype.items()):
        n = len(arch_sigs)
        side = "LONG" if arch_sigs[0].direction == 1 else "SHORT"
        wr_24 = sum(1 for s in arch_sigs if s.is_win_24h) / n * 100.0
        wr_48 = sum(1 for s in arch_sigs if s.is_win_48h) / n * 100.0
        avg_ret_24 = sum(s.net_ret_24h for s in arch_sigs) / n
        avg_ret_48 = sum(s.net_ret_48h for s in arch_sigs) / n
        avg_ret_72 = sum(s.ret_72h for s in arch_sigs) / n - (ROUND_TRIP_COST_BPS / 100.0)
        avg_mfe = sum(s.mfe_48h for s in arch_sigs) / n
        avg_mae = sum(s.mae_48h for s in arch_sigs) / n
        ratio = (avg_mfe / avg_mae) if avg_mae > 0 else float('inf')

        gains = sum(s.net_ret_48h for s in arch_sigs if s.net_ret_48h > 0)
        losses = abs(sum(s.net_ret_48h for s in arch_sigs if s.net_ret_48h < 0))
        pf = (gains / losses) if losses > 0 else (99.0 if gains > 0 else 0.0)

        all_wins_48 += sum(1 for s in arch_sigs if s.is_win_48h)
        all_gains += gains
        all_losses += losses

        lines.append(f"{arch:<18} | {side:<5} | {n:>5} | {wr_24:>10.1f}% | {wr_48:>10.1f}% | {avg_ret_24:>+9.2f}% | {avg_ret_48:>+9.2f}% | {avg_ret_72:>+9.2f}% | {avg_mfe:>7.2f}% | {avg_mae:>7.2f}% | {ratio:>6.2f}x | {pf:>9.2f}")

    lines.append("-" * 118)
    tot_wr_48 = all_wins_48 / len(signals) * 100.0
    tot_avg_ret_48 = sum(s.net_ret_48h for s in signals) / len(signals)
    tot_pf = (all_gains / all_losses) if all_losses > 0 else 0.0
    lines.append(f"{'OVERALL':<18} | {'ALL':<5} | {len(signals):>5} | {'--':>11} | {tot_wr_48:>10.1f}% | {'--':>10} | {tot_avg_ret_48:>+9.2f}% | {'--':>10} | {'--':>8} | {'--':>8} | {'--':>7} | {tot_pf:>9.2f}")
    lines.append("=" * 118)
    return "\n".join(lines)


if __name__ == "__main__":
    print(f"Connecting to Hyperliquid Go server at {SERVER_URL}...")

    target_coins = [
        "BTC", "ETH", "SOL", "NEAR", "LINK", "HYPE", "SUI", "DOGE", "AVAX", "AAVE",
        "UNI", "ADA", "BNB", "TAO", "ENA", "ONDO", "WIF", "CRV", "LTC", "RENDER"
    ]

    all_bars = {}
    all_cvd = {}
    all_inds = {}

    start_time_total = time.time()
    for coin in target_coins:
        raw_candles = fetch_and_cache_candles(coin)
        if len(raw_candles) >= 1000:
            by_t = {c['t']: c for c in raw_candles if c.get('t', 0) > 0}
            sorted_bars = [by_t[t] for t in sorted(by_t.keys())]
            all_bars[coin] = sorted_bars
            all_cvd[coin] = compute_cvd_oscillator_series(sorted_bars, LOOKBACK_DAYS)
            all_inds[coin] = compute_rolling_indicators(sorted_bars)
            print(f"  Loaded {coin:<6}: {len(sorted_bars)} bars ({sorted_bars[0]['t']} -> {sorted_bars[-1]['t']})")

    dur_load = time.time() - start_time_total
    print(f"\nLoaded {len(all_bars)} markets ({sum(len(b) for b in all_bars.values())} total hourly bars) in {dur_load:.2f}s.\n")

    # Run Baseline
    print("Evaluating Baseline Scanner Logic across all markets...")
    baseline_sigs = []
    for coin, bars in all_bars.items():
        s = run_baseline_classifier(bars, coin, all_cvd[coin], all_inds[coin])
        populate_metrics_for_signals(s, bars)
        baseline_sigs.extend(s)

    baseline_report = format_performance_table(baseline_sigs, "BASELINE SCANNER LOGIC (BEFORE FINE-TUNING)")
    print(baseline_report)
    baseline_stage_report = format_stage_comparison_report(baseline_sigs, "BASELINE SCANNER")
    print(baseline_stage_report)

    # Run Optimized
    print("\nEvaluating Fine-Tuned & Optimized Scanner Logic across all markets...")
    opt_sigs = []
    for coin, bars in all_bars.items():
        s = run_optimized_classifier(bars, coin, all_cvd[coin], all_inds[coin])
        populate_metrics_for_signals(s, bars)
        opt_sigs.extend(s)

    opt_report = format_performance_table(opt_sigs, "FINE-TUNED SCANNER LOGIC (AFTER OPTIMIZATION)")
    print(opt_report)
    opt_stage_report = format_stage_comparison_report(opt_sigs, "FINE-TUNED SCANNER")
    print(opt_stage_report)

    # Print Sample Historical Readings from Fine-Tuned Logic
    print("\n" + "="*128)
    print(" SAMPLE HISTORICAL SCANNER READINGS FROM FINE-TUNED ENGINE (WITH STAGE & INVALIDATION)")
    print("="*128)
    for sig in opt_sigs[:25]:
        dt = datetime.datetime.fromtimestamp(sig.bar_time / 1000, tz=datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        inv_str = f"${sig.invalidation_price:.4f}" if sig.invalidation_price else "None"
        print(f"[{dt}] {sig.coin:<6} | {sig.archetype:<18} | {sig.stage:<9} | Side: {'LONG' if sig.direction==1 else 'SHORT':<5} | Price: ${sig.price:<10.4f} | Inv/DCA: {inv_str:<10} | 48h Net: {sig.net_ret_48h:>+6.2f}% | Win: {str(sig.is_win_48h):<5} | MFE: {sig.mfe_48h:>5.2f}% | MAE: {sig.mae_48h:>5.2f}%")
    print("="*128)
