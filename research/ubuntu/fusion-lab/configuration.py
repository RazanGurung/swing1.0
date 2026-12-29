"""Constants and runtime layout of the Central Decision Fusion engine. AUTONOMOUS PAPER TRADING ONLY.

Fusion owns an isolated paper portfolio. It never places a real order, never changes the existing Central portfolio, never writes to a database it does not own
and never exceeds 20x leverage. The only files it writes are its own state/artifacts/reports and the atomic snapshots in its publish folder."""
import hashlib
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOFTWARE_VERSION = "fusion-engine-0.1.0"
PROTOCOL_FILE = HERE / "protocols" / "protocol_v1.json"
MODE = "AUTONOMOUS_PAPER_ONLY"
PRODUCTION_ACTIVATION = False
MAX_LEVERAGE = 20
B = 14_400_000
ASSETS = ("BTC", "ETH")
BANNER = "AUTONOMOUS PAPER TRADING ONLY / NO REAL FUNDS / NO CONTROL OVER EXISTING CENTRAL"
EVIDENCE_CLASSES = ("HISTORICAL_RECONSTRUCTION", "BACKTEST", "WALK_FORWARD", "PROSPECTIVE_SHADOW", "FUSION_PAPER", "INDEPENDENTLY_VALIDATED")
PORTFOLIO_KINDS = ("PRIMARY", "FROZEN", "CHALLENGER", "ABLATION")
MISTAKE_CATEGORIES = ("DIRECTIONAL", "MARKET_CONDITION", "ENTRY", "RISK", "EXIT", "OPPORTUNITY", "INFRASTRUCTURE")
CONCLUSIONS = ("INSUFFICIENT_EVIDENCE", "COLLECTING_EVIDENCE", "COMPARABLE", "INCONCLUSIVE", "FUSION_UNDERPERFORMING", "FUSION_OUTPERFORMING", "VALIDATED_IMPROVEMENT")
ENGINES = ("regime", "rehabilitation", "weighting", "risk", "execution")
APPROVED_EXITS = ("central", "risk_budget", "hybrid")


class LeverageError(ValueError):
    pass


def check_leverage(value, allow_zero=True):
    """An int in 0..20 (1..20 when allow_zero is False) or LeverageError. Never clamps, never rounds."""
    if isinstance(value, bool) or value is None:
        raise LeverageError(f"leverage must be a number, got {value!r}")
    if isinstance(value, float):
        if not math.isfinite(value) or value != int(value):
            raise LeverageError(f"leverage must be a finite whole number, got {value!r}")
        value = int(value)
    if not isinstance(value, int):
        raise LeverageError(f"leverage must be an integer, got {type(value).__name__}")
    if value < 0 or value > MAX_LEVERAGE:
        raise LeverageError(f"leverage {value} is outside 0..{MAX_LEVERAGE}")
    if value == 0 and not allow_zero:
        raise LeverageError("a position needs leverage of at least 1")
    return value


def dump(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def load_protocol(path=None):
    raw = Path(path or PROTOCOL_FILE).read_bytes().replace(b"\r\n", b"\n")
    proto = json.loads(raw)
    h = proto["hard_limits"]
    if h["max_leverage"] != MAX_LEVERAGE or h["production_activation"] is not False or h["real_funds"] is not False or h["control_over_central"] is not False:
        raise ValueError("the protocol may not change the leverage ceiling, enable production activation, real funds or control over Central")
    if max(proto["decision"]["leverage_candidates"]) > MAX_LEVERAGE or min(proto["decision"]["leverage_candidates"]) < 0:
        raise ValueError("leverage candidates outside 0..20")
    return proto, sha(raw)


class Paths:
    def __init__(self, root, home=None):
        self.root = Path(root)
        self.home = Path(home) if home else self.root.parent
        self.state = self.root / "state"
        self.db = self.state / "fusion.db"
        self.evaluator_db = self.state / "evaluator.db"
        self.locks, self.logs, self.artifacts, self.reports = self.root / "locks", self.root / "logs", self.root / "artifacts", self.root / "reports"
        rt = self.home / "jev-lab" / "research" / "runtime"
        self.runtime, self.publish = rt, rt / "fusion"
        # read-only sources
        self.central_dir = self.home / "central-lab"
        self.central_ledger = self.central_dir / "state" / "ledger.db"
        self.ml_db = self.home / "trackb-ml" / "state" / "research.sqlite"
        self.structure_db = self.home / "trackb-structure" / "state" / "structure.sqlite"
        self.feed_db = self.home / "paper-feed" / "state" / "feed.db"
        self.books_db = self.home / "market-archive" / "state" / "events.db"
        self.knowledge_policy = self.home / "knowledge-lab" / "state" / "public" / "policy.json"
        self.engine_dirs = dict(regime=rt / "regime", rehabilitation=rt / "rehabilitation", weighting=rt / "weighting", risk=rt / "risk-intelligence", execution=rt / "execution-intelligence")
        self.registry_dir = rt / "registry"
        self.promotion_requests_dir = rt / "promotion" / "requests"        # written only by the promotion controller; validated by receiver.py
        self.inbox_dir = rt / "decision-evaluation" / "research-inbox"      # read-only proposals published by the Decision Evaluation engine
        self.economics_inbox_dir = rt / "economics" / "research-inbox"      # read-only proposals published by the Economics engine (same contract, same review)
        self.evolution_inbox_dir = rt / "promotion" / "research-inbox"      # read-only follow-up proposals published by the promotion controller's closed-loop package (same contract, same review)

    def ensure(self):
        for p in (self.state, self.locks, self.logs, self.artifacts, self.reports, self.publish):
            p.mkdir(parents=True, exist_ok=True)
