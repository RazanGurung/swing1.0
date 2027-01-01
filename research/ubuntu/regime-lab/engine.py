"""Market Regime Intelligence engine: one bounded tick.   engine.py --root R --home H --mode light|heavy --trigger timer|manual|boot

light  = observer: read new closed candles, classify (incumbent + shadow challengers), store, derive transitions/forecasts, publish labels and live state.
heavy  = analysis: historical reconstruction, mistakes, challenger research, independent evaluation, downstream attribution, full publication.
Idempotent (every write is INSERT OR IGNORE keyed by the observation), safe to kill at any point (one transaction per unit of work, atomic snapshot publication),
and a failed tick never leaves a half-published snapshot. SHADOW RESEARCH ONLY."""
import argparse
import json
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import configuration as C
import warm
import consumers as CN
import database as D
import evaluate as E
import learning as L
import resources
import sources as S
import stats
import transitions as T
from classify import Params, classify_series, cross_asset

B = C.B


def now_ms():
    return time.time_ns() // 1_000_000


COLS = ("asset,open_ms,algorithm_id,taxonomy_version,raw_regime,confirmed_regime,previous_regime,pending_regime,confidence,confidence_kind,alternatives,evidence_for,evidence_against,"
        "secondary,completeness,stability,bars_in_regime,unknown_reason,z,vol,vol_quantile,source_open_ms,source_close_ms,source_observed_ms,feature_available_ms,"
        "classification_start_ms,classification_available_ms,registered_ms,provenance")


class Engine:
    def __init__(self, root, home=None, clock=now_ms, market_db=None):
        self.paths = C.Paths(root, home)
        if market_db:
            self.paths.market_db = Path(market_db)
        self.clock = clock
        self.proto, self.proto_sha = C.load_protocol()
        self.params = Params.from_protocol(self.proto)
        self.paths.ensure()
        self.db = D.connect(self.paths.db)
        self.now = clock()
        D.migrate(self.db, self.now)
        self.freeze_protocol()
        self.incumbent = self.register_algorithm(self.params, "incumbent", "INCUMBENT")
        self.taxonomy = self.proto["taxonomy"]["version"]
        self.db.execute("INSERT OR IGNORE INTO regime_taxonomies VALUES(?,?,?)", (self.taxonomy, json.dumps(C.regime_names(self.proto)), self.now))

    # ------------------------------------------------------------------ setup
    def freeze_protocol(self):
        row = self.db.execute("SELECT sha256 FROM protocols WHERE version=?", (self.proto["protocol"],)).fetchone()
        if row is None:
            self.db.execute("INSERT INTO protocols VALUES(?,?,?,?)", (self.proto["protocol"], self.proto_sha, json.dumps(self.proto, sort_keys=True), self.now))
        elif row[0] != self.proto_sha:
            D.incident(self.db, self.now, "PROTOCOL_CHANGED", None, f"{row[0][:12]} -> {self.proto_sha[:12]}")
            raise RuntimeError("the frozen protocol file changed; this is a new protocol version and needs a new database or an explicit migration")

    def register_algorithm(self, params, role, stage, parent=None, note=None):
        aid = params.algorithm_id()
        self.db.execute("INSERT OR IGNORE INTO regime_algorithms VALUES(?,?,?,?,?,?,?,?,?)",
                        (aid, params.name, json.dumps(params.as_dict(), sort_keys=True), L.config_hash(params), self.now, role, parent, stage, note))
        return aid

    def shadow_challengers(self):
        out = []
        for r in self.db.execute("SELECT a.algorithm_id, a.params FROM regime_algorithms a JOIN regime_challengers c USING(algorithm_id) WHERE c.stage='PROSPECTIVE_SHADOW'"):
            out.append((r[0], Params(**json.loads(r[1]))))
        return out

    # ------------------------------------------------------------------ ingest + classify
    def read_bars(self):
        bars, problems = S.read_bars(self.paths.market_db, 0, self.now)
        for p in problems:
            D.incident(self.db, self.now, p["kind"], p.get("asset"), p.get("detail", "") + (f" @{p['open_ms']}" if "open_ms" in p else ""))
        self.db.execute("INSERT OR REPLACE INTO source_health VALUES(?,?,?,?,?)",
                        ("candles_4h", self.now, "available" if any(bars.values()) else "unavailable", max((b[-1]["observed_ms"] for b in bars.values() if b), default=None),
                         f"{sum(len(v) for v in bars.values())} bars; {len(problems)} problem(s)"))
        return bars

    def provenance(self, close_ms, observed_ms):
        limit = self.proto["prospective_eligibility_ms"]
        return "PROSPECTIVE" if (self.now - close_ms <= limit and observed_ms - close_ms <= limit) else "HISTORICAL_RECONSTRUCTION"

    def classify_and_store(self, bars_by_asset, algorithms):
        """Classify with every algorithm and store NEW rows. A stored row is never replaced; a recomputation that disagrees is an incident."""
        stored = {}
        counts = dict(new=0, diverged=0)
        for asset, bars in bars_by_asset.items():
            if not bars:
                continue
            with D.tx(self.db):
                for b in bars:
                    sha = S.bar_digest(b)
                    cur = self.db.execute("INSERT OR IGNORE INTO regime_observations VALUES(?,?,?,?,?,?)", (asset, b["open_ms"], sha, b["close_ms"], b["observed_ms"], self.now))
                    if not cur.rowcount:
                        old = self.db.execute("SELECT bar_sha FROM regime_observations WHERE asset=? AND open_ms=?", (asset, b["open_ms"])).fetchone()[0]
                        if old != sha:
                            D.incident(self.db, self.now, "BAR_CHANGED_AT_SOURCE", asset, f"open_ms={b['open_ms']}")
            for aid, params in algorithms:
                rows = warm.classify(asset, bars, params, self.paths, self.now)
                have = {r[0]: r[1:] for r in self.db.execute("SELECT open_ms, raw_regime, confirmed_regime, classification_available_ms, provenance, registered_ms FROM regime_classifications WHERE asset=? AND algorithm_id=?", (asset, aid))}
                with D.tx(self.db):
                    for r, b in zip(rows, bars):
                        t = r["open_ms"]
                        if t in have:
                            h = have[t]
                            if (h[0], h[1], h[2]) != (r["raw_regime"], r["confirmed_regime"], r["classification_available_ms"]):
                                counts["diverged"] += 1
                                D.incident(self.db, self.now, "CLASSIFICATION_DIVERGED", asset, f"{aid} open_ms={t}")
                            continue
                        prov = self.provenance(r["source_close_ms"], r["source_observed_ms"])
                        self.db.execute(f"INSERT OR IGNORE INTO regime_classifications({COLS}) VALUES({','.join('?' * 29)})", (
                            asset, t, aid, self.taxonomy, r["raw_regime"], r["confirmed_regime"], r["previous_regime"], r["pending_regime"], r["confidence"], r["confidence_kind"],
                            C.dump(r["alternatives"]), C.dump(r["evidence_for"]), C.dump(r["evidence_against"]), C.dump(r["secondary"]), r["completeness"], r["stability"],
                            r["bars_in_confirmed_regime"], r["unknown_reason"], r["z"], r["vol"], r["vol_quantile"], r["source_open_ms"], r["source_close_ms"], r["source_observed_ms"],
                            r["feature_available_ms"], r["classification_start_ms"], r["classification_available_ms"], self.now, prov))
                        counts["new"] += 1
        return counts

    def stored_rows(self, asset, aid):
        out = []
        for r in self.db.execute(f"SELECT {COLS} FROM regime_classifications WHERE asset=? AND algorithm_id=? ORDER BY open_ms", (asset, aid)):
            d = dict(r)
            d["bars_in_confirmed_regime"] = d.pop("bars_in_regime")
            d["secondary"] = json.loads(d["secondary"])
            d["alternatives"] = json.loads(d["alternatives"])
            d["evidence_for"] = json.loads(d["evidence_for"])
            d["evidence_against"] = json.loads(d["evidence_against"])
            d["direction"] = d["raw_regime"].split("_")[0] if d["raw_regime"] != "unknown" else None
            d["volatility"] = d["raw_regime"].split("_")[1] if d["raw_regime"] != "unknown" else None
            out.append(d)
        return out

    # ------------------------------------------------------------------ derived transition intelligence
    def derive(self, asset, aid, rows, forecast_tail=None):
        P = self.proto["transitions"]
        eps = T.episodes(rows)
        trs = T.transitions(rows, P["false_transition_within_bars"])
        with D.tx(self.db):
            for t in trs:
                self.db.execute("INSERT OR IGNORE INTO regime_transitions VALUES(?,?,?,?,?,?,?,?,?,?)",
                                (asset, aid, t["confirmed_open_ms"], t["from_regime"], t["to_regime"], json.dumps(t["kinds"]), t["raw_first_open_ms"], t["delay_bars"], t["available_ms"],
                                 rows[t["i"]]["provenance"]))
                if t["reverted"] is not None:
                    self.db.execute("INSERT OR IGNORE INTO regime_transition_outcomes VALUES(?,?,?,?,?,?)",
                                    (asset, aid, t["confirmed_open_ms"], t["reverted"], P["false_transition_within_bars"], t["resolved_open_ms"]))
            for e in eps:
                if e["complete"] and e["regime"] != "unknown":
                    self.db.execute("INSERT OR IGNORE INTO regime_durations VALUES(?,?,?,?,?,?)", (asset, aid, e["regime"], e["start_open_ms"], e["end_open_ms"], e["bars"]))
            start = 0 if forecast_tail is None else max(0, len(rows) - forecast_tail)
            fcs = T.issue_forecasts(rows, eps, P["forecast_horizons_bars"], P, start_i=start)
            for (i, h), f in fcs.items():
                r = rows[i]
                self.db.execute("INSERT OR IGNORE INTO regime_transition_forecasts VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                                (asset, aid, r["open_ms"], h, f["p"], f["method"], f["n"], f["regime"], r["classification_available_ms"], self.now, r["provenance"]))
            pending = self.db.execute("SELECT f.issued_open_ms, f.horizon_bars FROM regime_transition_forecasts f LEFT JOIN regime_forecast_outcomes o ON o.asset=f.asset AND o.algorithm_id=f.algorithm_id "
                                      "AND o.issued_open_ms=f.issued_open_ms AND o.horizon_bars=f.horizon_bars WHERE f.asset=? AND f.algorithm_id=? AND o.issued_open_ms IS NULL", (asset, aid)).fetchall()
            index = {r["open_ms"]: i for i, r in enumerate(rows)}
            for t, h in pending:
                i = index.get(t)
                if i is None:
                    continue
                y = T.resolve_forecast(rows, i, h)
                if y is not None:
                    self.db.execute("INSERT OR IGNORE INTO regime_forecast_outcomes VALUES(?,?,?,?,?,?)", (asset, aid, t, h, y, self.now))
        return eps, trs

    # ------------------------------------------------------------------ tick
    def start_run(self, mode, trigger):
        cur = self.db.execute("INSERT INTO engine_runs(started_ms,status,trigger_source,software,protocol_sha,mode) VALUES(?,?,?,?,?,?)",
                              (self.now, "RUNNING", trigger, C.SOFTWARE_VERSION, self.proto_sha, mode))
        return cur.lastrowid

    def finish_run(self, run_id, status, summary=None, error=None):
        self.db.execute("UPDATE engine_runs SET finished_ms=?, status=?, summary=?, error=? WHERE run_id=?", (self.clock(), status, C.dump(summary) if summary else None, error, run_id))

    def task(self, name, status, detail=None, ok=True):
        t = self.clock()
        self.db.execute("INSERT INTO task_state(task,last_started_ms,last_finished_ms,last_status,detail,last_success_ms,completed_runs) VALUES(?,?,?,?,?,?,?) "
                        "ON CONFLICT(task) DO UPDATE SET last_started_ms=excluded.last_started_ms,last_finished_ms=excluded.last_finished_ms,last_status=excluded.last_status,"
                        "detail=excluded.detail,last_success_ms=CASE WHEN ?=1 THEN excluded.last_finished_ms ELSE last_success_ms END,completed_runs=completed_runs+?",
                        (name, self.now, t, status, C.dump(detail) if detail is not None else None, t if ok else None, 1 if ok else 0, 1 if ok else 0, 1 if ok else 0))

    def tick(self, mode="light", trigger="timer"):
        import publish as PUB
        heavy = mode == "heavy"
        readings = resources.sample(self.paths.root)
        ok, why = resources.decide(readings, heavy=heavy)
        run_id = self.start_run(mode, trigger)
        if not ok:
            self.finish_run(run_id, "DEFERRED", dict(reason=why))
            self.task(f"{mode}", "DEFERRED", dict(reason=why), ok=False)
            return dict(status="DEFERRED", reason=why)
        budget = resources.Budget(self.proto.get("budget_s", C.RESOURCES["max_runtime_s"]))
        try:
            bars = self.read_bars()
            algos = [(self.incumbent, self.params)] + self.shadow_challengers()
            counts = self.classify_and_store(bars, algos)
            analysis = {}
            for asset in C.ASSETS:
                rows = self.stored_rows(asset, self.incumbent)
                if rows:
                    self.derive(asset, self.incumbent, rows, forecast_tail=None if heavy else 120)
                for aid, p in algos[1:]:
                    cr = self.stored_rows(asset, aid)
                    if cr:
                        self.derive(asset, aid, cr, forecast_tail=120)
            if heavy:
                analysis = self.analyse(bars, budget)
                self.save_analysis(analysis)
            else:
                analysis = self.load_analysis()
            analysis["cross_asset_latest"] = self.cross_latest(bars)
            pub = PUB.publish(self, bars, analysis, mode)
            self.finish_run(run_id, "OK", dict(classifications_new=counts["new"], diverged=counts["diverged"], published=pub["files"], mode=mode))
            self.task(mode, "OK", dict(new=counts["new"]))
            return dict(status="OK", counts=counts, published=pub)
        except Exception as err:
            self.finish_run(run_id, "FAILED", error=f"{type(err).__name__}: {err}")
            self.task(mode, "FAILED", dict(error=str(err)[:300]), ok=False)
            D.incident(self.db, self.clock(), "RUN_FAILED", None, f"{mode}: {type(err).__name__}: {err}")
            raise

    def cross_latest(self, bars):
        series = {}
        for asset in C.ASSETS:
            b = bars.get(asset, [])[-160:]
            rows = {r["open_ms"]: r for r in self.stored_rows(asset, self.incumbent)[-160:]}
            series[asset] = {x["open_ms"]: dict(close=x["close"], prev_close=(b[i - 1]["close"] if i else None), direction=(rows.get(x["open_ms"]) or {}).get("direction"))
                             for i, x in enumerate(b)}
        res = cross_asset(series["BTC"], series["ETH"], self.params)
        if not res:
            return dict(correlation=None, alignment=None, reason="no overlapping bars")
        t = max(res)
        return dict(open_ms=t, **res[t], window_bars=self.params.correlation_window)

    # ------------------------------------------------------------------ heavy analysis
    def analysis_path(self):
        return self.paths.artifacts / "analysis.json"

    def save_analysis(self, a):
        p = self.analysis_path()
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(a, sort_keys=True, default=str, allow_nan=False), encoding="utf-8", newline="\n")
        import os
        os.replace(tmp, p)

    def load_analysis(self):
        try:
            return json.loads(self.analysis_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def prospective_weeks(self):
        r = self.db.execute("SELECT MIN(registered_ms), MAX(registered_ms) FROM regime_classifications WHERE algorithm_id=? AND provenance='PROSPECTIVE'", (self.incumbent,)).fetchone()
        return 0.0 if not r or r[0] is None else (r[1] - r[0]) / (7 * 86_400_000)

    def analyse(self, bars, budget):
        a = dict(generated_ms=self.now, reports={}, status=None, challengers=[], mistakes={}, downstream={})
        fwd = self.proto["evaluation"]["forward_bars"]
        by_asset_rows = {}
        for asset in C.ASSETS:
            rows = self.stored_rows(asset, self.incumbent)
            b = {x["open_ms"]: x for x in bars.get(asset, [])}
            pairs = [(b[r["open_ms"]], r) for r in rows if r["open_ms"] in b]
            by_asset_rows[asset] = ([p[0] for p in pairs], [p[1] for p in pairs])
        for asset, (bb, rr) in by_asset_rows.items():
            if not rr:
                continue
            trs = T.transitions(rr, self.proto["transitions"]["false_transition_within_bars"])
            fc = [(f[0], f[1]) for f in self.db.execute("SELECT f.p_change, o.changed FROM regime_transition_forecasts f JOIN regime_forecast_outcomes o ON o.asset=f.asset AND o.algorithm_id=f.algorithm_id AND o.issued_open_ms=f.issued_open_ms AND o.horizon_bars=f.horizon_bars WHERE f.asset=? AND f.algorithm_id=? AND f.horizon_bars=? ORDER BY f.issued_open_ms", (asset, self.incumbent, 2))]
            a["reports"][asset] = {prov or "ALL": E.recognition_report(asset, bb, rr, self.proto, provenance=prov, transitions_list=trs if prov is None else [t for t in trs if rr[t["i"]]["provenance"] == prov],
                                                                       forecast_pairs=fc if prov is None else None, seed=f"{asset}:{prov}")
                                   for prov in (None, "PROSPECTIVE", "HISTORICAL_RECONSTRUCTION")}
            eps = T.episodes(rr)
            a.setdefault("durations", {})[asset] = T.duration_stats(eps)
            a.setdefault("matrix", {})[asset] = T.transition_matrix(trs)
            a.setdefault("recent_transitions", {})[asset] = [dict(open_ms=t["confirmed_open_ms"], **{k: t[k] for k in ("from_regime", "to_regime", "kinds", "delay_bars", "reverted")}) for t in trs[-40:]]
            ms = L.find_mistakes(asset, bb, rr, self.incumbent, self.proto, self.now)
            with D.tx(self.db):
                L.record_mistakes(self.db, self.incumbent, asset, ms, self.now)
        # evaluation status from prospective evidence
        pro = a["reports"].get("BTC", {}).get("PROSPECTIVE")
        weeks = self.prospective_weeks()
        halves = {}
        status, reason = ("INSUFFICIENT_EVIDENCE", "no prospective classifications with matured outcomes yet")
        if pro:
            status, reason = E.engine_status(pro, None, None, weeks, self.proto)
        a["status"] = dict(status=status, reason=reason, prospective_weeks=weeks, required_weeks=self.proto["evaluation"]["prospective_weeks_for_validation"], statuses=list(C.STATUSES))
        # challenger research (bounded)
        recurring = [r[0] for r in self.db.execute("SELECT kind FROM regime_learning_memory WHERE count>=? GROUP BY kind", (self.proto["learning"]["recurrence_min"],))]
        if not budget.exhausted(60):
            historical = {k: v[0] for k, v in by_asset_rows.items() if len(v[0]) > 400}
            if historical:
                with D.tx(self.db):
                    a["challengers"] = L.run_experiments(self.db, historical, self.params, self.proto, self.now, recurring, budget)
        # downstream attribution (read-only)
        idx = {asset: CN.LabelIndex(rr, self.proto["publishing"]["max_label_age_ms"]) for asset, (bb, rr) in by_asset_rows.items()}
        first_pro = self.db.execute("SELECT MIN(registered_ms) FROM regime_classifications WHERE algorithm_id=? AND provenance='PROSPECTIVE'", (self.incumbent,)).fetchone()[0]
        trades = CN.central_trades(self.paths.central_ledger)
        trows, recs, unl = CN.trades_by_regime(trades, idx, first_pro, self.proto)
        with D.tx(self.db):
            for r in recs:
                self.db.execute("INSERT OR IGNORE INTO regime_trade_outcomes VALUES(?,?,?,?,?,?,?,?,?)",
                                (r["source"], r["asset"], r["start_ms"], r["regime"], r["label_available_ms"], r["entry_ms"], r["net"], r["provenance"], self.now))
        mrows, munl = CN.models_by_regime(CN.member_observations(self.paths.weighting_db), idx, self.proto)
        a["downstream"] = dict(central_trades=dict(rows=trows, unlabelled=unl, n_trades=len(trades)), models=dict(rows=mrows, unlabelled=munl),
                               risk_context=CN.risk_context(trades, idx, self.proto), execution_context=CN.execution_context(trades, idx, self.proto),
                               integrations=CN.integration_status(self.paths, bool(by_asset_rows["BTC"][1]), self.now))
        return a


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--home")
    ap.add_argument("--mode", choices=("light", "heavy", "status"), default="light")
    ap.add_argument("--trigger", default="timer")
    args = ap.parse_args(argv)
    if args.mode == "status":                      # initialise / migrate the engine's own database only; no source is read, nothing is published
        e = Engine(args.root, args.home)
        print(json.dumps(dict(status="READY", software=C.SOFTWARE_VERSION, algorithm=e.incumbent, protocol_sha=e.proto_sha, database=str(e.paths.db))))
        return 0
    lock = resources.Lock(Path(args.root) / "locks" / f"engine-{args.mode}.lock")
    with lock as got:
        if got is None:
            print("another tick of this lane is running")
            return 0
        try:
            res = Engine(args.root, args.home).tick(args.mode, args.trigger)
        except Exception:
            traceback.print_exc()
            return 1
        print(json.dumps(res, default=str)[:400])
        return 0


if __name__ == "__main__":
    sys.exit(main())
