"""Autonomous Entry and Exit Intelligence Engine: one bounded execution per timer tick. SHADOW RESEARCH ONLY.

Light lane (never waits on heavy work): ingest Central's trades and results, register every policy's execution decision BEFORE the outcome exists, evaluate,
run the frozen review, learn, generate bounded challengers, publish.
Heavy lane (through the shared guard): position-specific simulation of every decision (the canonical `simulation` library, Central's own mechanics), financial
reconciliation against Central's recorded results, trade attribution / mistake memory, live monitoring of open shadow positions.

Nothing here changes Central, an order, a leverage, a margin, a stop or a position in any real or paper account."""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import configuration as C  # noqa: E402
import database as D  # noqa: E402
import resources  # noqa: E402
import stats  # noqa: E402
from adapters import central as central_adapter, contracts, regime as regime_adapter, risk as risk_adapter  # noqa: E402
from attribution import counterfactual, memory, thesis, trade  # noqa: E402
from entry import policies as ent  # noqa: E402
from evaluation import performance as perf  # noqa: E402
from exits import policies as ex  # noqa: E402
from policies import catalog, decide as dec  # noqa: E402
from simulation import PositionSpec, evidence as EV, lifecycle, mechanics, simulate  # noqa: E402
from simulation.market import AsOfMarket as MarketData  # noqa: E402

MIN = 60_000
INTERVALS = dict(ingest=0, decide=0, simulate=0, reconcile=0, attribute=0, monitor=0, evaluate=5 * MIN, review=15 * MIN, learn=30 * MIN, generate=24 * 60 * MIN)
LIGHT = ("ingest", "decide", "evaluate", "review", "learn", "generate")
HEAVY = ("simulate", "reconcile", "attribute", "monitor")
LANE_OF = {**{t: "light" for t in LIGHT}, **{t: "heavy" for t in HEAVY}, "light": "light", "heavy": "heavy"}


def sim_id(*parts):
    return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:32]

SIM_COLS = ("policy_id", "asset", "start_ms", "simulation_id", "status", "evidence", "approximate", "net_pnl_usd", "gross_pnl_usd", "fees_usd", "funding_usd", "slippage_usd", "entry_px",
            "exit_px", "qty", "leverage", "margin_usd", "notional_usd", "mfe_usd", "mae_usd", "entry_ms", "exit_ms", "exit_reason", "liquidated", "bounds", "flags", "simulated_ms",
            "provenance", "software")


def insert_sim(db, **kw):
    cols = [c for c in SIM_COLS if c in kw]
    return db.execute(f"INSERT OR IGNORE INTO simulations({','.join(cols)}) VALUES({','.join('?' * len(cols))})", [kw[c] for c in cols]).rowcount


class Engine:
    def __init__(self, paths, source=None, now_fn=None, readings_fn=None, protocol_path=None, export=True, mechanics_fn=None, feeds_fn=None):
        self.paths = paths
        paths.ensure()
        self.now = now_fn or (lambda: int(time.time() * 1000))
        self.readings = readings_fn or (lambda: resources.sample(paths.root))
        self.db = D.open_engine_db(paths.db, protected=paths.protected())
        self.source = source or central_adapter.CentralSource(paths)
        self.export_enabled = export
        self.proto, self.proto_sha = C.load_protocol(protocol_path)
        self._mechanics_fn = mechanics_fn or (lambda: mechanics.load(paths.central_code, self.proto["mechanics_sha256"]))
        self._feeds_fn = feeds_fn or (lambda: mechanics.feeds(paths.paper_feed_db, paths.books_db))
        self._mech = "unset"
        self.regime = regime_adapter.RegimeLabels(None, {}, dict(status="not_connected", detail="not loaded"))
        self.risk_recs, self.risk_health = {}, dict(status="not_connected", detail="not loaded")
        self._forecasts = []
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
        """Central's own (hash-pinned) mechanics, or None. A mismatch disables simulation, reconciliation and attribution; it is recorded, never ignored."""
        if self._mech == "unset":
            try:
                self._mech = self._mechanics_fn()
                self._health("central_code", "available", None, "reused unmodified; hashes " + ", ".join(f"{k}={v[:10]}" for k, v in self._mech["hashes"].items()))
            except Exception as err:
                self._mech = None
                detail = f"{type(err).__name__}: {err}"[:300]
                self._health("central_code", "unavailable", None, detail)
                if self.db.in_transaction:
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
        ok = 1 if status == "OK" else 0
        self.db.execute("INSERT INTO task_state(task,last_started_ms,last_finished_ms,last_status,detail,last_success_ms,completed_runs) VALUES(?,?,?,?,?,?,?) ON CONFLICT(task) DO UPDATE SET "
                        "last_started_ms=excluded.last_started_ms,last_finished_ms=excluded.last_finished_ms,last_status=excluded.last_status,detail=excluded.detail,"
                        "last_success_ms=CASE WHEN ?=1 THEN excluded.last_finished_ms ELSE task_state.last_success_ms END,completed_runs=task_state.completed_runs+?",
                        (task, started or self.now(), self.now(), status, detail if isinstance(detail, str) else C.dump(detail), self.now() if ok else None, ok, ok, ok))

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
            self.risk_recs, self.risk_health = risk_adapter.load(self.paths, self.now())
            for kind, h in (("regime", self.regime.health), ("risk", self.risk_health)):
                self._health(kind, h["status"], None, str(h.get("detail"))[:200])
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
                        self._task(name, "FAILED", f"{type(err).__name__}: {err}"[:300])
            status = "COMPLETED"
        except Exception as err:
            status, error = "FAILED", f"{type(err).__name__}: {err}"
            with D.transaction(self.db):
                D.incident(self.db, self.now(), "engine_error", mode, error[:300])
        # The run is finalised BEFORE publishing so a snapshot never describes a finished cycle as still running.
        with D.transaction(self.db):
            self.db.execute("UPDATE engine_runs SET finished_ms=?,status=?,summary=?,error=? WHERE run_id=?", (self.now(), status, C.dump(summary), error, run_id))
        if status == "COMPLETED" and self.export_enabled and mode in ("cycle", "all", "export", "light", "heavy"):
            try:
                from reporting import export
                summary["export"] = export.publish(self.db, self.paths, self.now(), self.proto, self)
            except Exception as err:
                summary["export"] = f"failed: {type(err).__name__}: {err}"
                with D.transaction(self.db):
                    D.incident(self.db, self.now(), "publication_failed", mode, f"{type(err).__name__}: {err}"[:300])
            with D.transaction(self.db):
                self.db.execute("UPDATE engine_runs SET summary=? WHERE run_id=?", (C.dump(summary), run_id))
        return dict(run_id=run_id, status=status, error=error, summary=summary)

    # ------------------------------------------------------------------ policies
    def policies(self):
        return self.db.execute("SELECT * FROM exec_policies ORDER BY stage, created_ms, policy_id").fetchall()

    def _register_policy(self, item, now, provenance="AUTONOMOUS", parent=None, hypothesis=None):
        catalog.validate_policy(item, self.proto)
        hid = "H-" + stats.digest([item["policy_id"], item["config_hash"]])[:12]
        question = hypothesis or f"Does {item['policy_id']} improve net result on matched Central opportunities without raising drawdown or liquidation exposure?"
        self.db.execute("INSERT OR IGNORE INTO exec_policies(policy_id,kind,stage,entry_cfg,exit_cfg,risk_cfg,config_hash,parent,hypothesis_id,created_ms,role,requires,separate_objective,provenance)"
                        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (item["policy_id"], item["kind"], item["stage"], C.dump(item["entry_cfg"]), C.dump(item["exit_cfg"]), C.dump(item["risk_cfg"]), item["config_hash"], parent or item.get("parent"), hid, now,
                         item["role"], item.get("requires"), item.get("separate_objective", 0), provenance))
        if item["role"] == "challenger":
            self.db.execute("INSERT OR IGNORE INTO policy_status(policy_id,verdict,reason,updated_ms) VALUES(?,?,?,?)",
                            (item["policy_id"], "PROSPECTIVE_TESTING", "registered; waiting for prospective shadow evidence", now))
            self.db.execute("INSERT OR IGNORE INTO experiments VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            ("X-" + hid[2:], item["policy_id"], item.get("parent"), question, item["stage"], C.dump(list(C.ASSETS)), None, "net_pnl_usd_per_opportunity_vs_central",
                             C.dump(["max_drawdown", "liquidations", "costs", "entry_fill_rate"]), self.now(), "12 complete prospective weekly blocks (frozen protocol)",
                             self.proto["learning"]["min_pooled_opportunities"], C.dump(dict(max_new_per_cycle=self.proto["challengers"]["max_per_cycle"])),
                             C.dump(dict(bonferroni=self.proto["review"]["alpha"], min_effect_usd=self.proto["review"]["min_effect_usd_per_opportunity"])),
                             C.dump(dict(rejected_if="no confirmed improvement after the frozen window")), C.SOFTWARE_VERSION, now))
        D.audit(self.db, now, "policy_registered", item["policy_id"], dict(role=item["role"], stage=item["stage"], hypothesis=hid), provenance)

    def ensure_policies(self):
        now = self.now()
        have = {r["policy_id"] for r in self.policies()}
        made = []
        with D.transaction(self.db):
            for item in catalog.library(self.proto):
                if item["policy_id"] not in have:
                    self._register_policy(item, now)
                    made.append(item["policy_id"])
        return made

    def active_policies(self):
        """Policies whose required inputs are currently available (others are listed as awaiting input, never simulated as if they had operated)."""
        out = []
        for p in self.policies():
            req = p["requires"]
            if req == "regime" and not self.regime.available:
                continue
            if req == "risk" and self.risk_health["status"] != "available":
                continue
            out.append(p)
        return out

    # ------------------------------------------------------------------ ingest
    def ingest(self, force=False, budget=None):
        started, now = self.now(), self.now()
        self.ensure_policies()
        if not self.source.available():
            self._health("central_ledger", "unavailable", None, "ledger not found")
            self._task("ingest", "OK", "central ledger not available", started)
            return "central ledger not available"
        data = self.source.read(0)
        self._forecasts = data["forecasts"]
        grace = self.proto["execution"]["prospective_grace_ms"]
        new_opp = new_out = new_skip = late = 0
        with D.transaction(self.db):
            done = {(o["asset"], o["start_ms"]) for o in data["outcomes"]}
            first_run = self.db.execute("SELECT COUNT(*) FROM opportunities").fetchone()[0] == 0
            for o in data["opportunities"]:
                prov = "PROSPECTIVE" if (0 <= now - o["entry_at_ms"] <= grace and (o["asset"], o["start_ms"]) not in done and not o["vector_done"]) else "HISTORICAL_RECONSTRUCTION"
                if prov == "HISTORICAL_RECONSTRUCTION" and not first_run and not self.db.execute("SELECT 1 FROM opportunities WHERE asset=? AND start_ms=?", (o["asset"], o["start_ms"])).fetchone():
                    late += 1
                cur = self.db.execute("INSERT OR IGNORE INTO opportunities VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                      (o["asset"], o["start_ms"], o["side"], o["p"], o["entry_at_ms"], o["entry_px"], o["bid"], o["ask"], o["capacity"], o["budget_usd"],
                                       o["central_leverage"], o["central_margin_usd"], o["central_cap"], o["horizon_ms"], now, prov))
                new_opp += cur.rowcount
            for r in data["outcomes"]:
                new_out += self.db.execute("INSERT OR IGNORE INTO central_outcomes VALUES(?,?,?,?,?,?,?,?,?)",
                                           (r["asset"], r["start_ms"], r["status"], r["pnl_usd"], r["exit_at_ms"], r["exit_px"], r["exit_reason"], r["funding_usd"], now)).rowcount
            for s in data["skips"]:
                new_skip += self.db.execute("INSERT OR IGNORE INTO central_skips VALUES(?,?,?,?,?)", (s["asset"], s["start_ms"], s["p"], s["reason"], now)).rowcount
            actual = self._record_central_actual(now)
            if late:
                D.audit(self.db, now, "late_observation", None, dict(opportunities=late, note="discovered after the prospective grace window; recorded as HISTORICAL_RECONSTRUCTION"))
            self._health("central_ledger", "available", data.get("latest_tick_ms"), f"{len(data['opportunities'])} trades, {len(data['outcomes'])} completed")
            self._task("ingest", "OK", dict(opportunities=new_opp, outcomes=new_out, skips=new_skip, central_actual=actual), started)
        return dict(opportunities=new_opp, outcomes=new_out, skips=new_skip, central_actual=actual)

    def _record_central_actual(self, now):
        """central_original@1 is Central's ACTUAL result, taken verbatim from its ledger: the incumbent every alternative is compared with."""
        pid = "central_original@1"
        if not self.db.execute("SELECT 1 FROM exec_policies WHERE policy_id=?", (pid,)).fetchone():
            return 0
        n = 0
        for r in self.db.execute("SELECT o.*, c.pnl_usd, c.exit_at_ms, c.exit_px, c.exit_reason, c.funding_usd FROM opportunities o JOIN central_outcomes c ON c.asset=o.asset AND c.start_ms=o.start_ms "
                                 "WHERE NOT EXISTS (SELECT 1 FROM simulations s WHERE s.policy_id=? AND s.asset=o.asset AND s.start_ms=o.start_ms)", (pid,)).fetchall():
            notional = r["central_leverage"] * r["central_margin_usd"]
            self.db.execute("INSERT OR IGNORE INTO execution_decisions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'SHADOW_ONLY')",
                            (pid, r["asset"], r["start_ms"], r["ingested_ms"], r["entry_at_ms"], "ENTER_NOW", "central", r["central_leverage"], r["central_margin_usd"], notional, "CENTRAL", None,
                             C.dump(dict(actual=True)), "Central's own recorded trade", r["entry_at_ms"], r["provenance"]))
            liq = str(r["exit_reason"] or "").endswith("liquidation")
            n += insert_sim(self.db, policy_id=pid, asset=r["asset"], start_ms=r["start_ms"], simulation_id=sim_id("central", r["asset"], r["start_ms"]), status="LIQUIDATED" if liq else "SETTLED",
                            evidence=EV.ACTUAL_CENTRAL_EXECUTION, approximate=0, net_pnl_usd=r["pnl_usd"], fees_usd=2 * 0.0005 * notional, funding_usd=r["funding_usd"], entry_px=r["entry_px"],
                            exit_px=r["exit_px"], qty=notional / r["entry_px"], leverage=r["central_leverage"], margin_usd=r["central_margin_usd"], notional_usd=notional, entry_ms=r["entry_at_ms"],
                            exit_ms=r["exit_at_ms"] or r["horizon_ms"], exit_reason=r["exit_reason"], liquidated=1 if liq else 0, flags=C.dump(["CENTRAL_ACTUAL"]), simulated_ms=now,
                            provenance=r["provenance"], software="central-ledger")
        return n

    # ------------------------------------------------------------------ decide (prospective registration; light lane)
    def decide(self, force=False, budget=None):
        started, now = self.now(), self.now()
        made = 0
        pols = [p for p in self.active_policies() if p["role"] != "incumbent"]
        with D.transaction(self.db):
            for o in self.db.execute("SELECT * FROM opportunities WHERE provenance='PROSPECTIVE' ORDER BY entry_at_ms").fetchall():
                for p in pols:
                    if self.db.execute("SELECT 1 FROM execution_decisions WHERE policy_id=? AND asset=? AND start_ms=?", (p["policy_id"], o["asset"], o["start_ms"])).fetchone():
                        continue
                    rec = None
                    if json.loads(p["risk_cfg"]).get("source") == "risk_engine":
                        rec = risk_adapter.recommendation(self.risk_recs, o["asset"], contracts_iso(o["start_ms"]), now, contracts.parse_ts)
                    try:
                        made += 1 if dec.register(self.db, self.proto, p, dict(o), now, "PROSPECTIVE", rec) else 0
                    except Exception as err:
                        D.incident(self.db, now, "decision_rejected", p["policy_id"], f"{type(err).__name__}: {err}"[:200])
            self._task("decide", "OK", dict(registered=made), started)
        return dict(registered=made)

    # ------------------------------------------------------------------ simulate (heavy lane)
    def _extras(self, market, o, forecasts):
        """Causal side information for exit rules: everything here was observable at or before Central's entry (or, for forecasts and regimes, carries its own availability time)."""
        a, t0 = o["asset"], o["entry_at_ms"]
        lb = self.proto["exit_library"]
        rows = market.marks(a, t0 - lb["vol_lookback_ms"], t0)
        vol = None
        if len(rows) >= 20:
            import math
            rets = [math.log(rows[i][1] / rows[i - 1][1]) for i in range(1, len(rows))]
            mu = sum(rets) / len(rets)
            vol = math.sqrt(sum((r - mu) ** 2 for r in rets) / (len(rets) - 1)) * math.sqrt(3600_000 / 30_000)
        sw = market.marks(a, t0 - lb["structure_lookback_ms"], t0)
        ex_ = dict(original_p=o["p"], later_predictions=central_adapter.later_forecasts(forecasts, a, o["start_ms"]))
        if vol:
            ex_["vol_1h_pct"] = vol
        if sw:
            ex_["swing_low"], ex_["swing_high"] = min(m for _, m, _ in sw), max(m for _, m, _ in sw)
        if self.regime.available:
            labs = [dict(available_ms=l["available_ms"], regime=l["regime"]) for l in self.regime.by_asset.get(a, ())]
            cur = self.regime.label_at(a, t0, 12 * 3600 * 1000)
            if labs and cur:
                ex_["regimes"], ex_["entry_regime"] = labs, cur["regime"]
        return ex_

    def simulate(self, force=False, budget=None):
        started, now = self.now(), self.now()
        mech = self.mech()
        if not mech:
            self._task("simulate", "BLOCKED", "Central mechanics unavailable or changed", started)
            return "blocked: Central mechanics unavailable or changed"
        x = self.proto["execution"]
        cap = x["max_simulations_per_run"]
        done_n = unresolved = 0
        pols = [p for p in self.active_policies() if p["role"] != "incumbent"]
        forecasts = self._forecasts or (self.source.read(0)["forecasts"] if self.source.available() else [])
        due = self.db.execute("SELECT * FROM opportunities WHERE horizon_ms + ? <= ? ORDER BY entry_at_ms", (x["settle_after_horizon_ms"], now)).fetchall()
        try:
            with self._feeds_fn() as (feed, books):
                # Simulate against a private copy and release the primary feed lock.
                import sqlite3
                from contextlib import closing
                with closing(sqlite3.connect(":memory:")) as snap:
                    if feed.execute("pragma page_count").fetchone()[0]*feed.execute("pragma page_size").fetchone()[0] > 64*1024*1024:
                        raise RuntimeError("feed snapshot exceeds budget")
                    feed.backup(snap)
                    feed.rollback()
                    snap.execute("pragma query_only=on")
                    market = MarketData(snap, books, mech)
                    for o in due:
                        o = dict(o)
                        for p in pols:                               # stage order: selectors run after the policies they select among
                            if done_n >= cap or (budget and budget.exhausted(5)):
                                break
                            if self.db.execute("SELECT 1 FROM simulations WHERE policy_id=? AND asset=? AND start_ms=?", (p["policy_id"], o["asset"], o["start_ms"])).fetchone():
                                continue
                            r = self._simulate_one(market, p, o, forecasts, now)
                            done_n += 1 if r else 0
                            unresolved += 1 if r == "unresolved" else 0
        except Exception as err:
            if "unable to open" in str(err) or "no such table" in str(err):
                self._task("simulate", "BLOCKED", f"market data unavailable: {err}"[:200], started)
                return f"blocked: market data unavailable ({err})"[:200]
            raise
        self._task("simulate", "OK", dict(simulated=done_n, unresolved=unresolved), started)
        return dict(simulated=done_n, unresolved=unresolved, remaining_cap=cap - done_n)

    def _simulate_one(self, market, p, o, forecasts, now):
        a, start = o["asset"], o["start_ms"]
        dec_row = self.db.execute("SELECT * FROM execution_decisions WHERE policy_id=? AND asset=? AND start_ms=?", (p["policy_id"], a, start)).fetchone()
        if dec_row is None:                                   # historical reconstruction: registered now, point-in-time selection, flagged as such
            rec = None
            with D.transaction(self.db):
                try:
                    dec.register(self.db, self.proto, p, o, now, "HISTORICAL_RECONSTRUCTION", rec)
                except Exception as err:
                    D.incident(self.db, now, "decision_rejected", p["policy_id"], f"{type(err).__name__}: {err}"[:200])
                    return None
            dec_row = self.db.execute("SELECT * FROM execution_decisions WHERE policy_id=? AND asset=? AND start_ms=?", (p["policy_id"], a, start)).fetchone()
        plan = json.loads(dec_row["plan"])
        prov = dec_row["provenance"]
        if dec_row["entry_action"] == "SKIP_TRADE":
            res = self._flat(dec_row, o, ["SKIPPED"], prov)
        else:
            entry = ent.make(plan["entry"], self.proto)
            pl = entry.resolve(o, market, now)
            if pl.status == ent.NOT_YET:
                return None
            if pl.status in (ent.EXPIRED, ent.SKIPPED):
                res = self._flat(dec_row, o, ["EXPIRED" if pl.status == ent.EXPIRED else "SKIPPED", "ENTRY_" + pl.reason[:40].upper().replace(" ", "_")], prov)
            else:
                rule = ex.make(plan["exit"], self.proto)
                spec = PositionSpec(p["policy_id"], p["policy_id"], "1", f"{a}:{start}", a, o["side"], dec_row["leverage"], dec_row["margin_usd"], o["start_ms"],
                                    max(o["start_ms"], min(t["t_ms"] for t in pl.tranches)), parent_decision_id=f"{p['policy_id']}:{a}:{start}", risk_budget_usd=o["budget_usd"],
                                    protocol=self.proto["version"], config=dict(extras=self._extras(market, o, forecasts), entry=plan["entry"], exit=plan["exit"]))
                x = self.proto["execution"]
                r = simulate(spec, market, list(pl.tranches), rule, o["horizon_ms"], now, prov, x["latency_ms"], x["exit_retry_ms"], x["min_fill_fraction"])
                res = r.to_dict()
                if getattr(rule, "dormant", False) and p["policy_id"] != "immediate_entry@1":
                    res["flags"] = sorted(set(res["flags"] + ["RULE_DORMANT"]))
                    res["evidence"], res["approximate"] = EV.INCOMPLETE_EVIDENCE, True
                res["quality"] = pl.quality
                if res["status"] == "OPEN":
                    return None
        if res["status"] == "UNRESOLVED" and now < o["horizon_ms"] + 6 * 3600 * 1000:
            return None                                       # more data may still arrive; retry next run
        self._store_sim(p["policy_id"], o, dec_row, res, now)
        return "unresolved" if res["status"] == "UNRESOLVED" else "ok"

    def _flat(self, dec_row, o, flags, prov):
        cls = EV.PROSPECTIVE_SHADOW_EXECUTION if prov == "PROSPECTIVE" else EV.POSITION_SPECIFIC_SIMULATION
        sid = sim_id(dec_row["policy_id"], o["asset"], o["start_ms"], "flat")
        return dict(simulation_id=sid, status="NOT_FILLED", evidence=cls, approximate=False, net_pnl_usd=0.0, gross_pnl_usd=0.0, fees_usd=0.0, funding_usd=0.0, slippage_usd=0.0, entry_px=None,
                    exit_px=None, qty=0.0, margin_usd=dec_row["margin_usd"], leverage=max(1, dec_row["leverage"]), notional_usd=dec_row["notional_usd"], mfe_usd=None, mae_usd=None,
                    entry_ms=None, exit_ms=o["horizon_ms"], exit_reason=None, liquidated=False, bounds=None, flags=["NO_EXPOSURE"] + flags, timeline=[], software="simulation-1.0")

    def _store_sim(self, pid, o, dec_row, res, now):
        a, start = o["asset"], o["start_ms"]
        with D.transaction(self.db):
            sid = res["simulation_id"] if res["simulation_id"] != "None" else sim_id(pid, a, start)
            cur = type("R", (), {"rowcount": insert_sim(
                self.db, policy_id=pid, asset=a, start_ms=start, simulation_id=sid, status=res["status"], evidence=res["evidence"], approximate=1 if res["approximate"] else 0,
                net_pnl_usd=res["net_pnl_usd"], gross_pnl_usd=res["gross_pnl_usd"], fees_usd=res["fees_usd"], funding_usd=res["funding_usd"], slippage_usd=res["slippage_usd"],
                entry_px=res["entry_px"], exit_px=res["exit_px"], qty=res["qty"], leverage=res["leverage"], margin_usd=res["margin_usd"], notional_usd=res["notional_usd"],
                mfe_usd=res["mfe_usd"], mae_usd=res["mae_usd"], entry_ms=res["entry_ms"], exit_ms=res["exit_ms"], exit_reason=res["exit_reason"], liquidated=1 if res["liquidated"] else 0,
                bounds=C.dump(res["bounds"]) if res["bounds"] else None, flags=C.dump(res["flags"]), simulated_ms=now, provenance=dec_row["provenance"],
                software=res.get("software", "simulation-1.0"))})
            if cur.rowcount:
                for i, ev in enumerate(res["timeline"]):
                    self.db.execute("INSERT OR IGNORE INTO position_events VALUES(?,?,?,?,?)", (sid, i, ev.get("t", 0), ev.get("event", "?"), C.dump(ev)))
                prev = None
                for i, (st, t, why) in enumerate(self._chain(res, dec_row, o)):
                    lifecycle.check(prev, st)
                    self.db.execute("INSERT OR IGNORE INTO position_lifecycle VALUES(?,?,?,?,?,?)", (sid, i, prev, st, t, why))
                    prev = st
            if res["status"] == "UNRESOLVED":
                D.incident(self.db, now, "simulation_unresolved", f"{pid}:{a}:{start}", ",".join(res["flags"])[:200])

    @staticmethod
    def _chain(res, dec_row, o):
        t0 = o["entry_at_ms"]
        chain = [("OPPORTUNITY_DETECTED", o["start_ms"], "central opportunity"), ("ENTRY_ASSESSMENT", t0, "entry policy assessed")]
        end = res["exit_ms"] or o["horizon_ms"]
        if res["status"] == "NOT_FILLED":
            if "EXPIRED" in res["flags"]:
                chain += [("WAITING_FOR_ENTRY", t0, "waiting policy"), ("EXPIRED", end, "signal never occurred")]
            else:
                chain += [("ABSTAINED", end, "no exposure")]
            return chain
        if res["status"] == "UNRESOLVED":
            chain += [("ENTRY_ELIGIBLE", t0, "eligible"), ("MISSING_MARKET_PATH", end, ",".join(res["flags"])[:80]), ("UNRESOLVED", end, "evidence insufficient")]
            return chain
        waited = res["entry_ms"] and res["entry_ms"] > t0 + 1000
        if waited:
            chain.append(("WAITING_FOR_ENTRY", t0, "waiting policy"))
        chain += [("ENTRY_ELIGIBLE", res["entry_ms"] or t0, "entry condition met"), ("OPEN", res["entry_ms"] or t0, "filled"), ("POSITION_MONITORING", res["entry_ms"] or t0, "monitoring")]
        if any(ev.get("event") == "EXIT_FILL" for ev in res["timeline"]) and sum(1 for ev in res["timeline"] if ev.get("event") == "EXIT_FILL") > 1:
            chain.append(("PARTIALLY_CLOSED", end, "partial exit"))
        chain += [("LIQUIDATED" if res["liquidated"] else "CLOSED", end, res["exit_reason"] or "closed"), ("FINANCIAL_RECONCILIATION", end, "settled through Central's mechanics"),
                  ("TRADE_ATTRIBUTION", end, "attributed"), ("LEARNING_AND_EVALUATION", end, "evaluated")]
        return chain

    # ------------------------------------------------------------------ reconcile / attribute / monitor (heavy)
    def _with_market(self, fn):
        mech = self.mech()
        if not mech:
            return "blocked: Central mechanics unavailable or changed"
        with self._feeds_fn() as (feed, books):
            return fn(MarketData(feed, books, mech))

    def reconcile(self, force=False, budget=None):
        from simulation.reconciliation import replay_central_order
        started, now = self.now(), self.now()

        def work(market):
            n, counts = 0, {}
            for r in self.db.execute("SELECT c.asset,c.start_ms FROM central_outcomes c WHERE NOT EXISTS (SELECT 1 FROM reconciliations x WHERE x.asset=c.asset AND x.start_ms=c.start_ms) "
                                     "ORDER BY c.start_ms LIMIT 40").fetchall():
                if budget and budget.exhausted(5):
                    break
                order = next((x for x in self.source.read(r["start_ms"] - 1, 200)["outcomes"] if x["asset"] == r["asset"] and x["start_ms"] == r["start_ms"]), None)
                if not order:
                    continue
                res = replay_central_order(dict(asset=order["asset"], start=order["start_ms"], p=order["p"], status=order["status"], entry=order["entry"], exit=order["exit"], pnl=order["pnl_usd"]), market)
                with D.transaction(self.db):
                    self.db.execute("INSERT OR IGNORE INTO reconciliations VALUES(?,?,?,?,?,?,?,?)", (r["asset"], r["start_ms"], res["classification"], res["recorded_pnl"], res["replay_pnl"],
                                                                                                         res["difference"], C.dump(res["detail"]), now))
                    if res["classification"] in ("ACCOUNTING_MISMATCH", "SOURCE_MISMATCH", "LIQUIDATION_AMBIGUITY"):
                        D.incident(self.db, now, "reconciliation_" + res["classification"].lower(), f"{r['asset']}:{r['start_ms']}", f"difference {res['difference']}")
                counts[res["classification"]] = counts.get(res["classification"], 0) + 1
                n += 1
            return dict(reconciled=n, classes=counts)
        out = self._with_market(work)
        self._task("reconcile", "OK" if isinstance(out, dict) else "BLOCKED", out if isinstance(out, str) else C.dump(out), started)
        return out

    def attribute(self, force=False, budget=None):
        started, now = self.now(), self.now()
        data = self.source.read(0) if self.source.available() else None

        def work(market):
            n = 0
            if not data:
                return dict(attributed=0)
            outs = {(x["asset"], x["start_ms"]): x for x in data["outcomes"]}
            opps = {(x["asset"], x["start_ms"]): x for x in data["opportunities"]}
            eligible = len(outs)
            for key, out in outs.items():
                if self.db.execute("SELECT 1 FROM attributions WHERE asset=? AND start_ms=?", key).fetchone():
                    continue
                if (budget and budget.exhausted(5)) or n >= 40:
                    break
                o = dict(opps[key])
                prov = self.db.execute("SELECT provenance FROM opportunities WHERE asset=? AND start_ms=?", key).fetchone()
                if prov is None:
                    continue
                attr = trade.attribute_trade(o, out, market, o.get("vector"))
                pts = [[t, round(m, 4)] for i, (t, m, _) in enumerate(market.marks(key[0], o["entry_at_ms"] - 1_800_000, o["horizon_ms"] + 1_800_000)) if i % 8 == 0]
                with D.transaction(self.db):
                    self.db.execute("INSERT OR IGNORE INTO attributions VALUES(?,?,?,?)", (key[0], key[1], C.dump(attr), now))
                    self.db.execute("INSERT OR REPLACE INTO live_state(key,at_ms,body) VALUES(?,?,?)", (f"path:{key[0]}:{key[1]}", now, C.dump(pts)))
                    for kind, impact, ctx in memory.detect(attr):
                        memory.record(self.db, now, key[0], key[1], "central_original@1", kind, impact, ctx, "ACTUAL_CENTRAL_EXECUTION", eligible)
                n += 1
            with D.transaction(self.db):
                self._missed_avoided(now)
                memory.refresh_status(self.db, self.proto, now)
            return dict(attributed=n)
        out = self._with_market(work)
        self._task("attribute", "OK" if isinstance(out, dict) else "BLOCKED", out if isinstance(out, str) else C.dump(out), started)
        return out

    def _missed_avoided(self, now):
        for r in self.db.execute("SELECT s.policy_id,s.asset,s.start_ms,s.status,s.flags,c.pnl_usd FROM simulations s JOIN central_outcomes c ON c.asset=s.asset AND c.start_ms=s.start_ms "
                                 "WHERE s.status='NOT_FILLED' AND NOT EXISTS (SELECT 1 FROM missed_avoided m WHERE m.policy_id=s.policy_id AND m.asset=s.asset AND m.start_ms=s.start_ms)").fetchall():
            c = counterfactual.classify_non_trade(r["pnl_usd"], r["status"], json.loads(r["flags"]))
            self.db.execute("INSERT OR IGNORE INTO missed_avoided VALUES(?,?,?,?,?,?,?,?)", (r["policy_id"], r["asset"], r["start_ms"], c["kind"], c.get("hindsight_pnl_usd"), r["pnl_usd"], c["note"], now))

    def monitor(self, force=False, budget=None):
        """Live view of open prospective shadow positions (never stored as results). Unrealised figures are mark-to-market only."""
        started, now = self.now(), self.now()
        forecasts = self._forecasts

        def work(market):
            items = []
            for o in self.db.execute("SELECT * FROM opportunities WHERE provenance='PROSPECTIVE' AND horizon_ms>? AND entry_at_ms<=?", (now, now)).fetchall():
                o = dict(o)
                for d in self.db.execute("SELECT * FROM execution_decisions WHERE asset=? AND start_ms=? AND entry_action<>'SKIP_TRADE' AND policy_id<>'central_original@1'", (o["asset"], o["start_ms"])).fetchall():
                    if len(items) >= 80 or (budget and budget.exhausted(5)):
                        break
                    plan = json.loads(d["plan"])
                    pl = ent.make(plan["entry"], self.proto).resolve(o, market, now)
                    if pl.status != ent.PLANNED:
                        items.append(dict(policy_id=d["policy_id"], asset=o["asset"], status=pl.status, note=pl.reason, expires_ms=pl.expires_ms))
                        continue
                    rule = ex.make(plan["exit"], self.proto)
                    spec = PositionSpec(d["policy_id"], d["policy_id"], "1", f"{o['asset']}:{o['start_ms']}", o["asset"], o["side"], d["leverage"], d["margin_usd"], o["start_ms"],
                                        max(o["start_ms"], min(t["t_ms"] for t in pl.tranches)), risk_budget_usd=o["budget_usd"], config=dict(extras=self._extras(market, o, forecasts)))
                    r = simulate(spec, market, list(pl.tranches), rule, o["horizon_ms"], now, "PROSPECTIVE").to_dict()
                    m = market.mark_at(o["asset"], now)
                    th = thesis.status(o["side"], o["p"], central_adapter.later_forecasts(forecasts, o["asset"], o["start_ms"]), now, o["horizon_ms"])
                    items.append(dict(policy_id=d["policy_id"], asset=o["asset"], status=r["status"], entry_px=r["entry_px"], mark=m[1] if m else None, unrealized_gross_usd=r["unrealized_gross_usd"],
                                      mfe_usd=r["mfe_usd"], mae_usd=r["mae_usd"], stop_level_pct=rule.stop_level_pct(), leverage=d["leverage"], margin_usd=d["margin_usd"], thesis=th,
                                      remaining_ms=max(0, o["horizon_ms"] - now), flags=r["flags"], net_pnl_usd=r["net_pnl_usd"], dormant=bool(getattr(rule, "dormant", False))))
            with D.transaction(self.db):
                self.db.execute("INSERT INTO live_state(key,at_ms,body) VALUES('open_positions',?,?) ON CONFLICT(key) DO UPDATE SET at_ms=excluded.at_ms,body=excluded.body", (now, C.dump(items)))
            return dict(monitored=len(items))
        out = self._with_market(work)
        self._task("monitor", "OK" if isinstance(out, dict) else "BLOCKED", out if isinstance(out, str) else C.dump(out), started)
        return out

    # ------------------------------------------------------------------ evaluate / review / learn / generate (light)
    def evaluate(self, force=False, budget=None):
        if not self._due("evaluate", force):
            return "not due"
        started, now = self.now(), self.now()
        init = self.proto["account"]["initial_equity_usd"]
        anchor = perf.anchor_ms(self.db)
        n = 0
        with D.transaction(self.db):
            central = perf.rows(self.db, "central_original@1")
            base = perf.rows(self.db, "immediate_entry@1")
            for p in self.policies():
                rows_all = perf.rows(self.db, p["policy_id"])
                if anchor is None or not rows_all:
                    continue
                m = perf.metrics(rows_all, init)
                self.db.execute("INSERT OR IGNORE INTO portfolio_snapshots VALUES(?,?,?,?,?,?,?)", (p["policy_id"], anchor, m["end_equity_usd"], m["net_pnl_usd"], m["max_drawdown"], max([init] + [c for c in m["curve"]]), m["trades"]))
                for versus, vrows in (("central_original@1", central), ("immediate_entry@1", base)):
                    if p["policy_id"] == versus:
                        continue
                    for prov in ("ALL", "PROSPECTIVE", "HISTORICAL_RECONSTRUCTION"):
                        sel = rows_all if prov == "ALL" else [r for r in rows_all if r["provenance"] == prov]
                        for wname, hours in [("lifetime", None)] + [(k, v) for k, v in self.proto["windows_hours"].items()]:
                            w = perf.window_filter(sel, hours, anchor)
                            pairs = perf.paired(w, vrows)
                            if not pairs and wname != "lifetime":
                                continue
                            body = dict(summary=perf.summarize(pairs), metrics=perf.metrics(w, init) if w else None, anchor_ms=anchor, window_hours=hours,
                                        comparable=len(pairs), excluded_unconfirmable=len([r for r in w if not perf.confirmable_row(r)]))
                            eid = stats.digest([p["policy_id"], versus, wname, prov, anchor, len(pairs)])[:24]
                            n += self.db.execute("INSERT OR IGNORE INTO paired_evaluations VALUES(?,?,?,?,?,?,?,?)", (eid, p["policy_id"], versus, wname, prov, now, len(pairs), C.dump(body))).rowcount
                self._interim_status(p, central, rows_all, now)
            self._task("evaluate", "OK", dict(evaluations=n), started)
        return dict(evaluations=n, anchor_ms=anchor)

    def _interim_status(self, p, central, rows_all, now):
        if p["role"] != "challenger":
            return
        cur = self.db.execute("SELECT verdict FROM policy_status WHERE policy_id=?", (p["policy_id"],)).fetchone()
        if cur and cur["verdict"] in ("CONFIRMED_IMPROVEMENT", "NO_CONFIRMED_IMPROVEMENT", "DEGRADED", "REJECTED"):
            return
        pairs = perf.paired(rows_all, central)
        pro = [x for x in pairs if any(r["asset"] == x["asset"] and r["start_ms"] == x["start_ms"] and r["provenance"] == "PROSPECTIVE" for r in rows_all)]
        label = perf.evidence_label(len(pairs), len(pro), perf.summarize(pairs))
        self.db.execute("UPDATE policy_status SET verdict=?, reason=?, updated_ms=? WHERE policy_id=?",
                        (label, f"{len(pairs)} comparable opportunities, {len(pro)} prospective (preliminary; not a confirmed result)", now, p["policy_id"]))

    def review(self, force=False, budget=None):
        """Frozen scientific review: once per policy, only from prospective, confirmable, non-approximate paired evidence."""
        if not self._due("review", force):
            return "not due"
        started, now = self.now(), self.now()
        rv, init = self.proto["review"], self.proto["account"]["initial_equity_usd"]
        central = perf.rows(self.db, "central_original@1", "PROSPECTIVE")
        cand = []
        for p in self.policies():
            if p["role"] != "challenger" or self.db.execute("SELECT 1 FROM statistical_reviews WHERE policy_id=?", (p["policy_id"],)).fetchone():
                continue
            rows_p = perf.rows(self.db, p["policy_id"], "PROSPECTIVE")
            vs = {v: perf.paired(rows_p, perf.rows(self.db, v, "PROSPECTIVE")) for v in rv["versus"]}
            weeks = {v: perf.weekly_blocks(pr) for v, pr in vs.items()}
            complete = min((len([k for k, b in w.items() if len(b) >= rv["min_trades_per_week"]]) for w in weeks.values()), default=0)
            if complete >= rv["min_complete_prospective_weeks"]:
                cand.append((p, rows_p, vs, weeks))
        reviewed = []
        with D.transaction(self.db):
            for p, rows_p, vs, weeks in cand:
                fam = len(cand) * len(rv["versus"])
                body, ok = {}, True
                for v in rv["versus"]:
                    first = min(weeks[v])
                    win = {k: b for k, b in weeks[v].items() if k < first + rv["min_complete_prospective_weeks"]}
                    means = [sum(b) / len(b) for b in win.values()]
                    pv = stats.sign_flip_p(means, seed=f"{p['policy_id']}|{v}")
                    mean = sum(means) / len(means)
                    body[v] = dict(weeks=len(win), mean_usd=round(mean, 6), p_value=pv, alpha_adjusted=rv["alpha"] / fam)
                    ok = ok and pv <= rv["alpha"] / fam and mean >= rv["min_effect_usd_per_opportunity"]
                m_p, m_c = perf.metrics(rows_p, init), perf.metrics(central, init)
                dd_ok = (m_p.get("max_drawdown") or 0) <= (m_c.get("max_drawdown") or 0) + rv["max_extra_drawdown_fraction"]
                lq_ok = m_p.get("liquidations", 0) <= m_c.get("liquidations", 0) + rv["max_extra_liquidations"]
                body["guards"] = dict(drawdown_ok=dd_ok, liquidations_ok=lq_ok, drawdown=m_p.get("max_drawdown"), central_drawdown=m_c.get("max_drawdown"))
                verdict = "CONFIRMED_IMPROVEMENT" if ok and dd_ok and lq_ok else "NO_CONFIRMED_IMPROVEMENT"
                start = min(r["start_ms"] for r in rows_p)
                self.db.execute("INSERT OR IGNORE INTO statistical_reviews VALUES(?,?,?,?,?,?,?,?,?)", (f"R-{p['policy_id']}", p["policy_id"], self.proto["version"], start, now, fam, C.dump(body), verdict, now))
                self.db.execute("UPDATE policy_status SET verdict=?, reason=?, updated_ms=? WHERE policy_id=?", (verdict, "frozen review completed", now, p["policy_id"]))
                if verdict == "CONFIRMED_IMPROVEMENT":
                    self.db.execute("INSERT OR IGNORE INTO promotion_decisions(policy_id,level,decision,reason,evidence_ref,decided_ms) VALUES(?,?,?,?,?,?)",
                                    (p["policy_id"], 1, "RESEARCH_ACCEPTED", "confirmed in the frozen review", f"R-{p['policy_id']}", now))
                reviewed.append((p["policy_id"], verdict))
            self._champion(now)
            self._task("review", "OK", dict(reviewed=reviewed), started)
        return dict(reviewed=reviewed)

    def _champion(self, now):
        acc = [r["policy_id"] for r in self.db.execute("SELECT policy_id FROM promotion_decisions WHERE level=1 AND decision='RESEARCH_ACCEPTED'")]
        best, best_v = None, None
        for pid in acc:
            s = perf.summarize(perf.paired(perf.rows(self.db, pid, "PROSPECTIVE"), perf.rows(self.db, "central_original@1", "PROSPECTIVE")))
            if s.get("n") and (best_v is None or s["mean_usd"] > best_v):
                best, best_v = pid, s["mean_usd"]
        if best:
            cur = self.db.execute("SELECT policy_id FROM champion_history ORDER BY id DESC LIMIT 1").fetchone()
            if not cur or cur[0] != best:
                self.db.execute("INSERT INTO champion_history(at_ms,policy_id,level,reason) VALUES(?,?,2,?)", (now, best, "best prospective improvement among research-accepted policies"))
                self.db.execute("INSERT OR IGNORE INTO promotion_decisions(policy_id,level,decision,reason,evidence_ref,decided_ms) VALUES(?,?,?,?,?,?)",
                                (best, 2, "SHADOW_CHAMPION", "strongest independently validated policy", None, now))

    def learn(self, force=False, budget=None):
        if not self._due("learn", force):
            return "not due"
        started, now = self.now(), self.now()
        n = 0
        with D.transaction(self.db):
            central = perf.rows(self.db, "central_original@1")
            for p in self.policies():
                if p["role"] != "challenger":
                    continue
                rows_p = perf.rows(self.db, p["policy_id"])
                pairs = perf.paired(rows_p, central)
                if len(pairs) < 3:
                    continue
                s = perf.summarize(pairs)
                pro = sum(1 for r in rows_p if r["provenance"] == "PROSPECTIVE")
                label = perf.evidence_label(len(pairs), pro, s)
                text = f"{p['policy_id']}: mean difference vs Central USD {s['mean_usd']:+.4f} per opportunity over {s['n']} comparable opportunities (lower bound {s['lower_bound_usd']})."
                n += self.db.execute("INSERT OR REPLACE INTO findings VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                     (f"F-{p['policy_id']}", "policy_vs_central", None, text, p["policy_id"], C.dump(dict(window="lifetime")), s["n"], s["n"] - pro, pro,
                                      "PRELIMINARY_OBSERVATION" if label in ("EARLY_OBSERVATION", "PRELIMINARY_PATTERN", "HISTORICAL_SUPPORT", "INSUFFICIENT_EVIDENCE") else label, None, s["mean_usd"], now)).rowcount
            self._task("learn", "OK", dict(findings=n), started)
        return dict(findings=n)

    def generate(self, force=False, budget=None):
        """Bounded, memory-aware instantiation of combined challengers from the approved library: the best-supported entry x the best-supported exit."""
        if not self._due("generate", force):
            return "not due"
        started, now = self.now(), self.now()
        ch = self.proto["challengers"]
        central = perf.rows(self.db, "central_original@1")
        with D.transaction(self.db):
            live = self.db.execute("SELECT COUNT(*) FROM exec_policies WHERE parent IS NOT NULL AND kind='combo'").fetchone()[0]
            made = []
            if len(central) >= self.proto["learning"]["min_pooled_opportunities"] and live < ch["max_total"]:
                best = {"entry": None, "exit": None}
                for p in self.policies():
                    if p["kind"] not in ("entry", "exit") or p["separate_objective"]:
                        continue
                    s = perf.summarize(perf.paired(perf.rows(self.db, p["policy_id"]), perf.rows(self.db, "immediate_entry@1")))
                    lb = s.get("lower_bound_usd")
                    if s.get("n", 0) >= self.proto["learning"]["min_pooled_opportunities"] and lb is not None and lb > 0:
                        cur = best[p["kind"]]
                        if cur is None or lb > cur[0]:
                            best[p["kind"]] = (lb, p)
                if best["entry"] and best["exit"]:
                    e, x = best["entry"][1], best["exit"][1]
                    ecfg, xcfg = json.loads(e["entry_cfg"]), json.loads(x["exit_cfg"])
                    item = dict(policy_id=f"combo_{e['policy_id'].split('@')[0]}__{x['policy_id'].split('@')[0]}@1", kind="combo", stage=4, entry_cfg=ecfg, exit_cfg=xcfg, risk_cfg={"source": "central"},
                                role="challenger", config_hash=catalog._cfg_hash(ecfg, xcfg, {"source": "central"}), parent=f"{e['policy_id']}+{x['policy_id']}")
                    known = {r["config_hash"] for r in self.db.execute("SELECT config_hash FROM exec_policies")}
                    bad = {r["config_hash"] for r in self.db.execute("SELECT config_hash FROM research_memory WHERE status IN ('CONFIRMED_NO_BENEFIT','CONFIRMED_HARMFUL')") if r["config_hash"]}
                    if item["config_hash"] not in known and item["config_hash"] not in bad and len(made) < ch["max_per_cycle"]:
                        self._register_policy(item, now, parent=item["parent"], hypothesis=f"Combining {e['policy_id']} and {x['policy_id']}, each already supported on its own, improves net result without extra drawdown.")
                        made.append(item["policy_id"])
            # rejected challengers become research memory so they are never re-proposed
            for r in self.db.execute("SELECT p.policy_id,p.config_hash,s.verdict FROM exec_policies p JOIN policy_status s USING(policy_id) WHERE s.verdict IN ('NO_CONFIRMED_IMPROVEMENT','REJECTED','DEGRADED')"):
                self.db.execute("INSERT OR IGNORE INTO research_memory VALUES(?,?,?,?,?,?,?,?,?,?)", (f"M-{r['policy_id']}", "policy", f"{r['policy_id']} did not improve on Central", r["config_hash"], r["verdict"], 0,
                                                                                                       "no confirmed improvement", "CONFIRMED_NO_BENEFIT", r["policy_id"], now))
            self._task("generate", "OK", dict(generated=made), started)
        return dict(generated=made)


def contracts_iso(ms):
    import datetime
    return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def lanes_for(mode):
    return [LANE_OF[mode]] if mode in LANE_OF else ["light", "heavy"]


def main(argv=None):
    ap = argparse.ArgumentParser(description="JEV Autonomous Entry and Exit Intelligence Engine (one bounded execution, shadow research only)")
    ap.add_argument("--root", default=str(Path.home() / "execution-lab"))
    ap.add_argument("--home", default=None)
    ap.add_argument("--mode", default="cycle", choices=["cycle", "light", "heavy", "ingest", "decide", "simulate", "reconcile", "attribute", "monitor", "evaluate", "review", "learn", "generate", "export", "status"])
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
            print(json.dumps(dict(schema=D.schema_version(eng.db), protocol=eng.proto["version"], policies=eng.db.execute("select count(*) from exec_policies").fetchone()[0],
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
