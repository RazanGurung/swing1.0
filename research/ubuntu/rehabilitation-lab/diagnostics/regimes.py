"""Market-condition tags using only information available at prediction time.

Volatility and volume percentiles are *expanding*: each opportunity is ranked against opportunities strictly before it, so a
tag never depends on the future. Features are the production feature vector (one-bar return, six-bar return, body/range,
log relative volume, six-bar RMS). Sources without features (analytical) keep their own regime tags."""
import bisect
import math
from dataclasses import replace

from diagnostics import mri

MIN_HISTORY = 30


def _percentile_tag(history, v, low, high, names):
    if len(history) < MIN_HISTORY:
        return "UNKNOWN"
    q = bisect.bisect_left(history, v) / len(history)
    return names[0] if q <= low else names[2] if q >= high else names[1]


def tag(opps, asset=None):
    """Return a new list of Opp with regime tags added (never mutating inputs). Order must be chronological.
    With `asset` and an available Market Regime Intelligence snapshot, two optional dimensions (mri_regime, mri_transition) are added from labels that were
    already available when each opportunity was issued; without MRI the result is exactly what it always was."""
    ordered = sorted(opps, key=lambda o: o.slot)
    vols, volumes = [], []
    out = []
    for o in ordered:
        reg = dict(o.regime or {})
        reg.update(mri.dimensions(asset, o.issued_ms))
        if o.x is not None and len(o.x) >= 5:
            ret6, vol, logv = o.x[1], o.x[4], o.x[3]
            reg["volatility"] = _percentile_tag(vols, vol, 1 / 3, 2 / 3, ("LOW_VOL", "MID_VOL", "HIGH_VOL"))
            reg["volume"] = _percentile_tag(volumes, logv, 1 / 3, 2 / 3, ("LOW_VOLUME", "MID_VOLUME", "HIGH_VOLUME"))
            strength = abs(ret6) / ((vol * math.sqrt(6)) or 1e-12)
            reg["trend"] = ("BULLISH_TREND" if ret6 > 0 else "BEARISH_TREND") if strength >= 1.0 else "SIDEWAYS"
            bisect.insort(vols, vol)
            bisect.insort(volumes, logv)
        out.append(replace(o, regime=reg))
    return out
