"""Autonomous Leverage Exploration engine: ISOLATED RESEARCH ONLY. It reads Fusion's and Central's records through read-only connections, registers every leverage and margin
alternative before its outcome exists, settles them with the shared position-specific simulator, learns from the full set, and compares isolated virtual portfolios.
It has no exchange client, no key and no write path to Central or Fusion; no result can change any primary portfolio.

Tasks (each its own timer, each safe to repeat):
  observer    register new opportunities and their scenario universe (light)
  settlement  settle due scenarios and advance the virtual portfolios (bounded batches, checkpointed)
  learning    (heavy) learning examples, policies, mistakes, bounded challenger lifecycle
  evaluator   (heavy) independent matched evaluation, coverage, snapshot publication"""
import argparse
import json
import sys
import time
import traceback
from contextlib import closing
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import database as D  # noqa: E402
from configuration import B, MODE, SOFTWARE_VERSION, Paths, canonical, load_protocol  # noqa: E402


def now_ms():
    return time.time_ns() // 1_000_000


class ProtocolChanged(Exception):
    pass


class Engine:
    def __init__(self, root, home=None, clock=now_ms):
        self.paths = Paths(root, home)
        self.paths.ensure()
        self.clock = clock
        self.now = clock()
        self.proto, self.proto_sha = load_protocol()
        D.SCRATCH = str(self.paths.artifacts)
        self.db = D.open_db(self.paths.db)
        D.migrate(self.db, self.now)
        self.sim, self.sim_error = None, None
        try:
            import simlib
            self.sim = simlib.Sim(self.paths.home, self.paths.central_dir)
        except Exception as e:                       # fail closed: nothing is registered or settled without the shared simulator
            self.sim_error = f"{type(e).__name__}: {e}"
        self.freeze_protocol()
        if self.meta("epoch_ms") is None:
            self.set_meta("epoch_ms", (self.now // B) * B - 14 * 24 * 3_600_000)      # earliest decision time that may be reconstructed (bounded by reconstruct_window)

    def freeze_protocol(self):
        row = self.db.execute("SELECT sha256 FROM leverage_protocols WHERE version=?", (self.proto["protocol"],)).fetchone()
        if row is None:
            self.db.execute("INSERT INTO leverage_protocols VALUES(?,?,?,?)", (self.proto["protocol"], self.proto_sha, canonical(self.proto), self.now))
        elif row["sha256"] != self.proto_sha:
            raise ProtocolChanged("the frozen protocol file changed; a new protocol version is required")

    def meta(self, key, default=None):
        r = self.db.execute("SELECT value FROM leverage_meta WHERE key=?", (key,)).fetchone()
        return json.loads(r[0]) if r else default

    def set_meta(self, key, value):
        self.db.execute("INSERT INTO leverage_meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))

    def start_run(self, mode, trigger):
        c = self.db.execute("INSERT INTO leverage_engine_runs(started_ms,status,trigger_source,software,protocol_sha,mode) VALUES(?,?,?,?,?,?)", (self.now, "RUNNING", trigger, SOFTWARE_VERSION, self.proto_sha, mode))
        return c.lastrowid

    def finish_run(self, run_id, status, summary=None, error=None):
        self.db.execute("UPDATE leverage_engine_runs SET finished_ms=?,status=?,summary=?,error=? WHERE run_id=?", (self.clock(), status, summary, (error or "")[:2000] or None, run_id))

    def task(self, name, status, detail=None, ok=True):
        t = self.clock()
        self.db.execute("INSERT INTO task_state(task,last_started_ms,last_finished_ms,last_status,detail,last_success_ms,completed_runs) VALUES(?,?,?,?,?,?,?) "
                        "ON CONFLICT(task) DO UPDATE SET last_started_ms=excluded.last_started_ms,last_finished_ms=excluded.last_finished_ms,last_status=excluded.last_status,detail=excluded.detail,"
                        "last_success_ms=CASE WHEN ? THEN excluded.last_finished_ms ELSE last_success_ms END, completed_runs=completed_runs+CASE WHEN ? THEN 1 ELSE 0 END",
                        (name, self.now, t, status, (detail or "")[:500], t if ok else None, 1 if ok else 0, 1 if ok else 0, 1 if ok else 0))

    def incident(self, kind, ref, detail, klass="INFRASTRUCTURE"):
        D.incident(self.db, self.now, kind, ref, detail, klass)

    def require_sim(self, what):
        if self.sim is None:
            self.incident("simulation_unavailable", what, self.sim_error or "unknown")
            return False
        return True

    # ---- tasks ---------------------------------------------------------------
    def observe(self, now=None):
        import opportunities
        now = self.now if now is None else now
        if not self.require_sim("observer"):
            return dict(status="UNAVAILABLE", reason=self.sim_error)
        out = opportunities.register(self, now)
        return dict(status="OK", **out)

    def settle(self, now=None, **kw):
        import settlement
        now = self.now if now is None else now
        if not self.require_sim("settlement"):
            return dict(status="UNAVAILABLE", reason=self.sim_error)
        return dict(status="OK", **settlement.settle_due(self, now, **kw))

    def advance_portfolios(self, now=None):
        import portfolios
        now = self.now if now is None else now
        n = portfolios.build_examples(self, now)
        return dict(examples_built=n, **portfolios.run(self, now))

    def tick(self, mode="observer", trigger="timer"):
        import resources
        run = self.start_run(mode, trigger)
        summary, status, err = None, "COMPLETED", None
        try:
            ok, why = resources.decide(resources.sample(self.paths.root), heavy=mode in ("learning", "evaluator"))
            if not ok:
                self.task(mode, "DEFERRED", why, ok=False)
                self.finish_run(run, "DEFERRED", summary=why)
                return dict(status="DEFERRED", reason=why)
            res = {}
            if mode == "status":
                res["status"] = dict(software=SOFTWARE_VERSION, protocol_sha=self.proto_sha[:16], simulation_available=self.sim is not None, simulation_error=self.sim_error, epoch_ms=self.meta("epoch_ms"),
                                     adaptive_policy=self.meta("adaptive_policy"))
            elif mode == "observer":
                res["observe"] = self.observe()
            elif mode == "settlement":
                res["settle"] = self.settle(max_seconds=min(100, self.proto["simulation"]["max_seconds_per_run"]))
                res["portfolios"] = self.advance_portfolios()
            elif mode == "learning":
                import analysis
                res["analysis"] = analysis.run(self, self.now)
            elif mode == "evaluator":
                import evaluator
                import portfolios
                portfolios.ensure(self)
                res["evaluator"] = len(evaluator.run(self, self.now))
            if mode != "status":
                import publish
                res["publish"] = publish.run(self, self.now, light=mode in ("observer", "settlement"))
            summary = json.dumps(res, default=str)[:900]
            self.task(mode, "COMPLETED", summary)
        except Exception as e:
            status, err = "FAILED", f"{type(e).__name__}: {e}\n{traceback.format_exc()[-1500:]}"
            self.task(mode, "FAILED", str(e)[:300], ok=False)
            self.incident("task_failed", mode, f"{type(e).__name__}: {e}")
        self.finish_run(run, status, summary, err)
        return dict(status=status, summary=summary, error=err)


def main(argv=None):
    import resources
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path.home() / "leverage-lab"))
    ap.add_argument("--home", default=None)
    ap.add_argument("--mode", default="observer", choices=("status", "observer", "settlement", "learning", "evaluator"))
    ap.add_argument("--trigger", default="timer")
    a = ap.parse_args(argv)
    paths = Paths(a.root, a.home)
    paths.ensure()
    with resources.Lock(paths.locks / f"{a.mode}.lock") as lk:
        if lk is None:
            print(f"another {a.mode} run is active")
            return 0
        eng = Engine(a.root, a.home)
        out = eng.tick(a.mode, a.trigger)
        print(json.dumps(out, default=str)[:1500])
        return 0 if out["status"] in ("COMPLETED", "DEFERRED") else 1


if __name__ == "__main__":
    sys.exit(main())
