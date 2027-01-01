"""A real Fusion engine (its own migrations, ledgers, receiver and lifecycle) inside a temporary 'Ubuntu home', with the controller pointed at it. The only synthetic parts are the world
fixtures Fusion's own tests use and the independent evaluator's stored comparison, which tests write directly so every promotion gate can be exercised on purpose."""
import json
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

LAB = Path(__file__).resolve().parents[1]
UBUNTU = LAB.parent
FUSION = UBUNTU / "fusion-lab"
for p in (str(LAB), str(FUSION), str(FUSION / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

import analysis as AN  # noqa: E402  (fusion-lab)
import database as FD  # noqa: E402
import engine as FE  # noqa: E402
import fixtures as F  # noqa: E402
import receiver as RC  # noqa: E402
from promotionlab import db as DB  # noqa: E402,F401
from promotionlab import lifecycle as LC  # noqa: E402,F401
from promotionlab.controller import TRACK_A_END_MS, Controller  # noqa: E402

H = F.H
START = TRACK_A_END_MS + 3 * 86_400_000                      # three days after the protected window, so automatic modes may be enabled in tests
DDL = """CREATE TABLE IF NOT EXISTS ev_reports(report_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL, subject TEXT NOT NULL, versus TEXT NOT NULL, window TEXT NOT NULL, conclusion TEXT NOT NULL, body TEXT NOT NULL,
  UNIQUE(at_ms, subject, versus, window));"""


class Clock:
    def __init__(self, t=START):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, ms):
        self.t += ms


class Lab:
    """tmp/home/{fusion-lab,promotion-lab,...}. `fusion` is the real Fusion engine; `ctl` the controller; `clock` drives both."""

    def __init__(self, with_candidates=3):
        self.tmp = Path(tempfile.mkdtemp(prefix="promo-test-"))
        self.home = self.tmp / "home"
        self.world = F.World(self.home, hist_ms=30 * H, future_ms=12 * H)
        self.clock = Clock()
        self.fusion = FE.Engine(self.home / "fusion-lab", self.home, clock=self.clock)
        self.ctl = Controller(self.home / "promotion-lab", self.home, clock=self.clock)
        self.report_at = START
        self.params = {}
        base = self.fusion.params("primary@1")
        for n, edge in list(zip((1, 2, 3), (0.021, 0.022, 0.023)))[:with_candidates]:
            self.add_candidate(n, dict(base, min_edge=edge))
        self.ev = sqlite3.connect(self.home / "fusion-lab" / "state" / "evaluator.db")
        self.ev.executescript(DDL)

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def add_candidate(self, n, params, origin="PROPOSAL", stage="PROSPECTIVE_SHADOW"):
        pid, cid = f"challenger-{n:03d}@1", f"cand-{n:03d}"
        self.fusion.register_policy(pid, params, parent="primary@1", note="test")
        mut = {k: [self.fusion.params("primary@1")[k], v] for k, v in params.items() if v != self.fusion.params("primary@1")[k]}
        with FD.tx(self.fusion.db):
            self.fusion.db.execute("INSERT INTO fusion_candidates VALUES(?,?,?,?,?,?,?,?,?)", (cid, pid, "primary@1", json.dumps(mut), f"PROPOSAL:C-test-{n}", self.clock(), stage, "ACTIVE", None))
            self.fusion.db.execute("INSERT INTO fusion_candidate_origin VALUES(?,?,?,?)", (cid, origin, f"C-test-{n}" if origin == "PROPOSAL" else None, self.clock()))
            for st, vd, ec in (("HISTORICAL_SCREEN", "PASSED", "BACKTEST"), ("WALK_FORWARD", "PASSED", "WALK_FORWARD"), ("PROSPECTIVE_SHADOW", "STARTED", "PROSPECTIVE_SHADOW")):
                self.fusion.db.execute("INSERT INTO fusion_candidate_events(candidate_id,at_ms,stage,verdict,evidence_class,body) VALUES(?,?,?,?,?,?)", (cid, self.clock(), st, vd, ec, "{}"))
        self.fusion.add_portfolio(f"fusion-challenger-{n:03d}", "CHALLENGER", pid, "test shadow")
        self.params[cid] = params
        return cid

    # ---- the independent evaluator's stored comparison ----------------------------------------------------------------------------------------------
    def set_reports(self, *reports):
        """reports: (subject, versus, conclusion, matched, weeks, [lo, hi], mean). Written as one new generation, exactly as the evaluator does."""
        self.report_at += 1
        for subject, versus, conclusion, matched, weeks, interval, mean in reports:
            body = dict(matched=matched, prospective_weeks=weeks, mean_difference=mean, interval=interval)
            self.ev.execute("INSERT OR REPLACE INTO ev_reports(at_ms,subject,versus,window,conclusion,body) VALUES(?,?,?,?,?,?)", (self.report_at, subject, versus, "MATCHED_SINCE_START", conclusion, json.dumps(body)))
        self.ev.commit()

    def validated(self, n, versus="fusion-primary", matched=300, weeks=20.0):
        self.set_reports((f"fusion-challenger-{n:03d}", versus, "VALIDATED_IMPROVEMENT", matched, weeks, [1.0, 9.0], 5.0))

    # ---- Fusion's own side of the conversation ------------------------------------------------------------------------------------------------------
    def fusion_run(self, dt=1):
        """What Fusion's analysis task does with the receiver: consume requests, apply safety rollbacks, run the lifecycle."""
        self.clock.advance(dt)
        with FD.tx(self.fusion.db):
            out = dict(requests=RC.consume(self.fusion, self.clock()), rollbacks=RC.apply_rollbacks(self.fusion, self.clock()), lifecycle=AN.lifecycle(self.fusion, self.clock()))
        return out

    def fusion_decides(self, portfolio_id, slot=100):
        """One real, recorded Fusion decision by `portfolio_id` under that portfolio's own policy."""
        import pipeline as P
        from test_pipeline import ctx as pctx
        pol = self.fusion.db.execute("SELECT policy_id FROM fusion_portfolios WHERE portfolio_id=?", (portfolio_id,)).fetchone()[0]
        c = pctx(0.7)
        c.update(slot=slot, target_ms=(slot + 2) * F.B, now=(slot + 1) * F.B + 900_000, issued_ms=(slot + 1) * F.B + 600_000)
        rec = P.decide(c, pol, self.fusion.params(pol), self.fusion.proto, portfolio_id)
        with FD.tx(self.fusion.db):
            self.fusion.record(rec, self.clock())
        return rec

    def tick(self, dt=1):
        self.clock.advance(dt)
        return self.ctl.tick()

    def requests(self):
        d = self.home / "jev-lab" / "research" / "runtime" / "promotion" / "requests"
        return sorted(d.glob("*.json")) if d.is_dir() else []
