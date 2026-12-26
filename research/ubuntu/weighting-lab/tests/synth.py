"""Synthetic Central ledger and helpers. Synthetic data is only ever written to temporary directories and never reaches production reports.
Decisions are produced by Central's *real* decide() function (imported from central-lab) so the replica is checked against the original code."""
import json
import random
import sqlite3
import sys
import tempfile
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
sys.path.insert(0, str(LAB))
import configuration as C  # noqa: E402

B = C.B
_central = None


def central():
    """The production Central module, with fcntl stubbed (it is only used by its __main__ block)."""
    global _central
    if _central is None:
        stub = None
        try:
            import fcntl  # noqa: F401  (present on the server)
        except ImportError:
            stub = sys.modules["fcntl"] = types.ModuleType("fcntl")   # Windows dev box only; removed again below
        sys.path.insert(0, str(LAB.parent / "central-lab"))
        try:
            import central as c
        finally:
            if stub is not None:
                sys.modules.pop("fcntl", None)
        _central = c
    return _central


MEMBER_NOISE = dict(price=1.0, activity=1.0, combined=1.0, structure=1.0, levels=1.0, volume_reference=1.0)


class Market:
    """Hidden true up-probability per slot; each member sees it through its own noise/bias/overconfidence."""

    def __init__(self, seed=1, signal=0.15, noise=None, bias=None, copy_of=None, over=None, version=None, signal_fn=None):
        self.g = random.Random(seed)
        self.signal, self.noise = signal, dict(MEMBER_NOISE, **(noise or {}))
        self.bias, self.copy_of, self.over = bias or {}, copy_of or {}, over or {}
        self.version = version or (lambda m, i: 1)
        self.signal_fn = signal_fn
        self.cache = {}

    def truth(self, asset, i):
        k = (asset, i)
        if k not in self.cache:
            q = self.g.uniform(-1, 1) * self.signal
            self.cache[k] = (0.5 + q, 1 if self.g.random() < 0.5 + q else 0)
        return self.cache[k]

    def forecasts(self, asset, i):
        q, _ = self.truth(asset, i)
        g = random.Random(f"{asset}{i}")
        out = {}
        first = {}
        for m in C.MEMBERS:
            src = self.copy_of.get(m)
            if src:
                p = first[src] + g.gauss(0, 0.002)
            else:
                z = (q - 0.5) * self.over.get(m, 1.0) + self.bias.get(m, 0.0) + g.gauss(0, 0.04 * self.noise[m])
                p = 0.5 + z
            p = min(0.97, max(0.03, p))
            first[m] = p
            out[m] = p
        return out


class Ledger:
    """Creates and advances a fake central-lab ledger.db exactly like Central: decisions frozen after slot start, outcomes scored later."""

    def __init__(self, root, market, assets=C.ASSETS):
        self.path = Path(root) / "central-lab" / "state" / "ledger.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.execute("create table if not exists decisions(c,i,at,body,y,scored,primary key(c,i))")
        self.market, self.assets = market, assets
        self.next_slot = {a: None for a in assets}

    def close(self):
        try:
            self.db.commit()
            self.db.close()
        except Exception:
            pass

    def advance(self, now, first_slot=None):
        """Bring the ledger to `now`: freeze decisions for every slot whose freeze time has passed, score every outcome whose time has passed."""
        c = central()
        for asset in self.assets:
            nxt = self.next_slot[asset]
            if nxt is None:
                nxt = first_slot if first_slot is not None else now // B - 1
            while nxt * B + B + 1_800_000 <= now:      # decisions are frozen 30 minutes into the slot after the issue slot
                at = B * (nxt + 1) + 1_800_000
                self._score(asset, at)                 # outcomes that were already settled when Central decided are visible to it
                inputs = {}
                f = self.market.forecasts(asset, nxt)
                for m in C.MEMBERS:
                    inputs[m] = dict(p=f[m], v=self.market.version(m, nxt), issued=at - 60_000)
                rows = self.db.execute("select body,y from decisions where c=? and scored<=? and i+4<=? order by i desc limit 120", (asset, at, at // B)).fetchall()
                hist = [(json.loads(b)["inputs"], y) for b, y in rows]
                d = c.decide(inputs, hist)
                self.db.execute("insert or ignore into decisions values(?,?,?,?,null,null)", (asset, nxt, at, json.dumps(d)))
                nxt += 1
            self.next_slot[asset] = nxt
            self._score(asset, now)
        self.db.commit()

    def _score(self, asset, now):
        for i, in self.db.execute("select i from decisions where c=? and y is null", (asset,)).fetchall():
            scored_at = B * (i + 4) + 60_000
            if scored_at <= now:
                self.db.execute("update decisions set y=?,scored=? where c=? and i=? and y is null", (self.market.truth(asset, i)[1], scored_at, asset, i))


def small_protocol(tmp, **over):
    """A test protocol with the same structure but windows small enough for fast tests. Production reports never use it."""
    p, _ = C.load_protocol()
    p = json.loads(json.dumps(p))
    p["version"] = "weighting-protocol-test"
    p["review"].update(block_slots=12, min_blocks=16, min_labels_per_block=10, min_changed_per_review=10, bootstrap_resamples=600)
    p["replay"].update(min_history_slots=60)
    p["reliability"].update(min_settled_for_estimate=15, calibration_min_settled=60)
    p["diversity"].update(min_matched=30)
    p["constraints"].update(intro_min_settled=20)
    for k, v in over.items():
        p[k].update(v) if isinstance(v, dict) else p.__setitem__(k, v)
    f = Path(tmp) / "protocol_test.json"
    f.write_text(json.dumps(p))
    return f


def small_extensions(tmp, **over):
    """Extension parameters sized for fast tests: same structure, smaller evidence thresholds. Production reports never use it."""
    e, _ = C.load_extensions()
    e = json.loads(json.dumps(e))
    e["version"] = "weighting-extensions-test"
    e["stacking"].update(min_train=40, iterations=60, refit_every_slots=6)
    e["regime"].update(min_regime_settled=10, pooling_strength=10)
    e["diagnostics"].update(min_settled_for_interval=12, bootstrap_resamples=300)
    e["netpaper"].update(min_trades_for_interval=8, bootstrap_resamples=300, retry_incomplete_hours=0)
    for k, v in over.items():
        e[k].update(v) if isinstance(v, dict) else e.__setitem__(k, v)
    f = Path(tmp) / "extensions_test.json"
    f.write_text(json.dumps(e))
    return f


def readings(**kw):
    return lambda: dict(loadavg=0.1, cpus=4, free_disk_mb=1e5, free_mem_mb=4000, db_mb=1, **kw)


def make_engine(market=None, ext_over=None, engine_kw=None, **proto_over):
    from engine import Engine
    tmp = tempfile.mkdtemp(prefix="dmwe-test-")
    paths = C.Paths(Path(tmp) / "weighting-lab", Path(tmp))
    paths.ensure()
    ledger = Ledger(tmp, market or Market())
    clock = {"now": 0}
    eng = Engine(paths, now_fn=lambda: clock["now"], readings_fn=readings(), protocol_path=small_protocol(tmp, **proto_over), export=True,
                 extensions_path=small_extensions(tmp, **(ext_over or {})), **(engine_kw or {}))
    return eng, ledger, clock, paths, tmp


def run_slots(eng, ledger, clock, start_slot, n_slots, step_min=30, trigger="timer"):
    """Drive the engine like the 5-minute timer does, but at `step_min` resolution, through `n_slots` four-hour slots."""
    t = start_slot * B + B + 1_800_000
    end = t + n_slots * B
    ledger.next_slot = {a: start_slot for a in ledger.assets}
    last = None
    while t <= end:
        clock["now"] = t
        ledger.advance(t, first_slot=start_slot)
        last = eng.run("cycle", False, trigger)
        t += step_min * 60_000
    return last
