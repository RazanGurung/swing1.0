"""Constants, the hard leverage ceiling and the runtime layout of the entry/exit intelligence engine. SHADOW RESEARCH ONLY.

The 20x ceiling is a constant of the program (simulation.limits), not a setting, and is enforced at every layer: policy validation, position spec, database
CHECK constraints, simulated portfolios and integration output. Invalid leverage is rejected, never clamped."""
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from simulation.limits import MAX_LEVERAGE, LeverageError, check_leverage  # noqa: E402,F401

SOFTWARE_VERSION = "execution-engine-0.1.0"
PROTOCOL_FILE = HERE / "protocols" / "protocol_v1.json"
B = 14_400_000                      # one 4h Central slot
HOLD = 2 * B                        # Central closes every paper position at the 8h forecast horizon unless its risk stop fires first
ASSETS = ("BTC", "ETH")
PRODUCTION_ACTIVATION = False
MODE = "SHADOW_ONLY"
PROVENANCE = ("AUTONOMOUS", "MANUAL", "MANUALLY_ASSISTED", "UNKNOWN")
RESOURCES = dict(max_loadavg_per_cpu=0.75, min_free_disk_mb=1024, min_free_mem_mb=400, max_runtime_s=240)
ENTRY_ACTIONS = ("ENTER_NOW", "WAIT_FOR_CONFIRMATION", "WAIT_FOR_PULLBACK", "WAIT_FOR_BREAKOUT", "WAIT_FOR_RETEST", "WAIT_FOR_VOLATILITY_STABILIZATION",
                 "WAIT_FOR_BETTER_LIQUIDITY", "REDUCE_INITIAL_POSITION", "STAGED_ENTRY", "SKIP_TRADE")
EVIDENCE = ("EARLY_OBSERVATION", "PRELIMINARY_PATTERN", "HISTORICAL_SUPPORT", "PROSPECTIVE_TESTING", "INSUFFICIENT_EVIDENCE", "NO_CONFIRMED_IMPROVEMENT",
            "CONFIRMED_IMPROVEMENT", "DEGRADED", "REJECTED", "INTEGRITY_FAILURE")
CONCLUSIONS = ("INSUFFICIENT_EVIDENCE", "NO_CONFIRMED_IMPROVEMENT", "ORIGINAL_ENTRY_POLICY_SUPERIOR", "ORIGINAL_EXIT_POLICY_SUPERIOR",
               "ADAPTIVE_EXECUTION_UNDERPERFORMING", "POSITION_SIMULATION_INCOMPLETE", "EXECUTION_IMPROVEMENT_CONFIRMED")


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
    def __init__(self, root, home=None):
        self.root = Path(root)
        self.home = Path(home) if home else self.root.parent
        self.state = self.root / "state"
        self.db = self.state / "execution.db"
        self.locks = self.root / "locks"
        self.logs = self.root / "logs"
        self.artifacts = self.root / "artifacts"
        self.reports = self.root / "reports"
        self.publish = self.home / "jev-lab" / "research" / "runtime" / "execution-intelligence"
        self.central_ledger = self.home / "central-lab" / "state" / "ledger.db"
        self.central_code = self.home / "central-lab"
        self.paper_feed_db = self.home / "paper-feed" / "state" / "feed.db"
        self.books_db = self.home / "market-archive" / "state" / "events.db"
        rt = self.home / "jev-lab" / "research" / "runtime"
        self.regime_dir = rt / "regime"
        self.risk_dir = rt / "risk-intelligence"
        self.weighting_dir = rt / "weighting"
        self.attribution_dir = rt / "attribution"
        self.rehab_dir = rt / "rehabilitation"

    def protected(self):
        return [self.central_ledger, self.paper_feed_db, self.books_db]

    def ensure(self):
        for p in (self.state, self.locks, self.logs, self.artifacts, self.reports, self.publish):
            p.mkdir(parents=True, exist_ok=True)
