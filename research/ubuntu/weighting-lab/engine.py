"""Dynamic Model Weighting Engine: one bounded execution per scheduler tick.

Shadow mode only. The engine reads Central Intelligence's ledger read-only, records what several weighting policies *would* have
forecast before each outcome was known, evaluates them against what Central actually recorded, and publishes snapshots. Nothing it
computes reaches an order, a leverage, a position size or Central's own weighting."""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import configuration as C  # noqa: E402
import database as D  # noqa: E402
import resources  # noqa: E402
from adapters import mechanics, optional  # noqa: E402
from adapters.central import CentralSource  # noqa: E402
from evaluation import netpaper, review as R  # noqa: E402
from learning import catalog as K, memory  # noqa: E402
from stats import digest  # noqa: E402
from weighting import analysis, regimes, replay, shadow  # noqa: E402
from weighting.history import settled_before  # noqa: E402

MIN = 60_000
INTERVALS = dict(observe=0, reliability=360 * MIN, deterioration=1440 * MIN, replay=1440 * MIN, review=15 * MIN, generate=1440 * MIN, netpaper=60 * MIN)
# Light tasks must never depend on heavy work: shadow decisions have to be registered before a target opens even while heavy analysis is deferred.
LIGHT = ("observe", "review", "generate")
HEAVY = ("reliability", "deterioration", "replay", "netpaper")


class Engine:
    def __init__(self, paths, source=None, now_fn=None, readings_fn=None, protocol_path=None, export=True, extensions_path=None, mechanics_fn=None):
        self.paths = paths
        self.source = source or CentralSource(paths)
        self.now = now_fn or (lambda: time.time_ns() // 1_000_000)
        self.readings = readings_fn or (lambda: resources.sample(paths.root))
        self.proto, self.proto_sha = C.load_protocol(protocol_path)
        self.ext, self.ext_sha = C.load_extensions(extensions_path)
        self.loaded = None
        self.db = D.open_engine_db(paths.db, paths.protected())
        self.export_enabled = export
        self.mechanics_fn = mechanics_fn
        self.source_health = {}
        self._init_protocol()

    def close(self):
        try:
            self.db.close()
        except Exception:
            pass

    # ---------------------------------------------------------------- infrastructure
    def _init_protocol(self):
        row = self.db.execute("SELECT sha256,body FROM protocols WHERE version=?", (self.proto["version"],)).fetchone()
        if row is None:
            with D.transaction(self.db):
                self.db.execute("INSERT INTO protocols VALUES(?,?,?,?)", (self.proto["version"], self.proto_sha, C.dump(self.proto), self.now()))
        elif row["sha256"] != self.proto_sha:
            self.proto, self.proto_sha = json.loads(row["body"]), row["sha256"]
            with D.transaction(self.db):
                D.incident(self.db, self.now(), "protocol_file_changed", self.proto["version"], "protocol file differs from the frozen stored copy; the stored copy is used")

        row = self.db.execute("SELECT sha256 FROM protocols WHERE version=?", (self.ext["version"],)).fetchone()
        if row is None:
            with D.transaction(self.db):
                self.db.execute("INSERT INTO protocols VALUES(?,?,?,?)", (self.ext["version"], self.ext_sha, C.dump(self.ext), self.now()))
        elif row["sha256"] != self.ext_sha:
            self.ext = json.loads(self.db.execute("SELECT body FROM protocols WHERE version=?", (self.ext["version"],)).fetchone()["body"])
            with D.transaction(self.db):
                D.incident(self.db, self.now(), "protocol_file_changed", self.ext["version"], "extension file differs from the frozen stored copy; the stored copy is used")

    def _due(self, task, force=False):
        if force:
            return True
        r = self.db.execute("SELECT last_started_ms FROM task_state WHERE task=?", (task,)).fetchone()
        return r is None or r["last_started_ms"] is None or self.now() - r["last_started_ms"] >= INTERVALS[task]

    def _task(self, task, status, detail=None, started=None):
        now = self.now()
        self.db.execute("INSERT INTO task_state(task,last_started_ms,last_finished_ms,last_status,detail) VALUES(?,?,?,?,?) ON CONFLICT(task) DO UPDATE SET "
                        "last_started_ms=COALESCE(?,last_started_ms),last_finished_ms=excluded.last_finished_ms,last_status=excluded.last_status,detail=excluded.detail",
                        (task, started or now, now, status, C.dump(detail or {}), started))

    # ---------------------------------------------------------------- main entry
    def run(self, mode="cycle", force=False, trigger="unknown"):
        started = self.now()
        with D.transaction(self.db):
            run_id = self.db.execute("INSERT INTO engine_runs(started_ms,status,software,protocol_sha,trigger_source,mode) VALUES(?,?,?,?,?,?)",
                                     (started, "RUNNING", C.SOFTWARE_VERSION, self.proto_sha, trigger, mode)).lastrowid
        summary, error = {}, None
        budget = resources.Budget(C.RESOURCES["max_runtime_s"])
        try:
            r = self.readings()
            light_ok, why = resources.decide(r, heavy=False)
            if not light_ok:
                summary["deferred"] = why
                with D.transaction(self.db):
                    D.incident(self.db, self.now(), "resource_deferral", "disk", why)
                    self.db.execute("UPDATE engine_runs SET finished_ms=?,status='DEFERRED',summary=? WHERE run_id=?", (self.now(), C.dump(summary), run_id))
                return dict(run_id=run_id, status="COMPLETED", error=None, summary=summary)
            heavy_ok, hwhy = resources.decide(r, heavy=True)
            with D.transaction(self.db):
                # only a run of the same lane can be superseded: a light observer must never mark a concurrently running heavy analysis as abandoned
                n = self.db.execute("UPDATE engine_runs SET status='ABANDONED',finished_ms=? WHERE status='RUNNING' AND run_id<>? AND coalesce(mode,'cycle')=?",
                                    (self.now(), run_id, mode)).rowcount
                if n:
                    D.audit(self.db, self.now(), "recovered_after_interruption", None, dict(abandoned_runs=n))
                self.db.execute("INSERT INTO resource_usage(run_id,at_ms,loadavg,free_disk_mb,free_mem_mb,db_mb,decision) VALUES(?,?,?,?,?,?,?)",
                                (run_id, self.now(), r["loadavg"], r["free_disk_mb"], r["free_mem_mb"],
                                 (self.paths.db.stat().st_size / 1e6) if self.paths.db.exists() else None, "run" if heavy_ok else "defer: " + hwhy))
            summary.update(recovered=n, heavy_allowed=heavy_ok, resource_note=hwhy)
            self.loaded = optional.load_all(self.paths, self.now())
            full = ["observe", "reliability", "deterioration", "replay", "netpaper", "review", "generate"]
            order = {"cycle": full, "all": full, "light": ["observe", "review", "generate"], "heavy": ["reliability", "deterioration", "replay", "netpaper"],
                     "export": [], "status": []}.get(mode, [mode])
            heavy = set(HEAVY)
            for name in order:
                if budget.exhausted():
                    summary[name] = "skipped: run-time budget exhausted"
                    continue
                if name in heavy and not heavy_ok:
                    summary[name] = f"deferred: {hwhy}"
                    continue
                try:
                    summary[name] = getattr(self, name)(force, budget)
                except Exception as err:   # one failing task never stops the others
                    summary[name] = f"failed: {type(err).__name__}: {err}"
                    with D.transaction(self.db):
                        D.incident(self.db, self.now(), "task_failed", name, f"{type(err).__name__}: {err}"[:300])
            if self.export_enabled and mode in ("cycle", "all", "export", "light", "heavy"):
                from reporting import export
                summary["export"] = export.publish(self.db, self.paths, self.now(), self.proto, self.source_health, optional.status(self.paths, self.now(), self.loaded),
                                                   ext=self.ext, loaded=self.loaded)
            status = "COMPLETED"
        except Exception as err:
            status, error = "FAILED", f"{type(err).__name__}: {err}"
            with D.transaction(self.db):
                D.incident(self.db, self.now(), "engine_error", mode, error[:300])
        with D.transaction(self.db):
            self.db.execute("UPDATE engine_runs SET finished_ms=?,status=?,summary=?,error=? WHERE run_id=?", (self.now(), status, C.dump(summary), error, run_id))
        return dict(run_id=run_id, status=status, error=error, summary=summary)

    # ---------------------------------------------------------------- policies
    def policies(self, roles=None):
        q = "SELECT * FROM weighting_policies" + (" WHERE role IN (%s)" % ",".join("?" * len(roles)) if roles else "") + " ORDER BY created_ms, policy_id"
        return self.db.execute(q, tuple(roles or ())).fetchall()

    def _register(self, item, now, provenance="AUTONOMOUS"):
        hyp = K.hypothesis_for(item, self.proto)
        self.db.execute("INSERT OR IGNORE INTO weighting_policies(policy_id,kind,config,config_hash,parent,hypothesis_id,created_ms,role,provenance) VALUES(?,?,?,?,?,?,?,?,?)",
                        (item["id"], item["kind"], C.dump(item["config"]), item["config_hash"], "central_replica@1" if item["role"] == "challenger" else None,
                         hyp["hypothesis_id"], now, item["role"], provenance))
        self.db.execute("INSERT OR IGNORE INTO research_hypotheses VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (hyp["hypothesis_id"], item["id"], hyp["question"], hyp["primary_metric"], C.dump(hyp["secondary_metrics"]), C.dump(hyp["criteria"]),
                         hyp["criteria_digest"], hyp["required_blocks"], self.proto["version"], now))
        if item["role"] == "challenger":
            self.db.execute("INSERT OR IGNORE INTO policy_status(policy_id,verdict,reason,updated_ms) VALUES(?,?,?,?)",
                            (item["id"], C.V_SHADOW, "registered; waiting for prospective shadow evidence", now))
        D.audit(self.db, now, "policy_registered", item["id"], dict(role=item["role"], hypothesis=hyp["hypothesis_id"]), provenance)

    def generate(self, force=False, budget=None):
        """Bounded, memory-aware instantiation of approved policies from the frozen grids. It cannot invent new algorithms."""
        if not self._due("generate", force):
            return "not due"
        now, started = self.now(), self.now()
        b = self.proto["budget"]
        made, skipped = [], []
        with D.transaction(self.db):
            have = {r["policy_id"] for r in self.db.execute("SELECT policy_id FROM weighting_policies")}
            for item in [i for i in K.catalog(self.proto) if i["role"] != "challenger" and i["id"] not in have]:
                self._register(item, now)
                made.append(item["id"])
            ext_kinds = ",".join("'%s'" % k for k in C.EXTENSION_KINDS)
            live = "verdict NOT IN ('NO_MEASURABLE_IMPROVEMENT','DEGRADED','RESEARCH_REJECTED','RESEARCH_ACCEPTED','INTEGRITY_FAILURE')"
            active = self.db.execute(f"SELECT count(*) FROM policy_status WHERE {live} AND policy_id NOT IN (SELECT policy_id FROM weighting_policies WHERE kind IN ({ext_kinds}))").fetchone()[0]
            ext_active = self.db.execute(f"SELECT count(*) FROM policy_status WHERE {live} AND policy_id IN (SELECT policy_id FROM weighting_policies WHERE kind IN ({ext_kinds}))").fetchone()[0]
            today = self.db.execute("SELECT count(*) FROM weighting_policies WHERE role='challenger' AND created_ms>?", (now - C.DAY,)).fetchone()[0]
            settled = self.db.execute("SELECT count(*) FROM observations WHERE y IS NOT NULL").fetchone()[0]
            regime_ok = bool(self.loaded and self.loaded["regime"].available)
            for item in [i for i in K.catalog(self.proto) if i["role"] == "challenger" and i["id"] not in have]:
                if item.get("extension"):
                    if ext_active >= self.ext["budget"]["max_extension_challengers"]:
                        continue
                    if item.get("requires") == "regime" and not regime_ok:
                        skipped.append(dict(policy=item["id"], reason="Market Regime Intelligence has not published usable labels; the policy is not registered until it does"))
                        continue
                elif active >= b["max_active_challengers"] or today >= b["max_new_challengers_per_day"]:
                    continue                # the original lane is full or rate-limited today; extension challengers have their own budget
                ok, why = memory.consult(self.db, item["kind"], settled)
                if not ok:
                    skipped.append(dict(policy=item["id"], reason=why))
                    continue
                self._register(item, now)
                made.append(item["id"])
                if item.get("extension"):
                    ext_active += 1
                else:
                    active += 1
                    today += 1
            self._task("generate", "OK", dict(created=made, skipped=skipped), started)
        return dict(created=made, skipped=skipped)

    # ---------------------------------------------------------------- observe: ingest, settle, register shadow decisions
    def observe(self, force=False, budget=None):
        started = self.now()
        self.generate(force=True) if not self.policies() else None
        decisions, health = self.source.read()
        self.source_health = {"central": health}
        with D.transaction(self.db):
            now = self.now()
            self.db.execute("INSERT INTO source_health VALUES(?,?,?,?,?) ON CONFLICT(source) DO UPDATE SET at_ms=excluded.at_ms,status=excluded.status,"
                            "latest_source_ms=excluded.latest_source_ms,detail=excluded.detail", ("central", now, health["status"], health.get("latest_source_ms"), health.get("detail")))
            for asset, slot, why in health.get("skipped", []):
                D.incident(self.db, now, "source_decision_skipped", f"{asset}:{slot}", why)
            if health["status"] != "ok":
                D.incident(self.db, now, "source_unavailable", "central", health.get("detail") or health["status"])
                self._task("observe", "SOURCE_" + health["status"].upper(), health, started)
                return dict(source=health["status"], detail=health.get("detail"))
            ing = shadow.ingest(self.db, now, decisions)
            labels = (self.loaded or optional.load_all(self.paths, now))["regime"]
            rec, unl = regimes.record(self.db, now, labels, self.ext["regime"]["max_label_age_ms"])
            if labels.health["status"] in ("invalid", "unsupported_schema", "stale"):
                D.incident(self.db, now, "integration_unusable", "regime", labels.health["detail"][:200])
            reg = shadow.register(self.db, now, self.proto, self.policies(), ext=self.ext, context=self._context(now))
            self._task("observe", "OK", dict(ingest=ing, regimes=dict(recorded=rec, unlabelled=unl, status=labels.health["status"]), shadow=reg), started)
        return dict(ingest=ing, shadow=reg)

    def _context(self, now):
        """Optional sibling context attached to member explanations. Informative only: it is never an input to a weight."""
        from adapters import attribution as att, rehabilitation as reh
        got = self.loaded or optional.load_all(self.paths, now)
        out = {}
        for asset in C.ASSETS:
            out[asset] = {}
            for m in C.MEMBERS:
                ctx = {}
                r = reh.context_for(got["rehabilitation"], asset, m)
                a = att.context_for(got["attribution"], asset, m)
                if r:
                    ctx["rehabilitation"] = r
                if a:
                    ctx["attribution"] = a
                out[asset][m] = ctx
        return out

    # ---------------------------------------------------------------- evidence snapshots
    def _history_old_first(self, asset, limit=3000):
        rows = settled_before(self.db, asset, self.now() + C.B * 100, limit)
        return list(reversed(rows))

    def reliability(self, force=False, budget=None):
        if not self._due("reliability", force):
            return "not due"
        started, now, n = self.now(), self.now(), 0
        with D.transaction(self.db):
            for asset in C.ASSETS:
                hist = self._history_old_first(asset)
                if not hist:
                    continue
                for m in C.MEMBERS:
                    v = hist[-1]["inputs"][m]["v"]
                    for win, body in analysis.windows(hist, m, v, self.proto).items():
                        self.db.execute("INSERT OR IGNORE INTO reliability VALUES(?,?,?,?,?,?)", (asset, m, v, win, now, C.dump(body)))
                        n += 1
                self.db.execute("INSERT OR IGNORE INTO correlations VALUES(?,?,?)", (asset, now, C.dump(analysis.correlation_matrix(hist, self.proto))))
            self._task("reliability", "OK", dict(rows=n), started)
        return dict(rows=n)

    def deterioration(self, force=False, budget=None):
        if not self._due("deterioration", force):
            return "not due"
        started, now, out = self.now(), self.now(), {}
        with D.transaction(self.db):
            for asset in C.ASSETS:
                hist = self._history_old_first(asset)
                for m in C.MEMBERS:
                    if not hist:
                        state, detail = "INSUFFICIENT_EVIDENCE", dict(n=0)
                    else:
                        state, detail = analysis.deterioration(hist, m, hist[-1]["inputs"][m]["v"], self.proto)
                    self.db.execute("INSERT OR IGNORE INTO deterioration VALUES(?,?,?,?,?)", (asset, m, now, state, C.dump(detail)))
                    out[f"{asset}:{m}"] = state
            self._task("deterioration", "OK", out, started)
        return out

    def replay(self, force=False, budget=None):
        """Walk-forward historical reconstruction on already settled Central history. Skipped (and reported) without enough history."""
        if not self._due("replay", force):
            return "not due"
        started, now = self.now(), self.now()
        need = self.proto["replay"]["min_history_slots"]
        obs = [dict(asset=r["asset"], slot=r["slot"], at=r["at_ms"], inputs=json.loads(r["inputs"]), y=r["y"], scored=r["scored_ms"], central_p=r["central_p"],
                    central_decision=r["central_decision"], regime=r["regime"]) for r in self.db.execute(
                        "SELECT o.*, g.regime AS regime FROM observations o LEFT JOIN observation_regimes g ON g.asset=o.asset AND g.slot=o.slot ORDER BY o.slot")]
        settled = sum(1 for o in obs if o["y"] is not None)
        if settled < need + 30:
            with D.transaction(self.db):
                self._task("replay", "INSUFFICIENT_HISTORY", dict(settled=settled, needed=need + 30), started)
            return dict(status="INSUFFICIENT_HISTORY", settled=settled, needed=need + 30)
        done = {}
        deadline = time.monotonic() + 90
        for pol in self.policies():
            cfg = json.loads(pol["config"])
            rows, state = replay.replay(obs, cfg, self.proto, deadline=deadline, ext=self.ext)
            if rows:
                with D.transaction(self.db):
                    self.db.execute("INSERT OR IGNORE INTO backtests(policy_id,asset,period,computed_ms,result) VALUES(?,?,?,?,?)",
                                    (pol["policy_id"], "ALL", "walk_forward", now, C.dump(dict(summary=replay.summarize(rows, self.proto), state=state))))
            done[pol["policy_id"]] = state
            if state != "COMPLETE":
                break
        with D.transaction(self.db):
            self._task("replay", "OK", done, started)
        return done

    # ---------------------------------------------------------------- net paper performance (counterfactual, supplementary)
    def netpaper(self, force=False, budget=None):
        """Settle every strategy's shadow decisions on the trades Central itself opened, using Central's own fee/funding/liquidation mechanics.
        Heavy (reads the public paper feed and archived books). Fails closed: a changed Central rule disables it and is reported."""
        if not self._due("netpaper", force):
            return "not due"
        started, now = self.now(), self.now()
        orders, health = self.source.orders() if hasattr(self.source, "orders") else ([], dict(status="unavailable", detail="source has no orders"))
        with D.transaction(self.db):
            added = netpaper.store_references(self.db, orders, now) if orders else 0
        if not self.db.execute("SELECT 1 FROM netpaper_reference LIMIT 1").fetchone():
            with D.transaction(self.db):
                self._task("netpaper", "NO_REFERENCE_TRADES", dict(orders=health, detail="Central has no closed paper trades to use as a reference yet"), started)
            return dict(status="NO_REFERENCE_TRADES")
        try:
            mech = (self.mechanics_fn or (lambda: mechanics.load(self.paths, self.ext["netpaper"]["mechanics_sha256"])))()
        except mechanics.MechanicsUnavailable as err:
            with D.transaction(self.db):
                D.incident(self.db, now, "netpaper_unavailable", "mechanics", str(err)[:300])
                self._task("netpaper", "UNAVAILABLE", dict(reason=str(err), orders=health), started)
            return dict(status="UNAVAILABLE", reason=str(err))
        strategies = netpaper.strategy_ids(self.db)
        try:
            with mechanics.public_feeds(self.paths) as feeds:
                # every row is an idempotent immutable insert; autocommit keeps each write lock short so the light observer is never blocked behind this heavy task
                res = netpaper.settle_pending(self.db, now, self.ext, strategies, mech, feeds, budget or resources.Budget(C.RESOURCES["max_runtime_s"]))
        except Exception as err:
            why = f"{type(err).__name__}: {err}"[:300]
            with D.transaction(self.db):
                D.incident(self.db, now, "netpaper_feed_unavailable", "feeds", why)
                self._task("netpaper", "FEED_UNAVAILABLE", dict(reason=why), started)
            return dict(status="FEED_UNAVAILABLE", reason=why)
        with D.transaction(self.db):
            self._task("netpaper", "OK", dict(res, new_references=added, central_orders=len(orders), mechanics=mech["hashes"]), started)
        return dict(res, new_references=added)

    # ---------------------------------------------------------------- independent evaluation
    def review(self, force=False, budget=None):
        if not self._due("review", force):
            return "not due"
        started, now, out = self.now(), self.now(), {}
        challengers = self.db.execute("SELECT p.policy_id,p.kind,p.config_hash FROM weighting_policies p JOIN policy_status s USING(policy_id) WHERE p.role='challenger'").fetchall()
        family = max(1, len(challengers))
        for p in challengers:
            st = self.db.execute("SELECT verdict FROM policy_status WHERE policy_id=?", (p["policy_id"],)).fetchone()["verdict"]
            if st in C.TERMINAL:
                continue
            rv = R.review(self.db, now, self.proto, p["policy_id"], family)
            out[p["policy_id"]] = rv["verdict"]
            with D.transaction(self.db):
                if rv["final"]:
                    s = rv["summary"]
                    rid = "RV-" + digest([p["policy_id"], s["window"]])[:12]
                    self.db.execute("INSERT OR IGNORE INTO statistical_reviews VALUES(?,?,?,?,?,?,?,?,?)",
                                    (rid, p["policy_id"], self.proto["version"], s["window"]["first_block"], s["window"]["end_block"], family, C.dump(dict(rv, summary=s)), rv["verdict"], now))
                    self.db.execute("UPDATE policy_status SET verdict=?,reason=?,updated_ms=? WHERE policy_id=?", (rv["verdict"], rv["reason"], now, p["policy_id"]))
                    memory.record(self.db, now, p["policy_id"], p["kind"], p["config_hash"], rv["verdict"], s.get("n", 0), memory.finding_for(dict(id=p["policy_id"]), rv))
                    if rv["verdict"] == C.V_ACCEPTED:
                        self.db.execute("INSERT OR IGNORE INTO promotion_decisions(policy_id,level,decision,reason,evidence_ref,decided_ms) VALUES(?,?,?,?,?,?)",
                                        (p["policy_id"], 1, "RESEARCH_ACCEPTED", rv["reason"], rid, now))
                    D.audit(self.db, now, "review_completed", p["policy_id"], dict(verdict=rv["verdict"], review=rid))
                else:
                    self.db.execute("UPDATE policy_status SET verdict=?,reason=?,updated_ms=? WHERE policy_id=?", (rv["verdict"], rv["reason"], now, p["policy_id"]))
            self._champion(now)
        with D.transaction(self.db):
            self._task("review", "OK", out, started)
        return out

    def _champion(self, now):
        """Level 2: the best research-accepted policy becomes the primary shadow champion. Level 3 (production) is never reachable."""
        rows = self.db.execute("SELECT r.policy_id,r.body FROM statistical_reviews r JOIN policy_status s USING(policy_id) WHERE s.verdict='RESEARCH_ACCEPTED'").fetchall()
        if not rows:
            return
        best = max(rows, key=lambda r: json.loads(r["body"])["summary"]["gain"])["policy_id"]
        last = self.db.execute("SELECT policy_id FROM champion_history WHERE level=2 ORDER BY id DESC LIMIT 1").fetchone()
        if not last or last["policy_id"] != best:
            with D.transaction(self.db):
                self.db.execute("INSERT INTO champion_history(at_ms,policy_id,level,reason) VALUES(?,?,2,?)", (now, best, "highest independently accepted paired Brier gain"))
                self.db.execute("INSERT OR IGNORE INTO promotion_decisions(policy_id,level,decision,reason,decided_ms) VALUES(?,?,?,?,?)",
                                (best, 2, "SHADOW_CHAMPION", "best accepted research policy; production activation is disabled", now))


LANE_OF = {"observe": "light", "review": "light", "generate": "light", "light": "light", "reliability": "heavy", "deterioration": "heavy", "replay": "heavy",
           "netpaper": "heavy", "heavy": "heavy"}


def lanes_for(mode):
    """The light observer and the heavy analysis use separate single-instance locks so a long heavy task can never make the observer miss a registration window."""
    return [LANE_OF[mode]] if mode in LANE_OF else ["light", "heavy"]


def main(argv=None):
    ap = argparse.ArgumentParser(description="JEV Dynamic Model Weighting Engine (one bounded execution, shadow mode only)")
    ap.add_argument("--root", default=str(Path.home() / "weighting-lab"))
    ap.add_argument("--home", default=None)
    ap.add_argument("--mode", default="cycle", choices=["cycle", "light", "heavy", "observe", "reliability", "deterioration", "replay", "netpaper", "review", "generate", "export", "status"])
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--trigger", default="manual", choices=["timer", "manual", "boot"])
    args = ap.parse_args(argv)
    paths = C.Paths(args.root, args.home)
    paths.ensure()
    lanes = lanes_for(args.mode)
    locks = []
    for lane in lanes:
        lk = resources.Lock(paths.locks / f"engine-{lane}.lock")
        if not lk.acquire():
            for held in locks:
                held.release()
            print(f"another {lane} instance is running; exiting", file=sys.stderr)
            return 0
        locks.append(lk)
    try:
        eng = Engine(paths)
        if args.force:
            with D.transaction(eng.db):
                eng.db.execute("INSERT INTO manual_actions(at_ms,ref,detail,provenance) VALUES(?,?,?,?)", (eng.now(), args.mode, "forced run from the command line", "MANUAL"))
        if args.mode == "status":
            print(json.dumps(dict(schema=D.schema_version(eng.db), protocol=eng.proto["version"], policies=eng.db.execute("select count(*) from weighting_policies").fetchone()[0],
                                  observations=eng.db.execute("select count(*) from observations").fetchone()[0])))
            return 0
        res = eng.run(args.mode, args.force, args.trigger)
        print(json.dumps(res, default=str)[:4000])
        return 0 if res["status"] == "COMPLETED" else 1
    finally:
        for lk in locks:
            lk.release()


if __name__ == "__main__":
    sys.exit(main())
