"""Configuration, frozen protocol, shared vocabulary and runtime paths for the Dynamic Model Weighting Engine (DMWE).
The engine only ever *shadows* Central Intelligence: no value computed here reaches an order, a leverage or a position size."""
import hashlib
import json
from pathlib import Path

SOFTWARE_VERSION = "weighting-engine-1.1.0"
HERE = Path(__file__).resolve().parent
PROTOCOL_FILE = HERE / "protocols" / "protocol_v1.json"
EXTENSIONS_FILE = HERE / "protocols" / "extensions_v1.json"
B = 14_400_000          # one 4h slot
DAY = 6 * B
ASSETS = ("BTC", "ETH")
PRODUCTION_ACTIVATION = False   # level 3 is disabled by design; a CHECK constraint in the database enforces it too

# Central Intelligence inputs, as read from its own ledger. Category follows the spec's compatibility vocabulary.
DIRECTIONAL, VOLATILITY, REGIME_CTX, RISK_CTX, TRANSITION, FILTER, UNSUPPORTED = (
    "DIRECTIONAL_PREDICTOR", "VOLATILITY_PREDICTOR", "REGIME_CONTEXT", "RISK_CONTEXT", "TRANSITION_PREDICTOR", "DECISION_FILTER", "UNSUPPORTED")
MEMBERS = {
    "price": dict(family="ml", source="trackb-ml", category=DIRECTIONAL),
    "activity": dict(family="ml", source="trackb-ml", category=DIRECTIONAL),
    "combined": dict(family="ml", source="trackb-ml", category=DIRECTIONAL),
    "structure": dict(family="structure", source="trackb-structure", category=DIRECTIONAL),
    "levels": dict(family="structure", source="trackb-structure", category=DIRECTIONAL),
    "volume_reference": dict(family="structure", source="trackb-structure", category=DIRECTIONAL),
}
FAMILIES = ("ml", "structure")
TARGET = "up: close of slot i+2 above its open (4h, shared by every member)"

# Eligibility statuses (spec section 9)
ELIGIBLE, LIMITED, NEW_MODEL, STALE, MISSING, INCOMPAT_T, INCOMPAT_H, BLOCKED, RESEARCH_ONLY, REHAB, INACTIVE = (
    "ELIGIBLE", "LIMITED_EVIDENCE", "NEW_MODEL", "STALE_PREDICTION", "MISSING_PREDICTION", "INCOMPATIBLE_TARGET",
    "INCOMPATIBLE_HORIZON", "INTEGRITY_BLOCKED", "RESEARCH_ONLY", "UNDER_REHABILITATION", "INACTIVE")

# Verdicts (spec section 29)
V_INSUFFICIENT, V_HIST_ONLY, V_SHADOW, V_NONE, V_PRED, V_FIN, V_CAL, V_DEGRADED, V_INCONCLUSIVE, V_INTEGRITY, V_ACCEPTED, V_REJECTED = (
    "INSUFFICIENT_EVIDENCE", "HISTORICAL_IMPROVEMENT_ONLY", "SHADOW_TESTING", "NO_MEASURABLE_IMPROVEMENT", "PREDICTIVE_IMPROVEMENT",
    "FINANCIAL_IMPROVEMENT", "CALIBRATION_IMPROVEMENT", "DEGRADED", "INCONCLUSIVE", "INTEGRITY_FAILURE", "RESEARCH_ACCEPTED", "RESEARCH_REJECTED")
TERMINAL = (V_NONE, V_DEGRADED, V_REJECTED, V_ACCEPTED, V_INTEGRITY)

DISAGREEMENT = ("STRONG_AGREEMENT", "MODERATE_AGREEMENT", "MIXED", "HIGH_DISAGREEMENT", "EXTREME_DISAGREEMENT", "INSUFFICIENT_MODELS")
DETERIORATION = ("STABLE", "IMPROVING", "WATCHLIST", "DECLINING", "DEGRADED", "RECOVERING", "INSUFFICIENT_EVIDENCE", "INTEGRITY_BLOCKED")
PROVENANCE = ("AUTONOMOUS", "MANUAL", "MANUALLY_ASSISTED", "UNKNOWN")

RESOURCES = dict(max_loadavg_per_cpu=0.75, min_free_disk_mb=1024, min_free_mem_mb=400, max_runtime_s=240)

# Only these approved families of weighting policy exist. The engine can instantiate configurations from the frozen grids;
# it cannot create new code paths, run generated code or install anything.
APPROVED_KINDS = ("central_replica", "equal_member", "equal_family", "long_term", "recency", "reliability", "diversity", "online_hedge", "hybrid",
                  "stacking", "regime_conditioned")
EXTENSION_KINDS = ("stacking", "regime_conditioned")   # separate challenger lane; see extensions_v1.json budget


def dump(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False, default=str)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def load_protocol(path=None):
    raw = Path(path or PROTOCOL_FILE).read_bytes()
    return json.loads(raw), sha(raw)


_EXT = {}


def load_extensions(path=None):
    """Frozen extension parameters (stacking, regime, diagnostics, net paper). Cached; the file is hashed and recorded like the protocol."""
    key = str(path or EXTENSIONS_FILE)
    if key not in _EXT:
        raw = Path(key).read_bytes()
        _EXT[key] = (json.loads(raw), sha(raw))
    return _EXT[key]


class Paths:
    """Runtime layout. Source stays in git; mutable state lives under root and is never committed."""

    def __init__(self, root, home=None):
        self.root = Path(root)
        self.home = Path(home) if home else self.root.parent
        self.state = self.root / "state"
        self.db = self.state / "weighting.db"
        self.locks = self.root / "locks"
        self.logs = self.root / "logs"
        self.artifacts = self.root / "artifacts"
        self.reports = self.root / "reports"
        self.publish = self.home / "jev-lab" / "research" / "runtime" / "weighting"
        # protected sources (read-only)
        self.central_ledger = self.home / "central-lab" / "state" / "ledger.db"
        # Central's own settlement code and the public feeds it settles on. Read-only: net paper performance reuses Central's mechanics.
        self.central_code = self.home / "central-lab"
        self.paper_feed_db = self.home / "paper-feed" / "state" / "feed.db"
        self.books_db = self.home / "market-archive" / "state" / "events.db"
        # optional inputs published by sibling engines; absence is a normal, recorded fallback
        self.regime_dir = self.home / "jev-lab" / "research" / "runtime" / "regime"
        self.rehab_dir = self.home / "jev-lab" / "research" / "runtime" / "rehabilitation"
        self.attribution_dir = self.home / "jev-lab" / "research" / "runtime" / "attribution"

    def protected(self):
        return [self.central_ledger, self.paper_feed_db, self.books_db]

    def ensure(self):
        for p in (self.state, self.locks, self.logs, self.artifacts, self.reports, self.publish):
            p.mkdir(parents=True, exist_ok=True)
