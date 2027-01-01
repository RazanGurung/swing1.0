"""Source-neutral records. Adapters turn protected research records into these; nothing here writes."""
from dataclasses import dataclass, field, replace
from typing import Optional

from configuration import B, LAG


@dataclass(frozen=True)
class Opp:
    """One forecast opportunity of one model stream.

    slot        4h candle index of the signal candle (open_time / 4h)
    issued_ms   when the parent forecast was recorded (must be before target open to count as prospective)
    p           the parent's probability of the positive outcome as recorded at the time
    base        training-frequency baseline probability from the same fitted version
    x           feature vector available at prediction time (None when the source does not expose one)
    y           outcome (None until settled by the independent evaluator)
    """
    slot: int
    issued_ms: int
    version: int
    p: float
    base: float
    x: Optional[tuple] = None
    y: Optional[int] = None
    pay: Optional[dict] = None
    regime: dict = field(default_factory=dict)
    context: Optional[dict] = None

    @property
    def target_open_ms(self):
        return (self.slot + 2) * B

    @property
    def mature_ms(self):
        return (self.slot + 4) * B

    def with_regime(self, regime):
        return replace(self, regime=regime)


@dataclass
class Stream:
    model_id: str
    family: str            # e.g. ml_direction, structure
    asset: str
    source: str            # ml | analytical
    label: str
    key: str               # stream key inside the source (price_adjusted, levels_BTC ...)
    version: int
    opps: list
    registry_id: Optional[str] = None
    decision: Optional[dict] = None    # the existing engine's own selection decision, preserved verbatim
    existing_verdict: Optional[dict] = None
    supported: bool = True
    unsupported_reason: Optional[str] = None
    data_problems: list = field(default_factory=list)
    latest_source_ms: Optional[int] = None
    refit_supported: bool = False

    @property
    def labeled(self):
        return [o for o in self.opps if o.y is not None]


class SourceError(RuntimeError):
    pass


def settled_ok(slot, seen_ms):
    """Existing candle eligibility: bar must be observed within 30 minutes of its close."""
    return (slot + 1) * B <= seen_ms <= (slot + 1) * B + LAG
