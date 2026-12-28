"""Constants and layout of the Historical Market Replay engine. HISTORICAL RESEARCH ONLY.

The replay engine owns its own state directory and nothing else. It reads the canonical market stores through read-only connections, never copies a candle, book or
funding row, never writes to a production database, never changes a live decision and never exceeds 20x leverage."""
import hashlib
import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
SOFTWARE_VERSION = "replay-engine-0.1.0"
PROTOCOL_FILE = LAB / "protocols" / "replay_protocol_v1.json"
MODE = "HISTORICAL_RESEARCH_ONLY"
MAX_LEVERAGE = 20
BAR_MS = 14_400_000                              # the 4h decision bar
ASSETS = ("BTC", "ETH")
BANNER = "HISTORICAL RESEARCH / SIMULATED PORTFOLIOS / NOT LIVE PAPER TRADING / NO CONTROL OVER LIVE DECISIONS"

MIN_MS = 60_000
INTERVAL_MS = {"1m": MIN_MS, "5m": 5 * MIN_MS, "15m": 15 * MIN_MS, "30m": 30 * MIN_MS, "1h": 60 * MIN_MS, "2h": 120 * MIN_MS, "4h": 240 * MIN_MS,
               "8h": 480 * MIN_MS, "1d": 1440 * MIN_MS, "1w": 10080 * MIN_MS}
CALENDAR_INTERVALS = ("1M",)                       # month length varies, so open times are calendar dates, never a fixed step
ALL_INTERVALS = tuple(INTERVAL_MS) + CALENDAR_INTERVALS
WEEK_ANCHOR_MS = 0                                    # NATIVE weekly candles (the exchange, and the deployed archive) open on Thursday 00:00 UTC: 1970-01-01 is a Thursday. Never shifted.
MONDAY_WEEK_ANCHOR_MS = 4 * 86_400_000                # Monday calendar weeks exist only as DERIVED candles built from complete daily history (replaylab.derived), always labelled as such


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
    return hashlib.sha256(b if isinstance(b, bytes) else str(b).encode()).hexdigest()


def digest(obj):
    return sha(dump(obj).encode())


def iso(ms):
    return None if ms is None else datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_protocol(path=None):
    raw = Path(path or PROTOCOL_FILE).read_bytes().replace(b"\r\n", b"\n")
    proto = json.loads(raw)
    h = proto["hard_limits"]
    if (h["max_leverage"] != MAX_LEVERAGE or h["production_activation"] is not False or h["real_funds"] is not False
            or h["writes_to_production_databases"] is not False or h["control_over_live_decisions"] is not False or h["historical_research_only"] is not True):
        raise ValueError("the protocol may not change the leverage ceiling or enable production activation, real funds, production writes or control over live decisions")
    imp = proto["improvement"]
    if imp["min_independent_opportunities"] < 100 or imp["min_prospective_weeks_validated"] < 16:
        raise ValueError("the protocol may not lower the existing independent-validation minimums (100 independent opportunities, 16 prospective weeks)")
    if set(proto["event_order"]) != set(EVENT_ORDER):
        raise ValueError("the protocol's event order must list exactly the known event kinds")
    return proto, sha(raw)


EVENT_ORDER = ("MARKET_PUBLICATION", "OBSERVATION_AVAILABLE", "FORECAST", "DECISION_CUTOFF", "ORDER_SUBMISSION", "FILL_ELIGIBILITY", "FUNDING", "LIQUIDATION_CHECK",
               "POSITION_EXIT", "OUTCOME_MATURITY", "MODEL_LEARNING", "CORRECTION_EVALUATION")
EVENT_RANK = {k: i for i, k in enumerate(EVENT_ORDER)}


# ---- calendar-aware candle grid ---------------------------------------------------------------------------------------------------
def month_start(ms):
    d = datetime.fromtimestamp(ms / 1000, timezone.utc)
    return int(datetime(d.year, d.month, 1, tzinfo=timezone.utc).timestamp() * 1000)


def next_month(ms):
    d = datetime.fromtimestamp(ms / 1000, timezone.utc)
    y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    return int(datetime(y, m, 1, tzinfo=timezone.utc).timestamp() * 1000)


def grid_start(interval, ms):
    """Open time of the candle containing `ms`."""
    if interval == "1M":
        return month_start(ms)
    s = INTERVAL_MS[interval]
    if interval == "1w":
        return (ms - WEEK_ANCHOR_MS) // s * s + WEEK_ANCHOR_MS
    return ms // s * s


def next_open(interval, open_ms):
    return next_month(open_ms) if interval == "1M" else open_ms + INTERVAL_MS[interval]


def close_ms(interval, open_ms):
    """Last millisecond of the candle (the exchange's own `T` field)."""
    return next_open(interval, open_ms) - 1


def expected_opens(interval, first_ms, last_ms):
    """Every candle open time from the candle containing first_ms through the one containing last_ms, in order."""
    t = grid_start(interval, first_ms)
    end = grid_start(interval, last_ms)
    while t <= end:
        yield t
        t = next_open(interval, t)


def on_grid(interval, open_ms):
    return grid_start(interval, open_ms) == open_ms


class Paths:
    """`root` is the replay lab's own directory; every other path is a read-only source."""

    def __init__(self, root, home=None):
        self.root = Path(root)
        self.home = Path(home) if home else self.root.parent
        self.state = self.root / "state"
        self.db = self.state / "replay.db"
        self.checkpoints, self.experiments = self.state / "checkpoints", self.state / "experiments"
        self.locks, self.logs, self.reports = self.root / "locks", self.root / "logs", self.root / "reports"
        rt = self.home / "jev-lab" / "research" / "runtime"
        self.publish = rt / "replay"
        self.inbox_export = rt / "replay" / "prospective-inbox"          # a separate export; no production engine consumes it
        # read-only canonical stores (never copied)
        self.history_dir = self.home / "jev-lab" / "history"
        self.history_state = self.history_dir / "state"
        self.history_db = self.history_state / "history.sqlite"
        self.events_db = self.home / "market-archive" / "state" / "events.db"
        self.feed_db = self.home / "paper-feed" / "state" / "feed.db"
        self.central_dir = self.home / "central-lab"
        self.central_ledger = self.central_dir / "state" / "ledger.db"
        self.trackb_ml_dir, self.trackb_structure_dir = self.home / "trackb-ml", self.home / "trackb-structure"
        self.ml_db = self.home / "trackb-ml" / "state" / "research.sqlite"
        self.structure_db = self.home / "trackb-structure" / "state" / "structure.sqlite"
        self.recovered_db = Path(os.environ["REPLAY_RECOVERED_DB"]) if os.environ.get("REPLAY_RECOVERED_DB") else self.home / "hl-history-20261228" / "history.sqlite"
        self.fusion_db = self.home / "fusion-lab" / "state" / "fusion.db"

    def ensure(self):
        for p in (self.state, self.checkpoints, self.experiments, self.locks, self.logs, self.reports, self.publish):
            p.mkdir(parents=True, exist_ok=True)
