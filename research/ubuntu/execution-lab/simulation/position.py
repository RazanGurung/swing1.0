"""Canonical, immutable position identity and a quantity/margin/PnL ledger with hard financial invariants.

Invariants enforced here (and tested): quantity never negative; closed quantity never exceeds filled quantity; leverage never exceeds 20;
a liquidated position cannot trade again; a settled position cannot be settled twice; released margin is never counted as profit."""
import hashlib
import json
import math
from dataclasses import dataclass, field

from .limits import check_leverage

ASSETS = ("BTC", "ETH")
EPS = 1e-9


class InvariantError(ValueError):
    pass


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


@dataclass(frozen=True)
class PositionSpec:
    portfolio_id: str
    policy_id: str
    policy_version: str
    opportunity_id: str
    asset: str
    side: int                    # +1 long, -1 short
    leverage: int                # 1..20
    margin_usd: float
    decision_ms: int             # when the original decision was made (nothing later may inform entry)
    entry_ms: int                # proposed entry time
    parent_decision_id: str = ""
    risk_budget_usd: float = None
    fee: float = 0.0005
    slippage: float = 0.0001
    evidence_cutoff_ms: int = None
    protocol: str = ""
    config: dict = field(default_factory=dict, hash=False, compare=False)

    def __post_init__(self):
        if self.asset not in ASSETS:
            raise InvariantError(f"unsupported asset {self.asset!r}")
        if self.side not in (-1, 1) or isinstance(self.side, bool):
            raise InvariantError("side must be +1 or -1")
        check_leverage(self.leverage, allow_zero=False)
        if not isinstance(self.margin_usd, (int, float)) or isinstance(self.margin_usd, bool) or not math.isfinite(self.margin_usd) or self.margin_usd <= 0:
            raise InvariantError("margin must be a positive finite number")
        if self.entry_ms < self.decision_ms:
            raise InvariantError("entry cannot precede the decision")
        cutoff = self.evidence_cutoff_ms if self.evidence_cutoff_ms is not None else self.decision_ms
        if cutoff > self.entry_ms:
            raise InvariantError("evidence cutoff cannot be after the entry time")

    @property
    def notional_usd(self):
        return self.margin_usd * self.leverage

    @property
    def simulation_id(self):
        body = dict(portfolio=self.portfolio_id, policy=self.policy_id, version=self.policy_version, opportunity=self.opportunity_id, asset=self.asset,
                    side=self.side, leverage=self.leverage, margin=round(self.margin_usd, 8), decision=self.decision_ms, entry=self.entry_ms,
                    protocol=self.protocol, config=self.config)
        return hashlib.sha256(canonical(body).encode()).hexdigest()[:32]

    def quantity_at(self, price):
        return self.notional_usd / price


class PositionBook:
    """Fills, closes and funding for one simulated position. All money is USD; quantities are base units."""

    def __init__(self, spec, fee=None):
        self.spec = spec
        self.fee = spec.fee if fee is None else fee
        self.fills, self.closes = [], []
        self.funding_usd = 0.0
        self.liquidated = False
        self.finished = False

    # -- quantities
    def filled_qty(self):
        return sum(q for q, _, _ in self.fills)

    def closed_qty(self):
        return sum(q for q, _, _, _ in self.closes)

    def open_qty(self):
        v = self.filled_qty() - self.closed_qty()
        return 0.0 if abs(v) < EPS else v

    def avg_entry(self):
        fq = self.filled_qty()
        return sum(q * p for q, p, _ in self.fills) / fq if fq else None

    def initial_margin(self, qty=None):
        """Margin backing `qty` (default: everything filled) at the average entry. Not an expense and not profit."""
        qty = self.filled_qty() if qty is None else qty
        avg = self.avg_entry()
        return 0.0 if avg is None else qty * avg / self.spec.leverage

    # -- events
    def _live(self):
        if self.liquidated:
            raise InvariantError("a liquidated position cannot trade again")
        if self.finished:
            raise InvariantError("a settled position cannot change")

    def fill(self, qty, px, t_ms):
        self._live()
        if not (qty > 0 and math.isfinite(qty)) or not (px > 0 and math.isfinite(px)):
            raise InvariantError("fill needs positive finite quantity and price")
        self.fills.append((float(qty), float(px), int(t_ms)))

    def close(self, qty, px, t_ms, reason):
        self._live()
        if not (qty > 0 and math.isfinite(qty)) or not (px > 0 and math.isfinite(px)):
            raise InvariantError("close needs positive finite quantity and price")
        if qty > self.open_qty() + EPS:
            raise InvariantError(f"cannot close {qty} of {self.open_qty()} open quantity")
        qty = min(qty, self.open_qty())
        self.closes.append((float(qty), float(px), int(t_ms), reason))
        if self.open_qty() <= EPS:
            self.finished = True

    def liquidate(self, t_ms, px=None):
        """Mark the position liquidated. Any open quantity is gone; no later event may change it."""
        if self.liquidated:
            raise InvariantError("already liquidated")
        if self.finished:
            raise InvariantError("a settled position cannot be liquidated")
        self.liquidated = True
        self.finished = True
        self.liquidation = dict(at=int(t_ms), px=px, qty=self.open_qty())

    def add_funding(self, usd):
        self.funding_usd = round(self.funding_usd + usd, 10)

    # -- money
    def realized_trading_usd(self):
        """Price PnL less fees on the closed quantity (entry fee allocated pro rata). Excludes funding and released margin."""
        avg = self.avg_entry()
        if avg is None:
            return 0.0
        side, fee = self.spec.side, self.fee
        return sum(q * (side * (px - avg) - fee * (px + avg)) for q, px, _, _ in self.closes)

    def released_margin_usd(self):
        avg = self.avg_entry()
        return 0.0 if avg is None else self.closed_qty() * avg / self.spec.leverage

    def check(self):
        if self.open_qty() < -EPS or self.closed_qty() > self.filled_qty() + EPS:
            raise InvariantError("quantity invariant violated")
        check_leverage(self.spec.leverage, allow_zero=False)
        return True
