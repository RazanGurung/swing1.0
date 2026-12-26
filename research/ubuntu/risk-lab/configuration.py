"""Constants, the hard leverage ceiling and the runtime layout of the risk engine.

The 20x ceiling is a constant of the program, not a setting. It is enforced at every layer (configuration, candidate generation, policy validation,
database CHECK constraints, simulated portfolios, integration output). Invalid leverage is rejected, never clamped or rounded into range."""
import hashlib
import json
import math
from pathlib import Path

SOFTWARE_VERSION = "risk-engine-0.1.0"
HERE = Path(__file__).resolve().parent
PROTOCOL_FILE = HERE / "protocols" / "protocol_v1.json"
B = 14_400_000                      # one 4h Central slot
HOLD = 2 * B                        # Central holds every paper position for two slots (8h)
ASSETS = ("BTC", "ETH")
MAX_LEVERAGE = 20                   # absolute ceiling. Never configurable, never derived, never raised by any policy
PRODUCTION_ACTIVATION = False       # shadow research only; a CHECK constraint in the database enforces it too
MODE = "SHADOW_ONLY"
CENTRAL_MARGIN_USD = 500
PROVENANCE = ("AUTONOMOUS", "MANUAL", "MANUALLY_ASSISTED", "UNKNOWN")
RESOURCES = dict(max_loadavg_per_cpu=0.75, min_free_disk_mb=1024, min_free_mem_mb=400, max_runtime_s=240)

# Machine-readable reasons a leverage action is excluded.
REJECTIONS = ("MAXIMUM_LEVERAGE_EXCEEDED", "RISK_BUDGET_EXCEEDED", "INSUFFICIENT_MARGIN", "INSUFFICIENT_LIQUIDITY", "EXCESSIVE_LIQUIDATION_RISK",
              "LOW_EXPECTED_NET_RETURN", "HIGH_UNCERTAINTY", "PORTFOLIO_CONCENTRATION", "DRAWDOWN_RESTRICTION", "INSUFFICIENT_EVIDENCE",
              "STALE_MARKET_DATA", "MODEL_INTEGRITY_FAILURE", "NOT_BEST_OBJECTIVE", "OUTSIDE_COUNTERFACTUAL_TRIAL")
# Honest evidence labels; none of them is a verdict by itself.
EVIDENCE = ("EARLY_OBSERVATION", "PRELIMINARY_EVIDENCE", "HISTORICALLY_SUPPORTED", "PROSPECTIVE_TESTING", "INSUFFICIENT_EVIDENCE",
            "STATISTICALLY_SUPPORTED", "NO_CONFIRMED_IMPROVEMENT", "DEGRADED", "REJECTED")
CONCLUSIONS = ("INSUFFICIENT_EVIDENCE", "NO_CONFIRMED_IMPROVEMENT", "FIXED_1X_CURRENTLY_SUPERIOR", "EXISTING_POLICY_CURRENTLY_SUPERIOR",
               "ADAPTIVE_LEVERAGE_UNDERPERFORMING", "ADAPTIVE_RISK_IMPROVEMENT_CONFIRMED")


class LeverageError(ValueError):
    """Raised for any leverage that is not an integer from 0 to MAX_LEVERAGE. Nothing is silently corrected."""


def check_leverage(value):
    """Return value as an int in 0..20, or raise LeverageError. Rejects bool, None, strings, NaN, +-inf, negatives, fractions and anything above 20."""
    if isinstance(value, bool) or value is None:
        raise LeverageError(f"leverage must be a number, got {value!r}")
    if isinstance(value, int):
        n = value
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise LeverageError(f"leverage must be finite, got {value!r}")
        if value != int(value):
            raise LeverageError(f"fractional leverage is not approved: {value!r}")
        n = int(value)
    else:
        raise LeverageError(f"leverage must be an integer, got {type(value).__name__}")
    if n < 0:
        raise LeverageError(f"negative leverage: {n}")
    if n > MAX_LEVERAGE:
        raise LeverageError(f"leverage {n} exceeds the absolute ceiling of {MAX_LEVERAGE}")
    return n


def dump(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def load_protocol(path=None):
    raw = Path(path or PROTOCOL_FILE).read_bytes()
    proto = json.loads(raw)
    if proto["hard_limits"]["max_leverage"] != MAX_LEVERAGE:
        raise LeverageError("the protocol may not change the absolute leverage ceiling")
    return proto, sha(raw)


class Paths:
    """Runtime layout. Source stays in git; mutable state lives under root and is never committed."""

    def __init__(self, root, home=None):
        self.root = Path(root)
        self.home = Path(home) if home else self.root.parent
        self.state = self.root / "state"
        self.db = self.state / "risk.db"
        self.locks = self.root / "locks"
        self.logs = self.root / "logs"
        self.artifacts = self.root / "artifacts"
        self.reports = self.root / "reports"
        self.publish = self.home / "jev-lab" / "research" / "runtime" / "risk-intelligence"
        # protected sources (read-only)
        self.central_ledger = self.home / "central-lab" / "state" / "ledger.db"
        self.central_code = self.home / "central-lab"
        self.paper_feed_db = self.home / "paper-feed" / "state" / "feed.db"
        self.books_db = self.home / "market-archive" / "state" / "events.db"
        # optional inputs published by sibling engines; absence is a normal, recorded fallback
        self.regime_dir = self.home / "jev-lab" / "research" / "runtime" / "regime"
        self.weighting_dir = self.home / "jev-lab" / "research" / "runtime" / "weighting"
        self.rehab_dir = self.home / "jev-lab" / "research" / "runtime" / "rehabilitation"
        self.attribution_dir = self.home / "jev-lab" / "research" / "runtime" / "attribution"

    def protected(self):
        return [self.central_ledger, self.paper_feed_db, self.books_db]

    def ensure(self):
        for p in (self.state, self.locks, self.logs, self.artifacts, self.reports, self.publish):
            p.mkdir(parents=True, exist_ok=True)
