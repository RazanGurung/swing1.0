"""A real Fusion engine in a temporary 'Ubuntu home' with the economics engine pointed at it. Synthetic parts are the world fixtures Fusion's own tests use and a candle source whose rows tests control."""
import shutil
import sys
import tempfile
from pathlib import Path

LAB = Path(__file__).resolve().parents[1]
UBUNTU = LAB.parent
FUSION = UBUNTU / "fusion-lab"
for p in (str(LAB), str(FUSION), str(FUSION / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

import database as FD  # noqa: E402  (fusion-lab)
import engine as FE  # noqa: E402
import fixtures as F  # noqa: E402
from economicslab.engine import Engine  # noqa: E402
from economicslab import config as CFG  # noqa: E402

H, B = F.H, F.B
START = CFG.TRACK_A_END_MS + 3 * 86_400_000


class Clock:
    def __init__(self, t=START):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, ms):
        self.t += ms


class Candles:
    """rows(asset, interval, start, end) over a dict {(asset, open_ms): (o,h,l,c)}; absent bars are simply missing."""

    def __init__(self):
        self.bars = {}

    def set(self, asset, open_ms, o, c, h=None, l=None):
        self.bars[(asset, open_ms)] = dict(open_ms=open_ms, o=o, c=c, h=h or max(o, c), l=l or min(o, c))

    def rows(self, asset, interval, start_ms=None, end_ms=None):
        return [v for (a, t), v in sorted(self.bars.items()) if a == asset and (start_ms is None or t >= start_ms) and (end_ms is None or t <= end_ms)]


class Lab:
    def __init__(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="eco-test-"))
        self.home = self.tmp / "home"
        self.world = F.World(self.home, hist_ms=30 * H, future_ms=12 * H)
        self.clock = Clock()
        self.fusion = FE.Engine(self.home / "fusion-lab", self.home, clock=self.clock)
        self.candles = Candles()
        self.eco = Engine(self.home / "economics-lab", self.home, clock=self.clock, candles=self.candles)

    def close(self):
        self.eco.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def decide(self, p=0.7, slot=100, portfolio="fusion-primary"):
        import pipeline as P
        from test_pipeline import ctx as pctx
        pol = self.fusion.db.execute("SELECT policy_id FROM fusion_portfolios WHERE portfolio_id=?", (portfolio,)).fetchone()[0]
        c = pctx(p)
        c.update(slot=slot, target_ms=(slot + 2) * B, now=(slot + 1) * B + 900_000, issued_ms=(slot + 1) * B + 600_000)
        rec = P.decide(c, pol, self.fusion.params(pol), self.fusion.proto, portfolio)
        with FD.tx(self.fusion.db):
            self.fusion.record(rec, self.clock())
        return rec
