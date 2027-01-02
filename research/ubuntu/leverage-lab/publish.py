"""Atomic, read-only snapshots for the dashboard and the Go API (`/api/research/leverage/*`).

Every file is `{schema_version:1, snapshot_id, generated_at, expires_at, mode:"ISOLATED_RESEARCH_ONLY", production_activation:false, banner, source_freshness, data}`. All files of one publication
share `generated_at` and `snapshot_id`; `manifest.json` is written last and is the commit marker. Files are replaced atomically. Performance figures here are DESCRIPTIVE statistics of settled
alternatives; only the evaluator's conclusions may be read as evidence of improvement, and the files say so."""
import json
import math
import os
from collections import defaultdict
from pathlib import Path

import analysis as AN
import evaluator as EV
import learn as LN
import portfolios as PF
import sources as SRC
import stats
from configuration import BANNER, MAX_LEVERAGE, MODE, SOFTWARE_VERSION, canonical, margin_grid

FRESH_MS = 6 * 3_600_000
SCHEMA = 1
MAX_DETAIL = 80
NOTE = "Descriptive statistics of settled alternatives. They are not evidence of improvement: only the independent evaluation is."


def iso(ms):
    import datetime as dt
    return None if ms is None else dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _j(raw, default=None):
    try:
        return json.loads(raw) if raw else default
    except (TypeError, ValueError):
        return default


def _write(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(doc, allow_nan=False, separators=(",", ":")), encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def _clean(o):
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


def downsample(points, n=300):
    if len(points) <= n:
        return points
    step = len(points) / n
    return [points[int(i * step)] for i in range(n - 1)] + [points[-1]]


def _cell_collect(db, ctx_filter=None):
    """{(kind, a, b): ([roe], [liq], [(oid, roe)])} over the learning examples, optionally restricted to a context."""
    acc = defaultdict(lambda: ([], [], []))
    for e in EV.examples(db):
        k = e["key"]
        if ctx_filter and not ctx_filter(k):
            continue
        for ck, (x, liq, sid) in e["cells"].items():
            parts = ck.split(":")
            key = (parts[0], parts[1], parts[2])
            v = acc[key]
            v[0].append(x)
            v[1].append(liq)
            v[2].append((e["oid"], x))
    return acc


def run(eng, now, light=False):
    db, proto = eng.db, eng.proto
    out = eng.paths.publish
    ref = proto["account"]["reference_equity_usd"]
    sid = stats.digest([now, db.execute("SELECT count(*) FROM leverage_scenario_results").fetchone()[0], db.execute("SELECT count(*) FROM leverage_positions").fetchone()[0]])[:20]
    health = SRC.source_health(eng.paths)
    fresh = {k: dict(status=v["status"], latest=iso(v.get("latest_ms"))) for k, v in health.items()}
    env = lambda **data: dict(schema_version=SCHEMA, snapshot_id=sid, generated_at=iso(now), expires_at=iso(now + FRESH_MS), mode=MODE, production_activation=False, banner=BANNER,
                               source_freshness=fresh, note=NOTE, data=_clean(data))
    files = {}

    # ---- summary ------------------------------------------------------------
    one = lambda q, *a: db.execute(q, a).fetchone()[0]
    ev_counts = {r[0]: r[1] for r in db.execute("SELECT evidence,count(*) FROM leverage_scenario_results GROUP BY evidence")}
    backlog = {}
    r = db.execute("SELECT COUNT(*) n, MIN(due_ms) o FROM leverage_settlement_queue WHERE state='PENDING' AND due_ms<=?", (now,)).fetchone()
    backlog = dict(due=r["n"], oldest_due=iso(r["o"]), lag_hours=round((now - r["o"]) / 3_600_000, 2) if r["o"] else 0, not_yet_due=one("SELECT COUNT(*) FROM leverage_settlement_queue WHERE state='PENDING' AND due_ms>?", now))
    summary = dict(software=SOFTWARE_VERSION, protocol=proto["protocol"], max_leverage=MAX_LEVERAGE, leverage_range=[1, 20], margin_grid_usd=margin_grid(proto),
                   opportunities=dict(total=one("SELECT count(*) FROM leverage_opportunities"), prospective=one("SELECT count(*) FROM leverage_opportunities WHERE provenance='PROSPECTIVE_SHADOW'"),
                                      reconstructed=one("SELECT count(*) FROM leverage_opportunities WHERE provenance='HISTORICAL_RECONSTRUCTION'"), excluded=one("SELECT count(*) FROM leverage_exclusions"),
                                      by_asset={r[0]: r[1] for r in db.execute("SELECT asset,count(*) FROM leverage_opportunities GROUP BY asset")}, ready=PF.census(db)["usable"], evidence=PF.census(db)),
                   scenarios=dict(registered=one("SELECT count(*) FROM leverage_scenario_specs"), feasible=one("SELECT count(*) FROM leverage_scenario_specs WHERE feasible=1"),
                                  infeasible=one("SELECT count(*) FROM leverage_scenario_specs WHERE feasible=0"), settled=one("SELECT count(*) FROM leverage_scenario_results WHERE final=1 AND evidence IN ('CONFIRMED_SIMULATION','POSITION_SPECIFIC_ESTIMATE')"),
                                  liquidated=one("SELECT count(*) FROM leverage_liquidations"), by_evidence=ev_counts),
                   settlement_quality=settlement_quality(db, now), backlog=backlog, portfolios=one("SELECT count(*) FROM leverage_portfolios"), mistakes=one("SELECT count(*) FROM leverage_mistakes"), challengers=one("SELECT count(*) FROM leverage_challengers"),
                   adaptive_policy=eng.meta("adaptive_policy"), latest_opportunity=iso(one("SELECT max(decided_ms) FROM leverage_opportunities")), explanation=NOTE)
    files["summary"] = summary

    # ---- opportunities ------------------------------------------------------
    opps = []
    for o in db.execute("SELECT * FROM leverage_opportunities ORDER BY decided_ms DESC, opportunity_id LIMIT 300"):
        c = db.execute("SELECT features,vol_bucket,regime_bucket FROM leverage_context WHERE opportunity_id=?", (o["opportunity_id"],)).fetchone()
        sc = db.execute("SELECT count(*) n, sum(feasible) f FROM leverage_scenario_specs WHERE opportunity_id=?", (o["opportunity_id"],)).fetchone()
        done = db.execute("SELECT count(*) FROM leverage_scenario_results r JOIN leverage_scenario_specs s ON s.scenario_id=r.scenario_id WHERE s.opportunity_id=? AND r.evidence IN ('CONFIRMED_SIMULATION','POSITION_SPECIFIC_ESTIMATE')", (o["opportunity_id"],)).fetchone()[0]
        best = db.execute("SELECT s.leverage,s.margin_usd,r.net_pnl_usd FROM leverage_scenario_specs s JOIN leverage_scenario_results r ON r.scenario_id=s.scenario_id WHERE s.opportunity_id=? AND s.relation='ORIGINAL' "
                          "AND r.evidence IN ('CONFIRMED_SIMULATION','POSITION_SPECIFIC_ESTIMATE') ORDER BY r.net_pnl_usd DESC LIMIT 1", (o["opportunity_id"],)).fetchone()
        ctx = _j(c["features"], {}) if c else {}
        opps.append(dict(id=o["opportunity_id"], asset=o["asset"], slot=o["slot"], decided=iso(o["decided_ms"]), target=iso(o["target_ms"]), provenance=o["provenance"], original_action=o["original_action"],
                         original_leverage=o["original_leverage"], original_margin_usd=o["original_margin_usd"], vol=c["vol_bucket"] if c else None, regime=c["regime_bucket"] if c else None,
                         p=ctx.get("p"), scenarios=sc["n"], feasible=sc["f"], settled=done, status="SETTLED" if done and done >= (sc["f"] or 0) * 0.99 else ("SETTLING" if o["horizon_ms"] + 300000 <= now else "OPEN"),
                         best=dict(leverage=best["leverage"], margin_usd=best["margin_usd"], net_pnl_usd=best["net_pnl_usd"]) if best else None))
    files["opportunities"] = dict(items=opps, limit=300)

    # ---- portfolios and equity ---------------------------------------------
    init = proto["account"]["initial_equity_usd"]
    ports, curves = [], {}
    for p in db.execute("SELECT * FROM leverage_portfolios ORDER BY started_ms, portfolio_id"):
        pid = p["portfolio_id"]
        allv, prosp = EV.series(db, pid, False), EV.series(db, pid, True)
        acts = {r[0]: r[1] for r in db.execute("SELECT action,count(*) FROM leverage_positions WHERE portfolio_id=? GROUP BY action", (pid,))}
        rec = PF.reconcile(eng, pid)
        ports.append(dict(portfolio_id=pid, kind=p["kind"], policy_id=(eng.meta("adaptive_policy") if p["kind"] == "ADAPTIVE_CHAMPION" else p["policy_id"]), started=iso(p["started_ms"]), note=p["note"],
                          initial_equity_usd=init, equity_usd=rec["equity"], all=EV.summarize(allv, init), prospective=EV.summarize(prosp, init), actions=acts, reconciliation=dict(ok=rec["ok"], problems=rec["problems"])))
        pts = [[r["at_ms"], r["equity_usd"]] for r in db.execute("SELECT at_ms,equity_usd FROM leverage_equity_history WHERE portfolio_id=? ORDER BY at_ms", (pid,))]
        curves[pid] = downsample([[p["started_ms"], init]] + pts)
    files["portfolios"] = dict(items=ports, initial_equity_usd=init, note="Isolated virtual portfolios. No portfolio influences Central or the Fusion primary.")
    files["equity"] = dict(curves=curves)

    # ---- health ---------------------------------------------------------------
    tasks = [dict(r) for r in db.execute("SELECT * FROM task_state ORDER BY task")]
    runs = [dict(r) for r in db.execute("SELECT run_id,started_ms,finished_ms,status,mode,summary FROM leverage_engine_runs ORDER BY run_id DESC LIMIT 30")]
    inc = [dict(r) for r in db.execute("SELECT at_ms,kind,ref,detail,klass FROM leverage_incidents ORDER BY incident_id DESC LIMIT 40")]
    files["health"] = dict(tasks=tasks, runs=runs, incidents=inc, sources=health, backlog=backlog, simulation_available=eng.sim is not None, simulation_error=eng.sim_error,
                           database_bytes=(eng.paths.db.stat().st_size if eng.paths.db.exists() else None), protocol_sha=eng.proto_sha[:16], software=SOFTWARE_VERSION)
    if not light:
        files.update(_heavy(eng, now, env, ref, sid))
    for name, data in files.items():
        _write(out / f"{name}.json", env(**data) if isinstance(data, dict) else env(items=data))
    if not light:
        for name, data in _details(eng, now).items():
            _write(out / "opportunities" / f"{name}.json", env(**data))
        for name, data in _replays(eng, now).items():
            _write(out / "replay" / f"{name}.json", env(**data))
    manifest = dict(schema_version=SCHEMA, snapshot_id=sid, generated_at=iso(now), expires_at=iso(now + FRESH_MS), mode=MODE, production_activation=False, banner=BANNER, software=SOFTWARE_VERSION,
                    protocol=proto["protocol"], files=sorted(files), light=light)
    _write(out / "manifest.json", manifest)
    return dict(snapshot_id=sid, files=len(files), light=light)


def _heavy(eng, now, env, ref, sid):
    db, proto = eng.db, eng.proto
    files = {}
    levs = list(range(1, 21))
    margins = [int(m) for m in margin_grid(proto)]
    ctxs = {"all": None, "BTC": lambda k: k["asset"] == "BTC", "ETH": lambda k: k["asset"] == "ETH"}
    for v in ("LOW", "MID", "HIGH"):
        ctxs[f"vol:{v}"] = (lambda v: lambda k: k["vol"] == v)(v)
    regs = sorted({e["key"]["regime"] for e in EV.examples(db)})[:8]
    for rg in regs:
        ctxs[f"regime:{rg}"] = (lambda rg: lambda k: k["regime"] == rg)(rg)
    heat, drill = {}, {}
    perf_lev, perf_margin = {}, {}
    for cname, f in ctxs.items():
        acc = _cell_collect(db, f)
        cells = {}
        for lev in levs:
            for m in margins:
                v = acc.get(("G", str(lev), str(m)))
                if v and v[0]:
                    st = EV.cell_stats(v[0], v[1])
                    cells[f"{lev}:{m}"] = st
                    if cname == "all":
                        drill[f"{lev}:{m}"] = [[o, round(x * ref, 4)] for o, x in v[2][-12:]]
        heat[cname] = cells
        per_lev = {}
        for lev in levs:
            xs, ls = [], []
            for m in margins:
                v = acc.get(("G", str(lev), str(m)))
                if v:
                    xs += v[0]
                    ls += v[1]
            at500 = acc.get(("G", str(lev), "500"))
            per_lev[str(lev)] = dict(pooled=EV.cell_stats(xs, ls), margin_500=EV.cell_stats(at500[0], at500[1]) if at500 else None)
        perf_lev[cname] = per_lev
        per_m = {}
        for m in margins:
            row = {}
            for lev in (1, 3, 5, 10, 20):
                v = acc.get(("G", str(lev), str(m)))
                row[str(lev)] = EV.cell_stats(v[0], v[1]) if v else None
            per_m[str(m)] = row
        perf_margin[cname] = per_m
    files["heatmap"] = dict(leverages=levs, margins_usd=margins, contexts=heat, drilldown=drill, metrics=["mean", "median", "win_rate", "liq_rate", "total", "worst", "sharpe", "max_drawdown", "n"], unit="fraction of reference equity per opportunity")
    files["leverage-performance"] = dict(leverages=levs, contexts=perf_lev, unit="fraction of reference equity per opportunity")
    files["margin-performance"] = dict(margins_usd=margins, leverages_shown=[1, 3, 5, 10, 20], contexts=perf_margin, unit="fraction of reference equity per opportunity",
                                       dynamic=[p for p in _port_rows(db, ("DYNAMIC_MARGIN", "JOINT"))])
    acc_all = _cell_collect(db, None)
    notional = {}
    for (kind, a, b), v in acc_all.items():
        if kind == "N":
            notional.setdefault(a, {})[b] = EV.cell_stats(v[0], v[1])
    equal = {}
    for (kind, a, b), v in acc_all.items():
        if kind == "R":
            equal.setdefault(a, {})[b] = EV.cell_stats(v[0], v[1])
    files["fixed-notional"] = dict(notional_usd=proto["grid"]["fixed_notional_usd"], leverages=levs, cells=notional, note="margin = notional / leverage; only leverages that keep margin within bounds exist")
    files["equal-risk"] = dict(risk_usd=[proto["account"]["reference_equity_usd"] * p for p in proto["grid"]["equal_risk_pct_of_equity"]], leverages=levs, cells=equal, stop_sigma=proto["grid"]["stop_sigma"])
    # liquidations
    liq_by_lev = {}
    for lev in levs:
        n = db.execute("SELECT count(*) FROM leverage_scenario_specs s JOIN leverage_scenario_results r ON r.scenario_id=s.scenario_id WHERE s.leverage=? AND s.relation='ORIGINAL' AND r.evidence IN ('CONFIRMED_SIMULATION','POSITION_SPECIFIC_ESTIMATE')", (lev,)).fetchone()[0]
        l = db.execute("SELECT count(*) FROM leverage_scenario_specs s JOIN leverage_liquidations q ON q.scenario_id=s.scenario_id WHERE s.leverage=? AND s.relation='ORIGINAL'", (lev,)).fetchone()[0]
        liq_by_lev[str(lev)] = dict(scenarios=n, liquidated=l, rate=round(l / n, 4) if n else None)
    recent = [dict(r) for r in db.execute("SELECT s.opportunity_id,o.asset,s.leverage,s.margin_usd,s.side,q.at_ms,q.loss_usd,q.exit_px FROM leverage_liquidations q JOIN leverage_scenario_specs s ON s.scenario_id=q.scenario_id "
                                          "JOIN leverage_opportunities o ON o.opportunity_id=s.opportunity_id ORDER BY q.at_ms DESC LIMIT 60")]
    files["liquidations"] = dict(by_leverage=liq_by_lev, recent=recent)
    # regimes
    reg = {}
    for e in EV.examples(db):
        k = e["key"]
        name = f"{k['asset']}|{k['vol']}|{k['regime']}"
        r = reg.setdefault(name, {})
        for lev in levs:
            c = e["cells"].get(f"G:{lev}:500")
            if c:
                r.setdefault(str(lev), ([], []))
                r[str(lev)][0].append(c[0])
                r[str(lev)][1].append(c[1])
    files["regimes"] = dict(contexts={n: {l: EV.cell_stats(*v) for l, v in d.items()} for n, d in reg.items()}, note="mean outcome by leverage at the base margin per context; small n means weak evidence")
    # coverage
    files["coverage"] = _coverage(db, proto, levs, margins)
    # learning / mistakes / challengers / evaluation / versions
    files["learning"] = _learning(eng, now)
    mk = [dict(r) for r in db.execute("SELECT * FROM leverage_mistakes ORDER BY mistake_id DESC LIMIT 100")]
    files["mistakes"] = dict(by_kind={r[0]: r[1] for r in db.execute("SELECT kind,count(*) FROM leverage_mistakes GROUP BY kind")}, patterns=AN.recurring(db, 1)[:40], recent=mk,
                             rule="One regret is not a mistake. A pattern is actionable only after repeated independent recurrence.", min_recurring=proto["learning"]["min_recurring_mistakes"])
    files["challengers"] = dict(items=[dict(r) for r in db.execute("SELECT * FROM leverage_challengers ORDER BY created_ms DESC")],
                                events=[dict(r) for r in db.execute("SELECT * FROM leverage_challenger_events ORDER BY event_id DESC LIMIT 80")])
    files["experiments"] = dict(items=[dict(r) for r in db.execute("SELECT * FROM leverage_experiments ORDER BY created_ms DESC")], families=list(["FIXED_MARGIN", "FIXED_NOTIONAL", "EQUAL_RISK", "DIRECTIONAL"]),
                                scenarios_by_family=_family_counts(db))
    files["promotions"] = dict(items=[dict(r) for r in db.execute("SELECT * FROM leverage_promotions ORDER BY promotion_id DESC")])
    files["rollbacks"] = dict(items=[dict(r) for r in db.execute("SELECT * FROM leverage_rollbacks ORDER BY rollback_id DESC")])
    files["evaluation"] = _evaluation(db, proto)
    files["versions"] = dict(software=SOFTWARE_VERSION, protocol=proto["protocol"], protocol_sha=eng.proto_sha, schema=db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0],
                             policies=[dict(r) for r in db.execute("SELECT policy_id,params_hash,parent,created_ms,reason FROM leverage_policy_versions ORDER BY created_ms,policy_id")], hard_limits=proto["hard_limits"])
    return files


COMPLETE_EVIDENCE = ("CONFIRMED_SIMULATION",)
ESTIMATE_EVIDENCE = ("POSITION_SPECIFIC_ESTIMATE",)
PARTIAL_EVIDENCE = ("PARTIAL_EVIDENCE",)
MISSING_EVIDENCE = ("UNRESOLVED", "MISSING_MARKET_DATA")


def settlement_quality(db, now):
    """Operational completion and evidence completeness are different questions and are answered separately. A settlement can be DONE (nothing overdue, nothing left to run) while its evidence is partial because
    part of the price path was missing; 'nothing overdue' must never be read as 'the evidence is complete'. Usable independent learning evidence is a third, stricter count and lives with the evidence census."""
    q = {r[0]: r[1] for r in db.execute("SELECT state,count(*) FROM leverage_settlement_queue GROUP BY state")}
    overdue = db.execute("SELECT count(*) FROM leverage_settlement_queue WHERE state='PENDING' AND due_ms<=?", (now,)).fetchone()[0]
    ev = {r[0]: r[1] for r in db.execute("SELECT evidence,count(*) FROM leverage_scenario_results WHERE final=1 GROUP BY evidence")}
    gap = db.execute("SELECT count(*) FROM leverage_scenario_results WHERE final=1 AND flags LIKE '%PATH_COVERAGE_GAP%'").fetchone()[0]
    done = q.get("DONE", 0)
    n = lambda names: sum(ev.get(k, 0) for k in names)
    complete, estimate, partial, missing = n(COMPLETE_EVIDENCE), n(ESTIMATE_EVIDENCE), n(PARTIAL_EVIDENCE), n(MISSING_EVIDENCE)
    finals = sum(ev.values())
    return dict(operational=dict(done=done, pending=q.get("PENDING", 0), overdue=overdue, gave_up=q.get("GAVE_UP", 0)),
                evidence=dict(final_results=finals, complete=complete, position_specific_estimate=estimate, partial=partial, missing_or_unresolved=missing, with_path_coverage_gap=gap,
                              complete_share=round(complete / finals, 4) if finals else None, partial_share=round(partial / finals, 4) if finals else None),
                reading="Operational completion (the queue) says the work ran. Evidence completeness says whether the price path was fully observed. Neither implies the other, and neither is usable independent learning evidence on its own.")


def _port_rows(db, kinds):
    return [dict(portfolio_id=r["portfolio_id"], kind=r["kind"], **EV.summarize(EV.series(db, r["portfolio_id"], False), 10000.0)) for r in db.execute("SELECT * FROM leverage_portfolios WHERE kind IN (%s)" % ",".join("?" * len(kinds)), kinds)]


def _family_counts(db):
    out = defaultdict(int)
    for r in db.execute("SELECT families,count(*) n FROM leverage_scenario_specs GROUP BY families"):
        for f in json.loads(r["families"]):
            out[f] += r["n"]
    return dict(out)


def _coverage(db, proto, levs, margins):
    """Registered / feasible / simulated / settled / unresolved / liquidated counts per leverage x margin, plus by dimension. Never claims coverage that is not there."""
    grid = {}
    for r in db.execute("""SELECT s.leverage lev, CAST(s.margin_usd AS INTEGER) m, count(*) reg, sum(s.feasible) feas, sum(r.scenario_id IS NOT NULL) simd,
                           sum(r.evidence IN ('CONFIRMED_SIMULATION','POSITION_SPECIFIC_ESTIMATE')) settled, sum(r.evidence IN ('UNRESOLVED','MISSING_MARKET_DATA')) unres,
                           sum(r.liquidated) liq, sum(r.evidence='INFEASIBLE') inf FROM leverage_scenario_specs s LEFT JOIN leverage_scenario_results r ON r.scenario_id=s.scenario_id
                           WHERE s.relation='ORIGINAL' AND s.families LIKE '%FIXED_MARGIN%' GROUP BY s.leverage, CAST(s.margin_usd AS INTEGER)"""):
        grid[f"{r['lev']}:{r['m']}"] = dict(registered=r["reg"], feasible=r["feas"], simulated=r["simd"], settled=r["settled"], unresolved=r["unres"], liquidated=r["liq"] or 0, infeasible=r["inf"] or 0)
    dims = {}
    for name, sql in (("asset", "o.asset"), ("provenance", "o.provenance"), ("relation", "s.relation"), ("category", "s.category"), ("vol", "c.vol_bucket"), ("regime", "c.regime_bucket")):
        dims[name] = {str(r["k"]): dict(registered=r["n"], settled=r["st"] or 0, unresolved=r["un"] or 0) for r in db.execute(
            f"""SELECT {sql} k, count(*) n, sum(r.evidence IN ('CONFIRMED_SIMULATION','POSITION_SPECIFIC_ESTIMATE')) st, sum(r.evidence IN ('UNRESOLVED','MISSING_MARKET_DATA')) un
                FROM leverage_scenario_specs s JOIN leverage_opportunities o ON o.opportunity_id=s.opportunity_id JOIN leverage_context c ON c.opportunity_id=o.opportunity_id
                LEFT JOIN leverage_scenario_results r ON r.scenario_id=s.scenario_id GROUP BY k""")}
    tot = sum(v["settled"] for v in grid.values())
    leverage_seen = sorted({int(k.split(":")[0]) for k, v in grid.items() if v["settled"]})
    return dict(grid=grid, leverages=levs, margins_usd=margins, dimensions=dims, settled_grid_scenarios=tot, leverages_with_settled_evidence=leverage_seen,
                coverage_claim=("every leverage from 1x to 20x has settled evidence" if leverage_seen == levs else f"settled evidence exists for leverages {leverage_seen or 'none yet'}; the rest are registered but not yet settled or infeasible"))


def _learning(eng, now):
    """Current descriptive estimates for each context: the policy's top alternatives, and how well its predictions matched what happened."""
    db, proto = eng.db, eng.proto
    pol = PF.policy_params(eng, eng.meta("adaptive_policy", "adaptive_champion@1"))
    L = LN.Learner(pol["halflife_days"], eng.meta("epoch_ms", 0))
    n = 0
    seen_ctx = {}
    for e in PF.learning_events(db):
        k, cells = e["key"], e["cells"]
        L.add(LN.ctx_keys(k["asset"], k["side"], k["vol"], k["regime"]), e["known"], {a: (v[0], v[1]) for a, v in cells.items()}, e["oid"])
        if e["kind"] == "EXAMPLE":
            seen_ctx[(k["asset"], k["side"], k["vol"], k["regime"])] = dict(cells)
        else:
            seen_ctx.setdefault((k["asset"], k["side"], k["vol"], k["regime"]), {}).update(cells)
    n = L.n_examples                                                      # opportunities that contributed a usable cell
    ref = proto["account"]["reference_equity_usd"]
    current = []
    for ctx, cells in sorted(seen_ctx.items()):
        keys = LN.ctx_keys(*ctx)
        rows = []
        for ck in cells:
            if not ck.startswith("G:"):
                continue
            _, lev, m = ck.split(":")
            est = L.estimate(keys, ck, LN.prior_for(float(lev) * float(m), ref, int(lev)), pol["kappa"], pol["min_n_eff"])
            if est["level"] is None:
                continue
            u, se = LN.utility(est, float(m), ref, pol)
            rows.append(dict(cell=ck, leverage=int(lev), margin_usd=float(m), utility=round(u, 6), mean=round(est["mean"], 6), pliq=round(est["pliq"], 4), n_eff=round(est["n_eff"], 2), level=est["level"], se=round(se, 6)))
        rows.sort(key=lambda x: -x["utility"])
        current.append(dict(context=dict(asset=ctx[0], side=ctx[1], vol=ctx[2], regime=ctx[3]), top=rows[:5], would_trade=bool(rows and rows[0]["utility"] > pol["hurdle"])))
    pred = db.execute("SELECT count(*) n, avg(predicted_utility) pu FROM leverage_model_predictions WHERE leverage IS NOT NULL").fetchone()
    return dict(policy=eng.meta("adaptive_policy"), params=pol, examples=n, effective_note="evidence is counted per independent opportunity, never per scenario", current=current[:60],
                predictions=dict(n=pred["n"], mean_predicted_utility=pred["pu"]), policies=[dict(r) for r in db.execute("SELECT policy_id,parent,created_ms,reason FROM leverage_policy_versions ORDER BY created_ms,policy_id")])


def _evaluation(db, proto):
    rows = {}
    for r in db.execute("SELECT subject,versus,max(evaluation_id) id FROM leverage_evaluations GROUP BY subject,versus"):
        b = db.execute("SELECT body FROM leverage_evaluations WHERE evaluation_id=?", (r["id"],)).fetchone()[0]
        rows[f"{r['subject']}|{r['versus']}"] = json.loads(b)
    qs = defaultdict(list)
    for v in rows.values():
        qs[v.get("question", "?")].append(v)
    return dict(comparisons=list(rows.values()), questions=dict(qs), requirements=dict(min_matched_for_conclusion=proto["evaluation"]["min_matched_for_conclusion"], min_prospective_weeks=proto["evaluation"]["min_prospective_weeks_validated"],
                alpha=proto["evaluation"]["alpha"], correction="Holm across the whole pre-registered comparison family"), conclusions=proto["evaluation"]["conclusions"])


def _details(eng, now):
    db = eng.db
    out = {}
    for o in db.execute("SELECT * FROM leverage_opportunities ORDER BY decided_ms DESC, opportunity_id LIMIT ?", (MAX_DETAIL,)):
        oid = o["opportunity_id"]
        rows = []
        for s in db.execute("""SELECT s.scenario_id,s.side,s.relation,s.leverage,s.margin_usd,s.notional_usd,s.families,s.feasible,s.infeasible_reason,r.status,r.evidence,r.net_pnl_usd,r.fees_usd,r.funding_usd,r.slippage_usd,
                               r.liquidated,r.exit_reason,r.mfe_usd,r.mae_usd,r.flags FROM leverage_scenario_specs s LEFT JOIN leverage_scenario_results r ON r.scenario_id=s.scenario_id WHERE s.opportunity_id=?
                               ORDER BY s.relation,s.leverage,s.margin_usd""", (oid,)):
            rows.append([s["relation"], s["side"], s["leverage"], s["margin_usd"], s["notional_usd"], json.loads(s["families"]), s["feasible"], s["status"], s["evidence"], s["net_pnl_usd"], s["fees_usd"], s["funding_usd"],
                         s["slippage_usd"], s["liquidated"], s["exit_reason"], s["mfe_usd"], s["mae_usd"], json.loads(s["flags"]) if s["flags"] else [], s["infeasible_reason"]])
        decs = [dict(portfolio_id=r["portfolio_id"], action=r["action"], leverage=r["leverage"], margin_usd=r["margin_usd"], net_pnl_usd=r["net_pnl_usd"], reason=r["reason"]) for r in
                db.execute("SELECT portfolio_id,action,leverage,margin_usd,net_pnl_usd,reason FROM leverage_positions WHERE opportunity_id=? ORDER BY portfolio_id", (oid,))]
        ctx = db.execute("SELECT features,vol_bucket,regime_bucket FROM leverage_context WHERE opportunity_id=?", (oid,)).fetchone()
        out[oid] = dict(opportunity=dict(id=oid, asset=o["asset"], slot=o["slot"], decided=iso(o["decided_ms"]), target=iso(o["target_ms"]), provenance=o["provenance"], original_action=o["original_action"],
                                          original_leverage=o["original_leverage"], original_margin_usd=o["original_margin_usd"], entry_plan=_j(o["entry_plan"]), exit_policy=_j(o["exit_policy"]), sources=_j(o["source_refs"])),
                        context=dict(_j(ctx["features"], {}), vol=ctx["vol_bucket"], regime=ctx["regime_bucket"]) if ctx else None,
                        columns=["relation", "side", "leverage", "margin_usd", "notional_usd", "families", "feasible", "status", "evidence", "net_pnl_usd", "fees_usd", "funding_usd", "slippage_usd", "liquidated", "exit_reason", "mfe_usd", "mae_usd", "flags", "infeasible_reason"],
                        scenarios=rows, decisions=decs, mistakes=[dict(r) for r in db.execute("SELECT kind,alternative_leverage,alternative_margin_usd,estimated_regret,validation_status FROM leverage_mistakes WHERE opportunity_id=?", (oid,))])
    return out


def _replays(eng, now):
    """Downsampled mark path around each of the latest opportunities (read-only feed) with each portfolio's entry and exit, for the price replay."""
    out = {}
    if eng.sim is None:
        return out
    db = eng.db
    try:
        with eng.sim.feeds(eng.paths.feed_db, eng.paths.books_db) as (feed, books):
            for o in db.execute("SELECT * FROM leverage_opportunities ORDER BY decided_ms DESC, opportunity_id LIMIT 24"):
                t0, t1 = o["decided_ms"] - 3_600_000, min(now, o["horizon_ms"] + 3_600_000)
                marks = [[t, m] for t, m, _ in feed.execute("select t,mark,maximum from marks where c=? and t>? and t<=? order by t", (o["asset"], t0, t1))]
                step = max(1, len(marks) // 240)
                trades = []
                for r in db.execute("SELECT p.portfolio_id,p.leverage,p.margin_usd,p.net_pnl_usd,r.entry_px,r.exit_px,r.entry_ms,r.exit_ms,r.exit_reason,r.liquidated,s.side FROM leverage_positions p JOIN leverage_scenario_results r ON r.scenario_id=p.scenario_id "
                                    "JOIN leverage_scenario_specs s ON s.scenario_id=p.scenario_id WHERE p.opportunity_id=? AND p.action='TRADE'", (o["opportunity_id"],)):
                    trades.append(dict(r))
                out[o["opportunity_id"]] = dict(asset=o["asset"], marks=marks[::step], decided_ms=o["decided_ms"], target_ms=o["target_ms"], horizon_ms=o["horizon_ms"], trades=trades)
    except Exception as e:                                   # an unreadable feed must not stop publication of everything else
        eng.incident("replay_unavailable", "publish", f"{type(e).__name__}: {e}")
    return out
