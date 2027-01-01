"""Configuration, the frozen protocol and the hard limits of the Autonomous Decision Evaluation and Evolution Engine (DEEE).

READ-ONLY on every other engine. The engine has no exchange client and no write path to Central, Fusion, the leverage engine or any portfolio. It reads their immutable records,
evaluates every eligible decision (taken, rejected or unresolved) and publishes evidence, research questions and correction proposals. Maximum leverage 20x."""
import hashlib
import json
from pathlib import Path

SOFTWARE_VERSION = "decision-evaluation-0.1.0"
MODE = "READ_ONLY_EVALUATION"
BANNER = "READ-ONLY EVALUATION / NO PRIMARY PORTFOLIO INFLUENCE / MAXIMUM LEVERAGE 20x"
MAX_LEVERAGE = 20
B = 14_400_000
SCHEMA = 1
HERE = Path(__file__).resolve().parent

LIFECYCLE = ("REGISTERED", "AWAITING_OUTCOME", "AWAITING_EXECUTION_EVIDENCE", "READY_FOR_EVALUATION", "UNDER_EVALUATION", "EVALUATED", "PARTIALLY_EVALUATED", "UNRESOLVED", "EXCLUDED_WITH_REASON")
FINAL = frozenset({"EVALUATED", "UNRESOLVED", "EXCLUDED_WITH_REASON"})
FINANCIAL = ("PROFIT", "LOSS", "BREAK_EVEN", "MISSED_PROFIT", "AVOIDED_LOSS", "UNRESOLVED")
QUALITY = ("SUPPORTED_BY_AVAILABLE_EVIDENCE", "QUESTIONABLE", "PROCESS_VIOLATION", "RECURRING_WEAKNESS", "INSUFFICIENT_EVIDENCE")
ALT_OUTCOME = ("AVOIDED_LOSS", "MISSED_PROFIT", "FINANCIALLY_NEUTRAL", "INFEASIBLE_ALTERNATIVE", "INSUFFICIENT_EVIDENCE", "UNRESOLVED")
CONCLUSIONS = ("INSUFFICIENT_EVIDENCE", "NO_DEMONSTRATED_ADVANTAGE", "INCONCLUSIVE", "POTENTIAL_REPEATABLE_ADVANTAGE", "INDEPENDENTLY_VALIDATED", "DETERIORATING")
ROOT_CAUSES = ("FORECAST_DIRECTION", "FORECAST_CALIBRATION", "MODEL_SELECTION", "MODEL_WEIGHTING", "MARKET_REGIME", "EXPECTED_MOVE_ESTIMATE", "COST_ESTIMATION", "PROBABILITY_SHRINKAGE",
               "DISAGREEMENT_PENALTY", "TRADE_ELIGIBILITY", "CAPITAL_ALLOCATION", "LEVERAGE", "MARGIN", "ENTRY_TIMING", "EXIT_TIMING", "FUNDING", "LIQUIDATION", "MARKET_DATA_QUALITY",
               "INFRASTRUCTURE", "UNEXPLAINED")
LEARNABLE_EVIDENCE = frozenset({"CONFIRMED_SIMULATION", "POSITION_SPECIFIC_ESTIMATE", "POSITION_SPECIFIC_SIMULATION", "PROSPECTIVE_SIMULATION", "CENTRAL_PAPER", "FUSION_PAPER"})
PROVENANCE = ("HISTORICAL_RECONSTRUCTION", "BACKTEST", "WALK_FORWARD", "PROSPECTIVE_SHADOW", "ISOLATED_PAPER", "INDEPENDENTLY_VALIDATED", "UNRESOLVED")
PROTOCOL_FILE = HERE / "protocols" / "protocol_v1.json"


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def digest(obj, n=24):
    return hashlib.sha256(canonical(obj).encode()).hexdigest()[:n]


def load_protocol(path=None):
    raw = Path(path or PROTOCOL_FILE).read_bytes().replace(b"\r\n", b"\n")
    p = json.loads(raw)
    hl = p["hard_limits"]
    if hl["max_leverage"] != MAX_LEVERAGE or hl["production_activation"] is not False or hl["real_funds"] is not False or hl["control_over_primary"] is not False or not hl["read_only_sources"]:
        raise ValueError("protocol hard limits differ from the code's hard limits")
    p["_sha256"] = hashlib.sha256(raw).hexdigest()
    return p


class Paths:
    """Everything is under the engine's own root, except the READ-ONLY sources and the publish folder."""

    def __init__(self, root, home=None):
        self.root = Path(root)
        self.home = Path(home) if home else self.root.parent
        self.state, self.locks, self.artifacts, self.logs = (self.root / n for n in ("state", "locks", "artifacts", "logs"))
        self.db = self.state / "evaluation.db"
        self.publish = self.home / "jev-lab" / "research" / "runtime" / "decision-evaluation"
        self.fusion_db = self.home / "fusion-lab" / "state" / "fusion.db"
        self.fusion_eval_db = self.home / "fusion-lab" / "state" / "evaluator.db"
        self.leverage_db = self.home / "leverage-lab" / "state" / "leverage.db"
        self.central_ledger = self.home / "central-lab" / "state" / "ledger.db"

    def ensure(self):
        for p in (self.state, self.locks, self.artifacts, self.logs, self.publish):
            p.mkdir(parents=True, exist_ok=True)
