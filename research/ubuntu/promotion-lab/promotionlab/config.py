"""Constants, frozen protocol and layout of the promotion controller. AUTONOMOUS PAPER RESEARCH ONLY.

The controller reads every research database read-only, owns exactly one database of its own, and influences Fusion only by writing validated request files that Fusion's
own receiver judges. It cannot edit a policy, lower a gate, raise the 20x ceiling, enable real trading or touch Track A."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
SOFTWARE_VERSION = "promotion-engine-0.1.0"
PROTOCOL_FILE = LAB / "protocols" / "promotion_protocol_v1.json"
MAX_LEVERAGE = 20
BANNER = "AUTONOMOUS PAPER RESEARCH ONLY / NO REAL FUNDS / FUSION PAPER POLICY ONLY / DISABLED UNTIL EXPLICITLY ACTIVATED"
HOUR_MS = 3_600_000
DAY_MS = 24 * HOUR_MS
WEEK_MS = 7 * DAY_MS

# The floors below are checked against the protocol file at load time: a protocol that weakens any of them is refused, whoever wrote it.
FLOORS = dict(min_matched=100, min_prospective_weeks=16, min_post_promotion_matched=30)


class ProtocolError(ValueError):
    pass


def dump(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def digest(obj):
    return sha(dump(obj).encode())


def load_protocol(path=None):
    raw = Path(path or PROTOCOL_FILE).read_bytes().replace(b"\r\n", b"\n")
    p = json.loads(raw)
    h = p["hard_limits"]
    if h["max_leverage"] != MAX_LEVERAGE or h["real_trading"] is not False or h["track_a_protected"] is not True or h["default_mode"] != "OBSERVE_ONLY":
        raise ProtocolError("the protocol may not change the leverage ceiling, enable real trading, unprotect Track A or change the default mode")
    pr = p["promotion"]
    if pr["min_matched"] < FLOORS["min_matched"] or pr["min_prospective_weeks"] < FLOORS["min_prospective_weeks"] or pr["required_conclusion"] != "VALIDATED_IMPROVEMENT":
        raise ProtocolError("the protocol may not reduce the independent promotion requirements (100 matched opportunities, 16 prospective weeks, VALIDATED_IMPROVEMENT)")
    if p["monitoring"]["min_post_promotion_matched"] < FLOORS["min_post_promotion_matched"]:
        raise ProtocolError("post-promotion monitoring may not accept fewer than 30 matched decisions")
    if pr["request_validity_hours"] > 24:
        raise ProtocolError("a request may be valid for at most 24 hours")
    if set(p["modes"]) != set(p["mode_permissions"]) or p["mode_permissions"]["OBSERVE_ONLY"]["authorise"] or p["mode_permissions"]["SHADOW_ONLY"]["authorise"]:
        raise ProtocolError("observe, recommend and shadow modes can never authorise")
    return p, sha(raw)


class Paths:
    """Everything the controller may touch. Read-only sources first, then its own writable directories."""

    def __init__(self, root, home=None):
        self.root = Path(root)
        self.home = Path(home) if home else self.root.parent
        self.state = self.root / "state"
        self.db = self.state / "promotion.db"
        self.locks, self.logs, self.reports = self.root / "locks", self.root / "logs", self.root / "reports"
        rt = self.home / "jev-lab" / "research" / "runtime"
        self.runtime = rt
        self.publish = rt / "promotion"
        self.evolution_inbox = rt / "promotion" / "research-inbox"   # follow-up proposals written by the closed-loop package; Fusion reads this directory through its own receiver contract
        self.requests = rt / "promotion" / "requests"             # read by Fusion's receiver; written only by this controller
        self.mode_file = self.state / "mode.json"
        # read-only sources
        self.fusion_code = self.home / "fusion-lab" / "current"            # the DEPLOYED code, used read-only to run Fusion's own decision-path analysis
        self.economics_code = self.home / "economics-lab" / "current"      # the deployed calibration implementation, read-only
        self.replay_code = self.home / "replay-lab" / "current"            # the deployed historical replay engine, read-only; the autonomous executor runs it in isolated work folders under this lab's own state
        self.experiments_dir = self.state / "experiments"
        self.questions_json = rt / "decision-evaluation" / "questions.json"   # Decision Evaluation's published research questions (read-only)
        self.rehabilitation_db = self.home / "rehabilitation-lab" / "state" / "rehabilitation.db"
        self.decision_evaluation_db = self.home / "decision-evaluation" / "state" / "evaluation.db"      # read-only: the integrity audit counts its revisions
        self.leverage_db = self.home / "leverage-lab" / "state" / "leverage.db"                          # read-only
        self.leverage_flag = self.state / "leverage_intake.enabled"                                      # operator switch: while absent, leverage research is not read as findings at all
        self.leverage_summary = rt / "leverage-intelligence" / "summary.json"                            # what the leverage engine PUBLISHES (the audit compares it with the database)
        self.fusion_db = self.home / "fusion-lab" / "state" / "fusion.db"
        self.evaluator_db = self.home / "fusion-lab" / "state" / "evaluator.db"
        self.inbox_dir = rt / "decision-evaluation" / "research-inbox"
        self.bridge_db = self.home / "depth-evidence-v1" / "state" / "bridge.sqlite"
        self.replay_dir = rt / "replay"
        self.central_ledger = self.home / "central-lab" / "state" / "ledger.db"
        self.track_a_marker = self.home / "jev-lab" / "verification" / "report.json"

    def ensure(self):
        for p in (self.state, self.locks, self.logs, self.reports, self.publish, self.evolution_inbox):
            p.mkdir(parents=True, exist_ok=True)
