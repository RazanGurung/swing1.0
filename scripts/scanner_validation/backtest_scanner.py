"""Exploratory historical evaluation for the PEZ Terminal scanner.

Walks historical candles bar-by-bar across multiple crypto markets, evaluates the
scanner classification engine at each step, and computes forward returns (12h, 24h, 48h, 72h),
Maximum Favorable Excursion (MFE), Maximum Adverse Excursion (MAE), and Profit Factor.

This reduced candle-only model does not establish predictive validity for the
live multi-stream scanner.
"""

import argparse
import gzip
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import time
from typing import Dict, List, Optional, Any
import urllib.request

HERE = Path(__file__).resolve().parent
CACHE_DIR = HERE / "data"

from scanner_model import (
    Archetypes,
    classify_opportunity,
)

TEST_COINS = ["SUI", "ENA", "AERO", "SEI", "SOL", "BTC", "OP", "JUP", "NEAR", "AVAX"]
ROUND_TRIP_COST_BPS = 10.0
DEVELOPMENT_FRACTION = 0.8


def signal_direction(archetype: str, change_24h: float) -> int:
    """Returns +1 for long, -1 for short, and mean-reverts EXTENDED signals."""
    if archetype in {Archetypes.BOTTOM_REV, Archetypes.RECOVERY_RALLY, Archetypes.BREAKOUT_LONG, Archetypes.MOMENTUM_LONG}:
        return 1
    if archetype in {Archetypes.CLIMAX_TOP, Archetypes.TOP_BREAKDOWN, Archetypes.TOP_PULLBACK, Archetypes.BREAKDOWN_SHORT, Archetypes.MOMENTUM_SHORT}:
        return -1
    if archetype == Archetypes.EXTENDED:
        return -1 if change_24h > 0 else 1
    return 0


def directional_return(entry: float, exit_price: float, direction: int) -> float:
    if entry <= 0 or direction == 0:
        return 0.0
    return ((exit_price - entry) / entry) * 100.0 * direction


def net_directional_return(entry: float, exit_price: float, direction: int, cost_bps: float = ROUND_TRIP_COST_BPS) -> float:
    return directional_return(entry, exit_price, direction) - max(0.0, cost_bps) / 100.0


def fetch_or_load_candles(coin: str, days: int = 180) -> List[Dict[str, Any]]:
    """Loads cached candles or fetches 2h candles from Hyperliquid."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = CACHE_DIR / f"{coin}_2h.json"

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

    # Try local server on port 5001 first
    try:
        local_body = json.dumps({
            "coin": coin,
            "interval": "2h",
            "startTime": start_ms,
            "endTime": now_ms,
        }).encode("utf-8")
        local_req = urllib.request.Request(
            "http://localhost:5001/api/chart-candles",
            data=local_body,
            headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(local_req, timeout=5) as resp:
            candles = json.load(resp)
            if isinstance(candles, list) and len(candles) > 0:
                with open(cache_file, "w") as f:
                    json.dump(candles, f)
                return candles
    except Exception:
        pass

    body = json.dumps({
        "type": "candleSnapshot",
        "req": {
            "coin": coin,
            "interval": "2h",
            "startTime": start_ms,
            "endTime": now_ms,
        }
    }).encode("utf-8")

    req = urllib.request.Request(
        "https://api.hyperliquid.xyz/info",
        data=body,
        headers={"Content-Type": "application/json"}
    )

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            candles = json.load(resp)
            if isinstance(candles, list) and len(candles) > 0:
                with open(cache_file, "w") as f:
                    json.dump(candles, f)
                return candles
    except Exception as e:
        print(f"Warning: Failed to fetch candles for {coin}: {e}")

    return []


BAR_MS = 7_200_000
WARMUP_BARS = 360
FORWARD_BARS = 36


def validated_candles(coin, candles, as_of_ms):
    """Reject unusable 2h histories; never fill gaps or count an unfinished bar."""
    parsed = []
    previous = None
    for index, candle in enumerate(candles):
        try:
            timestamp = candle["t"]
            if isinstance(timestamp, bool) or not isinstance(timestamp, int) or timestamp <= 0:
                raise ValueError("open timestamp must be a positive integer in milliseconds")
            if previous is not None and timestamp - previous != BAR_MS:
                raise ValueError("history must contain ordered, unique, contiguous 2h candles")
            previous = timestamp
            values = {}
            for key in ("o", "h", "l", "c", "v"):
                if isinstance(candle[key], bool):
                    raise ValueError(f"invalid {key}")
                values[key] = float(candle[key])
            if not all(math.isfinite(value) for value in values.values()):
                raise ValueError("OHLCV must be finite")
            if min(values[key] for key in ("o", "h", "l", "c")) <= 0:
                raise ValueError("OHLC prices must be positive")
            if not values["l"] <= min(values["o"], values["c"]) <= max(values["o"], values["c"]) <= values["h"]:
                raise ValueError("invalid OHLC range")
            if values["v"] < 0:
                raise ValueError("volume must be nonnegative")
            if not math.isfinite(values["c"] * values["v"]):
                raise ValueError("candle notional must be finite")
            if "T" in candle and candle["T"] != timestamp + BAR_MS - 1:
                raise ValueError("close timestamp does not match the 2h interval")
            if timestamp + BAR_MS <= as_of_ms:
                parsed.append(dict(t=timestamp, **values))
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"{coin} candle {index}: {exc}") from exc
    return parsed


def run_backtest_for_coin(
    coin: str, candles: List[Dict[str, Any]], *,
    holdout_start_ms: Optional[int] = None, as_of_ms: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Evaluate closed bars causally, purging labels that cross the holdout cutoff.

    A shared explicit cutoff supports multi-market chronological validation.
    Entry is an idealized candle-close price; this is not an executable replay.
    """
    if as_of_ms is None:
        as_of_ms = int(time.time() * 1000)
    parsed = validated_candles(coin, candles, as_of_ms)
    if len(parsed) <= WARMUP_BARS + FORWARD_BARS:
        return []

    # Prefix sums make exact 360/84/12-bar windows constant-time per evaluation.
    pv_prefix, volume_prefix, notional_prefix = [0.0], [0.0], [0.0]
    for bar in parsed:
        typical_price = (bar["h"] + bar["l"] + bar["c"]) / 3.0
        pv_prefix.append(pv_prefix[-1] + typical_price * bar["v"])
        volume_prefix.append(volume_prefix[-1] + bar["v"])
        notional_prefix.append(notional_prefix[-1] + bar["c"] * bar["v"])
        if not all(math.isfinite(prefix[-1]) for prefix in (pv_prefix, volume_prefix, notional_prefix)):
            raise ValueError(f"{coin}: cumulative candle volume exceeds numeric range")

    def window_sum(prefix, end_index, bars):
        return prefix[end_index + 1] - prefix[end_index + 1 - bars]

    ath = max(bar["h"] for bar in parsed[:WARMUP_BARS])
    atl = min(bar["l"] for bar in parsed[:WARMUP_BARS])
    max_idx = len(parsed) - FORWARD_BARS
    eligible_start = parsed[WARMUP_BARS]["t"] + BAR_MS
    eligible_end = parsed[max_idx - 1]["t"] + BAR_MS
    if holdout_start_ms is None:
        holdout_start_ms = int(eligible_start + (eligible_end - eligible_start) * DEVELOPMENT_FRACTION)
    signals = []
    next_signal_index = WARMUP_BARS
    tracked_archetypes = {
        Archetypes.BOTTOM_REV, Archetypes.RECOVERY_RALLY, Archetypes.CLIMAX_TOP,
        Archetypes.TOP_BREAKDOWN, Archetypes.TOP_PULLBACK, Archetypes.BREAKOUT_LONG,
        Archetypes.BREAKDOWN_SHORT, Archetypes.MOMENTUM_SHORT,
        Archetypes.MOMENTUM_LONG, Archetypes.EXTENDED,
    }

    for i in range(WARMUP_BARS, max_idx):
        bar = parsed[i]
        ath, atl = max(ath, bar["h"]), min(atl, bar["l"])
        decision_time = bar["t"] + BAR_MS
        outcome_end = parsed[i + FORWARD_BARS]["t"] + BAR_MS
        # Development targets must be wholly before the first holdout decision.
        if decision_time < holdout_start_ms <= outcome_end or i < next_signal_index:
            continue
        px = bar["c"]
        px_24h_ago = parsed[i - 12]["c"]
        change_24h = (px / px_24h_ago - 1.0) * 100.0
        indicators = {}
        for name, bars in (("vwap30d", 360), ("vwap7d", 84)):
            volume = window_sum(volume_prefix, i, bars)
            indicators[name] = window_sum(pv_prefix, i, bars) / volume if volume > 0 else px
        vol_24h = window_sum(notional_prefix, i, 12)
        opp = classify_opportunity(coin=coin, change_24h=change_24h,
            current_px=px, mark_px=px, day_ntl_vlm=vol_24h, oi=vol_24h * 1.5,
            funding=0.005, ath=ath, atl=atl, active_indicators=indicators, now_ms=decision_time)
        archetype = opp["archetype"]
        direction = signal_direction(archetype, change_24h)
        if archetype not in tracked_archetypes or direction == 0:
            continue

        returns = {f"ret{hours}h": net_directional_return(px, parsed[i + hours // 2]["c"], direction)
                   for hours in (12, 24, 48, 72)}
        window_48h = parsed[i + 1:i + 25]
        high, low = max(b["h"] for b in window_48h), min(b["l"] for b in window_48h)
        signals.append({"coin": coin, "time": decision_time, "outcomeEndTime": outcome_end,
            "price": px, "change24h": change_24h, "score": opp["score"], "archetype": archetype,
            "split": "holdout" if decision_time >= holdout_start_ms else "development",
            "direction": "long" if direction > 0 else "short",
            "rangePercentile": opp["rangePercentile"], "distFromAthPct": opp["distFromAthPct"],
            "mfe48h": max(0.0, directional_return(px, high if direction > 0 else low, direction)),
            "mae48h": min(0.0, directional_return(px, low if direction > 0 else high, direction)), **returns})
        next_signal_index = i + 6  # Exactly 12h between accepted signals.
    return signals

def aggregate_performance(signals: List[Dict[str, Any]], split: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """Calculates quantitative risk/reward statistics grouped by archetype."""
    by_archetype: Dict[str, List[Dict[str, Any]]] = {}
    for s in signals:
        if split and s.get("split") != split:
            continue
        arch = s["archetype"]
        by_archetype.setdefault(arch, []).append(s)

    stats = {}
    for arch, items in by_archetype.items():
        n = len(items)
        if n == 0:
            continue

        ret_12h = [x["ret12h"] for x in items]
        ret_24h = [x["ret24h"] for x in items]
        ret_48h = [x["ret48h"] for x in items]
        ret_72h = [x["ret72h"] for x in items]
        mfes = [x["mfe48h"] for x in items]
        maes = [x["mae48h"] for x in items]

        # Win rate (positive forward return)
        win_rate_24h = (sum(1 for r in ret_24h if r > 0) / n) * 100.0
        win_rate_48h = (sum(1 for r in ret_48h if r > 0) / n) * 100.0

        # Mean returns
        avg_ret_12h = sum(ret_12h) / n
        avg_ret_24h = sum(ret_24h) / n
        avg_ret_48h = sum(ret_48h) / n
        avg_ret_72h = sum(ret_72h) / n

        avg_mfe = sum(mfes) / n
        avg_mae = sum(maes) / n

        # Profit Factor: Total gains / Total losses (48h horizon)
        total_gains = sum(r for r in ret_48h if r > 0)
        total_losses = abs(sum(r for r in ret_48h if r < 0))
        profit_factor = (total_gains / total_losses) if total_losses > 0 else (math.inf if total_gains > 0 else None)

        # Asymmetry Ratio: avg MFE / abs(avg MAE)
        asymmetry_ratio = (avg_mfe / abs(avg_mae)) if avg_mae != 0 else (math.inf if avg_mfe > 0 else None)

        worst_adverse_excursion = min(maes) if maes else 0.0

        stats[arch] = {
            "count": n,
            "winRate24h": win_rate_24h,
            "winRate48h": win_rate_48h,
            "avgRet12h": avg_ret_12h,
            "avgRet24h": avg_ret_24h,
            "avgRet48h": avg_ret_48h,
            "avgRet72h": avg_ret_72h,
            "avgMfe48h": avg_mfe,
            "avgMae48h": avg_mae,
            "asymmetryRatio": asymmetry_ratio,
            "profitFactor": profit_factor,
            "worstAdverseExcursion": worst_adverse_excursion,
        }

    return stats


SCORE_BANDS = ((0, 59), (60, 69), (70, 79), (80, 89), (90, 100))
SCORE_THRESHOLDS = (60, 65, 70, 75, 80, 85, 90)


def _return_summary(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    returns = [row["ret48h"] for row in rows]
    wins = sum(value > 0 for value in returns)
    gains = sum(value for value in returns if value > 0)
    losses = abs(sum(value for value in returns if value < 0))
    return {
        "count": len(rows),
        "winRate48h": 100.0 * wins / len(rows),
        "avgRet24h": sum(row["ret24h"] for row in rows) / len(rows),
        "avgRet48h": sum(returns) / len(rows),
        "profitFactor": gains / losses if losses else (math.inf if gains > 0 else None),
    }


def calibration_stats(signals: List[Dict[str, Any]], split: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """Summarizes outcomes by score band without selecting a preferred band."""
    result = {}
    for lower, upper in SCORE_BANDS:
        rows = [
            row for row in signals
            if lower <= row.get("score", -1) <= upper
            and (split is None or row.get("split") == split)
        ]
        if rows:
            result[f"{lower}-{upper}"] = _return_summary(rows)
    return result


def threshold_sweep(signals: List[Dict[str, Any]], split: Optional[str] = None) -> Dict[int, Dict[str, Any]]:
    """Reports candidate score cutoffs as diagnostics; does not choose one."""
    result = {}
    for threshold in SCORE_THRESHOLDS:
        rows = [
            row for row in signals
            if row.get("score", -1) >= threshold
            and (split is None or row.get("split") == split)
        ]
        if rows:
            result[threshold] = _return_summary(rows)
    return result


def format_ratio(value):
    if value is None:
        return "—"
    return "∞" if math.isinf(value) else f"{value:.2f}"


def generate_markdown_report(
    stats: Dict[str, Dict[str, Any]],
    total_signals: int,
    coins: List[str],
    holdout_stats: Optional[Dict[str, Dict[str, Any]]] = None,
    holdout_count: int = 0,
    all_signals: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """Formats exploratory performance and score calibration diagnostics."""
    md = [
        "# PEZ Market Opportunity Scanner: Exploratory Backtest Report",
        "",
        f"**Sample Universe:** {', '.join(coins)} ({len(coins)} available perpetual markets)",
        "**Historical Cadence:** 2h closed candles; coverage depends on supplied history",
        f"**Total Score-Qualified Signals (>=60):** {total_signals}",
        f"**Chronological Holdout Signals:** {holdout_count} (shared chronological cutoff in the command-line runner)",
        f"**Assumed Round-Trip Execution Cost:** {ROUND_TRIP_COST_BPS:.0f} bps per trade",
        "",
        "## Direction-Adjusted Performance by Archetype",
        "",
        "Returns are direction-adjusted net of the assumed round-trip cost: `BOTTOM REV`, `BREAKOUT LONG`, and `MOMENTUM LONG` are long; `CLIMAX TOP` and `TOP BREAKDOWN` are short; `EXTENDED` fades the 24h move. MFE/MAE are gross price excursions before costs.",
        "",
        "| Archetype | Side | Sample (N) | Win Rate (48h) | Avg Ret (24h) | Avg Ret (48h) | Avg Ret (72h) | Avg MFE (48h) | Avg MAE (48h) | Asymmetry (MFE/MAE) | Profit Factor | Worst MAE (48h) |",
        "|:---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|",
    ]

    # Desired display order
    order = [
        Archetypes.BOTTOM_REV,
        Archetypes.RECOVERY_RALLY,
        Archetypes.CLIMAX_TOP,
        Archetypes.TOP_BREAKDOWN,
        Archetypes.TOP_PULLBACK,
        Archetypes.BREAKOUT_LONG,
        Archetypes.BREAKDOWN_SHORT,
        Archetypes.MOMENTUM_LONG,
        Archetypes.MOMENTUM_SHORT,
        Archetypes.EXTENDED,
    ]

    for arch in order:
        if arch not in stats:
            continue
        s = stats[arch]
        side = "fade" if arch == Archetypes.EXTENDED else ("short" if arch in {Archetypes.CLIMAX_TOP, Archetypes.TOP_BREAKDOWN, Archetypes.TOP_PULLBACK, Archetypes.BREAKDOWN_SHORT, Archetypes.MOMENTUM_SHORT} else "long")
        sign_ret_24 = "+" if s["avgRet24h"] >= 0 else ""
        sign_ret_48 = "+" if s["avgRet48h"] >= 0 else ""
        sign_ret_72 = "+" if s["avgRet72h"] >= 0 else ""
        sign_mfe = "+" if s["avgMfe48h"] >= 0 else ""

        row = (
            f"| **`{arch}`** | {side} | {s['count']} | "
            f"{s['winRate48h']:.1f}% | "
            f"{sign_ret_24}{s['avgRet24h']:.2f}% | "
            f"{sign_ret_48}{s['avgRet48h']:.2f}% | "
            f"{sign_ret_72}{s['avgRet72h']:.2f}% | "
            f"{sign_mfe}{s['avgMfe48h']:.2f}% | "
            f"{s['avgMae48h']:.2f}% | "
            f"**{format_ratio(s['asymmetryRatio'])}x** | "
            f"**{format_ratio(s['profitFactor'])}** | "
            f"{s['worstAdverseExcursion']:.1f}% |"
        )
        md.append(row)

    md.extend([
        "",
        "## Chronological Holdout",
        "",
        "Signal rules and thresholds are unchanged across the split; this is a time-separated diagnostic, not a tuned/validated strategy. Small samples remain inconclusive.",
        "",
        "| Archetype | Holdout N | Net Win Rate (48h) | Mean Net Return (48h) | Net Profit Factor |",
        "|:---|---:|---:|---:|---:|",
    ])
    for arch in order:
        s = (holdout_stats or {}).get(arch)
        if s:
            md.append(f"| **`{arch}`** | {s['count']} | {s['winRate48h']:.1f}% | {s['avgRet48h']:+.2f}% | {format_ratio(s['profitFactor'])} |")

    diagnostic_signals = all_signals or []
    development_bands = calibration_stats(diagnostic_signals, split="development")
    holdout_bands = calibration_stats(diagnostic_signals, split="holdout")
    md.extend([
        "",
        "## Score Calibration Diagnostics",
        "",
        "These diagnostics include only the eight tracked directional archetypes, sampled at most once per 12 hours per market. Forward returns overlap across time and markets, so observations are not independent. Score bands and thresholds are descriptive only; none is selected or applied automatically. Compare development and holdout separately, and treat small samples as inconclusive.",
        "",
        "| Score band | Development N | Dev win rate 48h | Dev mean 48h | Holdout N | Holdout win rate 48h | Holdout mean 48h |",
        "|:---:|---:|---:|---:|---:|---:|---:|",
    ])
    for lower, upper in SCORE_BANDS:
        label = f"{lower}-{upper}"
        dev = development_bands.get(label)
        holdout = holdout_bands.get(label)
        if not dev and not holdout:
            continue
        dev_count = dev["count"] if dev else 0
        dev_win_rate = f"{dev['winRate48h']:.1f}%" if dev else "—"
        dev_mean_return = f"{dev['avgRet48h']:+.2f}%" if dev else "—"
        holdout_count = holdout["count"] if holdout else 0
        holdout_win_rate = f"{holdout['winRate48h']:.1f}%" if holdout else "—"
        holdout_mean_return = f"{holdout['avgRet48h']:+.2f}%" if holdout else "—"
        md.append(
            f"| {label} | {dev_count} | {dev_win_rate} | {dev_mean_return} | "
            f"{holdout_count} | {holdout_win_rate} | {holdout_mean_return} |"
        )

    development_thresholds = threshold_sweep(diagnostic_signals, split="development")
    holdout_thresholds = threshold_sweep(diagnostic_signals, split="holdout")
    md.extend([
        "",
        "### Candidate Score Cutoffs (48h)",
        "",
        "| Minimum score | Development N | Dev win rate | Dev mean return | Holdout N | Holdout win rate | Holdout mean return |",
        "|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for threshold in SCORE_THRESHOLDS:
        dev = development_thresholds.get(threshold)
        holdout = holdout_thresholds.get(threshold)
        if not dev and not holdout:
            continue
        dev_count = dev["count"] if dev else 0
        dev_win_rate = f"{dev['winRate48h']:.1f}%" if dev else "—"
        dev_mean_return = f"{dev['avgRet48h']:+.2f}%" if dev else "—"
        holdout_count = holdout["count"] if holdout else 0
        holdout_win_rate = f"{holdout['winRate48h']:.1f}%" if holdout else "—"
        holdout_mean_return = f"{holdout['avgRet48h']:+.2f}%" if holdout else "—"
        md.append(
            f"| {threshold} | {dev_count} | {dev_win_rate} | {dev_mean_return} | "
            f"{holdout_count} | {holdout_win_rate} | {holdout_mean_return} |"
        )

    md.extend([
        "",
        "## Archetype Diagnostics",
        "",
        "### 1. `BOTTOM REV`",
        "- The metrics above are descriptive of this reduced model only; they do not validate the live multi-stream signal or establish causality.",
        "",
        "### 2. `CLIMAX TOP`",
        "- Short-side returns and adverse excursions are descriptive only; they do not establish that the archetype protects capital.",
        "",
        "### 3. `TOP BREAKDOWN`",
        "- The displayed returns are short-side returns. Small samples require broader out-of-sample validation before drawing conclusions.",
        "",
        "### 4. `BREAKOUT LONG` and `EXTENDED`",
        "- Small samples are inconclusive. `EXTENDED` is evaluated as a fade of the 24h move.",
        "",
        "## Method and Limits",
        "",
        f"This is a reduced price-history simulation, not a replay of the live multi-stream scanner. It uses 2h candles, HLC3 candle-proxy VWAPs, cumulative observed-history extremes, a fixed funding input, estimated 24h volume, and simulated open interest; it does not replay historical liquidations, order flow, CVD, news, or Jev signals. Estimated OI does not establish historical live-universe eligibility. Entries are modeled at the signal candle close; each forward return subtracts a fixed {ROUND_TRIP_COST_BPS:.0f} bps round-trip cost (not venue-specific fees/slippage), and an exact 12h per-market cooldown limits repeated signals. The final 20% of the common eligible time range in the command-line runner is reported separately as a chronological holdout; development observations whose 72h labels reach the holdout cutoff are purged. The command-line runner uses a shared cutoff across markets; rules are not fitted on the earlier sample. Diagnostics are exploratory and do not establish predictive validity or profitability.",
        "",
    ])

    return "\n".join(md)


def load_snapshot_histories(path, coins):
    """Stream the saved snapshot without copying or changing active dashboard data."""
    histories = {}
    with gzip.open(path, "rt") as stream:
        header = json.loads(next(stream))
        if header.get("version") not in (1, 2):
            raise ValueError("unsupported candle snapshot version")
        as_of_ms = min(int(time.time() * 1000), int(header["savedAtMs"]))
        for line in stream:
            row = json.loads(line)
            if row.get("coin") not in coins or row.get("interval") != "2h":
                continue
            if row["coin"] in histories:
                raise ValueError(f"duplicate 2h series: {row['coin']}")
            if header["version"] == 1:
                bars = row.get("candles", [])
            else:
                columns = ["t", "o", "h", "l", "c", "v"]
                if row.get("T"):
                    columns.append("T")
                count = len(row.get("t", []))
                if any(len(row.get(key, [])) != count for key in columns):
                    raise ValueError(f"mismatched columns: {row['coin']}")
                bars = [{key: row[key][i] for key in columns} for i in range(count)]
            histories[row["coin"]] = validated_candles(row["coin"], bars, as_of_ms)
    return histories, as_of_ms


def shared_holdout_start(histories):
    """Use the common eligible time range so markets share a chronological split."""
    starts = [bars[WARMUP_BARS]["t"] + BAR_MS for bars in histories.values()]
    ends = [bars[-FORWARD_BARS-1]["t"] + BAR_MS for bars in histories.values()]
    start, end = max(starts), min(ends)
    if start > end:
        raise ValueError("markets have no common eligible historical range")
    return int(start + (end - start) * DEVELOPMENT_FRACTION)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, help="read saved 2h history; no network or cache writes")
    parser.add_argument("--report", type=Path, default=HERE / "BACKTEST_REPORT.md")
    args = parser.parse_args()
    as_of_ms = int(time.time() * 1000)
    if args.snapshot:
        histories, as_of_ms = load_snapshot_histories(args.snapshot, TEST_COINS)
    else:
        histories = {coin: validated_candles(coin, fetch_or_load_candles(coin), as_of_ms)
                     for coin in TEST_COINS}
    histories = {coin: bars for coin, bars in histories.items()
                 if len(bars) > WARMUP_BARS + FORWARD_BARS}
    if not histories:
        parser.error("no market has enough complete 2h history")
    cutoff = shared_holdout_start(histories)
    all_signals = []
    for coin, bars in histories.items():
        signals = run_backtest_for_coin(coin, bars, holdout_start_ms=cutoff, as_of_ms=as_of_ms)
        all_signals.extend(signals)
        print(f"{coin}: {len(bars)} complete candles, {len(signals)} directional events")
    qualified = [signal for signal in all_signals if signal["score"] >= 60]
    holdout_count = sum(signal["split"] == "holdout" for signal in qualified)
    report = generate_markdown_report(aggregate_performance(qualified), len(qualified), list(histories),
        aggregate_performance(qualified, split="holdout"), holdout_count, all_signals)
    cutoff_text = datetime.fromtimestamp(cutoff / 1000, timezone.utc).isoformat()
    as_of_text = datetime.fromtimestamp(as_of_ms / 1000, timezone.utc).isoformat()
    report += f"\nShared holdout cutoff: `{cutoff_text}`.\nInput as-of cutoff: `{as_of_text}`.\n"
    report += "\n| Market | Closed bars | First open (UTC) | Last close (UTC) |\n|---|---:|---|---|\n"
    for coin, bars in histories.items():
        first = datetime.fromtimestamp(bars[0]["t"] / 1000, timezone.utc).isoformat()
        last = datetime.fromtimestamp((bars[-1]["t"] + BAR_MS) / 1000, timezone.utc).isoformat()
        report += f"| {coin} | {len(bars)} | {first} | {last} |\n"
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(report)
    print(report)
    print(f"Report written to {args.report}")


if __name__ == "__main__":
    main()
