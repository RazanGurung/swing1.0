"""Synthetic Central ledger + public market + engine harness. Mirrors the real schemas; never touches production data."""
import contextlib
import json
import random
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import configuration as C  # noqa: E402
import engine as E  # noqa: E402
from tests.synthmarket import B, H, MIN, T0, Market  # noqa: E402

HOLD = 2 * B


class Ledger:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.executescript("""create table if not exists orders(model,coin,start,issued,version,p,registered,status,entry,exit,pnl,primary key(model,coin,start));
            create table if not exists trials(coin,start,context,cap,entry,results,done,primary key(coin,start));
            create table if not exists ticks(t primary key,equity);""")

    def add(self, market, asset, slot, p=0.6, lev=3, margin=500.0, exit_px=None, status="closed", reason="target", budget=40.0, done=True, vector=None):
        start = slot * B
        at = start + MIN
        side = 1 if p > 0.5 else -1
        q = market.md.quote(asset, at)
        px = q["ask"] * 1.0001 if side == 1 else q["bid"] * 0.9999
        entry = dict(source=q["source"], seen=q["seen"], bid=q["bid"], ask=q["ask"], capacity=q["capacity"], at=at, px=px, leverage=lev, margin=margin, notional=lev * margin, budget=budget,
                     cap=5, policy="adaptive-v1")
        trial = dict(cap=5, at=at, side=side, px=px, budget=budget, selected=lev, scores={})
        exit_at = start + HOLD + MIN
        ex_ = None
        pnl = None
        if status == "closed":
            qe = market.md.quote(asset, exit_at)
            xp = exit_px or (qe["bid"] * 0.9999 if side == 1 else qe["ask"] * 1.0001)
            qty = lev * margin / px
            risk = market.mech["margin"].evaluate(market.feed, market.books, asset, entry, side, qty, exit_at, market.mech["fee"])
            pnl = round(max(-margin, qty * (side * (xp - px) - market.mech["fee"] * (xp + px)) + risk["funding_usd"]), 8)
            ex_ = dict(at=exit_at, px=xp, reason=reason, settlement=dict(funding_usd=risk["funding_usd"]))
        self.db.execute("insert or replace into orders values('Central',?,?,?,?,?,?,?,?,?,?)", (asset, start, start - B, 1, p, start - B + 5000, status, json.dumps(entry), json.dumps(ex_) if ex_ else None, pnl))
        self.db.execute("insert or replace into trials values(?,?,?,?,?,?,?)", (asset, start, "ctx", 5, json.dumps(trial), json.dumps(vector or {}), exit_at if (done and status == "closed") else None))
        self.db.commit()
        return start, pnl

    def close(self):
        self.db.commit()
        self.db.close()


class Harness:
    def __init__(self, paths_fn, t_end=None, **mkw):
        self.tmp = Path(tempfile.mkdtemp(prefix="exec-eng-"))
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.market = Market(paths_fn, t_start=T0 - 3 * H, t_end=t_end or T0 + 14 * B, **mkw)
        self.ledger = Ledger(self.home / "central-lab" / "state" / "ledger.db")
        self.clock = dict(now=T0)
        self.paths = C.Paths(self.home / "execution-lab", self.home)
        self.eng = None

    def engine(self, **kw):
        if self.eng is None:
            m = self.market

            @contextlib.contextmanager
            def feeds():
                yield m.feed, m.books
            self.eng = E.Engine(self.paths, now_fn=lambda: self.clock["now"], readings_fn=lambda: dict(loadavg=0.1, cpus=4, free_disk_mb=50000, free_mem_mb=4000, db_mb=1),
                                mechanics_fn=lambda: m.mech, feeds_fn=feeds, **kw)
        return self.eng

    def run(self, mode="cycle", at=None, **kw):
        if at is not None:
            self.clock["now"] = at
        return self.engine().run(mode, trigger="manual", **kw)

    def close(self):
        if self.eng:
            self.eng.close()
        self.ledger.close()
        self.market.close()
        shutil.rmtree(self.tmp, ignore_errors=True)
