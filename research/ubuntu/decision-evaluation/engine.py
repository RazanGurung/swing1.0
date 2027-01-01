"""Autonomous Decision Evaluation and Evolution Engine (DEEE): READ-ONLY evaluation of every decision JEV makes, accepted, rejected or unresolved.

It reads the immutable records of Fusion, Central and the leverage engine through read-only connections, evaluates each matured decision against the settled evidence that already exists
(it runs no simulation and keeps no market data), separates financial outcome from decision quality, remembers successes and weaknesses, asks structured research questions, replays
alternative thresholds on the whole eligible opportunity set, and verifies independently whether corrections helped. It has no write path to any other engine.

Tasks (each safe to repeat, each bounded):
  evaluate  (light)  register new decisions, link settled evidence, evaluate matured decisions, coverage and health, publish
  learn     (heavy)  recurring patterns, threshold replay, research questions, improvement verification, publish
  status             migration and self-description"""
import argparse
import json
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import database as D  # noqa: E402
from configuration import MODE, SOFTWARE_VERSION, Paths, canonical, load_protocol  # noqa: E402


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
        self.proto = load_protocol()
        self.proto_sha = self.proto["_sha256"]
        D.SCRATCH = str(self.paths.artifacts)
        self.db = D.open_db(self.paths.db)
        D.migrate(self.db, self.now)
        self.freeze_protocol()

    def freeze_protocol(self):
        row = self.db.execute("SELECT sha256 FROM de_protocols WHERE version=?", (self.proto["protocol"],)).fetchone()
        if row is None:
            body = {k: v for k, v in self.proto.items() if not k.startswith("_")}
            self.db.execute("INSERT INTO de_protocols VALUES(?,?,?,?)", (self.proto["protocol"], self.proto_sha, canonical(body), self.now))
        elif row["sha256"] != self.proto_sha:
            raise ProtocolChanged("the frozen protocol file changed; a new protocol version is required")

    def meta(self, key, default=None):
        r = self.db.execute("SELECT value FROM de_meta WHERE key=?", (key,)).fetchone()
        return json.loads(r[0]) if r else default

    def set_meta(self, key, value):
        self.db.execute("INSERT INTO de_meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))

    def source_ok(self, name, now, error, latest=None):
        self.db.execute("INSERT INTO de_source_health VALUES(?,?,?,?,?) ON CONFLICT(source) DO UPDATE SET at_ms=excluded.at_ms,status=excluded.status,detail=excluded.detail,latest_source_ms=excluded.latest_source_ms",
                        (name, now, "UNAVAILABLE" if error else "OK", latest, (error or "")[:300]))

    def start_run(self, mode, trigger):
        return self.db.execute("INSERT INTO de_runs(started_ms,status,trigger_source,software,protocol_sha,mode) VALUES(?,?,?,?,?,?)", (self.now, "RUNNING", trigger, SOFTWARE_VERSION, self.proto_sha, mode)).lastrowid

    def finish_run(self, run_id, status, summary=None, error=None, eligible=None, evaluated=None):
        self.db.execute("UPDATE de_runs SET finished_ms=?,status=?,summary=?,error=?,eligible_matured=?,evaluated_now=? WHERE run_id=?",
                        (self.clock(), status, summary, (error or "")[:2000] or None, eligible, evaluated, run_id))

    def task(self, name, status, detail=None, ok=True):
        t = self.clock()
        self.db.execute("INSERT INTO de_tasks(task,last_started_ms,last_finished_ms,last_status,detail,last_success_ms,completed_runs) VALUES(?,?,?,?,?,?,?) "
                        "ON CONFLICT(task) DO UPDATE SET last_started_ms=excluded.last_started_ms,last_finished_ms=excluded.last_finished_ms,last_status=excluded.last_status,detail=excluded.detail,"
                        "last_success_ms=CASE WHEN ? THEN excluded.last_finished_ms ELSE last_success_ms END, completed_runs=completed_runs+CASE WHEN ? THEN 1 ELSE 0 END",
                        (name, self.now, t, status, (detail or "")[:500], t if ok else None, 1 if ok else 0, 1 if ok else 0, 1 if ok else 0))

    def incident(self, kind, ref, detail, klass="INFRASTRUCTURE"):
        D.incident(self.db, self.now, kind, ref, detail, klass)

    def eligible_overdue(self, now):
        return self.db.execute("SELECT count(*) FROM review_status WHERE matured_ms<=? AND status NOT IN ('EVALUATED','UNRESOLVED','EXCLUDED_WITH_REASON','PARTIALLY_EVALUATED')",
                               (now - self.proto["coverage"]["overdue_ms"],)).fetchone()[0]

    # ---- tasks --------------------------------------------------------------------------------------------------------------------
    def evaluate(self, now):
        import evaluate as EV
        import patterns  # noqa: F401
        import publish
        import registry
        res = {}
        res["register"] = registry.register(self, now)
        pending = self.eligible_overdue(now)
        res["evaluate"] = EV.run(self, now)
        res["integrity_mismatches"] = registry.verify_sources(self, now)
        self.set_meta("last_eligible_matured", pending)
        res["publish"] = publish.run(self, now)
        return res, pending, res["evaluate"].get("finalised", 0) + res["evaluate"].get("by_status", {}).get("PARTIALLY_EVALUATED", 0)

    def learn(self, now):
        import patterns
        import publish
        import discovery
        import lineage
        import questions
        import thresholds
        import verification
        res = {}
        res["patterns"] = patterns.run(self, now)
        res["thresholds"] = thresholds.run(self, now)
        res["discovery"] = discovery.run(self, now)
        lineage.sync(self, now)             # the consumer's latest events and the derived statuses first, so a question is generated from the same picture the lineage will show
        res["questions"] = questions.run(self, now)
        res["lineage"] = lineage.sync(self, now)
        res["untemplated"] = questions.run_untemplated(self, now)
        res["root_causes"] = lineage.root_causes(self, now)
        ver = verification.run(self, now)
        self.set_meta("verification", json.dumps(ver, default=str))
        res["verification"] = dict(conclusion=ver["answer"]["conclusion"], new_events=ver["new_events"])
        res["publish"] = publish.run(self, now)
        return res

    def tick(self, mode="evaluate", trigger="timer"):
        import resources
        run = self.start_run(mode, trigger)
        summary, status, err, pending, done = None, "COMPLETED", None, None, None
        try:
            ok, why = resources.decide(resources.sample(self.paths.root), heavy=mode == "learn")
            if not ok:
                self.task(mode, "DEFERRED", why, ok=False)
                self.finish_run(run, "DEFERRED", summary=why)
                return dict(status="DEFERRED", reason=why)
            res = {}
            if mode == "status":
                res["status"] = dict(software=SOFTWARE_VERSION, protocol_sha=self.proto_sha[:16], reviews=self.db.execute("SELECT count(*) FROM decision_reviews").fetchone()[0])
            elif mode == "evaluate":
                res, pending, done = self.evaluate(self.now)
            elif mode == "learn":
                res = self.learn(self.now)
            summary = json.dumps(res, default=str)[:900]
            self.task(mode, "COMPLETED", summary)
        except Exception as e:
            status, err = "FAILED", f"{type(e).__name__}: {e}\n{traceback.format_exc()[-1500:]}"
            self.task(mode, "FAILED", str(e)[:300], ok=False)
            self.incident("task_failed", mode, f"{type(e).__name__}: {e}")
        self.finish_run(run, status, summary, err, eligible=pending, evaluated=done)
        return dict(status=status, summary=summary, error=err)


def main(argv=None):
    import resources
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path.home() / "decision-evaluation"))
    ap.add_argument("--home", default=None)
    ap.add_argument("--mode", default="evaluate", choices=("status", "evaluate", "learn"))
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
