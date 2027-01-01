"""Causal, interpretable regime classification for one asset on the existing 4h candle series.

Every output row for bar i is computed from bars[0..i] only (prefix invariance is a tested property). Classes: direction (bullish / bearish / sideways, from the
net-to-path ratio z of the last `trend_window` log returns) x volatility (low / normal / high, from the *expanding* percentile of the trailing RMS against that
asset's own earlier values). A bar that cannot be classified becomes an explicit 'unknown' with a reason; it is never forward-filled.

confidence is an UNCALIBRATED margin score: how far the evidence sits from the nearest decision boundary (0 = on the boundary, 1 = far from it). It is not a
probability that a trade is profitable and carries confidence_kind='uncalibrated_margin'.
Timestamps: a label for bar i describes the period that STARTS when bar i closes (classification_start_ms = open + 4h) and is available no earlier than the
moment bar i (and every bar the features depended on) was first observed."""
import hashlib
import json
import math
from dataclasses import dataclass, field

from stats import Expanding

B = 14_400_000
DAY = 86_400_000


@dataclass(frozen=True)
class Params:
    name: str = "deterministic-4h-v1"
    trend_window: int = 42
    slow_vol_window: int = 180
    trend_z_threshold: float = 1.0
    vol_low_quantile: float = 1 / 3
    vol_high_quantile: float = 2 / 3
    min_vol_history: int = 180
    confirm_bars: int = 2
    persistence_window: int = 12
    exhaustion_z: float = 2.0
    breakout_window: int = 42
    abnormal_sigma: float = 4.0
    expansion_ratio: float = 1.25
    contraction_ratio: float = 0.8
    volume_window: int = 42
    daily_bars: int = 6
    daily_window_days: int = 14
    long_window: int = 540
    correlation_window: int = 42

    @classmethod
    def from_protocol(cls, proto, **override):
        base = {k: v for k, v in proto["baseline"].items() if k in cls.__dataclass_fields__ and k != "name"}
        base["name"] = proto["baseline"].get("algorithm", "deterministic-4h-v1")
        base.update(override)
        return cls(**base)

    def algorithm_id(self):
        d = {k: getattr(self, k) for k in self.__dataclass_fields__}
        h = hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()[:10]
        return f"{self.name}@{h}"

    def as_dict(self):
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


def regime_name(direction, vol):
    return f"{direction}_{vol}"


def _z(returns):
    ss = math.sqrt(sum(r * r for r in returns))
    return (sum(returns) / ss) if ss > 0 else None


def _direction(z, t):
    return "bullish" if z > t else "bearish" if z < -t else "sideways"


def classify_series(bars, params, unknown="unknown", *, reference=None):
    """bars: list of dict(open_ms, open, high, low, close, volume, observed_ms) sorted by open_ms with unique open_ms.
    Returns one dict per bar (same order). Pure function: no clock, no I/O."""
    p = params
    n = len(bars)
    closes = [b["close"] for b in bars]
    rets = [None] * n          # log return of bar i against bar i-1 (None when bar i-1 is not the previous 4h bar or prices are invalid)
    run = [0] * n              # number of consecutive 4h bars ending at i (1 for an isolated bar)
    for i in range(n):
        if i and bars[i]["open_ms"] - bars[i - 1]["open_ms"] == B and closes[i] > 0 and closes[i - 1] > 0:
            rets[i] = math.log(closes[i] / closes[i - 1])
            run[i] = run[i - 1] + 1
        else:
            run[i] = 1
    vol_hist, volu_hist = Expanding(), Expanding()
    zs, out = [None] * n, []
    raw_hist = []              # raw regime per bar
    confirmed, confirmed_since, previous_confirmed, pending, pending_n = unknown, None, None, None, 0
    avail = 0
    brk_prev = None
    for i, b in enumerate(bars):
        avail = max(avail, int(b["observed_ms"]))
        if reference is not None and b["open_ms"] >= reference[0]:   # pinned, release-fixed historical volatility values join the rank history once, at the cutover; None (the default) changes nothing
            for value in reference[2]:
                vol_hist.add(value)
            avail = max(avail, reference[1])
            reference = None
        rec = dict(open_ms=b["open_ms"], source_open_ms=b["open_ms"], source_close_ms=b["open_ms"] + B, source_observed_ms=int(b["observed_ms"]),
                   feature_available_ms=avail, classification_start_ms=b["open_ms"] + B, classification_available_ms=avail,
                   algorithm=params.algorithm_id(), confidence_kind="uncalibrated_margin")
        W = p.trend_window
        reason = None
        if run[i] < W + 1:
            reason = "insufficient_contiguous_history"
        if reason is None:
            window = rets[i - W + 1:i + 1]
            z = _z(window)
            if z is None:
                reason = "degenerate_returns"
        if reason is None:
            vol = math.sqrt(sum(r * r for r in window) / W)
            if len(vol_hist) < p.min_vol_history:
                reason = "insufficient_volatility_history"
        if reason is None:
            q = vol_hist.rank(vol)
            zs[i] = z
            direction = _direction(z, p.trend_z_threshold)
            volc = "low" if q <= p.vol_low_quantile else "high" if q >= p.vol_high_quantile else "normal"
            raw = regime_name(direction, volc)
            # distance to the nearest decision boundary, scaled to [0,1]
            dm = (abs(z) - p.trend_z_threshold) / p.trend_z_threshold if direction != "sideways" else (p.trend_z_threshold - abs(z)) / p.trend_z_threshold
            dm = max(0.0, min(1.0, dm))
            vm = max(0.0, min(1.0, min(abs(q - p.vol_low_quantile), abs(q - p.vol_high_quantile)) / 0.1667))
            conf = min(dm, vm)
            alts = []
            near_dir = ("sideways" if direction != "sideways" else ("bullish" if z > 0 else "bearish"))
            alts.append(dict(regime=regime_name(near_dir, volc), flips="direction", margin=round(dm, 4)))
            near_vol = {"low": "normal", "normal": "low" if abs(q - p.vol_low_quantile) < abs(q - p.vol_high_quantile) else "high", "high": "normal"}[volc]
            alts.append(dict(regime=regime_name(direction, near_vol), flips="volatility", margin=round(vm, 4)))
            alts.sort(key=lambda a: a["margin"])
            rec.update(raw_regime=raw, direction=direction, volatility=volc, confidence=round(conf, 4), alternatives=alts, z=round(z, 6), vol=round(vol, 8),
                       vol_quantile=round(q, 4), unknown_reason=None)
            # ---- secondary characteristics (kept separate from the primary class) --------------------------------
            sec = dict(trend_strength=round(abs(z), 4))
            P = min(p.persistence_window, W)
            sg = 1 if z > 0 else -1
            sec["trend_persistence"] = round(sum(1 for r in rets[i - P + 1:i + 1] if r * sg > 0) / P, 4)
            if i >= 6 and zs[i - 6] is not None:
                sec["momentum_acceleration"] = round(z - zs[i - 6], 4)
            r6 = sum(rets[i - 5:i + 1]) if run[i] >= 7 else None
            sec["momentum_exhaustion"] = bool(r6 is not None and abs(z) >= p.exhaustion_z and r6 * sg < 0)
            if run[i] >= p.slow_vol_window + 1:
                slow = math.sqrt(sum(r * r for r in rets[i - p.slow_vol_window + 1:i + 1]) / p.slow_vol_window)
                ratio = vol / slow if slow > 0 else None
                sec["volatility_ratio"] = None if ratio is None else round(ratio, 4)
                sec["volatility_phase"] = None if ratio is None else ("expansion" if ratio >= p.expansion_ratio else "contraction" if ratio <= p.contraction_ratio else "stable")
            else:
                sec["volatility_ratio"], sec["volatility_phase"] = None, None
            bw = p.breakout_window
            if i >= bw and run[i] >= bw + 1:
                hi = max(x["high"] for x in bars[i - bw:i])
                lo = min(x["low"] for x in bars[i - bw:i])
                brk = "up" if closes[i] > hi else "down" if closes[i] < lo else None
                sec["breakout"] = brk
                sec["failed_breakout"] = bool(brk_prev and brk is None and lo <= closes[i] <= hi)
                sec["distance_to_resistance"] = round((hi - closes[i]) / (closes[i] * vol), 4) if vol > 0 else None
                sec["distance_to_support"] = round((closes[i] - lo) / (closes[i] * vol), 4) if vol > 0 else None
                brk_prev = brk
            else:
                sec["breakout"], sec["failed_breakout"] = None, None
                brk_prev = None
            m = sum(closes[i - W + 1:i + 1]) / W
            disp = math.log(closes[i] / m) / (vol * math.sqrt(W)) if vol > 0 and m > 0 else None
            sec["price_displacement"] = None if disp is None else round(disp, 4)
            r3 = sum(rets[i - 2:i + 1])
            sec["mean_reversion_condition"] = bool(disp is not None and abs(disp) > 1.5 and r3 * disp < 0)
            sec["consolidation"] = bool(abs(z) < 0.5 and sec["volatility_phase"] != "expansion")
            prev_vol = math.sqrt(sum(r * r for r in rets[i - W:i]) / W) if run[i] >= W + 2 else None
            sec["abnormal_move"] = bool(prev_vol and prev_vol > 0 and abs(rets[i]) > p.abnormal_sigma * prev_vol)
            sec["liquidity"] = None            # no reliable liquidity series exists in the candle store: stated, not invented
            sec["liquidity_reason"] = "no reliable liquidity data in the 4h candle store"
            if len(volu_hist) >= 30:
                vq = volu_hist.rank(b["volume"])
                sec["volume_participation"] = "high" if vq >= 2 / 3 else "low" if vq <= 1 / 3 else "mid"
                sec["volume_quantile"] = round(vq, 4)
            else:
                sec["volume_participation"], sec["volume_quantile"] = None, None
            # multi-timeframe context, completed periods only
            short = _z(rets[i - 5:i + 1]) if run[i] >= 7 else None
            sec["short_term_direction"] = None if short is None else _direction(short, p.trend_z_threshold)
            sec["primary_direction"] = direction
            daily = None
            j = i
            while j >= 0 and (bars[j]["open_ms"] % DAY) != DAY - B:
                j -= 1
                if i - j > p.daily_bars:
                    j = -1
                    break
            if j >= 0 and run[j] >= p.daily_bars * p.daily_window_days + 1:
                dr = [math.log(closes[j - p.daily_bars * k] / closes[j - p.daily_bars * (k + 1)]) for k in range(p.daily_window_days)]
                daily = _direction(_z(dr), p.trend_z_threshold) if _z(dr) is not None else None
            sec["daily_direction"] = daily
            lz = _z(rets[i - p.long_window + 1:i + 1]) if run[i] >= p.long_window + 1 else None
            sec["long_term_direction"] = None if lz is None else _direction(lz, p.trend_z_threshold)
            dirs = {k: sec[k] for k in ("short_term_direction", "primary_direction", "daily_direction", "long_term_direction") if sec.get(k)}
            sec["timeframe_conflict"] = len(set(dirs.values())) > 1 and any(d in ("bullish", "bearish") for d in dirs.values()) and len({d for d in dirs.values() if d != "sideways"}) > 1
            sec["timeframes"] = dirs
            rec["secondary"] = sec
            # evidence for / against the primary class
            rec["evidence_for"] = [dict(name="trend_z", value=round(z, 4), threshold=p.trend_z_threshold, supports=direction),
                                   dict(name="volatility_quantile", value=round(q, 4), cuts=[round(p.vol_low_quantile, 4), round(p.vol_high_quantile, 4)], supports=volc)]
            rec["evidence_against"] = [dict(name=a["flips"], alternative=a["regime"], margin=a["margin"]) for a in alts if a["margin"] < 0.25]
            if sec["timeframe_conflict"]:
                rec["evidence_against"].append(dict(name="timeframe_conflict", timeframes=dirs))
            rec["completeness"] = 1.0
            vol_hist.add(vol)
        else:
            rec.update(raw_regime=unknown, direction=None, volatility=None, confidence=None, alternatives=[], z=None, vol=None, vol_quantile=None, unknown_reason=reason,
                       secondary={}, evidence_for=[], evidence_against=[dict(name=reason)], completeness=round(min(1.0, run[i] / (W + 1)), 4))
            brk_prev = None
            raw = unknown
            # vol history still grows once a valid window exists, even if min_vol_history is not met yet
            if reason == "insufficient_volatility_history":
                vol_hist.add(vol)
        volu_hist.add(b["volume"]) if b["volume"] is not None and b["volume"] >= 0 else None
        raw_hist.append(raw)
        # ---- hysteresis: raw vs confirmed are separate; a change is confirmed only after confirm_bars agreeing bars and never backdated ----
        if raw == unknown:
            if confirmed != unknown:
                previous_confirmed = confirmed
                confirmed, confirmed_since = unknown, i       # an explicit unknown replaces the label at once; no stale label survives a gap
            pending, pending_n = None, 0
        elif raw == confirmed:
            pending, pending_n = None, 0
        else:
            if raw == pending:
                pending_n += 1
            else:
                pending, pending_n = raw, 1
            if pending_n >= p.confirm_bars:
                previous_confirmed = confirmed
                confirmed, confirmed_since = raw, i
                pending, pending_n = None, 0
        k = min(6, len(raw_hist))
        rec.update(confirmed_regime=confirmed, previous_regime=previous_confirmed, pending_regime=pending, pending_bars=pending_n,
                   bars_in_confirmed_regime=(i - confirmed_since + 1) if confirmed_since is not None else None,
                   stability=round(sum(1 for r in raw_hist[-k:] if r == raw) / k, 4))
        out.append(rec)
    return out


def cross_asset(series_a, series_b, params):
    """Directional alignment and rolling correlation between two assets, keyed by open_ms, using only returns up to that bar.
    series_*: dict open_ms -> dict(close, z or None). Returns dict open_ms -> dict(correlation, alignment)."""
    keys = sorted(set(series_a) & set(series_b))
    ra, rb, out = [], [], {}
    W = params.correlation_window
    last = None
    for t in keys:
        a, b = series_a[t], series_b[t]
        if last is not None and t - last == B and a["prev_close"] and b["prev_close"]:
            ra.append(math.log(a["close"] / a["prev_close"]))
            rb.append(math.log(b["close"] / b["prev_close"]))
        else:
            ra, rb = [], []
        last = t
        corr = None
        if len(ra) >= W:
            xa, xb = ra[-W:], rb[-W:]
            ma, mb = sum(xa) / W, sum(xb) / W
            va, vb = sum((x - ma) ** 2 for x in xa), sum((x - mb) ** 2 for x in xb)
            if va > 0 and vb > 0:
                corr = sum((x - ma) * (y - mb) for x, y in zip(xa, xb)) / math.sqrt(va * vb)
        da, db = a.get("direction"), b.get("direction")
        al = None if da is None or db is None else ("aligned" if da == db else "divergent" if {da, db} == {"bullish", "bearish"} else "partial")
        out[t] = dict(correlation=None if corr is None else round(corr, 4), alignment=al)
    return out
