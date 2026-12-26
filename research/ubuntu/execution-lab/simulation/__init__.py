"""JEV position-specific financial simulation library.

Independently importable (standard library only). The canonical implementation of experimental, position-specific settlement: other engines
(attribution, risk, weighting, strategy discovery) must consume this rather than build competing simulators. All fees, funding, liquidation and
quote rules are Central's own, loaded unmodified through `mechanics.load`. Shadow research only; leverage is capped at 20."""
from .evidence import CONFIRMABLE, confirmable, scaled_margin_estimate  # noqa: F401
from .limits import MAX_LEVERAGE, LeverageError, check_leverage  # noqa: F401
from .position import InvariantError, PositionBook, PositionSpec  # noqa: F401
from .rules import Ctx, Exit, Reduce  # noqa: F401
from .settlement import simulate  # noqa: F401

LIBRARY_VERSION = "1.0.0"
