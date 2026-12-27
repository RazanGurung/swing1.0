"""Configuration, the frozen protocol and every hard limit of the Autonomous Leverage Exploration engine.

ISOLATED RESEARCH ONLY / NO PRIMARY PORTFOLIO INFLUENCE / MAXIMUM LEVERAGE 20x. The engine has no exchange client, no key and no write path to Central or Fusion."""
import hashlib
import json
import math
from pathlib import Path

SOFTWARE_VERSION = "leverage-engine-0.1.0"
MODE = "ISOLATED_RESEARCH_ONLY"
BANNER = "ISOLATED RESEARCH ONLY / NO PRIMARY PORTFOLIO INFLUENCE / MAXIMUM LEVERAGE 20x"
MAX_LEVERAGE = 20
B = 14_400_000
H = 3_600_000
ASSETS = ("BTC", "ETH")
SCHEMA = 1
HERE = Path(__file__).resolve().parent

# Lifecycle separation: research success alone never gives an alternative trading authority.
STAGES = ("EXPLORATION_ONLY", "HISTORICAL_RESEARCH", "PROSPECTIVE_SHADOW", "CHALLENGER_EVALUATION", "INDEPENDENTLY_VALIDATED", "ELIGIBLE_FOR_FUTURE_INTEGRATION")
EVIDENCE = ("CONFIRMED_SIMULATION", "POSITION_SPECIFIC_ESTIMATE", "PARTIAL_EVIDENCE", "UNRESOLVED", "INFEASIBLE", "MISSING_MARKET_DATA")
LEARNABLE = frozenset({"CONFIRMED_SIMULATION", "POSITION_SPECIFIC_ESTIMATE"})
CONFIRMABLE = frozenset({"CONFIRMED_SIMULATION"})
CATEGORIES = {"A": "PRIMARY_COMPATIBLE", "B": "EXPANDED_ISOLATED", "C": "EQUAL_RISK", "D": "STRESS"}
FAMILIES = ("GRID", "FIXED_MARGIN", "FIXED_NOTIONAL", "EQUAL_RISK", "DIRECTIONAL")
MISTAKE_KINDS = ("UNDERLEVERAGE", "OVERLEVERAGE", "MARGIN_TOO_LARGE", "MARGIN_TOO_SMALL", "AVOIDABLE_LIQUIDATION", "UNNECESSARY_TRADE", "MISSED_TRADE")


class LeverageError(ValueError):
    pass


def check_leverage(value, allow_zero=False):
    """An int in 1..20 (0..20 with allow_zero). Invalid values are rejected, never clamped or rounded into range."""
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
    if n == 0 and not allow_zero:
        raise LeverageError("a position needs leverage of at least 1")
    return n


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(obj, n=32):
    return hashlib.sha256(canonical(obj).encode()).hexdigest()[:n]


def protocol_text():
    return (HERE / "protocols" / "protocol_v1.json").read_bytes().replace(b"\r\n", b"\n")


def load_protocol():
    text = protocol_text()
    p = json.loads(text)
    h = p["hard_limits"]
    if h["max_leverage"] != MAX_LEVERAGE or h["production_activation"] or h["real_funds"] or h["control_over_primary"]:
        raise LeverageError("the protocol loosens a hard limit")
    g = p["grid"]
    for lv in list(g["leverages"]) + list(g["directional"]["leverages"]):
        check_leverage(lv)
    if sorted(set(g["leverages"])) != list(range(1, 21)):
        raise LeverageError("the exploration grid must cover every integer leverage from 1 to 20")
    for k, v in p["policies"].items():
        for name, (lo, hi) in p["learning"]["bounds"].items():
            if name in v and not lo <= v[name] <= hi:
                raise LeverageError(f"policy {k} parameter {name} is outside its approved bounds")
    return p, hashlib.sha256(text).hexdigest()


def margin_grid(proto):
    """The versioned margin candidates: the absolute list and the portfolio-relative list (against the reference equity), de-duplicated to the cent."""
    g, ref = proto["grid"], proto["account"]["reference_equity_usd"]
    vals = {round(float(x), 2) for x in g["margin_usd"]} | {round(ref * float(x), 2) for x in g["margin_pct_of_reference"]}
    return sorted(v for v in vals if g["min_margin_usd"] <= v <= g["max_margin_usd"])


class Paths:
    def __init__(self, root, home=None):
        self.root = Path(root)
        self.home = Path(home) if home else self.root.parent
        self.state = self.root / "state"
        self.db = self.state / "leverage.db"
        self.evaluator_db = self.state / "evaluator.db"
        self.locks, self.logs, self.artifacts, self.reports, self.backups = (self.root / n for n in ("locks", "logs", "artifacts", "reports", "backups"))
        rt = self.home / "jev-lab" / "research" / "runtime"
        self.runtime, self.publish = rt, rt / "leverage-intelligence"
        # read-only sources
        self.central_dir = self.home / "central-lab"
        self.central_ledger = self.central_dir / "state" / "ledger.db"
        self.fusion_db = self.home / "fusion-lab" / "state" / "fusion.db"
        self.feed_db = self.home / "paper-feed" / "state" / "feed.db"
        self.books_db = self.home / "market-archive" / "state" / "events.db"
        self.fusion_snapshots = rt / "fusion"
        self.regime_snapshots = rt / "regime"

    def ensure(self):
        for p in (self.state, self.locks, self.logs, self.artifacts, self.reports, self.backups, self.publish):
            p.mkdir(parents=True, exist_ok=True)
