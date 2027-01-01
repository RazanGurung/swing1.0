"""Benchmark portfolios computed from the same point-in-time candles: NO TRADE, BTC buy-and-hold and ETH buy-and-hold, each starting from the protocol's initial equity.
Buy-and-hold is unleveraged, pays Central's fee and slippage once on entry and once on exit, and is marked at 4h closes. These are exact (no path uncertainty at this granularity)."""
from . import config as C


def series(sources, asset, first_open_ms, last_open_ms, protocol):
    """Equity at each 4h close in [first_open, last_open] for one asset's buy-and-hold, or None when the candles are missing/gapped (never filled)."""
    eq0 = protocol["portfolios"]["initial_equity_usd"]
    fee, slip = protocol["candle_outcome"]["fee"], protocol["candle_outcome"]["slippage"]
    bars = list(sources.candles.rows(asset, "4h", first_open_ms, last_open_ms))
    if not bars or bars[0]["open_ms"] != first_open_ms or bars[-1]["open_ms"] != last_open_ms:
        return None
    for a, b in zip(bars, bars[1:]):
        if b["open_ms"] - a["open_ms"] != C.BAR_MS:
            return None
    entry = bars[0]["o"] * (1 + slip)
    qty = eq0 / (entry * (1 + fee))
    out = []
    for i, b in enumerate(bars):
        px = b["c"] * (1 - slip)
        gross = qty * px
        out.append(dict(t=b["close_ms"] + 1, equity=gross * (1 - fee) if i == len(bars) - 1 else gross))
    return out


def summary(sources, first_open_ms, last_open_ms, protocol):
    eq0 = protocol["portfolios"]["initial_equity_usd"]
    out = {"no-trade": dict(final_equity_usd=eq0, pnl_usd=0.0, note="holds cash; the reference every active portfolio must beat after costs")}
    for a in C.ASSETS:
        s = series(sources, a, first_open_ms, last_open_ms, protocol)
        out[f"{a.lower()}-buy-and-hold"] = dict(final_equity_usd=round(s[-1]["equity"], 4), pnl_usd=round(s[-1]["equity"] - eq0, 4), points=len(s)) if s else dict(unavailable="candles missing or gapped in the window")
    return out
