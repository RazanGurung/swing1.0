"""Synthetic Central ledger and engine harness for tests. Mirrors Central's real table schemas; never touches production data."""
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

B = C.B
CENTRAL_SRC = Path(__file__).resolve().parents[2] / "central-lab"
FEE, SLIP = 0.0005, 0.0001


def install_central_code(home):
    dst = Path(home) / "central-lab"
    dst.mkdir(parents=True, exist_ok=True)
    for f in ("margin.py", "execution.py", "bridge.py"):
        shutil.copyfile(CENTRAL_SRC / f, dst / f)
    (dst / "state").mkdir(exist_ok=True)


class Ledger:
    def __init__(self, home):
        self.path = Path(home) / "central-lab" / "state" / "ledger.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.executescript("""create table if not exists orders(model,coin,start,issued,version,p,registered,status,entry,exit,pnl,primary key(model,coin,start));
            create table if not exists trials(coin,start,context,cap,entry,results,done,primary key(coin,start));
            create table if not exists ticks(t primary key,equity);
            create table if not exists decisions(c,i,at,body,y,scored,primary key(c,i));""")
        self.equity = 10000.0

    def close(self):
        self.db.commit()
        self.db.close()

    def add(self, asset, slot, side, p, cap, budget, stress, vector=None, done=True, selected=1, entry_px=50000.0, range_1h=0.004, leverage=1, margin=500, status=None, pnl=None, veto=None):
        start = (slot + 2) * B
        at = start + 60_000
        conf = abs(p - .5) >= .025
        vol = range_1h >= .005
        ctx = str((asset, side == 1, conf, vol))
        trial = dict(cap=cap, at=at, side=side, px=entry_px, budget=budget, selected=selected, scores={})
        if veto:
            trial["veto"] = veto
        entry = dict(source=at - 500, seen=at - 400, bid=entry_px - 0.5, ask=entry_px + 0.5, capacity=100.0, at=at, px=entry_px, leverage=leverage, margin=margin, notional=margin * leverage,
                     range_1h=range_1h, minutes=60, budget=budget, stress=stress, cap=cap, samples=0, policy="adaptive-v1")
        results = {str(l): v for l, v in vector.items()} if vector and done else {}
        done_ms = start + 2 * B + 30_000 if (vector and done) else None
        st = status or ("closed" if done_ms else "open")
        pnl_v = pnl if pnl is not None else (vector.get(leverage) if vector and done else None)
        exit_j = json.dumps(dict(reason="target")) if st == "closed" else None
        self.db.execute("insert or replace into orders values('Central',?,?,?,?,?,?,?,?,?,?)", (asset, start, start - B, 1, p, start - B, st, json.dumps(entry), exit_j, pnl_v))
        self.db.execute("insert or replace into trials values(?,?,?,?,?,?,?)", (asset, start, ctx, cap, json.dumps(trial), json.dumps(results), done_ms))
        if done_ms:
            self.equity += pnl_v or 0
            self.db.execute("insert or replace into ticks values(?,?)", (done_ms, json.dumps({"Central": round(self.equity, 6)})))
        else:
            self.db.execute("insert or replace into ticks values(?,?)", (at, json.dumps({"Central": round(self.equity, 6)})))
        self.db.commit()
        return start, at, done_ms


def vector(rng, side, cap, budget, edge, vol, margin=500.0):
    """Net USD result at `margin` for leverage 1..cap on one simulated price move: linear in leverage, floored by the risk stop and by liquidation like Central's trial."""
    move = rng.gauss(edge, vol) * side
    out = {}
    for l in range(1, cap + 1):
        notional = margin * l
        pnl = notional * move - notional * (2 * (FEE + SLIP) + 0.0001)
        if pnl <= -budget:
            pnl = -budget * (1 + abs(rng.gauss(0, 0.03)))
        out[l] = round(max(-margin, pnl), 8)
    return out


class Harness:
    """Temporary home with Central's real code installed, a fake clock and an engine pointed at the synthetic ledger."""

    def __init__(self, with_central_code=True, **engine_kw):
        self.tmp = Path(tempfile.mkdtemp(prefix="risk-test-"))
        self.home = self.tmp / "home"
        self.home.mkdir()
        if with_central_code:
            install_central_code(self.home)
        self.ledger = Ledger(self.home)
        self.clock = dict(now=0)
        self.paths = C.Paths(self.home / "risk-lab", self.home)
        self.engine_kw = engine_kw
        self.eng = None

    def engine(self):
        if self.eng is None:
            self.eng = E.Engine(self.paths, now_fn=lambda: self.clock["now"], readings_fn=lambda: dict(loadavg=0.1, cpus=4, free_disk_mb=50000, free_mem_mb=4000, db_mb=1), **self.engine_kw)
        return self.eng

    def close(self):
        if self.eng:
            self.eng.close()
        try:
            self.ledger.close()
        except Exception:
            pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def populate(self, n, seed=7, edge=0.003, vol=0.006, start_slot=100, assets=("BTC", "ETH"), cap=5, budget=40.0, stress=0.012, step=2):
        """n completed opportunities per asset, one every `step` slots, each with Central's complete trial."""
        rng = random.Random(seed)
        last = 0
        for i in range(n):
            for a in assets:
                side = 1 if rng.random() < 0.5 else -1
                p = 0.5 + side * rng.choice([0.01, 0.04, 0.08])
                v = vector(rng, side, cap, budget, edge, vol)
                _, _, done = self.ledger.add(a, start_slot + i * step, side, p, cap, budget, stress, v, selected=1)
                last = max(last, done)
        return last

    def run(self, mode="light", **kw):
        return self.engine().run(mode, trigger="manual", **kw)
