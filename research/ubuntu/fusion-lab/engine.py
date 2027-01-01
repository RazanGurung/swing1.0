"""Central Decision Fusion engine: AUTONOMOUS PAPER TRADING ONLY.

Tasks (each a separate timer, each safe to repeat; a crash or downtime never invents a trade):
  observer   at every 4h close: read the five engines' published decision-time evidence and Central's frozen forecasts, run the 22-stage decision for every active portfolio
             (primary, frozen baseline, ablations, challengers), register it immutably and open the paper position. Registers nothing after the entry window has closed.
  positions  re-simulate each open position from its frozen specification, settle final outcomes exactly once, record equity.
  analysis   (heavy) attribution, counterfactuals, mistake memory, bounded self-improvement lifecycle.
  evaluator  (heavy) independent matched evaluation against Central and all benchmarks, snapshot publication."""
import argparse
import json
import sys
import time
import traceback
from contextlib import closing
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import adapters  # noqa: E402
import central_view as cv  # noqa: E402
import database as D  # noqa: E402
import portfolio as PF  # noqa: E402
import receiver as RC  # noqa: E402
import resources  # noqa: E402
from configuration import ASSETS, B, MODE, SOFTWARE_VERSION, Paths, dump, load_protocol, sha  # noqa: E402
from pipeline import decide, pair_key  # noqa: E402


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
        self.db = D.open_db(self.paths.db)
        D.migrate(self.db, self.now)
        self.sim, self.sim_error = None, None
        try:
            import simlib
            self.sim = simlib.Sim(self.paths.home, self.paths.central_dir)
        except Exception as e:                      # the shared library or Central's pinned mechanics are unavailable: fail closed
            self.sim_error = f"{type(e).__name__}: {e}"
        self.freeze_protocol()
        self.ensure_portfolios()

    # ---- protocol and portfolios ------------------------------------------------
    def freeze_protocol(self):
        row = self.db.execute("SELECT sha256 FROM fusion_protocols WHERE version=?", (self.proto["protocol"],)).fetchone()
        if row is None:
            self.db.execute("INSERT INTO fusion_protocols VALUES(?,?,?,?)", (self.proto["protocol"], self.proto_sha, dump(self.proto), self.now))
        elif row["sha256"] != self.proto_sha:
            raise ProtocolChanged("the frozen protocol file changed; a new protocol version is required")

    def meta(self, key, default=None):
        r = self.db.execute("SELECT value FROM fusion_meta WHERE key=?", (key,)).fetchone()
        return json.loads(r[0]) if r else default

    def set_meta(self, key, value):
        self.db.execute("INSERT INTO fusion_meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))

    def register_policy(self, policy_id, params, parent=None, note=None):
        h = sha(dump(dict(id=policy_id, params=params)).encode())
        if not self.db.execute("SELECT 1 FROM fusion_policies WHERE policy_id=?", (policy_id,)).fetchone():
            self.db.execute("INSERT INTO fusion_policies VALUES(?,?,?,?,?,?)", (policy_id, dump(params), h, parent, self.now, note))
        return policy_id

    def add_portfolio(self, portfolio_id, kind, policy_id, note=None):
        if not self.db.execute("SELECT 1 FROM fusion_portfolios WHERE portfolio_id=?", (portfolio_id,)).fetchone():
            self.db.execute("INSERT INTO fusion_portfolios VALUES(?,?,?,?,?,?)", (portfolio_id, kind, policy_id, self.now, self.proto["account"]["initial_equity_usd"], note))
            self.db.execute("INSERT INTO fusion_policy_events(policy_id,at_ms,event,detail) VALUES(?,?,?,?)", (policy_id, self.now, "ACTIVE", portfolio_id))

    def ensure_portfolios(self):
        with D.tx(self.db):
            pol = self.proto["policies"]
            self.register_policy("primary@1", pol["primary@1"], note="the policy Fusion starts with; it may be replaced only through the validated challenger lifecycle")
            self.register_policy("frozen_baseline@1", pol["frozen_baseline@1"], note="the original Fusion, frozen forever: the benchmark for 'is autonomous learning adding value'")
            self.add_portfolio("fusion-primary", "PRIMARY", "primary@1", "current Fusion")
            self.add_portfolio("fusion-frozen-baseline", "FROZEN", "frozen_baseline@1", "original Fusion, never changed")
            for name, over in self.proto["ablations"].items():
                params = dict(pol["primary@1"], **over)
                self.register_policy(name, params, parent="primary@1", note="ablation benchmark: one component removed")
                self.add_portfolio("fusion-ablation-" + name.split("@")[0].replace("_", "-"), "ABLATION", name, "ablation: " + name)
            if self.meta("epoch_ms") is None:
                self.set_meta("epoch_ms", (self.now // B + 1) * B)       # the matched comparison starts at the next 4h boundary; Central is never reset
                self.set_meta("primary_portfolio_id", "fusion-primary")

    def active_portfolios(self):
        out = []
        for p in self.db.execute("SELECT * FROM fusion_portfolios ORDER BY CASE kind WHEN 'PRIMARY' THEN 0 WHEN 'FROZEN' THEN 1 WHEN 'CHALLENGER' THEN 2 ELSE 3 END, portfolio_id"):
            last = self.db.execute("SELECT event FROM fusion_policy_events WHERE policy_id=? ORDER BY event_id DESC LIMIT 1", (p["policy_id"],)).fetchone()
            if last and last["event"] in ("RETIRED", "REJECTED"):
                continue
            out.append(p)
        return out

    def params(self, policy_id):
        return json.loads(self.db.execute("SELECT params FROM fusion_policies WHERE policy_id=?", (policy_id,)).fetchone()[0])

    # ---- run bookkeeping ----------------------------------------------------
    def start_run(self, mode, trigger):
        c = self.db.execute("INSERT INTO engine_runs(started_ms,status,trigger_source,software,protocol_sha,mode) VALUES(?,?,?,?,?,?)", (self.now, "RUNNING", trigger, SOFTWARE_VERSION, self.proto_sha, mode))
        return c.lastrowid

    def finish_run(self, run_id, status, summary=None, error=None):
        self.db.execute("UPDATE engine_runs SET finished_ms=?,status=?,summary=?,error=? WHERE run_id=?", (self.clock(), status, summary, (error or "")[:2000] or None, run_id))

    def task(self, name, status, detail=None, ok=True):
        t = self.clock()
        self.db.execute("INSERT INTO task_state(task,last_started_ms,last_finished_ms,last_status,detail,last_success_ms,completed_runs) VALUES(?,?,?,?,?,?,?) "
                        "ON CONFLICT(task) DO UPDATE SET last_started_ms=excluded.last_started_ms,last_finished_ms=excluded.last_finished_ms,last_status=excluded.last_status,detail=excluded.detail,"
                        "last_success_ms=CASE WHEN ? THEN excluded.last_finished_ms ELSE last_success_ms END, completed_runs=completed_runs+CASE WHEN ? THEN 1 ELSE 0 END",
                        (name, self.now, t, status, (detail or "")[:500], t if ok else None, 1 if ok else 0, 1 if ok else 0, 1 if ok else 0))

    def incident(self, kind, ref, detail, klass="INFRASTRUCTURE"):
        D.incident(self.db, self.now, kind, ref, detail, klass)

    # ---- learned context (from Fusion's own settled evidence only) -------------
    def learned_context(self, ledger):
        """Member correlation and regime-conditioned member skill, learned from Fusion's own recorded decisions whose Central-scored outcome is known. Never from future data."""
        pid = self.meta("primary_portfolio_id", "fusion-primary")
        rows = self.db.execute("SELECT d.decision_id,d.asset,d.slot,d.regime FROM fusion_decisions d WHERE d.portfolio_id=? ORDER BY d.slot DESC LIMIT 400", (pid,)).fetchall()
        inputs = {}
        for r in self.db.execute("SELECT decision_id,member,p_original FROM fusion_decision_inputs WHERE decision_id IN (SELECT decision_id FROM fusion_decisions WHERE portfolio_id=? ORDER BY slot DESC LIMIT 400)", (pid,)):
            inputs.setdefault(r["decision_id"], {})[r["member"]] = r["p_original"]
        members = self.proto["decision"]["model_members"]
        corr, skill = {}, {}
        vecs = [inputs[r["decision_id"]] for r in rows if r["decision_id"] in inputs and len(inputs[r["decision_id"]]) == len(members)]
        for i, a in enumerate(members):
            for b in members[i + 1:]:
                xs = [v[a] for v in vecs]
                ys = [v[b] for v in vecs]
                n = len(xs)
                if n >= 40:
                    mx, my = sum(xs) / n, sum(ys) / n
                    sx = sum((x - mx) ** 2 for x in xs) ** 0.5
                    sy = sum((y - my) ** 2 for y in ys) ** 0.5
                    if sx > 0 and sy > 0:
                        corr[pair_key(a, b)] = (sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy), n)
        acc = {}
        for r in rows:
            if not r["regime"] or r["decision_id"] not in inputs:
                continue
            try:
                y = ledger.execute("select y from decisions where c=? and i=?", (r["asset"], r["slot"])).fetchone()
            except Exception:
                y = None
            if not y or y[0] is None:
                continue
            for m, p in inputs[r["decision_id"]].items():
                a = acc.setdefault((r["regime"], m), [0, 0.0])
                a[0] += 1
                a[1] += (p - y[0]) ** 2
        skill = {k: (n, tot / n) for k, (n, tot) in acc.items()}
        return corr, skill

    # ---- the observer --------------------------------------------------------
    def observe(self, now=None):
        now = self.now if now is None else now
        if self.sim is None:
            self.incident("simulation_unavailable", "observer", self.sim_error or "unknown")
            return dict(status="UNAVAILABLE", reason=self.sim_error)
        slot = now // B - 1
        target = (slot + 2) * B
        epoch = self.meta("epoch_ms", 0)
        if target < epoch:
            return dict(status="BEFORE_EPOCH", slot=slot)
        if now >= target + self.proto["decision"]["entry_window_ms"]:
            return dict(status="ENTRY_WINDOW_CLOSED", slot=slot)
        made = []
        with closing(cv.ro(self.paths.ml_db)) as ml, closing(cv.ro(self.paths.structure_db)) as st, closing(cv.ro(self.paths.central_ledger)) as ledger, \
                self.sim.feeds(self.paths.feed_db, self.paths.books_db) as (feed, books):
            import fusion_predecision as bridge
            cache = {}
            live = self.clock is now_ms and now == self.now
            ctxs = {}
            for asset in ASSETS:
                fc = cv.forecasts(ml, st, asset, slot, now)
                inputs = adapters.gather(self.paths, self.proto, asset, slot, target, now)
                for name, inp in inputs.items():
                    if live and name in ("risk","execution"):
                        continue  # per-portfolio snapshots below
                    self.db.execute("INSERT INTO fusion_input_snapshots(engine,asof_ms,status,snapshot_id,generated_ms,detail) VALUES(?,?,?,?,?,?)", (name, now, inp.status, inp.snapshot_id, inp.generated_ms, (inp.reason or "")[:300]))
                ctxs[asset] = dict(asset=asset, slot=slot, target_ms=target, now=now, issued_ms=fc["issued_ms"] if fc else None, forecasts=fc["p"] if fc else None,
                                   central=cv.central_decision(ledger, asset, slot), inputs=inputs, market=cv.market(feed, books, self.sim.mech, asset, now, self.proto),
                                   knowledge=(lambda action, a=asset: adapters.knowledge_input(self.paths.knowledge_policy, a, slot, action, now, B)))
            order = sorted(ASSETS, key=lambda a: -max([abs(v - 0.5) for v in (ctxs[a]["forecasts"] or {"x": 0.5}).values()]))
            corr, skill = self.learned_context(ledger)
            for p in self.active_portfolios():
                if RC.entries_paused(self, p["portfolio_id"]):
                    continue                      # fail closed: a safety rollback with nothing safe to restore stops NEW entries of that portfolio only
                params = self.params(p["policy_id"])
                for asset in order:
                    if self.db.execute("SELECT 1 FROM fusion_decisions WHERE portfolio_id=? AND asset=? AND slot=?", (p["portfolio_id"], asset, slot)).fetchone():
                        continue
                    if ctxs[asset]["forecasts"] is None:
                        continue
                    if not 0 <= now - ctxs[asset]["issued_ms"] <= self.proto["decision"]["prospective_eligibility_ms"]:
                        continue  # no historical paper orders on a late start
                    with D.tx(self.db):
                        ctx = dict(ctxs[asset], portfolio=PF.portfolio_state(self.sim, self.db, p["portfolio_id"], p["initial_equity_usd"], self.proto["account"]["base_margin_usd"]),
                                   correlation=corr, regime_skill=skill)
                        stamp = now
                        if live and p["kind"] != "FROZEN":
                            items = bridge.prepare(ctx, params, p["portfolio_id"], self.paths.home/"execution-lab/state/execution.db", self.clock, cache)
                            stamp = self.clock()
                            if not now <= stamp < target or stamp-now > 5000 or stamp-ctx["issued_ms"] > self.proto["decision"]["prospective_eligibility_ms"]:
                                continue
                            ctx["now"] = stamp
                            ctx["inputs"] = dict(ctx["inputs"])
                            for name,(inp,body) in items.items():
                                if not now <= inp.generated_ms <= stamp:
                                    raise ValueError("pre-decision clock discontinuity")
                                ctx["inputs"][name] = inp
                                self.db.execute("INSERT INTO fusion_input_snapshots(engine,asof_ms,status,snapshot_id,generated_ms,detail) VALUES(?,?,?,?,?,?)", (name,stamp,inp.status,inp.snapshot_id,inp.generated_ms,body))
                        rec = decide(ctx, p["policy_id"], params, self.proto, p["portfolio_id"])
                        c = ctx.get("central")
                        if c and c.get("decision") in ("long", "short"):
                            rec["central_leverage"] = None
                        self.record(rec, stamp)
                        if rec["action"] == "TRADE":
                            pid = PF.open_position(self.sim, self.db, rec, dict(initial=p["initial_equity_usd"]), stamp, self.proto)
                            if pid is None:
                                self.incident("position_not_opened", rec["decision_id"], "insufficient available capital at registration")
                        made.append((p["portfolio_id"], asset, rec["action"], rec["leverage"]))
        return dict(status="OK", slot=slot, decisions=made)

    def record(self, rec, now):
        stages = dump(rec["stages"])
        body = dump(dict(plan=rec.get("plan"), hash=rec["hash"]))
        self.db.execute("INSERT INTO fusion_decisions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (rec["decision_id"], rec["portfolio_id"], rec["policy_id"], rec["asset"], rec["slot"], rec["target_ms"], rec["decided_ms"], now, rec["provenance"], rec["action"], rec["side"], rec["leverage"],
                         rec["margin_usd"], rec["risk_budget_usd"], rec["p_fused"], rec["uncertainty"], rec["ev_usd"], rec["score_usd"], rec["regime"], rec["regime_fallback"], rec["central_p"], rec["central_decision"],
                         rec["central_leverage"], rec["no_trade_reason"], stages, body))
        for i in rec["inputs"]:
            self.db.execute("INSERT INTO fusion_decision_inputs VALUES(?,?,?,?,?,?,?,?)", (rec["decision_id"], i["member"], i["p_original"], i["eligible"], i["eligibility"], i["rehab_level"], i["weight"], i["exclusion_reason"]))
        alts = list(rec["alternatives"])
        if not any(a["leverage"] == 0 for a in alts):
            alts.insert(0, dict(leverage=0, ev_usd=0.0, risk_usd=0.0, p_liquidation=0.0, score_usd=0.0, feasible=1, rejection=None))
        for a in alts:
            chosen = 1 if (a["leverage"] == rec["leverage"]) else 0
            self.db.execute("INSERT INTO fusion_alternatives VALUES(?,?,?,?,?,?,?,?,?)", (rec["decision_id"], a["leverage"], a["ev_usd"], a["risk_usd"], a["p_liquidation"], a["score_usd"], a["feasible"], a["rejection"], chosen))
        for u in rec["engine_usage"]:
            self.db.execute("INSERT INTO fusion_engine_usage VALUES(?,?,?,?,?,?,?)", (rec["decision_id"], u["engine"], u["status"], u["used"], u["fallback"], u["influence"], u["detail"]))
        if self.meta("brain_learning_enabled", False) and rec["portfolio_id"] == self.meta("primary_portfolio_id", "fusion-primary"):
            import brain_skills as BS                     # recorded BEFORE any outcome exists; annotates only, never changes the decision
            BS.annotate(self.db, rec["decision_id"], now)

    # ---- the position manager --------------------------------------------------
    def positions(self, now=None):
        now = self.now if now is None else now
        if self.sim is None:
            self.incident("simulation_unavailable", "positions", self.sim_error or "unknown")
            return dict(status="UNAVAILABLE", reason=self.sim_error)
        out, live = {}, {}
        grace = self.proto["decision"].get("settle_grace_ms", 86_400_000)
        with self.sim.feeds(self.paths.feed_db, self.paths.books_db) as (feed, books):
            market = self.sim.market(feed, books)
            for p in self.active_portfolios():
                with D.tx(self.db):
                    r = PF.manage(self.sim, self.db, p["portfolio_id"], now, market, grace)
                    PF.equity_point(self.sim, self.db, p["portfolio_id"], p["initial_equity_usd"], now, r["unrealized"])
                for pid, why in r["unresolved"]:
                    self.incident("position_unresolved", pid, why)
                out[p["portfolio_id"]] = dict(settled=len(r["settled"]), open=len(r["open"]), unrealized=r["unrealized"])
                live[p["portfolio_id"]] = r["live"]
            self.set_meta("live_positions", dict(at_ms=now, positions=live))
        return dict(status="OK", portfolios=out)

    # ---- tick ----------------------------------------------------------------
    def tick(self, mode="observer", trigger="timer"):
        run = self.start_run(mode, trigger)
        summary, status, err = None, "COMPLETED", None
        try:
            ok, why = resources.decide(resources.sample(self.paths.root), heavy=mode in ("analysis", "evaluator"))
            if not ok:
                self.task(mode, "DEFERRED", why, ok=False)
                self.finish_run(run, "DEFERRED", summary=why)
                return dict(status="DEFERRED", reason=why)
            res = {}
            if mode == "status":
                res["status"] = dict(software=SOFTWARE_VERSION, protocol_sha=self.proto_sha[:16], simulation_available=self.sim is not None, simulation_error=self.sim_error,
                                     portfolios=[p["portfolio_id"] for p in self.active_portfolios()], epoch_ms=self.meta("epoch_ms"))
            elif mode == "observer":
                res["observe"] = self.observe()
                res["positions"] = self.positions()
            elif mode == "positions":
                res["positions"] = self.positions()
            elif mode == "analysis":
                import analysis
                res["analysis"] = analysis.run(self, self.now)
            elif mode == "evaluator":
                import evaluator
                res["evaluator"] = evaluator.run(self, self.now)
            if mode != "status":
                import publish
                res["publish"] = publish.run(self, self.now, light=mode in ("observer", "positions"))
            summary = json.dumps(res, default=str)[:900]
            self.task(mode, "COMPLETED", summary)
        except Exception as e:
            status, err = "FAILED", f"{type(e).__name__}: {e}\n{traceback.format_exc()[-1500:]}"
            self.task(mode, "FAILED", str(e)[:300], ok=False)
            self.incident("task_failed", mode, f"{type(e).__name__}: {e}")
        self.finish_run(run, status, summary, err)
        return dict(status=status, summary=summary, error=err)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path.home() / "fusion-lab"))
    ap.add_argument("--home", default=None)
    ap.add_argument("--mode", default="observer", choices=("status", "observer", "positions", "analysis", "evaluator"))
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
