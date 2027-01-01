"""Autonomous Risk, Leverage and Capital Allocation Intelligence Engine: one bounded execution per timer tick. SHADOW RESEARCH ONLY.

Light lane (never waits on heavy work): ingest Central's opportunities, register every policy's risk decision before the outcome exists, settle decisions against
Central's own complete leverage trials, account portfolios and drawdown, run the frozen review, generate bounded challengers, publish snapshots.
Heavy lane (through the shared guard): read-only market context from the public feed (venue leverage, funding, BTC/ETH correlation).

Nothing here changes Central, an order, a leverage, a margin or a position in any real or paper account."""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import configuration as C  # noqa: E402
import database as D  # noqa: E402
import resources  # noqa: E402
import stats  # noqa: E402
from adapters import central as central_adapter, mechanics, regime as regime_adapter, weighting as weighting_adapter  # noqa: E402
from allocation import joint  # noqa: E402
from drawdown import state as dd  # noqa: E402
from evaluation import performance as perf  # noqa: E402
from learning import findings  # noqa: E402
from policies import catalog, decide as dec  # noqa: E402

MIN = 60_000
GRACE_MS = 15 * MIN                 # a decision is prospective only if registered within this long after Central's entry, before any outcome exists
INTERVALS = dict(ingest=0, decide=0, settle=0, evaluate=5 * MIN, review=15 * MIN, generate=24 * 60 * MIN, market=60 * MIN)
LIGHT = ("ingest", "decide", "settle", "evaluate", "review", "generate")
HEAVY = ("market",)
LANE_OF = {**{t: "light" for t in LIGHT}, **{t: "heavy" for t in HEAVY}, "light": "light", "heavy": "heavy"}
REF = 500.0                         # Central's trial margin: the vector holds USD at this margin


class Engine:
    def __init__(self, paths, source=None, now_fn=None, readings_fn=None, protocol_path=None, export=True, mechanics_fn=None):
        self.paths = paths
        paths.ensure()
        self.now = now_fn or (lambda: int(time.time() * 1000))
        self.readings = readings_fn or (lambda: resources.sample(paths.root))
        self.db = D.open_engine_db(paths.db, protected=paths.protected())
        self.source = source or central_adapter.CentralSource(paths)
        self.export_enabled = export
        self.proto, self.proto_sha = C.load_protocol(protocol_path)
        self._mechanics_fn = mechanics_fn or (lambda: mechanics.load(paths, self.proto["mechanics_sha256"]))
        self._mech = "unset"
        self._init_protocol()

    def close(self):
        try:
            self.db.close()
        except Exception:
            pass

    # ------------------------------------------------------------------ setup
    def _init_protocol(self):
        now = self.now()
        row = self.db.execute("SELECT sha256, body FROM protocols WHERE version=?", (self.proto["version"],)).fetchone()
        if row is None:
            with D.transaction(self.db):
                self.db.execute("INSERT INTO protocols VALUES(?,?,?,?)", (self.proto["version"], self.proto_sha, C.dump(self.proto), now))
        elif row["sha256"] != self.proto_sha:
            with D.transaction(self.db):
                D.incident(self.db, now, "protocol_file_changed", self.proto["version"], "protocol file differs from the frozen stored copy; the stored copy is used")
            self.proto, self.proto_sha = json.loads(row["body"]), row["sha256"]

    def mech(self):
        """Central's own (hash-pinned) mechanics, or None. A mismatch disables only the policies that need Central's code; it is recorded, never ignored."""
        if self._mech == "unset":
            try:
                self._mech = self._mechanics_fn()
                self._health("central_code", "available", None, "reused unmodified; hashes " + ", ".join(f"{k}={v[:10]}" for k, v in self._mech["hashes"].items()))
            except Exception as err:
                self._mech = None
                self._health("central_code", "unavailable", None, f"{type(err).__name__}: {err}"[:300])
                detail = f"{type(err).__name__}: {err}"[:300]
                if self.db.in_transaction:      # the caller already holds the write transaction; join it instead of nesting
                    D.incident(self.db, self.now(), "mechanics_unavailable", "central_code", detail)
                else:
                    with D.transaction(self.db):
                        D.incident(self.db, self.now(), "mechanics_unavailable", "central_code", detail)
        return self._mech

    def _health(self, source, status, latest, detail):
        self.db.execute("INSERT INTO source_health(source,at_ms,status,latest_source_ms,detail) VALUES(?,?,?,?,?) ON CONFLICT(source) DO UPDATE SET at_ms=excluded.at_ms,"
                        "status=excluded.status,latest_source_ms=excluded.latest_source_ms,detail=excluded.detail", (source, self.now(), status, latest, detail))

    def _due(self, task, force=False):
        if force or INTERVALS[task] == 0:
            return True
        r = self.db.execute("SELECT last_started_ms FROM task_state WHERE task=?", (task,)).fetchone()
        return r is None or r["last_started_ms"] is None or self.now() - r["last_started_ms"] >= INTERVALS[task]

    def _task(self, task, status, detail=None, started=None):
        self.db.execute("INSERT INTO task_state(task,last_started_ms,last_finished_ms,last_status,detail) VALUES(?,?,?,?,?) ON CONFLICT(task) DO UPDATE SET "
                        "last_started_ms=excluded.last_started_ms,last_finished_ms=excluded.last_finished_ms,last_status=excluded.last_status,detail=excluded.detail",
                        (task, started or self.now(), self.now(), status, detail if isinstance(detail, str) else C.dump(detail)))

    # ------------------------------------------------------------------ run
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
                n = self.db.execute("UPDATE engine_runs SET status='ABANDONED',finished_ms=? WHERE status='RUNNING' AND run_id<>? AND coalesce(mode,'cycle')=?",
                                    (self.now(), run_id, mode)).rowcount
                if n:
                    D.audit(self.db, self.now(), "recovered_after_interruption", None, dict(abandoned_runs=n))
                self.db.execute("INSERT INTO resource_usage(run_id,at_ms,loadavg,free_disk_mb,free_mem_mb,db_mb,decision) VALUES(?,?,?,?,?,?,?)",
                                (run_id, self.now(), r["loadavg"], r["free_disk_mb"], r["free_mem_mb"], (self.paths.db.stat().st_size / 1e6) if self.paths.db.exists() else None,
                                 "run" if heavy_ok else "defer: " + hwhy))
            summary.update(recovered=n, heavy_allowed=heavy_ok, resource_note=hwhy)
            self.regime = regime_adapter.load(self.paths, self.now())
            self.weight = weighting_adapter.load(self.paths, self.now())
            full = list(LIGHT) + list(HEAVY)
            order = {"cycle": full, "all": full, "light": list(LIGHT), "heavy": list(HEAVY), "export": [], "status": []}.get(mode, [mode])
            for name in order:
                if budget.exhausted():
                    summary[name] = "skipped: run-time budget exhausted"
                    continue
                if name in HEAVY and not heavy_ok:
                    summary[name] = f"deferred: {hwhy}"
                    continue
                try:
                    summary[name] = getattr(self, name)(force, budget)
                except Exception as err:     # one failing task never stops the others
                    summary[name] = f"failed: {type(err).__name__}: {err}"
                    with D.transaction(self.db):
                        D.incident(self.db, self.now(), "task_failed", name, f"{type(err).__name__}: {err}"[:300])
            if self.export_enabled and mode in ("cycle", "all", "export", "light", "heavy"):
                from reporting import export
                summary["export"] = export.publish(self.db, self.paths, self.now(), self.proto, self)
            status = "COMPLETED"
        except Exception as err:
            status, error = "FAILED", f"{type(err).__name__}: {err}"
            with D.transaction(self.db):
                D.incident(self.db, self.now(), "engine_error", mode, error[:300])
        with D.transaction(self.db):
            self.db.execute("UPDATE engine_runs SET finished_ms=?,status=?,summary=?,error=? WHERE run_id=?", (self.now(), status, C.dump(summary), error, run_id))
        return dict(run_id=run_id, status=status, error=error, summary=summary)

    # ------------------------------------------------------------------ policies
    def policies(self):
        return self.db.execute("SELECT * FROM risk_policies ORDER BY created_ms, policy_id").fetchall()

    def _register(self, item, now, provenance="AUTONOMOUS"):
        hid = "H-" + stats.digest([item["policy_id"], item["config_hash"]])[:12]
        question = item.get("hypothesis") or f"Does {item['policy_id']} improve net result on matched Central opportunities without raising drawdown or liquidation exposure?"
        criteria = dict(primary=self.proto["review"]["primary_metric"], min_effect_usd=self.proto["review"]["min_effect_usd_per_opportunity"], must_beat=self.proto["review"]["must_beat"])
        self.db.execute("INSERT OR IGNORE INTO risk_policies(policy_id,kind,config,config_hash,parent,hypothesis_id,created_ms,role,requires,provenance) VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (item["policy_id"], item["kind"], C.dump(item["config"]), item["config_hash"], item.get("parent"), hid, now, item["role"], item.get("requires"), provenance))
        self.db.execute("INSERT OR IGNORE INTO research_hypotheses VALUES(?,?,?,?,?,?,?,?)",
                        (hid, item["policy_id"], question, criteria["primary"], C.dump(criteria), stats.digest(criteria), self.proto["version"], now))
        if item["role"] == "challenger":
            self.db.execute("INSERT OR IGNORE INTO policy_status(policy_id,verdict,reason,updated_ms) VALUES(?,?,?,?)",
                            (item["policy_id"], "PROSPECTIVE_TESTING", "registered; waiting for prospective shadow evidence", now))
        D.audit(self.db, now, "policy_registered", item["policy_id"], dict(role=item["role"], hypothesis=hid), provenance)

    def ensure_policies(self):
        with D.transaction(self.db):
            return self.ensure_policies_inner(self.now())

    def generate(self, force=False, budget=None):
        """Bounded, memory-aware instantiation of challengers from the frozen grid. It cannot invent new algorithms or loosen any limit."""
        if not self._due("generate", force):
            return "not due"
        now, started = self.now(), self.now()
        b = self.proto["budget"]
        settled = self.db.execute("SELECT COUNT(*) FROM opportunity_outcomes").fetchone()[0]
        with D.transaction(self.db):
            made = self.ensure_policies_inner(now)
            if settled < 20:
                self._task("generate", "OK", dict(made_base=made, generated=[], note="fewer than 20 settled opportunities: no experiment can be distinguished yet"), started)
                return dict(base=made, generated=[], note="insufficient settled opportunities to design a meaningful experiment")
            known = {r["config_hash"] for r in self.db.execute("SELECT config_hash FROM risk_policies")}
            bad = {r["config_hash"] for r in self.db.execute("SELECT config_hash FROM research_memory WHERE status IN ('CONFIRMED_NO_BENEFIT','CONFIRMED_HARMFUL')") if r["config_hash"]}
            live = self.db.execute("SELECT COUNT(*) FROM risk_policies WHERE role='challenger'").fetchone()[0]
            room = max(0, b.get("max_active_challengers", 30) - live)
            new = catalog.generate(known, bad, min(b["max_new_challengers_per_cycle"], room))
            for item in new:
                self._register(item, now)
            self._task("generate", "OK", dict(made_base=made, generated=[i["policy_id"] for i in new]), started)
        return dict(base=made, generated=[i["policy_id"] for i in new])

    def ensure_policies_inner(self, now):
        avail = set()
        if self.mech():
            avail.add("central_code")
        if getattr(self, "regime", None) is not None and self.regime.available:
            avail.add("regime")
        if getattr(self, "weight", None) is not None and self.weight.available:
            avail.add("weighting")
        have = {r["policy_id"] for r in self.policies()}
        made = []
        for item in catalog.initial(avail):
            if item["policy_id"] not in have:
                self._register(item, now)
                made.append(item["policy_id"])
        return made

    # ------------------------------------------------------------------ ingest
    def ingest(self, force=False, budget=None):
        now, started = self.now(), self.now()
        if not self.source.available():
            self._health("central_ledger", "unavailable", None, "ledger file not found")
            self._task("ingest", "UNAVAILABLE", "Central ledger not found", started)
            return "central ledger unavailable"
        first_run = self.db.execute("SELECT MIN(started_ms) FROM engine_runs").fetchone()[0] or now
        lacking = self.db.execute("SELECT MIN(o.start_ms) FROM opportunities o LEFT JOIN opportunity_outcomes x ON x.asset=o.asset AND x.start_ms=o.start_ms WHERE x.asset IS NULL").fetchone()[0]
        newest = self.db.execute("SELECT MAX(start_ms) FROM opportunities").fetchone()[0]
        since = lacking if lacking is not None else (newest + 1 if newest is not None else 0)
        data = self.source.read(since_start_ms=since)
        n_opp = n_out = n_missed = 0
        ticks = data.get("ticks", [])
        with D.transaction(self.db):
            for o in data["opportunities"]:
                if self.db.execute("SELECT 1 FROM opportunities WHERE asset=? AND start_ms=?", (o["asset"], o["start_ms"])).fetchone():
                    continue
                known_outcome = any(x["asset"] == o["asset"] and x["start_ms"] == o["start_ms"] for x in data["outcomes"])
                late = now - o["entry_at_ms"] > GRACE_MS or known_outcome
                prov = "HISTORICAL_RECONSTRUCTION" if late else "PROSPECTIVE"
                self.db.execute("INSERT INTO opportunities(asset,start_ms,side,p,entry_at_ms,entry_px,bid,ask,capacity,budget_usd,stress,range_1h,central_cap,central_leverage,central_margin_usd,"
                                "central_policy,central_samples,context,equity_usd,ingested_ms,provenance) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                (o["asset"], o["start_ms"], o["side"], o["p"], o["entry_at_ms"], o["entry_px"], o["bid"], o["ask"], o["capacity"], o["budget_usd"], o["stress"], o["range_1h"],
                                 o["central_cap"], o["central_leverage"], o["central_margin_usd"], o["central_policy"], o["central_samples"], o["context"],
                                 central_adapter.equity_at(ticks, o["entry_at_ms"]), now, prov))
                n_opp += 1
                if prov == "HISTORICAL_RECONSTRUCTION" and first_run < o["entry_at_ms"]:
                    self.db.execute("INSERT OR IGNORE INTO missed_opportunities VALUES(?,?,?,?)",
                                    (o["asset"], o["start_ms"], f"observed {(now - o['entry_at_ms']) // MIN} min after entry although the engine was already running; reconstructed, never prospective", now))
                    n_missed += 1
                self._context_records(o, prov, now)
            for x in data["outcomes"]:
                if self.db.execute("SELECT 1 FROM opportunity_outcomes WHERE asset=? AND start_ms=?", (x["asset"], x["start_ms"])).fetchone():
                    continue
                if not self.db.execute("SELECT 1 FROM opportunities WHERE asset=? AND start_ms=?", (x["asset"], x["start_ms"])).fetchone():
                    continue
                self.db.execute("INSERT INTO opportunity_outcomes VALUES(?,?,?,?,?,?,?,?)", (x["asset"], x["start_ms"], C.dump({str(k): v for k, v in x["vector"].items()}), x["done_ms"],
                                                                                           x["central_status"], x["central_pnl"], x["central_exit_reason"], now))
                n_out += 1
                self._check_incumbent(x, now)
            self._health("central_ledger", "available", data.get("latest_tick_ms"), f"{len(data['opportunities'])} opportunities visible")
            self._task("ingest", "OK", dict(opportunities=n_opp, outcomes=n_out, missed=n_missed), started)
        return dict(opportunities=n_opp, outcomes=n_out, missed=n_missed)

    def _context_records(self, o, prov, now):
        """Freeze optional decision-time context next to the opportunity: regime label (only if it was available by entry) and the weighting engine's agreement class."""
        reg = getattr(self, "regime", None)
        if reg is not None and reg.available:
            lab = reg.label_at(o["asset"], o["entry_at_ms"], 12 * 3600 * 1000)
            if lab:
                self.db.execute("INSERT OR IGNORE INTO external_context VALUES(?,?,?,?,?)", ("regime", f"{o['asset']}:{o['start_ms']}", now, 1,
                                C.dump(dict(regime=lab["regime"], taxonomy=reg.taxonomy["version"], provenance="PROSPECTIVE" if prov == "PROSPECTIVE" else "HISTORICAL_BACKFILL"))))
        w = getattr(self, "weight", None)
        if w is not None and w.available and prov == "PROSPECTIVE":
            cls, eff = w.disagreement_for(o["asset"], o["start_ms"])
            if cls:
                self.db.execute("INSERT OR IGNORE INTO external_context VALUES(?,?,?,?,?)", ("weighting", f"{o['asset']}:{o['start_ms']}", now, 1,
                                C.dump(dict(disagreement_class=cls, effective_models=eff, multiplier=weighting_adapter.MULTIPLIER.get(cls)))))

    def _check_incumbent(self, x, now):
        """Central's recorded pnl must equal its own trial vector at the leverage it actually used; a mismatch means the trial and the order disagree."""
        o = self.db.execute("SELECT central_leverage FROM opportunities WHERE asset=? AND start_ms=?", (x["asset"], x["start_ms"])).fetchone()
        if o is None or x["central_pnl"] is None:
            return
        v = x["vector"].get(int(o["central_leverage"]))
        if v is not None and abs(v - x["central_pnl"]) > 1e-6 and x["central_exit_reason"] == "target":
            D.incident(self.db, now, "central_trial_mismatch", f"{x['asset']}:{x['start_ms']}", f"order pnl {x['central_pnl']} vs trial {v} at {o['central_leverage']}x")

    # ------------------------------------------------------------------ evidence and portfolio state
    def evidence(self):
        out = []
        regimes = {r["ref"]: json.loads(r["body"]).get("regime") for r in self.db.execute("SELECT ref, body FROM external_context WHERE kind='regime'")}
        for r in self.db.execute("SELECT x.asset,x.start_ms,x.done_ms,x.vector,o.context,o.central_cap FROM opportunity_outcomes x JOIN opportunities o ON o.asset=x.asset AND o.start_ms=x.start_ms"):
            out.append(dict(asset=r["asset"], start_ms=r["start_ms"], done_ms=r["done_ms"], context=r["context"], cap=r["central_cap"],
                            vector={int(k): v for k, v in json.loads(r["vector"]).items()}, regime=regimes.get(f"{r['asset']}:{r['start_ms']}")))
        return out

    def central_history(self, opp, evidence):
        """The history Central's own sizing would have used: same context key, finished before this entry, trial cap at least this opportunity's, newest first, at most 100."""
        rows = [e for e in evidence if e["context"] == opp["context"] and e["done_ms"] < opp["entry_at_ms"] and e["cap"] >= opp["central_cap"] and e["start_ms"] < opp["start_ms"]]
        rows.sort(key=lambda e: -e["start_ms"])
        return [{str(k): v for k, v in e["vector"].items()} for e in rows[:100]]

    def portfolio(self, policy_id, t0):
        """A policy's own simulated account at time t0, using only what was knowable then: realised results settled by t0 and positions still inside their 8h hold."""
        init = self.proto["account"]["initial_equity_usd"]
        rows = self.db.execute(
            "SELECT d.margin_usd, d.notional_usd, d.action, o.entry_at_ms, o.start_ms, x.pnl_usd, oo.done_ms FROM shadow_decisions d "
            "JOIN opportunities o ON o.asset=d.asset AND o.start_ms=d.start_ms LEFT JOIN decision_outcomes x ON x.policy_id=d.policy_id AND x.asset=d.asset AND x.start_ms=d.start_ms "
            "LEFT JOIN opportunity_outcomes oo ON oo.asset=d.asset AND oo.start_ms=d.start_ms WHERE d.policy_id=? AND o.entry_at_ms<?", (policy_id, t0)).fetchall()
        realized, series, margin, notional, open_n = 0.0, [], 0.0, 0.0, 0
        for r in sorted([r for r in rows if r["pnl_usd"] is not None and r["done_ms"] is not None and r["done_ms"] <= t0], key=lambda r: r["done_ms"]):
            realized += r["pnl_usd"]
            series.append((r["done_ms"], init + realized))
        for r in rows:
            if r["action"] == "TRADE" and r["entry_at_ms"] < t0 < r["start_ms"] + C.HOLD:
                margin += r["margin_usd"]
                notional += r["notional_usd"]
                open_n += 1
        states, peak = dd.replay([(0, init)] + series, self.proto)
        state, drawdown = (states[-1][1], states[-1][2]) if states else ("NORMAL", 0.0)
        return dict(equity=max(0.0, init + realized), realized=realized, committed_margin=margin, committed_notional=notional, open_positions=open_n, drawdown_state=state, drawdown=drawdown,
                    peak=peak or init)

    def market_context(self, asset, t_ms):
        """Latest venue leverage and funding rate recorded by the heavy lane at or before t_ms (leak-free), else None."""
        r = self.db.execute("SELECT body FROM external_context WHERE kind='market' AND ref=? AND recorded_ms<=? ORDER BY recorded_ms DESC LIMIT 1", (asset, t_ms)).fetchone()
        return json.loads(r["body"]) if r else {}

    def correlation(self, t_ms):
        r = self.db.execute("SELECT body FROM external_context WHERE kind='market' AND ref='BTC-ETH' AND recorded_ms<=? ORDER BY recorded_ms DESC LIMIT 1", (t_ms,)).fetchone()
        if r:
            b = json.loads(r["body"])
            return b["rho"], b.get("source", "FEED")
        return self.proto["allocation"]["prior_correlation"], "PRIOR"

    # ------------------------------------------------------------------ decide
    def decide(self, force=False, budget=None):
        started = self.now()
        self.ensure_policies()
        pols = [dict(policy_id=p["policy_id"], kind=p["kind"], role=p["role"], config=json.loads(p["config"]), created_ms=p["created_ms"]) for p in self.policies()]
        have = {(r[0], r[1], r[2]) for r in self.db.execute("SELECT policy_id,asset,start_ms FROM shadow_decisions")}
        groups = {}
        for o in self.db.execute("SELECT * FROM opportunities ORDER BY start_ms, asset"):
            groups.setdefault(o["start_ms"], []).append(dict(o))
        if not groups:
            self._task("decide", "OK", "no opportunities", started)
            return dict(decisions=0, note="no opportunities yet")
        evidence = self.evidence()
        made = blocked = violations = 0
        now = self.now()
        for start, group in sorted(groups.items()):
            for pol in pols:
                todo = [o for o in group if (pol["policy_id"], o["asset"], start) not in have]
                if not todo:
                    continue
                t0 = min(o["entry_at_ms"] for o in group)
                port = self.portfolio(pol["policy_id"], t0)
                with D.transaction(self.db):
                    for opp in sorted(todo, key=lambda o: o["asset"]):
                        prov = "PROSPECTIVE" if (opp["provenance"] == "PROSPECTIVE" and now - opp["entry_at_ms"] <= GRACE_MS and pol["created_ms"] <= opp["entry_at_ms"]) else "HISTORICAL_RECONSTRUCTION"
                        opp["provenance"] = prov
                        rho, rho_src = self.correlation(opp["entry_at_ms"])
                        sib = self.db.execute("SELECT d.leverage, d.notional_usd, o.side FROM shadow_decisions d JOIN opportunities o ON o.asset=d.asset AND o.start_ms=d.start_ms "
                                              "WHERE d.policy_id=? AND d.start_ms=? AND d.asset<>? AND d.leverage>0", (pol["policy_id"], start, opp["asset"])).fetchone()
                        sibling = dict(side=sib["side"], notional_usd=sib["notional_usd"], rho=rho) if sib else None
                        extra = dict(self.market_context(opp["asset"], opp["entry_at_ms"]))
                        wrow = self.db.execute("SELECT body FROM external_context WHERE kind='weighting' AND ref=?", (f"{opp['asset']}:{start}",)).fetchone()
                        if wrow:
                            extra["weighting_multiplier"] = json.loads(wrow["body"]).get("multiplier")
                        rrow = self.db.execute("SELECT body FROM external_context WHERE kind='regime' AND ref=?", (f"{opp['asset']}:{start}",)).fetchone()
                        regime = dict(label=json.loads(rrow["body"])["regime"]) if rrow else None
                        hist = self.central_history(opp, evidence) if pol["kind"] == "existing_adaptive" else None
                        d = dec.decide(pol, opp, evidence, hist, port, self.proto, self.mech(), extra, sibling, regime)
                        if d is None:
                            blocked += 1
                            self._health(f"policy:{pol['policy_id']}", "blocked", None, "Central's mechanics are unavailable; no decision is made, none is invented")
                            continue
                        if d["violations"]:
                            violations += 1
                            D.incident(self.db, now, "policy_violation_rejected", f"{pol['policy_id']}:{opp['asset']}:{start}", ";".join(map(str, d["violations"]))[:200])
                        self._store_decision(d, opp, port, prov, now, rho, rho_src)
                        have.add((pol["policy_id"], opp["asset"], start))
                        port["committed_margin"] += d["margin_usd"]
                        port["committed_notional"] += d["notional_usd"]
                        port["open_positions"] += 1 if d["leverage"] else 0
                        made += 1
        self._task("decide", "OK", dict(decisions=made, blocked=blocked, violations=violations), started)
        return dict(decisions=made, blocked=blocked, violations=violations)

    def _store_decision(self, d, opp, port, prov, now, rho, rho_src):
        expl = dict(d["explanation"], reason=d["reason"], fallback=d.get("fallback"))
        C.check_leverage(d["leverage"])
        self.db.execute("INSERT INTO shadow_decisions(policy_id,asset,start_ms,registered_ms,evidence_cutoff_ms,leverage,margin_usd,notional_usd,max_feasible,risk_budget_usd,action,reason,"
                        "evidence_status,effective_n,equity_usd,drawdown_state,explanation,provenance) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (d["policy_id"], d["asset"], d["start_ms"], now, opp["entry_at_ms"], d["leverage"], d["margin_usd"], d["notional_usd"], min(C.MAX_LEVERAGE, int(d["max_feasible"])),
                         d["risk_budget_usd"], d["action"], d["reason"], d["evidence_status"], d["effective_n"], port["equity"], port["drawdown_state"], C.dump(_clean(expl)), prov))
        for c in d["candidates"]:
            self.db.execute("INSERT INTO leverage_candidates VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (d["policy_id"], d["asset"], d["start_ms"], c["leverage"], c["margin_usd"], c["notional_usd"], c["quantity"], 1 if c["eligible"] else 0, c["expected_net_usd"],
                             c["lower_bound_usd"], c["downside_usd"], c["cost_usd"], c["funding_usd"], c["liquidation_distance"],
                             None if c["liquidation_approximate"] is None else int(c["liquidation_approximate"]), c["effective_n"], c["utility"], C.dump(c["rejections"])))
        if d["policy_id"].startswith("existing_adaptive@"):
            # Fidelity check: replaying Central's own rule on the history we rebuilt must give the leverage Central actually chose.
            ok = int(d["leverage"] == opp["central_leverage"])
            self.db.execute("INSERT OR IGNORE INTO replica_checks VALUES(?,?,?,?,?,?,?)", (d["asset"], d["start_ms"], opp["central_leverage"], d["leverage"], ok,
                            None if ok else "history rebuilt from the engine's copy differs from the history Central used", now))
            if not ok:
                D.incident(self.db, now, "replica_mismatch", f"{d['asset']}:{d['start_ms']}", f"Central chose {opp['central_leverage']}x, replay chose {d['leverage']}x")
        avail = joint.Reservations(self.proto, port["equity"], port["committed_margin"], port["committed_notional"], port["open_positions"], port["drawdown_state"]).available_before()
        self.db.execute("INSERT INTO capital_allocations VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (d["policy_id"], d["asset"], d["start_ms"], port["equity"], avail, d["margin_usd"], max(0.0, avail - d["margin_usd"]), port["committed_margin"],
                         port["committed_notional"], rho, rho_src, None))

    # ------------------------------------------------------------------ settle
    def settle(self, force=False, budget=None):
        """A decision earns what Central's own complete leverage trial recorded for that leverage (scaled linearly to the decision's margin and flagged approximate
        when the margin differs from Central's). Decisions whose trial is incomplete stay unresolved; they are never counted as zero."""
        started, now = self.now(), self.now()
        rows = self.db.execute(
            "SELECT d.policy_id,d.asset,d.start_ms,d.leverage,d.margin_usd,d.action,oo.vector,oo.done_ms FROM shadow_decisions d JOIN opportunity_outcomes oo ON oo.asset=d.asset AND oo.start_ms=d.start_ms "
            "LEFT JOIN decision_outcomes x ON x.policy_id=d.policy_id AND x.asset=d.asset AND x.start_ms=d.start_ms WHERE x.policy_id IS NULL").fetchall()
        n = unresolved = 0
        with D.transaction(self.db):
            for r in rows:
                vec = {int(k): v for k, v in json.loads(r["vector"]).items()}
                if r["action"] == "NO_TRADE":
                    self.db.execute("INSERT INTO decision_outcomes VALUES(?,?,?,?,?,?,?,?,?)", (r["policy_id"], r["asset"], r["start_ms"], 0.0, 0.0, 0, 0, now, "NO_TRADE_ZERO_EXPOSURE"))
                    n += 1
                    continue
                v = vec.get(r["leverage"])
                if v is None:
                    unresolved += 1
                    D.incident(self.db, now, "leverage_not_in_trial", f"{r['policy_id']}:{r['asset']}:{r['start_ms']}", f"{r['leverage']}x is outside Central's complete trial (max {max(vec)}x); unresolved")
                    continue
                scale = r["margin_usd"] / REF
                self.db.execute("INSERT INTO decision_outcomes VALUES(?,?,?,?,?,?,?,?,?)",
                                (r["policy_id"], r["asset"], r["start_ms"], v * scale, scale, 0 if abs(scale - 1.0) < 1e-9 else 1, 1 if v <= -REF + 1e-6 else 0, now,
                                 "CENTRAL_TRIAL_VECTOR" if abs(scale - 1.0) < 1e-9 else "CENTRAL_TRIAL_VECTOR_SCALED_TO_MARGIN"))
                n += 1
            for r in self.db.execute("SELECT x.asset,x.start_ms,x.vector FROM opportunity_outcomes x LEFT JOIN hindsight h ON h.asset=x.asset AND h.start_ms=x.start_ms WHERE h.asset IS NULL"):
                vec = {int(k): v for k, v in json.loads(r["vector"]).items()}
                best = max(vec, key=lambda k: vec[k])
                lev, pnl = (best, vec[best]) if vec[best] > 0 else (0, 0.0)
                self.db.execute("INSERT INTO hindsight(asset,start_ms,best_leverage,best_pnl_usd,computed_ms) VALUES(?,?,?,?,?)", (r["asset"], r["start_ms"], lev, pnl, now))
            self._task("settle", "OK", dict(settled=n, unresolved=unresolved), started)
        return dict(settled=n, unresolved=unresolved)

    # ------------------------------------------------------------------ evaluate, review
    def evaluate(self, force=False, budget=None):
        if not self._due("evaluate", force):
            return "not due"
        started, now = self.now(), self.now()
        anchor = perf.anchor_ms(self.db)
        wrote = 0
        with D.transaction(self.db):
            if anchor is not None:
                for p in self.policies():
                    pf = self.portfolio(p["policy_id"], anchor + 1)
                    cur = self.db.execute("SELECT 1 FROM portfolio_snapshots WHERE policy_id=? AND at_ms=?", (p["policy_id"], anchor)).fetchone()
                    if not cur:
                        self.db.execute("INSERT INTO portfolio_snapshots VALUES(?,?,?,?,?,?,?,?,?,?,?)", (p["policy_id"], anchor, pf["equity"], pf["realized"], pf["committed_margin"],
                                        pf["committed_notional"], (pf["committed_notional"] / pf["equity"]) if pf["equity"] else 0.0, pf["drawdown"], pf["peak"], pf["open_positions"], pf["drawdown_state"]))
                        last = self.db.execute("SELECT state FROM drawdown_states WHERE policy_id=? ORDER BY at_ms DESC LIMIT 1", (p["policy_id"],)).fetchone()
                        if not last or last["state"] != pf["drawdown_state"]:
                            self.db.execute("INSERT INTO drawdown_states VALUES(?,?,?,?,?)", (p["policy_id"], anchor, pf["drawdown_state"], pf["drawdown"], f"drawdown {pf['drawdown']:.2%} from peak"))
                        wrote += 1
            nf = findings.record(self.db, now)
            self._task("evaluate", "OK", dict(snapshots=wrote, findings=nf), started)
        return dict(snapshots=wrote, findings=nf)

    def review(self, force=False, budget=None):
        if not self._due("review", force):
            return "not due"
        started, now = self.now(), self.now()
        chal = [p for p in self.policies() if p["role"] == "challenger"]
        out = []
        with D.transaction(self.db):
            for p in chal:
                rev = perf.review(self.db, p["policy_id"], self.proto, max(1, len(chal)), now)
                if rev is None:
                    continue
                perf.store_review(self.db, rev, self.proto["version"], now)
                self.db.execute("UPDATE policy_status SET verdict=?,reason=?,updated_ms=? WHERE policy_id=?", (rev["verdict"], f"frozen review {rev['review_id']}", now, p["policy_id"]))
                bad = rev["verdict"] in ("NO_CONFIRMED_IMPROVEMENT", "DEGRADED")
                if rev["verdict"] == "STATISTICALLY_SUPPORTED":      # level 1 only; level 3 (active paper integration) is never written by this engine
                    self.db.execute("INSERT OR IGNORE INTO promotion_decisions(policy_id,level,decision,reason,evidence_ref,decided_ms) VALUES(?,?,?,?,?,?)",
                                    (p["policy_id"], 1, "RESEARCH_ACCEPTED", "frozen review supported the policy against Central and fixed 1x", rev["review_id"], now))
                self.db.execute("INSERT OR IGNORE INTO research_memory VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                                ("M-" + rev["review_id"][2:], "policy_review", None, f"{p['policy_id']} reviewed: {rev['verdict']}", p["config_hash"], rev["verdict"], len(rev["comparisons"]),
                                 "no benefit shown" if bad else "supported", "CONFIRMED_HARMFUL" if rev["verdict"] == "DEGRADED" else ("CONFIRMED_NO_BENEFIT" if bad else "CONFIRMED_BENEFIT"), p["policy_id"], now))
                out.append((p["policy_id"], rev["verdict"]))
            self._champion(now)
            self._task("review", "OK", dict(reviews=out), started)
        return dict(reviews=out)

    def _champion(self, now):
        """Level 2: the research-accepted policy with the best prospective result becomes the shadow champion. Benchmarks keep being compared against it."""
        accepted = [r[0] for r in self.db.execute("SELECT policy_id FROM promotion_decisions WHERE level=1")]
        best, best_mean = None, None
        for pid in accepted:
            rows = perf.settled_rows(self.db, pid, "PROSPECTIVE")
            if not rows:
                continue
            mean = sum(r["pnl"] for r in rows) / len(rows)
            if best_mean is None or mean > best_mean:
                best, best_mean = pid, mean
        last = self.db.execute("SELECT policy_id FROM champion_history WHERE level=2 ORDER BY id DESC LIMIT 1").fetchone()
        if best and (last is None or last["policy_id"] != best):
            self.db.execute("INSERT INTO champion_history(at_ms,policy_id,level,reason) VALUES(?,?,?,?)", (now, best, 2, f"best prospective mean result per opportunity among research-accepted policies ({best_mean:+.4f} USD)"))
            self.db.execute("INSERT OR IGNORE INTO promotion_decisions(policy_id,level,decision,reason,evidence_ref,decided_ms) VALUES(?,?,?,?,?,?)",
                            (best, 2, "SHADOW_CHAMPION", "best prospective result among research-accepted policies; still compared against every benchmark", None, now))

    # ------------------------------------------------------------------ heavy lane
    def market(self, force=False, budget=None):
        """Venue maximum leverage, last funding rate and BTC/ETH hourly-return correlation from the public paper feed (read-only)."""
        if not self._due("market", force):
            return "not due"
        from adapters import market as m
        started, now = self.now(), self.now()
        if not self.paths.paper_feed_db.exists():
            self._health("paper_feed", "unavailable", None, "feed database not found")
            self._task("market", "UNAVAILABLE", "paper feed not found", started)
            return "paper feed unavailable"
        info = m.read_market(self.paths, now, self.proto["allocation"])
        with D.transaction(self.db):
            for ref, body in info["records"].items():
                self.db.execute("INSERT OR IGNORE INTO external_context VALUES(?,?,?,?,?)", ("market", ref, now, 1, C.dump(body)))
            self._health("paper_feed", "available", info.get("latest_mark_ms"), f"correlation {info['records'].get('BTC-ETH', {}).get('source', 'n/a')}")
            self._task("market", "OK", {k: v for k, v in info["records"].items()}, started)
        return {k: v for k, v in info["records"].items()}


def _clean(o):
    """JSON-safe explanation: drops non-finite numbers rather than failing the whole decision."""
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, float) and (o != o or o in (float("inf"), float("-inf"))):
        return None
    return o


def lanes_for(mode):
    return [LANE_OF[mode]] if mode in LANE_OF else ["light", "heavy"]


def main(argv=None):
    ap = argparse.ArgumentParser(description="JEV Autonomous Risk, Leverage and Capital Allocation Intelligence Engine (one bounded execution, shadow research only)")
    ap.add_argument("--root", default=str(Path.home() / "risk-lab"))
    ap.add_argument("--home", default=None)
    ap.add_argument("--mode", default="cycle", choices=["cycle", "light", "heavy", "ingest", "decide", "settle", "evaluate", "review", "generate", "market", "export", "status"])
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--trigger", default="manual", choices=["timer", "manual", "boot"])
    args = ap.parse_args(argv)
    paths = C.Paths(args.root, args.home)
    paths.ensure()
    locks = []
    for lane in lanes_for(args.mode):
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
            print(json.dumps(dict(schema=D.schema_version(eng.db), protocol=eng.proto["version"], policies=eng.db.execute("select count(*) from risk_policies").fetchone()[0],
                                  opportunities=eng.db.execute("select count(*) from opportunities").fetchone()[0], mode=C.MODE)))
            return 0
        res = eng.run(args.mode, args.force, args.trigger)
        print(json.dumps(res, default=str)[:4000])
        return 0 if res["status"] == "COMPLETED" else 1
    finally:
        for lk in locks:
            lk.release()


if __name__ == "__main__":
    sys.exit(main())
