"""The contract between the simulator and exit policies. A rule sees only what was observable at `ctx.now` and answers Hold, Exit or Reduce."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Ctx:
    now: int
    mark: float
    side: int
    avg_entry: float
    leverage: int
    open_frac: float                 # share of the filled quantity still open
    elapsed_ms: int                  # since the first fill
    remaining_ms: int                # until the original forecast horizon
    pnl_pct: float                   # side * (mark / avg_entry - 1)
    mfe_pct: float                   # best pnl_pct reached so far
    mae_pct: float                   # worst pnl_pct reached so far (<= 0)
    liq_distance_pct: float          # fraction of price between mark and Central's liquidation threshold (positive = safe)
    notional_usd: float
    risk_budget_usd: float = None
    gap_ms: int = 0                  # time since the previous mark; > 35 000 means the path between them is unobserved
    prev_mark: float = None          # the previous observed mark (the unobserved path between it and `mark` is unknown when gap_ms > 35 000)
    extras: dict = field(default_factory=dict, hash=False, compare=False)   # optional, causal side information (regime, later predictions)


@dataclass(frozen=True)
class Exit:
    reason: str
    ambiguous: bool = False          # both a loss and a profit condition were met inside one unobservable interval


@dataclass(frozen=True)
class Reduce:
    fraction: float                  # of the quantity currently open
    reason: str


def liquidation_ratio(side, leverage, fee, maximum):
    """Central's own liquidation threshold expressed as a price ratio of entry (same expression as margin.evaluate, funding neglected)."""
    rate = 0.5 / maximum
    return (side - 1.0 / leverage + fee) / (side - rate)
