"""LEVEL_1 outcomes: bounded estimates of a paper position from 4h candles alone.

Without marks and order books nothing about a position's path is observed between candle extremes, so a candle outcome is an INTERVAL, never a number:
  conservative  a candle whose range reaches the liquidation price at any point liquidates the position (the whole margin is lost)
  optimistic    the position is not liquidated by a wick; it is held to the horizon close
Entry is the open of the target bar, exit the close of the last horizon bar, both with Central's fee and slippage. Funding is not observed at this level and is reported as
FUNDING_NOT_OBSERVED, not as zero cost. The adaptive exit policy is not replayed (EXIT_POLICY_NOT_REPLAYED_AT_LEVEL_1): the position is held to the horizon.
The evidence class is CANDLE_BOUNDED_ESTIMATE, which is not confirmable, so these results can reject a hypothesis or support a diagnosis but can never confirm a correction."""
from dataclasses import dataclass

from . import config as C

EVIDENCE = "CANDLE_BOUNDED_ESTIMATE"


@dataclass
class Bounded:
    status: str                    # SETTLED_BOUNDED | UNRESOLVED
    conservative: float | None
    optimistic: float | None
    liquidated_conservative: bool
    entry_px: float | None
    exit_px: float | None
    flags: tuple
    evidence: str = EVIDENCE

    @property
    def resolved(self):
        return self.status == "SETTLED_BOUNDED"

    def to_dict(self):
        return dict(status=self.status, conservative=self.conservative, optimistic=self.optimistic, liquidated_conservative=self.liquidated_conservative, entry_px=self.entry_px,
                    exit_px=self.exit_px, flags=list(self.flags), evidence=self.evidence)


def liquidation_adverse_move(side, leverage, maximum, fee):
    """Fraction of price against the position that reaches Central's liquidation threshold (the expression Fusion and `margin.evaluate` share, funding neglected)."""
    rate = 0.5 / maximum
    return abs(1 - (side - 1.0 / leverage + fee) / (side - rate))


def estimate(side, leverage, margin_usd, maximum, bars, protocol, horizon_bars=2):
    """`bars`: the closed candles of the horizon, in order, each with o/h/l/c. Fewer or non-contiguous bars give an UNRESOLVED result, never a guess."""
    C.check_leverage(leverage)
    if side not in (1, -1) or leverage < 1 or not margin_usd or margin_usd <= 0:
        raise ValueError("a bounded estimate needs a side, a leverage of at least 1 and a positive margin")
    fee, slip = protocol["candle_outcome"]["fee"], protocol["candle_outcome"]["slippage"]
    flags = ["FUNDING_NOT_OBSERVED", "EXIT_POLICY_NOT_REPLAYED_AT_LEVEL_1", "INTRABAR_PATH_UNOBSERVED"]
    need = horizon_bars
    if len(bars) < need:
        return Bounded("UNRESOLVED", None, None, False, None, None, tuple(flags + ["HORIZON_NOT_COMPLETE"]))
    bars = bars[:need]
    for a, b in zip(bars, bars[1:]):
        if b["open_ms"] - a["open_ms"] != protocol["bar_ms"]:
            return Bounded("UNRESOLVED", None, None, False, None, None, tuple(flags + ["PATH_COVERAGE_GAP"]))
    entry = bars[0]["o"] * (1 + side * slip)
    notional = margin_usd * leverage
    qty = notional / entry
    adverse = liquidation_adverse_move(side, leverage, maximum, fee)
    trigger = entry * (1 - side * adverse)
    touched = any((b["l"] <= trigger) if side == 1 else (b["h"] >= trigger) for b in bars)
    exit_px = bars[-1]["c"] * (1 - side * slip)
    held = side * (exit_px - entry) * qty - fee * qty * (entry + exit_px)
    held = max(held, -margin_usd)                       # isolated margin: never more than the margin
    liquidated_at_close = (bars[-1]["c"] <= trigger) if side == 1 else (bars[-1]["c"] >= trigger)
    conservative = -margin_usd if touched else held
    optimistic = -margin_usd if liquidated_at_close else held
    if touched and not liquidated_at_close:
        flags.append("LIQUIDATION_DEPENDS_ON_INTRABAR_PATH")
    return Bounded("SETTLED_BOUNDED", round(conservative, 6), round(optimistic, 6), bool(touched), round(entry, 6), round(exit_px, 6), tuple(flags))
