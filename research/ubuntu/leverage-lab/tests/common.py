"""Shared test scaffolding. Real-engine tests use a synthetic Ubuntu home produced by the REAL Fusion engine in a separate process (see fusion_world.py); fast unit tests inject
synthetic opportunities and settled results directly so accounting and learning can be checked exactly. Nothing here ever touches a real home directory."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
sys.path.insert(0, str(LAB))
import database as D  # noqa: E402
import engine as E  # noqa: E402
from configuration import B  # noqa: E402

H = 3_600_000
SLOT = 398
T0 = (SLOT + 2) * B                       # the target open of the last real slot
_BASE = {}


def base_home(slots=3):
    """A synthetic home with real Fusion decisions, built once per test process and copied for each user."""
    if slots not in _BASE:
        d = Path(tempfile.mkdtemp(prefix="lev-base-"))
        r = subprocess.run([sys.executable, "-W", "ignore", "-B", str(HERE / "fusion_world.py"), str(d / "home"), str(slots)], capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            raise RuntimeError("fusion world failed: " + r.stderr[-1500:])
        _BASE[slots] = d
    return _BASE[slots]


def copy_home(slots=3):
    src = base_home(slots)
    d = Path(tempfile.mkdtemp(prefix="lev-test-"))
    shutil.copytree(src / "home", d / "home")
    return d


def engine(tmp, now, **kw):
    return E.Engine(tmp / "home" / "leverage-lab", tmp / "home", clock=lambda: now, **kw)


def after_horizon(slot=SLOT):
    return (slot + 2) * B + 8 * H + 400_000


def decision_time(slot=SLOT, minutes=15):
    return B * (slot + 1) + minutes * 60_000 + 60_000


# ---- synthetic injection -----------------------------------------------------
def fresh_engine(now=10 * B * 400):
    tmp = Path(tempfile.mkdtemp(prefix="lev-unit-"))
    eng = E.Engine(tmp / "leverage-lab", tmp, clock=lambda: now)
    eng.set_meta("epoch_ms", 0)
    return tmp, eng


def add_opp(eng, slot, results, asset="BTC", vol="MID", regime="trend", provenance="PROSPECTIVE_SHADOW", orig=("TRADE", 3, 500.0), side=1, evidence="CONFIRMED_SIMULATION", fusion_id=None):
    """Insert a fully settled synthetic opportunity. results = {(leverage, margin_usd): (net_pnl_usd, liquidated)} for the original direction (grid family)."""
    db = eng.db
    oid = f"O-synth-{asset}-{slot}"
    target, decided, horizon = (slot + 2) * B, B * (slot + 1) + 15 * 60_000, (slot + 2) * B + 2 * B
    with D.tx(db):
        db.execute("INSERT INTO leverage_opportunities VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (oid, asset, slot, target, decided, decided + 1000, provenance, side, orig[0], orig[1], orig[2], json.dumps(dict(fusion_decision=fusion_id) if fusion_id else {}), eng.proto["protocol"],
                    json.dumps(dict(kind="immediate", tranches=[dict(t_ms=target, fraction=1.0)])), json.dumps({"kind": "central"}), horizon))
        db.execute("INSERT INTO leverage_context VALUES(?,?,?,?,?,?)", (oid, decided + 1000, json.dumps(dict(features={}, p=0.7)), vol, regime, 1))
        for (lev, margin), (pnl, liq) in results.items():
            sid = f"S-{oid}-{lev}-{int(margin)}"
            db.execute("INSERT INTO leverage_scenario_specs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (sid, oid, side, "ORIGINAL", lev, margin, margin * lev, json.dumps(["FIXED_MARGIN"]), "B", None, 1, None, decided, "{}"))
            db.execute("INSERT INTO leverage_scenario_results VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (sid, "LIQUIDATED" if liq else "SETTLED", evidence, pnl, pnl, 0.0, 0.0, 0.0, 100.0, 101.0, target, horizon, "horizon", None, None, 1 if liq else 0, "[]", horizon + 1000, 1, None))
            db.execute("INSERT INTO leverage_settlement_queue(scenario_id,due_ms,state) VALUES(?,?,'DONE')", (sid, horizon))
    return oid


def grid(f, levs=range(1, 21), margins=(25, 50, 100, 250, 500, 1000)):
    """results dict from a function f(lev, margin) -> (pnl, liquidated)."""
    return {(l, float(m)): f(l, m) for l in levs for m in margins}


class Base(unittest.TestCase):
    tmp = None

    @classmethod
    def tearDownClass(cls):
        if cls.tmp:
            shutil.rmtree(cls.tmp, ignore_errors=True)
