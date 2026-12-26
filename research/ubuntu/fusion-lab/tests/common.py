import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import engine as E  # noqa: E402
import fixtures as F  # noqa: E402

B, H = F.B, F.H
SLOT = 398                                             # decisions for slot 398 are made in [B*399, B*400); target = 400*B = T0


def make_world(**kw):
    tmp = Path(tempfile.mkdtemp(prefix="fusion-test-"))
    kw.setdefault("hist_ms", 30 * H)
    kw.setdefault("future_ms", 12 * H)
    w = F.World(tmp / "home", **kw)
    return tmp, w


def engine(tmp, now):
    return E.Engine(tmp / "home" / "fusion-lab", tmp / "home", clock=lambda: now)


def decision_time(slot=SLOT, minutes=15):
    return B * (slot + 1) + minutes * 60_000


def rows(eng, sql, *a):
    return [dict(r) for r in eng.db.execute(sql, a)]


class WorldCase(unittest.TestCase):
    """Base class: one temp 'Ubuntu home' per test class."""
    world_kw = {}

    @classmethod
    def setUpClass(cls):
        cls.tmp, cls.w = make_world(**cls.world_kw)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)
