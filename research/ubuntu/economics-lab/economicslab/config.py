"""Frozen protocol, floors and paths. A protocol that weakens a floor is refused at load; the first accepted file is recorded by digest and any later change is refused."""
import hashlib
import json
from pathlib import Path

PROTOCOL_PATH = Path(__file__).resolve().parent.parent / "protocols" / "economics_protocol_v1.json"
MAX_LEVERAGE = 20
FLOORS = {"promotion_min_matched": 100, "promotion_min_weeks": 16}
TRACK_A_END_MS = 1798737840799          # 2026-12-31T17:24:00.799Z; the date alone never authorises activation


class ProtocolError(Exception):
    pass


def load_protocol(path=None):
    p = Path(path or PROTOCOL_PATH)
    raw = p.read_bytes()
    doc = json.loads(raw)
    hl = doc.get("hard_limits", {})
    if hl.get("max_leverage") != MAX_LEVERAGE or hl.get("real_trading") is not False or hl.get("default_mode") != "OBSERVE_ONLY" or hl.get("primary_portfolio_changes") is not False:
        raise ProtocolError("hard limits cannot be changed: 20x ceiling, no real trading, OBSERVE_ONLY default, primary portfolio untouched")
    ev = doc.get("evaluation", {})
    for k, floor in FLOORS.items():
        if not isinstance(ev.get(k), (int, float)) or ev[k] < floor:
            raise ProtocolError(f"{k} may never be below {floor}")
    if not doc.get("evidence", {}).get("never_combined") or not doc["evidence"].get("historical_never_prospective"):
        raise ProtocolError("evidence classes must stay separate and historical evidence must never count as prospective")
    return doc, hashlib.sha256(raw).hexdigest()


class Paths:
    def __init__(self, root, home=None):
        self.root = Path(root)
        self.home = Path(home) if home else self.root.parent
        self.state, self.locks, self.logs, self.reports = (self.root / n for n in ("state", "locks", "logs", "reports"))
        self.db = self.state / "economics.db"
        self.publish = self.home / "jev-lab" / "research" / "runtime" / "economics"
        self.requests = self.home / "jev-lab" / "research" / "runtime" / "promotion" / "requests"
        self.inbox = self.home / "jev-lab" / "research" / "runtime" / "decision-evaluation" / "research-inbox"
        self.fusion_db = self.home / "fusion-lab" / "state" / "fusion.db"
        self.evaluator_db = self.home / "fusion-lab" / "state" / "evaluator.db"
        self.leverage_db = self.home / "leverage-lab" / "state" / "leverage.db"
        self.history_dir = self.home / "jev-lab" / "history"
        self.replay_dir = self.home / "jev-lab" / "research" / "runtime" / "replay"

    def ensure(self):
        for d in (self.state, self.locks, self.logs, self.reports, self.publish):
            d.mkdir(parents=True, exist_ok=True)
