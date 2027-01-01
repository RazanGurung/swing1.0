"""Constants and runtime layout of the Market Regime Intelligence engine (MRI). SHADOW RESEARCH ONLY.

MRI never places an order, never changes Central's decisions, weights, leverage or sizing and never writes to any database it does not own. The only
files it writes are its own state/artifacts/reports and the atomic snapshots in its publish folder."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOFTWARE_VERSION = "regime-engine-0.1.0-vol1"
PROTOCOL_FILE = HERE / "protocols" / "protocol_v1.json"
MODE = "SHADOW_ONLY"
PRODUCTION_ACTIVATION = False
MAX_LEVERAGE = 20                    # MRI never produces a leverage; the ceiling is stated so a consumer test can assert it is never exceeded
B = 14_400_000
ASSETS = ("BTC", "ETH")
RESOURCES = dict(max_loadavg_per_cpu=0.75, min_free_disk_mb=1024, min_free_mem_mb=400, max_runtime_s=240)
PROVENANCE = ("PROSPECTIVE", "HISTORICAL_RECONSTRUCTION")
STATUSES = ("INSUFFICIENT_EVIDENCE", "COLLECTING_EVIDENCE", "NO_MEASURABLE_IMPROVEMENT", "INCONCLUSIVE", "IMPROVING", "DETERIORATING", "VALIDATED_IMPROVEMENT")


def dump(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def load_protocol(path=None):
    raw = Path(path or PROTOCOL_FILE).read_bytes()
    proto = json.loads(raw)
    if proto["hard_limits"]["max_leverage"] != MAX_LEVERAGE or proto["hard_limits"]["production_activation"] is not False:
        raise ValueError("the protocol may not change the leverage ceiling or enable production activation")
    return proto, sha(raw)


def regime_names(proto):
    t = proto["taxonomy"]
    names = [f"{d}_{v}" for d in t["directions"] for v in t["volatility"]]
    return names + [t["unknown"]]


class Paths:
    def __init__(self, root, home=None):
        self.root = Path(root)
        self.home = Path(home) if home else self.root.parent
        self.state = self.root / "state"
        self.db = self.state / "regime.db"
        self.locks = self.root / "locks"
        self.logs = self.root / "logs"
        self.artifacts = self.root / "artifacts"
        self.reports = self.root / "reports"
        rt = self.home / "jev-lab" / "research" / "runtime"
        self.runtime = rt
        self.publish = rt / "regime"
        # Read-only sources. MRI reuses the existing candle store and never creates a candle database of its own.
        self.market_db = self.home / "jev-lab" / "research" / "storage" / "jev_market.db"
        self.central_ledger = self.home / "central-lab" / "state" / "ledger.db"
        self.weighting_db = self.home / "weighting-lab" / "state" / "weighting.db"
        self.risk_dir, self.weighting_dir, self.rehab_dir = rt / "risk-intelligence", rt / "weighting", rt / "rehabilitation"
        self.execution_dir = rt / "execution-intelligence"

    def protected(self):
        return [self.market_db, self.central_ledger, self.weighting_db]

    def ensure(self):
        for p in (self.state, self.locks, self.logs, self.artifacts, self.reports, self.publish):
            p.mkdir(parents=True, exist_ok=True)
